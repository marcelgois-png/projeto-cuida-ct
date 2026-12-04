from __future__ import annotations

import logging
from typing import Any

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import F, Q, QuerySet
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods
from django.views.generic import TemplateView

from ..models import (
    Empenho,
    Empresa,
    MovimentacaoEmpenho,
    Requisicao,
)
from .base import (
    _apply_request_filters,
    filter_options,
    format_table_count_label,
    has_active_filters,
    OperatorRequiredMixin,
    user_is_operator,
)

logger = logging.getLogger(__name__)


ORCAMENTO_SORTABLE_COLUMNS = {
    "codigo": ("ano", "numero", "codigo"),
    "assunto": ("assunto", "codigo"),
    "orcamento_valor": ("orcamento_valor", "codigo"),
    "tipo_servico": ("tipo_servico__nome", "codigo"),
    "servico": ("servico__nome", "codigo"),
    "empresa": ("empresa__nome", "codigo"),
    "nota_empenho": ("empenho__nota_empenho", "codigo"),
}


def orcamento_ordering_for_request(request: HttpRequest) -> list[object]:
    sort = request.GET.get("sort", "codigo").strip()
    direction = request.GET.get("dir", "desc").strip().lower()
    if sort not in ORCAMENTO_SORTABLE_COLUMNS:
        sort = "codigo"
    if direction not in {"asc", "desc"}:
        direction = "desc"
    if sort in {"orcamento_valor", "nota_empenho"}:
        field = ORCAMENTO_SORTABLE_COLUMNS[sort][0]
        if direction == "asc":
            return [F(field).asc(nulls_last=True), "codigo"]
        return [F(field).desc(nulls_last=True), "codigo"]
    prefix = "-" if direction == "desc" else ""
    return [f"{prefix}{field}" for field in ORCAMENTO_SORTABLE_COLUMNS[sort]]


def orcamento_sort_context(request: HttpRequest) -> dict[str, Any]:
    current_sort = request.GET.get("sort", "codigo").strip()
    current_dir = request.GET.get("dir", "desc").strip().lower()
    if current_sort not in ORCAMENTO_SORTABLE_COLUMNS:
        current_sort = "codigo"
    if current_dir not in {"asc", "desc"}:
        current_dir = "desc"
    params = request.GET.copy()
    sort_links: dict[str, dict[str, str | bool]] = {}
    for key in ORCAMENTO_SORTABLE_COLUMNS:
        sort_params = params.copy()
        next_dir = "asc"
        if current_sort == key and current_dir == "asc":
            next_dir = "desc"
        sort_params["sort"] = key
        sort_params["dir"] = next_dir
        sort_links[key] = {
            "querystring": sort_params.urlencode(),
            "active": current_sort == key,
            "direction": current_dir if current_sort == key else "",
        }
    return {
        "orcamento_sort_links": sort_links,
        "orcamento_querystring": params.urlencode(),
    }


# ── ORÇAMENTO ─────────────────────────────────────────────────────────────────

def _requisicoes_finalizadas_orcamento_queryset() -> QuerySet[Requisicao]:
    return Requisicao.objects.filter(
        orcamento_valor__isnull=False,
        orcamento_valor__gt=0,
    ).filter(
        Q(situacao_requisicao__iexact="Inativa") | Q(status_sipac__codigo__icontains="FINALIZADA")
    )


def _orcamento_filtered_queryset(request: HttpRequest | None = None) -> QuerySet[Requisicao]:
    queryset = _requisicoes_finalizadas_orcamento_queryset()
    if request is None:
        return queryset

    return _apply_request_filters(queryset, request)


def _orcamento_filter_options(request: HttpRequest | None = None) -> dict[str, Any]:
    return filter_options(queryset=_requisicoes_finalizadas_orcamento_queryset(), request=request)


def _orcamento_redirect_url(return_query: str = "", anchor: str = "") -> str:
    redirect_url = reverse("internal-orcamento")
    if return_query:
        redirect_url = f"{redirect_url}?{return_query}"
    if anchor:
        redirect_url = f"{redirect_url}#{anchor}"
    return redirect_url


def _orcamento_context(request: HttpRequest | None = None):
    notas = list(Empenho.objects.prefetch_related("reforcos", "requisicoes_empenho").all())
    valor_total = sum(n.valor_total for n in notas)
    saldo_total = sum(n.saldo for n in notas)
    reqs_finalizadas = _orcamento_filtered_queryset(request).select_related("empenho")
    total_reqs_pagas = _requisicoes_finalizadas_orcamento_queryset().count()
    return {
        "notas": notas,
        "empresas_list": Empresa.objects.filter(ativa=True),
        "valor_total": valor_total,
        "saldo_total": saldo_total,
        "reqs_finalizadas": reqs_finalizadas,
        "orcamento_filters": _orcamento_filter_options(request),
        "total_notas": len(notas),
        "total_reqs_pagas": total_reqs_pagas,
    }


def _orcamento_panel_context(request: HttpRequest) -> dict[str, Any]:
    context = _orcamento_context(request)
    context["reqs_finalizadas"] = context["reqs_finalizadas"].order_by(*orcamento_ordering_for_request(request))
    filtered_count = context["reqs_finalizadas"].count()
    total_count = context["total_reqs_pagas"]
    filters_active = has_active_filters(request)
    context.update(orcamento_sort_context(request))
    context.update(
        {
            "orcamento_filtered_count": filtered_count,
            "orcamento_total_count": total_count,
            "orcamento_has_active_filters": filters_active,
            "orcamento_count_label": format_table_count_label(filtered_count, total_count, filters_active),
        }
    )
    return context


class InternalOrcamentoView(OperatorRequiredMixin, TemplateView):
    template_name = "tracker/internal_orcamento.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update(_orcamento_panel_context(self.request))
        return context


@login_required
@require_http_methods(["GET"])
def internal_orcamento_panel(request: HttpRequest) -> HttpResponse:
    if not user_is_operator(request):
        raise Http404
    return render(request, "tracker/_internal_orcamento_panel.html", _orcamento_panel_context(request))


@login_required
@require_http_methods(["POST"])
def requisicao_orcamento_nota_update(request, pk):
    if not user_is_operator(request):
        raise Http404

    requisicao = get_object_or_404(_requisicoes_finalizadas_orcamento_queryset(), pk=pk)
    nota_id = request.POST.get("nota_empenho_id", "").strip()
    return_query = request.POST.get("return_query", "").strip()

    if nota_id:
        requisicao.empenho = get_object_or_404(Empenho, pk=nota_id)
        requisicao.save()
        messages.success(
            request,
            f"Nota de empenho {requisicao.empenho.nota_empenho} vinculada à requisição {requisicao.codigo}.",
        )
    else:
        requisicao.empenho = None
        requisicao.save()
        messages.warning(
            request,
            f"A requisição {requisicao.codigo} ficou sem nota de empenho e saiu do cálculo do saldo total.",
        )

    return redirect(_orcamento_redirect_url(return_query))


@login_required
@require_http_methods(["POST"])
def requisicoes_orcamento_nota_bulk_update(request):
    if not user_is_operator(request):
        raise Http404

    requisicao_ids = request.POST.getlist("requisicao_ids")
    bulk_action = request.POST.get("bulk_action", "link").strip() or "link"
    nota_id = request.POST.get("nota_empenho_id", "").strip()
    return_query = request.POST.get("return_query", "").strip()

    if not requisicao_ids:
        messages.error(request, "Selecione ao menos uma requisição finalizada para aplicar a ação em lote.")
        return redirect(_orcamento_redirect_url(return_query))

    requisicoes = list(_requisicoes_finalizadas_orcamento_queryset().filter(pk__in=requisicao_ids).order_by("pk"))
    if not requisicoes:
        messages.error(request, "Nenhuma requisição finalizada válida foi encontrada para a ação em lote.")
        return redirect(_orcamento_redirect_url(return_query))

    quantidade = len(requisicoes)
    label = "requisição" if quantidade == 1 else "requisições"

    if bulk_action == "unlink":
        for requisicao in requisicoes:
            requisicao.empenho = None
            requisicao.save()
        messages.warning(request, f"Nota de empenho desvinculada de {quantidade} {label}.")
        return redirect(_orcamento_redirect_url(return_query))

    if not nota_id:
        messages.error(request, "Selecione uma nota de empenho para vincular em lote.")
        return redirect(_orcamento_redirect_url(return_query))

    nota = get_object_or_404(Empenho, pk=nota_id)
    for requisicao in requisicoes:
        requisicao.empenho = nota
        requisicao.save()

    messages.success(request, f"Nota de empenho {nota.nota_empenho} vinculada a {quantidade} {label}.")
    return redirect(_orcamento_redirect_url(return_query))


@login_required
def nota_empenho_crud(request, pk=None):
    if not user_is_operator(request):
        raise Http404

    instance = get_object_or_404(Empenho, pk=pk) if pk else None

    if request.method == "POST":
        from decimal import Decimal, InvalidOperation

        numero = request.POST.get("numero", "").strip()
        valor_str = request.POST.get("valor", "").strip()
        if "," in valor_str:
            valor_str = valor_str.replace(".", "").replace(",", ".")
        valor_str = valor_str.replace("R$", "").replace(" ", "")
        numero_processo = request.POST.get("numero_processo_sipac", "").strip()
        link_processo = request.POST.get("link_processo_sipac", "").strip()
        empresa_pk = request.POST.get("empresa", "").strip()
        empresa_obj = Empresa.objects.filter(pk=empresa_pk).first() if empresa_pk else None

        if not numero or not valor_str:
            return HttpResponse("Número e Valor são obrigatórios.", status=400)

        try:
            valor = Decimal(valor_str)
        except InvalidOperation:
            return HttpResponse("Valor inválido.", status=400)

        if instance:
            instance.nota_empenho = numero
            instance.numero_processo_sipac = numero_processo
            instance.link_processo_sipac = link_processo
            instance.empresa = empresa_obj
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
            )
            MovimentacaoEmpenho.objects.create(
                empenho=empenho,
                tipo=MovimentacaoEmpenho.Tipo.VALOR_INICIAL,
                valor=valor,
            )

        return render(request, "tracker/_nota_empenho_rows.html", _orcamento_context())

    return render(request, "tracker/_nota_empenho_form.html", {
        "instance": instance,
        "empresas_list": Empresa.objects.filter(ativa=True),
    })


@login_required
def nota_empenho_reforco(request, pk, reforco_pk=None):
    if not user_is_operator(request):
        raise Http404

    nota = get_object_or_404(Empenho, pk=pk)
    reforco = get_object_or_404(MovimentacaoEmpenho, pk=reforco_pk, empenho=nota) if reforco_pk else None

    if request.method == "GET":
        return render(
            request,
            "tracker/_nota_empenho_reforco_form.html",
            {
                "nota": nota,
                "reforco": reforco,
            },
        )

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

    numero_processo_sipac = request.POST.get("numero_processo_sipac", "").strip()
    descricao = request.POST.get("descricao_reforco", "").strip()
    if reforco:
        reforco.valor = adicional
        reforco.numero_processo_sipac = numero_processo_sipac
        reforco.descricao = descricao
        reforco.save()
    else:
        MovimentacaoEmpenho.objects.create(
            empenho=nota,
            tipo=MovimentacaoEmpenho.Tipo.REFORCO,
            valor=adicional,
            numero_processo_sipac=numero_processo_sipac,
            descricao=descricao,
        )

    return render(request, "tracker/_nota_empenho_rows.html", _orcamento_context())


@login_required
@require_http_methods(["POST", "DELETE"])
def nota_empenho_reforco_delete(request, pk, reforco_pk):
    if not user_is_operator(request):
        raise Http404

    nota = get_object_or_404(Empenho, pk=pk)
    reforco = get_object_or_404(MovimentacaoEmpenho, pk=reforco_pk, empenho=nota)
    reforco.delete()
    return render(request, "tracker/_nota_empenho_rows.html", _orcamento_context())


@login_required
@require_http_methods(["POST", "DELETE"])
def nota_empenho_delete(request, pk):
    if not user_is_operator(request):
        raise Http404

    nota = get_object_or_404(Empenho, pk=pk)
    nota.delete()
    return render(request, "tracker/_nota_empenho_rows.html", _orcamento_context())
