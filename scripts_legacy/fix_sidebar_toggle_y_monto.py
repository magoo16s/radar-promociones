with open("app_promos.py", "r") as f:
    code = f.read()

# 1. Reemplazar el estilo de section[data-testid="stSidebar"] para abrir/cerrar suave y confiablemente
old_side_css = '''    /* Visibilidad controlada de la columna lateral de filtros */
    section[data-testid="stSidebar"] {{
        display: {sidebar_display} !important;
        background-color: {BG_SIDEBAR} !important;
        border-right: 1px solid {BORDER_CARD} !important;
    }}'''

if st.session_state.sidebar_abierta:
    new_side_css = f'''    section[data-testid="stSidebar"] {{
        display: flex !important;
        width: 310px !important;
        min-width: 310px !important;
        max-width: 310px !important;
        opacity: 1 !important;
        overflow: visible !important;
        background-color: {BG_SIDEBAR} !important;
        border-right: 1px solid {BORDER_CARD} !important;
        transition: all 0.18s ease !important;
    }}'''
else:
    new_side_css = f'''    section[data-testid="stSidebar"] {{
        display: flex !important;
        width: 0px !important;
        min-width: 0px !important;
        max-width: 0px !important;
        padding: 0px !important;
        margin: 0px !important;
        opacity: 0 !important;
        overflow: hidden !important;
        border: none !important;
        pointer-events: none !important;
        transition: all 0.18s ease !important;
    }}'''

# Hacemos que el CSS se evalúe dinámicamente en cada render según st.session_state.sidebar_abierta
inicio_sb = code.find("sidebar_display = ")
fin_sb = code.find('st.markdown(f"""\n<style>')

if inicio_sb != -1 and fin_sb != -1:
    dinamico_sb = '''if st.session_state.sidebar_abierta:
    SIDEBAR_CSS = f"""
        display: flex !important;
        width: 310px !important;
        min-width: 310px !important;
        max-width: 310px !important;
        opacity: 1 !important;
        overflow-y: auto !important;
        background-color: {BG_SIDEBAR} !important;
        border-right: 1px solid {BORDER_CARD} !important;
    """
else:
    SIDEBAR_CSS = """
        display: none !important;
        width: 0px !important;
        min-width: 0px !important;
        max-width: 0px !important;
        padding: 0px !important;
        opacity: 0 !important;
        overflow: hidden !important;
        pointer-events: none !important;
    """

'''
    code = code[:inicio_sb] + dinamico_sb + code[fin_sb:]
    code = code.replace(
        '''    section[data-testid="stSidebar"] {{
        display: {sidebar_display} !important;
        background-color: {BG_SIDEBAR} !important;
        border-right: 1px solid {BORDER_CARD} !important;
    }}''',
        '''    section[data-testid="stSidebar"] {{
        {SIDEBAR_CSS}
    }}'''
    )

# 2. Alinear perfectamente el input de gasto con el buscador (misma altura, sin etiqueta que empuje hacia abajo)
old_monto_block = '''with top_c3:
    monto_input = st.number_input(
        "💰 ¿Cuánto vas a gastar? ($)",
        min_value=0,
        max_value=10000000,
        step=5000,
        value=st.session_state.monto_gasto,
        help="Opcional: ingresá el monto de tu compra (ej. 50000) para calcular cuánto te devuelven en pesos en cada tarjeta."
    )
    st.session_state.monto_gasto = monto_input'''

new_monto_block = '''with top_c3:
    monto_input = st.number_input(
        "¿Cuánto vas a gastar? ($)",
        min_value=0,
        max_value=10000000,
        step=5000,
        value=st.session_state.monto_gasto,
        label_visibility="collapsed",
        placeholder="$ Gasto estimado (ej: 50000)",
        help="Ingresá cuánto vas a gastar para calcular cuánto te devuelven en pesos."
    )
    st.session_state.monto_gasto = monto_input'''

code = code.replace(old_monto_block, new_monto_block)

# Asegurar altura idéntica en buscador, gasto y selector de tema
old_h_css = '''    div[data-testid="stNumberInput"] label {{
        margin-bottom: 3px !important;
        font-size: 0.78rem !important;
        font-weight: 600 !important;
        color: {TEXT_SECONDARY} !important;
    }}'''

new_h_css = '''    div[data-testid="stNumberInput"] label {{
        display: none !important;
    }}
    div[data-testid="stRadio"] {{
        margin-bottom: 0px !important;
        padding-top: 4px !important;
    }}'''

code = code.replace(old_h_css, new_h_css)

with open("app_promos.py", "w") as f:
    f.write(code)

import py_compile
py_compile.compile("app_promos.py", doraise=True)
print("✅ Toggle de menú lateral y alineación de '¿Cuánto vas a gastar?' corregidos.")
