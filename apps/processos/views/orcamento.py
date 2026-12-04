from __future__ import annotations

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods


from ..models import AjusteOrcamento, ItemOrcamento, Orcamento, Processo


# ── Orçamento CRUD (HTMX) ─────────────────────────────────────────────────────

def _orcamento_full_modal_ctx(processo, orc):
    """Monta o contexto completo para o modal de orçamento (metadados + itens)."""
    return {
        "processo": processo,
        "orcamento": orc,
        "status_choices": Orcamento.Status.choices,
        **orc.get_itens_com_ajustes(),
    }


@login_required
@require_http_methods(["GET", "POST"])
def orcamento_edit(request, processo_pk, orcamento_pk):
    """GET: abre modal completo de edição; POST: salva metadados e retorna modal atualizado."""
    from decimal import Decimal, InvalidOperation
    from datetime import date as date_type
    processo = get_object_or_404(Processo, pk=processo_pk)
    orc = get_object_or_404(Orcamento, pk=orcamento_pk, processo=processo)

    if request.method == "GET":
        return render(request, "processos/_orcamento_full_modal.html",
                      _orcamento_full_modal_ctx(processo, orc))

    descricao = request.POST.get("descricao", "").strip()
    valor_raw = request.POST.get("valor", "").replace(".", "").replace(",", ".").strip()
    status    = request.POST.get("status", Orcamento.Status.PENDENTE)
    data_str  = request.POST.get("data_emissao", "").strip()

    try:
        valor = Decimal(valor_raw) if valor_raw else None
    except InvalidOperation:
        valor = None
    try:
        data_emissao = date_type.fromisoformat(data_str) if data_str else None
    except ValueError:
        data_emissao = None

    orc.descricao    = descricao
    orc.status       = status
    orc.data_emissao = data_emissao
    if valor is not None:
        orc.valor = valor
    orc.save()
    orc.refresh_from_db()
    return render(request, "processos/_orcamento_full_modal.html",
                  _orcamento_full_modal_ctx(processo, orc))


@login_required
@require_http_methods(["GET", "POST"])
def orcamento_add(request, processo_pk):
    """GET: modal de criação; POST: cria orçamento e abre modal completo com itens."""
    from decimal import Decimal, InvalidOperation
    from datetime import date as date_type
    processo = get_object_or_404(Processo, pk=processo_pk)

    if request.method == "GET":
        return render(request, "processos/_orcamento_new_modal.html", {
            "processo": processo,
            "status_choices": Orcamento.Status.choices,
        })

    descricao = request.POST.get("descricao", "").strip()
    valor_raw = request.POST.get("valor", "").replace(".", "").replace(",", ".").strip()
    status    = request.POST.get("status", Orcamento.Status.PENDENTE)
    data_str  = request.POST.get("data_emissao", "").strip()

    try:
        valor = Decimal(valor_raw) if valor_raw else None
    except InvalidOperation:
        valor = None
    try:
        data_emissao = date_type.fromisoformat(data_str) if data_str else None
    except ValueError:
        data_emissao = None

    ultimo = processo.orcamentos.order_by("-numero_sequencial").first()
    orc = Orcamento.objects.create(
        processo=processo,
        descricao=descricao,
        valor=valor,
        status=status,
        data_emissao=data_emissao,
        numero_sequencial=(ultimo.numero_sequencial + 1) if ultimo else 1,
    )
    return render(request, "processos/_orcamento_full_modal.html",
                  _orcamento_full_modal_ctx(processo, orc))


def orcamento_delete(request, processo_pk, orcamento_pk):
    """POST: remove orçamento do processo."""
    orc = get_object_or_404(Orcamento, pk=orcamento_pk, processo_id=processo_pk)
    if request.method == "POST":
        orc.delete()
        messages.success(request, "Orçamento removido.")
    return redirect(reverse("processos:detalhe", kwargs={"pk": processo_pk}))


# ── Item / Ajuste de Orçamento CRUD (HTMX) ────────────────────────────────────

def _render_itens_partial(request, orc):
    """Renderiza o partial de itens com dados calculados (itens + ajustes encadeados).
    Auto-sincroniza orc.valor com o total final calculado sempre que há itens."""
    dados = orc.get_itens_com_ajustes()
    if dados['linhas'] and dados['valor_final']:
        Orcamento.objects.filter(pk=orc.pk).update(valor=dados['valor_final'])
        orc.valor = dados['valor_final']
    return render(request, "processos/_orcamento_itens.html", {"orcamento": orc, **dados})


@login_required
def orcamento_itens(request, orcamento_pk):
    """GET: partial com a lista de itens e ajustes de um orçamento."""
    orc = get_object_or_404(Orcamento, pk=orcamento_pk)
    return _render_itens_partial(request, orc)


@login_required
@require_http_methods(["GET", "POST"])
def orcamento_item_add(request, orcamento_pk):
    """GET: formulário inline; POST: cria item e retorna partial atualizado."""
    from decimal import Decimal, InvalidOperation
    from django.db.models import Max
    orc = get_object_or_404(Orcamento, pk=orcamento_pk)

    if request.method == "GET":
        return render(request, "processos/_orcamento_item_form.html", {
            "orcamento": orc, "item": None,
        })

    numero    = request.POST.get("numero", "").strip()
    descricao = request.POST.get("descricao", "").strip()
    valor_raw = request.POST.get("valor", "").replace(".", "").replace(",", ".").strip()
    if not descricao:
        return HttpResponse("Descrição é obrigatória.", status=400)
    try:
        val = Decimal(valor_raw) if valor_raw else None
    except InvalidOperation:
        val = None
    max_ordem = orc.itens.aggregate(m=Max("ordem"))["m"] or 0
    ItemOrcamento.objects.create(
        orcamento=orc, numero=numero, descricao=descricao, valor=val, ordem=max_ordem + 1
    )
    return _render_itens_partial(request, orc)


@login_required
@require_http_methods(["GET", "POST"])
def orcamento_item_edit(request, orcamento_pk, item_pk):
    """GET: formulário de edição; POST: salva e retorna partial atualizado."""
    from decimal import Decimal, InvalidOperation
    orc  = get_object_or_404(Orcamento, pk=orcamento_pk)
    item = get_object_or_404(ItemOrcamento, pk=item_pk, orcamento=orc)

    if request.method == "GET":
        return render(request, "processos/_orcamento_item_form.html", {
            "orcamento": orc, "item": item,
        })

    numero    = request.POST.get("numero", "").strip()
    descricao = request.POST.get("descricao", "").strip()
    valor_raw = request.POST.get("valor", "").replace(".", "").replace(",", ".").strip()
    if not descricao:
        return HttpResponse("Descrição é obrigatória.", status=400)
    try:
        val = Decimal(valor_raw) if valor_raw else None
    except InvalidOperation:
        val = None
    item.numero    = numero
    item.descricao = descricao
    item.valor     = val
    item.save()
    return _render_itens_partial(request, orc)


@login_required
@require_http_methods(["POST"])
def orcamento_item_delete(request, orcamento_pk, item_pk):
    """POST: exclui item e retorna partial atualizado."""
    orc  = get_object_or_404(Orcamento, pk=orcamento_pk)
    item = get_object_or_404(ItemOrcamento, pk=item_pk, orcamento=orc)
    item.delete()
    return _render_itens_partial(request, orc)


@login_required
@require_http_methods(["POST"])
def orcamento_ajuste_add(request, orcamento_pk):
    """POST: cria coluna de ajuste (desconto/acréscimo) e retorna partial atualizado."""
    from decimal import Decimal, InvalidOperation
    from django.db.models import Max
    orc = get_object_or_404(Orcamento, pk=orcamento_pk)
    rotulo      = request.POST.get("rotulo", "").strip()
    perc_raw    = request.POST.get("percentual", "").replace(",", ".").strip()
    if not perc_raw:
        return HttpResponse("Percentual é obrigatório.", status=400)
    try:
        perc = Decimal(perc_raw)
    except InvalidOperation:
        return HttpResponse("Percentual inválido.", status=400)
    max_ordem = orc.ajustes.aggregate(m=Max("ordem"))["m"] or 0
    AjusteOrcamento.objects.create(
        orcamento=orc, rotulo=rotulo, percentual=perc, ordem=max_ordem + 1
    )
    return _render_itens_partial(request, orc)


@login_required
@require_http_methods(["POST"])
def orcamento_ajuste_delete(request, orcamento_pk, ajuste_pk):
    """POST: remove coluna de ajuste e retorna partial atualizado."""
    orc    = get_object_or_404(Orcamento, pk=orcamento_pk)
    ajuste = get_object_or_404(AjusteOrcamento, pk=ajuste_pk, orcamento=orc)
    ajuste.delete()
    return _render_itens_partial(request, orc)
