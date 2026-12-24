import argparse
import json
import os
from pathlib import Path
import requests

INPUT_PATH = Path("data/payway_promos_normalizadas.json")
CLEAN_PATH = Path("data/payway_promos_limpias.json")

BANCOS_VALIDOS = {
    "Banco Galicia",
    "Banco Galicia (Éminent)",
    "Banco Macro",
    "Banco Santander",
    "BBVA",
    "Banco Nación",
    "ICBC",
    "Banco Ciudad",
    "Banco Provincia",
    "MODO",
}

def filtrar_limpias(items: list[dict]) -> list[dict]:
    limpias = []
    for it in items:
        comercio = (it.get("comercio") or "").strip()
        banco = (it.get("banco") or "").strip()
        resumen = (it.get("resumen_corto") or "").lower()
        tiene_beneficio = bool(it.get("porcentaje_off") or it.get("cuotas_sin_interes"))
        es_shopping = "shopping" in comercio.lower() or "alcorta" in comercio.lower() or "palermo" in comercio.lower() or "bullrich" in comercio.lower() or "rosario" in comercio.lower()

        # Descarta fichas de producto sin promo real (ej. Pengüin)
        if comercio.lower() in {"pengüin", "penguin", "desiderata"} and not tiene_beneficio:
            continue

        if tiene_beneficio or (es_shopping and banco in BANCOS_VALIDOS and "promo payway" in resumen):
            if not tiene_beneficio and banco in BANCOS_VALIDOS:
                it = {**it, "resumen_corto": f"{banco}: Beneficio especial / cuotas en shopping"[:80]}
            limpias.append(it)
    return limpias

def normalizar_url_turso(url: str) -> str:
    url = url.strip().rstrip("/")
    if url.startswith("libsql://"):
        url = "https://" + url[len("libsql://"):]
    return url

def arg_sql(kind: str, val):
    if val is None or kind == "null":
        return {"type": "null"}
    if kind == "integer":
        return {"type": "integer", "value": str(int(val))}
    if kind == "float":
        return {"type": "float", "value": float(val)}
    return {"type": "text", "value": str(val)}

def push_turso(items: list[dict], table: str) -> None:
    db_url = os.getenv("TURSO_DATABASE_URL") or os.getenv("LIBSQL_URL")
    token = os.getenv("TURSO_AUTH_TOKEN") or os.getenv("LIBSQL_AUTH_TOKEN")
    if not db_url or not token:
        raise SystemExit("Faltan TURSO_DATABASE_URL y/o TURSO_AUTH_TOKEN en el entorno.")

    endpoint = f"{normalizar_url_turso(db_url)}/v2/pipeline"
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    }

    create_sql = f"""
    CREATE TABLE IF NOT EXISTS {table} (
        id_externo TEXT PRIMARY KEY,
        comercio TEXT NOT NULL,
        banco TEXT NOT NULL,
        segmento TEXT,
        canal_pago TEXT,
        porcentaje_off REAL,
        cuotas_sin_interes INTEGER,
        tope_texto TEXT,
        acumulable INTEGER,
        vigencia_texto TEXT,
        rubro TEXT,
        zonas_json TEXT,
        url TEXT,
        resumen_corto TEXT,
        actualizado_en TEXT
    )
    """

    upsert_sql = f"""
    INSERT INTO {table} (
        id_externo, comercio, banco, segmento, canal_pago,
        porcentaje_off, cuotas_sin_interes, tope_texto, acumulable,
        vigencia_texto, rubro, zonas_json, url, resumen_corto, actualizado_en
    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now'))
    ON CONFLICT(id_externo) DO UPDATE SET
        comercio = excluded.comercio,
        banco = excluded.banco,
        segmento = excluded.segmento,
        canal_pago = excluded.canal_pago,
        porcentaje_off = excluded.porcentaje_off,
        cuotas_sin_interes = excluded.cuotas_sin_interes,
        tope_texto = excluded.tope_texto,
        acumulable = excluded.acumulable,
        vigencia_texto = excluded.vigencia_texto,
        rubro = excluded.rubro,
        zonas_json = excluded.zonas_json,
        url = excluded.url,
        resumen_corto = excluded.resumen_corto,
        actualizado_en = datetime('now')
    """

    reqs = [{"type": "execute", "stmt": {"sql": create_sql}}]

    for it in items:
        acum = None if it.get("acumulable") is None else (1 if it.get("acumulable") else 0)
        off_val = it.get("porcentaje_off")
        cuotas_val = it.get("cuotas_sin_interes")

        args = [
            arg_sql("text", it["id_externo"]),
            arg_sql("text", it["comercio"]),
            arg_sql("text", it["banco"]),
            arg_sql("text" if it.get("segmento") else "null", it.get("segmento")),
            arg_sql("text", it.get("canal_pago") or "Payway"),
            arg_sql("float" if off_val is not None else "null", off_val),
            arg_sql("integer" if cuotas_val is not None else "null", cuotas_val),
            arg_sql("text" if it.get("tope_texto") else "null", it.get("tope_texto")),
            arg_sql("integer" if acum is not None else "null", acum),
            arg_sql("text" if it.get("vigencia_texto") else "null", it.get("vigencia_texto")),
            arg_sql("text", it.get("rubro") or "Indumentaria"),
            arg_sql("text", json.dumps(it.get("zonas") or ["NACIONAL"], ensure_ascii=False)),
            arg_sql("text", it.get("url") or ""),
            arg_sql("text", it.get("resumen_corto") or ""),
        ]
        reqs.append({"type": "execute", "stmt": {"sql": upsert_sql, "args": args}})

    reqs.append({"type": "close"})

    resp = requests.post(endpoint, headers=headers, json={"requests": reqs}, timeout=30)
    if resp.status_code >= 400:
        print("TURSO ERROR BODY:", resp.text[:1000])
        resp.raise_for_status()
    print(f"Upsert OK en Turso ({table}): {len(items)} promos.")

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--push-turso", action="store_true")
    parser.add_argument("--table", default="promos_payway")
    args = parser.parse_args()

    items = json.loads(INPUT_PATH.read_text(encoding="utf-8"))
    limpias = filtrar_limpias(items)
    CLEAN_PATH.write_text(json.dumps(limpias, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"Limpios: {len(limpias)} / {len(items)} -> {CLEAN_PATH}")
    for p in limpias:
        print(f"  - {p['comercio']} | {p['banco']} | {p['resumen_corto']}")

    if args.push_turso:
        push_turso(limpias, args.table)

if __name__ == "__main__":
    main()
