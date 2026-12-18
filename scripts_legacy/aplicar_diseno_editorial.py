with open("app_promos.py", "r", encoding="utf-8") as f:
    code = f.read()

# 1. Reemplazar paleta + tipografías Google Fonts + CSS editorial cálido y sutil
inicio_paleta = code.find("if es_claro:")
fin_css = code.find('# ==============================================================================\n# 1. BARRA SUPERIOR')

nuevo_bloque_visual = '''if es_claro:
    BG_APP = "#F8F7F4"           # Papel marfil suave, cálido y descansado
    BG_SIDEBAR = "#FFFFFF"
    BG_CARD = "#FFFFFF"
    BORDER_CARD = "#EAE6DF"      # Borde arena sutil
    TEXT_PRIMARY = "#1C1917"     # Carbón cálido (menos duro que #000)
    TEXT_SECONDARY = "#57534E"   # Piedra media
    ACCENT_MAIN = "#0F2C59"      # Azul marino editorial profundo
    ACCENT_WARM = "#B45309"      # Ámbar tostado sutil para detalles
    BADGE_OFF_BG = "#0F2C59"
    BADGE_OFF_TXT = "#FFFFFF"
    CHAT_BG = "#FFFFFF"
    CHAT_MSG_BG = "#F5F3EE"
    BTN_SEC_BG = "#FFFFFF"
    BTN_SEC_TXT = "#1C1917"
    BTN_SEC_BORDER = "#DDD8CE"
    BTN_SEC_HOVER_BG = "#F3F1EC"
    BTN_SEC_HOVER_BORDER = "#0F2C59"
    BTN_PRI_BG = "#0F2C59"
    BTN_PRI_TXT = "#FFFFFF"
    INPUT_BG = "#FFFFFF"
    INPUT_TXT = "#1C1917"
    INPUT_BORDER = "#DDD8CE"
    CARD_SHADOW = "0 2px 10px rgba(28, 25, 23, 0.04)"
    CARD_SHADOW_HOVER = "0 10px 24px rgba(15, 44, 89, 0.09)"
else:
    BG_APP = "#111317"           # Carbón nocturno cálido
    BG_SIDEBAR = "#171A20"
    BG_CARD = "#1A1D24"
    BORDER_CARD = "#282C36"
    TEXT_PRIMARY = "#F3F4F6"
    TEXT_SECONDARY = "#9CA3AF"
    ACCENT_MAIN = "#60A5FA"
    ACCENT_WARM = "#FBBF24"
    BADGE_OFF_BG = "#1D4ED8"
    BADGE_OFF_TXT = "#FFFFFF"
    CHAT_BG = "#171A20"
    CHAT_MSG_BG = "#222630"
    BTN_SEC_BG = "#1F232D"
    BTN_SEC_TXT = "#F3F4F6"
    BTN_SEC_BORDER = "#323846"
    BTN_SEC_HOVER_BG = "#282D3A"
    BTN_SEC_HOVER_BORDER = "#60A5FA"
    BTN_PRI_BG = "#2563EB"
    BTN_PRI_TXT = "#FFFFFF"
    INPUT_BG = "#1F232D"
    INPUT_TXT = "#F3F4F6"
    INPUT_BORDER = "#323846"
    CARD_SHADOW = "0 2px 10px rgba(0, 0, 0, 0.22)"
    CARD_SHADOW_HOVER = "0 10px 24px rgba(0, 0, 0, 0.38)"

st.markdown(f"""
<style>
    @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=Plus+Jakarta+Sans:wght@600;700;800&display=swap');

    html, body, .stApp {{
        color-scheme: {"light" if es_claro else "dark"} !important;
        background-color: {BG_APP} !important;
        color: {TEXT_PRIMARY} !important;
        font-family: 'Inter', -apple-system, BlinkMacSystemFont, sans-serif !important;
        letter-spacing: -0.01em;
    }}
    h1, h2, h3, .macro-topbar-title, .promo-comercio, .promo-badge-off {{
        font-family: 'Plus Jakarta Sans', 'Inter', sans-serif !important;
    }}
    :root {{
        --primary-color: {ACCENT_MAIN} !important;
        --background-color: {BG_APP} !important;
        --secondary-background-color: {BG_SIDEBAR} !important;
        --text-color: {TEXT_PRIMARY} !important;
    }}

    /* Ocultar chrome técnico de Streamlit */
    header[data-testid="stHeader"],
    div[data-testid="stToolbar"],
    div[data-testid="stDecoration"] {{
        display: none !important;
    }}

    /* Contenedor de filtros lateral con aire editorial */
    div[data-testid="stVerticalBlockBorderWrapper"] {{
        background-color: {BG_SIDEBAR} !important;
        border: 1px solid {BORDER_CARD} !important;
        border-radius: 14px !important;
        box-shadow: {CARD_SHADOW} !important;
    }}

    .filter-section-label {{
        font-family: 'Plus Jakarta Sans', sans-serif;
        font-size: 0.78rem;
        font-weight: 700;
        text-transform: uppercase;
        letter-spacing: 0.06em;
        color: {TEXT_SECONDARY};
        margin: 4px 0 8px 0;
    }}

    /* Botones con tacto suave y tipografía cuidada */
    .stApp button[kind="secondary"] {{
        background-color: {BTN_SEC_BG} !important;
        color: {BTN_SEC_TXT} !important;
        border: 1px solid {BTN_SEC_BORDER} !important;
        border-radius: 9px !important;
        font-weight: 500 !important;
        font-size: 0.86rem !important;
        transition: all 0.16s ease !important;
    }}
    .stApp button[kind="secondary"] p {{
        color: {BTN_SEC_TXT} !important;
    }}
    .stApp button[kind="secondary"]:hover {{
        background-color: {BTN_SEC_HOVER_BG} !important;
        border-color: {BTN_SEC_HOVER_BORDER} !important;
    }}

    .stApp button[kind="primary"] {{
        background-color: {BTN_PRI_BG} !important;
        color: {BTN_PRI_TXT} !important;
        border: 1px solid {BTN_PRI_BG} !important;
        border-radius: 9px !important;
        font-weight: 600 !important;
        font-size: 0.86rem !important;
    }}
    .stApp button[kind="primary"] p {{
        color: {BTN_PRI_TXT} !important;
    }}

    /* Inputs y Selectboxes */
    div[data-testid="stTextInput"] div[data-baseweb="input"],
    div[data-testid="stTextInput"] div[data-baseweb="base-input"],
    div[data-testid="stTextInput"] input,
    div[data-testid="stSelectbox"] div[data-baseweb="select"] > div,
    div[data-testid="stSelectbox"] div[data-baseweb="select"] > div > div {{
        background-color: {INPUT_BG} !important;
        color: {INPUT_TXT} !important;
        -webkit-text-fill-color: {INPUT_TXT} !important;
        border-color: {INPUT_BORDER} !important;
        border-radius: 9px !important;
        height: 40px !important;
        min-height: 40px !important;
    }}
    div[data-testid="stTextInput"] {{
        margin: 0 !important;
    }}
    div[data-testid="stSelectbox"] svg {{
        fill: {INPUT_TXT} !important;
        color: {INPUT_TXT} !important;
    }}
    div[data-baseweb="popover"],
    div[data-baseweb="popover"] > div,
    ul[role="listbox"],
    ul[role="listbox"] li {{
        background-color: {INPUT_BG} !important;
        color: {INPUT_TXT} !important;
    }}
    ul[role="listbox"] li:hover {{
        background-color: {BTN_SEC_HOVER_BG} !important;
    }}

    /* Acordeones y Checkboxes */
    .stApp details {{
        background-color: {BG_CARD} !important;
        border: 1px solid {BORDER_CARD} !important;
        border-radius: 10px !important;
    }}
    .stApp details summary {{
        background-color: {BG_APP} !important;
        color: {TEXT_PRIMARY} !important;
        border-radius: 9px !important;
        font-weight: 600 !important;
        font-size: 0.86rem !important;
    }}
    div[data-testid="stCheckbox"] [data-baseweb="checkbox"] > div:first-child {{
        background-color: {INPUT_BG} !important;
        border: 1.5px solid {INPUT_BORDER} !important;
        border-radius: 5px !important;
    }}
    div[data-testid="stCheckbox"] [data-baseweb="checkbox"]:has(input:checked) > div:first-child {{
        background-color: {ACCENT_MAIN} !important;
        border-color: {ACCENT_MAIN} !important;
    }}
    div[data-testid="stRadio"] [role="radiogroup"] label > div:first-child {{
        background-color: {INPUT_BG} !important;
        border-color: {ACCENT_MAIN} !important;
    }}
    div[data-testid="stRadio"] label,
    div[data-testid="stRadio"] label p {{
        color: {TEXT_PRIMARY} !important;
        font-size: 0.84rem !important;
    }}

    /* Cabecera cálida y sobria (sin sensación de plantilla) */
    .macro-topbar {{
        background: linear-gradient(120deg, #0F2C59 0%, #163A70 100%);
        color: #FFFFFF;
        padding: 12px 20px;
        border-radius: 12px;
        height: 62px;
        display: flex;
        align-items: center;
        justify-content: space-between;
        box-shadow: 0 4px 16px rgba(15, 44, 89, 0.14);
    }}
    .macro-topbar-title {{
        font-size: 1.16rem;
        font-weight: 700;
        color: #FFFFFF !important;
        margin: 0;
        letter-spacing: -0.02em;
        white-space: nowrap;
    }}
    .macro-topbar-sub {{
        font-size: 0.79rem;
        color: rgba(255, 255, 255, 0.82) !important;
        margin: 2px 0 0 0;
    }}

    /* Línea de estado editorial */
    .breadcrumb-bar {{
        font-size: 0.84rem;
        color: {TEXT_SECONDARY};
        margin: 6px 0 14px 0;
        padding: 9px 14px;
        background: {BG_CARD};
        border: 1px solid {BORDER_CARD};
        border-radius: 10px;
    }}
    .breadcrumb-bar b {{
        color: {TEXT_PRIMARY};
    }}

    /* Tarjeta estilo catálogo editorial argentino */
    .promo-card {{
        background-color: {BG_CARD};
        border: 1px solid {BORDER_CARD};
        border-radius: 14px;
        padding: 18px;
        height: 100%;
        display: flex;
        flex-direction: column;
        justify-content: space-between;
        box-shadow: {CARD_SHADOW};
        transition: transform 0.18s ease, box-shadow 0.18s ease, border-color 0.18s ease;
        margin-bottom: 14px;
    }}
    .promo-card:hover {{
        transform: translateY(-2px);
        box-shadow: {CARD_SHADOW_HOVER};
        border-color: {ACCENT_MAIN};
    }}
    .promo-card-header {{
        display: flex;
        align-items: center;
        justify-content: space-between;
        margin-bottom: 14px;
    }}
    .promo-entidad-name {{
        font-weight: 600;
        font-size: 0.90rem;
        color: {TEXT_PRIMARY};
    }}
    .promo-rubro-tag {{
        font-size: 0.73rem;
        color: {TEXT_SECONDARY};
        background-color: {BG_APP};
        padding: 3px 8px;
        border-radius: 6px;
        font-weight: 500;
    }}
    .promo-hero-row {{
        display: flex;
        align-items: baseline;
        flex-wrap: wrap;
        gap: 8px;
        margin-bottom: 8px;
    }}
    .promo-badge-off {{
        background-color: {BADGE_OFF_BG};
        color: {BADGE_OFF_TXT};
        font-weight: 800;
        font-size: 1.02rem;
        padding: 4px 11px;
        border-radius: 7px;
        letter-spacing: -0.02em;
        font-variant-numeric: tabular-nums;
    }}
    .promo-badge-cuotas {{
        background-color: {BG_APP};
        color: {TEXT_PRIMARY};
        border: 1px solid {BORDER_CARD};
        font-weight: 600;
        font-size: 0.79rem;
        padding: 4px 9px;
        border-radius: 7px;
    }}
    .promo-comercio {{
        font-size: 1.06rem;
        font-weight: 700;
        color: {TEXT_PRIMARY};
        margin: 6px 0 6px 0;
        line-height: 1.32;
        letter-spacing: -0.015em;
    }}
    .promo-meta {{
        font-size: 0.83rem;
        color: {TEXT_SECONDARY};
        margin-bottom: 4px;
        line-height: 1.4;
    }}
    .promo-tope {{
        font-size: 0.88rem;
        font-weight: 600;
        color: {TEXT_PRIMARY};
        margin-top: 10px;
        font-variant-numeric: tabular-nums;
    }}
    .promo-optima {{
        font-size: 0.79rem;
        color: {ACCENT_WARM};
        font-weight: 500;
        margin-top: 2px;
    }}
    .promo-pago-line {{
        font-size: 0.82rem;
        color: {TEXT_SECONDARY};
        margin-top: 12px;
        padding-top: 10px;
        border-top: 1px dashed {BORDER_CARD};
    }}
    .promo-pago-line b {{
        color: {TEXT_PRIMARY};
        font-weight: 600;
    }}
    .promo-footer-tag {{
        margin-top: 8px;
        font-size: 0.75rem;
        color: {TEXT_SECONDARY};
        line-height: 1.35;
    }}

    /* Widget flotante chat abajo a la derecha */
    div.element-container:has(#anchor-chat-fab) {{
        display: none !important;
    }}
    div.element-container:has(#anchor-chat-fab) + div.element-container:has(div[data-testid="stVerticalBlockBorderWrapper"]) {{
        position: fixed !important;
        bottom: 108px !important;
        right: 20px !important;
        z-index: 999999 !important;
        width: 370px !important;
        max-width: calc(100vw - 40px) !important;
        background-color: {CHAT_BG} !important;
        border: 1.5px solid {ACCENT_MAIN} !important;
        border-radius: 14px !important;
        box-shadow: 0 16px 40px rgba(0, 0, 0, 0.25) !important;
    }}
    div.element-container:has(#anchor-chat-fab) + div.element-container:has(div[data-testid="stVerticalBlockBorderWrapper"]) div[data-testid="stVerticalBlockBorderWrapper"] {{
        background-color: {CHAT_BG} !important;
        border: none !important;
        padding: 12px !important;
    }}
    div.element-container:has(#anchor-chat-fab) + div.element-container div[data-testid="stChatMessage"] {{
        background-color: {CHAT_MSG_BG} !important;
        border: 1px solid {BORDER_CARD} !important;
        border-radius: 10px !important;
        padding: 8px 10px !important;
    }}
    div.element-container:has(#anchor-chat-fab) + div.element-container:has(button),
    div.element-container:has(#anchor-chat-fab) + div.element-container + div.element-container:has(button) {{
        position: fixed !important;
        bottom: 58px !important;
        right: 20px !important;
        z-index: 999999 !important;
        width: auto !important;
    }}
    div.element-container:has(#anchor-chat-fab) + div.element-container:has(button) button,
    div.element-container:has(#anchor-chat-fab) + div.element-container + div.element-container:has(button) button {{
        background-color: {ACCENT_MAIN} !important;
        color: #FFFFFF !important;
        border: 1px solid rgba(255, 255, 255, 0.22) !important;
        border-radius: 999px !important;
        padding: 9px 18px !important;
        font-weight: 600 !important;
        box-shadow: 0 6px 20px rgba(15, 44, 89, 0.28) !important;
    }}
    div.element-container:has(#anchor-chat-fab) + div.element-container:has(button) button p,
    div.element-container:has(#anchor-chat-fab) + div.element-container + div.element-container:has(button) button p {{
        color: #FFFFFF !important;
    }}
</style>
""", unsafe_allow_html=True)

'''

if inicio_paleta != -1 and fin_css != -1:
    code = code[:inicio_paleta] + nuevo_bloque_visual + code[fin_css:]

# 2. Suavizar microcopy de la cabecera y los filtros laterales (sin emojis numerados de robot)
code = code.replace(
    '<div class="macro-topbar-title" style="font-size: 1.15rem; white-space: nowrap;">💳 Radar Central de Beneficios</div>\n            <div class="macro-topbar-sub" style="font-size: 0.78rem;">Hoy es <b>{dia_hoy_nombre}</b> • Comparador de tarjetas y billeteras</div>',
    '<div class="macro-topbar-title">Radar Central de Beneficios</div>\n            <div class="macro-topbar-sub">Buen {dia_hoy_nombre.lower()} · Elegí dónde te conviene pagar hoy</div>'
)

reemplazos_copy = [
    ('st.markdown("### 1️⃣ ¿Cuándo comprás?")', 'st.markdown(\'<div class="filter-section-label">Día de compra</div>\', unsafe_allow_html=True)'),
    ('st.markdown("### 2️⃣ Tus Bancos y Billeteras")', 'st.markdown(\'<div class="filter-section-label">Tus bancos y billeteras</div>\', unsafe_allow_html=True)'),
    ('with st.expander("🏦 Elegir mis entidades", expanded=True):', 'with st.expander("Seleccionar entidades", expanded=True):'),
    ('st.markdown("### 3️⃣ Atajos rápidos")', 'st.markdown(\'<div class="filter-section-label">Condiciones especiales</div>\', unsafe_allow_html=True)'),
    ('st.markdown("### 4️⃣ ¿Qué vas a comprar?")', 'st.markdown(\'<div class="filter-section-label">Rubros</div>\', unsafe_allow_html=True)'),
    ('with st.expander("💎 Segmento / Paquete", expanded=False):', 'with st.expander("Segmento o paquete", expanded=False):'),
    ('st.button("🔄 Limpiar todos los filtros", use_container_width=True)', 'st.button("Restablecer filtros", use_container_width=True)'),
]
for viejo, nuevo in reemplazos_copy:
    code = code.replace(viejo, nuevo)

# 3. Actualizar plantilla HTML de la tarjeta al layout editorial
inicio_tarjeta = code.find("                    optima_html = f'<div class=\"promo-meta\">Tope cubierto")
fin_tarjeta = code.find("                    st.markdown(html_tarjeta, unsafe_allow_html=True)") + len("                    st.markdown(html_tarjeta, unsafe_allow_html=True)")

nueva_tarjeta_editorial = '''                    optima_html = f'<div class="promo-optima">Aprovechás el tope máximo hasta {compra_fmt}</div>'
                        else:
                            optima_html = ""
                    else:
                        tope_txt = "Sin tope informado"
                        optima_html = ""

                    html_tarjeta = (
                        f'<div class="promo-card">'
                        f'<div>'
                        f'<div class="promo-card-header">'
                        f'<div style="display:flex; align-items:center; gap:9px;">{logo_html}<span class="promo-entidad-name">{row["entidad"]}</span></div>'
                        f'<span class="promo-rubro-tag">{row["rubro"]}</span>'
                        f'</div>'
                        f'<div class="promo-hero-row"><span class="promo-badge-off">{pct_txt}</span>{cuotas_html}</div>'
                        f'<div class="promo-comercio">{row["comercio"]}</div>'
                        f'<div class="promo-meta">{row["segmento"]} · {row["dias_semana"]}</div>'
                        f'<div class="promo-tope">{tope_txt}</div>'
                        f'{optima_html}'
                        f'</div>'
                        f'<div>'
                        f'<div class="promo-pago-line">Pagando con <b>{row["medio_pago"]}</b></div>'
                        f'<div class="promo-footer-tag">{row["vigencia_detalle"]}</div>'
                        f'</div>'
                        f'</div>'
                    )
                    st.markdown(html_tarjeta, unsafe_allow_html=True)'''

if inicio_tarjeta != -1 and fin_tarjeta != -1:
    code = code[:inicio_tarjeta] + nueva_tarjeta_editorial + code[fin_tarjeta:]

with open("app_promos.py", "w", encoding="utf-8") as f:
    f.write(code)

import py_compile
py_compile.compile("app_promos.py", doraise=True)
print("✅ Diseño editorial cálido aplicado y compilado sin errores.")
