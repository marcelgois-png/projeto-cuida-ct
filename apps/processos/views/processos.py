from __future__ import annotations

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse, reverse_lazy
from django.views.decorators.http import require_http_methods
from django.views.generic import CreateView, DetailView, ListView, TemplateView, UpdateView

from ..forms import (
    AcompanhamentoProcessoFormSet,
    InteressadoProcessoFormSet,
    ProcessoForm,
)
from ..models import AcompanhamentoProcesso, Processo
from apps.tracker.models import EncaminhamentoDiretor
from .base import (
    _apply_filters,
    _marcar_requisicoes_convertidas_em_processo,
    _opcoes_filtros,
)


# ── Lista ─────────────────────────────────────────────────────────────────────

class ProcessosListaView(LoginRequiredMixin, ListView):
    model = Processo
    template_name = "processos/lista.html"
    context_object_name = "processos"
    paginate_by = None

    def base_queryset(self):
        return (
            Processo.objects
            .select_related("status", "predio", "tipo_ambiente")
            .order_by("-data_abertura", "numero_processo")
        )

    def get_queryset(self):
        return _apply_filters(self.base_queryset(), self.request.GET)

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx.update(_opcoes_filtros(self.base_queryset(), self.request.GET))
        ctx["total"] = self.object_list.count()
        ctx["filtros"] = self.request.GET
        return ctx


# ── Cadastro ──────────────────────────────────────────────────────────────────

class ProcessosCadastroPainelView(LoginRequiredMixin, TemplateView):
    template_name = "processos/cadastro_painel.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["metrics"] = {
            "total": Processo.objects.count(),
            "ativos": Processo.objects.filter(data_conclusao__isnull=True, data_arquivamento__isnull=True).count(),
            "executados": Processo.objects.filter(data_conclusao__isnull=False).count(),
            "arquivados": Processo.objects.filter(data_arquivamento__isnull=False).count(),
        }
        ctx["ultimos_processos"] = (
            Processo.objects
            .select_related("status", "predio")
            .order_by("-criado_em", "-data_abertura", "numero_processo")[:5]
        )
        return ctx


class ProcessoCadastroView(LoginRequiredMixin, CreateView):
    model = Processo
    form_class = ProcessoForm
    template_name = "processos/cadastro.html"
    success_url = reverse_lazy("processos:lista")

    def _get_encaminhamento_origem(self):
        encaminhamento_id = (
            self.request.POST.get("encaminhamento_diretor")
            or self.request.GET.get("encaminhamento")
            or ""
        )
        if not str(encaminhamento_id).isdigit():
            return None
        return get_object_or_404(
            EncaminhamentoDiretor.objects.prefetch_related("requisicoes"),
            pk=encaminhamento_id,
            tipo=EncaminhamentoDiretor.Tipo.ABRIR_PROCESSO,
        )

    def _get_interessado_formset(self):
        kwargs = {"instance": getattr(self, "object", None)}
        if self.request.method in {"POST", "PUT"}:
            kwargs["data"] = self.request.POST
        return InteressadoProcessoFormSet(**kwargs)

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx.setdefault("interessado_formset", self._get_interessado_formset())
        ctx["encaminhamento_origem"] = self._get_encaminhamento_origem()
        return ctx

    def post(self, request, *args, **kwargs):
        self.object = None
        form = self.get_form()
        interessado_formset = self._get_interessado_formset()
        if form.is_valid() and interessado_formset.is_valid():
            return self._forms_valid(form, interessado_formset)
        messages.error(self.request, "Corrija os erros abaixo antes de salvar.")
        return self.render_to_response(
            self.get_context_data(form=form, interessado_formset=interessado_formset)
        )

    def _forms_valid(self, form, interessado_formset):
        encaminhamento_origem = self._get_encaminhamento_origem()
        with transaction.atomic():
            self.object = form.save(commit=False)
            if encaminhamento_origem:
                self.object.encaminhamento_diretor = encaminhamento_origem
            self.object.save()
            form.save_m2m()
            if encaminhamento_origem:
                requisicoes_convertidas = list(encaminhamento_origem.requisicoes.all())
                self.object.requisicoes.add(*requisicoes_convertidas)
                _marcar_requisicoes_convertidas_em_processo(
                    requisicoes_convertidas,
                    self.object,
                    self.request.user,
                )
            interessado_formset.instance = self.object
            interessado_formset.save()
        messages.success(self.request, f"Processo {self.object.numero_processo} cadastrado com sucesso.")
        return redirect(self.get_success_url())

    def form_invalid(self, form):
        messages.error(self.request, "Corrija os erros abaixo antes de salvar.")
        return super().form_invalid(form)


# ── Edição ────────────────────────────────────────────────────────────────────

class ProcessoEdicaoView(LoginRequiredMixin, UpdateView):
    model = Processo
    form_class = ProcessoForm
    template_name = "processos/cadastro.html"

    def get_success_url(self):
        return reverse_lazy("processos:detalhe", kwargs={"pk": self.object.pk})

    def _get_interessado_formset(self):
        kwargs = {"instance": self.object}
        if self.request.method in {"POST", "PUT"}:
            kwargs["data"] = self.request.POST
        return InteressadoProcessoFormSet(**kwargs)

    def _acompanhamento_qs(self):
        return AcompanhamentoProcesso.objects.filter(
            processo=self.object
        ).select_related("usuario").order_by("data", "criado_em", "pk")

    def _get_acompanhamento_formset(self):
        kwargs = {"instance": self.object, "queryset": self._acompanhamento_qs()}
        if self.request.method in {"POST", "PUT"}:
            kwargs["data"] = self.request.POST
        return AcompanhamentoProcessoFormSet(**kwargs)

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx.setdefault("interessado_formset", self._get_interessado_formset())
        ctx.setdefault("acompanhamento_formset", self._get_acompanhamento_formset())
        return ctx

    def post(self, request, *args, **kwargs):
        self.object = self.get_object()
        form = self.get_form()
        interessado_formset = self._get_interessado_formset()
        acompanhamento_formset = self._get_acompanhamento_formset()
        if form.is_valid() and interessado_formset.is_valid() and acompanhamento_formset.is_valid():
            return self._forms_valid(form, interessado_formset, acompanhamento_formset)
        return self.render_to_response(
            self.get_context_data(
                form=form,
                interessado_formset=interessado_formset,
                acompanhamento_formset=acompanhamento_formset,
            )
        )

    def _forms_valid(self, form, interessado_formset, acompanhamento_formset):
        saving_comment = "save_acompanhamento" in self.request.POST
        with transaction.atomic():
            self.object = form.save()
            interessado_formset.instance = self.object
            interessado_formset.save()
            acompanhamento_formset.instance = self.object
            for acomp in acompanhamento_formset.save(commit=False):
                is_new = acomp.pk is None
                acomp.processo = self.object
                if is_new and self.request.user.is_authenticated:
                    acomp.usuario = self.request.user
                acomp.save()
        if saving_comment:
            url = reverse("processos:edicao", kwargs={"pk": self.object.pk})
            return redirect(f"{url}#acompanhamento-section")
        messages.success(self.request, f"Processo {self.object.numero_processo} atualizado.")
        return redirect(self.get_success_url())


# ── Detalhe ───────────────────────────────────────────────────────────────────

class ProcessoDetalheView(LoginRequiredMixin, DetailView):
    model = Processo
    template_name = "processos/detalhe.html"
    context_object_name = "processo"

    def get_queryset(self):
        return (
            Processo.objects
            .select_related("status", "gerencia", "situacao_sipac", "servico", "predio", "empresa")
            .prefetch_related("solicitantes", "interessados", "orcamentos__orcamento_empenhos__empenho", "orcamentos__itens", "orcamentos__ajustes", "requisicoes")
        )

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        return ctx


# ── Exclusão individual e em lote ────────────────────────────────────────────

@require_http_methods(["POST"])
def processo_delete(request, pk):
    """POST: exclui um processo."""
    processo = get_object_or_404(Processo, pk=pk)
    numero = processo.numero_processo
    processo.delete()
    messages.success(request, f"Processo {numero} excluído.")
    return redirect(reverse("processos:lista"))


@require_http_methods(["POST"])
def processos_bulk_delete(request):
    """POST: exclui múltiplos processos selecionados."""
    ids = request.POST.getlist("processo_ids")
    if not ids:
        messages.warning(request, "Nenhum processo selecionado.")
        return redirect(reverse("processos:lista"))
    qs = Processo.objects.filter(pk__in=ids)
    count = qs.count()
    qs.delete()
    messages.success(request, f"{count} processo(s) excluído(s).")
    return redirect(reverse("processos:lista"))
