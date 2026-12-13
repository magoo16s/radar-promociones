import os
import re
import sqlite3
from datetime import datetime
import pandas as pd
import streamlit as st
from logos_entidades import obtener_logo_html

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
# MOTOR DEL ASISTENTE CONVERSACIONAL EMBEBIDO (SIN DEPENDENCIAS EXTERNAS)
# ==============================================================================
def _seleccionar_contexto_relevante(pregunta: str, df_all, dia_hoy: str):
    q = pregunta.lower()
    df = df_all.copy()

    dia_objetivo = None
    for d in DIAS_SEMANA:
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
    for col in ["entidad", "tipo_entidad", "segmento", "rubro", "comercio", "dias_semana", "frecuencia_tope", "medio_pago", "vigencia_detalle", "programa_loyalty"]:
        df[col] = df[col].fillna("").astype(str)
    return df

df_all = cargar_promociones()

# ==============================================================================
# INICIALIZACIÓN DE ESTADO + RECUPERACIÓN DE "MIS BANCOS" DESDE URL (?bancos=...)
# ==============================================================================
if "sidebar_abierta" not in st.session_state:
    st.session_state.sidebar_abierta = True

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

if "solo_modo" not in st.session_state:
    st.session_state.solo_modo = False

if "monto_gasto" not in st.session_state:
    st.session_state.monto_gasto = 0

if "bancos_url_cargados" not in st.session_state:
    bancos_param = st.query_params.get("bancos", "")
    if bancos_param:
        lista_url = [b.strip() for b in bancos_param.split(",") if b.strip()]
        for b in lista_url:
            st.session_state[f"chk_ent_{b}"] = True
    st.session_state.bancos_url_cargados = True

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
# PALETA DINÁMICA MODO CLARO vs MODO OSCURO (INDEPENDIENTE DEL SO)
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

if es_claro:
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
        width: 100% !important;
        max-width: 100% !important;
        overflow: hidden !important;
    }}
    div[data-testid="stNumberInput"] > div {{
        width: 100% !important;
        max-width: 100% !important;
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

    /* Widget flotante chat abajo a la derecha (sin afectar el layout principal) */
    div.element-container:has(#anchor-chat-fab) {{
        display: none !important;
    }}
    div.element-container:has(#anchor-chat-fab) + div.element-container:has(div[data-testid="stVerticalBlockBorderWrapper"]) {{
        position: fixed !important;
        bottom: 68px !important;
        right: 20px !important;
        z-index: 999999 !important;
        width: 370px !important;
        max-width: calc(100vw - 40px) !important;
        background-color: {CHAT_BG} !important;
        border: 1.5px solid {ACCENT_MAIN} !important;
        border-radius: 12px !important;
        box-shadow: 0 14px 36px rgba(0, 0, 0, 0.30) !important;
    }}
    div.element-container:has(#anchor-chat-fab) + div.element-container:has(div[data-testid="stVerticalBlockBorderWrapper"]) div[data-testid="stVerticalBlockBorderWrapper"] {{
        background-color: {CHAT_BG} !important;
        border: none !important;
        padding: 12px !important;
    }}
    div.element-container:has(#anchor-chat-fab) + div.element-container div[data-testid="stChatMessage"] {{
        background-color: {CHAT_MSG_BG} !important;
        border: 1px solid {BORDER_CARD} !important;
        border-radius: 8px !important;
        padding: 8px 10px !important;
    }}
    div.element-container:has(#anchor-chat-fab) + div.element-container:has(button),
    div.element-container:has(#anchor-chat-fab) + div.element-container + div.element-container:has(button) {{
        position: fixed !important;
        bottom: 18px !important;
        right: 20px !important;
        z-index: 999999 !important;
        width: auto !important;
    }}
    div.element-container:has(#anchor-chat-fab) + div.element-container:has(button) button,
    div.element-container:has(#anchor-chat-fab) + div.element-container + div.element-container:has(button) button {{
        background-color: {ACCENT_MAIN} !important;
        color: #FFFFFF !important;
        border: 1px solid rgba(255, 255, 255, 0.25) !important;
        border-radius: 999px !important;
        padding: 9px 18px !important;
        font-weight: 600 !important;
        box-shadow: 0 6px 18px rgba(0, 0, 0, 0.25) !important;
    }}
    div.element-container:has(#anchor-chat-fab) + div.element-container:has(button) button p,
    div.element-container:has(#anchor-chat-fab) + div.element-container + div.element-container:has(button) button p {{
        color: #FFFFFF !important;
    }}



    /* Alinear al ras el buscador y el input de monto sin label extra */
    div[data-testid="stNumberInput"] label {{
        display: none !important;
    }}
    div[data-testid="stNumberInput"] {{
        margin-top: 0px !important;
        margin-bottom: 0px !important;
    }}
    div[data-testid="stTextInput"] {{
        margin-top: 0px !important;
        margin-bottom: 0px !important;
    }}

    /* Subir boton flotante del chat para que no lo tape '< Manage app' de Streamlit Cloud */
    div.element-container:has(#anchor-chat-fab) + div.element-container:has(div[data-testid="stVerticalBlockBorderWrapper"]) {{
        bottom: 108px !important;
    }}
    div.element-container:has(#anchor-chat-fab) + div.element-container:has(button),
    div.element-container:has(#anchor-chat-fab) + div.element-container + div.element-container:has(button) {{
        bottom: 58px !important;
    }}
</style>
""", unsafe_allow_html=True)

# ==============================================================================
# 1. BARRA SUPERIOR + BOTÓN FILTROS + BUSCADOR + MONTO ALINEADO + CLARO/OSCURO
# ==============================================================================
top_btn, top_c1, top_c2, top_c3, top_c4 = st.columns([0.95, 3.75, 2.25, 1.80, 1.25], vertical_alignment="center")

with top_btn:
    lbl_side = "✕ Filtros" if st.session_state.sidebar_abierta else "☰ Filtros"
    if st.button(
        lbl_side,
        key="btn_toggle_sidebar_real",
        use_container_width=True,
        type="secondary" if st.session_state.sidebar_abierta else "primary",
        help="Mostrar u ocultar el panel izquierdo de filtros"
    ):
        st.session_state.sidebar_abierta = not st.session_state.sidebar_abierta
        st.rerun()

with top_c1:
    st.markdown(f"""
    <div class="macro-topbar" style="height: 62px; padding: 10px 16px;">
        <div>
            <div class="macro-topbar-title" style="font-size: 1.12rem; white-space: nowrap;">💳 Radar Central de Beneficios</div>
            <div class="macro-topbar-sub" style="font-size: 0.78rem;">Hoy es <b>{dia_hoy_nombre}</b> • Comparador de tarjetas</div>
        </div>
    </div>
    """, unsafe_allow_html=True)

with top_c2:
    busqueda_libre = st.text_input(
        "Buscar comercio o banco",
        placeholder="🔍 Buscar comercio, banco...",
        label_visibility="collapsed"
    )

with top_c3:
    monto_input = st.number_input(
        "Monto a gastar",
        min_value=0,
        max_value=10000000,
        step=5000,
        value=st.session_state.monto_gasto,
        label_visibility="collapsed",
        format="%d",
        help="¿Cuánto vas a gastar? Ingresá un monto (ej: 50000) para calcular cuánto te devuelven en pesos."
    )
    st.session_state.monto_gasto = monto_input
    st.markdown(f'<div style="font-size:0.72rem; color:{TEXT_SECONDARY}; margin-top:-10px; text-align:center;">💰 Gasto estimado ($)</div>', unsafe_allow_html=True)

with top_c4:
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
# 2. BARRA LATERAL REORDENADA CON LÓGICA MENTAL APB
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

if st.session_state.sidebar_abierta:
    col_filtros, col_main = st.columns([1.15, 3.85], gap="large")
else:
    col_filtros = None
    col_main = st.container()

if col_filtros is not None:
    with col_filtros:
        with st.container(border=True):
        # PASO 1 APB: ¿CUÁNDO COMPRÁS?
        st.markdown("### 1️⃣ ¿Cuándo comprás?")
        c_d1, c_d2 = st.columns([1, 1])
        if c_d1.button(f"⚡ Hoy ({dia_hoy_nombre[:3]})", use_container_width=True, type="primary" if st.session_state.dia_sel == dia_hoy_nombre else "secondary"):
            st.session_state.dia_sel = dia_hoy_nombre
            st.rerun()
        if c_d2.button("🗓️ Toda la semana", use_container_width=True, type="primary" if st.session_state.dia_sel == "Todos los días" else "secondary"):
            st.session_state.dia_sel = "Todos los días"
            st.rerun()

        opciones_dias = ["Todos los días"] + DIAS_SEMANA
        idx_dia = opciones_dias.index(st.session_state.dia_sel) if st.session_state.dia_sel in opciones_dias else 0
        dia_elegido = st.selectbox(
            "Elegir otro día",
            opciones_dias,
            index=idx_dia,
            label_visibility="collapsed",
            format_func=lambda d: f"📅 {d} (Hoy)" if d == dia_hoy_nombre else f"📅 {d}"
        )
        if dia_elegido != st.session_state.dia_sel:
            st.session_state.dia_sel = dia_elegido
            st.rerun()

        st.divider()

        # PASO 2 APB: ¿QUÉ BANCOS O BILLETERAS TENÉS? + GUARDAR EN URL
        st.markdown("### 2️⃣ Tus Bancos y Billeteras")
        with st.expander("🏦 Elegir mis entidades", expanded=True):
            filtro_txt_ent = st.text_input("Buscar banco...", placeholder="Filtrar banco o billetera...", label_visibility="collapsed", key="search_ent_side")
            entidades_todas = sorted(df_all["entidad"].unique().tolist())
            entidades_filtradas_lista = [e for e in entidades_todas if filtro_txt_ent.lower() in e.lower()]
            entidades_seleccionadas = []
            for ent in entidades_filtradas_lista:
                if st.checkbox(ent, key=f"chk_ent_{ent}"):
                    entidades_seleccionadas.append(ent)

            # Recoger también las tildadas que no estén visibles por filtro de búsqueda
            entidades_seleccionadas = [e for e in entidades_todas if st.session_state.get(f"chk_ent_{e}", False)]

            if entidades_seleccionadas:
                if st.button("📌 Fijar mis bancos en el link", use_container_width=True, help="Guarda tus bancos en la dirección web para agregarla a favoritos y no volver a tildarlos"):
                    st.query_params["bancos"] = ",".join(entidades_seleccionadas)
                    st.success("¡Listo! Guardá esta página en tus Favoritos.")

        st.divider()

        # PASO 3 APB: ATAJOS DE 1 CLIC
        st.markdown("### 3️⃣ Atajos rápidos")
        st.session_state.solo_jubilados_cud = st.checkbox("👴 Jubilados, Pensionados y CUD", value=st.session_state.solo_jubilados_cud)
        st.session_state.solo_cuotas = st.checkbox("💳 Solo con cuotas sin interés", value=st.session_state.solo_cuotas)
        st.session_state.solo_modo = st.checkbox("📲 Pagando con QR MODO", value=st.session_state.solo_modo)

        st.divider()

        # PASO 4 APB: RUBROS / CATEGORÍAS (CONTADORES SINCRONIZADOS)
        st.markdown("### 4️⃣ ¿Qué vas a comprar?")
        df_side_dia = df_all if st.session_state.dia_sel == "Todos los días" else df_all[df_all["dias_semana"].str.contains(st.session_state.dia_sel, case=False, na=False)]
        if entidades_seleccionadas:
            df_side_dia = df_side_dia[df_side_dia["entidad"].isin(entidades_seleccionadas)]

        if st.button(f"🌐 Todos los rubros ({len(df_side_dia)})", use_container_width=True, type="primary" if st.session_state.rubro_sel == "Todos" else "secondary"):
            st.session_state.rubro_sel = "Todos"
            st.rerun()

        for rub in [r for r in rubros_disponibles if r != "Todos"]:
            cant_r = len(df_side_dia[df_side_dia["rubro"] == rub])
            activo_r = (st.session_state.rubro_sel == rub)
            if st.button(f"{iconos_rubro.get(rub, '•')} {rub} ({cant_r})", key=f"side_rub_{rub}", use_container_width=True, type="primary" if activo_r else "secondary"):
                st.session_state.rubro_sel = rub
                if cant_r == 0 and st.session_state.dia_sel != "Todos los días":
                    st.session_state.dia_sel = "Todos los días"
                st.rerun()

        st.divider()

        # PASO 5: SEGMENTO Y ORDENAMIENTO
        with st.expander("💎 Segmento / Paquete", expanded=False):
            segmentos_todos = sorted(df_all["segmento"].unique().tolist())
            segmentos_seleccionados = []
            for seg in segmentos_todos:
                if st.checkbox(seg, key=f"chk_seg_{seg}"):
                    segmentos_seleccionados.append(seg)

        st.session_state.orden_sel = st.selectbox(
            "Ordenar resultados por",
            [
                "Mayor % de descuento",
                "Mayor tope de reintegro",
                "Más cuotas sin interés",
                "Entidad (A - Z)"
            ]
        )

        if st.button("🔄 Limpiar todos los filtros", use_container_width=True):
            st.session_state.rubro_sel = "Todos"
            st.session_state.dia_sel = "Todos los días"
            st.session_state.solo_cuotas = False
            st.session_state.solo_jubilados_cud = False
            st.session_state.solo_modo = False
            st.session_state.monto_gasto = 0
            for k in list(st.session_state.keys()):
                if k.startswith(("chk_ent_", "chk_seg_")):
                    st.session_state[k] = False
            if "bancos" in st.query_params:
                del st.query_params["bancos"]
            st.rerun()


with col_main:
    # ==============================================================================
    # 3. FILA DE ACCESOS RÁPIDOS DE RUBROS (PÍLDORAS APB SIN ACORDEÓN REDUNDANTE)
    # ==============================================================================
    rubros_destacados = [
        ("Todos", "🌐 Todos"),
        ("Supermercados", "🛒 Súper"),
        ("Combustibles", "⛽ Nafta"),
        ("Farmacias y Perfumerías", "💊 Farmacia"),
        ("Electro y Tecnología", "📺 Electro"),
        ("Deportes y Calzado", "👟 Deportes"),
        ("Indumentaria y Shoppings", "👗 Ropa"),
        ("Gastronomía", "🍽️ Comida"),
    ]
    cols_pills = st.columns(len(rubros_destacados))
    for idx, (rub_val, rub_lbl) in enumerate(rubros_destacados):
        es_act = (st.session_state.rubro_sel == rub_val)
        if cols_pills[idx].button(rub_lbl, key=f"pill_top_{rub_val}", use_container_width=True, type="primary" if es_act else "secondary"):
            st.session_state.rubro_sel = rub_val
            if rub_val != "Todos" and st.session_state.dia_sel != "Todos los días":
                cnt_check = len(df_all[(df_all["rubro"] == rub_val) & (df_all["dias_semana"].str.contains(st.session_state.dia_sel, case=False, na=False))])
                if cnt_check == 0:
                    st.session_state.dia_sel = "Todos los días"
            st.rerun()

    # ==============================================================================
    # 4. APLICAR FILTROS + CÁLCULO DE AHORRO EN PESOS SI INGRESÓ MONTO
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

    if st.session_state.solo_modo:
        df = df[df["medio_pago"].str.contains("MODO", case=False, na=False)]

    if entidades_seleccionadas:
        df = df[df["entidad"].isin(entidades_seleccionadas)]

    if segmentos_seleccionados:
        df = df[df["segmento"].isin(segmentos_seleccionados)]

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

    # Cálculo dinámico de ahorro en pesos si el usuario ingresó un gasto estimado
    gasto_est = st.session_state.monto_gasto
    if gasto_est > 0 and not df.empty:
        def _calc_ahorro(row):
            desc_bruto = (gasto_est * row["porcentaje"]) / 100.0
            if row["tope_reintegro"] > 0:
                return min(desc_bruto, row["tope_reintegro"])
            return desc_bruto
        df["ahorro_estimado"] = df.apply(_calc_ahorro, axis=1)
        df = df.sort_values(by=["ahorro_estimado", "cuotas_sin_interes", "porcentaje"], ascending=[False, False, False])
    else:
        df["ahorro_estimado"] = 0.0
        if st.session_state.orden_sel == "Mayor % de descuento":
            df = df.sort_values(by=["porcentaje", "tope_reintegro"], ascending=[False, False])
        elif st.session_state.orden_sel == "Mayor tope de reintegro":
            df = df.sort_values(by=["tope_reintegro", "porcentaje"], ascending=[False, False])
        elif st.session_state.orden_sel == "Más cuotas sin interés":
            df = df.sort_values(by=["cuotas_sin_interes", "porcentaje"], ascending=[False, False])
        else:
            df = df.sort_values(by=["entidad", "porcentaje"], ascending=[True, False])

    # ==============================================================================
    # 5. BREADCRUMB + CHIPS DE FILTROS ACTIVOS CON BOTÓN ✕ + GRILLA DE TARJETAS
    # ==============================================================================
    ruta_bancos = f" > {', '.join(entidades_seleccionadas)}" if entidades_seleccionadas else ""
    extra_calc = f" • Ordenado por <b>mayor ahorro para una compra de ${gasto_est:,}</b>".replace(",", ".") if gasto_est > 0 else ""

    st.markdown(
        f'<div class="breadcrumb-bar">Inicio  ›  <b>{st.session_state.dia_sel}</b>  ›  '
        f'<b>{st.session_state.rubro_sel}</b>{ruta_bancos}  —  '
        f'Mostrando <b>{len(df)}</b> beneficios vigentes{extra_calc}</div>',
        unsafe_allow_html=True
    )

    # Chips removibles si hay filtros activos
    chips = []
    if st.session_state.dia_sel != "Todos los días":
        chips.append(("dia", f"📅 {st.session_state.dia_sel} ✕"))
    if st.session_state.rubro_sel != "Todos":
        chips.append(("rubro", f"🏷️ {st.session_state.rubro_sel} ✕"))
    for b in entidades_seleccionadas:
        chips.append((f"ent_{b}", f"🏦 {b} ✕"))
    if st.session_state.solo_jubilados_cud:
        chips.append(("jub", "👴 Jubilados/CUD ✕"))
    if st.session_state.solo_cuotas:
        chips.append(("cuotas", "💳 Cuotas s/int ✕"))
    if st.session_state.solo_modo:
        chips.append(("modo", "📲 MODO ✕"))

    if chips:
        cols_chips = st.columns(min(len(chips), 6))
        for idx, (cid, clbl) in enumerate(chips[:6]):
            if cols_chips[idx].button(clbl, key=f"chip_rm_{cid}", use_container_width=True):
                if cid == "dia":
                    st.session_state.dia_sel = "Todos los días"
                elif cid == "rubro":
                    st.session_state.rubro_sel = "Todos"
                elif cid.startswith("ent_"):
                    st.session_state[f"chk_ent_{cid[4:]}"] = False
                elif cid == "jub":
                    st.session_state.solo_jubilados_cud = False
                elif cid == "cuotas":
                    st.session_state.solo_cuotas = False
                elif cid == "modo":
                    st.session_state.solo_modo = False
                st.rerun()

    if df.empty:
        st.warning("No encontramos promociones con esa combinación exacta de filtros.")
        if st.button("🔄 Ver todas las promociones disponibles sin restricciones", type="primary"):
            st.session_state.rubro_sel = "Todos"
            st.session_state.dia_sel = "Todos los días"
            st.session_state.solo_cuotas = False
            st.session_state.solo_jubilados_cud = False
            st.session_state.solo_modo = False
            for k in list(st.session_state.keys()):
                if k.startswith(("chk_ent_", "chk_seg_")):
                    st.session_state[k] = False
            st.rerun()
    else:
        filas = [df.iloc[i:i+3] for i in range(0, len(df), 3)]
        for bloque in filas:
            cols = st.columns(3)
            for idx, (_, row) in enumerate(bloque.iterrows()):
                with cols[idx]:
                    logo_html = obtener_logo_html(row["entidad"], size=28)
                    pct_txt = f"{int(row['porcentaje'])}% OFF" if row["porcentaje"] > 0 else "Beneficio"
                    cuotas_html = f'<span class="promo-badge-cuotas">Hasta {int(row["cuotas_sin_interes"])} cuotas s/int</span>' if row["cuotas_sin_interes"] > 0 else ""

                    freq_txt = f" ({row['frecuencia_tope'].strip()})" if row["frecuencia_tope"].strip() else ""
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
                    st.markdown(html_tarjeta, unsafe_allow_html=True)



# ==============================================================================
# 6. PANEL DE ADMINISTRACIÓN OCULTO (?admin=1)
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
# 7. WIDGET FLOTANTE ABAJO A LA DERECHA (GLOBO DE CÓMIC)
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
