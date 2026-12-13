import py_compile

with open("api_promos.py", "r", encoding="utf-8") as f:
    code = f.read()

if "StaticFiles" not in code:
    code = code.replace(
        "from fastapi import FastAPI, HTTPException, Query",
        "from fastapi import FastAPI, HTTPException, Query\nfrom fastapi.staticfiles import StaticFiles\nfrom fastapi.responses import FileResponse",
        1
    )

endpoint_combos = '''
@app.get("/combos")
def listar_combos(dia: Optional[str] = Query(None, description="Día de la semana, ej: Domingo")):
    conn = get_db()
    cur = conn.cursor()
    rows = cur.execute(
        "SELECT * FROM promociones WHERE activa = 1 AND COALESCE(estado_auditoria, 'Verificada') = 'Verificada' AND porcentaje > 0"
    ).fetchall()
    conn.close()

    validas = []
    for r in rows:
        item = dict(r)
        if str(item.get("estado_acumulable", "")).startswith("No acumulable"):
            continue
        if dia and not re.search(rf"\\b{re.escape(dia)}\\b", str(item.get("dias_semana", "")), flags=re.I):
            continue
        validas.append(item)

    billeteras = {"MODO", "Mercado Pago", "Personal Pay", "Ualá", "Naranja X", "Cuenta DNI", "Buepp"}
    combos = []
    vistas = set()
    for i in range(len(validas)):
        for j in range(i + 1, len(validas)):
            a, b = validas[i], validas[j]
            if a["entidad"] == b["entidad"] or a["rubro"] != b["rubro"]:
                continue
            if (a["entidad"] in billeteras) == (b["entidad"] in billeteras):
                continue
            coms_a = {c.strip().lower() for c in str(a["comercio"]).split("/") if c.strip()}
            coms_b = {c.strip().lower() for c in str(b["comercio"]).split("/") if c.strip()}
            comun = coms_a.intersection(coms_b)
            if not comun:
                continue
            com_nombre = sorted(comun)[0].title()
            clave = tuple(sorted([a["entidad"], b["entidad"]]) + [com_nombre])
            if clave in vistas:
                continue
            vistas.add(clave)
            combos.append({
                "comercio": com_nombre,
                "rubro": a["rubro"],
                "entidad_1": a["entidad"],
                "porcentaje_1": int(a["porcentaje"]),
                "entidad_2": b["entidad"],
                "porcentaje_2": int(b["porcentaje"]),
                "porcentaje_combinado": int(a["porcentaje"]) + int(b["porcentaje"]),
                "paso_1": a.get("rail_pago") or a["medio_pago"],
                "paso_2": b.get("rail_pago") or b["medio_pago"],
            })

    return {"total": len(combos), "items": combos[:10]}

@app.get("/app")
def servir_pwa():
    return FileResponse("mobile_pwa/index.html")

app.mount("/pwa", StaticFiles(directory="mobile_pwa"), name="pwa")
'''

if '@app.get("/combos")' not in code:
    code = code.rstrip() + "\n" + endpoint_combos + "\n"

with open("api_promos.py", "w", encoding="utf-8") as f:
    f.write(code)

py_compile.compile("api_promos.py", doraise=True)
print("✅ Endpoints /combos y /app (PWA) agregados a api_promos.py.")
