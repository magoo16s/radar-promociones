with open("app_promos.py", "r", encoding="utf-8") as f:
    code = f.read()

# 1. Quitar inicialización de monto_gasto
code = code.replace('if "monto_gasto" not in st.session_state:\n    st.session_state.monto_gasto = 0\n\n', '')
code = code.replace('                st.session_state.monto_gasto = 0\n', '')

# 2. Reemplazar la barra superior de 5 columnas por 4 columnas limpias sin el input de gasto
inicio_top = code.find("# ==============================================================================\n# 1. BARRA SUPERIOR")
fin_top = code.find("# ==============================================================================\n# 2. COLUMNA IZQUIERDA")

nueva_barra_4cols = '''# ==============================================================================
# 1. BARRA SUPERIOR + BOTÓN FILTROS + BUSCADOR + CLARO/OSCURO
# ==============================================================================
top_btn, top_c1, top_c2, top_c4 = st.columns([1.0, 4.1, 3.5, 1.4], vertical_alignment="center")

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
            <div class="macro-topbar-title" style="font-size: 1.15rem; white-space: nowrap;">💳 Radar Central de Beneficios</div>
            <div class="macro-topbar-sub" style="font-size: 0.78rem;">Hoy es <b>{dia_hoy_nombre}</b> • Comparador de tarjetas y billeteras</div>
        </div>
    </div>
    """, unsafe_allow_html=True)

with top_c2:
    busqueda_libre = st.text_input(
        "Buscar comercio o banco",
        placeholder="🔍 Buscar comercio, banco, tarjeta o rubro...",
        label_visibility="collapsed"
    )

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

'''

if inicio_top != -1 and fin_top != -1:
    code = code[:inicio_top] + nueva_barra_4cols + code[fin_top:]

# 3. Limpiar cálculo de gasto_est en ordenamiento, breadcrumb y tarjetas
old_sort_block = '''    gasto_est = st.session_state.monto_gasto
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
    )'''

new_sort_block = '''    if st.session_state.orden_sel == "Mayor % de descuento":
        df = df.sort_values(by=["porcentaje", "tope_reintegro"], ascending=[False, False])
    elif st.session_state.orden_sel == "Mayor tope de reintegro":
        df = df.sort_values(by=["tope_reintegro", "porcentaje"], ascending=[False, False])
    elif st.session_state.orden_sel == "Más cuotas sin interés":
        df = df.sort_values(by=["cuotas_sin_interes", "porcentaje"], ascending=[False, False])
    else:
        df = df.sort_values(by=["entidad", "porcentaje"], ascending=[True, False])

    ruta_bancos = f" > {', '.join(entidades_seleccionadas)}" if entidades_seleccionadas else ""

    st.markdown(
        f'<div class="breadcrumb-bar">Inicio  ›  <b>{st.session_state.dia_sel}</b>  ›  '
        f'<b>{st.session_state.rubro_sel}</b>{ruta_bancos}  —  '
        f'Mostrando <b>{len(df)}</b> beneficios vigentes</div>',
        unsafe_allow_html=True
    )'''

code = code.replace(old_sort_block, new_sort_block)

old_card_calc = '''                    if gasto_est > 0 and row["ahorro_estimado"] > 0:
                        ah_fmt = f"${int(row['ahorro_estimado']):,}".replace(",", ".")
                        fin_fmt = f"${int(gasto_est - row['ahorro_estimado']):,}".replace(",", ".")
                        calc_html = f'<div class="promo-calc-line">Ahorrás {ah_fmt} · Pagás {fin_fmt}</div>'
                    else:
                        calc_html = ""'''

code = code.replace(old_card_calc, '')
code = code.replace("                    f'{calc_html}'\n", '')

with open("app_promos.py", "w", encoding="utf-8") as f:
    f.write(code)

import py_compile
py_compile.compile("app_promos.py", doraise=True)
print("✅ Campo 'Gasto estimado' eliminado y barra superior alineada.")
