from datetime import datetime
import json, sqlite3, anthropic, pandas as pd, streamlit as st
from scraper_promos import ejecutar_scraper_completo, asegurar_esquema_vigencia
from logos_entidades import obtener_logo_html

st.set_page_config(page_title="Radar de Promociones Bancarias y Fintech", page_icon="💳", layout="wide", initial_sidebar_state="collapsed")
client = anthropic.Anthropic()
DB_PATH = "promos_bancarias.db"
DIAS_ES = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"]

COLORES_MARCA = {
    "Banco Macro": ("#003B70", "#F59E0B"),
    "Banco Galicia": ("#FA6400", "#FF8A3D"),
    "Banco Santander": ("#EC0000", "#FF4D4D"),
    "BBVA": ("#004481", "#38BDF8"),
    "Banco Nación": ("#0072CE", "#60A5FA"),
    "Banco Ciudad": ("#0085CA", "#38BDF8"),
    "Banco Provincia": ("#00843D", "#34D399"),
    "ICBC": ("#C8102E", "#F87171"),
    "Banco Patagonia": ("#005596", "#60A5FA"),
    "Banco Hipotecario": ("#F97316", "#FDBA74"),
    "Banco Supervielle": ("#D90429", "#FB7185"),
    "Banco Credicoop": ("#9B1C31", "#F472B6"),
    "Banco Comafi": ("#006837", "#4ADE80"),
    "Mercado Pago": ("#009EE3", "#38BDF8"),
    "Cuenta DNI": ("#009A44", "#4ADE80"),
    "MODO": ("#6D28D9", "#A78BFA"),
    "Personal Pay": ("#7C3AED", "#C084FC"),
    "Naranja X": ("#FF5000", "#FB923C"),
    "Ualá": ("#FF2A5F", "#FB7185"),
    "Brubank": ("#5B21B6", "#A78BFA"),
}

st.markdown("""
<style>
    @import url('https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@400;500;600;700;800&display=swap');
    html, body, [class*="css"] { font-family: 'Plus Jakarta Sans', sans-serif !important; }
    .stApp {
        background: radial-gradient(900px circle at 10% -5%, rgba(16, 185, 129, 0.13), transparent 45%),
                    radial-gradient(850px circle at 92% 8%, rgba(59, 130, 246, 0.16), transparent 48%), #070B14;
        color: #F8FAFC;
    }
    header[data-testid="stHeader"] { background: rgba(7, 11, 20, 0.65); backdrop-filter: blur(10px); }
    section[data-testid="stSidebar"] { background: linear-gradient(180deg, #0B1221 0%, #070B14 100%); border-right: 1px solid rgba(148, 163, 184, 0.14); }
    .hero-fintech {
        background: linear-gradient(125deg, rgba(15, 23, 42, 0.92) 0%, rgba(17, 34, 64, 0.88) 55%, rgba(13, 42, 56, 0.92) 100%);
        border: 1px solid rgba(56, 189, 248, 0.28); border-radius: 18px; padding: 22px 28px; margin-bottom: 20px;
        display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 14px;
    }
    .hero-fintech h1 {
        margin: 0; font-size: 1.9rem; font-weight: 800;
        background: linear-gradient(90deg, #FFFFFF 0%, #7DD3FC 50%, #34D399 100%);
        -webkit-background-clip: text; -webkit-text-fill-color: transparent;
    }
    .hero-fintech p { margin: 5px 0 0 0; color: #94A3B8; font-size: 0.95rem; }
    .fecha-pill {
        background: linear-gradient(135deg, rgba(16, 185, 129, 0.20), rgba(56, 189, 248, 0.20));
        border: 1px solid rgba(52, 211, 153, 0.45); color: #ECFDF5;
        padding: 10px 18px; border-radius: 12px; font-weight: 700; font-size: 0.92rem; text-align: right;
    }
    .stTabs [data-baseweb="tab-list"] { gap: 8px; background: rgba(15, 23, 42, 0.75); padding: 6px; border-radius: 14px; border: 1px solid rgba(148, 163, 184, 0.14); }
    .stTabs [data-baseweb="tab"] { border-radius: 10px; padding: 9px 16px; font-weight: 600; color: #94A3B8; border: none !important; }
    .stTabs [aria-selected="true"] { background: linear-gradient(135deg, #0EA5E9 0%, #10B981 100%) !important; color: #FFFFFF !important; font-weight: 700 !important; }
    .kpi-box { background: linear-gradient(160deg, rgba(19, 31, 56, 0.92) 0%, rgba(12, 20, 38, 0.95) 100%); border: 1px solid rgba(148, 163, 184, 0.16); border-radius: 14px; padding: 16px 20px; }
    .kpi-label { font-size: 0.78rem; font-weight: 700; text-transform: uppercase; letter-spacing: 0.06em; color: #94A3B8; margin-bottom: 6px; }
    .kpi-val-green { font-size: 1.85rem; font-weight: 800; color: #34D399; line-height: 1.1; }
    .kpi-val-cyan { font-size: 1.85rem; font-weight: 800; color: #38BDF8; line-height: 1.1; }
    .kpi-val-gold { font-size: 1.85rem; font-weight: 800; color: #FBBF24; line-height: 1.1; }
    .coupon-card {
        background: linear-gradient(155deg, rgba(18, 29, 52, 0.94) 0%, rgba(11, 18, 34, 0.96) 100%);
        border: 1px solid rgba(148, 163, 184, 0.18); border-radius: 16px; padding: 16px 18px; margin-bottom: 14px;
        transition: all 0.2s ease;
    }
    .coupon-card:hover { transform: translateY(-3px); border-color: rgba(125, 211, 252, 0.45); }
    .coupon-top { display: flex; justify-content: space-between; align-items: flex-start; margin-bottom: 10px; gap: 10px; }
    .badges-wrap { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }
    .pct-pill { background: linear-gradient(135deg, #10B981 0%, #059669 100%); color: #FFFFFF; font-weight: 800; font-size: 1.05rem; padding: 5px 12px; border-radius: 10px; white-space: nowrap; flex-shrink: 0; }
    .ent-pill { font-weight: 700; font-size: 0.82rem; padding: 4px 10px; border-radius: 8px; color: #FFFFFF; }
    .seg-pill-std { background: rgba(148, 163, 184, 0.16); color: #CBD5E1; border: 1px solid rgba(148, 163, 184, 0.28); font-size: 0.76rem; font-weight: 700; padding: 3px 9px; border-radius: 8px; }
    .seg-pill-vip { background: rgba(245, 158, 11, 0.22); color: #FDE68A; border: 1px solid rgba(251, 191, 36, 0.55); font-size: 0.76rem; font-weight: 700; padding: 3px 9px; border-radius: 8px; }
    .seg-pill-soc { background: rgba(14, 165, 233, 0.24); color: #BAE6FD; border: 1px solid rgba(56, 189, 248, 0.55); font-size: 0.76rem; font-weight: 700; padding: 3px 9px; border-radius: 8px; }
    .coupon-divider { border-top: 1px dashed rgba(148, 163, 184, 0.22); margin: 10px 0; }
    .coupon-metrics { display: flex; justify-content: space-between; background: rgba(7, 11, 20, 0.55); border-radius: 10px; padding: 8px 12px; margin-bottom: 8px; font-size: 0.84rem; }
    .tabla-wrap { overflow-x: auto; border: 1px solid rgba(56, 189, 248, 0.24); border-radius: 14px; background: rgba(11, 18, 34, 0.92); }
    table.tabla-promos { width: 100%; border-collapse: collapse; font-size: 0.86rem; color: #E2E8F0; }
    table.tabla-promos th { background: #13223F; color: #7DD3FC; text-transform: uppercase; font-size: 0.74rem; padding: 12px 14px; text-align: left; border-bottom: 1px solid rgba(56, 189, 248, 0.28); }
    table.tabla-promos td { padding: 10px 14px; border-bottom: 1px solid rgba(148, 163, 184, 0.10); vertical-align: middle; }

    /* Barra horizontal de filtros estilo E-Commerce */
    div[data-testid="stPopover"] > button {
        width: 100%;
        background: linear-gradient(160deg, rgba(20, 33, 61, 0.95) 0%, rgba(13, 22, 42, 0.98) 100%) !important;
        border: 1px solid rgba(56, 189, 248, 0.32) !important;
        border-radius: 11px !important;
        color: #F8FAFC !important;
        font-weight: 600 !important;
        font-size: 0.86rem !important;
        padding: 0.52rem 0.85rem !important;
        justify-content: space-between !important;
        box-shadow: 0 4px 12px rgba(0, 0, 0, 0.28);
        transition: all 0.18s ease;
    }
    div[data-testid="stPopover"] > button:hover {
        border-color: #38BDF8 !important;
        background: rgba(24, 42, 76, 0.98) !important;
        transform: translateY(-1px);
    }
    div[data-testid="stPopoverBody"] {
        background: #0D1629 !important;
        border: 1px solid rgba(56, 189, 248, 0.35) !important;
        border-radius: 14px !important;
        box-shadow: 0 18px 40px rgba(0, 0, 0, 0.65) !important;
        padding: 14px !important;
        min-width: 290px !important;
    }
    .filter-chip {
        display: inline-flex; align-items: center; gap: 6px;
        background: rgba(14, 165, 233, 0.16); color: #BAE6FD;
        border: 1px solid rgba(56, 189, 248, 0.40);
        border-radius: 20px; padding: 3px 11px; font-size: 0.78rem; font-weight: 600;
        margin-right: 6px; margin-bottom: 6px;
    }

    section[data-testid="stSidebar"], button[data-testid="collapsedControl"], div[data-testid="stToolbar"], footer {
        display: none !important;
    }
</style>
""", unsafe_allow_html=True)

def q_df(sql, params=()):
    conn = sqlite3.connect(DB_PATH)
    df = pd.read_sql_query(sql, conn, params=params)
    conn.close()
    return df

def render_tarjeta_promo(r: pd.Series):
    compra_optima = int(round(r["tope_reintegro"] / (r["porcentaje"] / 100.0))) if r["porcentaje"] > 0 else 0
    bg_marca, acento_marca = COLORES_MARCA.get(r["entidad"], ("#1E293B", "#38BDF8"))
    seg_raw = str(r["segmento"])
    seg_low = seg_raw.lower()
    if any(k in seg_low for k in ["jubilado", "pensionado", "discapacidad", "cud"]):
        seg_cls = "seg-pill-soc"
    elif any(k in seg_low for k in ["black", "selecta", "éminent", "eminent", "premium", "signature", "singular", "identité", "exclusive", "búho", "top", "alto"]):
        seg_cls = "seg-pill-vip"
    else:
        seg_cls = "seg-pill-std"

    prog = str(r.get("programa_loyalty", "Descuento Directo"))
    # Evitamos redundancia en el badge para que entre todo en una sola línea
    seg_corto = seg_raw.replace(" / Loyalty", "").replace(" / Quiero!", "").replace(" / SuperClub+", "").replace(" / Puntos BBVA", "").replace(" / Club Nación", "")
    prog_corto = prog.replace(" / Loyalty", "").replace(" Santander", "").replace(" Galicia", "")
    prog_badge = ""
    if prog and prog != "Descuento Directo":
        prog_badge = f'<span style="display:inline-flex; align-items:center; gap:3px; background:rgba(168,85,247,0.24); color:#E9D5FF; border:1px solid #A855F7; font-size:0.71rem; font-weight:700; padding:3px 7px; border-radius:7px; white-space:nowrap;">🏆 {prog_corto}</span>'

    cuotas_txt = f"  •  💳 <b style='color:#FDE047;'>{int(r['cuotas_sin_interes'])} cuotas s/int</b>" if r["cuotas_sin_interes"] > 0 else ""
    tope_fmt = f"${int(r['tope_reintegro']):,}".replace(",", ".")
    opt_fmt = f"${compra_optima:,}".replace(",", ".")

    html = (
        f'<div class="coupon-card" style="border-left: 5px solid {acento_marca};">'
        f'<div style="display:flex; justify-content:space-between; align-items:flex-start; gap:8px; margin-bottom:10px;">'
        f'<div style="display:flex; align-items:center; gap:6px; flex-wrap:wrap; flex:1; min-width:0;">'
        f'<span class="ent-pill" style="display:inline-flex; align-items:center; gap:6px; background:{bg_marca}; border: 1px solid {acento_marca}; font-size:0.74rem; padding:3px 8px 3px 4px; white-space:nowrap;">{obtener_logo_html(r["entidad"], 16)}{r["entidad"]}</span>'
        f'<span class="{seg_cls}" style="font-size:0.71rem; padding:3px 7px; white-space:nowrap;">{seg_corto}</span>'
        f'{prog_badge}'
        f'</div>'
        f'<span class="pct-pill" style="font-size:0.95rem; padding:4px 10px; white-space:nowrap; flex-shrink:0;">{int(r["porcentaje"])}% OFF</span>'
        f'</div>'
        f'<div style="font-size:1.04rem; font-weight:700; color:#FFFFFF; margin-bottom:2px;">{r["comercio"]}</div>'
        f'<div style="font-size:0.78rem; color:#94A3B8; font-weight:600; text-transform:uppercase;">{r["rubro"]}</div>'
        f'<div class="coupon-divider"></div>'
        f'<div class="coupon-metrics">'
        f'<div><span style="color:#94A3B8; font-size:0.74rem; display:block;">TOPE REINTEGRO</span><b style="color:#F8FAFC;">{tope_fmt}</b> <span style="color:#94A3B8; font-size:0.76rem;">({r["frecuencia_tope"]})</span></div>'
        f'<div style="text-align:right;"><span style="color:#94A3B8; font-size:0.74rem; display:block;">COMPRA ÓPTIMA (100% TOPE)</span><b style="color:#38BDF8;">{opt_fmt}</b></div></div>'
        f'<div style="font-size:0.84rem; color:#CBD5E1; line-height:1.5;">'
        f'📱 <b>Pago:</b> {r["medio_pago"]}{cuotas_txt}<br>'
        f'📅 <b>Días:</b> <span style="color:#6EE7B7; font-weight:600;">{r["dias_semana"]}</span><br>'
        f'<span style="color:#94A3B8; font-size:0.80rem;">ℹ️ {r["vigencia_detalle"]}</span></div></div>'
    )
    st.markdown(html, unsafe_allow_html=True)

def extraer_y_guardar_promo_ia(entidad_hint: str, texto_crudo: str):
    prompt = f"""Analizá esta promoción bancaria/fintech de Argentina y devolvé ÚNICAMENTE un JSON válido (lista de objetos, sin markdown).
Si diferencia segmentos (Cartera General, Selecta, Selecta Black, Éminent, Jubilados y Pensionados, Discapacidad / CUD), creá un objeto por segmento.
Campos: "entidad" ("{entidad_hint}"), "tipo_entidad" ("Banco" o "Fintech"), "segmento", "rubro", "comercio", "dias_semana", "porcentaje" (int), "tope_reintegro" (int), "frecuencia_tope", "medio_pago", "cuotas_sin_interes" (int), "vigencia_detalle".
Texto: {texto_crudo}"""
    resp = client.messages.create(model="claude-haiku-4-5-20251001", max_tokens=1200, messages=[{"role": "user", "content": prompt}])
    raw = resp.content[0].text.strip().replace("```json", "").replace("```", "").strip()
    items = json.loads(raw)
    if isinstance(items, dict): items = [items]
    ahora_str = datetime.now().strftime("%Y-%m-%d %H:%M")
    conn = sqlite3.connect(DB_PATH)
    for it in items:
        conn.execute("""INSERT INTO promociones (entidad, tipo_entidad, segmento, rubro, comercio, dias_semana, porcentaje, tope_reintegro, frecuencia_tope, medio_pago, cuotas_sin_interes, vigencia_detalle, fuente, activa, ultima_actualizacion)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'Extractor IA', 1, ?)""",
            (it["entidad"], it["tipo_entidad"], it["segmento"], it["rubro"], it["comercio"], it["dias_semana"], int(it["porcentaje"]), int(it["tope_reintegro"]), it["frecuencia_tope"], it["medio_pago"], int(it.get("cuotas_sin_interes", 0)), it["vigencia_detalle"], ahora_str))
    conn.commit()
    conn.close()
    return len(items)

hoy_dt = datetime.now()
dia_hoy_nombre = DIAS_ES[hoy_dt.weekday()]
conn_chk = sqlite3.connect(DB_PATH)
asegurar_esquema_vigencia(conn_chk)
ult_log = conn_chk.execute("SELECT fecha_hora FROM log_actualizaciones ORDER BY id DESC LIMIT 1").fetchone()
conn_chk.close()
ult_fecha_txt = ult_log[0] if ult_log else "Base inicial lista"

if hoy_dt.weekday() == 0 and (not ult_log or not ult_log[0].startswith(hoy_dt.strftime("%Y-%m-%d"))):
    with st.spinner("🔄 Es lunes: sincronizando promociones de la semana..."):
        ejecutar_scraper_completo(origen="Auto-Lunes Portal")
        st.rerun()

df_all = q_df("SELECT * FROM promociones WHERE activa = 1 ORDER BY porcentaje DESC, tope_reintegro DESC")

es_admin = False
if st.query_params.get("admin") == "1":
    with st.expander("🔐 Panel de Administración (Solo propietario)", expanded=True):
        clave = st.text_input("Clave de administrador:", type="password", key="admin_pwd")
        import os
        pwd_real = st.secrets.get("ADMIN_PASSWORD", os.environ.get("ADMIN_PASSWORD", "macro2026"))
        if clave == pwd_real:
            es_admin = True
            c_adm1, c_adm2 = st.columns([2, 3])
            if c_adm1.button("🕷️ Ejecutar Scraper Web + IA ahora", type="primary"):
                with st.spinner("Rastreando portales y estructurando con IA..."):
                    res = ejecutar_scraper_completo(origen="Manual Admin")
                st.success(f"Portales: {res['fuentes_ok']} | Activas: {res['nuevas']}")
                st.rerun()
            c_adm2.caption(f"🕒 Última sincronización: **{ult_fecha_txt}** | Total activas: **{len(df_all)}**")

# --- ENCABEZADO HERO FINTECH ---
st.markdown(f"""
<div class="hero-fintech">
    <div><h1>💳 Radar Central de Beneficios & Descuentos</h1>
    <p>Comparador inteligente por día, banco, paquete VIP, Jubilados, Pensionados y Discapacidad (CUD)</p></div>
    <div class="fecha-pill">📅 {dia_hoy_nombre.upper()} {hoy_dt.strftime('%d/%m/%Y')}<br>
    <span style="font-size:0.78rem; color:#6EE7B7; font-weight:600;">● {len(df_all)} promociones activas</span></div>
</div>
""", unsafe_allow_html=True)

# --- BARRA HORIZONTAL DE MENÚS Y FILTROS EN CASCADA (ESTILO E-COMMERCE) ---
todas_entidades = sorted(df_all["entidad"].unique().tolist())
todos_rubros = sorted(df_all["rubro"].unique().tolist())

if "f_entidades" not in st.session_state:
    st.session_state.f_entidades = todas_entidades.copy()
if "f_rubros" not in st.session_state:
    st.session_state.f_rubros = todos_rubros.copy()

fc1, fc2, fc3, fc4, fc5 = st.columns([1.35, 1.55, 1.25, 1.35, 1.5])

# COLUMNA 1: ENTIDADES (Desplegable hacia abajo con acciones rápidas)
with fc1:
    lbl_ent = f"🏦 Entidades ({len(st.session_state.f_entidades)}/{len(todas_entidades)})"
    with st.popover(lbl_ent, use_container_width=True):
        b_all, b_none = st.columns(2)
        if b_all.button("✓ Todas", key="ent_all", use_container_width=True):
            st.session_state.f_entidades = todas_entidades.copy()
            st.rerun()
        if b_none.button("✕ Ninguna", key="ent_none", use_container_width=True):
            st.session_state.f_entidades = []
            st.rerun()
        st.markdown("---")
        ent_seleccionadas = []
        for ent in todas_entidades:
            tipo_e = df_all[df_all["entidad"] == ent]["tipo_entidad"].iloc[0]
            icono_t = "🏛️" if tipo_e == "Banco" else "📱"
            if st.checkbox(f"{icono_t} {ent}", value=(ent in st.session_state.f_entidades), key=f"chk_ent_{ent}"):
                ent_seleccionadas.append(ent)
        st.session_state.f_entidades = ent_seleccionadas

# COLUMNA 2: PAQUETES Y SUBMENÚS POR ENTIDAD (Flechita ▸ desplegable por banco)
df_sub_ent = df_all[df_all["entidad"].isin(st.session_state.f_entidades)]
todos_segmentos = sorted(df_sub_ent["segmento"].unique().tolist())
if "f_segmentos" not in st.session_state:
    st.session_state.f_segmentos = todos_segmentos.copy()
else:
    # Mantener sincronizados los segmentos válidos cuando cambian las entidades
    validos_prev = [s for s in st.session_state.f_segmentos if s in todos_segmentos]
    st.session_state.f_segmentos = validos_prev if validos_prev else todos_segmentos.copy()

with fc2:
    lbl_seg = f"💎 Paquetes / Niveles ({len(st.session_state.f_segmentos)})"
    with st.popover(lbl_seg, use_container_width=True):
        s_all, s_vip = st.columns(2)
        if s_all.button("✓ Todos", key="seg_all", use_container_width=True):
            st.session_state.f_segmentos = todos_segmentos.copy()
            st.rerun()
        if s_vip.button("👑 Solo VIP", key="seg_vip", use_container_width=True):
            st.session_state.f_segmentos = [s for s in todos_segmentos if any(k in s.lower() for k in ["black", "selecta", "éminent", "eminent", "premium", "signature", "singular", "top", "alto"])]
            st.rerun()
        st.caption("Submenú por entidad seleccionada (▸):")
        seg_elegidos_set = set()
        for ent_grp in sorted(df_sub_ent["entidad"].unique().tolist()):
            segs_de_ent = sorted(df_sub_ent[df_sub_ent["entidad"] == ent_grp]["segmento"].unique().tolist())
            with st.expander(f"▸ {ent_grp} ({len(segs_de_ent)})", expanded=False):
                for s in segs_de_ent:
                    if st.checkbox(s, value=(s in st.session_state.f_segmentos), key=f"sub_{ent_grp}_{s}"):
                        seg_elegidos_set.add(s)
                    else:
                        # Si estaba marcado en otro banco, respetar selección global del segmento
                        pass
        # Si el usuario interactuó con submenús, actualizamos; sino conservamos
        if seg_elegidos_set:
            st.session_state.f_segmentos = sorted(list(seg_elegidos_set))

# COLUMNA 3: RUBROS EN LISTA VERTICAL
with fc3:
    lbl_rub = f"🏷️ Rubros ({len(st.session_state.f_rubros)}/{len(todos_rubros)})"
    with st.popover(lbl_rub, use_container_width=True):
        r_all, r_none = st.columns(2)
        if r_all.button("✓ Todos", key="rub_all", use_container_width=True):
            st.session_state.f_rubros = todos_rubros.copy()
            st.rerun()
        if r_none.button("✕ Ninguno", key="rub_none", use_container_width=True):
            st.session_state.f_rubros = []
            st.rerun()
        st.markdown("---")
        iconos_rubro = {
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
        rub_seleccionados = []
        for rub in todos_rubros:
            ic = iconos_rubro.get(rub, "🏷️")
            if st.checkbox(f"{ic} {rub}", value=(rub in st.session_state.f_rubros), key=f"chk_rub_{rub}"):
                rub_seleccionados.append(rub)
        st.session_state.f_rubros = rub_seleccionados

# COLUMNA 4: ACCESOS ESPECIALES (Inclusión Social y Programas de Puntos)
with fc4:
    with st.popover("🎯 Perfil Especial ▾", use_container_width=True):
        st.markdown("**Filtros rápidos de perfil:**")
        solo_social = st.checkbox("♿👴 Jubilados, Pensionados y CUD", value=False, key="chk_soc_top")
        solo_puntos = st.checkbox("🏆 Con Programas de Puntos / Club", value=False, key="chk_pts_top")
        solo_cuotas = st.checkbox("💳 Con Cuotas sin Interés", value=False, key="chk_cuo_top")

# COLUMNA 5: BUSCADOR RÁPIDO POR COMERCIO
with fc5:
    busqueda_comercio = st.text_input("Buscar", placeholder="🔎 Comercio, tarjeta o medio...", label_visibility="collapsed")

# Aplicar filtros combinados
df_filtrado = df_all[
    (df_all["entidad"].isin(st.session_state.f_entidades)) &
    (df_all["segmento"].isin(st.session_state.f_segmentos)) &
    (df_all["rubro"].isin(st.session_state.f_rubros))
].copy()

if solo_social:
    df_filtrado = df_filtrado[df_filtrado["segmento"].isin(["Jubilados y Pensionados", "Discapacidad / CUD"])]
if solo_puntos:
    df_filtrado = df_filtrado[df_filtrado["programa_loyalty"] != "Descuento Directo"]
if solo_cuotas:
    df_filtrado = df_filtrado[df_filtrado["cuotas_sin_interes"] > 0]
if busqueda_comercio.strip():
    q_txt = busqueda_comercio.strip()
    df_filtrado = df_filtrado[
        df_filtrado["comercio"].str.contains(q_txt, case=False, na=False) |
        df_filtrado["entidad"].str.contains(q_txt, case=False, na=False) |
        df_filtrado["medio_pago"].str.contains(q_txt, case=False, na=False)
    ]

# Barra de Chips activos si hay algún filtro recortado
chips = []
if len(st.session_state.f_entidades) < len(todas_entidades):
    chips.append(f"🏦 {len(st.session_state.f_entidades)} entidades")
if len(st.session_state.f_rubros) < len(todos_rubros):
    chips.append(f"🏷️ {', '.join(st.session_state.f_rubros[:3])}{'...' if len(st.session_state.f_rubros)>3 else ''}")
if solo_social:
    chips.append("♿👴 Jubilados y CUD")
if solo_puntos:
    chips.append("🏆 Programas de Puntos")
if solo_cuotas:
    chips.append("💳 Cuotas s/interés")
if busqueda_comercio.strip():
    chips.append(f"🔎 '{busqueda_comercio.strip()}'")

if chips:
    ch_col1, ch_col2 = st.columns([5, 1])
    ch_html = "".join([f'<span class="filter-chip">{c}</span>' for c in chips])
    ch_col1.markdown(f'<div style="margin: 4px 0 10px 0;">{ch_html}</div>', unsafe_allow_html=True)
    if ch_col2.button("✕ Limpiar filtros", use_container_width=True):
        st.session_state.f_entidades = todas_entidades.copy()
        st.session_state.f_rubros = todos_rubros.copy()
        st.session_state.f_segmentos = sorted(df_all["segmento"].unique().tolist())
        st.rerun()

lista_tabs = [
    f"🔥 ¿Qué hay HOY? ({dia_hoy_nombre})", "🏆 Programas de Puntos y Beneficios", "♿👴 Jubilados y CUD",
    "🏦 Mapa por Banco", "📅 Grilla Semanal"
]
if es_admin:
    lista_tabs.append("🤖 Cargar Promo con IA")
tabs_objs = st.tabs(lista_tabs)
t_hoy, t_loyalty, t_social, t_banco, t_grilla = tabs_objs[:5]

with t_hoy:
    c_dia, c_ord = st.columns([2, 2])
    dia_elegido = c_dia.selectbox("Día a consultar:", DIAS_ES, index=hoy_dt.weekday())
    orden_elegido = c_ord.selectbox("Ordenar por:", ["Mayor % de descuento", "Mayor tope en $"])
    df_dia = df_filtrado[df_filtrado["dias_semana"].str.contains(dia_elegido, case=False, na=False)].copy()
    df_dia = df_dia.sort_values(by=["tope_reintegro", "porcentaje"] if orden_elegido == "Mayor tope en $" else ["porcentaje", "tope_reintegro"], ascending=False)
    mejor_pct = f"{int(df_dia['porcentaje'].max())}%" if not df_dia.empty else "0%"
    mejor_tope = f"${int(df_dia['tope_reintegro'].max()):,}".replace(",", ".") if not df_dia.empty else "$0"
    k1, k2, k3 = st.columns(3)
    k1.markdown(f'<div class="kpi-box"><div class="kpi-label">Promos activas el {dia_elegido}</div><div class="kpi-val-cyan">{len(df_dia)}</div></div>', unsafe_allow_html=True)
    k2.markdown(f'<div class="kpi-box"><div class="kpi-label">Mejor descuento del día</div><div class="kpi-val-green">{mejor_pct}</div></div>', unsafe_allow_html=True)
    k3.markdown(f'<div class="kpi-box"><div class="kpi-label">Mayor tope individual</div><div class="kpi-val-gold">{mejor_tope}</div></div>', unsafe_allow_html=True)
    st.markdown("<br>", unsafe_allow_html=True)
    if df_dia.empty:
        st.info(f"No hay promociones cargadas para {dia_elegido} con los filtros actuales.")
    else:
        for rubro_grp, sub in df_dia.groupby("rubro"):
            st.markdown(f"### 🏷️ {rubro_grp} ({len(sub)})")
            cols = st.columns(2)
            for idx, (_, row) in enumerate(sub.iterrows()):
                with cols[idx % 2]: render_tarjeta_promo(row)

with t_loyalty:
    st.subheader("🏆 Programas de Puntos, Clubes y Niveles por Saldo / Consumo")
    st.info("🚀 **Ahorro acumulable:** Los canjes de puntos y niveles por saldos vista / inversiones (**Macro Premia / Loyalty**, **Quiero!**, **SuperClub+**, **Personal Pay Nivel 4**, **Ualá+**) suelen tener topes propios que se suman al descuento bancario del día.")
    df_loy = df_all[df_all["programa_loyalty"] != "Descuento Directo"].copy()
    lc1, lc2, lc3 = st.columns(3)
    prog_sel = lc1.selectbox("Programa / Club de Puntos:", ["Todos"] + sorted(df_loy["programa_loyalty"].unique().tolist()))
    dia_loy = lc2.selectbox("Día:", ["Todos los días"] + DIAS_ES, key="dia_loy")
    rub_loy = lc3.selectbox("Rubro:", ["Todos"] + sorted(df_loy["rubro"].unique().tolist()), key="rub_loy")
    if prog_sel != "Todos": df_loy = df_loy[df_loy["programa_loyalty"] == prog_sel]
    if dia_loy != "Todos los días": df_loy = df_loy[df_loy["dias_semana"].str.contains(dia_loy, case=False, na=False)]
    if rub_loy != "Todos": df_loy = df_loy[df_loy["rubro"] == rub_loy]
    st.divider()
    if df_loy.empty:
        st.warning("No hay beneficios Loyalty para esa combinación de filtros.")
    else:
        for rubro_grp, sub in df_loy.groupby("rubro"):
            st.markdown(f"### 💎 {rubro_grp} ({len(sub)})")
            cols = st.columns(2)
            for idx, (_, row) in enumerate(sub.iterrows()):
                with cols[idx % 2]: render_tarjeta_promo(row)

with t_social:
    st.subheader("♿👴 Beneficios Exclusivos: Jubilados, Pensionados y Discapacidad (CUD)")
    st.info("💡 **Tope independiente:** En la mayoría de los bancos (Nación, Provincia, Ciudad, Macro, Galicia, Supervielle), estos reintegros tienen un **tope separado** del beneficio general y son acumulables.")
    df_soc = df_all[df_all["segmento"].isin(["Jubilados y Pensionados", "Discapacidad / CUD"])].copy()
    sc1, sc2, sc3 = st.columns(3)
    grupo_soc = sc1.selectbox("Grupo:", ["Todos", "Jubilados y Pensionados", "Discapacidad / CUD"])
    dia_soc = sc2.selectbox("Filtrar por día:", ["Todos los días"] + DIAS_ES)
    banco_soc = sc3.selectbox("Entidad:", ["Todas"] + sorted(df_soc["entidad"].unique().tolist()))
    if grupo_soc != "Todos": df_soc = df_soc[df_soc["segmento"] == grupo_soc]
    if dia_soc != "Todos los días": df_soc = df_soc[df_soc["dias_semana"].str.contains(dia_soc, case=False, na=False)]
    if banco_soc != "Todas": df_soc = df_soc[df_soc["entidad"] == banco_soc]
    st.divider()
    for rubro_grp, sub in df_soc.groupby("rubro"):
        st.markdown(f"### 🏥🛒 {rubro_grp} ({len(sub)})")
        cols = st.columns(2)
        for idx, (_, row) in enumerate(sub.iterrows()):
            with cols[idx % 2]: render_tarjeta_promo(row)

with t_banco:
    st.subheader("🏦 Comparador por Banco y Segmento / Paquete")
    banco_elegido = st.selectbox("Seleccioná una entidad:", todas_entidades)
    df_b = df_all[df_all["entidad"] == banco_elegido].copy()
    bg_b, ac_b = COLORES_MARCA.get(banco_elegido, ("#1E293B", "#38BDF8"))
    st.markdown(
        f'<div style="display:flex; align-items:center; gap:14px; background:rgba(15,23,42,0.85); border:1px solid {ac_b}; border-left:6px solid {ac_b}; border-radius:14px; padding:12px 18px; margin:10px 0 14px 0;">'
        f'{obtener_logo_html(banco_elegido, 36)}'
        f'<div><div style="font-size:1.25rem; font-weight:800; color:#FFFFFF;">{banco_elegido}</div>'
        f'<div style="font-size:0.82rem; color:#94A3B8;">{len(df_b)} beneficios activos en {df_b["segmento"].nunique()} segmento(s)</div></div></div>',
        unsafe_allow_html=True
    )
    segmentos_banco = sorted(df_b["segmento"].unique().tolist())
    seg_filtro_b = st.multiselect("Comparar paquetes:", segmentos_banco, default=segmentos_banco)
    for seg in seg_filtro_b:
        sub_s = df_b[df_b["segmento"] == seg]
        st.markdown(f"### 💎 Paquete / Segmento: {seg} ({len(sub_s)} beneficios)")
        cols = st.columns(2)
        for idx, (_, row) in enumerate(sub_s.iterrows()):
            with cols[idx % 2]: render_tarjeta_promo(row)

with t_grilla:
    st.subheader("📅 Matriz Semanal de Beneficios (Lunes a Domingo)")
    filas_html = []
    for _, r in df_filtrado.iterrows():
        compra_opt = int(round(r["tope_reintegro"] / (r["porcentaje"] / 100.0))) if r["porcentaje"] > 0 else 0
        _, acento = COLORES_MARCA.get(r["entidad"], ("#1E293B", "#7DD3FC"))
        filas_html.append(
            f"<tr><td style='border-left: 4px solid {acento};'><div style='display:flex; align-items:center; gap:8px;'>{obtener_logo_html(r['entidad'], 22)}<div><strong>{r['entidad']}</strong><br><span style='color:#FCD34D; font-size:0.76rem;'>{r['segmento']}</span></div></div></td>"
            f"<td>{r['rubro']}</td><td><strong>{r['comercio']}</strong><br><span style='color:#94A3B8; font-size:0.78rem;'>{r['medio_pago']}</span></td>"
            f"<td style='color:#6EE7B7; font-weight:600;'>{r['dias_semana']}</td><td style='color:#34D399; font-weight:800; text-align:center;'>{int(r['porcentaje'])}%</td>"
            f"<td style='text-align:right; font-weight:700;'>${int(r['tope_reintegro']):,}".replace(",", ".") + f"<br><span style='color:#94A3B8; font-size:0.74rem;'>{r['frecuencia_tope']}</span></td>"
            f"<td style='text-align:right; color:#38BDF8; font-weight:700;'>${compra_opt:,}".replace(",", ".") + "</td></tr>"
        )
    st.markdown(f'<div class="tabla-wrap"><table class="tabla-promos"><thead><tr><th>Entidad / Paquete</th><th>Rubro</th><th>Comercios y Medio</th><th>Días</th><th style="text-align:center;">%</th><th style="text-align:right;">Tope</th><th style="text-align:right;">Compra Óptima</th></tr></thead><tbody>{"".join(filas_html)}</tbody></table></div>', unsafe_allow_html=True)

if es_admin:
    with tabs_objs[5]:
        st.subheader("🤖 Extractor IA de Legales y Promociones")
        c1, c2 = st.columns([1, 3])
        ent_input = c1.text_input("Banco / Fintech:", value="Banco Macro")
        txt_promo = st.text_area("Texto de la promoción o legal:", height=150)
        if st.button("✨ Procesar con IA y guardar en el Radar", type="primary"):
            if txt_promo.strip():
                with st.spinner("Extrayendo segmentos y topes..."):
                    cant = extraer_y_guardar_promo_ia(ent_input.strip(), txt_promo.strip())
                st.success(f"✅ Se agregaron {cant} registro(s) estructurado(s).")
                st.rerun()


# ==============================================================================
# WIDGET FLOTANTE ABAJO A LA DERECHA (GLOBO DE CÓMIC)
# ==============================================================================
if "chat_abierto" not in st.session_state:
    st.session_state.chat_abierto = False

if "chat_historial" not in st.session_state:
    st.session_state.chat_historial = [
        {
            "role": "assistant",
            "content": f"¡Hola! Hoy es **{dia_hoy_nombre}**. Contame qué banco o billetera tenés y qué querés comprar, o tocá una opción rápida 👇"
        }
    ]

# SVG de globo de diálogo estilo historieta / cómic (con colita curva y puntos suspensivos)
svg_comic_bubble = """
<svg width="30" height="30" viewBox="0 0 64 64" fill="none" xmlns="http://www.w3.org/2000/svg">
  <path d="M32 6C16.536 6 4 16.297 4 29C4 35.612 7.392 41.57 12.838 45.774L8.5 57.5L21.65 51.026C24.918 51.662 28.4 52 32 52C47.464 52 60 41.703 60 29C60 16.297 47.464 6 32 6Z"
        fill="#FFFFFF" stroke="#0F172A" stroke-width="4" stroke-linejoin="round"/>
  <circle cx="21" cy="29" r="3.5" fill="#0F172A"/>
  <circle cx="32" cy="29" r="3.5" fill="#0F172A"/>
  <circle cx="43" cy="29" r="3.5" fill="#0F172A"/>
</svg>
"""

st.markdown("""
<style>
    /* Ocultar completamente el badge 'Manage app' y marca de agua inferior derecha */
    div[class*="viewerBadge"],
    div[data-testid="manage-app-button"],
    button[title="Manage app"],
    a[href*="streamlit.io/cloud"] {
        display: none !important;
        visibility: hidden !important;
        opacity: 0 !important;
        pointer-events: none !important;
    }

    /* Contenedor anclado fijo abajo a la derecha */
    div[data-testid="stVerticalBlock"]:has(> div.element-container div#anchor-chat-fab) {
        position: fixed !important;
        bottom: 22px !important;
        right: 22px !important;
        z-index: 999999 !important;
        width: 390px !important;
        max-width: 92vw !important;
        background: transparent !important;
        pointer-events: none !important;
    }

    /* Habilitar clics solo en los elementos interactivos del chat */
    div[data-testid="stVerticalBlock"]:has(> div.element-container div#anchor-chat-fab) > div {
        pointer-events: auto !important;
    }

    /* Ventana emergente 100% OPACA (sin transparencia con el fondo) */
    div[data-testid="stVerticalBlock"]:has(> div.element-container div#anchor-chat-fab) div[data-testid="stVerticalBlockBorderWrapper"] {
        background-color: #0B1324 !important;
        background: linear-gradient(180deg, #0F1A30 0%, #09101F 100%) !important;
        border: 2px solid #38BDF8 !important;
        border-radius: 18px !important;
        padding: 14px !important;
        box-shadow: 0 24px 60px rgba(0, 0, 0, 0.92), 0 0 0 1px rgba(56, 189, 248, 0.25) !important;
        margin-bottom: 10px !important;
    }

    /* Fondo opaco en el área de mensajes y en los globos de chat */
    div[data-testid="stVerticalBlock"]:has(> div.element-container div#anchor-chat-fab) div[data-testid="stChatMessage"] {
        background-color: #13203B !important;
        border: 1px solid rgba(148, 163, 184, 0.22) !important;
        border-radius: 12px !important;
        padding: 10px 12px !important;
    }

    /* Botones rápidos dentro del chat */
    div[data-testid="stVerticalBlock"]:has(> div.element-container div#anchor-chat-fab) div[data-testid="stVerticalBlockBorderWrapper"] div.stButton > button {
        background: #172747 !important;
        border: 1px solid rgba(56, 189, 248, 0.45) !important;
        border-radius: 10px !important;
        padding: 6px 10px !important;
        font-size: 0.80rem !important;
        font-weight: 700 !important;
        box-shadow: none !important;
        float: none !important;
        width: 100% !important;
    }
    div[data-testid="stVerticalBlock"]:has(> div.element-container div#anchor-chat-fab) div[data-testid="stVerticalBlockBorderWrapper"] div.stButton > button:hover {
        background: #0284C7 !important;
        transform: none !important;
    }

    /* Botón principal disparador abajo a la derecha */
    div[data-testid="stVerticalBlock"]:has(> div.element-container div#anchor-chat-fab) > div.element-container:last-child div.stButton > button {
        background: linear-gradient(135deg, #0284C7 0%, #2563EB 100%) !important;
        color: #FFFFFF !important;
        border: 2.5px solid #E0F2FE !important;
        border-radius: 999px !important;
        padding: 10px 20px !important;
        font-weight: 800 !important;
        font-size: 0.95rem !important;
        box-shadow: 0 10px 28px rgba(2, 132, 199, 0.6), 0 4px 12px rgba(0, 0, 0, 0.6) !important;
        float: right !important;
        width: auto !important;
    }
    div[data-testid="stVerticalBlock"]:has(> div.element-container div#anchor-chat-fab) > div.element-container:last-child div.stButton > button:hover {
        transform: scale(1.04) !important;
    }
</style>
""", unsafe_allow_html=True)

chat_box = st.container()
with chat_box:
    st.markdown('<div id="anchor-chat-fab"></div>', unsafe_allow_html=True)

    if st.session_state.chat_abierto:
        # Panel interactivo dentro de un único contenedor 100% opaco
        with st.container(border=True):
            st.markdown(f"""
            <div class="chat-comic-header">
                {svg_comic_bubble}
                <div>
                    <div>Asistente de Promociones</div>
                    <div style="font-size:0.74rem; font-weight:500; color:#94A3B8;">Preguntame en palabras simples</div>
                </div>
            </div>
            """, unsafe_allow_html=True)
            # Botones rápidos de 1 clic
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

            # Historial con altura fija scrolleable
            mensajes_box = st.container(height=230)
            with mensajes_box:
                for msg in st.session_state.chat_historial:
                    with st.chat_message(msg["role"], avatar="💬" if msg["role"] == "assistant" else "🧑"):
                        st.markdown(msg["content"])

            # Formulario de envío limpio dentro de la ventana flotante
            with st.form("form_chat_flotante", clear_on_submit=True):
                c_inp, c_send = st.columns([4, 1.3])
                txt_user = c_inp.text_input("Consulta", placeholder="Ej: Tengo Macro, ¿dónde cargo nafta?", label_visibility="collapsed")
                enviado = c_send.form_submit_button("Enviar", use_container_width=True)

            consulta_final = pregunta_rapida or (txt_user.strip() if enviado and txt_user.strip() else None)
            if consulta_final:
                st.session_state.chat_historial.append({"role": "user", "content": consulta_final})
                rta = responder_consulta_promos(consulta_final, df_all, dia_hoy_nombre)
                st.session_state.chat_historial.append({"role": "assistant", "content": rta})
                st.rerun()

    # Botón flotante inferior derecho con ícono de globo de diálogo de cómic
    etiqueta_fab = "✕ Cerrar chat" if st.session_state.chat_abierto else "💬 ¿Te ayudo?"
    if st.button(etiqueta_fab, key="btn_toggle_chat_comic"):
        st.session_state.chat_abierto = not st.session_state.chat_abierto
        st.rerun()
