import re

with open("app_promos.py", "r", encoding="utf-8") as f:
    code = f.read()

# 1. Asegurar estado inicial de sidebar_abierta = True
if '"sidebar_abierta"' not in code:
    code = code.replace(
        'if "tema_ui" not in st.session_state:',
        'if "sidebar_abierta" not in st.session_state:\n    st.session_state.sidebar_abierta = True\n\nif "tema_ui" not in st.session_state:',
        1
    )

# 2. Forzar CSS de sidebar visible/oculta controlada por boton + alineacion exacta del monto + subir chat sobre Manage app
css_patch = """
    /* Sidebar controlada 100% por nuestro boton Filtros */
    section[data-testid="stSidebar"] {{
        display: {"flex" if st.session_state.sidebar_abierta else "none"} !important;
        width: {"310px" if st.session_state.sidebar_abierta else "0px"} !important;
        min-width: {"310px" if st.session_state.sidebar_abierta else "0px"} !important;
        max-width: {"310px" if st.session_state.sidebar_abierta else "0px"} !important;
        background-color: {BG_SIDEBAR} !important;
        border-right: 1px solid {BORDER_CARD} !important;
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
"""

code = code.replace('</style>\n""", unsafe_allow_html=True)', css_patch + '""", unsafe_allow_html=True)', 1)

# 3. Reemplazar la fila superior completa para garantizar el boton '☰ Filtros' a la izquierda y el monto alineado al ras
inicio_top = code.find("# ==============================================================================\n# 1. BARRA SUPERIOR")
fin_top = code.find("# ==============================================================================\n# 2. BARRA LATERAL")

nueva_barra_superior = '''# ==============================================================================
# 1. BARRA SUPERIOR + BOTÓN FILTROS + BUSCADOR + MONTO ALINEADO + CLARO/OSCURO
# ==============================================================================
top_btn, top_c1, top_c2, top_c3, top_c4 = st.columns([1.05, 3.35, 2.35, 1.95, 1.30], vertical_alignment="center")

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
            <div class="macro-topbar-title" style="font-size: 1.18rem;">💳 Radar Central de Beneficios</div>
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

'''

if inicio_top != -1 and fin_top != -1:
    code = code[:inicio_top] + nueva_barra_superior + code[fin_top:]

with open("app_promos.py", "w", encoding="utf-8") as f:
    f.write(code)

import py_compile
py_compile.compile("app_promos.py", doraise=True)
print("✅ Botón ☰ Filtros, alineación de monto y altura del chat corregidos.")
