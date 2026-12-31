#!/usr/bin/env python3
"""
Limpieza segura (baja lógica `activa = 0`) de filas legacy de entidad='MODO'
sin `clave_externa` clasificadas en la auditoría `logs/audit_modo_legacy_50.json`.

Reglas de seguridad:
  - Dry-run por defecto (NO modifica Turso sin `--apply`).
  - Soporta `--group A` (39 duplicados legacy seguros), `--group C` (10 sin slot
    activo) o `--group A+C`. Default: `A`.
  - Nunca toca filas del Grupo B (protección explícita de `#201` y cualquier fila
    con `tope_reintegro > 0`, `en_revision = 1` o `clave_externa` poblada).
  - WHERE estricto en SQL:
      `id = ? AND LOWER(TRIM(entidad)) = 'modo'
       AND (clave_externa IS NULL OR TRIM(clave_externa) = '')
       AND COALESCE(en_revision, 0) = 0
       AND COALESCE(tope_reintegro, 0) = 0
       AND COALESCE(activa, 0) = 1`
"""

from __future__ import annotations

import argparse
import os
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import actualizar_promos_turso as apt  # noqa: E402
from scripts import audit_and_curate_promos as aud  # noqa: E402

# IDs verificados en auditoría solo lectura (2026-12-31)
GRUPO_A_IDS: Tuple[int, ...] = (
    116, 117, 121, 122, 125, 175, 176, 177, 178, 179,
    180, 181, 182, 183, 184, 186, 187, 188, 190, 191,
    192, 193, 194, 195, 196, 198, 199, 200, 205, 207,
    312, 316, 361, 363, 370, 373, 399, 510, 511,
)

GRUPO_C_IDS: Tuple[int, ...] = (
    203, 208, 314, 315, 369, 631, 1501, 2490, 2491, 2492,
)

# Protegidos explícitamente (Grupo B — con datos curados)
GRUPO_B_PROTEGIDOS: Tuple[int, ...] = (201,)

SQL_UPDATE_DESACTIVAR_MODO_LEGACY = """
UPDATE promociones
SET activa = 0,
    estado_auditoria = 'Depurada',
    ultima_actualizacion = ?
WHERE id = ?
  AND LOWER(TRIM(entidad)) = 'modo'
  AND (clave_externa IS NULL OR TRIM(clave_externa) = '')
  AND COALESCE(en_revision, 0) = 0
  AND COALESCE(tope_reintegro, 0) = 0
  AND COALESCE(activa, 0) = 1
"""


def obtener_ids_objetivo(group: str) -> List[int]:
    g = str(group or "A").strip().upper()
    if g == "A":
        ids = list(GRUPO_A_IDS)
    elif g == "C":
        ids = list(GRUPO_C_IDS)
    elif g in ("A+C", "AC", "ALL"):
        ids = sorted(set(GRUPO_A_IDS) | set(GRUPO_C_IDS))
    else:
        raise ValueError(f"Grupo inválido: {group!r} (esperado: A, C o A+C)")
    # Barrera defensiva: nunca incluir IDs del Grupo B
    return [pid for pid in ids if pid not in GRUPO_B_PROTEGIDOS]


def es_fila_elegible_baja_legacy(row: Dict[str, Any]) -> Tuple[bool, str]:
    pid = int(row.get("id") or 0)
    if pid in GRUPO_B_PROTEGIDOS:
        return False, "protegida_grupo_B"
    if str(row.get("entidad") or "").strip().lower() != "modo":
        return False, "entidad_no_modo"
    if str(row.get("clave_externa") or "").strip():
        return False, "tiene_clave_externa"
    if int(row.get("en_revision") or 0) != 0:
        return False, "en_revision=1"
    if int(round(float(row.get("tope_reintegro") or 0))) != 0:
        return False, "tope_mayor_a_cero"
    if int(row.get("activa") or 0) != 1:
        return False, "ya_inactiva"
    if str(row.get("frecuencia_tope") or "").strip().lower() == "sin tope":
        return False, "sin_tope_confirmado"
    return True, "ok"


def construir_sentencias_desactivacion(
    elegibles: Sequence[Dict[str, Any]],
    *,
    now_str: str,
) -> List[Dict[str, Any]]:
    stmts: List[Dict[str, Any]] = []
    for row in elegibles:
        ok, _ = es_fila_elegible_baja_legacy(row)
        if not ok:
            continue
        stmts.append(
            {
                "sql": SQL_UPDATE_DESACTIVAR_MODO_LEGACY,
                "args": [
                    apt._turso_encode_arg(now_str),
                    apt._turso_encode_arg(int(row["id"])),
                ],
            }
        )
    return stmts


def consultar_filas_por_ids(ids: Sequence[int]) -> List[Dict[str, Any]]:
    if not ids:
        return []
    ph = ", ".join("?" for _ in ids)
    sql = f"""
        SELECT id, entidad, comercio, rubro, porcentaje, dias_semana,
               tope_reintegro, frecuencia_tope, fecha_fin, fuente,
               clave_externa, vigencia_detalle, estado_auditoria,
               COALESCE(en_revision, 0) AS en_revision,
               COALESCE(activa, 0) AS activa
        FROM promociones
        WHERE id IN ({ph})
        ORDER BY id ASC
    """
    res = aud.turso_exec([{"sql": sql, "args": [apt._turso_encode_arg(pid) for pid in ids]}])
    return res[0]["rows"] if res else []


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Baja lógica segura (activa=0) de filas legacy de MODO sin clave_externa."
    )
    grupo_modo = parser.add_mutually_exclusive_group()
    grupo_modo.add_argument("--dry-run", action="store_true", default=True, help="Solo lectura (default).")
    grupo_modo.add_argument("--apply", action="store_true", help="Ejecuta UPDATE activa=0 en Turso.")
    parser.add_argument(
        "--group",
        choices=("A", "C", "A+C"),
        default="A",
        help="Grupo a procesar: A (39 duplicados legacy seguros), C (10 sin slot) o A+C (default: A).",
    )
    return parser.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)
    aud.load_dotenv(ROOT_DIR / ".env")

    es_apply = bool(args.apply)
    now_str = datetime.now(aud.TZ_ART).strftime("%d/%m/%Y %H:%M")
    ids = obtener_ids_objetivo(args.group)
    rows = consultar_filas_por_ids(ids)

    elegibles: List[Dict[str, Any]] = []
    omitidas: List[Tuple[Dict[str, Any], str]] = []
    for r in rows:
        ok, motivo = es_fila_elegible_baja_legacy(r)
        if ok:
            elegibles.append(r)
        else:
            omitidas.append((r, motivo))

    print(
        f"Modo: {'APPLY' if es_apply else 'DRY-RUN'} | Grupo: {args.group} | "
        f"IDs objetivo: {len(ids)} | Encontradas: {len(rows)} | "
        f"Elegibles (activa=1 -> 0): {len(elegibles)} | Omitidas: {len(omitidas)}",
        flush=True,
    )
    print("-" * 78)
    for r in elegibles:
        print(
            f"  ANTES -> DESPUÉS | #{r['id']:4d} {r['comercio']} ({r['porcentaje']}% · {r['dias_semana']} · "
            f"tope={r['tope_reintegro']} · fin={r['fecha_fin'] or '-'} · {r['fuente']}): "
            f"activa=1 -> 0 | estado={r['estado_auditoria']!r} -> 'Depurada' | en_rev={r['en_revision']}"
        )
    for r, motivo in omitidas:
        print(f"  [OMITIDA:{motivo}] #{r['id']} {r['comercio']} (activa={r['activa']}, tope={r['tope_reintegro']}, en_rev={r['en_revision']})")
    print("-" * 78)

    if not es_apply:
        print("DRY-RUN finalizado. No se escribió en Turso.")
        return 0

    stmts = construir_sentencias_desactivacion(elegibles, now_str=now_str)
    if not stmts:
        print("No hay filas elegibles para desactivar.")
        return 0

    aplicadas = 0
    for i in range(0, len(stmts), 25):
        res_batch = aud.turso_exec(stmts[i : i + 25])
        aplicadas += sum(item.get("affected_row_count", 0) for item in res_batch)
    print(f"[OK] Desactivadas en Turso: {aplicadas}/{len(stmts)} fila(s).", flush=True)

    if aplicadas > 0 and os.getenv("RENDER_REFRESH_URL", "").strip():
        ok_ref, detalle_ref = aud.disparar_refresh_render()
        print(f"[{'OK' if ok_ref else 'WARN'}] {detalle_ref} (contemplar TTL/cold start).", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
