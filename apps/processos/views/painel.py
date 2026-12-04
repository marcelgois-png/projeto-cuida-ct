from __future__ import annotations

from django.db.models import Count, Max, Q, Sum
from django.db.models.functions import Upper, Trim
from django.utils import timezone
from django.views.generic import TemplateView

from apps.core.models import (
    Empenho,
    MovimentacaoEmpenho,
)

from ..models import ItemOrcamento, Orcamento, OrcamentoEmpenho, Processo
from .base import (
    _apply_filters,
    _az_rank_expression,
    _opcoes_filtros,
)


# ── Painel de Processos ───────────────────────────────────────────────────────

def _processos_panel_base_queryset():
    return (
        Processo.objects
        .select_related("status", "situacao_sipac", "predio", "tipo_ambiente", "empresa")
        .annotate(_az_rank=_az_rank_expression())
    )


def _processos_panel_apply_filters(qs, q, exclude=()):
    qs = _apply_filters(qs, q, exclude=exclude)
    if "situacao" not in exclude and (q.get("situacao") or "").isdigit():
        qs = qs.filter(situacao_sipac_id=q["situacao"])
    if "empenho" not in exclude and (q.get("empenho") or "").isdigit():
        qs = qs.filter(orcamentos__orcamento_empenhos__empenho_id=q["empenho"])
    return qs.distinct()


def _processos_panel_filtered_queryset(request):
    return _processos_panel_apply_filters(_processos_panel_base_queryset(), request.GET)


def _processos_panel_options(request):
    return _opcoes_filtros(_processos_panel_base_queryset(), request.GET, aplicar=_processos_panel_apply_filters)


def _processos_panel_empenho_rows(process_ids):
    from decimal import Decimal

    if not process_ids:
        return []
    vinculos = OrcamentoEmpenho.objects.filter(orcamento__processo_id__in=process_ids)
    empenho_ids = list(vinculos.values_list("empenho_id", flat=True).distinct())
    if not empenho_ids:
        return []

    valores_nota = dict(
        MovimentacaoEmpenho.objects
        .filter(empenho_id__in=empenho_ids)
        .values("empenho_id")
        .annotate(total=Sum("valor"))
        .values_list("empenho_id", "total")
    )
    valores_alocados = dict(
        vinculos
        .values("empenho_id")
        .annotate(total=Sum("valor_alocado"))
        .values_list("empenho_id", "total")
    )

    rows = []
    for empenho in Empenho.objects.filter(pk__in=empenho_ids).select_related("empresa").order_by("nota_empenho"):
        valor_nota = valores_nota.get(empenho.pk) or Decimal("0")
        valor_orcado = valores_alocados.get(empenho.pk) or Decimal("0")
        rows.append({
            "nota": empenho.nota_empenho,
            "empresa": empenho.empresa.nome if empenho.empresa else "",
            "valor_nota": valor_nota,
            "orcamentos": valor_orcado,
            "saldo": valor_nota - valor_orcado,
        })
    return rows


def _processos_panel_context(request):
    from decimal import Decimal

    today = timezone.localdate()
    qs = _processos_panel_filtered_queryset(request)
    process_ids = list(qs.values_list("pk", flat=True))
    total_processos = len(process_ids)

    orcamentos = Orcamento.objects.filter(processo_id__in=process_ids)
    total_orcado = orcamentos.aggregate(total=Sum("valor"))["total"] or Decimal("0")
    total_orcado_aprovado = (
        orcamentos
        .filter(status=Orcamento.Status.APROVADO)
        .aggregate(total=Sum("valor"))["total"]
        or Decimal("0")
    )
    total_empenhado = (
        OrcamentoEmpenho.objects
        .filter(orcamento__processo_id__in=process_ids)
        .aggregate(total=Sum("valor_alocado"))["total"]
        or Decimal("0")
    )
    orcamentados = orcamentos.values("processo_id").distinct().count()
    sem_orcamento = max(total_processos - orcamentados, 0)

    executados_filter = (
        Q(data_conclusao__isnull=False)
        | Q(status__nome__icontains="Serviço Realizado")
        | Q(status__nome__icontains="Servico Realizado")
    )
    executados = qs.filter(executados_filter).count()
    arquivados = qs.filter(situacao_sipac__nome__iexact="ARQUIVADO").count()
    ativos = max(total_processos - arquivados, 0)
    ultima_atualizacao = qs.aggregate(data=Max("atualizado_em"))["data"]

    status_rows = list(
        qs.values("status__codigo", "status__nome", "status__ordem")
        .annotate(total=Count("pk", distinct=True), orcamento=Sum("orcamentos__valor"))
        .order_by("status__ordem", "status__nome")
    )
    max_status_total = max([row["total"] for row in status_rows] or [0])
    for row in status_rows:
        row["label"] = row["status__nome"] or "Sem status"
        row["orcamento"] = row["orcamento"] or Decimal("0")
        row["percent"] = int((row["total"] / max_status_total) * 100) if max_status_total else 0

    predio_rows = list(
        qs.values("predio__nome")
        .annotate(total=Count("pk", distinct=True))
        .order_by("-total", "predio__nome")[:12]
    )
    max_predio_total = max([row["total"] for row in predio_rows] or [0])
    for row in predio_rows:
        row["label"] = row["predio__nome"] or "Sem prédio"
        row["percent"] = int((row["total"] / max_predio_total) * 100) if max_predio_total else 0

    map_rows = []
    for row in (
        qs.exclude(predio__latitude__isnull=True)
        .exclude(predio__longitude__isnull=True)
        .values("predio__nome", "predio__latitude", "predio__longitude")
        .annotate(total=Count("pk", distinct=True))
        .order_by("-total", "predio__nome")
    ):
        map_rows.append({
            "label": row["predio__nome"] or "Sem predio",
            "latitude": float(row["predio__latitude"]),
            "longitude": float(row["predio__longitude"]),
            "total": row["total"],
        })

    active_qs = qs.exclude(situacao_sipac__nome__iexact="ARQUIVADO")
    az_rows = []
    for letter in ["A", "B", "C", "D", "E"]:
        az_rows.append({"label": letter, "total": active_qs.filter(classificacao_az__iexact=letter).count()})
    az_rows.append({"label": "Sem A-Z", "total": active_qs.filter(classificacao_az="").count()})
    az_active_total = active_qs.count()

    annual_flow_map = {}
    for item in qs.values("data_abertura", "data_os", "data_conclusao"):
        opened = item["data_abertura"]
        if opened:
            bucket = annual_flow_map.setdefault(opened.year, {"aberturas": 0, "os": 0, "conclusoes": 0})
            bucket["aberturas"] += 1
        os_date = item["data_os"]
        if os_date:
            bucket = annual_flow_map.setdefault(os_date.year, {"aberturas": 0, "os": 0, "conclusoes": 0})
            bucket["os"] += 1
        concluded = item["data_conclusao"]
        if concluded:
            bucket = annual_flow_map.setdefault(concluded.year, {"aberturas": 0, "os": 0, "conclusoes": 0})
            bucket["conclusoes"] += 1
    annual_flow_years = sorted(annual_flow_map)
    annual_flow = {
        "labels": [str(year) for year in annual_flow_years],
        "aberturas": [annual_flow_map[year]["aberturas"] for year in annual_flow_years],
        "os": [annual_flow_map[year]["os"] for year in annual_flow_years],
        "conclusoes": [annual_flow_map[year]["conclusoes"] for year in annual_flow_years],
    }

    oldest_active = []
    for proc in (
        qs.exclude(situacao_sipac__nome__iexact="ARQUIVADO")
        .filter(data_conclusao__isnull=True, data_abertura__isnull=False)
        .order_by("data_abertura", "numero_processo")[:10]
    ):
        oldest_active.append({
            "processo": proc,
            "dias": max((today - proc.data_abertura).days, 0),
        })

    # ── Itens de orçamento: montante por tipo de serviço ──────────────────────
    servico_rows = list(
        ItemOrcamento.objects
        .filter(orcamento__processo_id__in=process_ids, valor__isnull=False)
        .annotate(tipo=Upper(Trim("descricao")))
        .values("tipo")
        .annotate(total_valor=Sum("valor"), qtde=Count("pk"))
        .order_by("-total_valor")[:20]
    )
    for row in servico_rows:
        # Converte para Title Case para exibição legível
        row["label"] = row["tipo"].title() if row["tipo"] else "Sem descrição"

    chart_data = {
        "status": {
            "labels": [row["label"] for row in status_rows],
            "processos": [row["total"] for row in status_rows],
        },
        "predios": {
            "labels": [row["label"] for row in predio_rows],
            "quantidades": [row["total"] for row in predio_rows],
        },
        "az": {
            "labels": [row["label"] for row in az_rows] + ["Total"],
            "quantidades": [row["total"] for row in az_rows] + [az_active_total],
            "total": az_active_total,
        },
        "map": {
            "points": map_rows,
        },
        "servicos": {
            "labels": [row["label"] for row in servico_rows],
            "valores": [float(row["total_valor"]) for row in servico_rows],
            "qtdes": [row["qtde"] for row in servico_rows],
        },
        "annual_flow": annual_flow,
    }

    return {
        "today": today,
        "filtros": request.GET,
        "total_processos": total_processos,
        "ativos": ativos,
        "arquivados": arquivados,
        "sem_orcamento": sem_orcamento,
        "orcamentados": orcamentados,
        "executados": executados,
        "total_orcado": total_orcado,
        "total_orcado_aprovado": total_orcado_aprovado,
        "total_empenhado": total_empenhado,
        "ultima_atualizacao": ultima_atualizacao,
        "status_rows": status_rows,
        "predio_rows": predio_rows,
        "map_rows": map_rows,
        "az_rows": az_rows,
        "az_active_total": az_active_total,
        "empenho_rows": _processos_panel_empenho_rows(process_ids),
        "oldest_active": oldest_active,
        "chart_data": chart_data,
        **_processos_panel_options(request),
    }


class PainelProcessosView(TemplateView):
    template_name = "processos/painel_controle.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx.update(_processos_panel_context(self.request))
        return ctx
