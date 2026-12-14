import sqlite3
import re
from datetime import datetime
from typing import Optional, List
from fastapi import FastAPI, HTTPException, Query
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

DB_PATH = "promos_bancarias.db"

app = FastAPI(
    title="Paseo de Beneficios API",
    description="API REST para consulta de promociones bancarias, simulador de ahorro real y reportes comunitarios (Web, Android e iOS).",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

class ReporteIn(BaseModel):
    motivo: str

def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def calcular_ahorro(porcentaje: float, tope: float, monto: float):
    if monto <= 0 or porcentaje <= 0:
        return 0.0, float(monto)
    bruto = monto * (porcentaje / 100.0)
    reintegro = min(bruto, tope) if tope > 0 else bruto
    neto = max(float(monto) - reintegro, 0.0)
    return round(reintegro, 2), round(neto, 2)

@app.get("/health")
def health_check():
    conn = get_db()
    cur = conn.cursor()
    total_activas = cur.execute(
        "SELECT COUNT(*) FROM promociones WHERE activa = 1 AND COALESCE(estado_auditoria, 'Verificada') != 'Vencida'"
    ).fetchone()[0]
    meta = cur.execute(
        "SELECT fecha_hora, fuentes_ok, fuentes_total FROM metadata_actualizacion ORDER BY id DESC LIMIT 1"
    ).fetchone()
    conn.close()
    return {
        "status": "ok",
        "promos_vigentes": total_activas,
        "ultima_auditoria": dict(meta) if meta else None,
    }

@app.get("/promos")
def listar_promociones(
    entidades: Optional[str] = Query(None, description="Entidades separadas por coma, ej: Banco Macro,BBVA"),
    rubro: Optional[str] = Query(None, description="Rubro exacto, ej: Supermercados, Gastronomía"),
    dia: Optional[str] = Query(None, description="Día puntual, ej: Miércoles, Domingo"),
    zona: Optional[str] = Query(None, description="Zona geográfica, ej: AMBA"),
    solo_verificadas: bool = Query(False, description="Excluir promociones en revisión"),
    monto_simulador: float = Query(0.0, ge=0, description="Monto de compra para calcular reintegro real en pesos"),
):
    conn = get_db()
    cur = conn.cursor()
    rows = cur.execute(
        "SELECT * FROM promociones WHERE activa = 1 AND COALESCE(estado_auditoria, 'Verificada') != 'Vencida'"
    ).fetchall()
    conn.close()

    ent_list = [e.strip().lower() for e in entidades.split(",") if e.strip()] if entidades else []
    resultados = []

    for r in rows:
        item = dict(r)
        if solo_verificadas and item.get("estado_auditoria") != "Verificada":
            continue
        if ent_list and item["entidad"].lower() not in ent_list:
            continue
        if rubro and rubro.lower() != "todos" and item["rubro"].lower() != rubro.lower():
            continue
        if dia and dia.lower() != "todos los días":
            if not re.search(rf"\b{re.escape(dia)}\b", str(item.get("dias_semana", "")), flags=re.I):
                continue
        if zona and zona.lower() != "todo el país":
            z_item = str(item.get("zona_geografica", "Todo el país")).lower()
            if z_item != "todo el país" and zona.lower() not in z_item:
                continue

        ahorro, neto = calcular_ahorro(
            float(item.get("porcentaje") or 0),
            float(item.get("tope_reintegro") or 0),
            monto_simulador,
        )
        item["ahorro_simulado"] = ahorro
        item["neto_simulado"] = neto
        resultados.append(item)

    if monto_simulador > 0:
        resultados.sort(key=lambda x: (x["ahorro_simulado"], x["porcentaje"]), reverse=True)
    else:
        resultados.sort(key=lambda x: (x["porcentaje"], x["tope_reintegro"]), reverse=True)

    return {"total": len(resultados), "items": resultados}

@app.post("/promos/{promo_id}/reportar")
def reportar_promocion(promo_id: int, payload: ReporteIn):
    motivos_validos = {"Ya venció", "No aplicó en el local", "Cambió el tope o día"}
    if payload.motivo not in motivos_validos:
        raise HTTPException(status_code=400, detail=f"Motivo inválido. Usar uno de: {sorted(motivos_validos)}")

    conn = get_db()
    cur = conn.cursor()
    existe = cur.execute("SELECT id, reportes_count FROM promociones WHERE id = ?", (promo_id,)).fetchone()
    if not existe:
        conn.close()
        raise HTTPException(status_code=404, detail="Promoción no encontrada")

    ahora = datetime.now().strftime("%d/%m/%Y %H:%M")
    cur.execute(
        "INSERT INTO reportes_usuarios (promo_id, motivo, fecha_hora) VALUES (?, ?, ?)",
        (promo_id, payload.motivo, ahora),
    )
    cur.execute(
        "UPDATE promociones SET reportes_count = COALESCE(reportes_count, 0) + 1 WHERE id = ?",
        (promo_id,),
    )
    cur.execute(
        "UPDATE promociones SET estado_auditoria = 'En revisión' WHERE id = ? AND COALESCE(reportes_count, 0) >= 2",
        (promo_id,),
    )
    conn.commit()
    nuevo_estado = cur.execute(
        "SELECT reportes_count, estado_auditoria FROM promociones WHERE id = ?", (promo_id,)
    ).fetchone()
    conn.close()

    return {
        "ok": True,
        "promo_id": promo_id,
        "reportes_count": nuevo_estado["reportes_count"],
        "estado_auditoria": nuevo_estado["estado_auditoria"],
    }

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
        if dia and not re.search(rf"\b{re.escape(dia)}\b", str(item.get("dias_semana", "")), flags=re.I):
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

@app.get("/", include_in_schema=False)
def serve_root():
    return FileResponse("mobile_pwa/index.html")

@app.get("/manifest.json", include_in_schema=False)
def serve_manifest():
    return FileResponse("mobile_pwa/manifest.json", media_type="application/manifest+json")

@app.get("/service-worker.js", include_in_schema=False)
def serve_sw():
    return FileResponse("mobile_pwa/service-worker.js", media_type="application/javascript")

@app.get("/icon.svg", include_in_schema=False)
def serve_icon():
    return FileResponse("mobile_pwa/icon.svg", media_type="image/svg+xml")

app.mount("/pwa", StaticFiles(directory="mobile_pwa"), name="pwa")

