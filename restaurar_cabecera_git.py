import subprocess
import py_compile

# Recuperar la versión funcional anterior al Paso 2 desde Git
old_code = subprocess.check_output(
    ["git", "show", "HEAD~2:app_promos.py"],
    text=True,
    encoding="utf-8"
)

with open("app_promos.py", "r", encoding="utf-8") as f:
    curr_code = f.read()

# Extraer el bloque que estaba entre detectar_combos_del_dia y @st.cache_data en la versión original
start_marker = "\nimport streamlit as st"
end_marker = "\n@st.cache_data"

s_idx = old_code.find(start_marker)
e_idx = old_code.find(end_marker)
assert s_idx != -1 and e_idx != -1, "No se pudo localizar el bloque original en Git"

bloque_config_original = old_code[s_idx:e_idx]

# Insertarlo justo antes de @st.cache_data en el archivo actual
curr_e_idx = curr_code.find("\n@st.cache_data")
assert curr_e_idx != -1, "No se encontró @st.cache_data en app_promos.py actual"

# Evitar duplicar imports que pusimos arriba
curr_top = curr_code[:curr_e_idx]
curr_bottom = curr_code[curr_e_idx:]

code_final = curr_top + "\n" + bloque_config_original + curr_bottom

with open("app_promos.py", "w", encoding="utf-8") as f:
    f.write(code_final)

py_compile.compile("app_promos.py", doraise=True)
print("✅ Bloque de configuración (DB_PATH, pandas, set_page_config) restaurado y verificado.")
