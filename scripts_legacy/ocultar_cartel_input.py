import py_compile

with open("app_promos.py", "r", encoding="utf-8") as f:
    code = f.read()

regla_global_sin_leyenda = """    /* Ocultar por completo 'Press Enter to apply' en cualquier input o popover */
    [data-testid="InputInstructions"],
    div[data-testid="InputInstructions"],
    body [data-testid="InputInstructions"],
    div[data-testid="stTextInput"] [data-testid="InputInstructions"] {{
        display: none !important;
        visibility: hidden !important;
        opacity: 0 !important;
        height: 0 !important;
        max-height: 0 !important;
        margin: 0 !important;
        padding: 0 !important;
        overflow: hidden !important;
        font-size: 0 !important;
    }}
"""

if "body [data-testid=\"InputInstructions\"]" not in code:
    code = code.replace("</style>", regla_global_sin_leyenda + "</style>", 1)

with open("app_promos.py", "w", encoding="utf-8") as f:
    f.write(code)

py_compile.compile("app_promos.py", doraise=True)
print("✅ Cartel 'Press Enter to apply' ocultado por completo.")
