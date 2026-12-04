from __future__ import annotations

import logging
from datetime import date
from typing import Any

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import QuerySet
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.urls import reverse
from django.views.decorators.http import require_http_methods
from django.views.generic import TemplateView

from ..models import (
    AcompanhamentoRequisicao,
    EncaminhamentoDiretor,
    Requisicao,
)
from .base import (
    base_queryset,
    DirectorRequiredMixin,
    filter_options,
    filtered_queryset,
    format_table_count_label,
    has_active_filters,
    user_is_director,
    user_is_operator,
)

logger = logging.getLogger(__name__)


def _internal_decisoes_context(request: HttpRequest) -> dict[str, Any]:
    queryset = _director_pending_queryset(request)
    decision_query = request.GET.urlencode()
    decisoes_return_url = reverse("internal-decisoes")
    if decision_query:
        decisoes_return_url = f"{decisoes_return_url}?{decision_query}"
    pending_filtered_count = queryset.count()
    pending_total_count = _director_pending_queryset().count()
    filters_active = has_active_filters(request)
    return {
        "filters": filter_options(request=request, queryset=_director_pending_queryset()),
        "pending_requests": queryset,
        "decisoes_return_url": decisoes_return_url,
        "forward_options": _director_forward_options(),
        "total_pending": pending_total_count,
        "pending_filtered_count": pending_filtered_count,
        "pending_has_active_filters": filters_active,
        "pending_count_label": format_table_count_label(
            pending_filtered_count,
            pending_total_count,
            filters_active,
        ),
    }


class InternalDecisoesView(DirectorRequiredMixin, TemplateView):
    template_name = "tracker/internal_decisoes.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        self.request.GET = self.request.GET.copy()
        context.update(_internal_decisoes_context(self.request))
        return context


class InternalEncaminhamentosView(DirectorRequiredMixin, TemplateView):
    template_name = "tracker/internal_encaminhamentos.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update(
            {
                "encaminhamentos": EncaminhamentoDiretor.objects.select_related("diretor").prefetch_related(
                    "requisicoes__predio",
                    "requisicoes__solicitante",
                ),
                "total_encaminhamentos": EncaminhamentoDiretor.objects.count(),
            }
        )
        return context


@login_required
@require_http_methods(["POST"])
def internal_cancel_encaminhamento(request: HttpRequest, pk: int) -> HttpResponse:
    if not user_is_director(request):
        raise Http404

    encaminhamento = get_object_or_404(
        EncaminhamentoDiretor.objects.prefetch_related("requisicoes"),
        pk=pk,
    )
    requisicoes = list(encaminhamento.requisicoes.all())
    quantidade = len(requisicoes)
    numero = encaminhamento.numero

    with transaction.atomic():
        if requisicoes:
            Requisicao.objects.filter(pk__in=[item.pk for item in requisicoes]).update(
                status_processo_diretor=Requisicao.StatusProcessoDiretor.AGUARDANDO_DECISAO,
                observacao_diretor="",
                atualizado_em=timezone.now(),
            )
            for requisicao in requisicoes:
                AcompanhamentoRequisicao.objects.create(
                    requisicao=requisicao,
                    data=date.today(),
                    atualizacao_situacao=(
                        f"Encaminhamento do diretor #{numero} cancelado. "
                        "Requisi\u00e7\u00e3o devolvida para a fila de decis\u00f5es."
                    ),
                    usuario=request.user,
                )
        encaminhamento.delete()

    label = "requisição" if quantidade == 1 else "requisições"
    messages.warning(
        request,
        f"Encaminhamento #{numero} cancelado. {quantidade} {label} para Decis\u00f5es de Processo.",
    )
    return redirect("internal-encaminhamentos")


def _director_pending_queryset(request: HttpRequest | None = None) -> QuerySet[Requisicao]:
    if request is None:
        return base_queryset(public=False).filter(
            status_processo_diretor=Requisicao.StatusProcessoDiretor.AGUARDANDO_DECISAO
        )
    return filtered_queryset(request, public=False).filter(
        status_processo_diretor=Requisicao.StatusProcessoDiretor.AGUARDANDO_DECISAO
    )


def _director_decision_definition(decisao: str) -> dict[str, str] | None:
    mapping = {
        "abrir_processo": {
            "status": Requisicao.StatusProcessoDiretor.AUTORIZADO,
            "tipo": EncaminhamentoDiretor.Tipo.ABRIR_PROCESSO,
            "label": "Abrir processo",
            "badge_class": "badge-success-soft",
            "button_class": "btn-success",
            "button_icon": "bi-check-lg",
            "button_label": "Gerar encaminhamento",
            "title": "Encaminhamento para abertura de processo",
        },
        "encerrar_requisicao": {
            "status": Requisicao.StatusProcessoDiretor.NEGADO,
            "tipo": EncaminhamentoDiretor.Tipo.ENCERRAR_REQUISICAO,
            "label": "Encerrar requisi\u00e7\u00e3o",
            "badge_class": "badge-danger-soft",
            "button_class": "btn-danger",
            "button_icon": "bi-x-lg",
            "button_label": "Gerar encaminhamento",
            "title": "Encaminhamento para encerramento da requisi\u00e7\u00e3o",
        },
        "inspecionar_in_loco": {
            "status": Requisicao.StatusProcessoDiretor.INSPECAO_IN_LOCO,
            "tipo": EncaminhamentoDiretor.Tipo.INSPECIONAR_IN_LOCO,
            "label": "Inspecionar in loco",
            "badge_class": "badge-primary-soft",
            "button_class": "btn-primary",
            "button_icon": "bi-geo-alt",
            "button_label": "Gerar encaminhamento",
            "title": "Encaminhamento para inspeção in loco",
        },
    }
    return mapping.get(decisao)


def _director_forward_options() -> list[dict[str, str]]:
    return [
        {"value": "abrir_processo", "label": "Abrir Processo"},
        {"value": "encerrar_requisicao", "label": "Encerrar"},
        {"value": "inspecionar_in_loco", "label": "Inspecionar in loco"},
    ]


def _render_director_forward_modal(
    request: HttpRequest,
    *,
    requisicoes: list[Requisicao],
    decisao: str,
    orientacoes: str = "",
    form_error: str = "",
    status: int = 200,
) -> HttpResponse:
    decision_definition = _director_decision_definition(decisao)
    if decision_definition is None:
        return HttpResponse("Encaminhamento invalido.", status=400)
    return render(
        request,
        "tracker/_decisoes_encaminhamento_modal.html",
        {
            "selected_requisicoes": requisicoes,
            "decisao": decisao,
            "decision_definition": decision_definition,
            "orientacoes": orientacoes,
            "form_error": form_error,
            "today": date.today(),
        },
        status=status,
    )


@login_required
@require_http_methods(["GET"])
def internal_decisoes_table(request: HttpRequest) -> HttpResponse:
    if not user_is_director(request):
        raise Http404
    request.GET = request.GET.copy()
    return render(request, "tracker/_decisoes_pending_table.html", _internal_decisoes_context(request))


@login_required
@require_http_methods(["GET"])
def internal_decisoes_panel(request: HttpRequest) -> HttpResponse:
    if not user_is_director(request):
        raise Http404
    request.GET = request.GET.copy()
    return render(request, "tracker/_internal_decisoes_panel.html", _internal_decisoes_context(request))


@login_required
@require_http_methods(["POST"])
def internal_decision_forward_preview(request: HttpRequest) -> HttpResponse:
    if not user_is_director(request):
        raise Http404

    ids = request.POST.getlist("requisicao_ids")
    decisao = request.POST.get("decisao", "").strip()
    requisicoes = list(
        _director_pending_queryset().filter(id__in=ids).select_related("predio", "solicitante").order_by("-ano", "-numero")
    )
    if not requisicoes:
        return HttpResponse("Selecione ao menos uma requisi\u00e7\u00e3o para encaminhar.", status=400)
    if _director_decision_definition(decisao) is None:
        return HttpResponse("Selecione um tipo de encaminhamento valido.", status=400)
    return _render_director_forward_modal(request, requisicoes=requisicoes, decisao=decisao)


@login_required
@require_http_methods(["POST"])
def internal_bulk_decide_process(request: HttpRequest) -> HttpResponse:
    if not user_is_director(request):
        raise Http404

    ids = request.POST.getlist("requisicao_ids")
    decisao = request.POST.get("decisao", "").strip()
    orientacoes = request.POST.get("orientacoes", "").strip()
    decision_definition = _director_decision_definition(decisao)
    requisicoes = list(
        _director_pending_queryset().filter(id__in=ids).select_related("predio", "solicitante").order_by("-ano", "-numero")
    )

    if not requisicoes:
        messages.error(request, "Selecione ao menos uma requisi\u00e7\u00e3o para encaminhar.")
        return redirect("internal-decisoes")
    if decision_definition is None:
        return _render_director_forward_modal(
            request,
            requisicoes=requisicoes,
            decisao=decisao,
            orientacoes=orientacoes,
            form_error="Selecione um tipo de encaminhamento valido.",
        )
    if not orientacoes:
        return _render_director_forward_modal(
            request,
            requisicoes=requisicoes,
            decisao=decisao,
            orientacoes=orientacoes,
            form_error="Explique as orientacoes do diretor para o Operador antes de salvar.",
        )

    with transaction.atomic():
        encaminhamento = EncaminhamentoDiretor.objects.create(
            tipo=decision_definition["tipo"],
            orientacoes=orientacoes,
            diretor=request.user,
        )
        encaminhamento.requisicoes.add(*requisicoes)
        Requisicao.objects.filter(pk__in=[item.pk for item in requisicoes]).update(
            status_processo_diretor=decision_definition["status"],
            observacao_diretor=orientacoes,
            atualizado_em=timezone.now(),
        )
        for requisicao in requisicoes:
            AcompanhamentoRequisicao.objects.create(
                requisicao=requisicao,
                data=date.today(),
                atualizacao_situacao=(
                    f"Encaminhamento do diretor #{encaminhamento.numero}: "
                    f"{decision_definition['label']}. {orientacoes}"
                ),
                usuario=request.user,
            )

    quantidade = len(requisicoes)
    label = "requisição" if quantidade == 1 else "requisições"
    messages.success(
        request,
        f"Encaminhamento #{encaminhamento.numero} registrado para {quantidade} {label}.",
    )

    if request.headers.get("HX-Request") == "true":
        response = HttpResponse(status=204)
        response["HX-Refresh"] = "true"
        return response
    return redirect("internal-encaminhamentos")


def _prepare_bulk_decision_requisicoes(
    requisicoes: list[Requisicao],
    *,
    acompanhamento_values: dict[int, str] | None = None,
    missing_ids: set[int] | None = None,
) -> list[Requisicao]:
    acompanhamento_values = acompanhamento_values or {}
    missing_ids = missing_ids or set()

    for requisicao in requisicoes:
        acompanhamentos = list(requisicao.acompanhamentos.all())
        requisicao.bulk_acompanhamento_value = acompanhamento_values.get(requisicao.pk, "")
        requisicao.bulk_missing = requisicao.pk in missing_ids
        requisicao.ultimo_acompanhamento = acompanhamentos[-1] if acompanhamentos else None

    return requisicoes


@login_required
@require_http_methods(["POST"])
def internal_bulk_decisions_preview(request: HttpRequest) -> HttpResponse:
    if not user_is_operator(request):
        raise Http404

    ids = request.POST.getlist("requisicao_ids")
    requisicoes = _prepare_bulk_decision_requisicoes(
        list(
            Requisicao.objects.filter(id__in=ids)
            .select_related("predio", "solicitante")
            .prefetch_related("acompanhamentos")
            .order_by("-ano", "-numero")
        )
    )

    if not requisicoes:
        return HttpResponse("Selecione ao menos uma requisição para encaminhar.", status=400)

    return render(
        request,
        "tracker/_bulk_decisions_preview.html",
        {
            "selected_requisicoes": requisicoes,
            "today": date.today(),
        },
    )


@login_required
@require_http_methods(["POST"])
def internal_bulk_decisions(request: HttpRequest) -> HttpResponse:
    if not user_is_operator(request):
        raise Http404

    ids = request.POST.getlist("requisicao_ids")
    is_htmx_request = request.headers.get("HX-Request") == "true"
    requisicoes = list(
        Requisicao.objects.filter(id__in=ids)
        .select_related("predio", "solicitante")
        .prefetch_related("acompanhamentos")
        .order_by("-ano", "-numero")
    )
    if not requisicoes:
        messages.error(request, "Selecione ao menos uma requisição.")
        return redirect("internal-lista")

    justificativas: dict[int, str] = {}
    faltantes: list[Requisicao] = []
    for requisicao in requisicoes:
        texto = request.POST.get(f"acompanhamento_{requisicao.pk}", "").strip()
        justificativas[requisicao.pk] = texto
        if not texto:
            faltantes.append(requisicao)

    if faltantes:
        requisicoes = _prepare_bulk_decision_requisicoes(
            requisicoes,
            acompanhamento_values=justificativas,
            missing_ids={item.pk for item in faltantes},
        )
        return render(
            request,
            "tracker/_bulk_decisions_preview.html",
            {
                "selected_requisicoes": requisicoes,
                "today": date.today(),
                "form_error": "Explique o motivo do encaminhamento para todas as requisições selecionadas.",
            },
            status=200 if is_htmx_request else 400,
        )

    for requisicao in requisicoes:
        requisicao.status_processo_diretor = Requisicao.StatusProcessoDiretor.AGUARDANDO_DECISAO
        requisicao.save()
        AcompanhamentoRequisicao.objects.create(
            requisicao=requisicao,
            data=date.today(),
            atualizacao_situacao=f"Encaminhada para Direção: {justificativas[requisicao.pk]}",
            usuario=request.user,
        )

    messages.success(request, f"{len(requisicoes)} requisições encaminhadas para análise do diretor.")
    if is_htmx_request:
        response = HttpResponse(status=204)
        response["HX-Refresh"] = "true"
        return response
    return redirect("internal-lista")
