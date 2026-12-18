import py_compile

with open("app_promos.py", "r", encoding="utf-8") as f:
    code = f.read()

# Asegurar imports esenciales arriba de todo antes de cualquier uso de st
imports_base = "import streamlit as st\nimport sqlite3\nimport re\nfrom datetime import datetime\n"

# Evitar duplicados si alguno ya estaba arriba
lines = code.splitlines()
filtered = [l for l in lines if l.strip() not in ("import streamlit as st", "import sqlite3", "import re", "from datetime import datetime")]
code_fixed = imports_base + "\n".join(filtered) + "\n"

with open("app_promos.py", "w", encoding="utf-8") as f:
    f.write(code_fixed)

py_compile.compile("app_promos.py", doraise=True)
print("✅ Import de Streamlit restaurado arriba de todo y sintaxis verificada.")
