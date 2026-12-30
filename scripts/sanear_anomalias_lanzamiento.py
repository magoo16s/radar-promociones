#!/usr/bin/env python3
"""
Saneamiento puntual de 5 anomalías verificadas previas al lanzamiento en Turso.

Reglas de seguridad:
- Modo por defecto: --dry-run (solo lectura, muestra ANTES -> DESPUÉS).
- Requiere --apply explícito para ejecutar UPDATEs en Turso.
- NUNCA toca filas con en_revision = 1 (ni 234 ni 952 ni ninguna otra).
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Tuple

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))


def _cargar_env(env_path: Path) -> None:
    if not env_path.exists():
        return
    for raw in env_path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


# Cambios verificados explícitamente (ordenados por ID).
# Cada entrada: promo_id -> (descripcion, dict de columnas a actualizar)
CAMBIOS_VERIFICADOS: Dict[int, Tuple[str, Dict[str, Any]]] = {
    202: (
        "Banco Macro · YPF ($90k sin segmento confirmado -> pasar a revisión)",
        {"en_revision": 1, "estado_auditoria": "En revisión"},
    ),
    1332: (
        "Personal Pay · Supermercados Día ($3.000.000 anómalo -> tope 0)",
        {"tope_reintegro": 0},
    ),
    1335: (
        "Personal Pay · Tienda Personal ($3.000.000 anómalo + rubro incorrecto)",
        {"tope_reintegro": 0, "rubro": "Electro y Tecnología"},
    ),
    1522: (
        "Banco Nación · Gastronomía Black (segmento Black)",
        {"segmento": "Black"},
    ),
    1701: (
        "Banco Macro · Heladerias (vigencia dice Nivel 4 -> segmento Nivel 4)",
        {"segmento": "Nivel 4"},
    ),
}

COLUMNAS_PERMITIDAS = {"en_revision", "estado_auditoria", "segmento", "tope_reintegro", "rubro"}


def construir_plan(rows_by_id: Dict[int, dict]) -> List[dict]:
    """Evalúa las filas actuales y genera el plan ANTES -> DESPUÉS respetando en_revision = 1."""
    plan: List[dict] = []
    for promo_id, (motivo, updates) in CAMBIOS_VERIFICADOS.items():
        row = rows_by_id.get(promo_id)
        if not row:
            plan.append({
                "id": promo_id,
                "estado": "NO_ENCONTRADA",
                "motivo": motivo,
                "antes": {},
                "despues": {},
                "updates": {},
            })
            continue

        if int(row.get("en_revision") or 0) == 1:
            plan.append({
                "id": promo_id,
                "entidad": row.get("entidad"),
                "comercio": row.get("comercio"),
                "estado": "OMITIDA_EN_REVISION",
                "motivo": motivo,
                "antes": {k: row.get(k) for k in updates},
                "despues": {k: row.get(k) for k in updates},
                "updates": {},
            })
            continue

        antes = {k: row.get(k) for k in updates}
        cambios_reales = {k: v for k, v in updates.items() if row.get(k) != v}
        despues = {**antes, **cambios_reales}
        plan.append({
            "id": promo_id,
            "entidad": row.get("entidad"),
            "comercio": row.get("comercio"),
            "estado": "APLICAR" if cambios_reales else "SIN_CAMBIOS",
            "motivo": motivo,
            "antes": antes,
            "despues": despues,
            "updates": cambios_reales,
        })
    return plan


def imprimir_plan(plan: List[dict], modo_apply: bool) -> None:
    etiqueta = "APPLY" if modo_apply else "DRY-RUN (solo lectura)"
    print(f"=== SANEAMIENTO DE ANOMALÍAS LANZAMIENTO [{etiqueta}] ===")
    for item in plan:
        pid = item["id"]
        estado = item["estado"]
        header = f"ID={pid}"
        if item.get("entidad"):
            header += f" | {item['entidad']} · {item['comercio']}"
        print(f"\n[{estado}] {header}")
        print(f"  Motivo: {item['motivo']}")
        if item["antes"]:
            pares = [f"{k}: {item['antes'][k]!r} -> {item['despues'][k]!r}" for k in item["antes"]]
            print("  ANTES -> DESPUÉS: " + " | ".join(pares))

    a_aplicar = sum(1 for x in plan if x["estado"] == "APLICAR")
    sin_cambios = sum(1 for x in plan if x["estado"] == "SIN_CAMBIOS")
    omitidas = sum(1 for x in plan if x["estado"] == "OMITIDA_EN_REVISION")
    no_enc = sum(1 for x in plan if x["estado"] == "NO_ENCONTRADA")
    print(
        f"\nResumen: {a_aplicar} a actualizar | {sin_cambios} ya alineadas | "
        f"{omitidas} omitidas (en_revision=1) | {no_enc} no encontradas."
    )


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Sanea 5 anomalías verificadas en Turso (--dry-run por defecto)."
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--dry-run",
        action="store_true",
        help="Solo lectura: muestra ANTES -> DESPUÉS sin modificar Turso (default).",
    )
    mode.add_argument(
        "--apply",
        action="store_true",
        help="Aplica los UPDATEs en Turso respetando WHERE COALESCE(en_revision, 0) = 0.",
    )
    args = parser.parse_args(argv)
    modo_apply = bool(args.apply)

    _cargar_env(REPO_ROOT / ".env")
    import api_promos  # noqa: E402

    if not api_promos.usar_turso():
        print("ERROR: TURSO_DATABASE_URL y TURSO_AUTH_TOKEN no están configuradas.", file=sys.stderr)
        return 2

    ids = list(CAMBIOS_VERIFICADOS.keys())
    placeholders = ",".join("?" for _ in ids)
    rows = api_promos.turso_query(
        f"""
        SELECT id, entidad, comercio, rubro, segmento, porcentaje, tope_reintegro,
               frecuencia_tope, activa, en_revision, estado_auditoria, fecha_fin
        FROM promociones
        WHERE id IN ({placeholders})
        ORDER BY id ASC
        """,
        ids,
    )
    rows_by_id = {int(r["id"]): r for r in rows}
    plan = construir_plan(rows_by_id)
    imprimir_plan(plan, modo_apply=modo_apply)

    if not modo_apply:
        print("\nModo --dry-run activo: no se ejecutó ninguna escritura en Turso.")
        return 0

    stmts: List[Tuple[str, Tuple[Any, ...]]] = [("BEGIN", ())]
    ids_actualizados: List[int] = []
    for item in plan:
        if item["estado"] != "APLICAR" or not item["updates"]:
            continue
        cols = list(item["updates"].keys())
        if any(c not in COLUMNAS_PERMITIDAS for c in cols):
            raise ValueError(f"Columna no permitida en plan: {cols}")
        set_clause = ", ".join(f"{c} = ?" for c in cols)
        params = tuple(item["updates"][c] for c in cols) + (item["id"],)
        stmts.append((
            f"UPDATE promociones SET {set_clause} WHERE id = ? AND COALESCE(en_revision, 0) = 0",
            params,
        ))
        ids_actualizados.append(item["id"])

    if not ids_actualizados:
        print("\nNo hay cambios pendientes para aplicar.")
        return 0

    stmts.append(("COMMIT", ()))
    api_promos.turso_execute_pipeline(stmts)
    print(f"\n[OK] Aplicados {len(ids_actualizados)} UPDATEs en Turso: IDs {ids_actualizados}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
