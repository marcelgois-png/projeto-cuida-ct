from __future__ import annotations

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods

from apps.core.models import (
    Empenho,
)

from ..models import AjusteOrcamento, ItemOrcamento, Orcamento, OrcamentoEmpenho, Processo


# ── Orçamento CRUD (HTMX) ─────────────────────────────────────────────────────

def _orcamento_full_modal_ctx(processo, orc):
    """Monta o contexto completo para o modal de orçamento (metadados + itens)."""
    return {
        "processo": processo,
        "orcamento": orc,
        "status_choices": Orcamento.Status.choices,
        **orc.get_itens_com_ajustes(),
    }


@login_required
@require_http_methods(["GET", "POST"])
def orcamento_edit(request, processo_pk, orcamento_pk):
    """GET: abre modal completo de edição; POST: salva metadados e retorna modal atualizado."""
    from decimal import Decimal, InvalidOperation
    from datetime import date as date_type
    processo = get_object_or_404(Processo, pk=processo_pk)
    orc = get_object_or_404(Orcamento, pk=orcamento_pk, processo=processo)

    if request.method == "GET":
        return render(request, "processos/_orcamento_full_modal.html",
                      _orcamento_full_modal_ctx(processo, orc))

    descricao = request.POST.get("descricao", "").strip()
    valor_raw = request.POST.get("valor", "").replace(".", "").replace(",", ".").strip()
    status    = request.POST.get("status", Orcamento.Status.PENDENTE)
    data_str  = request.POST.get("data_emissao", "").strip()

    try:
        valor = Decimal(valor_raw) if valor_raw else None
    except InvalidOperation:
        valor = None
    try:
        data_emissao = date_type.fromisoformat(data_str) if data_str else None
    except ValueError:
        data_emissao = None

    orc.descricao    = descricao
    orc.status       = status
    orc.data_emissao = data_emissao
    if valor is not None:
        orc.valor = valor
    orc.save()
    orc.refresh_from_db()
    return render(request, "processos/_orcamento_full_modal.html",
                  _orcamento_full_modal_ctx(processo, orc))


@login_required
@require_http_methods(["GET", "POST"])
def orcamento_add(request, processo_pk):
    """GET: modal de criação; POST: cria orçamento e abre modal completo com itens."""
    from decimal import Decimal, InvalidOperation
    from datetime import date as date_type
    processo = get_object_or_404(Processo, pk=processo_pk)

    if request.method == "GET":
        return render(request, "processos/_orcamento_new_modal.html", {
            "processo": processo,
            "status_choices": Orcamento.Status.choices,
        })

    descricao = request.POST.get("descricao", "").strip()
    valor_raw = request.POST.get("valor", "").replace(".", "").replace(",", ".").strip()
    status    = request.POST.get("status", Orcamento.Status.PENDENTE)
    data_str  = request.POST.get("data_emissao", "").strip()

    try:
        valor = Decimal(valor_raw) if valor_raw else None
    except InvalidOperation:
        valor = None
    try:
        data_emissao = date_type.fromisoformat(data_str) if data_str else None
    except ValueError:
        data_emissao = None

    ultimo = processo.orcamentos.order_by("-numero_sequencial").first()
    orc = Orcamento.objects.create(
        processo=processo,
        descricao=descricao,
        valor=valor,
        status=status,
        data_emissao=data_emissao,
        numero_sequencial=(ultimo.numero_sequencial + 1) if ultimo else 1,
    )
    return render(request, "processos/_orcamento_full_modal.html",
                  _orcamento_full_modal_ctx(processo, orc))


def orcamento_delete(request, processo_pk, orcamento_pk):
    """POST: remove orçamento do processo."""
    orc = get_object_or_404(Orcamento, pk=orcamento_pk, processo_id=processo_pk)
    if request.method == "POST":
        orc.delete()
        messages.success(request, "Orçamento removido.")
    return redirect(reverse("processos:detalhe", kwargs={"pk": processo_pk}))


# ── IA: extração de Orçamento via PDF ────────────────────────────────────────

@login_required
@require_http_methods(["GET", "POST"])
def orcamento_ia_extrair(request, processo_pk):
    """
    GET  → exibe modal de upload de PDF.
    POST step=upload → extrai texto do PDF, chama Claude, devolve formulário de confirmação.
    POST step=confirmar → salva o Orçamento e retorna script de reload.
    """
    import io
    import json
    from decimal import Decimal, InvalidOperation

    processo = get_object_or_404(Processo, pk=processo_pk)

    # ── GET: modal de upload ──────────────────────────────────────────────────
    if request.method == "GET":
        return render(request, "processos/_orcamento_ia_upload.html", {
            "processo": processo,
        })

    step = request.POST.get("step", "upload")

    # ── POST step=upload: lê PDF → IA → confirmação ───────────────────────────
    if step == "upload":
        import PyPDF2
        from groq import Groq
        from django.conf import settings

        pdf_file = request.FILES.get("pdf_file")
        if not pdf_file:
            return render(request, "processos/_orcamento_ia_upload.html", {
                "processo": processo,
                "erro": "Nenhum arquivo PDF foi enviado.",
            })

        # Extrai texto do PDF
        try:
            reader = PyPDF2.PdfReader(io.BytesIO(pdf_file.read()))
            texto = "\n".join(
                (page.extract_text() or "") for page in reader.pages
            ).strip()
        except Exception as exc:
            return render(request, "processos/_orcamento_ia_upload.html", {
                "processo": processo,
                "erro": f"Não foi possível ler o PDF: {exc}",
            })

        if not texto:
            return render(request, "processos/_orcamento_ia_upload.html", {
                "processo": processo,
                "erro": "O PDF não contém texto extraível (pode ser uma imagem escaneada).",
            })

        api_key = getattr(settings, "GROQ_API_KEY", "")
        if not api_key:
            return render(request, "processos/_orcamento_ia_upload.html", {
                "processo": processo,
                "erro": "Chave de API da IA não configurada. Defina GROQ_API_KEY no arquivo .env.",
            })

        # Envia o texto (até 14000 chars ≈ 3500 tokens, seguro dentro do limite de 6000 TPM do Groq)
        trecho = texto[:14000]

        prompt = (
            "Você é um extrator de dados de planilhas orçamentárias de construção/manutenção civil.\n"
            "Analise o texto abaixo e extraia TODAS as informações solicitadas com precisão.\n\n"
            f"TEXTO DO PDF:\n{trecho}\n\n"
            "Retorne APENAS um objeto JSON válido (sem markdown, sem blocos ```, sem explicações) "
            "com exatamente estes campos:\n"
            '{\n'
            '  "descricao": "descrição do serviço — combine OBJETO e SERVIÇO separados por \\" - \\" se ambos existirem",\n'
            '  "valor": 12345.67,\n'
            '  "data_emissao": "YYYY-MM-DD ou null",\n'
            '  "numero_processo": "número SIPAC ex: 23074.061438/2020-41 ou null",\n'
            '  "nota_empenho": "código do empenho ex: 2021NE000248 ou null",\n'
            '  "itens": [\n'
            '    {"numero": "1.0", "descricao": "SERVIÇOS PRELIMINARES", "valor": 5609.93},\n'
            '    {"numero": "2.0", "descricao": "IMPERMEABILIZAÇÃO", "valor": 7839.62}\n'
            '  ],\n'
            '  "ajustes": [\n'
            '    {"rotulo": "Desconto", "percentual": -18.5},\n'
            '    {"rotulo": "BDI", "percentual": 25.0}\n'
            '  ]\n'
            '}\n\n'
            'REGRAS OBRIGATÓRIAS:\n'
            '1. "itens": extraia TODOS os grupos/itens numerados (1.0, 2.0, 3.0...) da planilha — '
            'não omita nenhum. Use apenas os valores BASE (coluna "Valor" antes de descontos/BDI). '
            'Ignore subitens (1.1, 1.2...). Se não encontrar itens numerados, use [].\n'
            '2. "valor": valor FINAL da planilha após todos os descontos e acréscimos. '
            'Se não encontrado, some os itens e aplique os ajustes.\n'
            '3. "ajustes": liste TODOS os percentuais de desconto (negativos) e acréscimo (positivos) '
            'na ordem em que são aplicados. Ex: BDI de 25% = 25.0. Se não houver, use [].\n'
            '4. "data_emissao": data de início ou emissão no formato YYYY-MM-DD. Null se não encontrada.\n'
            '5. Campos não encontrados: use null.\n'
            '6. Valores numéricos: use ponto como separador decimal (ex: 5609.93, não "5.609,93").'
        )

        try:
            client = Groq(api_key=api_key)
            response = client.chat.completions.create(
                model="llama-3.3-70b-versatile",
                messages=[{"role": "user", "content": prompt}],
                max_tokens=2048,
                temperature=0.1,
            )
            content = response.choices[0].message.content.strip()
            # Remove markdown code fences se presentes
            if "```" in content:
                for part in content.split("```"):
                    stripped = part.lstrip("json").strip()
                    if stripped.startswith("{"):
                        content = stripped
                        break
            dados = json.loads(content)
        except json.JSONDecodeError:
            dados = {}
        except Exception as exc:
            return render(request, "processos/_orcamento_ia_upload.html", {
                "processo": processo,
                "erro": f"Erro ao processar com IA: {exc}",
            })

        empenhos = Empenho.objects.filter(modulo_origem="PROCESSO").order_by("nota_empenho")
        return render(request, "processos/_orcamento_ia_confirmacao.html", {
            "processo": processo,
            "dados": dados,
            "empenhos": empenhos,
        })

    # ── POST step=confirmar: salva o Orçamento ────────────────────────────────
    if step == "confirmar":
        from datetime import date as date_type

        descricao     = request.POST.get("descricao", "").strip()
        valor_raw     = request.POST.get("valor", "").replace(".", "").replace(",", ".").strip()
        data_str      = request.POST.get("data_emissao", "").strip()
        status        = request.POST.get("status", Orcamento.Status.PENDENTE)
        empenho_pk    = request.POST.get("empenho_pk", "").strip()

        try:
            valor = Decimal(valor_raw) if valor_raw else None
        except InvalidOperation:
            valor = None

        try:
            data_emissao = date_type.fromisoformat(data_str) if data_str else None
        except ValueError:
            data_emissao = None

        ultimo = processo.orcamentos.order_by("-numero_sequencial").first()
        numero_seq = (ultimo.numero_sequencial + 1) if ultimo else 1

        orc = Orcamento.objects.create(
            processo=processo,
            numero_sequencial=numero_seq,
            descricao=descricao,
            valor=valor,
            data_emissao=data_emissao,
            status=status,
        )

        if empenho_pk:
            empenho_obj = Empenho.objects.filter(
                pk=empenho_pk, modulo_origem="PROCESSO"
            ).first()
            if empenho_obj:
                OrcamentoEmpenho.objects.create(
                    orcamento=orc,
                    empenho=empenho_obj,
                    valor_alocado=valor,
                )

        # Salva ajustes extraídos pela IA (enviados como JSON)
        ajustes_json = request.POST.get("ajustes_json", "[]")
        try:
            ajustes_lista = json.loads(ajustes_json)
            for ordem, aj in enumerate(ajustes_lista, start=1):
                rotulo = str(aj.get("rotulo") or "").strip()
                perc   = aj.get("percentual")
                if perc is None:
                    continue
                try:
                    from decimal import Decimal as _D
                    AjusteOrcamento.objects.create(
                        orcamento=orc,
                        rotulo=rotulo,
                        percentual=_D(str(perc)),
                        ordem=ordem,
                    )
                except Exception:
                    pass
        except Exception:
            pass

        # Salva itens extraídos pela IA (enviados como JSON)
        itens_json = request.POST.get("itens_json", "[]")
        try:
            itens_lista = json.loads(itens_json)
            for ordem, item in enumerate(itens_lista, start=1):
                desc = str(item.get("descricao") or "").strip()
                if not desc:
                    continue
                val_raw = item.get("valor")
                try:
                    val = Decimal(str(val_raw)) if val_raw is not None else None
                except Exception:
                    val = None
                ItemOrcamento.objects.create(
                    orcamento=orc,
                    numero=str(item.get("numero") or "").strip(),
                    descricao=desc,
                    valor=val,
                    ordem=ordem,
                )
        except Exception:
            pass  # itens são opcionais

        # Retorna script que fecha o modal e recarrega a página
        return HttpResponse(
            '<script>fecharOrcamentoIA(); window.location.reload();</script>'
        )

    return HttpResponse(status=400)


# ── Item / Ajuste de Orçamento CRUD (HTMX) ────────────────────────────────────

def _render_itens_partial(request, orc):
    """Renderiza o partial de itens com dados calculados (itens + ajustes encadeados).
    Auto-sincroniza orc.valor com o total final calculado sempre que há itens."""
    dados = orc.get_itens_com_ajustes()
    if dados['linhas'] and dados['valor_final']:
        Orcamento.objects.filter(pk=orc.pk).update(valor=dados['valor_final'])
        orc.valor = dados['valor_final']
    return render(request, "processos/_orcamento_itens.html", {"orcamento": orc, **dados})


@login_required
def orcamento_itens(request, orcamento_pk):
    """GET: partial com a lista de itens e ajustes de um orçamento."""
    orc = get_object_or_404(Orcamento, pk=orcamento_pk)
    return _render_itens_partial(request, orc)


@login_required
@require_http_methods(["GET", "POST"])
def orcamento_item_add(request, orcamento_pk):
    """GET: formulário inline; POST: cria item e retorna partial atualizado."""
    from decimal import Decimal, InvalidOperation
    from django.db.models import Max
    orc = get_object_or_404(Orcamento, pk=orcamento_pk)

    if request.method == "GET":
        return render(request, "processos/_orcamento_item_form.html", {
            "orcamento": orc, "item": None,
        })

    numero    = request.POST.get("numero", "").strip()
    descricao = request.POST.get("descricao", "").strip()
    valor_raw = request.POST.get("valor", "").replace(".", "").replace(",", ".").strip()
    if not descricao:
        return HttpResponse("Descrição é obrigatória.", status=400)
    try:
        val = Decimal(valor_raw) if valor_raw else None
    except InvalidOperation:
        val = None
    max_ordem = orc.itens.aggregate(m=Max("ordem"))["m"] or 0
    ItemOrcamento.objects.create(
        orcamento=orc, numero=numero, descricao=descricao, valor=val, ordem=max_ordem + 1
    )
    return _render_itens_partial(request, orc)


@login_required
@require_http_methods(["GET", "POST"])
def orcamento_item_edit(request, orcamento_pk, item_pk):
    """GET: formulário de edição; POST: salva e retorna partial atualizado."""
    from decimal import Decimal, InvalidOperation
    orc  = get_object_or_404(Orcamento, pk=orcamento_pk)
    item = get_object_or_404(ItemOrcamento, pk=item_pk, orcamento=orc)

    if request.method == "GET":
        return render(request, "processos/_orcamento_item_form.html", {
            "orcamento": orc, "item": item,
        })

    numero    = request.POST.get("numero", "").strip()
    descricao = request.POST.get("descricao", "").strip()
    valor_raw = request.POST.get("valor", "").replace(".", "").replace(",", ".").strip()
    if not descricao:
        return HttpResponse("Descrição é obrigatória.", status=400)
    try:
        val = Decimal(valor_raw) if valor_raw else None
    except InvalidOperation:
        val = None
    item.numero    = numero
    item.descricao = descricao
    item.valor     = val
    item.save()
    return _render_itens_partial(request, orc)


@login_required
@require_http_methods(["POST"])
def orcamento_item_delete(request, orcamento_pk, item_pk):
    """POST: exclui item e retorna partial atualizado."""
    orc  = get_object_or_404(Orcamento, pk=orcamento_pk)
    item = get_object_or_404(ItemOrcamento, pk=item_pk, orcamento=orc)
    item.delete()
    return _render_itens_partial(request, orc)


@login_required
@require_http_methods(["POST"])
def orcamento_ajuste_add(request, orcamento_pk):
    """POST: cria coluna de ajuste (desconto/acréscimo) e retorna partial atualizado."""
    from decimal import Decimal, InvalidOperation
    from django.db.models import Max
    orc = get_object_or_404(Orcamento, pk=orcamento_pk)
    rotulo      = request.POST.get("rotulo", "").strip()
    perc_raw    = request.POST.get("percentual", "").replace(",", ".").strip()
    if not perc_raw:
        return HttpResponse("Percentual é obrigatório.", status=400)
    try:
        perc = Decimal(perc_raw)
    except InvalidOperation:
        return HttpResponse("Percentual inválido.", status=400)
    max_ordem = orc.ajustes.aggregate(m=Max("ordem"))["m"] or 0
    AjusteOrcamento.objects.create(
        orcamento=orc, rotulo=rotulo, percentual=perc, ordem=max_ordem + 1
    )
    return _render_itens_partial(request, orc)


@login_required
@require_http_methods(["POST"])
def orcamento_ajuste_delete(request, orcamento_pk, ajuste_pk):
    """POST: remove coluna de ajuste e retorna partial atualizado."""
    orc    = get_object_or_404(Orcamento, pk=orcamento_pk)
    ajuste = get_object_or_404(AjusteOrcamento, pk=ajuste_pk, orcamento=orc)
    ajuste.delete()
    return _render_itens_partial(request, orc)
