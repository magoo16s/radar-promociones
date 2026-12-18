with open("app_promos.py", "r", encoding="utf-8") as f:
    code = f.read()

# 1. Eliminar reglas CSS sobre section[data-testid="stSidebar"] que bloqueaban el layout
code = code.replace(
    '    /* Sidebar controlada 100% por nuestro boton Filtros */\n    section[data-testid="stSidebar"] {{\n        display: {"flex" if st.session_state.sidebar_abierta else "none"} !important;\n        width: {"310px" if st.session_state.sidebar_abierta else "0px"} !important;\n        min-width: {"310px" if st.session_state.sidebar_abierta else "0px"} !important;\n        max-width: {"310px" if st.session_state.sidebar_abierta else "0px"} !important;\n        background-color: {BG_SIDEBAR} !important;\n        border-right: 1px solid {BORDER_CARD} !important;\n    }}',
    ''
)

# 2. Ajustar proporciones de la barra superior para que el titulo entre en 1 sola linea
code = code.replace(
    'top_btn, top_c1, top_c2, top_c3, top_c4 = st.columns([1.05, 3.35, 2.35, 1.95, 1.30], vertical_alignment="center")',
    'top_btn, top_c1, top_c2, top_c3, top_c4 = st.columns([0.95, 3.75, 2.25, 1.80, 1.25], vertical_alignment="center")'
)
code = code.replace(
    '<div class="macro-topbar-title" style="font-size: 1.18rem;">💳 Radar Central de Beneficios</div>',
    '<div class="macro-topbar-title" style="font-size: 1.12rem; white-space: nowrap;">💳 Radar Central de Beneficios</div>'
)

# 3. Reemplazar 'with st.sidebar:' por una columna vertical izquierda real dentro del layout principal
#    que se muestra/oculta al 100% con el boton Filtros
inicio_side = code.find("# ==============================================================================\n# 2. BARRA LATERAL REORDENADA CON LÓGICA MENTAL APB")
fin_grilla = code.find("# ==============================================================================\n# 6. PANEL DE ADMINISTRACIÓN OCULTO")

if inicio_side != -1 and fin_grilla != -1:
    bloque_medio = code[inicio_side:fin_grilla]

    # Separar definicion de iconos/rubros de la columna de filtros y el contenido principal
    idx_with_sidebar = bloque_medio.find("with st.sidebar:")
    idx_sec3 = bloque_medio.find("# ==============================================================================\n# 3. FILA DE ACCESOS RÁPIDOS")

    parte_previa = bloque_medio[:idx_with_sidebar]
    cuerpo_filtros = bloque_medio[idx_with_sidebar:idx_sec3]
    cuerpo_principal = bloque_medio[idx_sec3:]

    # Convertir 'with st.sidebar:' en 'with col_filtros:' dentro de un contenedor estilizado
    cuerpo_filtros = cuerpo_filtros.replace(
        "with st.sidebar:",
        'if st.session_state.sidebar_abierta:\n    col_filtros, col_main = st.columns([1.15, 3.85], gap="large")\nelse:\n    col_filtros = None\n    col_main = st.container()\n\nif col_filtros is not None:\n    with col_filtros:\n        with st.container(border=True):'
    )

    # Indentar 4 espacios extra el contenido interno del antiguo sidebar para que quede dentro de 'with st.container(border=True):'
    lineas_f = cuerpo_filtros.split("\n")
    lineas_f_nuevas = []
    dentro_bloque = False
    for ln in lineas_f:
        if "with st.container(border=True):" in ln:
            lineas_f_nuevas.append(ln)
            dentro_bloque = True
        elif dentro_bloque:
            if ln.strip() == "":
                lineas_f_nuevas.append("")
            else:
                lineas_f_nuevas.append("    " + ln)
        else:
            lineas_f_nuevas.append(ln)
    cuerpo_filtros = "\n".join(lineas_f_nuevas)

    # Indentar todo el cuerpo principal dentro de 'with col_main:'
    lineas_p = cuerpo_principal.split("\n")
    lineas_p_nuevas = ["with col_main:"]
    for ln in lineas_p:
        if ln.strip() == "":
            lineas_p_nuevas.append("")
        else:
            lineas_p_nuevas.append("    " + ln)
    cuerpo_principal_ind = "\n".join(lineas_p_nuevas) + "\n\n"

    code = code[:inicio_side] + parte_previa + cuerpo_filtros + "\n" + cuerpo_principal_ind + code[fin_grilla:]

with open("app_promos.py", "w", encoding="utf-8") as f:
    f.write(code)

import py_compile
py_compile.compile("app_promos.py", doraise=True)
print("✅ Columna vertical izquierda real implementada y compilada sin errores.")
