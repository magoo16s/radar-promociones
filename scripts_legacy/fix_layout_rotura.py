with open("app_promos.py", "r", encoding="utf-8") as f:
    code = f.read()

# 1. Reemplazar el bloque CSS del chat flotante que secuestro el contenedor principal
inicio_chat_css = code.find("    /* Widget flotante chat abajo a la derecha")
fin_chat_css = code.find("</style>", inicio_chat_css)

css_chat_seguro = """    /* Widget flotante chat abajo a la derecha (sin afectar el layout principal) */
    div.element-container:has(#anchor-chat-fab) {
        display: none !important;
    }
    div.element-container:has(#anchor-chat-fab) + div.element-container:has(div[data-testid="stVerticalBlockBorderWrapper"]) {
        position: fixed !important;
        bottom: 68px !important;
        right: 20px !important;
        z-index: 999999 !important;
        width: 370px !important;
        max-width: calc(100vw - 40px) !important;
        background-color: {CHAT_BG} !important;
        border: 1.5px solid {ACCENT_MAIN} !important;
        border-radius: 12px !important;
        box-shadow: 0 14px 36px rgba(0, 0, 0, 0.30) !important;
    }
    div.element-container:has(#anchor-chat-fab) + div.element-container:has(div[data-testid="stVerticalBlockBorderWrapper"]) div[data-testid="stVerticalBlockBorderWrapper"] {
        background-color: {CHAT_BG} !important;
        border: none !important;
        padding: 12px !important;
    }
    div.element-container:has(#anchor-chat-fab) + div.element-container div[data-testid="stChatMessage"] {
        background-color: {CHAT_MSG_BG} !important;
        border: 1px solid {BORDER_CARD} !important;
        border-radius: 8px !important;
        padding: 8px 10px !important;
    }
    div.element-container:has(#anchor-chat-fab) + div.element-container:has(button),
    div.element-container:has(#anchor-chat-fab) + div.element-container + div.element-container:has(button) {
        position: fixed !important;
        bottom: 18px !important;
        right: 20px !important;
        z-index: 999999 !important;
        width: auto !important;
    }
    div.element-container:has(#anchor-chat-fab) + div.element-container:has(button) button,
    div.element-container:has(#anchor-chat-fab) + div.element-container + div.element-container:has(button) button {
        background-color: {ACCENT_MAIN} !important;
        color: #FFFFFF !important;
        border: 1px solid rgba(255, 255, 255, 0.25) !important;
        border-radius: 999px !important;
        padding: 9px 18px !important;
        font-weight: 600 !important;
        box-shadow: 0 6px 18px rgba(0, 0, 0, 0.25) !important;
    }
    div.element-container:has(#anchor-chat-fab) + div.element-container:has(button) button p,
    div.element-container:has(#anchor-chat-fab) + div.element-container + div.element-container:has(button) button p {
        color: #FFFFFF !important;
    }
"""

if inicio_chat_css != -1 and fin_chat_css != -1:
    code = code[:inicio_chat_css] + css_chat_seguro + code[fin_chat_css:]

# 2. En el bloque del chat, evitar usar st.container() extra para que los hermanos sean directos
old_chat_block = code[code.find("chat_box = st.container()"):]
nuevo_chat_block = '''st.markdown('<div id="anchor-chat-fab"></div>', unsafe_allow_html=True)

if st.session_state.chat_abierto:
    with st.container(border=True):
        st.markdown(f"""
        <div style="display:flex; align-items:center; gap:10px; padding-bottom:8px; margin-bottom:8px; border-bottom:1px solid {BORDER_CARD};">
            {svg_comic_bubble}
            <div>
                <div style="font-weight:800; font-size:0.96rem; color:{TEXT_PRIMARY};">Asistente de Promociones</div>
                <div style="font-size:0.74rem; color:{TEXT_SECONDARY};">Preguntame en palabras simples</div>
            </div>
        </div>
        """, unsafe_allow_html=True)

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

        mensajes_box = st.container(height=220)
        with mensajes_box:
            for msg in st.session_state.chat_historial:
                with st.chat_message(msg["role"], avatar="💬" if msg["role"] == "assistant" else "🧑"):
                    st.markdown(msg["content"])

        with st.form("form_chat_flotante", clear_on_submit=True):
            c_inp, c_send = st.columns([4, 1.4])
            txt_user = c_inp.text_input("Consulta", placeholder="Ej: Tengo Macro, ¿dónde cargo nafta?", label_visibility="collapsed")
            enviado = c_send.form_submit_button("Enviar", use_container_width=True)

        consulta_final = pregunta_rapida or (txt_user.strip() if enviado and txt_user.strip() else None)
        if consulta_final:
            st.session_state.chat_historial.append({"role": "user", "content": consulta_final})
            rta = responder_consulta_promos(consulta_final, df_all, dia_hoy_nombre)
            st.session_state.chat_historial.append({"role": "assistant", "content": rta})
            st.rerun()

etiqueta_fab = "✕ Cerrar chat" if st.session_state.chat_abierto else "💬 ¿Te ayudo?"
if st.button(etiqueta_fab, key="btn_toggle_chat_comic"):
    st.session_state.chat_abierto = not st.session_state.chat_abierto
    st.rerun()
'''

if "chat_box = st.container()" in code:
    code = code[:code.find("chat_box = st.container()")] + nuevo_chat_block

with open("app_promos.py", "w", encoding="utf-8") as f:
    f.write(code)

import py_compile
py_compile.compile("app_promos.py", doraise=True)
print("✅ Layout principal restaurado y chat flotante aislado.")
