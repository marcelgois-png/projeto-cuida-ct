from __future__ import annotations

import logging
from datetime import date
from typing import Any

from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import HttpRequest, HttpResponse
from django.shortcuts import render
from django.views.decorators.http import require_http_methods
from django.views.generic import DetailView, TemplateView

from ..models import (
    Requisicao,
)
from ..services import (
    calculate_execution_days,
    climatization_investment_for_queryset,
    metrics_for_queryset,
    service_panel_for_queryset,
    status_sipac_display,
)
from .base import (
    acompanhamento_prefetch,
    base_queryset,
    filter_options,
    filtered_queryset,
    table_context,
)

logger = logging.getLogger(__name__)


# ── Hub de seleção de módulo ──────────────────────────────────────────────────

class HubModuloView(LoginRequiredMixin, TemplateView):
    template_name = "tracker/hub_modulo.html"

    def get_context_data(self, **kwargs: Any) -> dict[str, Any]:
        ctx = super().get_context_data(**kwargs)
        ctx["modulo_processos_disponivel"] = True
        return ctx


def _processos_metrics() -> dict:
    """Métricas de processos para o painel público."""
    try:
        from apps.processos.views.publico import public_processos_metrics
        return public_processos_metrics()
    except Exception:
        return {"enviados": 0, "ativos": 0, "executados": 0, "investimento": 0}


def _public_dashboard_context(request: HttpRequest) -> dict[str, Any]:
    queryset = filtered_queryset(request, public=True)
    selected_divisao = request.GET.get("divisao", "").strip()
    metrics = metrics_for_queryset(queryset)
    metrics["investimento_requisicoes"] = climatization_investment_for_queryset(queryset)
    return {
        "metrics": metrics,
        "service_panel": service_panel_for_queryset(queryset, selected_divisao=selected_divisao),
        "filters": filter_options(public=True, request=request, queryset=base_queryset(public=True)),
        **table_context(request, public=True),
        "processos_metrics": _processos_metrics(),
        "modulo_processos_disponivel": True,
        "today": date.today(),
    }


def _home_consulta_req_context(request: HttpRequest) -> dict[str, Any]:
    return {
        "filters": filter_options(public=True, request=request, queryset=base_queryset(public=True)),
        **table_context(
            request,
            public=True,
            table_target="#home-consulta-area",
            table_url_name="home-consulta-req",
            page_size=100,
        ),
    }


class PublicDashboardView(TemplateView):
    template_name = "tracker/public_dashboard.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update(_public_dashboard_context(self.request))
        return context


class PublicRequisicaoDetailView(DetailView):
    model = Requisicao
    template_name = "tracker/public_requisicao_detail.html"

    def get_queryset(self):
        return (
            Requisicao.objects.filter(visivel_publicamente=True)
            .select_related("predio", "solicitante")
            .prefetch_related(acompanhamento_prefetch())
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["today"] = date.today()
        context["status_sipac_exibicao"] = status_sipac_display(self.object.status_sipac)
        context["dias_para_execucao"] = calculate_execution_days(self.object)
        context["acompanhamentos"] = self.object.acompanhamentos.all()
        return context


@require_http_methods(["GET"])
def public_requisicoes_table(request: HttpRequest) -> HttpResponse:
    return render(request, "tracker/_requisicoes_table.html", table_context(request, public=True))


@require_http_methods(["GET"])
def public_dashboard_panel(request: HttpRequest) -> HttpResponse:
    return render(request, "tracker/_public_dashboard_panel.html", _public_dashboard_context(request))


@require_http_methods(["GET"])
def home_consulta_req(request: HttpRequest) -> HttpResponse:
    return render(request, "tracker/_public_home_consulta_req.html", _home_consulta_req_context(request))
