import sqlite3
import re
import py_compile

# 1. Unificar "Comida" -> "Gastronomía" en la base SQLite por si quedó algún registro así
conn = sqlite3.connect("promos_bancarias.db")
cur = conn.cursor()
cur.execute("UPDATE promociones SET rubro = 'Gastronomía' WHERE LOWER(TRIM(rubro)) = 'comida'")
conn.commit()
conn.close()

# 2. Actualizar app_promos.py
with open("app_promos.py", "r", encoding="utf-8") as f:
    code = f.read()

# Reemplazar etiquetas/opciones "Comida" -> "Gastronomía" en la UI
code = code.replace('"Comida"', '"Gastronomía"')
code = code.replace("'Comida'", "'Gastronomía'")

# Hacer que el filtro por día de la semana sea estricto cuando se elige un día puntual (ej. Hoy / Domingo)
# y no arrastre las promos genéricas de "Todos los días"
reemplazos_dia = [
    (
        'df["dias_semana"].str.contains(f"{dia_buscar}|Todos los días", case=False, na=False)',
        'df["dias_semana"].str.contains(rf"\\b{re.escape(dia_buscar)}\\b", case=False, na=False)'
    ),
    (
        'df_dest = df[df["dias_semana"].str.contains(f"{dia_hoy_nombre}|Todos los días", case=False, na=False)].copy()',
        'df_dest = df[df["dias_semana"].str.contains(rf"\\b{re.escape(dia_hoy_nombre)}\\b", case=False, na=False)].copy()'
    ),
    (
        'df = df[df["dias_semana"].str.contains(f"{dia_hoy_nombre}|Todos los días", case=False, na=False)]',
        'df = df[df["dias_semana"].str.contains(rf"\\b{re.escape(dia_hoy_nombre)}\\b", case=False, na=False)]'
    ),
    (
        'df_hoy = df_base[df_base["dias_semana"].str.contains(f"{dia_hoy_nombre}|Todos los días", case=False, na=False)]',
        'df_hoy = df_base[df_base["dias_semana"].str.contains(rf"\\b{re.escape(dia_hoy_nombre)}\\b", case=False, na=False)]'
    ),
]

for viejo, nuevo in reemplazos_dia:
    code = code.replace(viejo, nuevo)

# Asegurar que `import re` esté presente arriba de todo
if "import re" not in code.splitlines()[:30]:
    code = "import re\n" + code

with open("app_promos.py", "w", encoding="utf-8") as f:
    f.write(code)

py_compile.compile("app_promos.py", doraise=True)
print("✅ Rubro unificado a 'Gastronomía' y filtro de día estricto aplicado.")
