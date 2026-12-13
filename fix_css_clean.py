with open("app_promos.py", "r") as f:
    code = f.read()

# Localizar desde 'if es_claro:' (donde empieza la paleta) hasta justo antes de '# BARRA SUPERIOR INSTITUCIONAL'
inicio = code.find("if es_claro:")
fin = code.find("# ==============================================================================\n# BARRA SUPERIOR INSTITUCIONAL")

bloque_css_limpio = '''if es_claro:
    BG_APP = "#F4F6F9"
    BG_SIDEBAR = "#FFFFFF"
    BG_CARD = "#FFFFFF"
    BORDER_CARD = "#E2E8F0"
    TEXT_PRIMARY = "#0F172A"
    TEXT_SECONDARY = "#475569"
    ACCENT_MAIN = "#0033A0"
    BADGE_OFF_BG = "#0033A0"
    BADGE_OFF_TXT = "#FFFFFF"
    CHAT_BG = "#FFFFFF"
    CHAT_MSG_BG = "#F1F5F9"
    BTN_SEC_BG = "#FFFFFF"
    BTN_SEC_TXT = "#0F172A"
    BTN_SEC_BORDER = "#CBD5E1"
    BTN_SEC_HOVER_BG = "#EFF6FF"
    BTN_SEC_HOVER_BORDER = "#0033A0"
    BTN_PRI_BG = "#0033A0"
    BTN_PRI_TXT = "#FFFFFF"
    INPUT_BG = "#FFFFFF"
    INPUT_TXT = "#0F172A"
    INPUT_BORDER = "#CBD5E1"
else:
    BG_APP = "#070D19"
    BG_SIDEBAR = "#0B1324"
    BG_CARD = "#0F1A30"
    BORDER_CARD = "#1E293B"
    TEXT_PRIMARY = "#F8FAFC"
    TEXT_SECONDARY = "#94A3B8"
    ACCENT_MAIN = "#38BDF8"
    BADGE_OFF_BG = "#10B981"
    BADGE_OFF_TXT = "#042F2E"
    CHAT_BG = "#0B1324"
    CHAT_MSG_BG = "#13203B"
    BTN_SEC_BG = "#13203B"
    BTN_SEC_TXT = "#F8FAFC"
    BTN_SEC_BORDER = "#2A3F66"
    BTN_SEC_HOVER_BG = "#1E325C"
    BTN_SEC_HOVER_BORDER = "#38BDF8"
    BTN_PRI_BG = "#0284C7"
    BTN_PRI_TXT = "#FFFFFF"
    INPUT_BG = "#13203B"
    INPUT_TXT = "#F8FAFC"
    INPUT_BORDER = "#2A3F66"

st.markdown(f"""
<style>
    /* Ocultar barra superior fantasma (Share / Deploy) */
    header[data-testid="stHeader"],
    div[data-testid="stToolbar"],
    div[data-testid="stDecoration"] {{
        display: none !important;
    }}

    /* Fondo general */
    .stApp {{
        background-color: {BG_APP} !important;
        color: {TEXT_PRIMARY} !important;
    }}

    /* Sidebar estilo columna izquierda Tienda Macro */
    section[data-testid="stSidebar"] {{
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

    /* Botones secundarios acordes al tema Claro / Oscuro */
    .stApp button[kind="secondary"],
    section[data-testid="stSidebar"] button[kind="secondary"] {{
        background-color: {BTN_SEC_BG} !important;
        color: {BTN_SEC_TXT} !important;
        border: 1px solid {BTN_SEC_BORDER} !important;
        border-radius: 8px !important;
        font-weight: 600 !important;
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

    /* Botones primarios (filtro activo) */
    .stApp button[kind="primary"],
    section[data-testid="stSidebar"] button[kind="primary"] {{
        background-color: {BTN_PRI_BG} !important;
        color: {BTN_PRI_TXT} !important;
        border: 1px solid {BTN_PRI_BG} !important;
        border-radius: 8px !important;
        font-weight: 700 !important;
    }}
    .stApp button[kind="primary"] p,
    section[data-testid="stSidebar"] button[kind="primary"] p {{
        color: {BTN_PRI_TXT} !important;
    }}

    /* Inputs y Selectboxes acordes al tema Claro / Oscuro */
    .stApp div[data-baseweb="base-input"],
    .stApp div[data-baseweb="input"],
    .stApp div[data-baseweb="select"] > div,
    section[data-testid="stSidebar"] div[data-baseweb="base-input"],
    section[data-testid="stSidebar"] div[data-baseweb="input"],
    section[data-testid="stSidebar"] div[data-baseweb="select"] > div {{
        background-color: {INPUT_BG} !important;
        color: {INPUT_TXT} !important;
        border: 1px solid {INPUT_BORDER} !important;
        border-radius: 8px !important;
    }}
    .stApp input,
    section[data-testid="stSidebar"] input {{
        color: {INPUT_TXT} !important;
    }}

    /* Acordeones (Bancos y Billeteras, Segmento, Medio de Pago y Mega-menu) */
    .stApp details,
    section[data-testid="stSidebar"] details {{
        background-color: {BG_CARD} !important;
        border: 1px solid {BORDER_CARD} !important;
        border-radius: 10px !important;
    }}
    .stApp details summary,
    section[data-testid="stSidebar"] details summary,
    section[data-testid="stSidebar"] details summary:hover,
    section[data-testid="stSidebar"] details[open] > summary {{
        background-color: {INPUT_BG} !important;
        color: {TEXT_PRIMARY} !important;
        border-radius: 8px !important;
        font-weight: 700 !important;
    }}
    section[data-testid="stSidebar"] details summary svg {{
        fill: {TEXT_PRIMARY} !important;
        color: {TEXT_PRIMARY} !important;
    }}

    /* Checkboxes limpios en Modo Claro y Oscuro */
    div[data-testid="stCheckbox"] label span:first-child {{
        background-color: {INPUT_BG} !important;
        border: 1.5px solid {INPUT_BORDER} !important;
        border-radius: 4px !important;
    }}
    div[data-testid="stCheckbox"] label:has(input:checked) span:first-child {{
        background-color: {ACCENT_MAIN} !important;
        border-color: {ACCENT_MAIN} !important;
    }}
    div[data-testid="stCheckbox"] input {{
        accent-color: {ACCENT_MAIN} !important;
    }}

    /* Top Navbar Azul Macro */
    .macro-topbar {{
        background: linear-gradient(90deg, #002677 0%, #0033A0 60%, #0044CC 100%);
        color: #FFFFFF;
        padding: 14px 22px;
        border-radius: 12px;
        display: flex;
        align-items: center;
        justify-content: space-between;
        margin-bottom: 12px;
        box-shadow: 0 4px 14px rgba(0, 51, 160, 0.18);
    }}
    .macro-topbar-title {{
        font-size: 1.35rem;
        font-weight: 800;
        letter-spacing: -0.3px;
        color: #FFFFFF !important;
        margin: 0;
    }}
    .macro-topbar-sub {{
        font-size: 0.82rem;
        color: #DBEAFE !important;
        margin: 0;
    }}

    /* Breadcrumb */
    .breadcrumb-bar {{
        font-size: 0.84rem;
        color: {TEXT_SECONDARY};
        margin: 6px 0 14px 0;
        padding: 8px 14px;
        background: {BG_CARD};
        border: 1px solid {BORDER_CARD};
        border-radius: 8px;
    }}
    .breadcrumb-bar b {{
        color: {ACCENT_MAIN};
    }}

    /* Tarjetas de promoción */
    .promo-card {{
        background-color: {BG_CARD};
        border: 1px solid {BORDER_CARD};
        border-radius: 12px;
        padding: 16px;
        height: 100%;
        display: flex;
        flex-direction: column;
        justify-content: space-between;
        box-shadow: 0 2px 8px rgba(15, 23, 42, 0.05);
        transition: transform 0.15s ease, box-shadow 0.15s ease;
        margin-bottom: 14px;
    }}
    .promo-card:hover {{
        transform: translateY(-2px);
        box-shadow: 0 8px 20px rgba(0, 51, 160, 0.12);
        border-color: {ACCENT_MAIN};
    }}
    .promo-badge-off {{
        background-color: {BADGE_OFF_BG};
        color: {BADGE_OFF_TXT};
        font-weight: 800;
        font-size: 0.85rem;
        padding: 4px 10px;
        border-radius: 6px;
        display: inline-block;
    }}
    .promo-badge-cuotas {{
        background-color: #E0F2FE;
        color: #0369A1;
        font-weight: 700;
        font-size: 0.78rem;
        padding: 4px 8px;
        border-radius: 6px;
        display: inline-block;
        margin-left: 6px;
    }}
    .promo-comercio {{
        font-size: 1.02rem;
        font-weight: 800;
        color: {TEXT_PRIMARY};
        margin: 10px 0 4px 0;
        line-height: 1.25;
    }}
    .promo-meta {{
        font-size: 0.82rem;
        color: {TEXT_SECONDARY};
        margin-bottom: 6px;
    }}
    .promo-tope {{
        font-size: 0.92rem;
        font-weight: 700;
        color: {ACCENT_MAIN};
        margin-top: 6px;
    }}
    .promo-footer-tag {{
        margin-top: 10px;
        padding-top: 8px;
        border-top: 1px solid {BORDER_CARD};
        font-size: 0.76rem;
        color: {TEXT_SECONDARY};
    }}

    /* Widget flotante chat abajo a la derecha (100% opaco) */
    div[data-testid="stVerticalBlock"]:has(> div.element-container div#anchor-chat-fab) {{
        position: fixed !important;
        bottom: 22px !important;
        right: 22px !important;
        z-index: 999999 !important;
        width: 390px !important;
        max-width: 92vw !important;
        background: transparent !important;
        pointer-events: none !important;
    }}
    div[data-testid="stVerticalBlock"]:has(> div.element-container div#anchor-chat-fab) > div {{
        pointer-events: auto !important;
    }}
    div[data-testid="stVerticalBlock"]:has(> div.element-container div#anchor-chat-fab) div[data-testid="stVerticalBlockBorderWrapper"] {{
        background-color: {CHAT_BG} !important;
        border: 2px solid {ACCENT_MAIN} !important;
        border-radius: 16px !important;
        padding: 14px !important;
        box-shadow: 0 20px 50px rgba(0, 0, 0, 0.45) !important;
        margin-bottom: 10px !important;
    }}
    div[data-testid="stVerticalBlock"]:has(> div.element-container div#anchor-chat-fab) div[data-testid="stChatMessage"] {{
        background-color: {CHAT_MSG_BG} !important;
        border: 1px solid {BORDER_CARD} !important;
        border-radius: 10px !important;
        padding: 8px 10px !important;
    }}
    div[data-testid="stVerticalBlock"]:has(> div.element-container div#anchor-chat-fab) > div.element-container:last-child {{
        display: flex !important;
        justify-content: flex-end !important;
    }}
    div[data-testid="stVerticalBlock"]:has(> div.element-container div#anchor-chat-fab) > div.element-container:last-child div.stButton > button {{
        background: linear-gradient(135deg, #0033A0 0%, #0284C7 100%) !important;
        color: #FFFFFF !important;
        border: 2px solid #FFFFFF !important;
        border-radius: 999px !important;
        padding: 10px 20px !important;
        font-weight: 800 !important;
        box-shadow: 0 8px 24px rgba(0, 51, 160, 0.45) !important;
    }}
    div[data-testid="stVerticalBlock"]:has(> div.element-container div#anchor-chat-fab) > div.element-container:last-child div.stButton > button p {{
        color: #FFFFFF !important;
    }}
</style>
""", unsafe_allow_html=True)

'''

if inicio != -1 and fin != -1:
    code = code[:inicio] + bloque_css_limpio + code[fin:]
    with open("app_promos.py", "w") as f:
        f.write(code)
    print("✅ Bloque CSS validado sintácticamente.")
else:
    print("⚠️ Marcadores no encontrados.")
