import py_compile

with open("app_promos.py", "r", encoding="utf-8") as f:
    code = f.read()

# Reemplazar el bloque CSS del popover completo por uno que cubra todos los selectores posibles de Streamlit
inicio = code.find("    /* Widget flotante chat abajo a la derecha")
fin = code.find("</style>", inicio)

css_infalible = """    /* Widget flotante chat abajo a la derecha (celeste garantizado) */
    div[data-testid="stPopover"],
    div:has(> button[data-testid="stPopoverButton"]) {{
        position: fixed !important;
        bottom: 62px !important;
        right: 22px !important;
        z-index: 999999 !important;
        width: auto !important;
    }}
    .stApp div[data-testid="stPopover"] button,
    .stApp button[data-testid="stPopoverButton"],
    .stApp button[data-testid="stPopoverButton"][kind="secondary"],
    .stApp div[data-testid="stPopover"] [role="button"] {{
        background: linear-gradient(135deg, #0284C7 0%, #0EA5E9 100%) !important;
        background-color: #0284C7 !important;
        color: #FFFFFF !important;
        border: 1.5px solid #BAE6FD !important;
        border-radius: 999px !important;
        padding: 10px 22px !important;
        font-weight: 700 !important;
        font-size: 0.93rem !important;
        box-shadow: 0 8px 24px rgba(2, 132, 199, 0.42) !important;
        transition: transform 0.16s ease, box-shadow 0.16s ease !important;
    }}
    .stApp div[data-testid="stPopover"] button:hover,
    .stApp button[data-testid="stPopoverButton"]:hover {{
        background: linear-gradient(135deg, #0369A1 0%, #0284C7 100%) !important;
        background-color: #0369A1 !important;
        transform: translateY(-2px) !important;
        box-shadow: 0 12px 28px rgba(2, 132, 199, 0.52) !important;
    }}
    .stApp div[data-testid="stPopover"] button p,
    .stApp div[data-testid="stPopover"] button span,
    .stApp div[data-testid="stPopover"] button div,
    .stApp button[data-testid="stPopoverButton"] p,
    .stApp button[data-testid="stPopoverButton"] span,
    .stApp button[data-testid="stPopoverButton"] div,
    .stApp button[data-testid="stPopoverButton"] svg {{
        background: transparent !important;
        background-color: transparent !important;
        color: #FFFFFF !important;
        fill: #FFFFFF !important;
    }}
    div[data-testid="stPopoverBody"] {{
        background-color: {CHAT_BG} !important;
        border: 1.5px solid #0284C7 !important;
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

if inicio != -1 and fin != -1:
    code = code[:inicio] + css_infalible + code[fin:]
    with open("app_promos.py", "w", encoding="utf-8") as f:
        f.write(code)
    py_compile.compile("app_promos.py", doraise=True)
    print("✅ Selectores stPopoverButton y descendientes actualizados.")
else:
    print("⚠️ No se encontró el bloque CSS del popover.")
