import py_compile

with open("scraper_promos_nocturno.py", "r", encoding="utf-8") as f:
    code = f.read()

# Ampliar ventana de contexto de 160 a 350 chars
code = code.replace(r"(.{0,160}?\b\d{1,2}\s*%.{0,160}?)", r"(.{0,350}?\b\d{1,2}\s*%.{0,350}?)", 1)

# Dejar palabras de promo válidas y filtrar solo tokens técnicos/estructurales
viejo_ruido = '''    tokens_ruido = (
        "{", "}", "[", "]", "http", "children", "classname", "style", "href",
        "tope", "reintegro", "descuento", "cuotas", "vigencia", "legales",
        "bases", "undefined", "null", "schema.org", "breadcrumb"
    )'''

nuevo_ruido = '''    tokens_ruido = (
        "{", "}", "[", "]", "http", "children", "classname", "style", "href",
        "undefined", "null", "schema.org", "breadcrumb", "dangerouslysetinnerhtml"
    )'''

assert viejo_ruido in code, "No se encontró tokens_ruido en scraper_promos_nocturno.py"
code = code.replace(viejo_ruido, nuevo_ruido, 1)

with open("scraper_promos_nocturno.py", "w", encoding="utf-8") as f:
    f.write(code)

py_compile.compile("scraper_promos_nocturno.py", doraise=True)
print("✅ Filtro calibrado (±350 chars y sin tokens técnicos).")
