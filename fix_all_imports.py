import subprocess
import py_compile

# Buscar el último commit antes de "Paso 2"
log_out = subprocess.check_output(["git", "log", "--oneline", "-n", "10"], text=True)
target_commit = "HEAD~3"
for line in log_out.splitlines():
    if "Cambia Comida por Gastronomia" in line or "Elimina renglones en blanco" in line:
        target_commit = line.split()[0]
        break

orig_code = subprocess.check_output(["git", "show", f"{target_commit}:app_promos.py"], text=True, encoding="utf-8")

# Extraer todas las líneas de import del archivo original sano
imports_orig = []
for line in orig_code.splitlines():
    s = line.strip()
    if (s.startswith("import ") or s.startswith("from ")) and not line.startswith(" "):
        if s not in imports_orig:
            imports_orig.append(s)

# Asegurar que estén los esenciales
for imp in ["import streamlit as st", "import pandas as pd", "import sqlite3", "import re", "import urllib.parse", "from datetime import datetime"]:
    if imp not in imports_orig:
        imports_orig.append(imp)

with open("app_promos.py", "r", encoding="utf-8") as f:
    curr_code = f.read()

# Limpiar imports sueltos repetidos y poner el bloque limpio al principio
clean_lines = []
for line in curr_code.splitlines():
    s = line.strip()
    if (s.startswith("import ") or s.startswith("from ")) and not line.startswith(" "):
        continue
    clean_lines.append(line)

final_code = "\n".join(imports_orig) + "\n\n" + "\n".join(clean_lines) + "\n"

with open("app_promos.py", "w", encoding="utf-8") as f:
    f.write(final_code)

py_compile.compile("app_promos.py", doraise=True)
print("✅ Todos los imports originales restaurados:", ", ".join(imports_orig))
