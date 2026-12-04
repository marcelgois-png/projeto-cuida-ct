from __future__ import annotations

from django.core.paginator import Paginator
from django.db.models import Min
from django.shortcuts import render
from django.views.decorators.http import require_http_methods
from django.views.generic import DetailView

from ..models import Processo
from .base import (
    _apply_filters,
    _opcoes_filtros,
    _page_querystring,
    _pagination_pages,
    PROCESSOS_HOME_PAGE_SIZE,
)


# ── Painel Público de Processos ───────────────────────────────────────────────

@require_http_methods(["GET"])
def public_consulta_processos(request):
    """HTMX partial: tabela pública de processos (sem autenticação)."""
    qs = (
        Processo.objects
        .select_related("status", "predio")
        .prefetch_related("interessados")
        .annotate(primeiro_interessado=Min("interessados__nome"))
    )
    busca = request.GET.get("busca", "").strip()
    base_qs = qs
    qs = _apply_filters(qs, request.GET)

    sort_fields = {
        "processo": ("numero_processo", "-data_abertura"),
        "assunto": ("assunto", "predio__nome"),
        "interessados": ("primeiro_interessado", "numero_processo"),
        "status": ("status__nome", "numero_processo"),
        "unidade": ("unidade_origem", "numero_processo"),
    }
    current_sort = request.GET.get("sort", "processo")
    current_dir = request.GET.get("dir", "asc")
    if current_sort not in sort_fields:
        current_sort = "processo"
    if current_dir not in {"asc", "desc"}:
        current_dir = "asc"

    order_fields = sort_fields[current_sort]
    if current_dir == "desc":
        order_fields = tuple("-" + field.lstrip("-") if not field.startswith("-") else field[1:] for field in order_fields)
    qs = qs.order_by(*order_fields).distinct()
    total_processos = qs.count()
    paginator = Paginator(qs, PROCESSOS_HOME_PAGE_SIZE)
    page_obj = paginator.get_page(request.GET.get("page", 1))
    pagination_params = request.GET.copy()
    pagination_params.pop("page", None)
    pagination_pages = _pagination_pages(page_obj)
    for page in pagination_pages:
        if not page["ellipsis"]:
            page["querystring"] = _page_querystring(pagination_params, page["number"])

    sort_links = {}
    for key in sort_fields:
        next_dir = "desc" if key == current_sort and current_dir == "asc" else "asc"
        params = pagination_params.copy()
        params["sort"] = key
        params["dir"] = next_dir
        sort_links[key] = {
            "active": key == current_sort,
            "direction": current_dir if key == current_sort else "",
            "querystring": params.urlencode(),
        }

    return render(request, "processos/_public_consulta_processos.html", {
        "page_obj": page_obj,
        "processos": page_obj.object_list,
        "busca": busca,
        "sort_links": sort_links,
        "total_processos": total_processos,
        "pagination_pages": pagination_pages,
        "previous_page_querystring": (
            _page_querystring(pagination_params, page_obj.previous_page_number())
            if page_obj.has_previous()
            else ""
        ),
        "next_page_querystring": (
            _page_querystring(pagination_params, page_obj.next_page_number())
            if page_obj.has_next()
            else ""
        ),
        **_opcoes_filtros(base_qs, request.GET),
    })


@require_http_methods(["GET"])
def public_lista_processos(request):
    """Consulta pública de processos com filtros básicos."""
    base_qs = (
        Processo.objects
        .select_related("status", "predio")
        .order_by("-data_abertura", "numero_processo")
    )
    qs = _apply_filters(base_qs, request.GET)
    filtros = {
        "busca":   request.GET.get("busca", ""),
        "status":  request.GET.get("status", ""),
        "predio":  request.GET.get("predio", ""),
        "az":      request.GET.get("az", ""),
    }
    return render(request, "processos/public_lista.html", {
        "processos":   qs[:300],
        "filtros":     filtros,
        **_opcoes_filtros(base_qs, request.GET),
        "tem_filtro":  any(filtros.values()),
    })


def public_processos_metrics():
    """Retorna dict de métricas de processos para o painel público."""
    from django.db.models import Sum
    total = Processo.objects.count()
    ativos = Processo.objects.filter(data_conclusao__isnull=True, data_arquivamento__isnull=True).count()
    executados = Processo.objects.filter(data_conclusao__isnull=False).count()
    from ..models import Orcamento
    investimento = (
        Orcamento.objects
        .filter(status=Orcamento.Status.APROVADO, valor__isnull=False)
        .aggregate(total=Sum("valor"))["total"] or 0
    )
    return {
        "enviados": total,
        "ativos": ativos,
        "executados": executados,
        "investimento": investimento,
    }


# ── Página pública de Processo ────────────────────────────────────────────────

def montar_timeline(processo):
    """Monta lista cronológica de eventos a partir das datas do processo."""
    eventos = []
    if processo.data_abertura:
        eventos.append({"data": processo.data_abertura, "texto": "Processo aberto", "atual": False})
    if processo.data_os:
        eventos.append({"data": processo.data_os, "texto": "Ordem de serviço emitida", "atual": False})
    if processo.data_conclusao:
        eventos.append({"data": processo.data_conclusao, "texto": "Serviço concluído", "atual": False})
    if processo.data_arquivamento:
        eventos.append({"data": processo.data_arquivamento, "texto": "Processo arquivado", "atual": False})
    eventos = sorted(eventos, key=lambda e: e["data"])
    # Marca o último evento como atual
    if eventos:
        eventos[-1]["atual"] = True
    return eventos


class ProcessoPublicoDetalheView(DetailView):
    """Página pública (sem login) de detalhes de um Processo."""
    model = Processo
    template_name = "processos/detalhe_publico.html"
    context_object_name = "processo"

    def get_queryset(self):
        # Processos APENSADOS não são exibidos publicamente
        return (
            Processo.objects
            .exclude(situacao_sipac__nome="APENSADO")
            .select_related(
                "status", "situacao_sipac", "predio", "tipo_ambiente",
                "empresa", "gerencia", "servico",
            )
            .prefetch_related("orcamentos", "requisicoes", "interessados")
        )

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        processo = self.object

        ctx["orcamentos_publicos"] = processo.orcamentos.all().order_by("numero_sequencial")

        # Total orçado público
        from decimal import Decimal
        ctx["total_orcado"] = sum(
            (o.valor for o in ctx["orcamentos_publicos"] if o.valor),
            Decimal("0.00"),
        )

        # Requisições de origem (dados mínimos para o público)
        ctx["requisicoes_origem"] = processo.requisicoes.values(
            "id", "codigo", "assunto"
        )

        # Timeline derivada das datas
        ctx["timeline"] = montar_timeline(processo)

        return ctx
