from decimal import Decimal, InvalidOperation

from django import template

register = template.Library()


@register.filter
def brl(value):
    """Formata um valor Decimal/float como moeda brasileira. Ex: 1500.50 → '1.500,50'"""
    if value is None or value == "":
        return "-"
    try:
        v = Decimal(str(value)).quantize(Decimal("0.01"))
    except InvalidOperation:
        return str(value)
    # Formata com separador de milhar (.) e decimal (,)
    formatted = f"{v:,.2f}"          # '1,500.50'  (locale EN)
    formatted = formatted.replace(",", "X").replace(".", ",").replace("X", ".")  # '1.500,50'
    return formatted


@register.filter
def intdot(value):
    """Formata inteiro com separador de milhar brasileiro. Ex: 1500 -> '1.500'"""
    if value is None or value == "":
        return "-"
    try:
        v = int(Decimal(str(value)))
    except (InvalidOperation, ValueError, TypeError):
        return str(value)
    return f"{v:,}".replace(",", ".")


@register.filter
def brl_k(value):
    """Formata valor BRL com abreviação de milhar/milhão para uso em KPIs.
    Ex: 125631.40 → '125,6 mil' | 1234567 → '1,2 mi' | 850 → '850,00'"""
    if value is None or value == "":
        return "-"
    try:
        v = Decimal(str(value))
    except InvalidOperation:
        return str(value)

    abs_v = abs(v)
    sign = "-" if v < 0 else ""

    if abs_v >= Decimal("1000000"):
        abbr = (abs_v / Decimal("1000000")).quantize(Decimal("0.1"))
        formatted = f"{abbr:,.1f}".replace(",", "X").replace(".", ",").replace("X", ".")
        return f"{sign}{formatted}mi"
    elif abs_v >= Decimal("1000"):
        abbr = (abs_v / Decimal("1000")).quantize(Decimal("0.1"))
        formatted = f"{abbr:,.1f}".replace(",", "X").replace(".", ",").replace("X", ".")
        return f"{sign}{formatted}k"
    else:
        return brl(value)


@register.filter
def get_item(mapping, key):
    if mapping is None:
        return None
    return mapping.get(key)


# ── Ícones de traço (padrão visual dos painéis do CT) ─────────────────────
ICONES_CT = {
    "menu": "M4 6h16M4 12h16M4 18h16",
    "inicio": "M3 11l9-8 9 8M5 10v10h14V10",
    "busca": "M11 18a7 7 0 1 0 0-14 7 7 0 0 0 0 14zM20 20l-4-4",
    "painel": "M5 21v-4M10 21v-7M15 21v-5M20 21v-9M3 11l6-5 4 3 8-6M16 3h5v5",
    "requisicao": "M9 4h6v3H9zM7 5H5v16h14V5h-2M9 13l2 2 4-4",
    "processo": "M3 6h6l2 2h10v12H3zM3 10h18",
    "novo": "M14 3H6v18h12V7zM14 3v4h4M12 11v6M9 14h6",
    "lista": "M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01",
    "ordenar": "M7 4v16M3 16l4 4 4-4M14 6h7M14 12h5M14 18h3",
    "calendario": "M4 5h16v15H4zM4 10h16M8 3v4M16 3v4M8 14h2M14 14h2M8 17h2",
    "dinheiro": "M3 7h18v10H3zM12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM6 10v4M18 10v4",
    "decisao": "M12 3v18M5 7h14M5 7l-3 6a3 3 0 0 0 6 0zM19 7l-3 6a3 3 0 0 0 6 0zM8 21h8",
    "enviar": "M22 2L11 13M22 2l-7 20-4-9-9-4z",
    "globo": "M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20zM2 12h20M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10z",
    "entrar": "M15 3h4v18h-4M10 17l5-5-5-5M15 12H3",
    "sair": "M9 21H5V3h4M16 17l5-5-5-5M21 12H9",
    "voltar": "M19 12H5M11 18l-6-6 6-6",
    "perfil": "M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM4 21v-1a8 8 0 0 1 16 0v1",
    "chave": "M15 3a6 6 0 1 1-5.7 7.9L3 17v4h4v-2h2v-2h2l1.1-1.1A6 6 0 0 1 15 3zM16.5 7.5h.01",
    "usuarios": "M9 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM2 21v-1a6 6 0 0 1 12 0v1M16 3.5a4 4 0 0 1 0 7M22 21v-1a6 6 0 0 0-4-5.6",
    "listas": "M4 4h16v16H4zM4 10h16M10 4v16",
    "escudo": "M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6zM9 12l2 2 4-4",
    "info": "M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20zM12 11v6M12 7.5v.5",
    "filtro": "M3 5h18l-7 8v6l-4 2v-8z",
    "chevron": "M6 9l6 6 6-6",
    "fechar": "M6 6l12 12M18 6L6 18",
    "instagram": "M3 8h4l2-3h6l2 3h4v12H3zM12 17a4 4 0 1 0 0-8 4 4 0 0 0 0 8z",
    "atendimento": "M4 4h16v12H8l-4 4zM8 9h8M8 12h5",
}


@register.simple_tag
def icone(nome: str, classe: str = "ic"):
    """SVG de traço 24×24 (fill none, stroke currentColor), como nos painéis do CT."""
    from django.utils.html import format_html

    caminho = ICONES_CT.get(nome, ICONES_CT["info"])
    return format_html(
        '<svg class="{}" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="{}"/></svg>',
        classe,
        caminho,
    )
