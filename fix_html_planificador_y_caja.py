import py_compile

with open("app_promos.py", "r", encoding="utf-8") as f:
    code = f.read()

# 1. Reemplazar el HTML multilínea del Planificador Semanal por HTML compacto en una sola línea (inmune a renglones en blanco)
old_planner_md = '''                        st.markdown(f"""
                        <div class="planner-day-card">
                            <div class="planner-day-title">
                                <span>{item_p['dia']}</span>
                                {tag_hoy}
                            </div>
                            {items_html}
                        </div>
                        """, unsafe_allow_html=True)'''

new_planner_md = '''                        st.markdown(
                            f'<div class="planner-day-card">'
                            f'<div class="planner-day-title"><span>{item_p["dia"]}</span>{tag_hoy}</div>'
                            f'{items_html}'
                            f'</div>',
                            unsafe_allow_html=True
                        )'''

assert old_planner_md in code, "No se encontró old_planner_md"
code = code.replace(old_planner_md, new_planner_md, 1)

# 2. Blindar también el HTML de Modo Caja para que no se rompa si sim_c_html está vacío
old_caja_md = '''            st.markdown(f"""
            <div class="caja-card">
                <div style="display:flex; justify-content:space-between; align-items:center; gap:10px; flex-wrap:wrap;">
                    <span style="font-size:1.12rem; font-weight:800; color:{TEXT_PRIMARY};">{r_c['entidad']} · {r_c['comercio']}</span>
                    <span class="promo-badge-off" style="font-size:1.08rem;">{pct_c} · {tope_c}</span>
                </div>
                {sim_c_html}
                <div class="caja-step"><b>1. Cómo pagar:</b> {app_instruccion}</div>
                <div class="caja-step"><b>2. Acumulabilidad:</b> {r_c['estado_acumulable']} — {r_c['detalle_acumulable']}</div>
            </div>
            """, unsafe_allow_html=True)'''

new_caja_md = '''            st.markdown(
                f'<div class="caja-card">'
                f'<div style="display:flex; justify-content:space-between; align-items:center; gap:10px; flex-wrap:wrap;">'
                f'<span style="font-size:1.12rem; font-weight:800; color:{TEXT_PRIMARY};">{r_c["entidad"]} · {r_c["comercio"]}</span>'
                f'<span class="promo-badge-off" style="font-size:1.08rem;">{pct_c} · {tope_c}</span>'
                f'</div>'
                f'{sim_c_html}'
                f'<div class="caja-step"><b>1. Cómo pagar:</b> {app_instruccion}</div>'
                f'<div class="caja-step"><b>2. Acumulabilidad:</b> {r_c["estado_acumulable"]} — {r_c["detalle_acumulable"]}</div>'
                f'</div>',
                unsafe_allow_html=True
            )'''

if old_caja_md in code:
    code = code.replace(old_caja_md, new_caja_md, 1)

with open("app_promos.py", "w", encoding="utf-8") as f:
    f.write(code)

py_compile.compile("app_promos.py", doraise=True)
print("✅ HTML del Planificador Semanal y Modo Caja blindado contra renglones en blanco.")
