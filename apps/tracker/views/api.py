from __future__ import annotations

import csv
import json
import logging
from io import StringIO
from typing import Any

from django.contrib.auth.decorators import login_required
from django.db.models import QuerySet
from django.forms.models import model_to_dict
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404
from django.views.decorators.http import require_http_methods
from apps.core.ratelimit import rate_limit

from ..forms import ImportacaoForm, RequisicaoForm
from ..importers import WorkbookImporter
from ..models import (
    ImportacaoArquivo,
    Predio,
    RegraPrioridade,
    Requisicao,
    Solicitante,
    TaxonomiaServico,
)
from apps.accounts.views import user_is_admin
from ..services import (
    metrics_for_queryset,
    serialize_requisicao,
    status_sipac_lookup,
)
from .base import (
    filtered_queryset,
    table_context,
    user_is_operator,
)

logger = logging.getLogger(__name__)


def parse_payload(request: HttpRequest) -> dict[str, Any]:
    if request.content_type and "application/json" in request.content_type:
        return json.loads(request.body.decode("utf-8") or "{}")
    return request.POST.dict()


def json_error(message: str, *, status: int = 400) -> JsonResponse:
    return JsonResponse({"error": message}, status=status)


def requisicao_to_form_data(instance: Requisicao) -> dict[str, Any]:
    data = model_to_dict(instance, fields=RequisicaoForm.Meta.fields)
    data["divisao"] = instance.divisao.nome if instance.divisao else ""
    data["tipo_servico"] = instance.tipo_servico.nome if instance.tipo_servico else ""
    data["servico"] = instance.servico.nome if instance.servico else ""
    data["status_sipac"] = instance.status_sipac.codigo if instance.status_sipac else ""
    return data


@rate_limit(requests=60, window=60)
@require_http_methods(["GET"])
def api_public_indicadores(request: HttpRequest) -> JsonResponse:
    queryset = filtered_queryset(request, public=True)
    return JsonResponse(metrics_for_queryset(queryset))


@rate_limit(requests=60, window=60)
@require_http_methods(["GET"])
def api_public_requisicoes(request: HttpRequest) -> JsonResponse:
    context = table_context(request, public=True)
    lookup = status_sipac_lookup([item.status_sipac.codigo if item.status_sipac else "" for item in context["page_obj"].object_list])
    return JsonResponse(
        {
            "count": context["page_obj"].paginator.count,
            "num_pages": context["page_obj"].paginator.num_pages,
            "page": context["page_obj"].number,
            "results": [serialize_requisicao(item, public=True, status_lookup_map=lookup) for item in context["page_obj"].object_list],
        }
    )


@rate_limit(requests=60, window=60)
@require_http_methods(["GET"])
def api_public_requisicao_detail(request: HttpRequest, pk: int) -> JsonResponse:
    requisicao = get_object_or_404(Requisicao.objects.select_related("predio", "solicitante"), pk=pk, visivel_publicamente=True)
    lookup = status_sipac_lookup([requisicao.status_sipac.codigo if requisicao.status_sipac else ""])
    return JsonResponse(serialize_requisicao(requisicao, public=True, status_lookup_map=lookup))


@login_required
@require_http_methods(["GET", "POST"])
def api_internal_requisicoes(request: HttpRequest) -> JsonResponse | HttpResponse:
    if not user_is_operator(request):
        return json_error("Acesso negado.", status=403)

    if request.method == "GET":
        queryset = filtered_queryset(request, public=False)
        if request.GET.get("format") == "csv":
            return export_internal_csv(queryset)
        context = table_context(request, public=False)
        lookup = status_sipac_lookup([item.status_sipac.codigo if item.status_sipac else "" for item in context["page_obj"].object_list])
        return JsonResponse(
            {
                "count": context["page_obj"].paginator.count,
                "num_pages": context["page_obj"].paginator.num_pages,
                "page": context["page_obj"].number,
                "results": [serialize_requisicao(item, public=False, status_lookup_map=lookup) for item in context["page_obj"].object_list],
            }
        )

    payload = parse_payload(request)
    form = RequisicaoForm(payload, user=request.user)
    if not form.is_valid():
        return JsonResponse({"errors": form.errors}, status=400)
    requisicao = form.save()
    lookup = status_sipac_lookup([requisicao.status_sipac.codigo if requisicao.status_sipac else ""])
    return JsonResponse(serialize_requisicao(requisicao, public=False, status_lookup_map=lookup), status=201)


@login_required
@require_http_methods(["GET", "PATCH", "PUT"])
def api_internal_requisicao_detail(request: HttpRequest, pk: int) -> JsonResponse:
    if not user_is_operator(request):
        return json_error("Acesso negado.", status=403)

    requisicao = get_object_or_404(Requisicao.objects.select_related("predio", "solicitante"), pk=pk)
    if request.method == "GET":
        lookup = status_sipac_lookup([requisicao.status_sipac.codigo if requisicao.status_sipac else ""])
        payload = serialize_requisicao(requisicao, public=False, status_lookup_map=lookup)
        payload["historico"] = [
            {
                "status_sipac": item.status_sipac,
                "situacao_requisicao": item.situacao_requisicao,
                "observacao": item.observacao,
                "origem": item.origem,
                "criado_em": item.criado_em.isoformat(),
            }
            for item in requisicao.historicos.all()[:20]
        ]
        return JsonResponse(payload)

    payload = requisicao_to_form_data(requisicao)
    payload.update(parse_payload(request))
    form = RequisicaoForm(payload, instance=requisicao, user=request.user)
    if not form.is_valid():
        return JsonResponse({"errors": form.errors}, status=400)
    requisicao = form.save()
    lookup = status_sipac_lookup([requisicao.status_sipac.codigo if requisicao.status_sipac else ""])
    return JsonResponse(serialize_requisicao(requisicao, public=False, status_lookup_map=lookup))


@login_required
@require_http_methods(["GET", "POST"])
def api_internal_importacoes(request: HttpRequest) -> JsonResponse:
    if request.method == "GET":
        if not user_is_operator(request):
            return json_error("Acesso negado.", status=403)
        items = ImportacaoArquivo.objects.select_related("iniciado_por")[:20]
        return JsonResponse(
            {
                "results": [
                    {
                        "id": item.id,
                        "nome_arquivo": item.nome_arquivo,
                        "tipo_arquivo": item.tipo_arquivo,
                        "status": item.status,
                        "criado_em": item.criado_em.isoformat(),
                        "processado_em": item.processado_em.isoformat() if item.processado_em else None,
                        "resumo_json": item.resumo_json,
                    }
                    for item in items
                ]
            }
        )

    if not user_is_admin(request):
        return json_error("Apenas administradores podem importar arquivos.", status=403)

    form = ImportacaoForm(request.POST, request.FILES)
    if not form.is_valid():
        return JsonResponse({"errors": form.errors}, status=400)
    importacao = WorkbookImporter(user=request.user).import_file(form.cleaned_data["arquivo"])
    return JsonResponse({"id": importacao.id, "status": importacao.status, "resumo_json": importacao.resumo_json}, status=201)


@login_required
@require_http_methods(["GET"])
def api_internal_regras_prioridade(request: HttpRequest) -> JsonResponse:
    if not user_is_operator(request):
        return json_error("Acesso negado.", status=403)
    rules = RegraPrioridade.objects.filter(ativa=True)
    return JsonResponse(
        {"results": [{"id": rule.id, "chave_normalizada": rule.chave_normalizada, "prioridade": rule.prioridade} for rule in rules]}
    )


@login_required
@require_http_methods(["GET"])
def api_internal_cadastros(request: HttpRequest) -> JsonResponse:
    if not user_is_operator(request):
        return json_error("Acesso negado.", status=403)
    return JsonResponse(
        {
            "predios": [{"id": item.id, "nome": item.nome} for item in Predio.objects.all()[:500]],
            "requisitantes": [{"id": item.id, "nome": item.nome} for item in Solicitante.objects.all()[:500]],
            "taxonomias": [
                {"id": item.id, "divisao": item.divisao, "tipo_servico": item.tipo_servico, "servico": item.servico}
                for item in TaxonomiaServico.objects.exclude(servico="")[:500]
            ],
        }
    )


def export_internal_csv(queryset: QuerySet[Requisicao]) -> HttpResponse:
    buffer = StringIO()
    writer = csv.writer(buffer)
    writer.writerow(
        [
            "codigo",
            "assunto",
            "orcamento",
            "data_cadastro",
            "divisao",
            "tipo_servico",
            "servico",
            "predio",
            "local_servico",
            "status_sipac",
            "situacao_requisicao",
            "sinfra_responsavel",
            "prioridade_final",
            "requisitante",
            "contato_direto_url",
            "link_atendimento",
            "link_sipac",
        ]
    )
    for item in queryset:
        writer.writerow(
            [
                item.codigo,
                item.assunto,
                item.orcamento,
                item.data_cadastro.isoformat() if item.data_cadastro else "",
                item.divisao,
                item.tipo_servico,
                item.servico,
                item.predio.nome if item.predio else "",
                item.local_servico,
                item.status_sipac,
                item.situacao_requisicao,
                item.sinfra_responsavel,
                item.prioridade_final,
                item.nome_requisitante_publico,
                item.contato_direto_url,
                item.link_atendimento,
                item.link_sipac,
            ]
        )
    response = HttpResponse(buffer.getvalue(), content_type="text/csv")
    response["Content-Disposition"] = 'attachment; filename="requisicoes_ct_sinfra.csv"'
    return response
