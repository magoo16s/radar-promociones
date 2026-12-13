import py_compile

with open("app_promos.py", "r", encoding="utf-8") as f:
    code = f.read()

old_btn_css = """    div[data-testid="stPopover"] > button {{
        background-color: {ACCENT_MAIN} !important;
        color: #FFFFFF !important;
        border: 1.5px solid rgba(255, 255, 255, 0.30) !important;
        border-radius: 999px !important;
        padding: 10px 20px !important;
        font-weight: 700 !important;
        font-size: 0.92rem !important;
        box-shadow: 0 8px 24px rgba(15, 44, 89, 0.35) !important;
    }}"""

new_btn_css = """    div[data-testid="stPopover"] > button {{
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

if old_btn_css in code:
    code = code.replace(old_btn_css, new_btn_css, 1)

# También darle un acento celeste al trazo de la burbuja SVG del encabezado del chat
code = code.replace('stroke="#0F2C59"', 'stroke="#0284C7"')
code = code.replace('fill="#0F2C59"', 'fill="#0284C7"')

with open("app_promos.py", "w", encoding="utf-8") as f:
    f.write(code)

py_compile.compile("app_promos.py", doraise=True)
print("✅ Color celeste editorial aplicado al botón '💬 ¿Te ayudo?'.")
