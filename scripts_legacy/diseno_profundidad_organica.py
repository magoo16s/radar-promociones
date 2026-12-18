import py_compile

with open("app_promos.py", "r", encoding="utf-8") as f:
    code = f.read()

inicio_paleta = code.find("if es_claro:")
fin_css = code.find('# ==============================================================================\n# 1. BARRA SUPERIOR')

nuevo_bloque_organico = '''if es_claro:
    BG_APP = "#F5F4F0"
    BG_MESH = """
        radial-gradient(at 12% 8%, rgba(14, 165, 233, 0.13) 0px, transparent 42%),
        radial-gradient(at 88% 14%, rgba(139, 92, 246, 0.11) 0px, transparent 45%),
        radial-gradient(at 52% 55%, rgba(245, 158, 11, 0.07) 0px, transparent 50%),
        radial-gradient(at 82% 88%, rgba(2, 132, 199, 0.12) 0px, transparent 45%),
        #F5F4F0
    """
    BG_SIDEBAR = "rgba(255, 255, 255, 0.86)"
    BG_CARD = "rgba(255, 255, 255, 0.94)"
    BORDER_CARD = "rgba(226, 222, 213, 0.95)"
    TEXT_PRIMARY = "#18181B"
    TEXT_SECONDARY = "#52525B"
    ACCENT_MAIN = "#0F2C59"
    ACCENT_WARM = "#B45309"
    BADGE_OFF_BG = "linear-gradient(135deg, #0F2C59 0%, #1D4ED8 55%, #0284C7 100%)"
    BADGE_OFF_TXT = "#FFFFFF"
    CHAT_BG = "#FFFFFF"
    CHAT_MSG_BG = "#F4F4F6"
    BTN_SEC_BG = "rgba(255, 255, 255, 0.90)"
    BTN_SEC_TXT = "#18181B"
    BTN_SEC_BORDER = "#DCD8CE"
    BTN_SEC_HOVER_BG = "#EEF6FF"
    BTN_SEC_HOVER_BORDER = "#0284C7"
    BTN_PRI_BG = "#0F2C59"
    BTN_PRI_TXT = "#FFFFFF"
    INPUT_BG = "#FFFFFF"
    INPUT_TXT = "#18181B"
    INPUT_BORDER = "#DCD8CE"
    CARD_SHADOW = """
        0 1px 2px rgba(15, 23, 42, 0.05),
        0 8px 20px -4px rgba(15, 44, 89, 0.08),
        0 18px 36px -12px rgba(99, 102, 241, 0.07),
        inset 0 1px 0 rgba(255, 255, 255, 0.95)
    """
    CARD_SHADOW_HOVER = """
        0 4px 10px rgba(2, 132, 199, 0.14),
        0 18px 38px -6px rgba(15, 44, 89, 0.18),
        0 0 0 1.5px rgba(14, 165, 233, 0.45),
        0 0 28px rgba(139, 92, 246, 0.16)
    """
else:
    BG_APP = "#0E1016"
    BG_MESH = """
        radial-gradient(at 15% 10%, rgba(14, 165, 233, 0.16) 0px, transparent 45%),
        radial-gradient(at 85% 18%, rgba(139, 92, 246, 0.16) 0px, transparent 48%),
        radial-gradient(at 45% 80%, rgba(236, 72, 153, 0.09) 0px, transparent 50%),
        #0E1016
    """
    BG_SIDEBAR = "rgba(23, 27, 36, 0.88)"
    BG_CARD = "rgba(26, 30, 41, 0.92)"
    BORDER_CARD = "rgba(55, 65, 81, 0.75)"
    TEXT_PRIMARY = "#F4F4F5"
    TEXT_SECONDARY = "#A1A1AA"
    ACCENT_MAIN = "#38BDF8"
    ACCENT_WARM = "#FBBF24"
    BADGE_OFF_BG = "linear-gradient(135deg, #1D4ED8 0%, #0284C7 60%, #7C3AED 100%)"
    BADGE_OFF_TXT = "#FFFFFF"
    CHAT_BG = "#171B24"
    CHAT_MSG_BG = "#212634"
    BTN_SEC_BG = "#1E2330"
    BTN_SEC_TXT = "#F4F4F5"
    BTN_SEC_BORDER = "#333A4B"
    BTN_SEC_HOVER_BG = "#272E3F"
    BTN_SEC_HOVER_BORDER = "#38BDF8"
    BTN_PRI_BG = "#0284C7"
    BTN_PRI_TXT = "#FFFFFF"
    INPUT_BG = "#1E2330"
    INPUT_TXT = "#F4F4F5"
    INPUT_BORDER = "#333A4B"
    CARD_SHADOW = """
        0 2px 6px rgba(0, 0, 0, 0.35),
        0 14px 28px -6px rgba(0, 0, 0, 0.50),
        inset 0 1px 0 rgba(255, 255, 255, 0.07)
    """
    CARD_SHADOW_HOVER = """
        0 8px 20px rgba(0, 0, 0, 0.55),
        0 20px 42px -6px rgba(14, 165, 233, 0.25),
        0 0 0 1.5px rgba(56, 189, 248, 0.55),
        0 0 30px rgba(139, 92, 246, 0.24)
    """

st.markdown(f"""
<style>
    @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=Plus+Jakarta+Sans:wght@600;700;800&display=swap');

    @keyframes auraShift {{
        0% {{ background-position: 0% 50%; }}
        50% {{ background-position: 100% 50%; }}
        100% {{ background-position: 0% 50%; }}
    }}

    html, body, .stApp {{
        color-scheme: {"light" if es_claro else "dark"} !important;
        background: {BG_MESH} !important;
        background-attachment: fixed !important;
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

    header[data-testid="stHeader"],
    div[data-testid="stToolbar"],
    div[data-testid="stDecoration"] {{
        display: none !important;
    }}

    /* Columna izquierda con efecto vidrio esmerilado y sombra profunda */
    div[data-testid="stVerticalBlockBorderWrapper"] {{
        background: {BG_SIDEBAR} !important;
        backdrop-filter: blur(12px) !important;
        -webkit-backdrop-filter: blur(12px) !important;
        border: 1px solid {BORDER_CARD} !important;
        border-radius: 18px !important;
        box-shadow: {CARD_SHADOW} !important;
    }}

    .filter-section-label {{
        font-family: 'Plus Jakarta Sans', sans-serif;
        font-size: 0.76rem;
        font-weight: 700;
        text-transform: uppercase;
        letter-spacing: 0.07em;
        color: {TEXT_SECONDARY};
        margin: 4px 0 8px 0;
    }}

    /* Botones con relieve suave */
    .stApp button[kind="secondary"] {{
        background: {BTN_SEC_BG} !important;
        color: {BTN_SEC_TXT} !important;
        border: 1px solid {BTN_SEC_BORDER} !important;
        border-radius: 11px !important;
        font-weight: 500 !important;
        font-size: 0.85rem !important;
        box-shadow: 0 2px 6px rgba(15, 23, 42, 0.04) !important;
        transition: all 0.2s cubic-bezier(0.22, 1, 0.36, 1) !important;
    }}
    .stApp button[kind="secondary"] p {{
        color: {BTN_SEC_TXT} !important;
    }}
    .stApp button[kind="secondary"]:hover {{
        background: {BTN_SEC_HOVER_BG} !important;
        border-color: {BTN_SEC_HOVER_BORDER} !important;
        transform: translateY(-1px) !important;
        box-shadow: 0 6px 14px rgba(2, 132, 199, 0.12) !important;
    }}

    .stApp button[kind="primary"] {{
        background: linear-gradient(135deg, #0F2C59 0%, #0284C7 100%) !important;
        color: {BTN_PRI_TXT} !important;
        border: 1px solid rgba(255, 255, 255, 0.2) !important;
        border-radius: 11px !important;
        font-weight: 600 !important;
        font-size: 0.85rem !important;
        box-shadow: 0 4px 12px rgba(2, 132, 199, 0.25) !important;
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
        border-radius: 11px !important;
        height: 40px !important;
        min-height: 40px !important;
        box-shadow: 0 2px 6px rgba(15, 23, 42, 0.04) !important;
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
        border-radius: 12px !important;
    }}
    .stApp details summary {{
        background-color: transparent !important;
        color: {TEXT_PRIMARY} !important;
        border-radius: 11px !important;
        font-weight: 600 !important;
        font-size: 0.85rem !important;
    }}
    div[data-testid="stCheckbox"] [data-baseweb="checkbox"] > div:first-child {{
        background-color: {INPUT_BG} !important;
        border: 1.5px solid {INPUT_BORDER} !important;
        border-radius: 5px !important;
    }}
    div[data-testid="stCheckbox"] [data-baseweb="checkbox"]:has(input:checked) > div:first-child {{
        background-color: #0284C7 !important;
        border-color: #0284C7 !important;
    }}
    div[data-testid="stRadio"] [role="radiogroup"] label > div:first-child {{
        background-color: {INPUT_BG} !important;
        border-color: #0284C7 !important;
    }}
    div[data-testid="stRadio"] label,
    div[data-testid="stRadio"] label p {{
        color: {TEXT_PRIMARY} !important;
        font-size: 0.84rem !important;
    }}

    /* Cabecera con degradado atmosférico sutilmente vivo */
    .macro-topbar {{
        background: linear-gradient(125deg, #0B2246 0%, #163E7A 45%, #0284C7 85%, #4F46E5 100%);
        background-size: 200% 200%;
        animation: auraShift 16s ease infinite;
        color: #FFFFFF;
        padding: 12px 22px;
        border-radius: 16px;
        height: 62px;
        display: flex;
        align-items: center;
        justify-content: space-between;
        box-shadow: 0 10px 26px -4px rgba(15, 44, 89, 0.28), inset 0 1px 0 rgba(255, 255, 255, 0.22);
    }}
    .macro-topbar-title {{
        font-size: 1.18rem;
        font-weight: 800;
        color: #FFFFFF !important;
        margin: 0;
        letter-spacing: -0.02em;
        white-space: nowrap;
    }}
    .macro-topbar-sub {{
        font-size: 0.79rem;
        color: rgba(255, 255, 255, 0.88) !important;
        margin: 2px 0 0 0;
    }}

    /* Barra de estado flotante */
    .breadcrumb-bar {{
        font-size: 0.84rem;
        color: {TEXT_SECONDARY};
        margin: 8px 0 16px 0;
        padding: 10px 16px;
        background: {BG_CARD};
        backdrop-filter: blur(10px);
        border: 1px solid {BORDER_CARD};
        border-radius: 13px;
        box-shadow: 0 4px 14px rgba(15, 23, 42, 0.04);
    }}
    .breadcrumb-bar b {{
        color: {TEXT_PRIMARY};
    }}

    /* Romper rigidez de la grilla con un suave ritmo escalonado en la columna central */
    div[data-testid="stHorizontalBlock"]:has(.promo-card) > div[data-testid="column"]:nth-child(2) .promo-card {{
        transform: translateY(10px);
    }}
    div[data-testid="stHorizontalBlock"]:has(.promo-card) > div[data-testid="column"]:nth-child(2) .promo-card:hover {{
        transform: translateY(4px) scale(1.012);
    }}

    /* Tarjeta con profundidad multicapa, borde luminoso e iridiscencia sutil al hover */
    .promo-card {{
        background: {BG_CARD};
        backdrop-filter: blur(10px);
        -webkit-backdrop-filter: blur(10px);
        border: 1px solid {BORDER_CARD};
        border-radius: 18px;
        padding: 20px;
        height: 100%;
        display: flex;
        flex-direction: column;
        justify-content: space-between;
        box-shadow: {CARD_SHADOW};
        transition: transform 0.26s cubic-bezier(0.22, 1, 0.36, 1), box-shadow 0.26s ease, border-color 0.26s ease;
        margin-bottom: 18px;
        position: relative;
        overflow: hidden;
    }}
    .promo-card::before {{
        content: "";
        position: absolute;
        top: 0;
        left: 0;
        right: 0;
        height: 3px;
        background: linear-gradient(90deg, #0F2C59, #0EA5E9, #8B5CF6, #0EA5E9);
        background-size: 200% 100%;
        opacity: 0.35;
        transition: opacity 0.25s ease;
    }}
    .promo-card:hover {{
        transform: translateY(-6px) scale(1.012);
        box-shadow: {CARD_SHADOW_HOVER};
        border-color: rgba(14, 165, 233, 0.55);
    }}
    .promo-card:hover::before {{
        opacity: 1;
        animation: auraShift 4s linear infinite;
    }}
    .promo-card-header {{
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
    }}
    .promo-hero-row {{
        display: flex;
        align-items: baseline;
        flex-wrap: wrap;
        gap: 8px;
        margin-bottom: 8px;
    }}
    .promo-badge-off {{
        background: {BADGE_OFF_BG};
        color: {BADGE_OFF_TXT};
        font-weight: 800;
        font-size: 1.03rem;
        padding: 5px 12px;
        border-radius: 9px;
        letter-spacing: -0.02em;
        font-variant-numeric: tabular-nums;
        box-shadow: 0 4px 12px rgba(2, 132, 199, 0.25), inset 0 1px 0 rgba(255, 255, 255, 0.25);
    }}
    .promo-badge-cuotas {{
        background-color: {BG_APP};
        color: {TEXT_PRIMARY};
        border: 1px solid {BORDER_CARD};
        font-weight: 600;
        font-size: 0.79rem;
        padding: 4px 10px;
        border-radius: 9px;
    }}
    .promo-comercio {{
        font-size: 1.07rem;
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
        font-size: 0.89rem;
        font-weight: 700;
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
    .promo-acum-si {{
        display: inline-block;
        font-size: 0.74rem;
        font-weight: 600;
        color: #166534;
        background: linear-gradient(135deg, #DCFCE7 0%, #D1FAE5 100%);
        border: 1px solid #86EFAC;
        padding: 3px 9px;
        border-radius: 999px;
        margin-top: 8px;
    }}
    .promo-acum-no {{
        display: inline-block;
        font-size: 0.74rem;
        font-weight: 600;
        color: #9A3412;
        background: linear-gradient(135deg, #FFEDD5 0%, #FEF3C7 100%);
        border: 1px solid #FDBA74;
        padding: 3px 9px;
        border-radius: 999px;
        margin-top: 8px;
    }}
    .promo-acum-cond {{
        display: inline-block;
        font-size: 0.74rem;
        font-weight: 500;
        color: {TEXT_SECONDARY};
        background-color: {BG_APP};
        border: 1px solid {BORDER_CARD};
        padding: 3px 9px;
        border-radius: 999px;
        margin-top: 8px;
    }}
    .promo-acum-nota {{
        font-size: 0.75rem;
        color: {TEXT_SECONDARY};
        margin-top: 5px;
        line-height: 1.35;
    }}

    /* Widget flotante chat abajo a la derecha (celeste garantizado) */
'''

if inicio_paleta != -1 and fin_css != -1:
    inicio_chat_marker = code.find("    /* Widget flotante chat abajo a la derecha", inicio_paleta)
    if inicio_chat_marker != -1:
        code = code[:inicio_paleta] + nuevo_bloque_organico + code[inicio_chat_marker + len("    /* Widget flotante chat abajo a la derecha (celeste garantizado) */\n"):]
        with open("app_promos.py", "w", encoding="utf-8") as f:
            f.write(code)
        py_compile.compile("app_promos.py", doraise=True)
        print("✅ Profundidad multicapa, aura iridiscente y ritmo escalonado aplicados.")
    else:
        print("⚠️ No se encontró el marcador del chat dentro del bloque CSS.")
