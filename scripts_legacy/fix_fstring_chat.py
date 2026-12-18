with open("app_promos.py", "r", encoding="utf-8") as f:
    code = f.read()

inicio = code.find("    /* Widget flotante chat abajo a la derecha (sin afectar el layout principal) */")
fin = code.find("</style>", inicio)

css_chat_doble_llave = """    /* Widget flotante chat abajo a la derecha (sin afectar el layout principal) */
    div.element-container:has(#anchor-chat-fab) {{
        display: none !important;
    }}
    div.element-container:has(#anchor-chat-fab) + div.element-container:has(div[data-testid="stVerticalBlockBorderWrapper"]) {{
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
    }}
    div.element-container:has(#anchor-chat-fab) + div.element-container:has(div[data-testid="stVerticalBlockBorderWrapper"]) div[data-testid="stVerticalBlockBorderWrapper"] {{
        background-color: {CHAT_BG} !important;
        border: none !important;
        padding: 12px !important;
    }}
    div.element-container:has(#anchor-chat-fab) + div.element-container div[data-testid="stChatMessage"] {{
        background-color: {CHAT_MSG_BG} !important;
        border: 1px solid {BORDER_CARD} !important;
        border-radius: 8px !important;
        padding: 8px 10px !important;
    }}
    div.element-container:has(#anchor-chat-fab) + div.element-container:has(button),
    div.element-container:has(#anchor-chat-fab) + div.element-container + div.element-container:has(button) {{
        position: fixed !important;
        bottom: 18px !important;
        right: 20px !important;
        z-index: 999999 !important;
        width: auto !important;
    }}
    div.element-container:has(#anchor-chat-fab) + div.element-container:has(button) button,
    div.element-container:has(#anchor-chat-fab) + div.element-container + div.element-container:has(button) button {{
        background-color: {ACCENT_MAIN} !important;
        color: #FFFFFF !important;
        border: 1px solid rgba(255, 255, 255, 0.25) !important;
        border-radius: 999px !important;
        padding: 9px 18px !important;
        font-weight: 600 !important;
        box-shadow: 0 6px 18px rgba(0, 0, 0, 0.25) !important;
    }}
    div.element-container:has(#anchor-chat-fab) + div.element-container:has(button) button p,
    div.element-container:has(#anchor-chat-fab) + div.element-container + div.element-container:has(button) button p {{
        color: #FFFFFF !important;
    }}
"""

if inicio != -1 and fin != -1:
    code = code[:inicio] + css_chat_doble_llave + code[fin:]
    with open("app_promos.py", "w", encoding="utf-8") as f:
        f.write(code)
    import py_compile
    py_compile.compile("app_promos.py", doraise=True)
    print("✅ Sintaxis corregida y compilación verificada.")
else:
    print("⚠️ No se encontró el bloque CSS del chat.")
