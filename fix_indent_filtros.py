with open("app_promos.py", "r", encoding="utf-8") as f:
    code = f.read()

inicio = code.find("# ==============================================================================\n# 2. BARRA LATERAL REORDENADA CON LÓGICA MENTAL APB")
fin = code.find("# ==============================================================================\n# 6. PANEL DE ADMINISTRACIÓN OCULTO")

if inicio == -1 or fin == -1:
    raise RuntimeError("No se encontraron los marcadores de sección 2 y 6 en app_promos.py")

seccion_limpia = '''# ==============================================================================
# 2. COLUMNA IZQUIERDA DE FILTROS (DESPLEGABLE CON BOTÓN ☰ FILTROS)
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
entidades_todas = sorted(df_all["entidad"].unique().tolist())
segmentos_todos = sorted(df_all["segmento"].unique().tolist())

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
            if c_d2.button("🗓️ Semana", use_container_width=True, type="primary" if st.session_state.dia_sel == "Todos los días" else "secondary"):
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

            # PASO 2 APB: TUS BANCOS Y BILLETERAS + GUARDAR EN URL
            st.markdown("### 2️⃣ Tus Bancos y Billeteras")
            with st.expander("🏦 Elegir mis entidades", expanded=True):
                filtro_txt_ent = st.text_input("Buscar banco...", placeholder="Filtrar banco o billetera...", label_visibility="collapsed", key="search_ent_side")
                entidades_filtradas_lista = [e for e in entidades_todas if filtro_txt_ent.lower() in e.lower()]
                for ent in entidades_filtradas_lista:
                    st.checkbox(ent, key=f"chk_ent_{ent}")

                entidades_activas_tmp = [e for e in entidades_todas if st.session_state.get(f"chk_ent_{e}", False)]
                if entidades_activas_tmp:
                    if st.button("📌 Fijar mis bancos en el link", use_container_width=True, help="Guarda tus bancos en la dirección web para agregarla a favoritos"):
                        st.query_params["bancos"] = ",".join(entidades_activas_tmp)
                        st.success("¡Listo! Guardá esta página en tus Favoritos.")

            st.divider()

            # PASO 3 APB: ATAJOS RÁPIDOS
            st.markdown("### 3️⃣ Atajos rápidos")
            st.session_state.solo_jubilados_cud = st.checkbox("👴 Jubilados, Pensionados y CUD", value=st.session_state.solo_jubilados_cud)
            st.session_state.solo_cuotas = st.checkbox("💳 Solo con cuotas sin interés", value=st.session_state.solo_cuotas)
            st.session_state.solo_modo = st.checkbox("📲 Pagando con QR MODO", value=st.session_state.solo_modo)

            st.divider()

            # PASO 4 APB: RUBROS / CATEGORÍAS
            st.markdown("### 4️⃣ ¿Qué vas a comprar?")
            entidades_sel_cnt = [e for e in entidades_todas if st.session_state.get(f"chk_ent_{e}", False)]
            df_side_dia = df_all if st.session_state.dia_sel == "Todos los días" else df_all[df_all["dias_semana"].str.contains(st.session_state.dia_sel, case=False, na=False)]
            if entidades_sel_cnt:
                df_side_dia = df_side_dia[df_side_dia["entidad"].isin(entidades_sel_cnt)]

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
                for seg in segmentos_todos:
                    st.checkbox(seg, key=f"chk_seg_{seg}")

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

# Leer selecciones activas (funciona tanto con columna abierta como cerrada)
entidades_seleccionadas = [e for e in entidades_todas if st.session_state.get(f"chk_ent_{e}", False)]
segmentos_seleccionados = [s for s in segmentos_todos if st.session_state.get(f"chk_seg_{s}", False)]

# ==============================================================================
# 3. CONTENIDO PRINCIPAL: PÍLDORAS RÁPIDAS + CHIPS + GRILLA DE TARJETAS
# ==============================================================================
with col_main:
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

    ruta_bancos = f" > {', '.join(entidades_seleccionadas)}" if entidades_seleccionadas else ""
    extra_calc = f" • Ordenado por <b>mayor ahorro para una compra de ${gasto_est:,}</b>".replace(",", ".") if gasto_est > 0 else ""

    st.markdown(
        f'<div class="breadcrumb-bar">Inicio  ›  <b>{st.session_state.dia_sel}</b>  ›  '
        f'<b>{st.session_state.rubro_sel}</b>{ruta_bancos}  —  '
        f'Mostrando <b>{len(df)}</b> beneficios vigentes{extra_calc}</div>',
        unsafe_allow_html=True
    )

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
        num_cols = 3 if st.session_state.sidebar_abierta else 4
        filas = [df.iloc[i:i+num_cols] for i in range(0, len(df), num_cols)]
        for bloque in filas:
            cols = st.columns(num_cols)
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

'''

code = code[:inicio] + seccion_limpia + code[fin:]

with open("app_promos.py", "w", encoding="utf-8") as f:
    f.write(code)

import py_compile
py_compile.compile("app_promos.py", doraise=True)
print("✅ Indentación corregida y compilación verificada sin errores.")
