import py_compile

with open("scraper_promos_nocturno.py", "r", encoding="utf-8") as f:
    code = f.read()

start_idx = code.find("def obtener_promos_reales_modo()")
end_idx = code.find("def sincronizar_modo_en_db(", start_idx)
assert start_idx != -1 and end_idx != -1, "No se encontraron los límites en scraper_promos_nocturno.py"

nuevo_parser = r'''def obtener_promos_reales_modo():
    """Extrae promociones limpias desde el patrón real del stream Next.js Flight de MODO."""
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

    texto = "\n".join(textos_decodificados)
    normalizadas = []
    vistas = set()

    # Patrón 1: "25% de reintegro · COTO · vigente hasta 2027-01-31" o "20% en DIA"
    patrones = [
        r'(\d{1,2})\s*%\s*(?:de\s+reintegro|de\s+descuento|off)?\s*[·\-–|]?\s*([A-Za-zÁÉÍÓÚáéíóúñÑ0-9 .&/+-]{2,45}?)(?:\s*[·|]\s*vigente\s+hasta\s+(\d{4}-\d{2}-\d{2})|["\]}])',
        r'(\d{1,2})\s*%\s+en\s+([A-Za-zÁÉÍÓÚáéíóúñÑ0-9 .&/+-]{2,40}?)(?:["\]},]|$)',
    ]

    for pat in patrones:
        for m in re.finditer(pat, texto, flags=re.I):
            pct_val = float(m.group(1))
            if pct_val <= 0 or pct_val > 80:
                continue

            comercio = re.sub(r'^(?:de\s+reintegro|de\s+descuento|en)\s+', '', m.group(2).strip(), flags=re.I)
            comercio = re.sub(r'\s+', ' ', comercio).strip(" .·-|\"'}")
            if not comercio or len(comercio) < 2 or len(comercio) > 45:
                continue
            if any(bad in comercio.lower() for bad in ("http", "children", "href", "class", "script", "schema.org")):
                continue

            fecha_fin = m.group(3) if (m.lastindex and m.lastindex >= 3 and m.group(3)) else "2027-01-31"

            # Buscar banco cercano en los 120 chars previos al match
            inicio_ctx = max(0, m.start() - 120)
            ctx = texto[inicio_ctx:m.end() + 80]
            entidad = "MODO"
            mapa_bancos = [
                ("macro", "Banco Macro"),
                ("galicia", "Banco Galicia"),
                ("bbva", "BBVA"),
                ("santander", "Banco Santander"),
                ("bna", "Banco Nación"),
                ("nacion", "Banco Nación"),
                ("nación", "Banco Nación"),
                ("ciudad", "Banco Ciudad"),
                ("icbc", "ICBC"),
                ("provincia", "Banco Provincia"),
                ("supervielle", "Banco Supervielle"),
                ("patagonia", "Banco Patagonia"),
            ]
            for kw, nom_banco in mapa_bancos:
                if re.search(rf'\b{re.escape(kw)}\b', ctx, flags=re.I):
                    entidad = nom_banco
                    break

            clave = (entidad.lower(), comercio.lower(), pct_val, fecha_fin)
            if clave in vistas:
                continue
            vistas.add(clave)

            dias = _normalizar_dias(ctx)
            normalizadas.append({
                "entidad": entidad,
                "comercio": comercio.title() if comercio.islower() or comercio.isupper() else comercio,
                "porcentaje": pct_val,
                "tope_reintegro": 0.0,
                "dias_semana": dias,
                "fecha_fin": fecha_fin,
                "url_fuente": "https://www.modo.com.ar/promos",
                "exclusiones": "Verificar comercios adheridos, topes y vigencias en app MODO",
            })

    return normalizadas, fuente_usada

'''

code = code[:start_idx] + nuevo_parser + code[end_idx:]
with open("scraper_promos_nocturno.py", "w", encoding="utf-8") as f:
    f.write(code)

py_compile.compile("scraper_promos_nocturno.py", doraise=True)
print("✅ Parser actualizado al patrón real del stream de MODO.")
