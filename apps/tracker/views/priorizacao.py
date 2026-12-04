from __future__ import annotations

import logging
from typing import Any

from django.contrib.auth.decorators import login_required
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, render
from django.views.decorators.http import require_http_methods
from django.views.generic import TemplateView

from ..models import (
    Empresa,
    GUTParametro,
    Requisicao,
)
from .base import (
    base_queryset,
    filter_options,
    format_table_count_label,
    OperatorRequiredMixin,
    table_context,
    user_is_operator,
)

logger = logging.getLogger(__name__)


def _internal_priorizacao_context(request: HttpRequest) -> dict[str, Any]:
    request.GET = request.GET.copy()
    request.GET["force_active"] = "true"
    table_data = table_context(request, public=False)
    total_active = Requisicao.objects.filter(situacao_requisicao__iexact="Ativa").count()
    gut_options = {
        "gravidade": GUTParametro.objects.filter(tipo=GUTParametro.Tipo.GRAVIDADE),
        "urgencia": GUTParametro.objects.filter(tipo=GUTParametro.Tipo.URGENCIA),
        "tendencia": GUTParametro.objects.filter(tipo=GUTParametro.Tipo.TENDENCIA),
    }
    return {
        "filters": filter_options(
            public=False,
            request=request,
            queryset=base_queryset(public=False).filter(situacao_requisicao__iexact="Ativa"),
        ),
        "gut_options": gut_options,
        "empresas_list": Empresa.objects.filter(ativa=True),
        "total_active": total_active,
        "priorizacao_count_label": format_table_count_label(
            table_data["filtered_count"],
            total_active,
            table_data["has_active_filters"],
        ),
        **table_data,
    }


class InternalPriorizacaoView(OperatorRequiredMixin, TemplateView):
    template_name = "tracker/internal_priorizacao.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update(_internal_priorizacao_context(self.request))
        return context


class InternalVisitasView(OperatorRequiredMixin, TemplateView):
    template_name = "tracker/internal_visitas.html"


@login_required
@require_http_methods(["GET"])
def internal_priorizacao_table(request: HttpRequest) -> HttpResponse:
    if not user_is_operator(request):
        raise Http404
    return render(request, "tracker/_priorizacao_table.html", _internal_priorizacao_context(request))


@login_required
@require_http_methods(["GET"])
def internal_priorizacao_panel(request: HttpRequest) -> HttpResponse:
    if not user_is_operator(request):
        raise Http404
    return render(request, "tracker/_internal_priorizacao_panel.html", _internal_priorizacao_context(request))


@login_required
@require_http_methods(["POST"])
def priorizacao_bulk_assign_empresa(request):
    if not user_is_operator(request):
        raise Http404
        
    ids = request.POST.getlist("requisicao_ids")
    empresa_nome = request.POST.get("empresa_nome", "").strip()
    
    if ids and empresa_nome:
        if empresa_nome == "none":
            empresa_nome = ""
        Requisicao.objects.filter(id__in=ids).update(empresa=empresa_nome)
        
    response = HttpResponse()
    response["HX-Trigger"] = "refreshTable"
    return response


@login_required
@require_http_methods(["POST"])
def update_requisicao_gut(request, pk):
    if not user_is_operator(request):
        raise Http404
        
    requisicao = get_object_or_404(Requisicao, pk=pk)
    field = request.POST.get("field")
    value = request.POST.get("value")
    
    if field in ["gravidade", "urgencia", "tendencia", "empresa"]:
        setattr(requisicao, field, value)
        
        if field in ["gravidade", "urgencia", "tendencia"]:
            # Calculate new GUT score
            try:
                g_obj = GUTParametro.objects.filter(tipo=GUTParametro.Tipo.GRAVIDADE, descricao=requisicao.gravidade).first()
                u_obj = GUTParametro.objects.filter(tipo=GUTParametro.Tipo.URGENCIA, descricao=requisicao.urgencia).first()
                t_obj = GUTParametro.objects.filter(tipo=GUTParametro.Tipo.TENDENCIA, descricao=requisicao.tendencia).first()
                
                g_val = g_obj.valor if g_obj else 0
                u_val = u_obj.valor if u_obj else 0
                t_val = t_obj.valor if t_obj else 0
                
                requisicao.gut_score = g_val * u_val * t_val
            except Exception:
                pass
            
        requisicao.save()
        
    gut_options = {
        "gravidade": GUTParametro.objects.filter(tipo=GUTParametro.Tipo.GRAVIDADE),
        "urgencia": GUTParametro.objects.filter(tipo=GUTParametro.Tipo.URGENCIA),
        "tendencia": GUTParametro.objects.filter(tipo=GUTParametro.Tipo.TENDENCIA),
    }
    
    return render(request, "tracker/_priorizacao_row.html", {
        "item": requisicao,
        "gut_options": gut_options,
        "empresas_list": Empresa.objects.filter(ativa=True)
    })
