with open("app_promos.py", "r") as f:
    code = f.read()

# 1. CSS profesional para botones popover estilo barra de filtros e-commerce
css_ecommerce = """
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
</style>"""

code = code.replace("</style>", css_ecommerce, 1)

# 2. Reemplazar el sidebar cargado por un sidebar limpio + barra superior de columnas desplegables
inicio_sb = code.index('with st.sidebar:')
fin_hero = code.index('t_hoy, t_loyalty')

nuevo_bloque_filtros = '''with st.sidebar:
    st.markdown("### ⚙️ Panel de Control")
    st.caption(f"🕒 Última sincronización:\\n**{ult_fecha_txt}**")
    if st.button("🕷️ Actualizar Portales Web + IA", use_container_width=True, type="primary"):
        with st.spinner("Rastreando portales y estructurando con IA..."):
            res = ejecutar_scraper_completo(origen="Manual Sidebar")
        st.success(f"Portales: {res['fuentes_ok']} | Activas: {res['nuevas']}")
        st.rerun()
    st.divider()
    st.markdown("#### 📊 Resumen de Base")
    st.caption(f"• **{df_all['entidad'].nunique()}** Bancos y Fintechs\\n• **{len(df_all)}** Beneficios vigentes\\n• Rotación automática: **Lunes 08:30**")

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
            "Supermercados": "🛒", "Combustibles": "⛽", "Gastronomía": "🍽️",
            "Farmacias y Perfumerías": "💊", "Indumentaria y Shoppings": "👕",
            "Comercios de Barrio": "🏪", "Otros": "✨"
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

'''

nuevo_code = code[:inicio_sb] + nuevo_bloque_filtros + code[fin_hero:]
with open("app_promos.py", "w") as f:
    f.write(nuevo_code)
print("✅ Barra de filtros en cascada estilo e-commerce aplicada.")
