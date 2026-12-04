from __future__ import annotations

import logging
from datetime import date
from typing import Any

from django.db.models import Max, QuerySet
from django.http import HttpRequest, HttpResponse
from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.http import require_http_methods
from django.views.generic import TemplateView

from ..domain import clean_display_text
from ..models import (
    Requisicao,
)
from apps.accounts.views import user_is_admin
from ..services import (
    control_panel_analytics,
    control_panel_macrostatus_catalog,
)
from .base import (
    _apply_request_filters,
    _basic_filter_options,
    _distinct_filter_values,
    _macrostatus_filter_catalog,
    _status_filter_catalog,
    base_queryset,
    FILTER_OPTION_DEFINITIONS,
    user_is_director,
    user_is_operator,
)

logger = logging.getLogger(__name__)


CONTROL_PANEL_SERVICE_SORTABLE_COLUMNS = ("tipo_servico", "ativas", "inativas", "total")
CONTROL_PANEL_STATUS_SORTABLE_COLUMNS = ("macrostatus", "status_sipac", "total")
CONTROL_PANEL_ANNUAL_SORTABLE_COLUMNS = ("ano", "quantidade", "orcamento_total", "dias_execucao")
CONTROL_PANEL_OLDEST_ACTIVE_SORTABLE_COLUMNS = ("codigo", "divisao", "predio", "status", "dias", "prioridade", "triagem")


def _control_panel_base_queryset() -> QuerySet[Requisicao]:
    return base_queryset(public=True)


def _control_panel_has_active_filters(request: HttpRequest) -> bool:
    for key in (
        "q",
        "divisao",
        "tipo_servico",
        "servico",
        "situacao_requisicao",
        "macrostatus",
        "status_sipac",
        "predio",
        "requisitante",
        "unidade_setor",
        "ano",
        "dias_min",
        "dias_max",
    ):
        if request.GET.get(key, "").strip():
            return True
    return False


def _control_panel_service_sort_state(request: HttpRequest) -> tuple[str, str]:
    sort = request.GET.get("service_sort", "total").strip()
    direction = request.GET.get("service_dir", "desc").strip().lower()
    if sort not in CONTROL_PANEL_SERVICE_SORTABLE_COLUMNS:
        sort = "total"
    if direction not in {"asc", "desc"}:
        direction = "desc"
    return sort, direction


def _sort_control_panel_service_groups(
    groups: list[dict[str, Any]],
    *,
    sort: str,
    direction: str,
) -> list[dict[str, Any]]:
    rows = list(groups)
    reverse = direction == "desc"
    if sort == "tipo_servico":
        rows.sort(key=lambda entry: clean_display_text(entry.get("tipo_servico", "")).lower(), reverse=reverse)
        return rows

    metric_key = "quantidade" if sort == "total" else sort
    rows.sort(key=lambda entry: clean_display_text(entry.get("tipo_servico", "")).lower())
    rows.sort(key=lambda entry: int(entry.get(metric_key) or 0), reverse=reverse)
    return rows


def _control_panel_service_sort_links(request: HttpRequest) -> dict[str, dict[str, str | bool]]:
    current_sort, current_dir = _control_panel_service_sort_state(request)
    params = request.GET.copy()
    sort_links: dict[str, dict[str, str | bool]] = {}
    for key in CONTROL_PANEL_SERVICE_SORTABLE_COLUMNS:
        sort_params = params.copy()
        next_dir = "asc"
        if current_sort == key and current_dir == "asc":
            next_dir = "desc"
        sort_params["service_sort"] = key
        sort_params["service_dir"] = next_dir
        sort_links[key] = {
            "querystring": sort_params.urlencode(),
            "active": current_sort == key,
            "direction": current_dir if current_sort == key else "",
        }
    return sort_links


def _control_panel_status_sort_state(request: HttpRequest) -> tuple[str, str]:
    sort = request.GET.get("status_sort", "").strip()
    direction = request.GET.get("status_dir", "asc").strip().lower()
    if sort not in CONTROL_PANEL_STATUS_SORTABLE_COLUMNS:
        sort = ""
    if direction not in {"asc", "desc"}:
        direction = "asc"
    return sort, direction


def _sort_control_panel_raw_status_breakdown(
    rows: list[dict[str, Any]],
    *,
    sort: str,
    direction: str,
) -> list[dict[str, Any]]:
    sorted_rows = list(rows)
    reverse = direction == "desc"
    if sort == "macrostatus":
        sorted_rows.sort(key=lambda entry: clean_display_text(entry.get("macrostatus", "")).lower(), reverse=reverse)
        return sorted_rows
    if sort == "status_sipac":
        sorted_rows.sort(key=lambda entry: clean_display_text(entry.get("label", "")).lower(), reverse=reverse)
        return sorted_rows
    if sort == "total":
        sorted_rows.sort(key=lambda entry: clean_display_text(entry.get("label", "")).lower())
        sorted_rows.sort(key=lambda entry: int(entry.get("total") or 0), reverse=reverse)
        return sorted_rows
    return sorted_rows


def _control_panel_status_sort_links(request: HttpRequest) -> dict[str, dict[str, str | bool]]:
    current_sort, current_dir = _control_panel_status_sort_state(request)
    params = request.GET.copy()
    sort_links: dict[str, dict[str, str | bool]] = {}
    for key in CONTROL_PANEL_STATUS_SORTABLE_COLUMNS:
        sort_params = params.copy()
        next_dir = "asc"
        if current_sort == key and current_dir == "asc":
            next_dir = "desc"
        sort_params["status_sort"] = key
        sort_params["status_dir"] = next_dir
        sort_links[key] = {
            "querystring": sort_params.urlencode(),
            "active": current_sort == key,
            "direction": current_dir if current_sort == key else "",
        }
    return sort_links


def _control_panel_table_sort_state(
    request: HttpRequest,
    *,
    sort_param: str,
    dir_param: str,
    allowed: tuple[str, ...],
    default_sort: str,
    default_dir: str,
) -> tuple[str, str]:
    sort = request.GET.get(sort_param, default_sort).strip()
    direction = request.GET.get(dir_param, default_dir).strip().lower()
    if sort not in allowed:
        sort = default_sort
    if direction not in {"asc", "desc"}:
        direction = default_dir
    return sort, direction


def _control_panel_table_sort_links(
    request: HttpRequest,
    *,
    allowed: tuple[str, ...],
    current_sort: str,
    current_dir: str,
    sort_param: str,
    dir_param: str,
) -> dict[str, dict[str, str | bool]]:
    params = request.GET.copy()
    sort_links: dict[str, dict[str, str | bool]] = {}
    for key in allowed:
        sort_params = params.copy()
        next_dir = "asc"
        if current_sort == key and current_dir == "asc":
            next_dir = "desc"
        sort_params[sort_param] = key
        sort_params[dir_param] = next_dir
        sort_links[key] = {
            "querystring": sort_params.urlencode(),
            "active": current_sort == key,
            "direction": current_dir if current_sort == key else "",
        }
    return sort_links


def _sort_rows_with_nullable_numeric_value(
    rows: list[Any],
    *,
    key_func,
    reverse: bool,
) -> list[Any]:
    non_null_rows = [row for row in rows if key_func(row) is not None]
    null_rows = [row for row in rows if key_func(row) is None]
    non_null_rows.sort(key=key_func, reverse=reverse)
    return non_null_rows + null_rows


def _average_non_null(values: list[Any]) -> int | None:
    numeric_values = [float(value) for value in values if value is not None]
    if not numeric_values:
        return None
    return int(round(sum(numeric_values) / len(numeric_values)))


def _sort_control_panel_annual_summary(
    rows: list[dict[str, Any]],
    *,
    sort: str,
    direction: str,
) -> list[dict[str, Any]]:
    sorted_rows = list(rows)
    reverse = direction == "desc"
    if sort == "ano":
        sorted_rows.sort(key=lambda row: int(row.get("ano") or 0), reverse=reverse)
    elif sort == "quantidade":
        sorted_rows.sort(key=lambda row: int(row.get("quantidade") or 0), reverse=reverse)
    elif sort == "orcamento_total":
        sorted_rows.sort(key=lambda row: row.get("orcamento_total") or 0, reverse=reverse)
    elif sort == "dias_execucao":
        sorted_rows = _sort_rows_with_nullable_numeric_value(
            sorted_rows,
            key_func=lambda row: row.get("dias_execucao"),
            reverse=reverse,
        )
    return sorted_rows


def _sort_control_panel_quantity_matrix(
    matrix: dict[str, Any],
    *,
    sort: str,
    direction: str,
) -> dict[str, Any]:
    years = list(matrix.get("years", []))
    sorted_rows = list(matrix.get("rows", []))
    reverse = direction == "desc"
    if sort == "divisao":
        sorted_rows.sort(key=lambda row: clean_display_text(row.get("divisao", "")).lower(), reverse=reverse)
    elif sort == "total":
        sorted_rows.sort(key=lambda row: clean_display_text(row.get("divisao", "")).lower())
        sorted_rows.sort(key=lambda row: int(row.get("total") or 0), reverse=reverse)
    elif sort.startswith("year_"):
        year_text = sort.removeprefix("year_")
        if year_text.isdigit():
            year = int(year_text)
            if year in years:
                sorted_rows.sort(key=lambda row: clean_display_text(row.get("divisao", "")).lower())
                sorted_rows.sort(
                    key=lambda row: int((row.get("years") or {}).get(year) or 0),
                    reverse=reverse,
                )
    return {
        "years": years,
        "rows": sorted_rows,
        "total_row": matrix.get("total_row", {}),
    }


def _sort_control_panel_wait_matrix(
    matrix: dict[str, Any],
    *,
    sort: str,
    direction: str,
) -> dict[str, Any]:
    years = list(matrix.get("years", []))
    sorted_rows = []
    for row in matrix.get("rows", []):
        years_map = dict(row.get("years", {}))
        row_average = _average_non_null([years_map.get(year) for year in years])
        sorted_rows.append(
            {
                **row,
                "years": years_map,
                "media": row_average,
            }
        )

    total_row_raw = dict(matrix.get("total_row", {}))
    total_years = dict(total_row_raw.get("years", {}))
    total_row = {
        **total_row_raw,
        "years": total_years,
        "media": _average_non_null([total_years.get(year) for year in years]),
    }

    reverse = direction == "desc"
    if sort == "divisao":
        sorted_rows.sort(key=lambda row: clean_display_text(row.get("divisao", "")).lower(), reverse=reverse)
    elif sort == "media":
        sorted_rows.sort(key=lambda row: clean_display_text(row.get("divisao", "")).lower())
        sorted_rows = _sort_rows_with_nullable_numeric_value(
            sorted_rows,
            key_func=lambda row: row.get("media"),
            reverse=reverse,
        )
    elif sort.startswith("year_"):
        year_text = sort.removeprefix("year_")
        if year_text.isdigit():
            year = int(year_text)
            if year in years:
                sorted_rows.sort(key=lambda row: clean_display_text(row.get("divisao", "")).lower())
                sorted_rows = _sort_rows_with_nullable_numeric_value(
                    sorted_rows,
                    key_func=lambda row: (row.get("years") or {}).get(year),
                    reverse=reverse,
                )
    return {
        "years": years,
        "rows": sorted_rows,
        "total_row": total_row,
    }


def _oldest_active_sort_value(item: Any, sort: str) -> Any:
    if sort == "codigo":
        return clean_display_text(getattr(item, "codigo", ""))
    if sort == "divisao":
        return clean_display_text(getattr(item, "divisao", ""))
    if sort == "predio":
        predio = getattr(item, "predio", None)
        if predio:
            return clean_display_text(getattr(predio, "nome", ""))
        return clean_display_text(getattr(item, "local_servico", ""))
    if sort == "status":
        return clean_display_text(getattr(item, "status_sipac_exibicao", "") or getattr(item, "status_sipac", ""))
    if sort == "dias":
        return getattr(item, "control_days", None)
    if sort == "prioridade":
        return clean_display_text(getattr(item, "prioridade_final", ""))
    if sort == "triagem":
        return getattr(item, "pk", None)
    return ""


def _sort_control_panel_oldest_active(
    rows: list[Any],
    *,
    sort: str,
    direction: str,
) -> list[Any]:
    sorted_rows = list(rows)
    reverse = direction == "desc"
    if sort in {"dias", "triagem"}:
        return _sort_rows_with_nullable_numeric_value(
            sorted_rows,
            key_func=lambda item: _oldest_active_sort_value(item, sort),
            reverse=reverse,
        )
    sorted_rows.sort(key=lambda item: clean_display_text(getattr(item, "codigo", "")).lower())
    sorted_rows.sort(
        key=lambda item: str(_oldest_active_sort_value(item, sort)).lower(),
        reverse=reverse,
    )
    return sorted_rows


def _control_panel_filtered_queryset(request: HttpRequest) -> QuerySet[Requisicao]:
    queryset = _control_panel_option_queryset(request)
    return queryset


def _control_panel_years(queryset: QuerySet[Requisicao] | None = None) -> list[int]:
    source_queryset = queryset if queryset is not None else _control_panel_base_queryset()
    years: set[int] = set()
    for ano, data_cadastro in source_queryset.values_list("ano", "data_cadastro"):
        if ano is not None:
            years.add(ano)
        elif data_cadastro:
            years.add(data_cadastro.year)
    return sorted(years)


def _control_panel_option_queryset(
    request: HttpRequest,
    *,
    exclude_keys: set[str] | None = None,
) -> QuerySet[Requisicao]:
    exclude_keys = exclude_keys or set()
    return _apply_request_filters(
        _control_panel_base_queryset(),
        request,
        public=True,
        exclude_keys=exclude_keys,
    )


def _control_panel_macrostatus_options(request: HttpRequest | None = None) -> list[dict[str, str]]:
    catalog = control_panel_macrostatus_catalog()
    if request is None:
        return catalog

    queryset = _control_panel_option_queryset(request, exclude_keys={"macrostatus"})
    return _macrostatus_filter_catalog(queryset)


def _control_panel_filters_context(request: HttpRequest | None = None) -> dict[str, Any]:
    if request is None:
        filters = _basic_filter_options(_control_panel_base_queryset())
        filters["macrostatuses"] = _control_panel_macrostatus_options()
        filters["anos"] = _control_panel_years()
        return filters

    filters: dict[str, Any] = {}
    for key in (
        "divisao",
        "tipo_servico",
        "servico",
        "situacao_requisicao",
        "status_sipac",
        "predio",
        "requisitante",
        "unidade_setor",
    ):
        definition = FILTER_OPTION_DEFINITIONS[key]
        option_queryset = _control_panel_option_queryset(request, exclude_keys={key})
        values = _distinct_filter_values(option_queryset, definition["lookup"])
        if definition.get("kind") == "status":
            filters[definition["output"]] = _status_filter_catalog(values)
        else:
            filters[definition["output"]] = values
    filters["macrostatuses"] = _control_panel_macrostatus_options(request)
    filters["anos"] = _control_panel_years(_control_panel_option_queryset(request, exclude_keys={"ano"}))
    return filters


def _control_panel_content_context(request: HttpRequest) -> dict[str, Any]:
    macrostatus = request.GET.get("macrostatus", "").strip()
    if macrostatus and macrostatus not in {item["key"] for item in control_panel_macrostatus_catalog()}:
        macrostatus = ""
    service_sort, service_dir = _control_panel_service_sort_state(request)
    status_sort, status_dir = _control_panel_status_sort_state(request)
    annual_sort, annual_dir = _control_panel_table_sort_state(
        request,
        sort_param="annual_sort",
        dir_param="annual_dir",
        allowed=CONTROL_PANEL_ANNUAL_SORTABLE_COLUMNS,
        default_sort="ano",
        default_dir="asc",
    )
    oldest_sort, oldest_dir = _control_panel_table_sort_state(
        request,
        sort_param="oldest_sort",
        dir_param="oldest_dir",
        allowed=CONTROL_PANEL_OLDEST_ACTIVE_SORTABLE_COLUMNS,
        default_sort="dias",
        default_dir="desc",
    )

    control_panel_return_url = reverse("public-control-panel")
    current_query = request.GET.urlencode()
    if current_query:
        control_panel_return_url = f"{control_panel_return_url}?{current_query}"

    filtered_queryset = _control_panel_filtered_queryset(request)
    analytics = control_panel_analytics(
        filtered_queryset,
        macrostatus_filter=macrostatus,
        include_internal=user_is_operator(request) or user_is_director(request) or user_is_admin(request),
        years=_control_panel_years(filtered_queryset),
    )
    analytics["service_groups"] = _sort_control_panel_service_groups(
        analytics.get("service_groups", []),
        sort=service_sort,
        direction=service_dir,
    )
    analytics["raw_status_breakdown"] = _sort_control_panel_raw_status_breakdown(
        analytics.get("raw_status_breakdown", []),
        sort=status_sort,
        direction=status_dir,
    )
    analytics["annual_summary"] = _sort_control_panel_annual_summary(
        analytics.get("annual_summary", []),
        sort=annual_sort,
        direction=annual_dir,
    )

    quantity_matrix = analytics.get("division_year_quantity_matrix", {})
    quantity_years = list(quantity_matrix.get("years", []))
    quantity_year_sort_keys = {year: f"year_{year}" for year in quantity_years}
    quantity_allowed = ("divisao", *tuple(quantity_year_sort_keys.values()), "total")
    quantity_sort, quantity_dir = _control_panel_table_sort_state(
        request,
        sort_param="qty_matrix_sort",
        dir_param="qty_matrix_dir",
        allowed=quantity_allowed,
        default_sort="total",
        default_dir="desc",
    )
    analytics["division_year_quantity_matrix"] = _sort_control_panel_quantity_matrix(
        quantity_matrix,
        sort=quantity_sort,
        direction=quantity_dir,
    )

    wait_matrix = analytics.get("division_year_wait_matrix", {})
    wait_years = list(wait_matrix.get("years", []))
    wait_year_sort_keys = {year: f"year_{year}" for year in wait_years}
    wait_allowed = ("divisao", *tuple(wait_year_sort_keys.values()), "media")
    wait_sort, wait_dir = _control_panel_table_sort_state(
        request,
        sort_param="wait_matrix_sort",
        dir_param="wait_matrix_dir",
        allowed=wait_allowed,
        default_sort="divisao",
        default_dir="asc",
    )
    analytics["division_year_wait_matrix"] = _sort_control_panel_wait_matrix(
        wait_matrix,
        sort=wait_sort,
        direction=wait_dir,
    )

    internal_triage = analytics.get("internal_triage")
    if isinstance(internal_triage, dict):
        internal_triage["oldest_active"] = _sort_control_panel_oldest_active(
            internal_triage.get("oldest_active", []),
            sort=oldest_sort,
            direction=oldest_dir,
        )
        analytics["internal_triage"] = internal_triage

    annual_sort_links = _control_panel_table_sort_links(
        request,
        allowed=CONTROL_PANEL_ANNUAL_SORTABLE_COLUMNS,
        current_sort=annual_sort,
        current_dir=annual_dir,
        sort_param="annual_sort",
        dir_param="annual_dir",
    )
    quantity_matrix_sort_links = _control_panel_table_sort_links(
        request,
        allowed=quantity_allowed,
        current_sort=quantity_sort,
        current_dir=quantity_dir,
        sort_param="qty_matrix_sort",
        dir_param="qty_matrix_dir",
    )
    wait_matrix_sort_links = _control_panel_table_sort_links(
        request,
        allowed=wait_allowed,
        current_sort=wait_sort,
        current_dir=wait_dir,
        sort_param="wait_matrix_sort",
        dir_param="wait_matrix_dir",
    )
    oldest_active_sort_links = _control_panel_table_sort_links(
        request,
        allowed=CONTROL_PANEL_OLDEST_ACTIVE_SORTABLE_COLUMNS,
        current_sort=oldest_sort,
        current_dir=oldest_dir,
        sort_param="oldest_sort",
        dir_param="oldest_dir",
    )

    analytics.update(
        {
            "is_internal_viewer": user_is_operator(request) or user_is_director(request) or user_is_admin(request),
            "has_active_filters": _control_panel_has_active_filters(request),
            "control_panel_return_url": control_panel_return_url,
            "control_panel_content_url": reverse("public-control-panel-content"),
            "service_sort_links": _control_panel_service_sort_links(request),
            "status_sort_links": _control_panel_status_sort_links(request),
            "annual_sort_links": annual_sort_links,
            "quantity_matrix_sort_links": quantity_matrix_sort_links,
            "quantity_matrix_sort_links_by_year": {
                year: quantity_matrix_sort_links.get(key, {})
                for year, key in quantity_year_sort_keys.items()
            },
            "wait_matrix_sort_links": wait_matrix_sort_links,
            "wait_matrix_sort_links_by_year": {
                year: wait_matrix_sort_links.get(key, {})
                for year, key in wait_year_sort_keys.items()
            },
            "oldest_active_sort_links": oldest_active_sort_links,
            "selected_macrostatus_label": next(
                (
                    item["label"]
                    for item in control_panel_macrostatus_catalog()
                    if item["key"] == macrostatus
                ),
                "",
            ),
        }
    )
    return analytics


def _control_panel_shell_context(request: HttpRequest) -> dict[str, Any]:
    return {
        "filters": _control_panel_filters_context(request),
        "control_panel_shell_url": reverse("public-control-panel-shell"),
        **_control_panel_content_context(request),
    }


class PublicControlPanelView(TemplateView):
    template_name = "tracker/public_control_panel.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        ultima_atualizacao = Requisicao.objects.aggregate(Max("atualizado_em"))["atualizado_em__max"]
        context.update(
            {
                "today": date.today(),
                "ultima_atualizacao": ultima_atualizacao,
                **_control_panel_shell_context(self.request),
            }
        )
        return context


@require_http_methods(["GET"])
def public_control_panel_content(request: HttpRequest) -> HttpResponse:
    return render(request, "tracker/_public_control_panel_content.html", _control_panel_content_context(request))


@require_http_methods(["GET"])
def public_control_panel_shell(request: HttpRequest) -> HttpResponse:
    return render(request, "tracker/_public_control_panel_shell.html", _control_panel_shell_context(request))
