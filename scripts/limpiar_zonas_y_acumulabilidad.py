import os
import re
import requests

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
    r = requests.post(
        endpoint,
        headers=headers,
        json={"requests": [{"type": "execute", "stmt": stmt}, {"type": "close"}]},
        timeout=30,
    )
    r.raise_for_status()
    res = r.json()["results"][0]
    if res.get("type") == "error":
        raise RuntimeError(res["error"])
    return res["response"]["result"]

def val(cell):
    return None if cell.get("type") == "null" else cell.get("value")

def inferir_zona(entidad: str, comercio: str, vigencia: str, zona_actual: str) -> str:
    # Respetar zonas ya específicas
    if zona_actual and zona_actual != "Todo el país":
        return zona_actual

    ent = (entidad or "").lower()
    txt = f"{entidad} {comercio} {vigencia}".lower()

    if "cuenta dni" in ent or "banco provincia" in ent or "bapro" in ent:
        if any(k in txt for k in ["mar del plata", "pinamar", "gesell", "costa atlántica", "costa atlantica", "necocha", "miramar"]):
            return "Buenos Aires (Costa)"
        return "CABA, GBA y Prov. de Bs. As."
    if "banco ciudad" in ent:
        return "CABA y GBA"
    if "bancor" in ent or "banco de córdoba" in ent or "cordoba shopping" in txt or "córdoba" in txt:
        if "todo el país" not in txt and "todo el pais" not in txt:
            return "Córdoba"
    if "banco santa fe" in ent or "alto rosario" in txt or "rosario" in txt:
        if "todo el país" not in txt and "todo el pais" not in txt:
            return "Santa Fe"
    if "banco mendoza" in ent or "mendoza" in txt:
        if "todo el país" not in txt and "todo el pais" not in txt:
            return "Mendoza"
    if "caba" in txt or "capital federal" in txt or "amba" in txt:
        if "gba" in txt or "amba" in txt:
            return "CABA y GBA"
        return "CABA"
    if "gba" in txt or "gran buenos aires" in txt or "unicenter" in txt:
        return "GBA"

    return "Todo el país"

def inferir_acumulable(vigencia: str, detalle_acum: str, estado_actual: str) -> str:
    txt = f"{estado_actual} {detalle_acum} {vigencia}".lower()

    # No tocar si ya es claro
    if estado_actual in ("Acumulable", "No acumulable"):
        return estado_actual
    if "acumulable ·" in (estado_actual or "").lower():
        return "Acumulable"

    if any(k in txt for k in ["no acumulable", "no es acumulable", "no combinable", "excluye otras promociones"]):
        return "No acumulable"
    if any(k in txt for k in ["acumulable con", "se acumula", "acumulable"]):
        return "Acumulable"
    return "Condicional"

rows = run_sql("""
    SELECT id, entidad, comercio, vigencia_detalle, zona_geografica, estado_acumulable, detalle_acumulable
    FROM promociones
    WHERE activa = 1
""")["rows"]

updates = []
conteo_zonas = {}
conteo_acum = {}

for r in rows:
    pid = val(r[0])
    entidad = val(r[1]) or ""
    comercio = val(r[2]) or ""
    vigencia = val(r[3]) or ""
    zona_act = val(r[4]) or "Todo el país"
    acum_act = val(r[5]) or "Ver requisitos"
    det_acum = val(r[6]) or ""

    nueva_zona = inferir_zona(entidad, comercio, vigencia, zona_act)
    nuevo_acum = inferir_acumulable(vigencia, det_acum, acum_act)

    conteo_zonas[nueva_zona] = conteo_zonas.get(nueva_zona, 0) + 1
    conteo_acum[nuevo_acum] = conteo_acum.get(nuevo_acum, 0) + 1

    if nueva_zona != zona_act or nuevo_acum != acum_act:
        updates.append((pid, nueva_zona, nuevo_acum))

print(f"Promos activas evaluadas: {len(rows)} | A actualizar: {len(updates)}")

# Ejecutar en lotes de 100
for i in range(0, len(updates), 100):
    batch = updates[i:i+100]
    reqs = []
    for pid, nz, na in batch:
        reqs.append({
            "type": "execute",
            "stmt": {
                "sql": "UPDATE promociones SET zona_geografica = ?, estado_acumulable = ? WHERE id = ?",
                "args": [
                    {"type": "text", "value": nz},
                    {"type": "text", "value": na},
                    {"type": "integer", "value": str(pid)},
                ],
            },
        })
    reqs.append({"type": "close"})
    resp = requests.post(endpoint, headers=headers, json={"requests": reqs}, timeout=45)
    resp.raise_for_status()

print("\n-- Nuevas zonas en Turso --")
for k, v in sorted(conteo_zonas.items(), key=lambda x: -x[1]):
    print(f"  {k!r}: {v}")

print("\n-- Nuevo estado_acumulable en Turso --")
for k, v in sorted(conteo_acum.items(), key=lambda x: -x[1]):
    print(f"  {k!r}: {v}")
