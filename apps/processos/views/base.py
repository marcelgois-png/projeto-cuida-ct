from __future__ import annotations

from django.db.models import Case, IntegerField, Q, Value, When
from django.utils import timezone

from apps.core.models import (
    Predio,
    StatusRequisicao,
    StatusProcesso,
    TipoAmbiente,
)

from apps.tracker.models import AcompanhamentoRequisicao


PROCESSOS_HOME_PAGE_SIZE = 100
PROCESSOS_PAGINATION_EDGE_PAGES = 2
PROCESSOS_PAGINATION_WINDOW_PAGES = 2
REQUISICAO_CONVERTIDA_PROCESSO_STATUS = "Requisição Convertida em Processo"
REQUISICAO_CONVERTIDA_PROCESSO_MENSAGEM = (
    "Requisição convertida em processo devido à complexidade dos serviços. "
    "Para acompanhar a continuidade do atendimento, consulte o processo {numero_processo}."
)


# ── helpers ───────────────────────────────────────────────────────────────────

def _status_requisicao_convertida_em_processo():
    status, _ = StatusRequisicao.objects.get_or_create(
        codigo=REQUISICAO_CONVERTIDA_PROCESSO_STATUS,
        defaults={
            "nome": REQUISICAO_CONVERTIDA_PROCESSO_STATUS,
            "mapeamento_situacao": "INATIVA",
            "ordem": 99,
            "ativa": True,
        },
    )
    needs_update = False
    if status.nome != REQUISICAO_CONVERTIDA_PROCESSO_STATUS:
        status.nome = REQUISICAO_CONVERTIDA_PROCESSO_STATUS
        needs_update = True
    if status.mapeamento_situacao != "INATIVA":
        status.mapeamento_situacao = "INATIVA"
        needs_update = True
    if not status.ativa:
        status.ativa = True
        needs_update = True
    if needs_update:
        status.save()
    return status


def _mensagem_requisicao_convertida_em_processo(processo):
    return REQUISICAO_CONVERTIDA_PROCESSO_MENSAGEM.format(
        numero_processo=processo.numero_processo or "cadastrado"
    )


def _marcar_requisicoes_convertidas_em_processo(requisicoes, processo, user):
    status_convertida = _status_requisicao_convertida_em_processo()
    mensagem = _mensagem_requisicao_convertida_em_processo(processo)
    hoje = timezone.localdate()
    for requisicao in requisicoes:
        requisicao.status_sipac = status_convertida
        requisicao.status_fluxo = REQUISICAO_CONVERTIDA_PROCESSO_STATUS
        requisicao.save(update_fields=[
            "status_sipac",
            "status_fluxo",
            "situacao_requisicao",
            "dias_para_execucao",
            "atualizado_em",
        ])
        if not AcompanhamentoRequisicao.objects.filter(
            requisicao=requisicao,
            atualizacao_situacao=mensagem,
        ).exists():
            AcompanhamentoRequisicao.objects.create(
                requisicao=requisicao,
                data=hoje,
                atualizacao_situacao=mensagem,
                usuario=user if user.is_authenticated else None,
            )


def _apply_filters(qs, q, exclude=()):
    """Aplica os parâmetros GET como filtros ao queryset de Processo.

    `exclude` deixa de fora alguns filtros; é usado para montar as opções de
    cada campo a partir do recorte dos demais (filtros que se ajustam entre si).
    """
    def valor(chave):
        return "" if chave in exclude else (q.get(chave) or "").strip()

    if termo := valor("busca"):
        qs = qs.filter(Q(numero_processo__icontains=termo) | Q(assunto__icontains=termo))
    if (status := valor("status")).isdigit():
        qs = qs.filter(status_id=status)
    if (predio := valor("predio")).isdigit():
        qs = qs.filter(predio_id=predio)
    if (tipo_ambiente := valor("tipo_ambiente")).isdigit():
        qs = qs.filter(tipo_ambiente_id=tipo_ambiente)
    if unidade := valor("unidade_origem"):
        qs = qs.filter(unidade_origem__icontains=unidade)
    if interessado := valor("interessado"):
        qs = qs.filter(interessados__nome__icontains=interessado)
    if az := valor("az"):
        if az == "_vazio":
            qs = qs.filter(classificacao_az="")
        else:
            qs = qs.filter(classificacao_az__iexact=az)
    return qs.distinct()


def _opcoes_filtros(base_qs, q, aplicar=_apply_filters):
    """Opções de cada filtro calculadas com os demais filtros aplicados.

    Assim cada lista mostra só o que existe no recorte atual. O valor já
    selecionado continua na lista, mesmo que o recorte o tenha zerado.
    """
    def valores(chave, campo):
        recorte = aplicar(base_qs, q, exclude={chave})
        return set(recorte.order_by().values_list(campo, flat=True).distinct())

    def ids(chave, campo):
        encontrados = {pk for pk in valores(chave, campo) if pk}
        selecionado = (q.get(chave) or "").strip()
        if selecionado.isdigit():
            encontrados.add(int(selecionado))
        return encontrados

    unidades = {u for u in valores("unidade_origem", "unidade_origem") if u}
    if selecionada := (q.get("unidade_origem") or "").strip():
        unidades.add(selecionada)
    classificacoes = {(c or "").strip().upper() for c in valores("az", "classificacao_az")}
    return {
        "status_list": StatusProcesso.objects.filter(pk__in=ids("status", "status_id")).order_by("ordem", "nome"),
        "predio_list": Predio.objects.filter(pk__in=ids("predio", "predio_id")).order_by("nome"),
        "tipo_ambiente_list": TipoAmbiente.objects.filter(
            pk__in=ids("tipo_ambiente", "tipo_ambiente_id")
        ).order_by("nome"),
        "unidade_list": sorted(unidades, key=str.lower),
        "az_options": [letra for letra in "ABCDE" if letra in classificacoes or (q.get("az") or "").upper() == letra],
        "az_tem_vazio": "" in classificacoes or q.get("az") == "_vazio",
    }


def _az_rank_expression():
    return Case(
        When(classificacao_az__iexact="A", then=Value(1)),
        When(classificacao_az__iexact="B", then=Value(2)),
        When(classificacao_az__iexact="C", then=Value(3)),
        When(classificacao_az__iexact="D", then=Value(4)),
        When(classificacao_az__iexact="E", then=Value(5)),
        default=Value(99),
        output_field=IntegerField(),
    )


def _page_querystring(params, page_number):
    page_params = params.copy()
    page_params["page"] = str(page_number)
    return page_params.urlencode()


def _pagination_pages(page_obj):
    current_page = page_obj.number
    total_pages = page_obj.paginator.num_pages
    visible_pages = set()
    for page_number in range(1, total_pages + 1):
        near_start = page_number <= PROCESSOS_PAGINATION_EDGE_PAGES
        near_end = page_number > total_pages - PROCESSOS_PAGINATION_EDGE_PAGES
        near_current = abs(page_number - current_page) <= PROCESSOS_PAGINATION_WINDOW_PAGES
        if near_start or near_end or near_current:
            visible_pages.add(page_number)

    pages = []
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
