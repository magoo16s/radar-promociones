import py_compile

with open("app_promos.py", "r", encoding="utf-8") as f:
    code = f.read()

# 1. Asegurar CSS limpio para st.popover (data-testid="stPopover") flotante abajo a la derecha
inicio_pop_css = code.find("    /* Widget flotante chat abajo a la derecha")
fin_pop_css = code.find("</style>", inicio_pop_css)

css_popover_infalible = """    /* Widget flotante chat abajo a la derecha (data-testid oficial de Streamlit) */
    div[data-testid="stPopover"] {{
        position: fixed !important;
        bottom: 62px !important;
        right: 22px !important;
        z-index: 999999 !important;
        width: auto !important;
    }}
    div[data-testid="stPopover"] > button {{
        background-color: {ACCENT_MAIN} !important;
        color: #FFFFFF !important;
        border: 1.5px solid rgba(255, 255, 255, 0.30) !important;
        border-radius: 999px !important;
        padding: 10px 20px !important;
        font-weight: 700 !important;
        font-size: 0.92rem !important;
        box-shadow: 0 8px 24px rgba(15, 44, 89, 0.35) !important;
    }}
    div[data-testid="stPopover"] > button p,
    div[data-testid="stPopover"] > button span,
    div[data-testid="stPopover"] > button svg {{
        color: #FFFFFF !important;
        fill: #FFFFFF !important;
    }}
    div[data-testid="stPopoverBody"] {{
        background-color: {CHAT_BG} !important;
        border: 1.5px solid {ACCENT_MAIN} !important;
        border-radius: 14px !important;
        width: 380px !important;
        max-width: calc(100vw - 36px) !important;
        box-shadow: 0 18px 42px rgba(0, 0, 0, 0.30) !important;
    }}
    div[data-testid="stPopoverBody"] div[data-testid="stChatMessage"] {{
        background-color: {CHAT_MSG_BG} !important;
        border: 1px solid {BORDER_CARD} !important;
        border-radius: 10px !important;
        padding: 8px 10px !important;
    }}
"""

if inicio_pop_css != -1 and fin_pop_css != -1:
    code = code[:inicio_pop_css] + css_popover_infalible + code[fin_pop_css:]

# 2. Verificar si existe el bloque del chat al final; si falta o quedó viejo, reconstruirlo completo al pie
bloque_chat_completo = '''
# ==============================================================================
# 7. ASISTENTE INTERACTIVO EN LENGUAJE NATURAL (FLOTANTE SIEMPRE VISIBLE)
# ==============================================================================
if "chat_historial" not in st.session_state:
    st.session_state.chat_historial = [
        {
            "role": "assistant",
            "content": "¡Hola! Soy tu asistente de **Paseo de Beneficios**. Preguntame en lenguaje natural, por ejemplo: *'¿Qué conviene hoy en súper con Macro?'*, *'¿Qué promos son acumulables con MODO?'* o *'Descuentos en CABA'*."
        }
    ]

svg_comic_bubble = """
<svg width="26" height="26" viewBox="0 0 64 64" fill="none" xmlns="http://www.w3.org/2000/svg">
  <path d="M32 6C16.536 6 4 16.297 4 29C4 35.612 7.392 41.57 12.838 45.774L8.5 57.5L21.65 51.026C24.918 51.662 28.4 52 32 52C47.464 52 60 41.703 60 29C60 16.297 47.464 6 32 6Z"
        fill="#FFFFFF" stroke="#0F2C59" stroke-width="4" stroke-linejoin="round"/>
  <circle cx="21" cy="29" r="3.5" fill="#0F2C59"/>
  <circle cx="32" cy="29" r="3.5" fill="#0F2C59"/>
  <circle cx="43" cy="29" r="3.5" fill="#0F2C59"/>
</svg>
"""

with st.popover("💬 ¿Te ayudo?", use_container_width=False):
    st.markdown(f"""
    <div style="display:flex; align-items:center; gap:10px; padding-bottom:8px; margin-bottom:8px; border-bottom:1px solid {BORDER_CARD};">
        {svg_comic_bubble}
        <div>
            <div style="font-weight:700; font-size:0.95rem; color:{TEXT_PRIMARY};">Asistente · Paseo de Beneficios</div>
            <div style="font-size:0.74rem; color:{TEXT_SECONDARY};">Consultá en palabras simples</div>
        </div>
    </div>
    """, unsafe_allow_html=True)

    r1c1, r1c2 = st.columns(2)
    pregunta_rapida = None
    if r1c1.button("Jubilados hoy", use_container_width=True, key="fab_jub"):
        pregunta_rapida = f"¿Qué descuentos hay hoy {dia_hoy_nombre} para jubilados y pensionados?"
    if r1c2.button("Súper hoy", use_container_width=True, key="fab_sup"):
        pregunta_rapida = f"¿Qué descuentos en supermercados hay hoy {dia_hoy_nombre}?"

    r2c1, r2c2 = st.columns(2)
    if r2c1.button("Acumulables (rulo)", use_container_width=True, key="fab_acum"):
        pregunta_rapida = "¿Qué promociones son acumulables con MODO o apps del comercio?"
    if r2c2.button("Combustibles", use_container_width=True, key="fab_naf"):
        pregunta_rapida = "¿Qué descuentos hay en combustibles YPF, Shell o Axion?"

    mensajes_box = st.container(height=215)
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
'''

# Reemplazar cualquier resto previo de sección 7 o agregarlo al final
idx_sec7 = code.find("# ==============================================================================\n# 7.")
if idx_sec7 != -1:
    code = code[:idx_sec7] + bloque_chat_completo.lstrip()
else:
    code = code.rstrip() + "\n\n" + bloque_chat_completo

with open("app_promos.py", "w", encoding="utf-8") as f:
    f.write(code)

py_compile.compile("app_promos.py", doraise=True)
print("✅ Chatbot flotante '💬 ¿Te ayudo?' restaurado con selector oficial stPopover y compilado sin errores.")
