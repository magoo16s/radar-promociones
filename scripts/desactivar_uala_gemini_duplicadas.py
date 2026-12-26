#!/usr/bin/env python3
"""Desactiva (activa=0) las filas genéricas de Ualá de Gemini sin clave_externa."""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

ROOT_DIR = Path(__file__).resolve().parent.parent
ENV_PATH = ROOT_DIR / ".env"

SELECT_SQL = """
SELECT id, comercio, porcentaje, tope_reintegro, fecha_fin, fuente, clave_externa
FROM promociones
WHERE entidad = 'Ualá'
  AND activa = 1
  AND COALESCE(en_revision, 0) = 0
  AND fuente = 'Actualización Automática Gemini'
  AND (clave_externa IS NULL OR TRIM(clave_externa) = '')
ORDER BY id
"""

UPDATE_SQL = """
UPDATE promociones
SET activa = 0,
    fecha_baja = COALESCE(fecha_baja, ?),
    ultima_actualizacion = ?
WHERE entidad = 'Ualá'
  AND activa = 1
  AND COALESCE(en_revision, 0) = 0
  AND fuente = 'Actualización Automática Gemini'
  AND (clave_externa IS NULL OR TRIM(clave_externa) = '')
"""


def cargar_env(path: Path) -> None:
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        os.environ.setdefault(key.strip(), val.strip().strip('"').strip("'"))


def turso_pipeline(statements: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    raw_url = os.environ.get("TURSO_DATABASE_URL", "").strip()
    token = os.environ.get("TURSO_AUTH_TOKEN", "").strip()
    if not raw_url or not token:
        raise RuntimeError("Faltan TURSO_DATABASE_URL o TURSO_AUTH_TOKEN en el entorno/.env")

    endpoint = raw_url.replace("libsql://", "https://").rstrip("/") + "/v2/pipeline"
    requests_payload = [{"type": "execute", "stmt": s} for s in statements] + [{"type": "close"}]
    req = urllib.request.Request(
        endpoint,
        data=json.dumps({"requests": requests_payload}).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        body = json.loads(resp.read().decode("utf-8"))

    results = body.get("results", [])
    for i, res in enumerate(results):
        if res.get("type") == "error":
            raise RuntimeError(f"Error de Turso en statement[{i}]: {json.dumps(res, ensure_ascii=False)}")
    return results


def main() -> int:
    parser = argparse.ArgumentParser(
        description="DRY-RUN / --apply para desactivar filas genéricas de Ualá (Gemini) sin clave_externa."
    )
    parser.add_argument("--apply", action="store_true", help="Ejecuta el UPDATE en Turso.")
    parser.add_argument(
        "--expected-count",
        type=int,
        default=9,
        help="Cantidad esperada de filas candidatas para habilitar --apply (default: 9).",
    )
    args = parser.parse_args()

    cargar_env(ENV_PATH)

    results = turso_pipeline([{"sql": SELECT_SQL}])
    rows = results[0]["response"]["result"]["rows"]
    candidatas = [[c.get("value") for c in r] for r in rows]

    print(f"Candidatas encontradas: {len(candidatas)} (esperadas: {args.expected_count})")
    for row in candidatas:
        print(
            f"  - id={row[0]} | comercio={row[1]} | pct={row[2]}% | "
            f"tope={row[3]} | fin={row[4] or '-'} | clave={row[6] or '<vacía>'}"
        )

    if not args.apply:
        print("[DRY-RUN] No se modificó Turso. Corré con --apply para desactivarlas.")
        return 0

    if len(candidatas) != args.expected_count:
        print(
            f"[ABORTADO] Se encontraron {len(candidatas)} filas y se esperaban {args.expected_count}. "
            "Revisá antes de aplicar.",
            file=sys.stderr,
        )
        return 1

    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    update_results = turso_pipeline(
        [
            {
                "sql": UPDATE_SQL,
                "args": [
                    {"type": "text", "value": today_str},
                    {"type": "text", "value": now_iso},
                ],
            },
            {"sql": SELECT_SQL},
        ]
    )
    affected = update_results[0]["response"]["result"].get("affected_row_count", 0)
    remaining = len(update_results[1]["response"]["result"]["rows"])
    print(f"[OK] Filas actualizadas: {affected} | Candidatas activas restantes: {remaining}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
