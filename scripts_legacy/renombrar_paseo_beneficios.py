with open("app_promos.py", "r", encoding="utf-8") as f:
    code = f.read()

# 1. Título de la pestaña del navegador
code = code.replace(
    'page_title="Radar Central de Beneficios & Descuentos",',
    'page_title="Paseo de Beneficios · Para vos y tu bolsillo",'
)

# 2. Cabecera principal
code = code.replace(
    '<div class="macro-topbar-title">Radar Central de Beneficios</div>\n            <div class="macro-topbar-sub">Buen {dia_hoy_nombre.lower()} · Elegí dónde te conviene pagar hoy</div>',
    '<div class="macro-topbar-title">Paseo de Beneficios</div>\n            <div class="macro-topbar-sub">Para vos y tu bolsillo · Buen {dia_hoy_nombre.lower()}, elegí dónde ahorrar hoy</div>'
)

# 3. Referencia interna en el prompt del asistente
code = code.replace(
    "del 'Radar Central de Beneficios y Descuentos' de Argentina",
    "de 'Paseo de Beneficios' de Argentina"
)

# 4. Panel admin oculto (si existe)
code = code.replace(
    "🔐 Administración del Radar",
    "Administración · Paseo de Beneficios"
)

with open("app_promos.py", "w", encoding="utf-8") as f:
    f.write(code)

import py_compile
py_compile.compile("app_promos.py", doraise=True)
print("✅ Nombre actualizado a 'Paseo de Beneficios · Para vos y tu bolsillo'.")
