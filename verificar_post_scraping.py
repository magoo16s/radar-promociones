#!/usr/bin/env python3
"""
Verificación post-scraping todo-en-uno para Radar de Promociones.
Valida:
  1. (Opcional) POST /cache/clear en Render
  2. Turso: activas, en_revision=1, bajas auditadas y conteo por entidad
  3. GET /health
  4. GET /promos: paridad exacta vs Turso (total, entidades, duplicados, IDs)
  5. GET /combos: HTTP 200 y total > 0
"""

from __future__ import annotations

import argparse
import gzip
import json
import os
import sys
import time
import urllib.error
import urllib.request
from collections import Counter
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

DEFAULT_BASE_URL = "https://radar-promociones.onrender.com"


def cargar_dotenv(env_path: Path) -> None:
    if not env_path.is_file():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        os.environ.setdefault(key, value)


def http_json(
    url: str,
    method: str = "GET",
    timeout: int = 60,
    retries: int = 3,
) -> tuple[int, dict | list]:
    last_exc: Exception | None = None
    for intento in range(1, retries + 1):
        try:
            req = urllib.request.Request(
                url,
                method=method,
                headers={
                    "User-Agent": "radar-promociones-verify/1.0",
                    "Accept-Encoding": "gzip",
                },
            )
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                status = resp.status
                raw_bytes = resp.read()
                if str(resp.headers.get("Content-Encoding", "")).lower() == "gzip":
                    raw_bytes = gzip.decompress(raw_bytes)
                body = raw_bytes.decode("utf-8")
                return status, json.loads(body)
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError) as exc:
            last_exc = exc
            if intento < retries:
                time.sleep(3 * intento)
    raise RuntimeError(f"Error consultando {method} {url}: {last_exc}")


def verificar_turso() -> dict:
    import actualizar_promos_turso as apt

    turso_url = os.environ.get("TURSO_DATABASE_URL", "").strip()
    turso_token = os.environ.get("TURSO_AUTH_TOKEN", "").strip()
    if not turso_url or not turso_token:
        raise RuntimeError("Faltan TURSO_DATABASE_URL o TURSO_AUTH_TOKEN (revisá .env).")

    pipeline_url = apt._turso_pipeline_url(turso_url)

    resumen = apt.turso_query(
        pipeline_url,
        turso_token,
        """
        SELECT
            SUM(CASE WHEN COALESCE(activa, 0) = 1 THEN 1 ELSE 0 END) AS activas,
            SUM(CASE WHEN COALESCE(activa, 0) = 1 AND COALESCE(en_revision, 0) = 1 THEN 1 ELSE 0 END) AS en_rev,
            SUM(CASE WHEN COALESCE(activa, 0) = 0
                      AND LOWER(TRIM(COALESCE(estado_auditoria, ''))) != 'verificada'
                     THEN 1 ELSE 0 END) AS bajas
        FROM promociones
        """,
    )[0]

    visibles_rows = apt.turso_query(
        pipeline_url,
        turso_token,
        """
        SELECT id, TRIM(entidad) AS entidad
        FROM promociones
        WHERE COALESCE(activa, 0) = 1
          AND COALESCE(en_revision, 0) = 0
          AND COALESCE(estado_auditoria, 'Verificada') != 'Vencida'
        """,
    )

    por_entidad = Counter(str(r["entidad"]).strip() for r in visibles_rows)
    ids_visibles = {int(r["id"]) for r in visibles_rows if r.get("id") is not None}

    return {
        "activas": int(resumen.get("activas") or 0),
        "en_rev": int(resumen.get("en_rev") or 0),
        "bajas": int(resumen.get("bajas") or 0),
        "visibles_count": len(visibles_rows),
        "por_entidad": dict(por_entidad),
        "ids_visibles": ids_visibles,
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Verifica Turso, /health, /promos y /combos en una sola corrida."
    )
    parser.add_argument(
        "--base-url",
        default=os.environ.get("RADAR_BASE_URL", DEFAULT_BASE_URL),
        help="URL base de la API en Render.",
    )
    parser.add_argument(
        "--clear-cache",
        action="store_true",
        help="Ejecuta POST /cache/clear antes de validar los endpoints.",
    )
    parser.add_argument(
        "--allow-en-revision",
        action="store_true",
        help="No marca fallo si existen filas activas con en_revision=1.",
    )
    args = parser.parse_args()

    cargar_dotenv(BASE_DIR / ".env")
    base_url = args.base_url.rstrip("/")
    errores: list[str] = []

    print(f"=== Verificación post-scraping ({base_url}) ===")

    # 1. Limpieza opcional de caché
    if args.clear_cache:
        try:
            st, data = http_json(f"{base_url}/cache/clear", method="POST")
            print(f"[CACHE]  HTTP {st} | {data}")
            if st != 200 or not (isinstance(data, dict) and data.get("cache_cleared")):
                errores.append("cache_clear_failed")
        except Exception as exc:
            print(f"[FAIL]   /cache/clear: {exc}")
            errores.append(f"cache_clear={exc}")

    # 2. Turso
    turso: dict | None = None
    try:
        turso = verificar_turso()
        print(
            f"[TURSO]  activas={turso['activas']} | en_revision={turso['en_rev']} | "
            f"bajas={turso['bajas']} | esperadas_en_api={turso['visibles_count']}"
        )
        if turso["en_rev"] > 0 and not args.allow_en_revision:
            errores.append(f"turso_en_revision={turso['en_rev']}")
    except Exception as exc:
        print(f"[FAIL]   Turso: {exc}")
        errores.append(f"turso={exc}")

    # 3. /health
    try:
        st, data = http_json(f"{base_url}/health")
        ok = st == 200 and isinstance(data, dict) and data.get("status") == "ok"
        print(f"[HEALTH] HTTP {st} | {data}")
        if not ok:
            errores.append(f"health_status={st}")
    except Exception as exc:
        print(f"[FAIL]   /health: {exc}")
        errores.append(f"health={exc}")

    # 4. /promos
    try:
        st, raw = http_json(f"{base_url}/promos")
        items = raw.get("items", raw.get("promos", [])) if isinstance(raw, dict) else raw
        if not isinstance(items, list):
            raise RuntimeError(f"Formato inesperado en /promos: {type(items)}")

        ids_list = [int(r["id"]) for r in items if isinstance(r, dict) and r.get("id") is not None]
        ids_set = set(ids_list)
        dupes = len(ids_list) - len(ids_set)
        api_por_entidad = dict(Counter(str(r.get("entidad", "")).strip() for r in items if isinstance(r, dict)))

        print(f"[PROMOS] HTTP {st} | total={len(items)} | dupes={dupes}")
        if st != 200:
            errores.append(f"promos_http={st}")
        if dupes > 0:
            errores.append(f"promos_dupes={dupes}")

        if turso is not None:
            faltan = sorted(turso["ids_visibles"] - ids_set)
            sobran = sorted(ids_set - turso["ids_visibles"])
            if faltan or sobran:
                errores.append(f"promos_desfase_ids(faltan={len(faltan)}, sobran={len(sobran)})")
                if faltan:
                    print(f"  [DIFF] Faltan en API (muestra): {faltan[:15]}")
                if sobran:
                    print(f"  [DIFF] Sobran en API (muestra): {sobran[:15]}")

            todas_entidades = sorted(set(turso["por_entidad"]) | set(api_por_entidad))
            print("\n  Entidad               | Turso |  API | Diff")
            print("  ----------------------+-------+------+-----")
            for ent in todas_entidades:
                t_cnt = turso["por_entidad"].get(ent, 0)
                a_cnt = api_por_entidad.get(ent, 0)
                diff = a_cnt - t_cnt
                print(f"  {ent:21s} | {t_cnt:5d} | {a_cnt:4d} | {diff:+4d}")
                if diff != 0:
                    errores.append(f"entidad_{ent}={diff:+d}")
    except Exception as exc:
        print(f"[FAIL]   /promos: {exc}")
        errores.append(f"promos={exc}")

    # 5. /combos (el servicio ya está despierto y con /promos en caché: timeout acotado para detectar regresiones)
    try:
        t0_combos = time.perf_counter()
        st, data = http_json(f"{base_url}/combos", timeout=25, retries=2)
        dt_combos = time.perf_counter() - t0_combos
        total_combos = data.get("total", len(data.get("items", []))) if isinstance(data, dict) else len(data)
        print(f"\n[COMBOS] HTTP {st} | total={total_combos} | {dt_combos:.2f}s")
        if st != 200 or int(total_combos) <= 0:
            errores.append(f"combos_invalid(http={st}, total={total_combos})")
    except Exception as exc:
        print(f"[FAIL]   /combos: {exc}")
        errores.append(f"combos={exc}")

    if errores:
        print(f"\n[FAIL] Chequeo con desvíos: {', '.join(errores)}")
        return 1

    print("\n[OK] Turso, /health, /promos y /combos verificados sin desvíos.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
