#!/usr/bin/env python3
"""
Saneamiento conservador de promociones activas sin `fecha_fin` en Turso.

Reglas de seguridad:
- Modo por defecto: --dry-run (solo lectura, muestra ANTES -> DESPUÉS).
- Requiere --apply explícito para ejecutar UPDATEs en Turso.
- NUNCA toca filas con COALESCE(en_revision, 0) = 1.
- NUNCA inventa `fecha_fin`: solo propone backfill si existe una fecha explícita
  verificable en `vigencia_detalle` o `exclusiones_criticas`.
- Propone baja (`activa = 0`) únicamente para duplicados confirmados y ruido evidente.
"""

from __future__ import annotations

import argparse
from datetime import datetime
import os
from pathlib import Path
import sys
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


# Bajas seguras verificadas manualmente en auditoría de las 89 promos sin fecha_fin.
# Categorías:
#   - DUP_EXACTO_CON_FF: duplicado exacto de otra promo activa que SÍ tiene fecha_fin.
#   - RUIDO_EVIDENTE: no es un comercio real (banner, día de semana, plan/suscripción, nombre truncado/genérico).
#   - DUP_GEMINI_CDNI: duplicado interno generado por Gemini en Cuenta DNI (se conserva la fila más reciente).
BAJAS_SEGURAS: Dict[int, Tuple[str, str]] = {
    # 1) Duplicado exacto contra promo activa con fecha_fin
    1617: ("DUP_EXACTO_CON_FF", "Duplicado exacto de ID=1556 (Banco Macro · Gloss Perfumerías, 10%, tope $10.000, fecha_fin=2026-12-30)"),
    # 2) Ruido evidente / no-comercios
    235: ("RUIDO_EVIDENTE", "Banner aniversario ('Celebramos 6 años', rubro Otros), no es un comercio"),
    632: ("RUIDO_EVIDENTE", "Nombre truncado ('extra en Coto', API Pública MODO); ya existe ID=121 (MODO · Coto, fecha_fin=2027-01-31)"),
    414: ("RUIDO_EVIDENTE", "Comercio genérico 'Otros' (Cuenta DNI Gemini)"),
    416: ("RUIDO_EVIDENTE", "Comercio genérico 'General' (Cuenta DNI Gemini)"),
    491: ("RUIDO_EVIDENTE", "Comercio genérico viejo 'Comercio adherido' (Cuenta DNI Gemini, upd 2026-12-17)"),
    2317: ("RUIDO_EVIDENTE", "Día de la semana como comercio ('Miércoles', Cuenta DNI Gemini)"),
    2275: ("RUIDO_EVIDENTE", "Nombre de la propia entidad como comercio ('Ualá', rubro Otros)"),
    2278: ("RUIDO_EVIDENTE", "Plan de suscripción ('Plan Anual', Ualá Gemini), no es un comercio"),
    2279: ("RUIDO_EVIDENTE", "Plan de suscripción ('Planes Total y Plus', Ualá Gemini), no es un comercio"),
    2296: ("RUIDO_EVIDENTE", "Duplicado de plan de suscripción ('Planes Total y Plus mensual', Ualá Gemini)"),
    # 3) Duplicados internos de Gemini en Cuenta DNI (conservando la fila más reciente/descriptiva)
    396: ("DUP_GEMINI_CDNI", "Duplicado de ID=213 (Comercios de barrio 15% Lun/Jue)"),
    415: ("DUP_GEMINI_CDNI", "Duplicado de ID=213 (Comercios de barrio 15% Lun/Jue)"),
    524: ("DUP_GEMINI_CDNI", "Duplicado de ID=213 (Comercios de barrio 15% Lun/Jue)"),
    1759: ("DUP_GEMINI_CDNI", "Duplicado de ID=213 (Comercios de barrio 15% Lun/Jue)"),
    2316: ("DUP_GEMINI_CDNI", "Duplicado de ID=213 (Comercios de barrio 15% Lun/Jue)"),
    309: ("DUP_GEMINI_CDNI", "Duplicado de ID=224 (Gastronomía 13/17 35% Sáb/Dom)"),
    1647: ("DUP_GEMINI_CDNI", "Duplicado de ID=224 (Gastronomía 13/17 35% Sáb/Dom)"),
    466: ("DUP_GEMINI_CDNI", "Duplicado de ID=310 (Facultad y educación 40% Todos los días)"),
    1030: ("DUP_GEMINI_CDNI", "Duplicado de ID=310 (Facultad y educación 40% Todos los días)"),
    2307: ("DUP_GEMINI_CDNI", "Duplicado de ID=310 (Facultad y educación 40% Todos los días)"),
    1027: ("DUP_GEMINI_CDNI", "Duplicado de ID=223 (Mascotas 30% Sábado)"),
    633: ("DUP_GEMINI_CDNI", "Duplicado de ID=210 (Viajes con QR 50% Todos los días)"),
    215: ("DUP_GEMINI_CDNI", "Duplicado exacto viejo de ID=211 (Supermercados 15% Martes)"),
    375: ("DUP_GEMINI_CDNI", "Duplicado viejo de ID=212 (Biblioteca/Librerías 10% Lun/Mar)"),
}


def construir_plan_sin_fecha_fin(
    rows_sin_ff: List[dict],
    hoy_iso: str,
    extractor_fecha,
) -> Dict[str, List[dict]]:
    """
    Construye el plan de saneamiento:
    - bajas: filas en BAJAS_SEGURAS que estén activas y con en_revision = 0.
    - backfills: filas restantes con fecha_fin verificable explícita en su texto legal.
    - omitidas_en_revision: filas candidatas protegidas por en_revision = 1.
    - conservar_sin_fecha: filas vigentes sin respaldo de fecha (NO se inventa fecha).
    """
    bajas: List[dict] = []
    backfills: List[dict] = []
    omitidas_en_revision: List[dict] = []
    conservar_sin_fecha: List[dict] = []

    for row in rows_sin_ff:
        pid = int(row["id"])
        en_rev = int(row.get("en_revision") or 0) == 1

        if pid in BAJAS_SEGURAS:
            categoria, motivo = BAJAS_SEGURAS[pid]
            if en_rev:
                omitidas_en_revision.append({
                    "id": pid,
                    "entidad": row.get("entidad"),
                    "comercio": row.get("comercio"),
                    "motivo": f"Protegida en_revision=1 ({categoria}: {motivo})",
                })
                continue
            bajas.append({
                "id": pid,
                "entidad": row.get("entidad"),
                "comercio": row.get("comercio"),
                "fuente": row.get("fuente"),
                "categoria": categoria,
                "motivo": motivo,
                "antes": {
                    "activa": int(row.get("activa") or 1),
                    "fecha_baja": str(row.get("fecha_baja") or ""),
                    "estado_auditoria": str(row.get("estado_auditoria") or ""),
                },
                "despues": {
                    "activa": 0,
                    "fecha_baja": hoy_iso,
                    "estado_auditoria": "Limpieza duplicado/ruido",
                },
            })
            continue

        if en_rev:
            omitidas_en_revision.append({
                "id": pid,
                "entidad": row.get("entidad"),
                "comercio": row.get("comercio"),
                "motivo": "Protegida en_revision=1",
            })
            continue

        fecha_detectada = (
            extractor_fecha(row.get("vigencia_detalle"))
            or extractor_fecha(row.get("exclusiones_criticas"))
        )
        if fecha_detectada:
            backfills.append({
                "id": pid,
                "entidad": row.get("entidad"),
                "comercio": row.get("comercio"),
                "fuente": row.get("fuente"),
                "antes": {"fecha_fin": ""},
                "despues": {"fecha_fin": fecha_detectada},
            })
        else:
            conservar_sin_fecha.append({
                "id": pid,
                "entidad": row.get("entidad"),
                "comercio": row.get("comercio"),
                "fuente": row.get("fuente"),
                "estado_auditoria": row.get("estado_auditoria"),
            })

    return {
        "bajas": bajas,
        "backfills": backfills,
        "omitidas_en_revision": omitidas_en_revision,
        "conservar_sin_fecha": conservar_sin_fecha,
    }


def imprimir_plan(plan: Dict[str, List[dict]], modo_apply: bool) -> None:
    etiqueta = "APPLY" if modo_apply else "DRY-RUN (solo lectura)"
    print(f"=== SANEAMIENTO PROMOS SIN fecha_fin [{etiqueta}] ===")

    bajas = plan["bajas"]
    print(f"\n--- 1) BAJAS SEGURAS PROPUESTAS ({len(bajas)}) ---")
    for item in bajas:
        print(
            f"  [{item['categoria']}] ID={item['id']:4d} | {item['entidad']} · {item['comercio']!r} ({item['fuente']})\n"
            f"     ANTES -> DESPUÉS: activa: {item['antes']['activa']} -> 0 | "
            f"fecha_baja: {item['antes']['fecha_baja']!r} -> {item['despues']['fecha_baja']!r} | "
            f"estado_auditoria: {item['antes']['estado_auditoria']!r} -> {item['despues']['estado_auditoria']!r}\n"
            f"     Motivo: {item['motivo']}"
        )

    backfills = plan["backfills"]
    print(f"\n--- 2) BACKFILL VERIFICABLE DE fecha_fin ({len(backfills)}) ---")
    if not backfills:
        print("  (Ninguna fila restante contiene una fecha verificable en vigencia_detalle/exclusiones_criticas; no se inventan fechas.)")
    for item in backfills:
        print(
            f"  [BACKFILL] ID={item['id']:4d} | {item['entidad']} · {item['comercio']!r} | "
            f"fecha_fin: '' -> {item['despues']['fecha_fin']!r}"
        )

    omitidas = plan["omitidas_en_revision"]
    if omitidas:
        print(f"\n--- 3) OMITIDAS POR en_revision = 1 ({len(omitidas)}) ---")
        for item in omitidas:
            print(f"  [OMITIDA] ID={item['id']} | {item['entidad']} · {item['comercio']!r} — {item['motivo']}")

    conservar = plan["conservar_sin_fecha"]
    por_ent: Dict[str, int] = {}
    for item in conservar:
        ent = str(item.get("entidad") or "?")
        por_ent[ent] = por_ent.get(ent, 0) + 1
    print(f"\n--- 4) CONSERVADAS SIN TOCAR ({len(conservar)}) ---")
    for ent, cnt in sorted(por_ent.items(), key=lambda kv: (-kv[1], kv[0])):
        print(f"  {ent}: {cnt}")

    print(
        f"\nResumen: {len(bajas)} bajas seguras | {len(backfills)} backfills verificables | "
        f"{len(omitidas)} omitidas (en_revision=1) | {len(conservar)} conservadas sin tocar."
    )


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Sanea duplicados/ruido evidente y backfills verificables en promos sin fecha_fin (--dry-run por defecto)."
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
    import actualizar_promos_turso as apt  # noqa: E402

    if not api_promos.usar_turso():
        print("ERROR: TURSO_DATABASE_URL y TURSO_AUTH_TOKEN no están configuradas.", file=sys.stderr)
        return 2

    hoy_iso = datetime.now(apt.TZ_AR).strftime("%Y-%m-%d")
    rows_sin_ff = api_promos.turso_query(
        """
        SELECT id, entidad, comercio, rubro, segmento, porcentaje, tope_reintegro,
               dias_semana, vigencia_detalle, exclusiones_criticas, fuente,
               fecha_fin, fecha_baja, activa, en_revision, estado_auditoria
        FROM promociones
        WHERE COALESCE(activa, 1) = 1
          AND COALESCE(en_revision, 0) = 0
          AND COALESCE(TRIM(fecha_fin), '') = ''
        ORDER BY entidad, comercio, id
        """
    )

    plan = construir_plan_sin_fecha_fin(
        rows_sin_ff=rows_sin_ff,
        hoy_iso=hoy_iso,
        extractor_fecha=apt.extraer_fecha_fin_desde_texto,
    )
    imprimir_plan(plan, modo_apply=modo_apply)

    if not modo_apply:
        print("\nModo --dry-run activo: no se ejecutó ninguna escritura en Turso.")
        return 0

    stmts: List[Tuple[str, Tuple[Any, ...]]] = [("BEGIN", ())]
    ids_baja: List[int] = []
    ids_backfill: List[int] = []

    for item in plan["bajas"]:
        stmts.append((
            "UPDATE promociones "
            "SET activa = 0, fecha_baja = ?, estado_auditoria = ? "
            "WHERE id = ? AND COALESCE(en_revision, 0) = 0",
            (item["despues"]["fecha_baja"], item["despues"]["estado_auditoria"], item["id"]),
        ))
        ids_baja.append(item["id"])

    for item in plan["backfills"]:
        stmts.append((
            "UPDATE promociones "
            "SET fecha_fin = ? "
            "WHERE id = ? AND COALESCE(en_revision, 0) = 0 AND COALESCE(TRIM(fecha_fin), '') = ''",
            (item["despues"]["fecha_fin"], item["id"]),
        ))
        ids_backfill.append(item["id"])

    if not ids_baja and not ids_backfill:
        print("\nNo hay cambios pendientes para aplicar.")
        return 0

    stmts.append(("COMMIT", ()))
    api_promos.turso_execute_pipeline(stmts)
    print(
        f"\n[OK] Aplicados en Turso: {len(ids_baja)} bajas ({ids_baja}) | "
        f"{len(ids_backfill)} backfills ({ids_backfill})."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
