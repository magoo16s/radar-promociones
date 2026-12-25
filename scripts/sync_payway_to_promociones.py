import json, os, re, unicodedata, requests

url = os.environ["TURSO_DATABASE_URL"].strip().rstrip("/")
if url.startswith("libsql://"):
    url = "https://" + url[len("libsql://"):]
token = os.environ["TURSO_AUTH_TOKEN"]
endpoint = f"{url}/v2/pipeline"
headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}

def run_sql(sql, args=None):
    stmt = {"sql": sql}
    if args is not None:
        stmt["args"] = args
    r = requests.post(endpoint, headers=headers, json={"requests": [{"type": "execute", "stmt": stmt}, {"type": "close"}]}, timeout=25)
    r.raise_for_status()
    res = r.json()["results"][0]
    if res.get("type") == "error":
        raise RuntimeError(res["error"])
    return res["response"]["result"]

def val(cell):
    return None if cell.get("type") == "null" else cell.get("value")

def _to_int(v):
    if v is None or v == "":
        return 0
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return 0

def norm_txt(s):
    txt = unicodedata.normalize("NFD", str(s or ""))
    txt = "".join(c for c in txt if unicodedata.category(c) != "Mn")
    return re.sub(r"\s+", " ", txt).strip().lower()

ENTIDAD_ALIAS = {
    "santander": "Banco Santander",
    "santander rio": "Banco Santander",
    "banco santander": "Banco Santander",
    "banco santander rio": "Banco Santander",
    "galicia": "Banco Galicia",
    "banco galicia": "Banco Galicia",
    "banco de galicia": "Banco Galicia",
    "macro": "Banco Macro",
    "banco macro": "Banco Macro",
    "nacion": "Banco Nación",
    "bna": "Banco Nación",
    "banco nacion": "Banco Nación",
    "banco de la nacion": "Banco Nación",
    "banco de la nacion argentina": "Banco Nación",
    "bbva": "BBVA",
    "bbva frances": "BBVA",
    "banco bbva": "BBVA",
    "banco frances": "BBVA",
    "icbc": "ICBC",
    "banco icbc": "ICBC",
    "ciudad": "Banco Ciudad",
    "banco ciudad": "Banco Ciudad",
    "provincia": "Banco Provincia",
    "banco provincia": "Banco Provincia",
    "bapro": "Banco Provincia",
    "patagonia": "Banco Patagonia",
    "banco patagonia": "Banco Patagonia",
    "supervielle": "Banco Supervielle",
    "banco supervielle": "Banco Supervielle",
    "hipotecario": "Banco Hipotecario",
    "banco hipotecario": "Banco Hipotecario",
    "credicoop": "Banco Credicoop",
    "banco credicoop": "Banco Credicoop",
    "comafi": "Banco Comafi",
    "banco comafi": "Banco Comafi",
    "hsbc": "HSBC",
    "banco hsbc": "HSBC",
    "modo": "MODO",
    "mercado pago": "Mercado Pago",
    "mercadopago": "Mercado Pago",
    "naranja": "Naranja X",
    "naranja x": "Naranja X",
    "uala": "Ualá",
    "personal pay": "Personal Pay",
    "cuenta dni": "Cuenta DNI",
    "brubank": "Brubank",
}

BILLETERAS = {"MODO", "Mercado Pago", "Naranja X", "Ualá", "Personal Pay", "Cuenta DNI", "Brubank"}

ENTIDADES_INVALIDAS = {
    "", "banco", "payway", "banco / fintech", "banco/fintech",
    "fintech", "generica", "generico", "otros", "otro", "sin especificar", "ninguno", "n/a",
}

RUIDO_SUCURSAL_CAJERO = (
    "cajero", "cajeros", "banelco", "red link", "bancos / cajeros",
    "planta baja", "sucursal", "sucursales", "horario de atencion",
    "atencion al cliente", "tel:", "telefono",
)

COMERCIOS_EXCLUIDOS = {"", "comercio", "dot baires shopping"}

def map_zona(zonas_json):
    try:
        zs = json.loads(zonas_json or '["NACIONAL"]')
    except Exception:
        zs = ["NACIONAL"]
    if not zs or "NACIONAL" in zs:
        return "Todo el país"
    mapa = {"CABA": "CABA", "GBA": "GBA", "SANTA_FE": "Santa Fe", "CORDOBA": "Córdoba", "BUENOS_AIRES_INTERIOR": "Buenos Aires Interior"}
    return ", ".join(mapa.get(z, z) for z in zs)

def map_entidad(banco):
    b = (banco or "").strip()
    bn = norm_txt(b)
    if bn in ENTIDADES_INVALIDAS or "payway" in bn or "fintech" in bn:
        return None, None
    if "eminent" in bn:
        return "Banco Galicia", "Éminent"
    if bn in ENTIDAD_ALIAS:
        return ENTIDAD_ALIAS[bn], "General"
    return b, "General"

def resolver_frecuencia_tope(tope_texto):
    t = (tope_texto or "").strip()
    tn = norm_txt(t)
    if not tn:
        return ""
    if "sin tope" in tn or "sin limite" in tn:
        return "Sin tope"
    return t[:120]

def es_promo_valida(id_ext, comercio, entidad, pct, cuotas, vig, resumen):
    if not (id_ext and str(id_ext).strip()):
        return False
    if not entidad:
        return False
    if norm_txt(comercio) in COMERCIOS_EXCLUIDOS:
        return False
    if not ((pct > 0 or cuotas > 0) and 0 <= pct <= 100 and 0 <= cuotas <= 48):
        return False
    texto = norm_txt(f"{comercio} {vig} {resumen}")
    if any(tok in texto for tok in RUIDO_SUCURSAL_CAJERO):
        return False
    return True

rows = run_sql("""
    SELECT id_externo, comercio, banco, segmento, canal_pago, porcentaje_off,
           cuotas_sin_interes, tope_texto, acumulable, vigencia_texto, rubro,
           zonas_json, url, resumen_corto
    FROM promos_payway
""")["rows"]

print(f"Leídas de promos_payway: {len(rows)}")

# Verificar si ya existe clave_externa en promociones
existing_rows = run_sql("SELECT clave_externa FROM promociones WHERE clave_externa LIKE 'payway:%'")["rows"]
existing = {val(r[0]) for r in existing_rows if val(r[0])}

# Cargar activas no-Payway para deduplicación defensiva
oficiales_rows = run_sql("""
    SELECT entidad, comercio, porcentaje, cuotas_sin_interes
    FROM promociones
    WHERE COALESCE(activa, 0) = 1
      AND COALESCE(clave_externa, '') NOT LIKE 'payway:%'
""")["rows"]
oficiales_exactas = set()
oficiales_por_par = {}
for r in oficiales_rows:
    ent_n = norm_txt(val(r[0]))
    com_n = norm_txt(val(r[1]))
    o_pct = _to_int(val(r[2]))
    o_cuotas = _to_int(val(r[3]))
    oficiales_exactas.add((ent_n, com_n, o_pct, o_cuotas))
    oficiales_por_par.setdefault((ent_n, com_n), []).append((o_pct, o_cuotas))

insertados = 0
actualizados = 0
descartados = 0
duplicados_omitidos = 0
desactivados = 0
firmas_vistas = set()
claves_validas = set()

for r in rows:
    id_ext = (val(r[0]) or "").strip() if val(r[0]) is not None else ""
    comercio = (val(r[1]) or "").strip()
    banco_raw = (val(r[2]) or "").strip()
    seg_raw = (val(r[3]) or "").strip()
    canal = val(r[4]) or "Payway"
    pct = _to_int(val(r[5]))
    cuotas = _to_int(val(r[6]))
    tope_texto = val(r[7]) or ""
    vig = val(r[9]) or "Vigencia según comercio"
    rubro = val(r[10]) or "Indumentaria"
    zona = map_zona(val(r[11]))
    url_com = val(r[12]) or ""
    resumen = val(r[13]) or ""

    entidad, seg_inferido = map_entidad(banco_raw)
    if not es_promo_valida(id_ext, comercio, entidad, pct, cuotas, vig, resumen):
        descartados += 1
        continue

    ent_n = norm_txt(entidad)
    com_n = norm_txt(comercio)
    firma_oficial = (ent_n, com_n, pct, cuotas)
    cubierta_por_oficial = (
        firma_oficial in oficiales_exactas
        or any(o_pct >= pct and o_cuotas >= cuotas for o_pct, o_cuotas in oficiales_por_par.get((ent_n, com_n), ()))
    )
    firma_lote = (ent_n, com_n, pct, cuotas, norm_txt(canal))
    if cubierta_por_oficial or firma_lote in firmas_vistas:
        duplicados_omitidos += 1
        continue
    firmas_vistas.add(firma_lote)

    segmento = seg_inferido if (seg_inferido != "General" and (not seg_raw or norm_txt(seg_raw) == "general")) else (seg_raw or seg_inferido)
    tipo_entidad = "Billetera / QR" if entidad in BILLETERAS else "Banco"
    clave = f"payway:{id_ext}"
    claves_validas.add(clave)
    medio_pago = f"Tarjeta ({canal})" if tipo_entidad == "Banco" else canal
    vig_detalle = f"{resumen} · {vig}" if resumen else vig
    frecuencia_tope = resolver_frecuencia_tope(tope_texto)

    if clave in existing:
        run_sql("""
            UPDATE promociones SET
                entidad = ?, tipo_entidad = ?, segmento = ?, rubro = ?, comercio = ?,
                porcentaje = ?, cuotas_sin_interes = ?, frecuencia_tope = ?, medio_pago = ?, vigencia_detalle = ?,
                fuente = 'Watchlist Payway', activa = 1, ultima_actualizacion = datetime('now'),
                zona_geografica = ?, canal_valido = 'Online', rail_pago = ?,
                url_comercio_oficial = ?, estado_auditoria = 'Verificada'
            WHERE clave_externa = ? AND COALESCE(en_revision, 0) = 0
        """, [
            {"type": "text", "value": entidad},
            {"type": "text", "value": tipo_entidad},
            {"type": "text", "value": segmento},
            {"type": "text", "value": rubro},
            {"type": "text", "value": comercio},
            {"type": "integer", "value": str(pct)},
            {"type": "integer", "value": str(cuotas)},
            {"type": "text", "value": frecuencia_tope},
            {"type": "text", "value": medio_pago},
            {"type": "text", "value": vig_detalle},
            {"type": "text", "value": zona},
            {"type": "text", "value": canal},
            {"type": "text", "value": url_com},
            {"type": "text", "value": clave},
        ])
        actualizados += 1
    else:
        run_sql("""
            INSERT INTO promociones (
                entidad, tipo_entidad, segmento, rubro, comercio, dias_semana,
                porcentaje, tope_reintegro, frecuencia_tope, medio_pago,
                cuotas_sin_interes, vigencia_detalle, fuente, activa,
                ultima_actualizacion, zona_geografica, canal_valido, rail_pago,
                url_comercio_oficial, clave_externa, estado_auditoria
            ) VALUES (
                ?, ?, ?, ?, ?, 'Todos los días',
                ?, 0, ?, ?,
                ?, ?, 'Watchlist Payway', 1,
                datetime('now'), ?, 'Online', ?,
                ?, ?, 'Verificada'
            )
        """, [
            {"type": "text", "value": entidad},
            {"type": "text", "value": tipo_entidad},
            {"type": "text", "value": segmento},
            {"type": "text", "value": rubro},
            {"type": "text", "value": comercio},
            {"type": "integer", "value": str(pct)},
            {"type": "text", "value": frecuencia_tope},
            {"type": "text", "value": medio_pago},
            {"type": "integer", "value": str(cuotas)},
            {"type": "text", "value": vig_detalle},
            {"type": "text", "value": zona},
            {"type": "text", "value": canal},
            {"type": "text", "value": url_com},
            {"type": "text", "value": clave},
        ])
        existing.add(clave)
        insertados += 1

# Desactivar huérfanas o descartadas en promociones
for clave_obsoleta in sorted(existing - claves_validas):
    run_sql("""
        UPDATE promociones
        SET activa = 0, estado_auditoria = 'Depurada', ultima_actualizacion = datetime('now')
        WHERE clave_externa = ? AND COALESCE(activa, 0) = 1 AND COALESCE(en_revision, 0) = 0
    """, [{"type": "text", "value": clave_obsoleta}])
    desactivados += 1

print(
    f"Sync OK -> insertadas: {insertados}, actualizadas: {actualizados}, "
    f"descartadas: {descartados}, duplicadas: {duplicados_omitidos}, desactivadas: {desactivados}"
)
