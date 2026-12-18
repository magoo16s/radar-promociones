with open("app_promos.py", "r") as f:
    code = f.read()

# 1. Cambiar día por defecto a "Todos los días" para que todos los contadores coincidan 100% al entrar
#    y cuando el usuario elija un rubro que tiene 0 en un día específico, mostrar todo la semana automáticamente
code = code.replace(
    'if "dia_sel" not in st.session_state:\n    st.session_state.dia_sel = dia_hoy_nombre',
    'if "dia_sel" not in st.session_state:\n    st.session_state.dia_sel = "Todos los días"'
)

# 2. Calcular contadores de categorías según el día seleccionado (para que el número entre paréntesis SIEMPRE coincida)
old_mega = '''for idx, rub in enumerate(rubros_disponibles):
        col_actual = cols_mega[idx % 4]
        cant = len(df_all) if rub == "Todos" else len(df_all[df_all["rubro"] == rub])'''

new_mega = '''df_base_dia = df_all if st.session_state.dia_sel == "Todos los días" else df_all[df_all["dias_semana"].str.contains(st.session_state.dia_sel, case=False, na=False)]
    for idx, rub in enumerate(rubros_disponibles):
        col_actual = cols_mega[idx % 4]
        cant = len(df_base_dia) if rub == "Todos" else len(df_base_dia[df_base_dia["rubro"] == rub])'''

code = code.replace(old_mega, new_mega)

old_side_cnt = '''    for rub in [r for r in rubros_disponibles if r != "Todos"]:
        cant_r = len(df_all[df_all["rubro"] == rub])'''

new_side_cnt = '''    df_side_dia = df_all if st.session_state.dia_sel == "Todos los días" else df_all[df_all["dias_semana"].str.contains(st.session_state.dia_sel, case=False, na=False)]
    for rub in [r for r in rubros_disponibles if r != "Todos"]:
        cant_r = len(df_side_dia[df_side_dia["rubro"] == rub])'''

code = code.replace(old_side_cnt, new_side_cnt)

# Si el usuario hace clic en un rubro que tiene 0 promos en el día actual, cambiar automáticamente a "Todos los días"
code = code.replace(
    'st.session_state.rubro_sel = rub\n            st.rerun()',
    'st.session_state.rubro_sel = rub\n            if st.session_state.dia_sel != "Todos los días" and len(df_all[(df_all["rubro"] == rub) & (df_all["dias_semana"].str.contains(st.session_state.dia_sel, case=False, na=False))]) == 0:\n                st.session_state.dia_sel = "Todos los días"\n            st.rerun()'
)

# Limpiar filtros vuelve a "Todos los días"
code = code.replace(
    'st.session_state.dia_sel = dia_hoy_nombre',
    'st.session_state.dia_sel = "Todos los días"'
)

# 3. Forzar variables raíz CSS de Streamlit + BaseWeb (cajas de texto, checkboxes, radios y selectores)
css_fix_baseweb = """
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
</style>
"""

code = code.replace('</style>\n""", unsafe_allow_html=True)', css_fix_baseweb + '""", unsafe_allow_html=True)', 1)

with open("app_promos.py", "w") as f:
    f.write(code)

import py_compile
py_compile.compile("app_promos.py", doraise=True)
print("✅ Contadores dinámicos sincronizados y estilos BaseWeb aplicados sin errores.")
