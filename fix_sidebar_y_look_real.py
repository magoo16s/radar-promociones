with open("app_promos.py", "r") as f:
    code = f.read()

# 1. Estado para controlar sidebar abierta/cerrada con botón propio
if '"sidebar_abierta"' not in code:
    code = code.replace(
        'if "tema_ui" not in st.session_state:',
        'if "sidebar_abierta" not in st.session_state:\n    st.session_state.sidebar_abierta = True\n\nif "tema_ui" not in st.session_state:'
    )

# 2. CSS sobrio, sin ruido de "AI" y con control real de visibilidad del sidebar
inicio_style = code.find('st.markdown(f"""\n<style>')
fin_style = code.find('# ==============================================================================\n# 1. BARRA SUPERIOR')

nuevo_css = '''if es_claro:
    BG_APP = "#F5F7FA"
    BG_SIDEBAR = "#FFFFFF"
    BG_CARD = "#FFFFFF"
    BORDER_CARD = "#E2E8F0"
    TEXT_PRIMARY = "#111827"
    TEXT_SECONDARY = "#4B5563"
    ACCENT_MAIN = "#002D72"
    BADGE_OFF_BG = "#002D72"
    BADGE_OFF_TXT = "#FFFFFF"
    CHAT_BG = "#FFFFFF"
    CHAT_MSG_BG = "#F3F4F6"
    BTN_SEC_BG = "#FFFFFF"
    BTN_SEC_TXT = "#111827"
    BTN_SEC_BORDER = "#D1D5DB"
    BTN_SEC_HOVER_BG = "#F0F4FF"
    BTN_SEC_HOVER_BORDER = "#002D72"
    BTN_PRI_BG = "#002D72"
    BTN_PRI_TXT = "#FFFFFF"
    INPUT_BG = "#FFFFFF"
    INPUT_TXT = "#111827"
    INPUT_BORDER = "#D1D5DB"
else:
    BG_APP = "#0B1120"
    BG_SIDEBAR = "#111827"
    BG_CARD = "#162032"
    BORDER_CARD = "#263349"
    TEXT_PRIMARY = "#F9FAFB"
    TEXT_SECONDARY = "#9CA3AF"
    ACCENT_MAIN = "#3B82F6"
    BADGE_OFF_BG = "#2563EB"
    BADGE_OFF_TXT = "#FFFFFF"
    CHAT_BG = "#111827"
    CHAT_MSG_BG = "#1E293B"
    BTN_SEC_BG = "#1E293B"
    BTN_SEC_TXT = "#F9FAFB"
    BTN_SEC_BORDER = "#334155"
    BTN_SEC_HOVER_BG = "#273549"
    BTN_SEC_HOVER_BORDER = "#3B82F6"
    BTN_PRI_BG = "#2563EB"
    BTN_PRI_TXT = "#FFFFFF"
    INPUT_BG = "#1E293B"
    INPUT_TXT = "#F9FAFB"
    INPUT_BORDER = "#334155"

sidebar_display = "flex" if st.session_state.sidebar_abierta else "none"

st.markdown(f"""
<style>
    html, body, .stApp {{
        color-scheme: {"light" if es_claro else "dark"} !important;
        background-color: {BG_APP} !important;
        color: {TEXT_PRIMARY} !important;
        font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif !important;
    }}
    :root {{
        --primary-color: {ACCENT_MAIN} !important;
        --background-color: {BG_APP} !important;
        --secondary-background-color: {BG_SIDEBAR} !important;
        --text-color: {TEXT_PRIMARY} !important;
    }}

    /* Ocultar barra superior de Streamlit pero mantener control propio de filtros */
    header[data-testid="stHeader"],
    div[data-testid="stToolbar"],
    div[data-testid="stDecoration"] {{
        display: none !important;
    }}

    /* Visibilidad controlada de la columna lateral de filtros */
    section[data-testid="stSidebar"] {{
        display: {sidebar_display} !important;
        background-color: {BG_SIDEBAR} !important;
        border-right: 1px solid {BORDER_CARD} !important;
    }}
    section[data-testid="stSidebar"] h1,
    section[data-testid="stSidebar"] h2,
    section[data-testid="stSidebar"] h3,
    section[data-testid="stSidebar"] p,
    section[data-testid="stSidebar"] label,
    section[data-testid="stSidebar"] span {{
        color: {TEXT_PRIMARY} !important;
    }}

    /* Botones sobrios acordes al tema */
    .stApp button[kind="secondary"],
    section[data-testid="stSidebar"] button[kind="secondary"] {{
        background-color: {BTN_SEC_BG} !important;
        color: {BTN_SEC_TXT} !important;
        border: 1px solid {BTN_SEC_BORDER} !important;
        border-radius: 6px !important;
        font-weight: 500 !important;
    }}
    .stApp button[kind="secondary"] p,
    section[data-testid="stSidebar"] button[kind="secondary"] p {{
        color: {BTN_SEC_TXT} !important;
    }}
    .stApp button[kind="secondary"]:hover,
    section[data-testid="stSidebar"] button[kind="secondary"]:hover {{
        background-color: {BTN_SEC_HOVER_BG} !important;
        border-color: {BTN_SEC_HOVER_BORDER} !important;
    }}

    .stApp button[kind="primary"],
    section[data-testid="stSidebar"] button[kind="primary"] {{
        background-color: {BTN_PRI_BG} !important;
        color: {BTN_PRI_TXT} !important;
        border: 1px solid {BTN_PRI_BG} !important;
        border-radius: 6px !important;
        font-weight: 600 !important;
    }}
    .stApp button[kind="primary"] p,
    section[data-testid="stSidebar"] button[kind="primary"] p {{
        color: {BTN_PRI_TXT} !important;
    }}

    /* Inputs y Selectboxes */
    div[data-testid="stTextInput"] div[data-baseweb="input"],
    div[data-testid="stTextInput"] div[data-baseweb="base-input"],
    div[data-testid="stTextInput"] input,
    div[data-testid="stNumberInput"] div[data-baseweb="input"],
    div[data-testid="stNumberInput"] div[data-baseweb="base-input"],
    div[data-testid="stNumberInput"] input,
    div[data-testid="stSelectbox"] div[data-baseweb="select"] > div,
    div[data-testid="stSelectbox"] div[data-baseweb="select"] > div > div {{
        background-color: {INPUT_BG} !important;
        color: {INPUT_TXT} !important;
        -webkit-text-fill-color: {INPUT_TXT} !important;
        border-color: {INPUT_BORDER} !important;
        border-radius: 6px !important;
        height: 38px !important;
        min-height: 38px !important;
    }}
    div[data-testid="stNumberInput"] {{
        margin-bottom: 0px !important;
    }}
    div[data-testid="stNumberInput"] label {{
        margin-bottom: 3px !important;
        font-size: 0.78rem !important;
        font-weight: 600 !important;
        color: {TEXT_SECONDARY} !important;
    }}
    div[data-testid="stNumberInput"] button {{
        background-color: {INPUT_BG} !important;
        color: {INPUT_TXT} !important;
        border-color: {INPUT_BORDER} !important;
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
    .stApp details,
    section[data-testid="stSidebar"] details {{
        background-color: {BG_CARD} !important;
        border: 1px solid {BORDER_CARD} !important;
        border-radius: 8px !important;
    }}
    .stApp details summary,
    section[data-testid="stSidebar"] details summary,
    section[data-testid="stSidebar"] details summary:hover,
    section[data-testid="stSidebar"] details[open] > summary {{
        background-color: {INPUT_BG} !important;
        color: {TEXT_PRIMARY} !important;
        border-radius: 6px !important;
        font-weight: 600 !important;
    }}
    section[data-testid="stSidebar"] details summary svg {{
        fill: {TEXT_PRIMARY} !important;
        color: {TEXT_PRIMARY} !important;
    }}
    div[data-testid="stCheckbox"] [data-baseweb="checkbox"] > div:first-child {{
        background-color: {INPUT_BG} !important;
        border: 1.5px solid {INPUT_BORDER} !important;
        border-radius: 4px !important;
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
    }}

    /* Cabecera sobria estilo portal comercial */
    .macro-topbar {{
        background-color: {ACCENT_MAIN};
        color: #FFFFFF;
        padding: 12px 18px;
        border-radius: 8px;
        height: 68px;
        display: flex;
        align-items: center;
        justify-content: space-between;
    }}
    .macro-topbar-title {{
        font-size: 1.25rem;
        font-weight: 700;
        color: #FFFFFF !important;
        margin: 0;
        line-height: 1.2;
    }}
    .macro-topbar-sub {{
        font-size: 0.80rem;
        color: rgba(255, 255, 255, 0.85) !important;
        margin: 2px 0 0 0;
    }}

    /* Breadcrumb discreto */
    .breadcrumb-bar {{
        font-size: 0.84rem;
        color: {TEXT_SECONDARY};
        margin: 6px 0 12px 0;
        padding: 7px 12px;
        background: {BG_CARD};
        border: 1px solid {BORDER_CARD};
        border-radius: 6px;
    }}
    .breadcrumb-bar b {{
        color: {TEXT_PRIMARY};
    }}

    /* Tarjetas sobrias estilo ficha comercial */
    .promo-card {{
        background-color: {BG_CARD};
        border: 1px solid {BORDER_CARD};
        border-radius: 8px;
        padding: 15px;
        height: 100%;
        display: flex;
        flex-direction: column;
        justify-content: space-between;
        margin-bottom: 12px;
    }}
    .promo-card:hover {{
        border-color: {ACCENT_MAIN};
    }}
    .promo-badge-off {{
        background-color: {BADGE_OFF_BG};
        color: {BADGE_OFF_TXT};
        font-weight: 700;
        font-size: 0.92rem;
        padding: 4px 10px;
        border-radius: 5px;
        display: inline-block;
    }}
    .promo-badge-cuotas {{
        background-color: {BG_APP};
        color: {TEXT_PRIMARY};
        border: 1px solid {BORDER_CARD};
        font-weight: 600;
        font-size: 0.80rem;
        padding: 4px 8px;
        border-radius: 5px;
        display: inline-block;
        margin-left: 6px;
    }}
    .promo-comercio {{
        font-size: 1.04rem;
        font-weight: 700;
        color: {TEXT_PRIMARY};
        margin: 10px 0 5px 0;
        line-height: 1.3;
    }}
    .promo-meta {{
        font-size: 0.84rem;
        color: {TEXT_SECONDARY};
        margin-bottom: 4px;
    }}
    .promo-tope {{
        font-size: 0.90rem;
        font-weight: 600;
        color: {TEXT_PRIMARY};
        margin-top: 8px;
    }}
    .promo-calc-line {{
        font-size: 0.84rem;
        font-weight: 600;
        color: {ACCENT_MAIN};
        margin-top: 4px;
    }}
    .promo-pago-line {{
        font-size: 0.82rem;
        color: {TEXT_SECONDARY};
        margin-top: 8px;
        padding-top: 8px;
        border-top: 1px solid {BORDER_CARD};
    }}
    .promo-footer-tag {{
        margin-top: 8px;
        font-size: 0.76rem;
        color: {TEXT_SECONDARY};
    }}

    /* Widget flotante chat abajo a la derecha */
    div[data-testid="stVerticalBlock"]:has(> div.element-container div#anchor-chat-fab) {{
        position: fixed !important;
        bottom: 20px !important;
        right: 20px !important;
        z-index: 999999 !important;
        width: 380px !important;
        max-width: 92vw !important;
        background: transparent !important;
        pointer-events: none !important;
    }}
    div[data-testid="stVerticalBlock"]:has(> div.element-container div#anchor-chat-fab) > div {{
        pointer-events: auto !important;
    }}
    div[data-testid="stVerticalBlock"]:has(> div.element-container div#anchor-chat-fab) div[data-testid="stVerticalBlockBorderWrapper"] {{
        background-color: {CHAT_BG} !important;
        border: 1.5px solid {ACCENT_MAIN} !important;
        border-radius: 12px !important;
        padding: 12px !important;
        box-shadow: 0 14px 36px rgba(0, 0, 0, 0.28) !important;
        margin-bottom: 10px !important;
    }}
    div[data-testid="stVerticalBlock"]:has(> div.element-container div#anchor-chat-fab) div[data-testid="stChatMessage"] {{
        background-color: {CHAT_MSG_BG} !important;
        border: 1px solid {BORDER_CARD} !important;
        border-radius: 8px !important;
        padding: 8px 10px !important;
    }}
    div[data-testid="stVerticalBlock"]:has(> div.element-container div#anchor-chat-fab) > div.element-container:last-child {{
        display: flex !important;
        justify-content: flex-end !important;
    }}
    div[data-testid="stVerticalBlock"]:has(> div.element-container div#anchor-chat-fab) > div.element-container:last-child div.stButton > button {{
        background-color: {ACCENT_MAIN} !important;
        color: #FFFFFF !important;
        border: 1px solid rgba(255, 255, 255, 0.25) !important;
        border-radius: 999px !important;
        padding: 9px 18px !important;
        font-weight: 600 !important;
        box-shadow: 0 6px 18px rgba(0, 0, 0, 0.25) !important;
    }}
    div[data-testid="stVerticalBlock"]:has(> div.element-container div#anchor-chat-fab) > div.element-container:last-child div.stButton > button p {{
        color: #FFFFFF !important;
    }}
</style>
""", unsafe_allow_html=True)

'''

if inicio_style != -1 and fin_style != -1:
    code = code[:inicio_style] + nuevo_css + code[fin_style:]

# 3. Agregar botón "☰ Filtros" en la barra superior para abrir/cerrar el panel lateral siempre
old_top = '''top_c1, top_c2, top_c3, top_c4 = st.columns([4.0, 2.5, 2.1, 1.4], vertical_alignment="bottom")

with top_c1:
    st.markdown(f"""
    <div class="macro-topbar">
        <div>
            <div class="macro-topbar-title">💳 Radar Central de Beneficios</div>
            <div class="macro-topbar-sub">Elegí qué tarjeta te conviene usar hoy • Hoy es <b>{dia_hoy_nombre}</b></div>
        </div>
    </div>
    """, unsafe_allow_html=True)'''

new_top = '''top_btn, top_c1, top_c2, top_c3, top_c4 = st.columns([1.0, 3.3, 2.4, 2.0, 1.3], vertical_alignment="bottom")

with top_btn:
    lbl_side = "☰ Filtros" if not st.session_state.sidebar_abierta else "✕ Filtros"
    if st.button(lbl_side, key="btn_toggle_sidebar_custom", use_container_width=True, type="primary" if not st.session_state.sidebar_abierta else "secondary"):
        st.session_state.sidebar_abierta = not st.session_state.sidebar_abierta
        st.rerun()

with top_c1:
    st.markdown(f"""
    <div class="macro-topbar">
        <div>
            <div class="macro-topbar-title">Radar de Beneficios</div>
            <div class="macro-topbar-sub">Hoy es <b>{dia_hoy_nombre}</b> • Promociones vigentes</div>
        </div>
    </div>
    """, unsafe_allow_html=True)'''

code = code.replace(old_top, new_top)

# 4. Simplificar tarjeta a diseño sobrio y limpio sin cajas chillonas ni semáforos de colores
old_card_block_start = code.find("                # Semáforo de frecuencia de tope")
old_card_block_end = code.find("                st.markdown(html_tarjeta, unsafe_allow_html=True)") + len("                st.markdown(html_tarjeta, unsafe_allow_html=True)")

tarjeta_sobria = '''                freq_txt = f" ({row['frecuencia_tope'].strip()})" if row["frecuencia_tope"].strip() else ""
                if row["tope_reintegro"] > 0:
                    tope_fmt = f"${int(row['tope_reintegro']):,}".replace(",", ".")
                    tope_txt = f"Tope {tope_fmt}{freq_txt}"
                    if row["porcentaje"] > 0:
                        compra_max = int((row["tope_reintegro"] * 100) / row["porcentaje"])
                        compra_fmt = f"${compra_max:,}".replace(",", ".")
                        optima_html = f'<div class="promo-meta">Tope cubierto hasta compras de {compra_fmt}</div>'
                    else:
                        optima_html = ""
                else:
                    tope_txt = "Sin tope informado"
                    optima_html = ""

                if gasto_est > 0 and row["ahorro_estimado"] > 0:
                    ah_fmt = f"${int(row['ahorro_estimado']):,}".replace(",", ".")
                    fin_fmt = f"${int(gasto_est - row['ahorro_estimado']):,}".replace(",", ".")
                    calc_html = f'<div class="promo-calc-line">Ahorrás {ah_fmt} · Pagás {fin_fmt}</div>'
                else:
                    calc_html = ""

                html_tarjeta = (
                    f'<div class="promo-card">'
                    f'<div>'
                    f'<div style="display:flex; align-items:center; justify-content:space-between; margin-bottom:10px;">'
                    f'<div style="display:flex; align-items:center; gap:8px;">{logo_html}<span style="font-weight:700; font-size:0.92rem;">{row["entidad"]}</span></div>'
                    f'<span style="font-size:0.75rem; color:{TEXT_SECONDARY};">{row["rubro"]}</span>'
                    f'</div>'
                    f'<div><span class="promo-badge-off">{pct_txt}</span>{cuotas_html}</div>'
                    f'<div class="promo-comercio">{row["comercio"]}</div>'
                    f'<div class="promo-meta">{row["segmento"]} · {row["dias_semana"]}</div>'
                    f'<div class="promo-tope">{tope_txt}</div>'
                    f'{optima_html}'
                    f'{calc_html}'
                    f'<div class="promo-pago-line">Medio de pago: <b>{row["medio_pago"]}</b></div>'
                    f'</div>'
                    f'<div class="promo-footer-tag">{row["vigencia_detalle"]}</div>'
                    f'</div>'
                )
                st.markdown(html_tarjeta, unsafe_allow_html=True)'''

if old_card_block_start != -1 and old_card_block_end != -1:
    code = code[:old_card_block_start] + tarjeta_sobria + code[old_card_block_end:]

with open("app_promos.py", "w") as f:
    f.write(code)

import py_compile
py_compile.compile("app_promos.py", doraise=True)
print("✅ Botón ☰ Filtros agregado y diseño de tarjetas sobrio aplicado.")
