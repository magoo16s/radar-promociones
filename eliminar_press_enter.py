import py_compile

with open("app_promos.py", "r", encoding="utf-8") as f:
    code = f.read()

# 1. Reforzar CSS global por si aparece en algún otro input
code = code.replace(
    'div[data-testid="InputInstructions"] {{\n        display: none !important;\n    }}',
    '[data-testid="InputInstructions"], .stApp [data-testid="InputInstructions"] {{\n        display: none !important;\n        visibility: hidden !important;\n        height: 0 !important;\n    }}'
)

# 2. Reemplazar st.form("form_chat_flotante") por st.text_input directo con on_change (cero cartel de form)
old_form_block = '''    with st.form("form_chat_flotante", clear_on_submit=True):
        c_inp, c_send = st.columns([4, 1.4])
        txt_user = c_inp.text_input("Consulta", placeholder="Ej: Tengo Macro, ¿dónde cargo nafta?", label_visibility="collapsed")
        enviado = c_send.form_submit_button("Enviar", use_container_width=True)

    consulta_final = pregunta_rapida or (txt_user.strip() if enviado and txt_user.strip() else None)
    if consulta_final:
        st.session_state.chat_historial.append({"role": "user", "content": consulta_final})
        rta = responder_consulta_promos(consulta_final, df_all, dia_hoy_nombre)
        st.session_state.chat_historial.append({"role": "assistant", "content": rta})
        st.rerun()'''

new_input_block = '''    def _enviar_desde_enter():
        val = st.session_state.get("input_chat_libre", "").strip()
        if val:
            st.session_state.pendiente_chat = val
            st.session_state.input_chat_libre = ""

    c_inp, c_send = st.columns([4, 1.4])
    txt_user = c_inp.text_input(
        "Consulta",
        placeholder="Ej: Tengo Macro, ¿dónde cargo nafta?",
        label_visibility="collapsed",
        key="input_chat_libre",
        on_change=_enviar_desde_enter
    )
    enviado = c_send.button("Enviar", use_container_width=True, key="btn_enviar_chat")

    consulta_final = (
        pregunta_rapida
        or st.session_state.pop("pendiente_chat", None)
        or (txt_user.strip() if enviado and txt_user.strip() else None)
    )
    if consulta_final:
        if "input_chat_libre" in st.session_state and not enviado:
            pass
        st.session_state.chat_historial.append({"role": "user", "content": consulta_final})
        rta = responder_consulta_promos(consulta_final, df_all, dia_hoy_nombre)
        st.session_state.chat_historial.append({"role": "assistant", "content": rta})
        if enviado:
            st.session_state.pop("input_chat_libre", None)
        st.rerun()'''

assert old_form_block in code, "No se encontró el bloque form_chat_flotante"
code = code.replace(old_form_block, new_input_block, 1)

with open("app_promos.py", "w", encoding="utf-8") as f:
    f.write(code)

py_compile.compile("app_promos.py", doraise=True)
print("✅ Formulario eliminado del chat: desaparece 'Press Enter to submit form' y funciona con Enter o botón.")
