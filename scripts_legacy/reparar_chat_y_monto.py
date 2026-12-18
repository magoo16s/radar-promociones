with open("app_promos.py", "r", encoding="utf-8") as f:
    code = f.read()

# 1. Asegurar que el input de monto entre completo y alineado dentro de su columna
old_num_css = """    div[data-testid="stNumberInput"] {{
        margin-bottom: 0px !important;
    }}"""

new_num_css = """    div[data-testid="stNumberInput"] {{
        margin-bottom: 0px !important;
        width: 100% !important;
        max-width: 100% !important;
        overflow: hidden !important;
    }}
    div[data-testid="stNumberInput"] > div {{
        width: 100% !important;
        max-width: 100% !important;
    }}"""

if old_num_css in code:
    code = code.replace(old_num_css, new_num_css, 1)

# 2. Reforzar CSS del widget flotante abajo a la derecha para que siempre sea visible
old_chat_css_start = code.find("    /* Widget flotante chat abajo a la derecha")
old_chat_css_end = code.find("</style>", old_chat_css_start)

nuevo_chat_css = """    /* Widget flotante chat abajo a la derecha (visible y opaco) */
    div[data-testid="stVerticalBlock"]:has(div#anchor-chat-fab) {{
        position: fixed !important;
        bottom: 18px !important;
        right: 18px !important;
        z-index: 999999 !important;
        width: 370px !important;
        max-width: calc(100vw - 36px) !important;
        background: transparent !important;
        pointer-events: none !important;
    }}
    div[data-testid="stVerticalBlock"]:has(div#anchor-chat-fab) > div {{
        pointer-events: auto !important;
    }}
    div[data-testid="stVerticalBlock"]:has(div#anchor-chat-fab) div[data-testid="stVerticalBlockBorderWrapper"] {{
        background-color: {CHAT_BG} !important;
        border: 1.5px solid {ACCENT_MAIN} !important;
        border-radius: 12px !important;
        padding: 12px !important;
        box-shadow: 0 14px 36px rgba(0, 0, 0, 0.30) !important;
        margin-bottom: 8px !important;
    }}
    div[data-testid="stVerticalBlock"]:has(div#anchor-chat-fab) div[data-testid="stChatMessage"] {{
        background-color: {CHAT_MSG_BG} !important;
        border: 1px solid {BORDER_CARD} !important;
        border-radius: 8px !important;
        padding: 8px 10px !important;
    }}
    div[data-testid="stVerticalBlock"]:has(div#anchor-chat-fab) div.stButton {{
        display: flex !important;
        justify-content: flex-end !important;
    }}
    div[data-testid="stVerticalBlock"]:has(div#anchor-chat-fab) div[data-testid="stVerticalBlockBorderWrapper"] div.stButton {{
        display: block !important;
        justify-content: stretch !important;
    }}
    div[data-testid="stVerticalBlock"]:has(div#anchor-chat-fab) > div:last-child button {{
        background-color: {ACCENT_MAIN} !important;
        color: #FFFFFF !important;
        border: 1px solid rgba(255, 255, 255, 0.25) !important;
        border-radius: 999px !important;
        padding: 9px 18px !important;
        font-weight: 600 !important;
        box-shadow: 0 6px 18px rgba(0, 0, 0, 0.25) !important;
    }}
    div[data-testid="stVerticalBlock"]:has(div#anchor-chat-fab) > div:last-child button p {{
        color: #FFFFFF !important;
    }}
"""

if old_chat_css_start != -1 and old_chat_css_end != -1:
    code = code[:old_chat_css_start] + nuevo_chat_css + code[old_chat_css_end:]

# 3. Asegurar que el bloque del chat tenga un marcador claro dentro del contenedor
if 'st.markdown(\'<div id="anchor-chat-fab"></div>\', unsafe_allow_html=True)' not in code:
    code = code.replace(
        "with chat_box:",
        'with chat_box:\n    st.markdown(\'<div id="anchor-chat-fab"></div>\', unsafe_allow_html=True)',
        1
    )

with open("app_promos.py", "w", encoding="utf-8") as f:
    f.write(code)

import py_compile
py_compile.compile("app_promos.py", doraise=True)
print("✅ app_promos.py reparado y compilado sin errores.")
