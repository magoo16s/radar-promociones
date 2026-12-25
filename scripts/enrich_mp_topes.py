#!/usr/bin/env python3
"""
Enriquece topes de promociones de Mercado Pago en Turso de forma segura.

Uso:
  - Dry-run (por defecto, sin escribir en Turso):
      .venv/bin/python scripts/enrich_mp_topes.py
      .venv/bin/python scripts/enrich_mp_topes.py --input data/mp_topes.json
  - Aplicar cambios en Turso:
      .venv/bin/python scripts/enrich_mp_topes.py --apply
      .venv/bin/python scripts/enrich_mp_topes.py --input data/mp_topes.json --apply
"""

import argparse
import json
import os
import sys
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import actualizar_promos_turso as apt


# Mapa configurable: id (int) -> cambios a aplicar.
# Campos soportados por entrada:
#   - tope_reintegro (int/float): monto en pesos (0 si sin_tope_confirmado=True)
#   - frecuencia_tope (str, opcional): ej. "Por semana", "Por mes", "Por compra", "Sin tope"
#   - vigencia_detalle (str, opcional): texto actualizado de condiciones/vigencia
#   - sin_tope_confirmado (bool, opcional): si es True fuerza tope_reintegro=0,
#     frecuencia_tope="Sin tope" (si no se indicó otra) y asegura "Sin tope" en vigencia_detalle.
#
# Ejemplo:
# ENRICHMENTS: dict[int, dict[str, Any]] = {
#     1971: {
#         "tope_reintegro": 10000,
#         "frecuencia_tope": "Por semana",
#         "vigencia_detalle": "Hasta 2027-01-01 · Tope $10.000 por semana",
#     },
#     1986: {
#         "tope_reintegro": 4000,
#         "frecuencia_tope": "Por semana",
#     },
#     1985: {
#         "sin_tope_confirmado": True,
#     },
# }
ENRICHMENTS: dict[int, dict[str, Any]] = {}


def _load_dotenv(env_path: Path) -> None:
    """Carga variables desde .env si no están ya definidas en el entorno."""
    if not env_path.is_file():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export "):].strip()
        if "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
            val = val[1:-1]
        if key and key not in os.environ:
            os.environ[key] = val


def _turso_exec(statements: list[dict]) -> list[dict]:
    """Ejecuta un batch de sentencias en Turso usando la misma lógica que sync_mp_hub_turso.py."""
    raw_url = os.environ.get("TURSO_DATABASE_URL", "").strip()
    url = apt._turso_pipeline_url(raw_url) if raw_url else ""
    token = os.environ.get("TURSO_AUTH_TOKEN", "").strip()
    if not url or not token:
        raise RuntimeError("Faltan TURSO_DATABASE_URL / TURSO_AUTH_TOKEN en el entorno o en .env")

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


def _cargar_cambios(input_path: str | None) -> dict[int, dict[str, Any]]:
    if not input_path:
        return {int(k): dict(v) for k, v in ENRICHMENTS.items()}

    p = Path(input_path)
    if not p.is_file():
        raise FileNotFoundError(f"No existe el archivo JSON: {p}")
    raw = json.loads(p.read_text(encoding="utf-8"))
    if isinstance(raw, dict):
        return {int(k): dict(v) for k, v in raw.items()}
    if isinstance(raw, list):
        out: dict[int, dict[str, Any]] = {}
        for entry in raw:
            if not isinstance(entry, dict) or "id" not in entry:
                raise ValueError("Cada elemento de la lista JSON debe ser un dict con clave 'id'.")
            pid = int(entry["id"])
            out[pid] = {k: v for k, v in entry.items() if k != "id"}
        return out
    raise ValueError("El JSON debe ser un objeto {id: {...}} o una lista de objetos con 'id'.")


def _es_entrada_pendiente(cfg: dict[str, Any]) -> bool:
    """Devuelve True si la entrada todavía no tiene tope_reintegro ni sin_tope_confirmado=True."""
    if bool(cfg.get("sin_tope_confirmado", False)):
        return False
    tope_raw = cfg.get("tope_reintegro")
    if tope_raw is None:
        return True
    if isinstance(tope_raw, str) and not tope_raw.strip():
        return True
    return False


def _calcular_nuevo_estado(
    actual: dict[str, Any],
    cfg: dict[str, Any],
    en_revision_objetivo: int,
) -> dict[str, Any]:
    sin_tope = bool(cfg.get("sin_tope_confirmado", False))

    if sin_tope:
        nuevo_tope = 0
    elif "tope_reintegro" in cfg and cfg["tope_reintegro"] is not None:
        nuevo_tope = int(round(float(cfg["tope_reintegro"])))
        if nuevo_tope < 0:
            raise ValueError(f"id={actual['id']}: tope_reintegro no puede ser negativo ({nuevo_tope})")
    else:
        raise ValueError(f"id={actual['id']}: falta 'tope_reintegro' (o 'sin_tope_confirmado': True)")

    frec_actual = str(actual.get("frecuencia_tope") or "").strip()
    if cfg.get("frecuencia_tope") is not None:
        nueva_frec = str(cfg["frecuencia_tope"]).strip()
    elif sin_tope:
        nueva_frec = "Sin tope"
    else:
        nueva_frec = frec_actual

    vig_actual = str(actual.get("vigencia_detalle") or "").strip()
    if cfg.get("vigencia_detalle") is not None:
        nueva_vig = str(cfg["vigencia_detalle"]).strip()
    else:
        nueva_vig = vig_actual

    if sin_tope:
        vig_low = nueva_vig.lower()
        if "sin tope" not in vig_low and "sin límite" not in vig_low and "sin limite" not in vig_low:
            nueva_vig = f"{nueva_vig} · Sin tope de reintegro".strip(" ·")

    return {
        "tope_reintegro": nuevo_tope,
        "frecuencia_tope": nueva_frec,
        "vigencia_detalle": nueva_vig,
        "en_revision": en_revision_objetivo,
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Enriquece tope_reintegro y metadatos de promos de Mercado Pago en Turso."
    )
    parser.add_argument(
        "--input",
        type=str,
        default=None,
        help="Ruta opcional a JSON con cambios ({id: {tope_reintegro, frecuencia_tope, vigencia_detalle, sin_tope_confirmado}}).",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Ejecuta los UPDATE en Turso (por defecto corre en dry-run).",
    )
    parser.add_argument(
        "--no-en-revision",
        action="store_true",
        help="No marca en_revision = 1 al aplicar (mantiene el valor actual de en_revision).",
    )
    args = parser.parse_args()

    _load_dotenv(ROOT_DIR / ".env")
    cambios = _cargar_cambios(args.input)

    if not cambios:
        print("No hay cambios configurados en ENRICHMENTS ni en --input. Nada para procesar.")
        return

    ids_ordenados = sorted(cambios.keys())
    placeholders = ", ".join("?" for _ in ids_ordenados)
    res = _turso_exec([{
        "sql": f"""
            SELECT id, entidad, rubro, comercio, dias_semana, porcentaje,
                   tope_reintegro, frecuencia_tope, vigencia_detalle,
                   activa, COALESCE(en_revision, 0) AS en_revision, fuente
            FROM promociones
            WHERE id IN ({placeholders})
        """,
        "args": [apt._turso_encode_arg(pid) for pid in ids_ordenados],
    }])
    rows = res[0]["rows"] if res else []
    por_id = {int(r["id"]): r for r in rows}

    faltantes = [pid for pid in ids_ordenados if pid not in por_id]
    if faltantes:
        print(f"[WARN] IDs no encontrados en Turso: {faltantes}")

    now_str = datetime.now().strftime("%d/%m/%Y %H:%M")
    plan: list[tuple[int, dict[str, Any], dict[str, Any]]] = []
    pendientes: list[tuple[int, dict[str, Any], str]] = []

    print(f"Modo: {'APPLY' if args.apply else 'DRY-RUN'}")
    print(f"IDs configurados: {len(ids_ordenados)} | Encontrados en Turso: {len(por_id)}")
    print("-" * 72)

    for pid in ids_ordenados:
        actual = por_id.get(pid)
        if not actual:
            continue
        cfg = cambios[pid]
        if _es_entrada_pendiente(cfg):
            nota = str(cfg.get("nota") or "").strip()
            pendientes.append((pid, actual, nota))
            print(
                f"ID {pid} | [OMITIDA - tope pendiente] {actual.get('rubro')} | "
                f"{actual.get('comercio')} ({actual.get('porcentaje')}% · {actual.get('dias_semana')})"
                + (f" — {nota}" if nota else "")
            )
            continue

        en_rev_target = int(actual.get("en_revision") or 0) if args.no_en_revision else 1
        nuevo = _calcular_nuevo_estado(actual, cfg, en_rev_target)
        plan.append((pid, actual, nuevo))

        print(
            f"ID {pid} | {actual.get('entidad')} | {actual.get('rubro')} | "
            f"{actual.get('comercio')} ({actual.get('porcentaje')}% · {actual.get('dias_semana')})"
        )
        print(
            f"  ANTES   -> tope={actual.get('tope_reintegro')} | frec={actual.get('frecuencia_tope')!r} | "
            f"vig={actual.get('vigencia_detalle')!r} | en_revision={actual.get('en_revision')}"
        )
        print(
            f"  DESPUÉS -> tope={nuevo['tope_reintegro']} | frec={nuevo['frecuencia_tope']!r} | "
            f"vig={nuevo['vigencia_detalle']!r} | en_revision={nuevo['en_revision']}"
        )

    print("-" * 72)
    print(f"Resumen -> listas para actualizar: {len(plan)} | omitidas (tope pendiente): {len(pendientes)}")
    if not args.apply:
        print("DRY-RUN finalizado. No se escribió en Turso.")
        print("Para aplicar los cambios ejecutá el mismo comando agregando --apply.")
        return

    if not plan:
        print("No hay entradas con tope definido para actualizar. No se escribió en Turso.")
        return

    stmts = []
    for pid, _actual, nuevo in plan:
        stmts.append({
            "sql": """
                UPDATE promociones
                SET tope_reintegro = ?,
                    frecuencia_tope = ?,
                    vigencia_detalle = ?,
                    en_revision = ?,
                    ultima_actualizacion = ?
                WHERE id = ?
            """,
            "args": [
                apt._turso_encode_arg(v)
                for v in (
                    nuevo["tope_reintegro"],
                    nuevo["frecuencia_tope"],
                    nuevo["vigencia_detalle"],
                    nuevo["en_revision"],
                    now_str,
                    pid,
                )
            ],
        })

    for i in range(0, len(stmts), 50):
        _turso_exec(stmts[i : i + 50])

    print(f"APPLY OK -> {len(stmts)} promociones actualizadas en Turso.")


if __name__ == "__main__":
    main()
