from __future__ import annotations

import logging
from datetime import date, timedelta
from typing import Any

from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.core.paginator import Paginator
from django.db.models import F, Prefetch, Q, QuerySet
from django.http import HttpRequest
from django.urls import reverse

from ..forms import AcompanhamentoRequisicaoFormSet
from ..models import (
    AcompanhamentoRequisicao,
    Requisicao,
)
from ..services import (
    control_panel_macrostatus_catalog,
    resolve_control_panel_macrostatus,
    status_sipac_catalog,
    status_sipac_display,
    status_sipac_lookup,
)

logger = logging.getLogger(__name__)


TABLE_PAGE_SIZE = 25
PAGINATION_EDGE_PAGES = 2
PAGINATION_WINDOW_PAGES = 2


def user_is_operator(request: HttpRequest) -> bool:
    return bool(request.user.is_authenticated and getattr(request.user, "is_operator", False))


def user_is_admin(request: HttpRequest) -> bool:
    return bool(request.user.is_authenticated and getattr(request.user, "is_admin", False))


def user_is_director(request: HttpRequest) -> bool:
    return bool(request.user.is_authenticated and getattr(request.user, "is_director", False))


class OperatorRequiredMixin(LoginRequiredMixin, UserPassesTestMixin):
    def test_func(self):
        return user_is_operator(self.request)


class DirectorRequiredMixin(LoginRequiredMixin, UserPassesTestMixin):
    def test_func(self):
        return user_is_director(self.request)


class InternalViewerRequiredMixin(LoginRequiredMixin, UserPassesTestMixin):
    def test_func(self):
        return user_is_operator(self.request) or user_is_director(self.request)


SORTABLE_COLUMNS = {
    "codigo": ("ano", "numero", "codigo"),
    "assunto": ("assunto", "codigo"),
    "requisitante": ("nome_requisitante_snapshot", "codigo"),
    "prioridade": ("prioridade_final", "codigo"),
    "dias_abertura": ("data_cadastro", "codigo"),
    "status": ("status_fluxo", "situacao_texto", "codigo"),
    "status_sipac": ("status_sipac__codigo", "codigo"),
    "situacao": ("situacao_requisicao", "codigo"),
    "link_sipac": ("link_sipac", "codigo"),
    "gravidade": ("gravidade", "codigo"),
    "urgencia": ("urgencia", "codigo"),
    "tendencia": ("tendencia", "codigo"),
    "gut": ("gut_score", "codigo"),
    "empresa": ("empresa__nome", "codigo"),
}

FILTER_OPTION_DEFINITIONS = {
    "divisao": {"lookup": "divisao__nome", "output": "divisoes"},
    "status_sipac": {"lookup": "status_sipac__codigo", "output": "statuses", "kind": "status"},
    "situacao_requisicao": {"lookup": "situacao_requisicao", "output": "situacoes"},
    "prioridade_final": {"lookup": "prioridade_final", "output": "prioridades"},
    "sinfra_responsavel": {"lookup": "sinfra_responsavel", "output": "sinfras"},
    "requisitante": {"lookup": "nome_requisitante_snapshot", "output": "requisitantes"},
    "unidade_setor": {"lookup": "unidade_setor_snapshot", "output": "unidades_setor"},
    "tipo_servico": {"lookup": "tipo_servico__nome", "output": "tipos_servico"},
    "servico": {"lookup": "servico__nome", "output": "servicos"},
    "predio": {"lookup": "predio__nome", "output": "predios"},
}


def ordering_for_request(request: HttpRequest) -> list[object]:
    sort = request.GET.get("sort", "codigo").strip()
    direction = request.GET.get("dir", "desc").strip().lower()
    if sort not in SORTABLE_COLUMNS:
        sort = "codigo"
    if direction not in {"asc", "desc"}:
        direction = "desc"
    if sort == "dias_abertura":
        if direction == "asc":
            return [F("data_cadastro").desc(nulls_last=True), "codigo"]
        return [F("data_cadastro").asc(nulls_last=True), "codigo"]
    prefix = "-" if direction == "desc" else ""
    return [f"{prefix}{field}" for field in SORTABLE_COLUMNS[sort]]


def base_queryset(*, public: bool = False) -> QuerySet[Requisicao]:
    queryset = Requisicao.objects.select_related("predio", "solicitante").all()
    if public:
        queryset = queryset.filter(visivel_publicamente=True)
    return queryset


def acompanhamento_prefetch() -> Prefetch:
    return Prefetch(
        "acompanhamentos",
        queryset=AcompanhamentoRequisicao.objects.select_related("usuario").order_by("data", "criado_em", "pk"),
    )


def save_acompanhamento_formset(
    acompanhamento_formset: AcompanhamentoRequisicaoFormSet,
    *,
    requisicao: Requisicao,
    user,
) -> list[AcompanhamentoRequisicao]:
    created_acompanhamentos: list[AcompanhamentoRequisicao] = []
    for acompanhamento in acompanhamento_formset.save(commit=False):
        is_new = acompanhamento.pk is None
        acompanhamento.requisicao = requisicao
        if is_new and getattr(user, "is_authenticated", False):
            acompanhamento.usuario = user
        acompanhamento.save()
        if is_new:
            created_acompanhamentos.append(acompanhamento)
    return created_acompanhamentos


def _request_params(request_or_params: HttpRequest | Any):
    return request_or_params.GET if hasattr(request_or_params, "GET") else request_or_params


def _apply_request_filters(
    queryset: QuerySet[Requisicao],
    request_or_params,
    *,
    public: bool = False,
    exclude_keys: set[str] | None = None,
) -> QuerySet[Requisicao]:
    params = _request_params(request_or_params)
    exclude_keys = exclude_keys or set()

    query = params.get("q", "").strip()
    if query and "q" not in exclude_keys:
        queryset = queryset.filter(
            Q(codigo__icontains=query)
            | Q(assunto__icontains=query)
            | Q(local_servico__icontains=query)
            | Q(nome_requisitante_snapshot__icontains=query)
        )

    for key, definition in FILTER_OPTION_DEFINITIONS.items():
        if key in exclude_keys:
            continue
        value = params.get(key, "").strip()
        if value:
            queryset = queryset.filter(**{definition["lookup"]: value})

    if not public and "visivel_publicamente" not in exclude_keys and params.get("visivel_publicamente") in {"true", "false"}:
        queryset = queryset.filter(visivel_publicamente=params.get("visivel_publicamente") == "true")

    if "force_active" not in exclude_keys and params.get("force_active") == "true":
        queryset = queryset.filter(situacao_requisicao__iexact="Ativa")

    if "ano" not in exclude_keys:
        selected_year = params.get("ano", "").strip()
        if selected_year.isdigit():
            year = int(selected_year)
            queryset = queryset.filter(Q(ano=year) | Q(ano__isnull=True, data_cadastro__year=year))

    if "macrostatus" not in exclude_keys:
        macrostatus = params.get("macrostatus", "").strip()
        valid_macrostatuses = {item["key"] for item in control_panel_macrostatus_catalog()}
        if macrostatus in valid_macrostatuses:
            queryset = _filter_by_macrostatus(queryset, macrostatus)

    dias_min = params.get("dias_min", "").strip()
    dias_max = params.get("dias_max", "").strip()
    if dias_min and dias_min.isdigit() and "dias_min" not in exclude_keys:
        limit_date = date.today() - timedelta(days=int(dias_min))
        queryset = queryset.filter(data_cadastro__lte=limit_date)
    if dias_max and dias_max.isdigit() and "dias_max" not in exclude_keys:
        limit_date = date.today() - timedelta(days=int(dias_max))
        queryset = queryset.filter(data_cadastro__gte=limit_date)

    return queryset


def _macrostatus_pairs(queryset: QuerySet[Requisicao]) -> list[tuple[str | None, str | None, str]]:
    """Resolve o macrostatus por combinação distinta (status SIPAC, situação).

    O macrostatus depende só desses dois campos, e há poucas combinações
    distintas; assim o banco devolve dezenas de linhas, não a tabela inteira.
    """
    pairs = (
        queryset.order_by()
        .values_list("status_sipac__codigo", "situacao_requisicao")
        .distinct()
    )
    return [
        (codigo, situacao, resolve_control_panel_macrostatus(codigo or "", situacao))
        for codigo, situacao in pairs
    ]


def _filter_by_macrostatus(queryset: QuerySet[Requisicao], macrostatus: str) -> QuerySet[Requisicao]:
    condition = Q(pk__in=[])
    for codigo, situacao, resolved in _macrostatus_pairs(queryset):
        if resolved != macrostatus:
            continue
        status_q = Q(status_sipac__codigo__isnull=True) if codigo is None else Q(status_sipac__codigo=codigo)
        situacao_q = Q(situacao_requisicao__isnull=True) if situacao is None else Q(situacao_requisicao=situacao)
        condition |= status_q & situacao_q
    return queryset.filter(condition)


def _distinct_filter_values(queryset: QuerySet[Requisicao], lookup: str) -> list[str]:
    return list(
        queryset.exclude(**{f"{lookup}__isnull": True})
        .exclude(**{lookup: ""})
        .values_list(lookup, flat=True)
        .distinct()
        .order_by(lookup)
    )


def _status_filter_catalog(values: list[str]) -> list[dict[str, Any]]:
    allowed_values = {value.strip() for value in values if isinstance(value, str) and value.strip()}
    if not allowed_values:
        return []
    return [item for item in status_sipac_catalog(values) if item["value"] in allowed_values]


def _macrostatus_filter_catalog(queryset: QuerySet[Requisicao]) -> list[dict[str, str]]:
    catalog = control_panel_macrostatus_catalog()
    available_keys = {resolved for _, _, resolved in _macrostatus_pairs(queryset)}
    return [item for item in catalog if item["key"] in available_keys]


def _year_filter_values(queryset: QuerySet[Requisicao]) -> list[int]:
    years: set[int] = set()
    for ano, data_cadastro in queryset.values_list("ano", "data_cadastro"):
        if ano is not None:
            years.add(ano)
        elif data_cadastro:
            years.add(data_cadastro.year)
    return sorted(years)


def _basic_filter_options(queryset: QuerySet[Requisicao]) -> dict[str, Any]:
    status_values = _distinct_filter_values(queryset, "status_sipac__codigo")
    return {
        "divisoes": _distinct_filter_values(queryset, "divisao__nome"),
        "statuses": _status_filter_catalog(status_values),
        "situacoes": _distinct_filter_values(queryset, "situacao_requisicao"),
        "prioridades": _distinct_filter_values(queryset, "prioridade_final"),
        "sinfras": _distinct_filter_values(queryset, "sinfra_responsavel"),
        "requisitantes": _distinct_filter_values(queryset, "nome_requisitante_snapshot"),
        "unidades_setor": _distinct_filter_values(queryset, "unidade_setor_snapshot"),
        "tipos_servico": _distinct_filter_values(queryset, "tipo_servico__nome"),
        "servicos": _distinct_filter_values(queryset, "servico__nome"),
        "predios": _distinct_filter_values(queryset, "predio__nome"),
        "macrostatuses": _macrostatus_filter_catalog(queryset),
        "anos": _year_filter_values(queryset),
    }


def _smart_filter_options(
    queryset: QuerySet[Requisicao],
    request: HttpRequest,
    *,
    public: bool = False,
) -> dict[str, Any]:
    options: dict[str, Any] = {}
    for key, definition in FILTER_OPTION_DEFINITIONS.items():
        option_queryset = _apply_request_filters(queryset, request, public=public, exclude_keys={key})
        values = _distinct_filter_values(option_queryset, definition["lookup"])
        if definition.get("kind") == "status":
            options[definition["output"]] = _status_filter_catalog(values)
        else:
            options[definition["output"]] = values
    macrostatus_queryset = _apply_request_filters(queryset, request, public=public, exclude_keys={"macrostatus"})
    options["macrostatuses"] = _macrostatus_filter_catalog(macrostatus_queryset)
    years_queryset = _apply_request_filters(queryset, request, public=public, exclude_keys={"ano"})
    options["anos"] = _year_filter_values(years_queryset)
    return options


def filtered_queryset(request: HttpRequest, *, public: bool = False) -> QuerySet[Requisicao]:
    queryset = _apply_request_filters(base_queryset(public=public), request, public=public)
    return queryset.order_by(*ordering_for_request(request))


def has_active_filters(request: HttpRequest) -> bool:
    ignored_keys = {"sort", "dir", "page", "force_active"}
    for key, values in request.GET.lists():
        if key in ignored_keys:
            continue
        if any(value.strip() for value in values):
            return True
    return False


def format_table_count_label(filtered_count: int, total_count: int, has_filters: bool) -> str:
    if has_filters:
        return f"{filtered_count} de {total_count}"
    return str(total_count)


def _page_querystring(params, page_number: int) -> str:
    page_params = params.copy()
    page_params["page"] = str(page_number)
    return page_params.urlencode()


def _pagination_pages(page_obj) -> list[dict[str, Any]]:
    current_page = page_obj.number
    total_pages = page_obj.paginator.num_pages
    visible_pages: set[int] = set()
    for page_number in range(1, total_pages + 1):
        near_start = page_number <= PAGINATION_EDGE_PAGES
        near_end = page_number > total_pages - PAGINATION_EDGE_PAGES
        near_current = abs(page_number - current_page) <= PAGINATION_WINDOW_PAGES
        if near_start or near_end or near_current:
            visible_pages.add(page_number)

    pages: list[dict[str, Any]] = []
    previous_page = 0
    for page_number in sorted(visible_pages):
        if previous_page and page_number - previous_page > 1:
            pages.append({"ellipsis": True})
        pages.append(
            {
                "number": page_number,
                "current": page_number == current_page,
                "ellipsis": False,
            }
        )
        previous_page = page_number
    return pages


def table_context(
    request: HttpRequest,
    *,
    public: bool = False,
    table_target: str | None = None,
    table_url_name: str | None = None,
    page_size: int = TABLE_PAGE_SIZE,
) -> dict[str, Any]:
    queryset = filtered_queryset(request, public=public)
    filtered_count = queryset.count()
    total_count = base_queryset(public=public).count()
    filters_active = has_active_filters(request)
    paginator = Paginator(queryset, page_size)
    page_obj = paginator.get_page(request.GET.get("page", 1))
    page_items = list(page_obj.object_list)
    lookup = status_sipac_lookup([item.status_sipac.codigo if item.status_sipac else "" for item in page_items])
    for item in page_items:
        item.status_sipac_exibicao = status_sipac_display(item.status_sipac, lookup)
    if not public and page_items:
        page_pks = [item.pk for item in page_items]
        latest_qs = list(
            AcompanhamentoRequisicao.objects.filter(requisicao_id__in=page_pks)
            .order_by("requisicao_id", "-data", "-criado_em", "-pk")
            .values("requisicao_id", "atualizacao_situacao", "data")
        )
        latest_map: dict[int, dict] = {}
        for a in latest_qs:
            if a["requisicao_id"] not in latest_map:
                latest_map[a["requisicao_id"]] = a
        for item in page_items:
            item.last_acompanhamento = latest_map.get(item.pk)
    page_obj.object_list = page_items
    current_sort = request.GET.get("sort", "codigo").strip()
    current_dir = request.GET.get("dir", "desc").strip().lower()
    if current_sort not in SORTABLE_COLUMNS:
        current_sort = "codigo"
    if current_dir not in {"asc", "desc"}:
        current_dir = "desc"
    params = request.GET.copy()
    params.pop("page", None)
    pagination_pages = _pagination_pages(page_obj)
    for page in pagination_pages:
        if not page["ellipsis"]:
            page["querystring"] = _page_querystring(params, page["number"])
    sort_links: dict[str, dict[str, str | bool]] = {}
    for key in SORTABLE_COLUMNS:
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
        "page_obj": page_obj,
        "public_mode": public,
        "querystring": params.urlencode(),
        "sort_links": sort_links,
        "table_target": table_target or ("#public-results" if public else "#internal-results"),
        "table_url": reverse(table_url_name or ("public-requisicoes-table" if public else "internal-requisicoes-table")),
        "filtered_count": filtered_count,
        "total_count": total_count,
        "has_active_filters": filters_active,
        "table_count_label": format_table_count_label(filtered_count, total_count, filters_active),
        "pagination_pages": pagination_pages,
        "previous_page_querystring": (
            _page_querystring(params, page_obj.previous_page_number())
            if page_obj.has_previous()
            else ""
        ),
        "next_page_querystring": (
            _page_querystring(params, page_obj.next_page_number())
            if page_obj.has_next()
            else ""
        ),
    }


def filter_options(
    public: bool = False,
    *,
    queryset: QuerySet[Requisicao] | None = None,
    request: HttpRequest | None = None,
) -> dict[str, Any]:
    if queryset is None:
        queryset = Requisicao.objects.all()
        if public:
            queryset = queryset.filter(visivel_publicamente=True)
    if request is not None:
        return _smart_filter_options(queryset, request, public=public)
    return _basic_filter_options(queryset)
