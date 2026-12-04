from __future__ import annotations

from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, render
from django.views.decorators.http import require_http_methods
from django.views.generic import ListView

from apps.core.models import (
    Empenho,
    Empresa,
    MovimentacaoEmpenho,
)

from ..models import Processo


# ── Empenhos ──────────────────────────────────────────────────────────────────

def _processo_empenho_context():
    from decimal import Decimal
    notas = (
        Empenho.objects
        .filter(modulo_origem='PROCESSO')
        .prefetch_related('reforcos', 'orcamento_empenhos__orcamento__processo')
        .order_by('-criado_em')
    )
    valor_total = sum((n.valor_total for n in notas), Decimal('0'))
    saldo_total = sum((n.saldo_processo for n in notas), Decimal('0'))
    total_pagos = (
        Processo.objects
        .filter(data_conclusao__isnull=False, orcamentos__orcamento_empenhos__isnull=False)
        .distinct()
        .count()
    )
    return {
        'notas': notas,
        'total_notas': notas.count(),
        'valor_total': valor_total,
        'saldo_total': saldo_total,
        'total_processos_pagos': total_pagos,
    }


class EmpenhoProcessosView(LoginRequiredMixin, ListView):
    model = Processo
    template_name = "processos/empenhos.html"
    context_object_name = "processos"

    def get_queryset(self):
        return Processo.objects.none()

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx.update(_processo_empenho_context())
        return ctx


@login_required
def processo_nota_empenho_crud(request, pk=None):
    instance = get_object_or_404(Empenho, pk=pk, modulo_origem='PROCESSO') if pk else None

    if request.method == "POST":
        from decimal import Decimal, InvalidOperation
        numero    = request.POST.get("numero", "").strip()
        valor_str = request.POST.get("valor", "").strip()
        if "," in valor_str:
            valor_str = valor_str.replace(".", "").replace(",", ".")
        valor_str = valor_str.replace("R$", "").replace(" ", "")
        numero_processo = request.POST.get("numero_processo_sipac", "").strip()
        link_processo   = request.POST.get("link_processo_sipac", "").strip()
        empresa_pk      = request.POST.get("empresa", "").strip()
        empresa_obj     = Empresa.objects.filter(pk=empresa_pk).first() if empresa_pk else None

        if not numero or not valor_str:
            return HttpResponse("Número e Valor são obrigatórios.", status=400)
        try:
            valor = Decimal(valor_str)
        except InvalidOperation:
            return HttpResponse("Valor inválido.", status=400)

        if instance:
            instance.nota_empenho       = numero
            instance.numero_processo_sipac = numero_processo
            instance.link_processo_sipac   = link_processo
            instance.empresa               = empresa_obj
            instance.save()
            MovimentacaoEmpenho.objects.update_or_create(
                empenho=instance,
                tipo=MovimentacaoEmpenho.Tipo.VALOR_INICIAL,
                defaults={"valor": valor},
            )
        else:
            empenho = Empenho.objects.create(
                nota_empenho=numero,
                numero_processo_sipac=numero_processo,
                link_processo_sipac=link_processo,
                empresa=empresa_obj,
                modulo_origem='PROCESSO',
            )
            MovimentacaoEmpenho.objects.create(
                empenho=empenho,
                tipo=MovimentacaoEmpenho.Tipo.VALOR_INICIAL,
                valor=valor,
            )
        return render(request, "processos/_nota_empenho_rows.html", _processo_empenho_context())

    return render(request, "processos/_nota_empenho_form.html", {
        "instance": instance,
        "empresas_list": Empresa.objects.filter(ativa=True),
    })


@login_required
@require_http_methods(["POST", "DELETE"])
def processo_nota_empenho_delete(request, pk):
    nota = get_object_or_404(Empenho, pk=pk, modulo_origem='PROCESSO')
    nota.delete()
    return render(request, "processos/_nota_empenho_rows.html", _processo_empenho_context())


@login_required
def processo_nota_empenho_reforco(request, pk, reforco_pk=None):
    nota    = get_object_or_404(Empenho, pk=pk, modulo_origem='PROCESSO')
    reforco = get_object_or_404(MovimentacaoEmpenho, pk=reforco_pk, empenho=nota) if reforco_pk else None

    if request.method == "GET":
        return render(request, "processos/_nota_empenho_reforco_form.html", {
            "nota": nota, "reforco": reforco,
        })

    from decimal import Decimal, InvalidOperation
    valor_str = request.POST.get("valor_reforco", "").strip()
    if "," in valor_str:
        valor_str = valor_str.replace(".", "").replace(",", ".")
    valor_str = valor_str.replace("R$", "").replace(" ", "")
    if not valor_str:
        return HttpResponse("Informe o valor do reforço.", status=400)
    try:
        adicional = Decimal(valor_str)
        if adicional <= 0:
            return HttpResponse("O valor deve ser positivo.", status=400)
    except InvalidOperation:
        return HttpResponse("Valor inválido.", status=400)

    numero_sipac = request.POST.get("numero_processo_sipac", "").strip()
    descricao    = request.POST.get("descricao_reforco", "").strip()
    if reforco:
        reforco.valor                = adicional
        reforco.numero_processo_sipac = numero_sipac
        reforco.descricao            = descricao
        reforco.save()
    else:
        MovimentacaoEmpenho.objects.create(
            empenho=nota,
            tipo=MovimentacaoEmpenho.Tipo.REFORCO,
            valor=adicional,
            numero_processo_sipac=numero_sipac,
            descricao=descricao,
        )
    return render(request, "processos/_nota_empenho_rows.html", _processo_empenho_context())


@login_required
@require_http_methods(["POST", "DELETE"])
def processo_nota_empenho_reforco_delete(request, pk, reforco_pk):
    nota    = get_object_or_404(Empenho, pk=pk, modulo_origem='PROCESSO')
    reforco = get_object_or_404(MovimentacaoEmpenho, pk=reforco_pk, empenho=nota)
    reforco.delete()
    return render(request, "processos/_nota_empenho_rows.html", _processo_empenho_context())
