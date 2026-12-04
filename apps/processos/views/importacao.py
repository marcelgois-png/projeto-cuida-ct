from __future__ import annotations

from django.contrib import messages
from django.http import HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods


# ── Importação em lote ───────────────────────────────────────────────────────

@require_http_methods(["GET"])
def modelo_planilha_processos(request):
    """GET: gera e retorna o modelo XLSX para preenchimento e importação."""
    from ..importers import gerar_modelo_xlsx
    content = gerar_modelo_xlsx()
    response = HttpResponse(
        content,
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    response["Content-Disposition"] = 'attachment; filename="modelo_processos.xlsx"'
    return response


@require_http_methods(["POST"])
def importar_processos(request):
    """POST: recebe arquivo XLSX e importa processos em lote."""
    from ..importers import ProcessoImporter
    arquivo = request.FILES.get("arquivo")
    if not arquivo:
        messages.error(request, "Nenhum arquivo enviado.")
        return redirect(reverse("processos:lista"))
    try:
        importer = ProcessoImporter()
        resultado = importer.import_file(arquivo)
    except Exception as exc:  # noqa: BLE001
        messages.error(request, f"Erro ao processar o arquivo: {exc}")
        return redirect(reverse("processos:lista"))

    criados    = resultado.get("criados", 0)
    atualizados = resultado.get("atualizados", 0)
    interessados_importados = resultado.get("interessados_importados", 0)
    interessados_ignorados = resultado.get("interessados_ignorados", 0)
    erros      = resultado.get("erros", [])
    erros.extend(resultado.get("interessados_erros", []))
    col_info   = resultado.get("colunas", [])

    # Colunas não mapeadas (aviso único)
    nao_mapeadas = [c["original"] for c in col_info if not c["mapeado"] and c["original"]]
    if nao_mapeadas:
        messages.warning(request, "Colunas não reconhecidas (ignoradas): " + ", ".join(nao_mapeadas))

    if erros:
        for erro in erros[:10]:
            messages.warning(request, erro)
        if len(erros) > 10:
            messages.warning(request, f"… e mais {len(erros) - 10} aviso(s) omitido(s).")

    if criados or atualizados or interessados_importados:
        partes = []
        if criados:
            partes.append(f"{criados} processo(s) criado(s)")
        if atualizados:
            partes.append(f"{atualizados} processo(s) atualizado(s)")
        if interessados_importados:
            partes.append(f"{interessados_importados} interessado(s) importado(s)")
        if interessados_ignorados:
            partes.append(f"{interessados_ignorados} interessado(s) ignorado(s)")
        messages.success(request, "Importação concluída: " + " e ".join(partes) + ".")
    elif not erros:
        messages.info(request, "Nenhum processo foi importado (planilha vazia ou sem dados novos).")

    return redirect(reverse("processos:lista"))


@require_http_methods(["POST"])
def diagnosticar_planilha(request):
    """POST: analisa planilha sem importar — retorna mapeamento de colunas."""
    from ..importers import ProcessoImporter, HEADER_NAMES
    arquivo = request.FILES.get("arquivo")
    if not arquivo:
        return render(request, "processos/_diagnostico.html", {"erro": "Nenhum arquivo enviado."})
    try:
        importer = ProcessoImporter()
        wb = __import__("openpyxl").load_workbook(arquivo, read_only=True, data_only=True)
        sheet = next(
            (wb[name] for name in wb.sheetnames if name.strip().upper() == "PROCESSOS"),
            wb.active,
        )
        _, col_info = importer._sheet_to_dicts(sheet)
    except Exception as exc:
        return render(request, "processos/_diagnostico.html", {"erro": str(exc)})

    return render(request, "processos/_diagnostico.html", {
        "col_info": col_info,
        "campos_esperados": HEADER_NAMES,
        "mapeadas":    [c for c in col_info if c["mapeado"] and not c.get("ignorado") and c["original"]],
        "ignoradas":   [c for c in col_info if c.get("ignorado") and c["original"]],
        "nao_mapeadas":[c for c in col_info if not c["mapeado"] and c["original"]],
    })
