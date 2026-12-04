from __future__ import annotations

import logging

from django.contrib.auth.decorators import login_required
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods
from django.views.generic import TemplateView

from ..domain import derive_situation, resolve_status_sipac_metadata
from ..models import (
    Empresa,
    GUTParametro,
    Predio,
    Setor,
    Solicitante,
    StatusRequisicao,
    TaxonomiaServico,
    TipoAmbiente,
)
from apps.accounts.views import AdminRequiredMixin, user_is_admin

logger = logging.getLogger(__name__)


def _annotate_status_list(qs):
    result = []
    for item in qs:
        meta = resolve_status_sipac_metadata(item.codigo)
        item.rotulo_exibicao = meta["rotulo"] or item.codigo
        item.situacao_derivada = derive_situation(item.codigo)
        item.mapeado = bool(meta["numero"])
        result.append(item)
    return result


class InternalGestaoListasView(AdminRequiredMixin, TemplateView):
    template_name = "tracker/internal_gestao_listas.html"

    def get_context_data(self, **kwargs):
        from apps.core.models import GerenciaSINFRA, ServicoProcesso, SituacaoSIPAC, StatusProcesso
        context = super().get_context_data(**kwargs)
        context["status_list"] = _annotate_status_list(StatusRequisicao.objects.all())
        context["taxonomia_list"] = TaxonomiaServico.objects.all()
        context["gut_params"] = GUTParametro.objects.all()
        context["empresas"] = Empresa.objects.all()
        context["predios"] = Predio.objects.all().order_by("nome")
        context["setores"] = Setor.objects.all().order_by("nome")
        context["tipos_ambiente"] = TipoAmbiente.objects.all().order_by("nome")
        context["solicitantes"] = Solicitante.objects.all().order_by("nome")
        # Listas do módulo Processos
        context["status_processo_list"] = StatusProcesso.objects.order_by("ordem")
        context["gerencia_sinfra_list"] = GerenciaSINFRA.objects.order_by("nome")
        context["situacao_sipac_list"] = SituacaoSIPAC.objects.order_by("nome")
        context["servico_processo_list"] = ServicoProcesso.objects.order_by("ordem", "nome")
        return context


@login_required
def empresa_crud(request, pk=None):
    if not user_is_admin(request):
        raise Http404
    
    instance = get_object_or_404(Empresa, pk=pk) if pk else None
    
    if request.method == "POST":
        nome = request.POST.get("nome", "").strip()
        ativa = request.POST.get("ativa") == "on"
        
        if not nome:
            return HttpResponse("Nome da empresa é obrigatório", status=400)
            
        if instance:
            instance.nome = nome
            instance.ativa = ativa
            instance.save()
        else:
            Empresa.objects.create(nome=nome, ativa=ativa)
            
        return render(request, "tracker/_empresa_list_rows.html", {
            "empresas": Empresa.objects.all()
        })
        
    return render(request, "tracker/_empresa_form.html", {"instance": instance})


@login_required
@require_http_methods(["POST", "DELETE"])
def empresa_delete(request, pk):
    if not user_is_admin(request):
        raise Http404
    instance = get_object_or_404(Empresa, pk=pk)
    instance.delete()
    return render(request, "tracker/_empresa_list_rows.html", {
        "empresas": Empresa.objects.all()
    })


@login_required
def gut_parametro_crud(request, pk=None):
    if not user_is_admin(request):
        raise Http404
    
    instance = get_object_or_404(GUTParametro, pk=pk) if pk else None
    
    if request.method == "POST":
        tipo = request.POST.get("tipo")
        valor = request.POST.get("valor")
        descricao = request.POST.get("descricao", "").strip()
        
        if not tipo or not valor or not descricao:
            return HttpResponse("Todos os campos são obrigatórios", status=400)
            
        if instance:
            instance.tipo = tipo
            instance.valor = valor
            instance.descricao = descricao
            instance.save()
        else:
            GUTParametro.objects.create(tipo=tipo, valor=valor, descricao=descricao)
            
        return render(request, "tracker/_gut_list_rows.html", {
            "gut_params": GUTParametro.objects.all()
        })
        
    return render(request, "tracker/_gut_form.html", {"instance": instance})


@login_required
@require_http_methods(["POST", "DELETE"])
def gut_parametro_delete(request, pk):
    if not user_is_admin(request):
        raise Http404
    instance = get_object_or_404(GUTParametro, pk=pk)
    instance.delete()
    return render(request, "tracker/_gut_list_rows.html", {
        "gut_params": GUTParametro.objects.all()
    })


@login_required
def status_sipac_crud(request, pk=None):
    if not user_is_admin(request):
        raise Http404
    
    instance = get_object_or_404(StatusRequisicao, pk=pk) if pk else None

    if request.method == "POST":
        descricao = request.POST.get("descricao", "").strip()
        ativa = request.POST.get("ativa") == "on"

        if not descricao:
            return HttpResponse("Descrição obrigatória", status=400)

        if instance:
            instance.codigo = descricao
            instance.ativa = ativa
            instance.save()
        else:
            StatusRequisicao.objects.create(codigo=descricao, ativa=ativa)

        return render(request, "tracker/_status_list_rows.html", {
            "status_list": _annotate_status_list(StatusRequisicao.objects.all())
        })

    return render(request, "tracker/_status_form.html", {"instance": instance})


@login_required
@require_http_methods(["POST", "DELETE"])
def status_sipac_delete(request, pk):
    if not user_is_admin(request):
        raise Http404
    instance = get_object_or_404(StatusRequisicao, pk=pk)
    instance.delete()
    return render(request, "tracker/_status_list_rows.html", {
        "status_list": _annotate_status_list(StatusRequisicao.objects.all())
    })

@login_required
@require_http_methods(["POST"])
def status_sipac_bulk(request):
    if not user_is_admin(request):
        raise Http404

    status_ids = request.POST.getlist("status_ids")
    action = request.POST.get("action")

    if status_ids and action in ["ativar", "inativar"]:
        StatusRequisicao.objects.filter(pk__in=status_ids).update(
            ativa=(action == "ativar")
        )

    return render(request, "tracker/_status_list_rows.html", {
        "status_list": _annotate_status_list(StatusRequisicao.objects.all())
    })

@login_required
def taxonomia_crud(request, pk=None):
    if not user_is_admin(request):
        raise Http404
    
    instance = get_object_or_404(TaxonomiaServico, pk=pk) if pk else None
    
    if request.method == "POST":
        divisao = request.POST.get("divisao", "").strip()
        tipo_servico = request.POST.get("tipo_servico", "").strip()
        servico = request.POST.get("servico", "").strip()
        
        if not divisao or not tipo_servico:
            return HttpResponse("Divisão e Tipo de Serviço são obrigatórios", status=400)
            
        if instance:
            instance.divisao = divisao
            instance.tipo_servico = tipo_servico
            instance.servico = servico
            instance.save()
        else:
            TaxonomiaServico.objects.create(
                divisao=divisao,
                tipo_servico=tipo_servico,
                servico=servico
            )
            
        return render(request, "tracker/_taxonomia_list_rows.html", {
            "taxonomia_list": TaxonomiaServico.objects.all()
        })
        
    return render(request, "tracker/_taxonomia_form.html", {"instance": instance})


@login_required
@require_http_methods(["POST", "DELETE"])
def taxonomia_delete(request, pk):
    if not user_is_admin(request):
        raise Http404
    instance = get_object_or_404(TaxonomiaServico, pk=pk)
    instance.delete()
    return render(request, "tracker/_taxonomia_list_rows.html", {
        "taxonomia_list": TaxonomiaServico.objects.all()
    })


# ── Gestão de Listas — CRUD auxiliar (Prédios, Setores, TipoAmbiente, Serviços, Solicitantes) ──

def _gestao_listas_redirect():
    return redirect("internal-gestao-listas")


@login_required
def predio_crud(request: HttpRequest, pk: int | None = None) -> HttpResponse:
    if not user_is_admin(request):
        raise Http404
    instance = get_object_or_404(Predio, pk=pk) if pk else None
    if request.method == "POST":
        nome = request.POST.get("nome", "").strip()
        if not nome:
            return HttpResponse("Nome é obrigatório.", status=400)
        if instance:
            instance.nome = nome
            instance.save()
        else:
            Predio.objects.create(nome=nome)
        return _gestao_listas_redirect()
    return render(request, "tracker/_gestao_listas_form_modal.html", {
        "instance": instance,
        "entity_label": "Prédio",
        "field_label": "Nome do Prédio",
        "post_url": (
            reverse("predio-edit", args=[pk]) if pk
            else reverse("predio-add")
        ),
    })


@login_required
@require_http_methods(["POST", "DELETE"])
def predio_delete(request: HttpRequest, pk: int) -> HttpResponse:
    if not user_is_admin(request):
        raise Http404
    get_object_or_404(Predio, pk=pk).delete()
    return _gestao_listas_redirect()


@login_required
def setor_crud(request: HttpRequest, pk: int | None = None) -> HttpResponse:
    if not user_is_admin(request):
        raise Http404
    instance = get_object_or_404(Setor, pk=pk) if pk else None
    if request.method == "POST":
        nome = request.POST.get("nome", "").strip()
        sigla = request.POST.get("sigla", "").strip()
        ativo = request.POST.get("ativo") == "on"
        if not nome:
            return HttpResponse("Nome é obrigatório.", status=400)
        if instance:
            instance.nome = nome
            instance.sigla = sigla
            instance.ativo = ativo
            instance.save()
        else:
            Setor.objects.create(nome=nome, sigla=sigla, ativo=ativo)
        return _gestao_listas_redirect()
    return render(request, "tracker/_gestao_listas_form_modal.html", {
        "instance": instance,
        "entity_label": "Setor",
        "field_label": "Nome do Setor",
        "post_url": (
            reverse("setor-edit", args=[pk]) if pk
            else reverse("setor-add")
        ),
    })


@login_required
@require_http_methods(["POST", "DELETE"])
def setor_delete(request: HttpRequest, pk: int) -> HttpResponse:
    if not user_is_admin(request):
        raise Http404
    get_object_or_404(Setor, pk=pk).delete()
    return _gestao_listas_redirect()


@login_required
def tipo_ambiente_crud(request: HttpRequest, pk: int | None = None) -> HttpResponse:
    if not user_is_admin(request):
        raise Http404
    instance = get_object_or_404(TipoAmbiente, pk=pk) if pk else None
    if request.method == "POST":
        nome = request.POST.get("nome", "").strip()
        descricao = request.POST.get("descricao", "").strip()
        ativo = request.POST.get("ativo") == "on"
        if not nome:
            return HttpResponse("Nome é obrigatório.", status=400)
        if instance:
            instance.nome = nome
            instance.descricao = descricao
            instance.ativo = ativo
            instance.save()
        else:
            TipoAmbiente.objects.create(nome=nome, descricao=descricao, ativo=ativo)
        return _gestao_listas_redirect()
    return render(request, "tracker/_gestao_listas_form_modal.html", {
        "instance": instance,
        "entity_label": "Tipo de Ambiente",
        "field_label": "Nome do Tipo de Ambiente",
        "post_url": (
            reverse("tipo-ambiente-edit", args=[pk]) if pk
            else reverse("tipo-ambiente-add")
        ),
    })


@login_required
@require_http_methods(["POST", "DELETE"])
def tipo_ambiente_delete(request: HttpRequest, pk: int) -> HttpResponse:
    if not user_is_admin(request):
        raise Http404
    get_object_or_404(TipoAmbiente, pk=pk).delete()
    return _gestao_listas_redirect()


@login_required
@require_http_methods(["POST"])
def tipo_ambiente_toggle(request: HttpRequest, pk: int) -> HttpResponse:
    if not user_is_admin(request):
        raise Http404
    obj = get_object_or_404(TipoAmbiente, pk=pk)
    obj.ativo = not obj.ativo
    obj.save(update_fields=["ativo"])
    return render(request, "tracker/_tipo_ambiente_list_rows.html", {
        "tipos_ambiente": TipoAmbiente.objects.all().order_by("nome"),
    })


@login_required
def solicitante_crud(request: HttpRequest, pk: int | None = None) -> HttpResponse:
    if not user_is_admin(request):
        raise Http404
    instance = get_object_or_404(Solicitante, pk=pk) if pk else None
    if request.method == "POST":
        nome = request.POST.get("nome", "").strip()
        identificador = request.POST.get("identificador", "").strip()
        if not nome:
            return HttpResponse("Nome é obrigatório.", status=400)
        if instance:
            instance.nome = nome
            instance.identificador = identificador
            instance.save()
        else:
            Solicitante.objects.create(nome=nome, identificador=identificador)
        return _gestao_listas_redirect()
    return render(request, "tracker/_gestao_listas_form_modal.html", {
        "instance": instance,
        "entity_label": "Solicitante",
        "field_label": "Nome do Solicitante",
        "post_url": (
            reverse("solicitante-edit", args=[pk]) if pk
            else reverse("solicitante-add")
        ),
    })


@login_required
@require_http_methods(["POST", "DELETE"])
def solicitante_delete(request: HttpRequest, pk: int) -> HttpResponse:
    if not user_is_admin(request):
        raise Http404
    get_object_or_404(Solicitante, pk=pk).delete()
    return _gestao_listas_redirect()
