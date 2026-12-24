import json, os, requests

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
    if "Éminent" in b or "Eminent" in b:
        return "Banco Galicia", "Éminent"
    if b == "MODO":
        return "MODO", "General"
    return b, "General"

rows = run_sql("""
    SELECT id_externo, comercio, banco, segmento, canal_pago, porcentaje_off,
           cuotas_sin_interes, tope_texto, acumulable, vigencia_texto, rubro,
           zonas_json, url, resumen_corto
    FROM promos_payway
""")["rows"]

print(f"Leídas de promos_payway: {len(rows)}")

# Verificar si ya existe clave_externa en promociones
existing_rows = run_sql("SELECT clave_externa FROM promociones WHERE clave_externa LIKE 'payway:%'")["rows"]
existing = {val(r[0]) for r in existing_rows}

insertados = 0
actualizados = 0

for r in rows:
    id_ext = val(r[0])
    comercio = val(r[1]) or "Comercio"
    banco_raw = val(r[2]) or "Banco"
    seg_raw = val(r[3])
    canal = val(r[4]) or "Payway"
    pct = int(float(val(r[5]))) if val(r[5]) is not None else 0
    cuotas = int(val(r[6])) if val(r[6]) is not None else 0
    vig = val(r[9]) or "Vigencia según comercio"
    rubro = val(r[10]) or "Indumentaria"
    zona = map_zona(val(r[11]))
    url_com = val(r[12]) or ""
    resumen = val(r[13]) or ""

    entidad, seg_inferido = map_entidad(banco_raw)
    segmento = seg_raw or seg_inferido
    tipo_entidad = "Billetera / QR" if entidad == "MODO" else "Banco"
    clave = f"payway:{id_ext}"
    medio_pago = f"Tarjeta ({canal})" if tipo_entidad == "Banco" else canal
    vig_detalle = f"{resumen} · {vig}" if resumen else vig

    if clave in existing:
        run_sql("""
            UPDATE promociones SET
                entidad = ?, tipo_entidad = ?, segmento = ?, rubro = ?, comercio = ?,
                porcentaje = ?, cuotas_sin_interes = ?, medio_pago = ?, vigencia_detalle = ?,
                fuente = 'Watchlist Payway', activa = 1, ultima_actualizacion = datetime('now'),
                zona_geografica = ?, canal_valido = 'Online', rail_pago = ?,
                url_comercio_oficial = ?, estado_auditoria = 'Verificada'
            WHERE clave_externa = ?
        """, [
            {"type": "text", "value": entidad},
            {"type": "text", "value": tipo_entidad},
            {"type": "text", "value": segmento},
            {"type": "text", "value": rubro},
            {"type": "text", "value": comercio},
            {"type": "integer", "value": str(pct)},
            {"type": "integer", "value": str(cuotas)},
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
                ?, 0, 'Sin tope', ?,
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
            {"type": "text", "value": medio_pago},
            {"type": "integer", "value": str(cuotas)},
            {"type": "text", "value": vig_detalle},
            {"type": "text", "value": zona},
            {"type": "text", "value": canal},
            {"type": "text", "value": url_com},
            {"type": "text", "value": clave},
        ])
        insertados += 1

print(f"Sync OK -> insertadas: {insertados}, actualizadas: {actualizados}")
