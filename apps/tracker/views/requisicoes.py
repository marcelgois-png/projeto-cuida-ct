from __future__ import annotations

import logging
from datetime import date
from io import BytesIO
from typing import Any

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import Http404, HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse, reverse_lazy
from django.views.decorators.http import require_http_methods
from django.views.generic import CreateView, DetailView, TemplateView, UpdateView

from ..forms import AcompanhamentoRequisicaoFormSet, ImportacaoForm, RequisicaoForm
from ..importers import ImportErrorPlanilha, WorkbookImporter
from ..models import (
    AcompanhamentoRequisicao,
    ImportacaoArquivo,
    Requisicao,
    Solicitante,
)
from apps.accounts.views import user_is_admin
from ..services import (
    calculate_execution_days,
    metrics_for_queryset,
    status_sipac_display,
)
from .base import (
    acompanhamento_prefetch,
    base_queryset,
    filter_options,
    InternalViewerRequiredMixin,
    OperatorRequiredMixin,
    save_acompanhamento_formset,
    table_context,
    user_is_director,
    user_is_operator,
)

logger = logging.getLogger(__name__)


def _internal_lista_context(request: HttpRequest) -> dict[str, Any]:
    return {
        "filters": filter_options(public=False, request=request, queryset=base_queryset(public=False)),
        **table_context(request, public=False),
    }


class InternalRequisicaoDetailView(InternalViewerRequiredMixin, DetailView):
    model = Requisicao
    template_name = "tracker/internal_requisicao_detail.html"

    def get_queryset(self):
        return (
            Requisicao.objects.select_related("predio", "solicitante")
            .prefetch_related(acompanhamento_prefetch())
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["today"] = date.today()
        context["status_sipac_exibicao"] = status_sipac_display(self.object.status_sipac)
        context["dias_para_execucao"] = calculate_execution_days(self.object)
        context["acompanhamentos"] = self.object.acompanhamentos.all()
        context["can_edit_requisicao"] = user_is_operator(self.request)
        context["next_url"] = self.request.GET.get("next") or (
            reverse("internal-decisoes") if user_is_director(self.request) else reverse("internal-lista")
        )
        return context


class InternalCadastroView(OperatorRequiredMixin, TemplateView):
    template_name = "tracker/internal_cadastro.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        # Metrics without filters for the general dashboard overview
        queryset = base_queryset(public=False)
        context.update(
            {
                "metrics": metrics_for_queryset(queryset),
                "import_form": ImportacaoForm(),
                "last_imports": ImportacaoArquivo.objects.select_related("iniciado_por")[:5],
            }
        )
        return context


class InternalListaView(OperatorRequiredMixin, TemplateView):
    template_name = "tracker/internal_lista.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update(_internal_lista_context(self.request))
        return context


class RequisicaoCreateView(OperatorRequiredMixin, CreateView):
    model = Requisicao
    form_class = RequisicaoForm
    template_name = "tracker/requisicao_form.html"
    success_url = reverse_lazy("internal-lista")

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["user"] = self.request.user
        return kwargs

    def form_valid(self, form):
        messages.success(self.request, "Requisi\u00e7\u00e3o criada com sucesso.")
        return super().form_valid(form)


class RequisicaoUpdateView(OperatorRequiredMixin, UpdateView):
    model = Requisicao
    form_class = RequisicaoForm
    template_name = "tracker/requisicao_form.html"
    success_url = reverse_lazy("internal-lista")

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["user"] = self.request.user
        return kwargs

    def acompanhamento_queryset(self):
        return AcompanhamentoRequisicao.objects.filter(requisicao=self.object).select_related("usuario")

    def get_acompanhamento_formset(self):
        if self.request.method in {"POST", "PUT"}:
            return AcompanhamentoRequisicaoFormSet(
                self.request.POST,
                instance=self.object,
                queryset=self.acompanhamento_queryset(),
            )
        return AcompanhamentoRequisicaoFormSet(instance=self.object, queryset=self.acompanhamento_queryset())

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.setdefault("acompanhamento_formset", self.get_acompanhamento_formset())
        return context

    def post(self, request, *args, **kwargs):
        self.object = self.get_object()
        form = self.get_form()
        acompanhamento_formset = self.get_acompanhamento_formset()
        if form.is_valid() and acompanhamento_formset.is_valid():
            return self.forms_valid(form, acompanhamento_formset)
        return self.forms_invalid(form, acompanhamento_formset)

    def forms_valid(self, form, acompanhamento_formset):
        saving_comment = "save_acompanhamento" in self.request.POST
        with transaction.atomic():
            self.object = form.save()
            acompanhamento_formset.instance = self.object
            created_acompanhamentos = save_acompanhamento_formset(
                acompanhamento_formset,
                requisicao=self.object,
                user=self.request.user,
            )

        if saving_comment:
            if created_acompanhamentos:
                autor_nome = created_acompanhamentos[-1].usuario_nome or self.request.user.username
                success_message = f"Comentário salvo por {autor_nome}."
            else:
                success_message = "Comentário atualizado com sucesso."
            messages.success(self.request, success_message)
            return redirect(f"{reverse('requisicao-update', args=[self.object.pk])}#acompanhamento-section")

        success_message = "Requisição atualizada com sucesso."
        messages.success(self.request, success_message)
        return redirect(self.get_success_url())

    def forms_invalid(self, form, acompanhamento_formset):
        return self.render_to_response(self.get_context_data(form=form, acompanhamento_formset=acompanhamento_formset))

    def form_valid(self, form):
        messages.success(self.request, "Requisição atualizada com sucesso.")
        return super().form_valid(form)


@login_required
@require_http_methods(["GET"])
def internal_requisicoes_table(request: HttpRequest) -> HttpResponse:
    if not user_is_operator(request):
        raise Http404
    return render(request, "tracker/_requisicoes_table.html", table_context(request, public=False))


@login_required
@require_http_methods(["GET"])
def internal_requisicoes_panel(request: HttpRequest) -> HttpResponse:
    if not user_is_operator(request):
        raise Http404
    return render(request, "tracker/_internal_lista_panel.html", _internal_lista_context(request))


@login_required
@require_http_methods(["GET"])
def modelo_cadastro_lote(request: HttpRequest) -> HttpResponse:
    if not user_is_admin(request):
        raise Http404
    workbook = WorkbookImporter().build_modelo_cadastro_lote()
    buffer = BytesIO()
    workbook.save(buffer)
    buffer.seek(0)
    response = HttpResponse(
        buffer.read(),
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    response["Content-Disposition"] = 'attachment; filename="modelo-cadastro-lote.xlsx"'
    return response


@login_required
@require_http_methods(["POST"])
def cadastro_lote_upload(request: HttpRequest) -> HttpResponse:
    if not user_is_admin(request):
        raise Http404
    form = ImportacaoForm(request.POST, request.FILES)
    if not form.is_valid():
        for erro in form.errors.get("arquivo", ["Envie um arquivo XLSX válido."]):
            messages.error(request, erro)
        return redirect("internal-cadastro")
    try:
        importacao = WorkbookImporter(user=request.user).import_cadastro_lote(
            form.cleaned_data["arquivo"]
        )
    except ImportErrorPlanilha as exc:
        messages.error(request, str(exc))
        return redirect("internal-cadastro")
    except Exception:
        logger.exception("Falha inesperada no cadastro em lote")
        messages.error(
            request,
            "Não foi possível processar o arquivo. Verifique se ele segue o modelo "
            "de cadastro em lote e tente novamente.",
        )
        return redirect("internal-cadastro")

    resumo = importacao.resumo_json or {}
    total = resumo.get("total_processado", 0)
    erros = resumo.get("erros_linhas") or []
    if total:
        messages.success(
            request,
            f"Cadastro em lote concluído: {total} requisição(ões) processada(s) "
            f"({resumo.get('criados', 0)} nova(s), {resumo.get('atualizados', 0)} atualizada(s)).",
        )
    if erros:
        limite = 20
        detalhes = "; ".join(
            f"Linha {item['linha']}: {' | '.join(item['problemas'])}"
            for item in erros[:limite]
        )
        if len(erros) > limite:
            detalhes += f"; (e mais {len(erros) - limite} linha(s) com erro)"
        messages.error(
            request,
            f"⚠ {len(erros)} linha(s) NÃO foram importadas por dados inválidos ou ausentes. "
            f"Corrija e reenvie apenas as linhas com problema. Detalhes — {detalhes}",
        )
    if not total and not erros:
        messages.info(
            request,
            "Nenhuma requisição encontrada na planilha. Preencha o modelo de "
            "cadastro em lote e tente novamente.",
        )
    return redirect("internal-cadastro")


@login_required
@require_http_methods(["POST"])
def indicar_processo(request: HttpRequest, pk: int) -> HttpResponse:
    if not user_is_operator(request):
        raise Http404
    requisicao = get_object_or_404(Requisicao, pk=pk)
    requisicao.status_processo_diretor = Requisicao.StatusProcessoDiretor.AGUARDANDO_DECISAO
    requisicao.save()
    messages.success(request, "Indicação de abertura de processo enviada ao Diretor de Centro com sucesso.")
    
    response = HttpResponse()
    response["HX-Trigger"] = "refreshTable"
    return response


@login_required
@require_http_methods(["POST"])
def requisicao_delete(request, pk):
    if not user_is_operator(request):
        raise Http404

    requisicao = get_object_or_404(Requisicao, pk=pk)
    codigo_confirmado = request.POST.get("codigo_confirmacao", "").strip()

    if codigo_confirmado != requisicao.codigo:
        messages.error(request, "Código de confirmação incorreto. A requisição não foi apagada.")
        return redirect("internal-lista")

    codigo = requisicao.codigo
    with transaction.atomic():
        requisicao.delete()

    messages.warning(request, f"Requisição {codigo} apagada com sucesso.")
    return redirect("internal-lista")


# ── Autocomplete ──────────────────────────────────────────────────────────────

@login_required
def api_autocomplete_solicitantes(request: HttpRequest) -> JsonResponse:
    """Fuzzy autocomplete for solicitante names. Returns top-20 matches."""
    q = request.GET.get("q", "").strip()
    if len(q) < 2:
        return JsonResponse([], safe=False)
    qs = (
        Solicitante.objects.filter(nome__icontains=q)
        .values_list("nome", flat=True)
        .order_by("nome")[:20]
    )
    return JsonResponse(list(qs), safe=False)
