with open("app_promos.py", "r") as f:
    code = f.read()

# Hacer el porcentaje/cuotas más grande y escaneable, y mejorar legibilidad general
code = code.replace(
    "font-size: 0.85rem;\n        padding: 4px 10px;",
    "font-size: 1.05rem;\n        padding: 6px 12px;\n        letter-spacing: 0.2px;"
)
code = code.replace(
    "font-size: 1.02rem;\n        font-weight: 800;",
    "font-size: 1.12rem;\n        font-weight: 800;"
)
code = code.replace(
    "font-size: 0.82rem;\n        color: {TEXT_SECONDARY};",
    "font-size: 0.90rem;\n        color: {TEXT_SECONDARY};"
)
code = code.replace(
    "font-size: 0.92rem;\n        font-weight: 700;",
    "font-size: 1.02rem;\n        font-weight: 800;"
)

with open("app_promos.py", "w") as f:
    f.write(code)

import py_compile
py_compile.compile("app_promos.py", doraise=True)
print("✅ Jerarquía tipográfica y legibilidad UX aplicadas.")
