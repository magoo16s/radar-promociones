import sqlite3
import py_compile

conn = sqlite3.connect("promos_bancarias.db")
cur = conn.cursor()

cur.execute("DELETE FROM promociones WHERE id = 173 OR LOWER(comercio) LIKE '%qr en el local%' OR LOWER(comercio) LIKE '%nfc con el celular%'")
borradas = cur.rowcount
conn.commit()
conn.close()
print(f"🧹 Residuos de texto de pago eliminados: {borradas}")

with open("scraper_promos_nocturno.py", "r", encoding="utf-8") as f:
    code = f.read()

viejo_filtro = 'if any(bad in comercio.lower() for bad in ("http", "children", "href", "class", "script", "schema.org")):'
nuevo_filtro = 'if any(bad in comercio.lower() for bad in ("http", "children", "href", "class", "script", "schema.org", "qr ", "nfc", "celular", "en el local", "app modo")):'

assert viejo_filtro in code, "No se encontró el filtro de comercio en scraper_promos_nocturno.py"
code = code.replace(viejo_filtro, nuevo_filtro, 1)

with open("scraper_promos_nocturno.py", "w", encoding="utf-8") as f:
    f.write(code)

py_compile.compile("scraper_promos_nocturno.py", doraise=True)
print("✅ Filtro de comercios reforzado contra instrucciones de pago.")
