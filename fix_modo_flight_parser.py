import py_compile

with open("scraper_promos_nocturno.py", "r", encoding="utf-8") as f:
    code = f.read()

start_idx = code.find("def _extraer_chunks_next_flight")
if start_idx == -1:
    start_idx = code.find("def obtener_promos_reales_modo()")
end_idx = code.find("def sincronizar_modo_en_db(", start_idx)
assert start_idx != -1 and end_idx != -1, "No se encontraron los límites de funciones en scraper_promos_nocturno.py"

nuevo_bloque = r'''def obtener_promos_reales_modo():
    """Extrae promociones desde los chunks Next.js Flight de promoshub.modo.com.ar/promos."""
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
    normalizadas = []
    vistas = set()

    # Buscar segmentos con porcentaje y/o tope en pesos dentro del stream Flight
    for m in re.finditer(r'(.{0,180}?(?:\d{1,2}\s*%\s*(?:OFF|de reintegro|de descuento|cashback)?|tope\s*(?:de\s*)?\$?\s*[\d.]+).{0,180}?)', payload_unido, flags=re.I | re.S):
        frag = re.sub(r'[\x00-\x1f]+', ' ', m.group(1))
        m_pct = re.search(r'\b(\d{1,2})\s*%', frag)
        if not m_pct:
            continue
        pct_val = float(m_pct.group(1))
        if pct_val <= 0 or pct_val > 80:
            continue

        m_tope = re.search(r'(?:tope|m[aá]ximo|hasta)\s*(?:de\s*)?\$?\s*([\d.]{3,9})', frag, flags=re.I)
        tope_val = 0.0
        if m_tope:
            digits = re.sub(r'[^\d]', '', m_tope.group(1))
            if digits:
                tope_val = float(digits)

        # Intentar detectar comercio o banco cercano en el fragmento
        comercio = ""
        for c_cand in ["Coto", "Carrefour", "Jumbo", "Disco", "Vea", "Changomas", "YPF", "Axion", "Shell", "Farmacity", "Freddo", "McDonald", "Mostaza", "Día", "La Anónima"]:
            if re.search(rf'\b{re.escape(c_cand)}\b', frag, flags=re.I):
                comercio = c_cand
                break

        entidad = "MODO"
        for b_cand in ["Banco Macro", "Banco Galicia", "BBVA", "Santander", "Banco Nación", "Banco Ciudad", "ICBC", "Supervielle", "Patagonia", "Hipotecario", "Credicoop", "Comafi"]:
            if re.search(rf'\b{re.escape(b_cand)}\b', frag, flags=re.I):
                entidad = b_cand.replace("Santander", "Banco Santander")
                break

        if not comercio:
            # Tomar una etiqueta corta limpia si no matcheó comercio conocido
            limpio = re.sub(r'[^A-Za-zÁÉÍÓÚáéíóúñÑ0-9 %$/.-]+', ' ', frag)
            limpio = re.sub(r'\s+', ' ', limpio).strip()
            if len(limpio) < 8:
                continue
            comercio = limpio[:45]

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

code = code[:start_idx] + nuevo_bloque + code[end_idx:]

with open("scraper_promos_nocturno.py", "w", encoding="utf-8") as f:
    f.write(code)

py_compile.compile("scraper_promos_nocturno.py", doraise=True)
print("✅ Parser de MODO actualizado sin SyntaxWarning.")
