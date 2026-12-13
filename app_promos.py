import os
import sqlite3
from datetime import datetime
import pandas as pd
import streamlit as st
from logos_entidades import obtener_logo_html
import re

def _seleccionar_contexto_relevante(pregunta: str, df_all, dia_hoy: str):
    q = pregunta.lower()
    df = df_all.copy()
    dias_es = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"]

    dia_objetivo = None
    for d in dias_es:
        d_sin_tilde = d.lower().replace("é", "e").replace("á", "a")
        if d.lower() in q or d_sin_tilde in q:
            dia_objetivo = d
            break
    if not dia_objetivo and any(w in q for w in ["hoy", "ahora", "este dia", "este día"]):
        dia_objetivo = dia_hoy

    if dia_objetivo:
        df_dia = df[df["dias_semana"].str.contains(dia_objetivo, case=False, na=False)]
        if not df_dia.empty:
            df = df_dia

    stop = {
        "tengo", "donde", "dónde", "como", "cómo", "cual", "cuál", "cuales", "cuáles",
        "para", "conviene", "descuento", "descuentos", "promo", "promos", "promocion",
        "promociones", "tarjeta", "tarjetas", "banco", "bancos", "comprar", "pagar", "quiero"
    }
    palabras = [w for w in re.findall(r"[a-záéíóúñ0-9]+", q) if len(w) >= 4 and w not in stop]

    if palabras:
        mask = False
        for p in palabras:
            m_col = (
                df["entidad"].str.lower().str.contains(p, na=False) |
                df["rubro"].str.lower().str.contains(p, na=False) |
                df["comercio"].str.lower().str.contains(p, na=False) |
                df["segmento"].str.lower().str.contains(p, na=False) |
                df["medio_pago"].str.lower().str.contains(p, na=False) |
                df["vigencia_detalle"].str.lower().str.contains(p, na=False)
            )
            mask = mask | m_col
        df_match = df[mask]
        if not df_match.empty:
            df = df_match

    df = df.sort_values(by=["porcentaje", "cuotas_sin_interes", "tope_reintegro"], ascending=[False, False, False]).head(35)
    return df, dia_objetivo

def _respuesta_local_fallback(df_sub, dia_objetivo: str) -> str:
    if df_sub.empty:
        return (
            "No encontré promociones exactas con esos términos en la base actual. "
            "Probá indicándome el nombre de tu banco (*Macro*, *Galicia*, *Provincia*, *Nación*, *Mercado Pago*) "
            "o el rubro (*supermercados*, *farmacias*, *nafta*, *electro*, *ropa*)."
        )
    encabezado = f"Encontré **{len(df_sub)} opciones** vigentes"
    if dia_objetivo:
        encabezado += f" para el **{dia_objetivo}**"
    encabezado += ":\n\n"
    lineas = []
    for _, r in df_sub.head(8).iterrows():
        tope_txt = f"tope **${int(r['tope_reintegro']):,}** ({r['frecuencia_tope']})".replace(",", ".") if r["tope_reintegro"] > 0 else "sin tope informado"
        cuotas_txt = f" + **{int(r['cuotas_sin_interes'])} cuotas s/int**" if r["cuotas_sin_interes"] > 0 else ""
        lineas.append(
            f"• **{r['entidad']}** ({r['segmento']}): **{int(r['porcentaje'])}% OFF**{cuotas_txt} en **{r['comercio']}** "
            f"({r['rubro']}) — Días: *{r['dias_semana']}* — Medio: {r['medio_pago']} ({tope_txt})."
        )
    return encabezado + "\n".join(lineas)

def responder_consulta_promos(pregunta: str, df_all, dia_hoy: str) -> str:
    df_sub, dia_objetivo = _seleccionar_contexto_relevante(pregunta, df_all, dia_hoy)
    api_key = ""
    try:
        api_key = st.secrets.get("ANTHROPIC_API_KEY", "")
    except Exception:
        pass
    if not api_key:
        api_key = os.environ.get("ANTHROPIC_API_KEY", "")

    if not api_key or df_sub.empty:
        return _respuesta_local_fallback(df_sub, dia_objetivo)

    registros = []
    for _, r in df_sub.iterrows():
        registros.append(
            f"- Entidad: {r['entidad']} | Segmento: {r['segmento']} | Rubro: {r['rubro']} | "
            f"Comercios: {r['comercio']} | Días: {r['dias_semana']} | Descuento: {int(r['porcentaje'])}% | "
            f"Tope: ${int(r['tope_reintegro'])} ({r['frecuencia_tope']}) | Cuotas s/int: {int(r['cuotas_sin_interes'])} | "
            f"Medio pago: {r['medio_pago']} | Detalle: {r['vigencia_detalle']}"
        )
    contexto_bd = "\n".join(registros)

    prompt_sistema = (
        f"Sos un asistente amable y claro del 'Radar Central de Beneficios y Descuentos' de Argentina. Hoy es {dia_hoy}. "
        f"Ayudá al usuario a elegir qué descuento o cuotas le conviene usar basándote EXCLUSIVAMENTE en los datos provistos. "
        f"Usá viñetas cortas y resaltá en **negrita** Banco/Billetera, % o cuotas, comercios y medio de pago."
    )
    try:
        import anthropic
        client = anthropic.Anthropic(api_key=api_key)
        resp = client.messages.create(
            model="claude-3-5-haiku-latest",
            max_tokens=750,
            temperature=0.2,
            system=prompt_sistema,
            messages=[{"role": "user", "content": f"Pregunta: \"{pregunta}\"\n\nPromociones vigentes:\n{contexto_bd}"}],
        )
        return resp.content[0].text
    except Exception:
        return _respuesta_local_fallback(df_sub, dia_objetivo)


st.set_page_config(
    page_title="Radar Central de Beneficios & Descuentos",
    page_icon="💳",
    layout="wide",
    initial_sidebar_state="expanded"
)

DB_PATH = "promos_bancarias.db"
DIAS_SEMANA = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"]
dia_hoy_nombre = DIAS_SEMANA[datetime.now().weekday()]

# ==============================================================================
# ESTADO DE TEMA (CLARO / OSCURO) Y FILTROS
# ==============================================================================
if "tema_ui" not in st.session_state:
    st.session_state.tema_ui = "Claro"

if "dia_sel" not in st.session_state:
    st.session_state.dia_sel = "Todos los días"

if "rubro_sel" not in st.session_state:
    st.session_state.rubro_sel = "Todos"

if "orden_sel" not in st.session_state:
    st.session_state.orden_sel = "Mayor % de descuento"

if "solo_cuotas" not in st.session_state:
    st.session_state.solo_cuotas = False

if "solo_jubilados_cud" not in st.session_state:
    st.session_state.solo_jubilados_cud = False

if "chat_abierto" not in st.session_state:
    st.session_state.chat_abierto = False

if "chat_historial" not in st.session_state:
    st.session_state.chat_historial = [
        {
            "role": "assistant",
            "content": f"¡Hola! Hoy es **{dia_hoy_nombre}**. Contame qué banco o billetera tenés y qué querés comprar, o tocá una opción rápida 👇"
        }
    ]

# ==============================================================================
# CARGA DE DATOS DESDE SQLITE
# ==============================================================================
@st.cache_data(ttl=60)
def cargar_promociones():
    conn = sqlite3.connect(DB_PATH)
    df = pd.read_sql_query("SELECT * FROM promociones WHERE activa = 1", conn)
    conn.close()
    for col in ["porcentaje", "tope_reintegro", "cuotas_sin_interes"]:
        df[col] = pd.to_numeric(df[col], errors="coerce").fillna(0)
    for col in ["entidad", "tipo_entidad", "segmento", "rubro", "comercio", "dias_semana", "medio_pago", "vigencia_detalle", "programa_loyalty"]:
        df[col] = df[col].fillna("").astype(str)
    return df

df_all = cargar_promociones()

# ==============================================================================
# PALETA DINÁMICA MODO CLARO (ESTILO TIENDA MACRO) vs MODO OSCURO
# ==============================================================================
es_claro = (st.session_state.tema_ui == "Claro")

if es_claro:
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
        font-size: 1.05rem;
        padding: 6px 12px;
        letter-spacing: 0.2px;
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
        font-size: 1.12rem;
        font-weight: 800;
        color: {TEXT_PRIMARY};
        margin: 10px 0 4px 0;
        line-height: 1.25;
    }}
    .promo-meta {{
        font-size: 0.90rem;
        color: {TEXT_SECONDARY};
        margin-bottom: 6px;
    }}
    .promo-tope {{
        font-size: 1.02rem;
        font-weight: 800;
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

    /* Sobrescribir variables nativas de Streamlit según Claro / Oscuro */
    :root {{
        --primary-color: {ACCENT_MAIN} !important;
        --background-color: {BG_APP} !important;
        --secondary-background-color: {BG_SIDEBAR} !important;
        --text-color: {TEXT_PRIMARY} !important;
    }}

    /* Cajas de texto (buscador superior y buscador de entidades) */
    [data-baseweb="input"],
    [data-baseweb="input"] > div,
    [data-baseweb="base-input"],
    [data-baseweb="base-input"] > input {{
        background-color: {INPUT_BG} !important;
        color: {INPUT_TXT} !important;
        -webkit-text-fill-color: {INPUT_TXT} !important;
        border-color: {INPUT_BORDER} !important;
    }}

    /* Radio buttons (selector Claro / Oscuro arriba a la derecha) */
    div[data-testid="stRadio"] label,
    div[data-testid="stRadio"] label p,
    div[data-testid="stRadio"] div[role="radiogroup"] label {{
        color: {TEXT_PRIMARY} !important;
    }}
    div[data-testid="stRadio"] div[role="radiogroup"] > label > div:first-child {{
        background-color: {INPUT_BG} !important;
        border-color: {ACCENT_MAIN} !important;
    }}

    /* Checkboxes (cuadraditos blancos en Modo Claro, azul Macro al marcar) */
    [data-baseweb="checkbox"] > div:first-child {{
        background-color: {INPUT_BG} !important;
        border: 1.5px solid {INPUT_BORDER} !important;
    }}
    [data-baseweb="checkbox"]:has(input:checked) > div:first-child {{
        background-color: {ACCENT_MAIN} !important;
        border-color: {ACCENT_MAIN} !important;
    }}

    /* Listas desplegables emergentes (Selectbox popover) acordes al tema */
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

    /* Bloque destacado de condición de pago y compra óptima en tarjeta */
    .promo-condicion-box {{
        background-color: {BG_APP};
        border-left: 3px solid {ACCENT_MAIN};
        padding: 7px 10px;
        border-radius: 6px;
        margin-top: 8px;
        font-size: 0.84rem;
        color: {TEXT_PRIMARY};
    }}
    .promo-optima {{
        font-size: 0.80rem;
        color: {TEXT_SECONDARY};
        margin-top: 3px;
    }}

    /* Forzar esquema de color nativo del navegador segun tema elegido (gana a Zorin OS dark mode) */
    html, body, .stApp {{
        color-scheme: {"light" if es_claro else "dark"} !important;
    }}

    /* Inputs de texto (buscador superior y buscador de entidades) */
    div[data-testid="stTextInput"] div[data-baseweb="input"],
    div[data-testid="stTextInput"] div[data-baseweb="base-input"],
    div[data-testid="stTextInput"] input {{
        background-color: {INPUT_BG} !important;
        color: {INPUT_TXT} !important;
        -webkit-text-fill-color: {INPUT_TXT} !important;
        border-color: {INPUT_BORDER} !important;
    }}

    /* Selectboxes ("Todos los dias", "Ordenar por") */
    div[data-testid="stSelectbox"] div[data-baseweb="select"] > div,
    div[data-testid="stSelectbox"] div[data-baseweb="select"] > div > div {{
        background-color: {INPUT_BG} !important;
        color: {INPUT_TXT} !important;
        border-color: {INPUT_BORDER} !important;
    }}
    div[data-testid="stSelectbox"] svg {{
        fill: {INPUT_TXT} !important;
        color: {INPUT_TXT} !important;
    }}

    /* Checkboxes y Radio buttons */
    div[data-testid="stCheckbox"] [data-baseweb="checkbox"] > div:first-child {{
        background-color: {INPUT_BG} !important;
        border: 1.5px solid {INPUT_BORDER} !important;
    }}
    div[data-testid="stCheckbox"] [data-baseweb="checkbox"]:has(input:checked) > div:first-child {{
        background-color: {ACCENT_MAIN} !important;
        border-color: {ACCENT_MAIN} !important;
    }}
    div[data-testid="stRadio"] [role="radiogroup"] label > div:first-child {{
        background-color: {INPUT_BG} !important;
        border-color: {ACCENT_MAIN} !important;
    }}
</style>
""", unsafe_allow_html=True)

# ==============================================================================
# BARRA SUPERIOR INSTITUCIONAL + SELECTOR MODO CLARO / OSCURO + BUSCADOR
# ==============================================================================
top_c1, top_c2, top_c3 = st.columns([5.2, 3.3, 1.5])

with top_c1:
    st.markdown(f"""
    <div class="macro-topbar">
        <div>
            <div class="macro-topbar-title">💳 Radar Central de Beneficios</div>
            <div class="macro-topbar-sub">Comparador inteligente por banco, rubro, día y cuotas sin interés • Hoy es <b>{dia_hoy_nombre}</b></div>
        </div>
    </div>
    """, unsafe_allow_html=True)

with top_c2:
    busqueda_libre = st.text_input(
        "Buscar",
        placeholder="🔍 Buscar comercio, banco, tarjeta o producto (ej: Frávega, YPF, MODO)...",
        label_visibility="collapsed"
    )

with top_c3:
    nuevo_tema = st.radio(
        "Apariencia",
        ["Claro", "Oscuro"],
        index=0 if st.session_state.tema_ui == "Claro" else 1,
        horizontal=True,
        label_visibility="collapsed",
        format_func=lambda x: "☀️ Claro" if x == "Claro" else "🌙 Oscuro"
    )
    if nuevo_tema != st.session_state.tema_ui:
        st.session_state.tema_ui = nuevo_tema
        st.rerun()

# ==============================================================================
# MEGA-MENÚ DESPLEGABLE SUPERIOR (ESTILO "PRODUCTOS ▾" DE TIENDA MACRO)
# ==============================================================================
iconos_rubro = {
    "Todos": "🌐",
    "Supermercados": "🛒",
    "Combustibles": "⛽",
    "Gastronomía": "🍽️",
    "Farmacias y Perfumerías": "💊",
    "Electro y Tecnología": "📺",
    "Hogar y Construcción": "🏠",
    "Deportes y Calzado": "👟",
    "Indumentaria y Shoppings": "👗",
    "Cines, Librerías y Ocio": "🎬",
    "Comercios de Barrio": "🏪",
    "Otros": "✨"
}

rubros_disponibles = ["Todos"] + sorted(df_all["rubro"].unique().tolist())

with st.expander(f"☰  CATEGORÍAS Y RUBROS:  {iconos_rubro.get(st.session_state.rubro_sel, '🏷️')} {st.session_state.rubro_sel.upper()}   ▾   (Clic acá para desplegar todos los rubros)", expanded=False):
    cols_mega = st.columns(4)
    df_base_dia = df_all if st.session_state.dia_sel == "Todos los días" else df_all[df_all["dias_semana"].str.contains(st.session_state.dia_sel, case=False, na=False)]
    for idx, rub in enumerate(rubros_disponibles):
        col_actual = cols_mega[idx % 4]
        cant = len(df_base_dia) if rub == "Todos" else len(df_base_dia[df_base_dia["rubro"] == rub])
        etiqueta = f"{iconos_rubro.get(rub, '🏷️')} {rub} ({cant})"
        tipo_btn = "primary" if st.session_state.rubro_sel == rub else "secondary"
        if col_actual.button(etiqueta, key=f"mega_rub_{rub}", use_container_width=True, type=tipo_btn):
            st.session_state.rubro_sel = rub
            if st.session_state.dia_sel != "Todos los días" and len(df_all[(df_all["rubro"] == rub) & (df_all["dias_semana"].str.contains(st.session_state.dia_sel, case=False, na=False))]) == 0:
                st.session_state.dia_sel = "Todos los días"
            st.rerun()

# ==============================================================================
# COLUMNA IZQUIERDA DE FILTROS FACETADOS (IDÉNTICA A LA IZQUIERDA DEL VIDEO)
# ==============================================================================
with st.sidebar:
    st.markdown("### Categorías")
    if st.button("📋 Ver todos los rubros", use_container_width=True, type="primary" if st.session_state.rubro_sel == "Todos" else "secondary"):
        st.session_state.rubro_sel = "Todos"
        st.rerun()

    df_side_dia = df_all if st.session_state.dia_sel == "Todos los días" else df_all[df_all["dias_semana"].str.contains(st.session_state.dia_sel, case=False, na=False)]
    for rub in [r for r in rubros_disponibles if r != "Todos"]:
        cant_r = len(df_side_dia[df_side_dia["rubro"] == rub])
        activo_r = (st.session_state.rubro_sel == rub)
        if st.button(f"{iconos_rubro.get(rub, '•')} {rub} ({cant_r})", key=f"side_rub_{rub}", use_container_width=True, type="primary" if activo_r else "secondary"):
            st.session_state.rubro_sel = rub
            if st.session_state.dia_sel != "Todos los días" and len(df_all[(df_all["rubro"] == rub) & (df_all["dias_semana"].str.contains(st.session_state.dia_sel, case=False, na=False))]) == 0:
                st.session_state.dia_sel = "Todos los días"
            st.rerun()

    st.divider()
    st.markdown("### Día de la semana")
    opciones_dias = ["Todos los días"] + DIAS_SEMANA
    idx_dia = opciones_dias.index(st.session_state.dia_sel) if st.session_state.dia_sel in opciones_dias else 0
    c_d1, c_d2 = st.columns([1, 1])
    if c_d1.button(f"⚡ Hoy ({dia_hoy_nombre[:3]})", use_container_width=True, type="primary" if st.session_state.dia_sel == dia_hoy_nombre else "secondary"):
        st.session_state.dia_sel = dia_hoy_nombre
        st.rerun()
    if c_d2.button("🗓️ Toda la semana", use_container_width=True, type="primary" if st.session_state.dia_sel == "Todos los días" else "secondary"):
        st.session_state.dia_sel = "Todos los días"
        st.rerun()

    dia_elegido = st.selectbox(
        "Día",
        opciones_dias,
        index=idx_dia,
        label_visibility="collapsed",
        format_func=lambda d: f"📅 {d} (Hoy)" if d == dia_hoy_nombre else f"📅 {d}"
    )
    if dia_elegido != st.session_state.dia_sel:
        st.session_state.dia_sel = dia_elegido
        st.rerun()

    st.divider()
    st.markdown("### Ordenar por")
    st.session_state.orden_sel = st.selectbox(
        "Ordenar resultados",
        [
            "Mayor % de descuento",
            "Mayor tope de reintegro",
            "Más cuotas sin interés",
            "Entidad (A - Z)"
        ],
        label_visibility="collapsed"
    )

    st.divider()
    st.markdown("### Filtrar por")

    # Faceta 1: Accesos rápidos
    st.session_state.solo_cuotas = st.checkbox("💳 Solo con cuotas sin interés", value=st.session_state.solo_cuotas)
    st.session_state.solo_jubilados_cud = st.checkbox("♿👴 Jubilados, Pensionados y CUD", value=st.session_state.solo_jubilados_cud)

    # Faceta 2: Entidades / Bancos (con buscador interno como "Marcas" en el video)
    with st.expander("🏦 Bancos y Billeteras", expanded=True):
        filtro_txt_ent = st.text_input("Buscar banco...", placeholder="Buscar entidades...", label_visibility="collapsed", key="search_ent_side")
        entidades_todas = sorted(df_all["entidad"].unique().tolist())
        entidades_filtradas_lista = [e for e in entidades_todas if filtro_txt_ent.lower() in e.lower()]
        entidades_seleccionadas = []
        for ent in entidades_filtradas_lista:
            if st.checkbox(ent, value=False, key=f"chk_ent_{ent}"):
                entidades_seleccionadas.append(ent)

    # Faceta 3: Segmentos / Paquetes
    with st.expander("💎 Segmento / Paquete", expanded=False):
        segmentos_todos = sorted(df_all["segmento"].unique().tolist())
        segmentos_seleccionados = []
        for seg in segmentos_todos:
            if st.checkbox(seg, value=False, key=f"chk_seg_{seg}"):
                segmentos_seleccionados.append(seg)

    # Faceta 4: Medio de Pago
    with st.expander("📲 Medio de Pago", expanded=False):
        medios_comunes = ["MODO", "Mercado Pago", "Crédito", "Débito", "QR", "Cuenta DNI"]
        medios_seleccionados = []
        for med in medios_comunes:
            if st.checkbox(med, value=False, key=f"chk_med_{med}"):
                medios_seleccionados.append(med)

    if st.button("🔄 Limpiar todos los filtros", use_container_width=True):
        st.session_state.rubro_sel = "Todos"
        st.session_state.dia_sel = "Todos los días"
        st.session_state.solo_cuotas = False
        st.session_state.solo_jubilados_cud = False
        for k in list(st.session_state.keys()):
            if k.startswith(("chk_ent_", "chk_seg_", "chk_med_")):
                st.session_state[k] = False
        st.rerun()

# ==============================================================================
# APLICAR FILTROS SOBRE EL DATAFRAME
# ==============================================================================
df = df_all.copy()

if st.session_state.rubro_sel != "Todos":
    df = df[df["rubro"] == st.session_state.rubro_sel]

if st.session_state.dia_sel != "Todos los días":
    df = df[df["dias_semana"].str.contains(st.session_state.dia_sel, case=False, na=False)]

if st.session_state.solo_cuotas:
    df = df[df["cuotas_sin_interes"] > 0]

if st.session_state.solo_jubilados_cud:
    df = df[df["segmento"].str.contains("Jubilad|Pensionad|CUD|Discapacidad|ANSES", case=False, na=False)]

if entidades_seleccionadas:
    df = df[df["entidad"].isin(entidades_seleccionadas)]

if segmentos_seleccionados:
    df = df[df["segmento"].isin(segmentos_seleccionados)]

if medios_seleccionados:
    patron_med = "|".join(medios_seleccionados)
    df = df[df["medio_pago"].str.contains(patron_med, case=False, na=False)]

if busqueda_libre.strip():
    q = busqueda_libre.strip().lower()
    df = df[
        df["entidad"].str.lower().str.contains(q) |
        df["comercio"].str.lower().str.contains(q) |
        df["rubro"].str.lower().str.contains(q) |
        df["segmento"].str.lower().str.contains(q) |
        df["medio_pago"].str.lower().str.contains(q) |
        df["vigencia_detalle"].str.lower().str.contains(q)
    ]

# Ordenamiento
if st.session_state.orden_sel == "Mayor % de descuento":
    df = df.sort_values(by=["porcentaje", "tope_reintegro"], ascending=[False, False])
elif st.session_state.orden_sel == "Mayor tope de reintegro":
    df = df.sort_values(by=["tope_reintegro", "porcentaje"], ascending=[False, False])
elif st.session_state.orden_sel == "Más cuotas sin interés":
    df = df.sort_values(by=["cuotas_sin_interes", "porcentaje"], ascending=[False, False])
else:
    df = df.sort_values(by=["entidad", "porcentaje"], ascending=[True, False])

# ==============================================================================
# BREADCRUMB DINÁMICO + MÉTRICAS RESUMEN + GRILLA DE TARJETAS
# ==============================================================================
ruta_bancos = f" > {', '.join(entidades_seleccionadas)}" if entidades_seleccionadas else ""
st.markdown(
    f'<div class="breadcrumb-bar">Inicio  ›  <b>{st.session_state.dia_sel}</b>  ›  '
    f'<b>{st.session_state.rubro_sel}</b>{ruta_bancos}  —  '
    f'Mostrando <b>{len(df)}</b> beneficios vigentes</div>',
    unsafe_allow_html=True
)

if df.empty:
    st.warning("No encontramos promociones con esa combinación exacta de filtros.")
    if st.button("🔄 Ver todas las promociones disponibles sin restricciones", type="primary"):
        st.session_state.rubro_sel = "Todos"
        st.session_state.dia_sel = "Todos los días"
        st.session_state.solo_cuotas = False
        st.session_state.solo_jubilados_cud = False
        for k in list(st.session_state.keys()):
            if k.startswith(("chk_ent_", "chk_seg_", "chk_med_")):
                st.session_state[k] = False
        st.rerun()
else:
    # Grilla de 3 tarjetas por fila estilo catálogo Tienda Macro
    filas = [df.iloc[i:i+3] for i in range(0, len(df), 3)]
    for bloque in filas:
        cols = st.columns(3)
        for idx, (_, row) in enumerate(bloque.iterrows()):
            with cols[idx]:
                logo_html = obtener_logo_html(row["entidad"], size=26)
                pct_txt = f"{int(row['porcentaje'])}% OFF" if row["porcentaje"] > 0 else "Beneficio"
                cuotas_html = f'<span class="promo-badge-cuotas">Hasta {int(row["cuotas_sin_interes"])} cuotas s/int</span>' if row["cuotas_sin_interes"] > 0 else ""
                if row["tope_reintegro"] > 0:
                    tope_fmt = f"${int(row['tope_reintegro']):,}".replace(",", ".")
                    tope_txt = f"Tope reintegro: {tope_fmt} ({row['frecuencia_tope']})"
                    if row["porcentaje"] > 0:
                        compra_max = int((row["tope_reintegro"] * 100) / row["porcentaje"])
                        compra_fmt = f"${compra_max:,}".replace(",", ".")
                        optima_html = f'<div class="promo-optima">💡 Aprovechás el tope máximo comprando hasta <b>{compra_fmt}</b></div>'
                    else:
                        optima_html = ""
                else:
                    tope_txt = "Sin tope de reintegro informado"
                    optima_html = ""

                html_tarjeta = (
                    f'<div class="promo-card">'
                    f'<div>'
                    f'<div style="display:flex; align-items:center; justify-content:space-between; margin-bottom:10px;">'
                    f'<div style="display:flex; align-items:center; gap:8px;">{logo_html}<span style="font-weight:800; font-size:0.95rem;">{row["entidad"]}</span></div>'
                    f'<span style="font-size:0.76rem; color:{TEXT_SECONDARY}; font-weight:600;">{row["rubro"]}</span>'
                    f'</div>'
                    f'<div><span class="promo-badge-off">{pct_txt}</span>{cuotas_html}</div>'
                    f'<div class="promo-comercio">{row["comercio"]}</div>'
                    f'<div class="promo-meta">👤 <b>{row["segmento"]}</b></div>'
                    f'<div class="promo-meta">📅 <b>{row["dias_semana"]}</b></div>'
                    f'<div class="promo-tope">{tope_txt}</div>'
                    f'{optima_html}'
                    f'<div class="promo-condicion-box">📲 <b>Cómo pagar:</b> {row["medio_pago"]}</div>'
                    f'</div>'
                    f'<div class="promo-footer-tag">{row["vigencia_detalle"]}</div>'
                    f'</div>'
                )
                st.markdown(html_tarjeta, unsafe_allow_html=True)

# ==============================================================================
# PANEL DE ADMINISTRACIÓN OCULTO (?admin=1)
# ==============================================================================
if st.query_params.get("admin") == "1":
    st.divider()
    st.subheader("🔐 Administración del Radar")
    admin_pass_real = st.secrets.get("ADMIN_PASSWORD", os.environ.get("ADMIN_PASSWORD", "macro2026"))
    pwd = st.text_input("Contraseña de administrador:", type="password")
    if pwd == admin_pass_real:
        st.success("Acceso autorizado.")
        if st.button("🔄 Ejecutar Scraper Semanal Ahora"):
            import scraper_promos
            scraper_promos.ejecutar_scraping()
            st.cache_data.clear()
            st.rerun()

# ==============================================================================
# WIDGET FLOTANTE ABAJO A LA DERECHA (GLOBO DE CÓMIC)
# ==============================================================================
svg_comic_bubble = """
<svg width="28" height="28" viewBox="0 0 64 64" fill="none" xmlns="http://www.w3.org/2000/svg">
  <path d="M32 6C16.536 6 4 16.297 4 29C4 35.612 7.392 41.57 12.838 45.774L8.5 57.5L21.65 51.026C24.918 51.662 28.4 52 32 52C47.464 52 60 41.703 60 29C60 16.297 47.464 6 32 6Z"
        fill="#FFFFFF" stroke="#0033A0" stroke-width="4" stroke-linejoin="round"/>
  <circle cx="21" cy="29" r="3.5" fill="#0033A0"/>
  <circle cx="32" cy="29" r="3.5" fill="#0033A0"/>
  <circle cx="43" cy="29" r="3.5" fill="#0033A0"/>
</svg>
"""

chat_box = st.container()
with chat_box:
    st.markdown('<div id="anchor-chat-fab"></div>', unsafe_allow_html=True)

    if st.session_state.chat_abierto:
        with st.container(border=True):
            st.markdown(f"""
            <div style="display:flex; align-items:center; gap:10px; padding-bottom:8px; margin-bottom:8px; border-bottom:1px solid {BORDER_CARD};">
                {svg_comic_bubble}
                <div>
                    <div style="font-weight:800; font-size:0.96rem; color:{TEXT_PRIMARY};">Asistente de Promociones</div>
                    <div style="font-size:0.74rem; color:{TEXT_SECONDARY};">Preguntame en palabras simples</div>
                </div>
            </div>
            """, unsafe_allow_html=True)

            r1c1, r1c2 = st.columns(2)
            pregunta_rapida = None
            if r1c1.button("👴 Jubilados hoy", use_container_width=True, key="fab_jub"):
                pregunta_rapida = f"¿Qué descuentos hay hoy {dia_hoy_nombre} para jubilados y pensionados?"
            if r1c2.button("🛒 Súper hoy", use_container_width=True, key="fab_sup"):
                pregunta_rapida = f"¿Qué descuentos en supermercados hay hoy {dia_hoy_nombre}?"

            r2c1, r2c2 = st.columns(2)
            if r2c1.button("⛽ Combustibles", use_container_width=True, key="fab_naf"):
                pregunta_rapida = "¿Qué descuentos hay en combustibles YPF, Shell o Axion?"
            if r2c2.button("📺 Electro cuotas", use_container_width=True, key="fab_ele"):
                pregunta_rapida = "¿Qué bancos dan cuotas sin interés en Frávega, Cetrogar o electro?"

            mensajes_box = st.container(height=220)
            with mensajes_box:
                for msg in st.session_state.chat_historial:
                    with st.chat_message(msg["role"], avatar="💬" if msg["role"] == "assistant" else "🧑"):
                        st.markdown(msg["content"])

            with st.form("form_chat_flotante", clear_on_submit=True):
                c_inp, c_send = st.columns([4, 1.4])
                txt_user = c_inp.text_input("Consulta", placeholder="Ej: Tengo Macro, ¿dónde cargo nafta?", label_visibility="collapsed")
                enviado = c_send.form_submit_button("Enviar", use_container_width=True)

            consulta_final = pregunta_rapida or (txt_user.strip() if enviado and txt_user.strip() else None)
            if consulta_final:
                st.session_state.chat_historial.append({"role": "user", "content": consulta_final})
                rta = responder_consulta_promos(consulta_final, df_all, dia_hoy_nombre)
                st.session_state.chat_historial.append({"role": "assistant", "content": rta})
                st.rerun()

    etiqueta_fab = "✕ Cerrar chat" if st.session_state.chat_abierto else "💬 ¿Te ayudo?"
    if st.button(etiqueta_fab, key="btn_toggle_chat_comic"):
        st.session_state.chat_abierto = not st.session_state.chat_abierto
        st.rerun()
