from __future__ import annotations

from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, render
from django.views.generic import ListView

from ..models import Processo
from .base import (
    _apply_filters,
    _az_rank_expression,
    _opcoes_filtros,
)


# ── Priorização A-Z ───────────────────────────────────────────────────────────

class PriorizacaoAZView(LoginRequiredMixin, ListView):
    model = Processo
    template_name = "processos/priorizacao_az.html"
    context_object_name = "processos"

    def base_queryset(self):
        return (
            Processo.objects
            .filter(status__ativo=True)
            .exclude(situacao_sipac__nome__iexact="ARQUIVADO")
            .select_related("status", "situacao_sipac", "predio", "tipo_ambiente")
            .annotate(_az_rank=_az_rank_expression())
            .order_by("_az_rank", "-data_abertura")
        )

    def get_queryset(self):
        return _apply_filters(self.base_queryset(), self.request.GET)

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx.update(_opcoes_filtros(self.base_queryset(), self.request.GET))
        ctx["filtros"] = self.request.GET
        return ctx


def priorizacao_az_update(request, pk):
    """HTMX: salva a classificacao A-Z e retorna a celula atualizada."""
    processo = get_object_or_404(Processo, pk=pk)

    if request.method == "POST":
        val = request.POST.get("classificacao_az", "").upper().strip()
        if val not in {"", "A", "B", "C", "D", "E"}:
            return HttpResponse('<span class="text-danger small">Valor invalido</span>', status=422)
        processo.classificacao_az = val
        processo.save(update_fields=["classificacao_az", "atualizado_em"])

    return render(request, "processos/_priorizacao_az_cell.html", {"proc": processo})
