import py_compile

with open("app_promos.py", "r", encoding="utf-8") as f:
    code = f.read()

old_block = """    div[data-testid="stPopover"] > button {{
        background: linear-gradient(135deg, #0284C7 0%, #0EA5E9 100%) !important;
        color: #FFFFFF !important;
        border: 1.5px solid #BAE6FD !important;
        border-radius: 999px !important;
        padding: 10px 22px !important;
        font-weight: 700 !important;
        font-size: 0.93rem !important;
        box-shadow: 0 8px 24px rgba(2, 132, 199, 0.38) !important;
        transition: transform 0.16s ease, box-shadow 0.16s ease !important;
    }}
    div[data-testid="stPopover"] > button:hover {{
        background: linear-gradient(135deg, #0369A1 0%, #0284C7 100%) !important;
        transform: translateY(-2px) !important;
        box-shadow: 0 12px 28px rgba(2, 132, 199, 0.48) !important;
    }}"""

new_block = """    .stApp div[data-testid="stPopover"] > button,
    .stApp div[data-testid="stPopover"] > button[kind="secondary"],
    .stApp div[data-testid="stPopover"] button[data-testid="baseButton-secondary"] {{
        background-color: #0284C7 !important;
        background-image: linear-gradient(135deg, #0284C7 0%, #0EA5E9 100%) !important;
        color: #FFFFFF !important;
        border: 1.5px solid #BAE6FD !important;
        border-radius: 999px !important;
        padding: 10px 22px !important;
        font-weight: 700 !important;
        font-size: 0.93rem !important;
        box-shadow: 0 8px 24px rgba(2, 132, 199, 0.40) !important;
        transition: transform 0.16s ease, box-shadow 0.16s ease !important;
    }}
    .stApp div[data-testid="stPopover"] > button:hover,
    .stApp div[data-testid="stPopover"] > button[kind="secondary"]:hover {{
        background-color: #0369A1 !important;
        background-image: linear-gradient(135deg, #0369A1 0%, #0284C7 100%) !important;
        transform: translateY(-2px) !important;
        box-shadow: 0 12px 28px rgba(2, 132, 199, 0.50) !important;
    }}
    .stApp div[data-testid="stPopover"] > button * {{
        color: #FFFFFF !important;
        fill: #FFFFFF !important;
    }}"""

if old_block in code:
    code = code.replace(old_block, new_block, 1)
    with open("app_promos.py", "w", encoding="utf-8") as f:
        f.write(code)
    py_compile.compile("app_promos.py", doraise=True)
    print("✅ Especificidad celeste aplicada.")
else:
    print("⚠️ No se encontró el bloque anterior, revisemos el selector.")
