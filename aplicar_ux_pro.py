with open("app_promos.py", "r") as f:
    code = f.read()

# 1. Agregar CSS para popovers/listas desplegables en Modo Claro/Oscuro + chips de filtro + bloque de condición de pago
css_ux_extra = """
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
</style>
"""

code = code.replace('</style>\n""", unsafe_allow_html=True)', css_ux_extra + '""", unsafe_allow_html=True)', 1)

# 2. Agregar botón rápido "📅 Ver solo HOY" junto al selector de día en la sidebar
old_dia_box = '''    dia_elegido = st.selectbox(
        "Día",
        opciones_dias,
        index=idx_dia,
        label_visibility="collapsed",
        format_func=lambda d: f"📅 {d} (Hoy)" if d == dia_hoy_nombre else f"📅 {d}"
    )
    st.session_state.dia_sel = dia_elegido'''

new_dia_box = '''    c_d1, c_d2 = st.columns([1, 1])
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
        st.rerun()'''

code = code.replace(old_dia_box, new_dia_box)

# 3. Mejorar estado vacío con botón de rescate inmediato
old_empty = '''if df.empty:
    st.info("No hay promociones que coincidan con esa combinación exacta de filtros. Probá cambiar el día o limpiar algún filtro en la columna izquierda.")'''

new_empty = '''if df.empty:
    st.warning("No encontramos promociones con esa combinación exacta de filtros.")
    if st.button("🔄 Ver todas las promociones disponibles sin restricciones", type="primary"):
        st.session_state.rubro_sel = "Todos"
        st.session_state.dia_sel = "Todos los días"
        st.session_state.solo_cuotas = False
        st.session_state.solo_jubilados_cud = False
        for k in list(st.session_state.keys()):
            if k.startswith(("chk_ent_", "chk_seg_", "chk_med_")):
                st.session_state[k] = False
        st.rerun()'''

code = code.replace(old_empty, new_empty)

# 4. Enriquecer la tarjeta con cálculo de "Compra máxima para aprovechar el tope" y caja de medio de pago
old_card_render = '''                tope_txt = f"Tope: ${int(row['tope_reintegro']):,} ({row['frecuencia_tope']})".replace(",", ".") if row["tope_reintegro"] > 0 else "Sin tope especificado"

                html_tarjeta = (
                    f'<div class="promo-card">'
                    f'<div>'
                    f'<div style="display:flex; align-items:center; justify-content:space-between; margin-bottom:10px;">'
                    f'<div style="display:flex; align-items:center; gap:8px;">{logo_html}<span style="font-weight:700; font-size:0.9rem;">{row["entidad"]}</span></div>'
                    f'<span style="font-size:0.74rem; color:{TEXT_SECONDARY}; font-weight:600;">{row["rubro"]}</span>'
                    f'</div>'
                    f'<div><span class="promo-badge-off">{pct_txt}</span>{cuotas_html}</div>'
                    f'<div class="promo-comercio">{row["comercio"]}</div>'
                    f'<div class="promo-meta">💳 <b>{row["segmento"]}</b> • {row["medio_pago"]}</div>'
                    f'<div class="promo-meta">📅 {row["dias_semana"]}</div>'
                    f'<div class="promo-tope">{tope_txt}</div>'
                    f'</div>'
                    f'<div class="promo-footer-tag">{row["vigencia_detalle"]}</div>'
                    f'</div>'
                )'''

new_card_render = '''                if row["tope_reintegro"] > 0:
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
                )'''

code = code.replace(old_card_render, new_card_render)

with open("app_promos.py", "w") as f:
    f.write(code)

import py_compile
py_compile.compile("app_promos.py", doraise=True)
print("✅ Mejoras de UX aplicadas y compiladas correctamente.")
