import os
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

# Orden importante: primero localidades específicas, después provincias/regiones
LOCALIDADES_Y_ZONAS = [
    # Costa Atlántica / PBA interior
    ("Mar del Plata", ["mar del plata", "mdp", "batan", "batán"]),
    ("Pinamar / Cariló", ["pinamar", "carilo", "cariló", "ostende", "valeria del mar"]),
    ("Villa Gesell", ["villa gesell", "gesell", "mar de las pampas", "mar azul"]),
    ("Necochea / Miramar", ["necochea", "miramar"]),
    ("Partido de la Costa", ["san bernardo", "santa teresita", "mar de ajo", "mar de ajó", "san clemente", "costa del este"]),
    ("La Plata", ["la plata"]),
    ("Tandil", ["tandil"]),
    ("Bahía Blanca", ["bahía blanca", "bahia blanca"]),
    ("Tigre / Nordelta", ["nordelta", "tigre", "remanso"]),
    ("Pilar", ["pilar"]),

    # Patagonia / Turismo
    ("Bariloche", ["bariloche", "san carlos de bariloche", "cerro catedral"]),
    ("San Martín de los Andes", ["san martin de los andes", "san martín de los andes", "chapelco"]),
    ("Villa La Angostura", ["villa la angostura", "angostura"]),
    ("El Calafate", ["el calafate", "calafate"]),
    ("Ushuaia", ["ushuaia"]),
    ("Puerto Madryn", ["puerto madryn", "madryn"]),

    # Centro / Cuyo / Norte (localidades clave primero)
    ("Villa Carlos Paz", ["villa carlos paz", "carlos paz"]),
    ("Rosario", ["rosario", "alto rosario"]),
    ("Córdoba Capital", ["cordoba shopping", "córdoba shopping", "nuevocentro", "patio olmos", "córdoba capital", "cordoba capital"]),
    ("Mendoza Capital", ["mendoza plaza", "palmares", "mendoza capital"]),
    ("Salta Capital", ["alto noa", "salta capital"]),
    ("San Miguel de Tucumán", ["san miguel de tucumán", "san miguel de tucuman", "yerba buena"]),

    # Provincias
    ("Río Negro", ["río negro", "rio negro"]),
    ("Neuquén", ["neuquén", "neuquen"]),
    ("Chubut", ["chubut"]),
    ("Santa Cruz", ["santa cruz"]),
    ("Tierra del Fuego", ["tierra del fuego"]),
    ("Mendoza", ["mendoza"]),
    ("Salta", ["salta"]),
    ("Jujuy", ["jujuy"]),
    ("Tucumán", ["tucumán", "tucuman"]),
    ("Santa Fe", ["santa fe"]),
    ("Córdoba", ["córdoba", "cordoba"]),
    ("Entre Ríos", ["entre ríos", "entre rios", "paraná", "parana"]),
    ("Corrientes", ["corrientes"]),
    ("Misiones", ["misiones", "posadas", "iguazú", "iguazu"]),
]

# Mapeo directo para cadenas claramente regionales que no mencionan ciudad en el texto
ZONAS_POR_COMERCIO = {
    "el tunel": "Santa Fe",
    "el túnel": "Santa Fe",
    "supermercado todo": "Bariloche",
    "farmacia general paz": "Córdoba",
    "supermercados petrelli": "CABA y GBA",
    "supermercados todo": "Bariloche",
    "hipertehuelche": "Río Negro",
    "supermercados almacor": "Córdoba",
    "supermercados federal": "CABA y GBA",
    "mayorista nini": "La Plata",
    "farmacias del puente": "Rosario",
    "farmacias farmava": "Mendoza",
    "cooperativa obrera": "Bahía Blanca",
    "granja benedetti": "Santa Fe",
    "atomo": "Mendoza",
    "átomo": "Mendoza",
    "supermercados átomo": "Mendoza",
    "la anónima": "Patagonia",
    "la anonima": "Patagonia",
    "galerías pacífico": "CABA",
    "galerias pacifico": "CABA",
}

def inferir_zona(entidad: str, comercio: str, vigencia: str, zona_actual: str) -> str:

    com_low = str(comercio or "").lower()
    for com_kw, zona_dest in ZONAS_POR_COMERCIO.items():
        if com_kw in com_low:
            return zona_dest
    ent = (entidad or "").lower()
    txt = f"{entidad} {comercio} {vigencia}".lower()

    # 1. Buscar localidad o provincia específica en el texto (salvo que diga explícitamente todo el país)
    es_nacional = "todo el país" in txt or "todo el pais" in txt
    if not es_nacional:
        for etiqueta, keywords in LOCALIDADES_Y_ZONAS:
            if any(k in txt for k in keywords):
                return etiqueta

    # 2. Respetar zonas ya específicas que no sean genéricas
    if zona_actual and zona_actual not in ("Todo el país", ""):
        return zona_actual

    # 3. Reglas por banco/entidad regional
    if "cuenta dni" in ent or "banco provincia" in ent or "bapro" in ent:
        if any(k in txt for k in ["costa atlántica", "costa atlantica", "verano", "balneario"]):
            return "Buenos Aires (Costa)"
        return "CABA, GBA y Prov. de Bs. As."
    if "banco ciudad" in ent:
        return "CABA y GBA"
    if "bancor" in ent or "banco de córdoba" in ent:
        return "Córdoba"
    if "banco santa fe" in ent:
        return "Santa Fe"
    if "banco mendoza" in ent:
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

print("\n-- Zonas / Localidades en Turso --")
for k, v in sorted(conteo_zonas.items(), key=lambda x: -x[1]):
    print(f"  {k!r}: {v}")

print("\n-- Estado acumulable en Turso --")
for k, v in sorted(conteo_acum.items(), key=lambda x: -x[1]):
    print(f"  {k!r}: {v}")
