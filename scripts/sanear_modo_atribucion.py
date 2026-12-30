#!/usr/bin/env python3
"""
Saneamiento de filas con entidad = 'MODO' mal atribuidas (pertenecen a un banco específico
según slug/short_description de API MODO) o duplicados evidentes sin fecha_fin.

Reglas de seguridad:
- Modo por defecto: --dry-run (solo lectura, muestra ANTES -> DESPUÉS).
- Requiere --apply explícito para ejecutar UPDATEs (activa = 0) en Turso.
- NUNCA modifica ni reactiva filas con en_revision = 1 (guardado en lógica y en SQL).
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


# Filas verificadas en Turso bajo entidad='MODO' cuya autoría real corresponde a un banco
# específico (respaldadas por slug/short_description de API MODO) o duplicado exacto.
# Formato: promo_id -> (banco_real_o_motivo, evidencia_slug)
BAJAS_MODO_VERIFICADAS: Dict[int, Tuple[str, str]] = {
    171: (
        "Banco Macro · YPF Selecta Nivel 1 (mal atribuida a MODO sin tope/día)",
        "slug=30off-ypf1-macroselecta-oct26",
    ),
    172: (
        "Banco Macro · Farmacity 10% (mal atribuida a MODO; ya existe en Banco Macro con tope $15.000)",
        "slug=10off-farmacity-macro-nov26",
    ),
    174: (
        "Duplicado MODO · Dia 20% sin fecha_fin (duplica id=205 Supermercados Día con fecha_fin)",
        "duplicado_id=205",
    ),
    185: (
        "Banco de Corrientes · Supermercados 30% (mal atribuida a MODO)",
        "slug=30-corrientes-supermercados-ene26",
    ),
    189: (
        "Banco Credicoop (Cabal) · 47 Street 30% (mal atribuida a MODO; ya existe en Credicoop con tope $15.000)",
        "desc=2611-47Street-Cabal-Presencial-30off",
    ),
    197: (
        "Banco Comafi · Tienda Nova 30% (mal atribuida a MODO; ya existe en Comafi con tope $40.000)",
        "slug=30off-tiendanova-comafi-unico-nov26",
    ),
    204: (
        "Banco Nación · Farmacias TD Jubilados 10% (mal atribuida a MODO)",
        "slug=10off-farmacias-jubilados-tdbna-abr24",
    ),
    209: (
        "Banco Supervielle · Mercado Municipal 25% (mal atribuida a MODO)",
        "slug=25-mercado-municipal-idt-supervielle-dic26",
    ),
    313: (
        "Banco Macro Business · Parrilla La Emilia 30% (mal atribuida a MODO)",
        "slug=30off-parrillalaemilia-macrobusiness-jul26",
    ),
    362: (
        "ICBC · Lucciano's 30% (mal atribuida a MODO)",
        "slug=30-luccianos-icbc-ene26",
    ),
    364: (
        "ICBC · Rapanui 30% (mal atribuida a MODO)",
        "slug=30-rapanui-icbc-ene26",
    ),
    365: (
        "ICBC · Freddo 30% (mal atribuida a MODO)",
        "slug=30-freddo-icbc-dic25",
    ),
    366: (
        "Banco Santander · Supermiércoles 25% (mal atribuida a MODO; ya existe en Santander)",
        "slug=supermiercoles-santander-informativa-sep26-dic26",
    ),
    367: (
        "Banco Ciudad · Cines 50% (mal atribuida a MODO; ya existe en Ciudad con tope $10.000)",
        "slug=50-ciudad-cines-jul24",
    ),
    368: (
        "Banco Macro Business · Agape 30% (mal atribuida a MODO)",
        "slug=30off-agape-macrobusiness-jul26",
    ),
    371: (
        "Banco Macro Preferencial · Tressen 20% (mal atribuida a MODO)",
        "slug=20off-tressen-macropreferencial-jul26",
    ),
    372: (
        "Banco Macro Business · El Paso Oeste Uru 30% (mal atribuida a MODO)",
        "slug=30off-elpasooesteuru-macrobusiness-jul26",
    ),
    2263: (
        "Banco Credicoop · Unión Agrícola de Avellaneda / Super UAA 20% (mal atribuida a MODO)",
        "slug=20-superuaa-credicoop-dic25",
    ),
    2513: (
        "Banco Macro Selecta · De Mi Campo Nivel 1 (mal atribuida a MODO)",
        "desc=2612-MacroSelecta1-DeMiCampo-Nivel1-Presencial-NFC-30off",
    ),
    2514: (
        "Banco Macro Selecta · Lasaigues Pádel Nivel 3 (mal atribuida a MODO)",
        "desc=2612-MacroSelecta3-LasaiguesPádel-Nivel3-Presencial-NFC-30off",
    ),
    2544: (
        "Banco Macro Selecta · Lasaigues Pádel Nivel 2 (mal atribuida a MODO)",
        "desc=2612-MacroSelecta2-LasaiguesPádel-Nivel2-Presencial-NFC-30off",
    ),
    2545: (
        "Banco Macro Selecta · Lasaigues Pádel Nivel 4 (mal atribuida a MODO)",
        "desc=2612-MacroSelecta4-LasaiguesPádel-Nivel4-Presencial-NFC-30off",
    ),
    2550: (
        "Banco Macro Selecta · Piazza Ristorante Nivel 4 (mal atribuida a MODO)",
        "desc=2612-MacroSelecta4-PiazzaRistorante-Nivel4-Presencial-NFC-30off",
    ),
    2551: (
        "Banco Macro Selecta · Resto Mirasoles Nivel 2 (mal atribuida a MODO)",
        "desc=2612-MacroSelecta2-RestoMirasoles-Nivel2-Presencial-NFC-30off",
    ),
    2571: (
        "Banco Macro Selecta · Savia Cocina Casarena Nivel 1 (mal atribuida a MODO)",
        "desc=2611-MacroSelecta1-SaviaCocinaCasarena-Nivel1-Presencial-NFC-30off",
    ),
    2572: (
        "Banco Macro Selecta · Little Ofelia Nivel 4 (mal atribuida a MODO)",
        "desc=2612-MacroSelecta4-LittleOfelia-Nivel4-Presencial-NFC-30off",
    ),
    2573: (
        "Banco Macro Selecta · Paxapoga Nivel 2 (mal atribuida a MODO)",
        "desc=2612-MacroSelecta2-Paxapoga-Nivel2-Presencial-NFC-30off",
    ),
    2576: (
        "Banco Macro Selecta · Benja’s Nivel 1 (mal atribuida a MODO)",
        "desc=2612-MacroSelecta1-Benja´s-Nivel1-Presencial-NFC-30off",
    ),
    2577: (
        "Banco Macro Selecta · Paxapoga Nivel 3 (mal atribuida a MODO)",
        "desc=2612-MacroSelecta3-Paxapoga-Nivel3-Presencial-NFC-30off",
    ),
}


def construir_plan(rows_by_id: Dict[int, dict]) -> List[dict]:
    """Genera el plan ANTES -> DESPUÉS verificando entidad='MODO' y en_revision=0."""
    plan: List[dict] = []
    for promo_id, (motivo, evidencia) in BAJAS_MODO_VERIFICADAS.items():
        row = rows_by_id.get(promo_id)
        if not row:
            plan.append({
                "id": promo_id,
                "estado": "NO_ENCONTRADA",
                "motivo": motivo,
                "evidencia": evidencia,
            })
            continue

        ent = str(row.get("entidad") or "").strip()
        if ent.upper() != "MODO":
            plan.append({
                "id": promo_id,
                "entidad": ent,
                "comercio": row.get("comercio"),
                "estado": "OMITIDA_OTRA_ENTIDAD",
                "motivo": motivo,
                "evidencia": evidencia,
            })
            continue

        if int(row.get("en_revision") or 0) == 1:
            plan.append({
                "id": promo_id,
                "entidad": ent,
                "comercio": row.get("comercio"),
                "estado": "OMITIDA_EN_REVISION",
                "motivo": motivo,
                "evidencia": evidencia,
                "antes_activa": int(row.get("activa") or 0),
                "despues_activa": int(row.get("activa") or 0),
            })
            continue

        activa_actual = int(row.get("activa") or 0)
        plan.append({
            "id": promo_id,
            "entidad": ent,
            "comercio": row.get("comercio"),
            "porcentaje": row.get("porcentaje"),
            "tope_reintegro": row.get("tope_reintegro"),
            "dias_semana": row.get("dias_semana"),
            "fecha_fin": row.get("fecha_fin") or "",
            "fuente": row.get("fuente") or "",
            "estado": "DESACTIVAR" if activa_actual == 1 else "YA_INACTIVA",
            "motivo": motivo,
            "evidencia": evidencia,
            "antes_activa": activa_actual,
            "despues_activa": 0,
        })
    return plan


def imprimir_plan(plan: List[dict], modo_apply: bool) -> None:
    etiqueta = "APPLY" if modo_apply else "DRY-RUN (solo lectura)"
    print(f"=== SANEAMIENTO DE ATRIBUCIÓN MODO [{etiqueta}] ===")
    for item in plan:
        pid = item["id"]
        estado = item["estado"]
        header = f"ID={pid}"
        if item.get("entidad"):
            header += (
                f" | {item['entidad']} · {item.get('comercio')} "
                f"({item.get('porcentaje')}% · tope=${item.get('tope_reintegro')} · "
                f"dias={item.get('dias_semana')} · ff={item.get('fecha_fin') or 'vacío'})"
            )
        print(f"\n[{estado}] {header}")
        print(f"  Motivo: {item['motivo']} ({item['evidencia']})")
        if "antes_activa" in item:
            print(f"  ANTES -> DESPUÉS: activa={item['antes_activa']} -> activa={item['despues_activa']}")

    a_desactivar = sum(1 for x in plan if x["estado"] == "DESACTIVAR")
    ya_inactivas = sum(1 for x in plan if x["estado"] == "YA_INACTIVA")
    omitidas_rev = sum(1 for x in plan if x["estado"] == "OMITIDA_EN_REVISION")
    omitidas_ent = sum(1 for x in plan if x["estado"] == "OMITIDA_OTRA_ENTIDAD")
    no_enc = sum(1 for x in plan if x["estado"] == "NO_ENCONTRADA")
    print(
        f"\nResumen: {a_desactivar} a desactivar (activa 1 -> 0) | {ya_inactivas} ya inactivas | "
        f"{omitidas_rev} omitidas (en_revision=1) | {omitidas_ent} omitidas (otra entidad) | "
        f"{no_enc} no encontradas."
    )


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Desactiva filas MODO mal atribuidas a bancos reales (--dry-run por defecto)."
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
        help="Aplica los UPDATEs (activa = 0) en Turso respetando WHERE COALESCE(en_revision, 0) = 0.",
    )
    args = parser.parse_args(argv)
    modo_apply = bool(args.apply)

    _cargar_env(REPO_ROOT / ".env")
    import api_promos  # noqa: E402

    if not api_promos.usar_turso():
        print("ERROR: TURSO_DATABASE_URL y TURSO_AUTH_TOKEN no están configuradas.", file=sys.stderr)
        return 2

    ids = list(BAJAS_MODO_VERIFICADAS.keys())
    placeholders = ",".join("?" for _ in ids)
    rows = api_promos.turso_query(
        f"""
        SELECT id, entidad, comercio, porcentaje, tope_reintegro, dias_semana, fecha_fin,
               fuente, activa, COALESCE(en_revision, 0) AS en_revision
        FROM promociones
        WHERE id IN ({placeholders})
        ORDER BY id
        """,
        ids,
    )
    rows_by_id = {int(r["id"]): r for r in rows}
    plan = construir_plan(rows_by_id)
    imprimir_plan(plan, modo_apply=modo_apply)

    if not modo_apply:
        print("\nModo --dry-run activo: no se realizaron escrituras en Turso.")
        return 0

    stmts: List[Tuple[str, Tuple[Any, ...]]] = [("BEGIN", ())]
    ids_desactivados: List[int] = []
    for item in plan:
        if item["estado"] != "DESACTIVAR":
            continue
        stmts.append((
            "UPDATE promociones SET activa = 0 "
            "WHERE id = ? AND UPPER(entidad) = 'MODO' AND COALESCE(en_revision, 0) = 0",
            (item["id"],),
        ))
        ids_desactivados.append(item["id"])

    if not ids_desactivados:
        print("\nNo hay filas pendientes para desactivar.")
        return 0

    stmts.append(("COMMIT", ()))
    api_promos.turso_execute_pipeline(stmts)
    print(
        f"\n[OK] Se desactivaron {len(ids_desactivados)} filas mal atribuidas en Turso "
        f"(en_revision=1 protegidas): IDs {ids_desactivados}."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
