import argparse
import json
import os
import re
import sys
import urllib.request
from datetime import datetime
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import actualizar_promos_turso as apt

CANDIDATAS_PATH = Path("data/mp_hub_candidatas.json")

RUBRO_MAP = {
    "Súper": "Supermercados",
    "Combustible": "Combustibles",
    "Salud": "Salud",
    "Educación": "Educación",
    "Viajes": "Viajes",
    "Restaurantes": "Gastronomía",
}

CANAL_MAP = {
    "in-store": "Solo presencial en local",
    "online": "Solo online",
    "consultar": "Consultar en app Mercado Pago",
}

DIAS_LARGO_MAP = {
    "Lun": "Lunes",
    "Mar": "Martes",
    "Mié": "Miércoles",
    "Jue": "Jueves",
    "Vie": "Viernes",
    "Sáb": "Sábado",
    "Dom": "Domingo",
}


_RE_HASTA_ISO = re.compile(r"(\bHasta\s+)(\d{4}-\d{2}-\d{2})\b", flags=re.IGNORECASE)


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", (s or "").lower())


def resolver_vigencia_detalle_update(
    vig_existente: object,
    fecha_fin_nueva: object,
) -> tuple[str, bool]:
    """
    Resuelve `vigencia_detalle` para UPDATE preservando textos curados:
      - Si está vacía y `fecha_fin_nueva` es ISO válida -> 'Hasta <fecha_fin>' (cambiada=True).
      - Si contiene 'Hasta YYYY-MM-DD' distinta a `fecha_fin_nueva` (ISO válida) ->
        actualiza solo esa fecha preservando el resto del texto (cambiada=True).
      - Si fue curada sin patrón 'Hasta YYYY-MM-DD' o `fecha_fin_nueva` es vacía ->
        la conserva intacta (cambiada=False).
    """
    ex = str(vig_existente or "").strip()
    ff = apt.validar_fecha_iso_estricta(fecha_fin_nueva)
    if not ex:
        return (f"Hasta {ff}", True) if ff else ("", False)
    if ff:
        m = _RE_HASTA_ISO.search(ex)
        if m and m.group(2) != ff:
            actualizada = _RE_HASTA_ISO.sub(rf"\g<1>{ff}", ex, count=1)
            return actualizada, actualizada != ex
    return ex, False


def _expand_dias(dias: str) -> str:
    if not dias or dias == "Todos los días":
        return dias or "Consultar"
    parts = [p.strip() for p in dias.split(",")]
    return ", ".join(DIAS_LARGO_MAP.get(p, p) for p in parts)


def _turso_exec(statements: list[dict]) -> list[dict]:
    raw_url = os.environ.get("TURSO_DATABASE_URL", "").strip()
    url = apt._turso_pipeline_url(raw_url) if raw_url else ""
    token = os.environ.get("TURSO_AUTH_TOKEN", "").strip()
    if not url or not token:
        raise RuntimeError("Faltan TURSO_DATABASE_URL / TURSO_AUTH_TOKEN en el entorno")

    requests_payload = [{"type": "execute", "stmt": st} for st in statements]
    requests_payload.append({"type": "close"})

    req = urllib.request.Request(
        url,
        data=json.dumps({"requests": requests_payload}).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=apt.TURSO_TIMEOUT_SECONDS) as resp:
        payload = json.loads(resp.read().decode("utf-8"))

    results = []
    for item in payload.get("results", []):
        if item.get("type") == "error":
            raise RuntimeError(f"Error Turso: {item.get('error')}")
        if item.get("type") == "ok":
            res = item.get("response", {}).get("result", {})
            cols = [c.get("name") for c in res.get("cols", [])]
            rows = []
            for r in res.get("rows", []):
                rows.append({cols[i]: apt._turso_decode_value(r[i]) for i in range(len(cols))})
            results.append({"cols": cols, "rows": rows})
    return results


def main():
    parser = argparse.ArgumentParser(description="Sync MP infinity-slots candidates to Turso")
    parser.add_argument("--apply", action="store_true", help="Ejecuta INSERT/UPDATE en Turso (por defecto dry-run)")
    parser.add_argument("--limit", type=int, default=0, help="Limita cantidad de candidatas a procesar")
    args = parser.parse_args()

    if not CANDIDATAS_PATH.exists():
        raise FileNotFoundError(f"No existe {CANDIDATAS_PATH}")

    candidatas = json.loads(CANDIDATAS_PATH.read_text(encoding="utf-8"))
    if args.limit > 0:
        candidatas = candidatas[: args.limit]

    existing_res = _turso_exec([{
        "sql": """
            SELECT id, comercio, porcentaje, canal_valido, clave_externa,
                   activa, COALESCE(en_revision, 0) AS en_revision, fuente,
                   vigencia_detalle, fecha_fin
            FROM promociones
            WHERE lower(entidad) LIKE '%mercado pago%'
        """,
        "args": [],
    }])
    existing_rows = existing_res[0]["rows"] if existing_res else []

    by_clave = {}
    by_key = {}
    for row in existing_rows:
        ce = (row.get("clave_externa") or "").strip()
        if ce:
            by_clave[ce] = row
        key = (
            _norm(row.get("comercio") or ""),
            row.get("porcentaje"),
            _norm(row.get("canal_valido") or ""),
        )
        by_key.setdefault(key, []).append(row)

    now_str = datetime.now().strftime("%d/%m/%Y %H:%M")
    to_insert = []
    to_update = []
    protected = []

    for item in candidatas:
        comercio = (item.get("comercio") or "").strip()
        pct = item.get("descuento_pct")
        canal_item = CANAL_MAP.get(item.get("canal"), "Consultar en app Mercado Pago")
        clave = f"mp_hub:{item.get('mp_id')}" if item.get("mp_id") else ""

        match = by_clave.get(clave) if clave else None
        if not match:
            matches = by_key.get((_norm(comercio), pct, _norm(canal_item)), [])
            match = matches[0] if matches else None

        if not match:
            to_insert.append((item, clave))
            continue

        if int(match.get("en_revision") or 0) == 1:
            protected.append((comercio, pct))
            continue

        if not any(pid == match["id"] for pid, _, _, _ in to_update):
            to_update.append((match["id"], item, clave, match.get("vigencia_detalle") or ""))

    print(f"Existentes MP en Turso: {len(existing_rows)}")
    print(f"Modo: {'APPLY' if args.apply else 'DRY-RUN'}")
    print(f"Candidatas evaluadas: {len(candidatas)}")
    print(f"  - A insertar: {len(to_insert)}")
    print(f"  - A actualizar (en_revision=0): {len(to_update)}")
    print(f"  - Protegidas (en_revision=1): {len(protected)}")

    if not args.apply:
        print("\nMuestra a insertar (hasta 8):")
        for x, _ in to_insert[:8]:
            print(f"  + {x['comercio']} | {x['descuento_pct']}% | {RUBRO_MAP.get(x['categoria'], x['categoria'])} | {CANAL_MAP.get(x['canal'], x['canal'])} | hasta {x['fecha_fin']}")
        if to_update:
            print("\nMuestra a actualizar (hasta 5):")
            for pid, x, _, _ in to_update[:5]:
                print(f"  ~ id={pid} | {x['comercio']} | {x['descuento_pct']}% | hasta {x['fecha_fin']}")
        return

    stmts = []
    for item, clave in to_insert:
        rubro = RUBRO_MAP.get(item.get("categoria"), item.get("categoria") or "Otros")
        canal = CANAL_MAP.get(item.get("canal"), "Consultar en app Mercado Pago")
        dias = _expand_dias(item.get("dias") or "")
        vigencia = f"Hasta {item.get('fecha_fin')}" if item.get("fecha_fin") else "Consultar vigencia en app"

        stmts.append({
            "sql": """
                INSERT INTO promociones (
                    entidad, tipo_entidad, segmento, rubro, comercio,
                    dias_semana, porcentaje, tope_reintegro, frecuencia_tope,
                    medio_pago, cuotas_sin_interes, vigencia_detalle,
                    fuente, activa, ultima_actualizacion, zona_geografica,
                    canal_valido, rail_pago, url_fuente, fecha_fin,
                    en_revision, clave_externa
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 0, 'Consultar en app', 'Dinero en Cuenta / QR MP', 0, ?, ?, 1, ?, 'Todo el país', ?, ?, ?, ?, 0, ?)
            """,
            "args": [
                apt._turso_encode_arg(v) for v in (
                    "Mercado Pago",
                    "Billetera",
                    "Billetera Virtual",
                    rubro,
                    item.get("comercio"),
                    dias,
                    item.get("descuento_pct"),
                    vigencia,
                    "mp_infinity_slots",
                    now_str,
                    canal,
                    "QR o pago directo desde la app oficial Mercado Pago",
                    "https://www.mercadopago.com.ar/beneficios",
                    item.get("fecha_fin") or "",
                    clave,
                )
            ],
        })

    for pid, item, clave, vig_existente in to_update:
        rubro = RUBRO_MAP.get(item.get("categoria"), item.get("categoria") or "Otros")
        canal = CANAL_MAP.get(item.get("canal"), "Consultar en app Mercado Pago")
        dias = _expand_dias(item.get("dias") or "")
        fecha_fin_raw = (item.get("fecha_fin") or "").strip()
        fecha_fin_iso = apt.validar_fecha_iso_estricta(fecha_fin_raw) or ""
        vig_existente_limpia = str(vig_existente or "").strip()
        vig_resuelta, vig_debe_actualizar = resolver_vigencia_detalle_update(
            vig_existente_limpia,
            fecha_fin_iso,
        )
        vig_si_vacia = f"Hasta {fecha_fin_iso}" if fecha_fin_iso else ""
        stmts.append({
            "sql": """
                UPDATE promociones
                SET tipo_entidad = 'Billetera',
                    rubro = COALESCE(NULLIF(rubro, ''), ?),
                    dias_semana = CASE
                        WHEN TRIM(COALESCE(dias_semana, '')) IN ('', 'Consultar') THEN COALESCE(NULLIF(?, ''), dias_semana)
                        ELSE dias_semana
                    END,
                    vigencia_detalle = CASE
                        WHEN TRIM(COALESCE(vigencia_detalle, '')) = '' AND ? != '' THEN ?
                        WHEN ? = 1 AND TRIM(COALESCE(vigencia_detalle, '')) = ? THEN ?
                        WHEN ? != '' AND COALESCE(fecha_fin, '') != '' AND fecha_fin != ?
                             AND instr(vigencia_detalle, 'Hasta ' || fecha_fin) > 0
                        THEN replace(vigencia_detalle, 'Hasta ' || fecha_fin, 'Hasta ' || ?)
                        ELSE vigencia_detalle
                    END,
                    canal_valido = COALESCE(NULLIF(canal_valido, ''), ?),
                    fecha_fin = COALESCE(NULLIF(?, ''), fecha_fin),
                    ultima_actualizacion = ?,
                    activa = 1,
                    clave_externa = COALESCE(NULLIF(clave_externa, ''), ?)
                WHERE id = ? AND COALESCE(en_revision, 0) = 0
            """,
            "args": [
                apt._turso_encode_arg(v) for v in (
                    rubro,
                    dias,
                    vig_si_vacia,
                    vig_si_vacia,
                    1 if vig_debe_actualizar else 0,
                    vig_existente_limpia,
                    vig_resuelta,
                    fecha_fin_iso,
                    fecha_fin_iso,
                    fecha_fin_iso,
                    canal,
                    fecha_fin_raw,
                    now_str,
                    clave,
                    pid,
                )
            ],
        })

    for i in range(0, len(stmts), 50):
        _turso_exec(stmts[i : i + 50])

    print(f"Listo: {len(to_insert)} inserts + {len(to_update)} updates ejecutados.")


if __name__ == "__main__":
    main()
