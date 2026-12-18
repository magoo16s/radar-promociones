import py_compile

with open("app_promos.py", "r", encoding="utf-8") as f:
    code = f.read()

old_header_css = """    .promo-card-header {{
        display: flex;
        align-items: center;
        justify-content: space-between;
        margin-bottom: 14px;
    }}
    .promo-entidad-name {{
        font-weight: 700;
        font-size: 0.91rem;
        color: {TEXT_PRIMARY};
    }}
    .promo-rubro-tag {{
        font-size: 0.72rem;
        color: {TEXT_SECONDARY};
        background-color: {BG_APP};
        border: 1px solid {BORDER_CARD};
        padding: 3px 9px;
        border-radius: 999px;
        font-weight: 500;
    }}"""

new_header_css = """    .promo-card-header {{
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 8px;
        min-height: 32px;
        margin-bottom: 14px;
    }}
    .promo-entidad-wrap {{
        display: flex;
        align-items: center;
        gap: 8px;
        flex-shrink: 0;
        white-space: nowrap;
    }}
    .promo-entidad-name {{
        font-weight: 700;
        font-size: 0.90rem;
        color: {TEXT_PRIMARY};
        white-space: nowrap;
        line-height: 1.2;
    }}
    .promo-rubro-tag {{
        font-size: 0.71rem;
        color: {TEXT_SECONDARY};
        background-color: {BG_APP};
        border: 1px solid {BORDER_CARD};
        padding: 3px 9px;
        border-radius: 999px;
        font-weight: 500;
        white-space: nowrap;
        overflow: hidden;
        text-overflow: ellipsis;
        max-width: 128px;
        flex-shrink: 1;
    }}"""

if old_header_css not in code:
    raise RuntimeError("No se encontró el bloque CSS de .promo-card-header")

code = code.replace(old_header_css, new_header_css, 1)

old_header_html = '<div style="display:flex; align-items:center; gap:9px;">{logo_html}<span class="promo-entidad-name">{row["entidad"]}</span></div>'
new_header_html = '<div class="promo-entidad-wrap">{logo_html}<span class="promo-entidad-name">{row["entidad"]}</span></div>'

code = code.replace(old_header_html, new_header_html)

# También agregar title={row["rubro"]} para que al apoyar el mouse sobre un rubro abreviado se lea completo
code = code.replace(
    '<span class="promo-rubro-tag">{row["rubro"]}</span>',
    '<span class="promo-rubro-tag" title="{row["rubro"]}">{row["rubro"]}</span>'
)

with open("app_promos.py", "w", encoding="utf-8") as f:
    f.write(code)

py_compile.compile("app_promos.py", doraise=True)
print("✅ Cabeceras de bancos/fintech unificadas en una sola línea.")
