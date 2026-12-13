import py_compile

with open("scraper_promos_nocturno.py", "r", encoding="utf-8") as f:
    code = f.read()

old_func_start = code.find("def obtener_promos_reales_modo():")
old_func_end = code.find("def sincronizar_modo_en_db(", old_func_start)
assert old_func_start != -1 and old_func_end != -1, "No se encontró obtener_promos_reales_modo"

nueva_funcion = '''def _extraer_chunks_next_flight(html: str):
    """Decodifica los bloques self.__next_f.push([1, "..."]) de Next.js App Router."""
    objetos = []
    chunks = re.findall(r'self\.__next_f\.push\(\[\s*1\s*,\s*("(?:\\.|[^"\\])*")\s*\]\)', html, flags=re.S)
    for raw_str in chunks:
        try:
            decoded = json.loads(raw_str)
        except Exception:
            continue
        # Buscar fragmentos JSON embebidos dentro del stream Flight (ej: "1a:{...}" o "[{...}]")
        for m in re.finditer(r'(?:\{[^{}]*"(?:percentage|discount|cashback|cap|maxAmount|merchant|merchants)"[^{}]*(?:\{[^{}]*\}[^{}]*)*\}|\[[^\[\]]*\{[^{}]*"(?:percentage|discount|cashback|cap)"[^{}]*\}[^\[\]]*\])', decoded, flags=re.I):
            try:
                parsed = json.loads(m.group(0))
                _extraer_promos_desde_objeto(parsed, objetos)
            except Exception:
                pass
    return objetos

def obtener_promos_reales_modo():
    """Extrae promociones reales desde el stream Next.js Flight de promoshub.modo.com.ar/promos."""
    raw_items = []
    fuente_usada = ""

    urls_modo = [
        "https://promoshub.modo.com.ar/promos",
        "https://www.modo.com.ar/promos",
    ]

    for url in urls_modo:
        try:
            req = urllib.request.Request(url, headers=HEADERS_HTTP)
            with urllib.request.urlopen(req, timeout=14) as resp:
                if resp.getcode() == 200:
                    html = resp.read().decode("utf-8", errors="ignore")
                    raw_items = _extraer_chunks_next_flight(html)
                    if raw_items:
                        fuente_usada = url
                        break
        except Exception:
            continue

    normalizadas = []
    vistas = set()
    for it in raw_items:
        pct_val = it.get("percentage") or it.get("porcentaje") or it.get("discount") or it.get("cashback") or 0
        if isinstance(pct_val, str):
            m_pct = re.search(r"(\\d{1,2})\\s*%", pct_val)
            pct_val = float(m_pct.group(1)) if m_pct else 0.0
        pct_val = float(pct_val or 0)
        if pct_val <= 0 or pct_val > 80:
            continue

        tope_val = it.get("cap") or it.get("maxAmount") or it.get("tope") or it.get("tope_reintegro") or it.get("limit") or 0
        if isinstance(tope_val, str):
            digits = re.sub(r"[^\\d]", "", tope_val)
            tope_val = float(digits) if digits else 0.0
        tope_val = float(tope_val or 0)

        com = it.get("merchantName") or it.get("comercio") or it.get("title") or it.get("name") or ""
        if isinstance(com, dict):
            com = com.get("name", "")
        com = str(com).strip()
        if not com or len(com) > 80:
            continue

        banco = it.get("bankName") or it.get("entidad") or "MODO"
        if isinstance(banco, dict):
            banco = banco.get("name", "MODO")
        banco = str(banco).strip() or "MODO"

        clave = (banco.lower(), com.lower(), pct_val, tope_val)
        if clave in vistas:
            continue
        vistas.add(clave)

        raw_end = str(it.get("endDate") or it.get("validTo") or it.get("fecha_fin") or "")
        m_iso = re.search(r"(\\d{4}-\\d{2}-\\d{2})", raw_end)
        fecha_fin = m_iso.group(1) if m_iso else "2026-12-31"

        dias = _normalizar_dias(it.get("days") or it.get("dias_semana") or it.get("validDays"))

        normalizadas.append({
            "entidad": banco,
            "comercio": com,
            "porcentaje": pct_val,
            "tope_reintegro": tope_val,
            "dias_semana": dias,
            "fecha_fin": fecha_fin,
            "url_fuente": "https://www.modo.com.ar/promos",
            "exclusiones": "Verificar comercios adheridos y tope por banco en app MODO",
        })

    return normalizadas, fuente_usada

'''

code = code[:old_func_start] + nueva_funcion + code[old_func_end:]

with open("scraper_promos_nocturno.py", "w", encoding="utf-8") as f:
    f.write(code)

py_compile.compile("scraper_promos_nocturno.py", doraise=True)
print("✅ Parser Next.js Flight (__next_f) integrado en scraper_promos_nocturno.py.")
