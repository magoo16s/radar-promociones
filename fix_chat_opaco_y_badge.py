with open("app_promos.py", "r") as f:
    code = f.read()

# 1. Reemplazar el bloque CSS del chat flotante para darle fondo 100% opaco al contenedor interior
#    y ocultar por completo el badge "Manage app" / "Hosted with Streamlit"
old_css_start = code.find("/* Contenedor anclado fijo abajo a la derecha */")
old_css_end = code.find("</style>", old_css_start)

nuevo_css_chat = """/* Ocultar completamente el badge 'Manage app' y marca de agua inferior derecha */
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
"""

if old_css_start != -1 and old_css_end != -1:
    code = code[:old_css_start] + nuevo_css_chat + code[old_css_end:]

# 2. Integrar el encabezado opaco directamente DENTRO del contenedor con borde para que no queden dos cajas separadas
old_header_block = '''        st.markdown(f"""
        <div class="chat-comic-window">
            <div class="chat-comic-header">
                {svg_comic_bubble}
                <div>
                    <div>Asistente de Promociones</div>
                    <div style="font-size:0.74rem; font-weight:500; color:#94A3B8;">Preguntame en palabras simples</div>
                </div>
            </div>
        </div>
        """, unsafe_allow_html=True)

        # Panel interactivo dentro de un contenedor estilizado
        with st.container(border=True):'''

new_header_block = '''        # Panel interactivo dentro de un único contenedor 100% opaco
        with st.container(border=True):
            st.markdown(f"""
            <div class="chat-comic-header">
                {svg_comic_bubble}
                <div>
                    <div>Asistente de Promociones</div>
                    <div style="font-size:0.74rem; font-weight:500; color:#94A3B8;">Preguntame en palabras simples</div>
                </div>
            </div>
            """, unsafe_allow_html=True)'''

code = code.replace(old_header_block, new_header_block)

with open("app_promos.py", "w") as f:
    f.write(code)
print("✅ Ventana de chat 100% opaca y badge 'Manage app' ocultado.")
