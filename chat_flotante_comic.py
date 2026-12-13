with open("app_promos.py", "r") as f:
    code = f.read()

# 1. Quitar el expander superior anterior si existe
inicio_old = code.find("# --- ASISTENTE CONVERSACIONAL ACCESIBLE (PARA CONSULTAS EN LENGUAJE NATURAL) ---")
fin_old = code.find("# --- BARRA HORIZONTAL DE MENÚS Y FILTROS EN CASCADA (ESTILO E-COMMERCE) ---")

if inicio_old != -1 and fin_old != -1:
    code = code[:inicio_old] + code[fin_old:]

# 2. Agregar al final de app_promos.py el botón flotante fijo abajo a la derecha con SVG de globo de cómic
if "WIDGET FLOTANTE ABAJO A LA DERECHA (GLOBO DE CÓMIC)" not in code:
    widget_flotante = '''

# ==============================================================================
# WIDGET FLOTANTE ABAJO A LA DERECHA (GLOBO DE CÓMIC)
# ==============================================================================
if "chat_abierto" not in st.session_state:
    st.session_state.chat_abierto = False

if "chat_historial" not in st.session_state:
    st.session_state.chat_historial = [
        {
            "role": "assistant",
            "content": f"¡Hola! Hoy es **{dia_hoy_nombre}**. Contame qué banco o billetera tenés y qué querés comprar, o tocá una opción rápida 👇"
        }
    ]

# SVG de globo de diálogo estilo historieta / cómic (con colita curva y puntos suspensivos)
svg_comic_bubble = """
<svg width="30" height="30" viewBox="0 0 64 64" fill="none" xmlns="http://www.w3.org/2000/svg">
  <path d="M32 6C16.536 6 4 16.297 4 29C4 35.612 7.392 41.57 12.838 45.774L8.5 57.5L21.65 51.026C24.918 51.662 28.4 52 32 52C47.464 52 60 41.703 60 29C60 16.297 47.464 6 32 6Z"
        fill="#FFFFFF" stroke="#0F172A" stroke-width="4" stroke-linejoin="round"/>
  <circle cx="21" cy="29" r="3.5" fill="#0F172A"/>
  <circle cx="32" cy="29" r="3.5" fill="#0F172A"/>
  <circle cx="43" cy="29" r="3.5" fill="#0F172A"/>
</svg>
"""

st.markdown("""
<style>
    /* Contenedor anclado fijo abajo a la derecha */
    div[data-testid="stVerticalBlock"]:has(> div.element-container div#anchor-chat-fab) {
        position: fixed !important;
        bottom: 22px !important;
        right: 22px !important;
        z-index: 99999 !important;
        width: auto !important;
        max-width: 400px !important;
        background: transparent !important;
    }

    /* Botón disparador estilo globo de cómic */
    div[data-testid="stVerticalBlock"]:has(> div.element-container div#anchor-chat-fab) div.stButton > button {
        background: linear-gradient(135deg, #0284C7 0%, #2563EB 100%) !important;
        color: #FFFFFF !important;
        border: 2.5px solid #E0F2FE !important;
        border-radius: 999px !important;
        padding: 10px 18px !important;
        font-weight: 800 !important;
        font-size: 0.95rem !important;
        box-shadow: 0 10px 28px rgba(2, 132, 199, 0.55), 0 4px 10px rgba(0, 0, 0, 0.45) !important;
        transition: transform 0.18s ease, box-shadow 0.18s ease !important;
        float: right !important;
    }
    div[data-testid="stVerticalBlock"]:has(> div.element-container div#anchor-chat-fab) div.stButton > button:hover {
        transform: scale(1.05) translateY(-2px) !important;
        box-shadow: 0 14px 32px rgba(56, 189, 248, 0.7) !important;
    }

    /* Ventana emergente del chat cuando está abierta */
    .chat-comic-window {
        background: #0B1324;
        border: 2px solid #38BDF8;
        border-radius: 18px;
        padding: 14px;
        margin-bottom: 12px;
        width: 375px;
        max-width: 90vw;
        box-shadow: 0 20px 50px rgba(0, 0, 0, 0.8);
    }
    .chat-comic-header {
        display: flex;
        align-items: center;
        gap: 10px;
        padding-bottom: 10px;
        margin-bottom: 10px;
        border-bottom: 1px solid rgba(56, 189, 248, 0.25);
        color: #F8FAFC;
        font-weight: 800;
        font-size: 0.98rem;
    }
</style>
""", unsafe_allow_html=True)

chat_box = st.container()
with chat_box:
    st.markdown('<div id="anchor-chat-fab"></div>', unsafe_allow_html=True)

    if st.session_state.chat_abierto:
        st.markdown(f"""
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
        with st.container(border=True):
            # Botones rápidos de 1 clic
            r1c1, r1c2 = st.columns(2)
            pregunta_rapida = None
            if r1c1.button("👴 Jubilados hoy", use_container_width=True, key="fab_jub"):
                pregunta_rapida = f"¿Qué descuentos hay hoy {dia_hoy_nombre} para jubilados y pensionados?"
            if r1c2.button("🛒 Súper hoy", use_container_width=True, key="fab_sup"):
                pregunta_rapida = f"¿Qué descuentos en supermercados hay hoy {dia_hoy_nombre}?"

            r2c1, r2c2 = st.columns(2)
            if r2c1.button("⛽ Combustibles", use_container_width=True, key="fab_naf"):
                pregunta_rapida = "¿Qué descuentos hay en combustibles YPF, Shell o Axion?"
            if r2c2.button("📺 Electro cuotas", use_container_width=True, key="fab_ele"):
                pregunta_rapida = "¿Qué bancos dan cuotas sin interés en Frávega, Cetrogar o electro?"

            # Historial con altura fija scrolleable
            mensajes_box = st.container(height=230)
            with mensajes_box:
                for msg in st.session_state.chat_historial:
                    with st.chat_message(msg["role"], avatar="💬" if msg["role"] == "assistant" else "🧑"):
                        st.markdown(msg["content"])

            # Formulario de envío limpio dentro de la ventana flotante
            with st.form("form_chat_flotante", clear_on_submit=True):
                c_inp, c_send = st.columns([4, 1.3])
                txt_user = c_inp.text_input("Consulta", placeholder="Ej: Tengo Macro, ¿dónde cargo nafta?", label_visibility="collapsed")
                enviado = c_send.form_submit_button("Enviar", use_container_width=True)

            consulta_final = pregunta_rapida or (txt_user.strip() if enviado and txt_user.strip() else None)
            if consulta_final:
                st.session_state.chat_historial.append({"role": "user", "content": consulta_final})
                rta = responder_consulta_promos(consulta_final, df_all, dia_hoy_nombre)
                st.session_state.chat_historial.append({"role": "assistant", "content": rta})
                st.rerun()

    # Botón flotante inferior derecho con ícono de globo de diálogo de cómic
    etiqueta_fab = "✕ Cerrar chat" if st.session_state.chat_abierto else "💬 ¿Te ayudo?"
    if st.button(etiqueta_fab, key="btn_toggle_chat_comic"):
        st.session_state.chat_abierto = not st.session_state.chat_abierto
        st.rerun()
'''
    code = code + widget_flotante

with open("app_promos.py", "w") as f:
    f.write(code)
print("✅ Botón flotante abajo a la derecha con globo de cómic configurado.")
