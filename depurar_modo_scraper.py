import sqlite3
import py_compile

DB_PATH = "promos_bancarias.db"

COMERCIOS_CONOCIDOS = [
    "Coto", "Carrefour", "Jumbo", "Disco", "Vea", "Changomas", "ChangoMás",
    "La Anónima", "Día", "YPF", "Axion", "Shell", "Puma", "Farmacity",
    "Simplicity", "Freddo", "McDonald's", "McDonald", "Mostaza", "Burger King",
    "Havanna", "Grido", "Café Martínez", "Starbucks", "Open 25", "Garbarino",
    "Frávega", "Cetrogar", "Naldoo", "Mercado Libre", "PedidosYa", "Rappi"
]

BANCOS_CONOCIDOS = [
    "Banco Macro", "Banco Galicia", "BBVA", "Banco Santander", "Santander",
    "Banco Nación", "Banco Ciudad", "ICBC", "Banco Supervielle", "Supervielle",
    "Banco Patagonia", "Patagonia", "Banco Hipotecario", "Hipotecario",
    "Banco Credicoop", "Credicoop", "Banco Comafi", "Comafi", "MODO"
]

# 1. Limpiar filas sucias ya insertadas por 'API Pública MODO'
conn = sqlite3.connect(DB_PATH)
cur = conn.cursor()

candidatas = cur.execute(
    "SELECT id, entidad, comercio, porcentaje, tope_reintegro FROM promociones WHERE fuente = 'API Pública MODO'"
).fetchall()

patrones_basura = [
    "{", "}", "[", "]", "http", "children", "classname", "style", "href",
    "tope", "reintegro", "descuento", "cuotas", "vigencia", "legales", "bases",
    "\\\"", "\\n", "$$", "undefined", "null"
]

eliminadas = 0
for pid, ent, com, pct, tope in candidatas:
    com_str = str(com or "").strip()
    com_l = com_str.lower()
    tiene_basura = any(p in com_l for p in patrones_basura)
    es_conocido = any(c.lower() in com_l for c in COMERCIOS_CONOCIDOS + BANCOS_CONOCIDOS)
    # Descartar si tiene caracteres/palabras de código o no es un nombre corto y limpio
    if tiene_basura or (not es_conocido and len(com_str) > 35):
        cur.execute("DELETE FROM promociones WHERE id = ?", (pid,))
        eliminadas += 1

conn.commit()
restantes = cur.execute("SELECT COUNT(*) FROM promociones WHERE fuente = 'API Pública MODO'").fetchone()[0]
conn.close()
print(f"🧹 Depuración en DB: {eliminadas} filas con ruido eliminadas · {restantes} filas limpias de 'API Pública MODO' conservadas.")

# 2. Endurecer obtener_promos_reales_modo() en scraper_promos_nocturno.py
with open("scraper_promos_nocturno.py", "r", encoding="utf-8") as f:
    code = f.read()

start_idx = code.find("def obtener_promos_reales_modo()")
end_idx = code.find("def sincronizar_modo_en_db(", start_idx)
assert start_idx != -1 and end_idx != -1, "No se encontraron los límites en scraper_promos_nocturno.py"

nuevo_parser = r'''def obtener_promos_reales_modo():
    """Extrae promociones limpias desde los chunks Next.js Flight de promoshub.modo.com.ar/promos."""
    urls_modo = [
        "https://promoshub.modo.com.ar/promos",
        "https://www.modo.com.ar/promos",
    ]
    html = ""
    fuente_usada = ""
    for url in urls_modo:
        try:
            req = urllib.request.Request(url, headers=HEADERS_HTTP)
            with urllib.request.urlopen(req, timeout=14) as resp:
                if resp.getcode() == 200:
                    html = resp.read().decode("utf-8", errors="ignore")
                    fuente_usada = url
                    break
        except Exception:
            continue

    if not html:
        return [], ""

    raw_chunks = re.findall(r'self\.__next_f\.push\(\[1,"(.*?)"\]\)', html, flags=re.S)
    textos_decodificados = []
    for rc in raw_chunks:
        try:
            dec = json.loads(f'"{rc}"')
            textos_decodificados.append(dec)
        except Exception:
            textos_decodificados.append(rc)

    payload_unido = "\n".join(textos_decodificados)

    comercios_validos = [
        "Coto", "Carrefour", "Jumbo", "Disco", "Vea", "Changomas", "ChangoMás",
        "La Anónima", "Día", "YPF", "Axion", "Shell", "Puma", "Farmacity",
        "Simplicity", "Freddo", "McDonald's", "McDonald", "Mostaza", "Burger King",
        "Havanna", "Grido", "Café Martínez", "Starbucks", "Open 25",
        "Mercado Libre", "PedidosYa", "Rappi"
    ]
    bancos_validos = [
        "Banco Macro", "Banco Galicia", "BBVA", "Banco Santander", "Santander",
        "Banco Nación", "Banco Ciudad", "ICBC", "Banco Supervielle", "Supervielle",
        "Banco Patagonia", "Patagonia", "Banco Hipotecario", "Hipotecario",
        "Banco Credicoop", "Credicoop", "Banco Comafi", "Comafi", "MODO"
    ]
    tokens_ruido = (
        "{", "}", "[", "]", "http", "children", "classname", "style", "href",
        "tope", "reintegro", "descuento", "cuotas", "vigencia", "legales",
        "bases", "undefined", "null", "schema.org", "breadcrumb"
    )

    normalizadas = []
    vistas = set()

    for m in re.finditer(r'(.{0,160}?\b\d{1,2}\s*%.{0,160}?)', payload_unido, flags=re.I | re.S):
        frag = re.sub(r'[\x00-\x1f]+', ' ', m.group(1))
        frag_l = frag.lower()
        if any(tok in frag_l for tok in tokens_ruido):
            continue

        m_pct = re.search(r'\b(\d{1,2})\s*%', frag)
        if not m_pct:
            continue
        pct_val = float(m_pct.group(1))
        if pct_val <= 0 or pct_val > 75:
            continue

        m_tope = re.search(r'(?:tope|m[aá]ximo|hasta)\s*(?:de\s*)?\$?\s*([\d.]{3,9})', frag, flags=re.I)
        tope_val = 0.0
        if m_tope:
            digits = re.sub(r'[^\d]', '', m_tope.group(1))
            if digits:
                tope_val = float(digits)

        comercio = ""
        for c_cand in comercios_validos:
            if re.search(rf'\b{re.escape(c_cand)}\b', frag, flags=re.I):
                comercio = c_cand
                break

        entidad = "MODO"
        for b_cand in bancos_validos:
            if re.search(rf'\b{re.escape(b_cand)}\b', frag, flags=re.I):
                entidad = "Banco Santander" if b_cand.lower() == "santander" else b_cand
                break

        # Exigir al menos un comercio conocido limpio para evitar guardar texto basura
        if not comercio:
            continue

        clave = (entidad.lower(), comercio.lower(), pct_val, tope_val)
        if clave in vistas:
            continue
        vistas.add(clave)

        dias = _normalizar_dias(frag)
        normalizadas.append({
            "entidad": entidad,
            "comercio": comercio,
            "porcentaje": pct_val,
            "tope_reintegro": tope_val,
            "dias_semana": dias,
            "fecha_fin": "2026-12-31",
            "url_fuente": "https://www.modo.com.ar/promos",
            "exclusiones": "Verificar comercios adheridos y tope por banco en app MODO",
        })

    return normalizadas, fuente_usada

'''

code = code[:start_idx] + nuevo_parser + code[end_idx:]
with open("scraper_promos_nocturno.py", "w", encoding="utf-8") as f:
    f.write(code)

py_compile.compile("scraper_promos_nocturno.py", doraise=True)
print("✅ Parser endurecido y verificado sin errores de sintaxis.")
