#!/usr/bin/env python3
"""
Saneamiento seguro de filas viejas de Banco Santander en Turso correspondientes a
campañas multi-banco de 'Bancos adheridos' (ya cubiertas bajo MODO) y duplicados exactos
sin clave_externa de promos propias de Santander.

Reglas de seguridad:
- Modo por defecto: --dry-run (solo lectura, muestra ANTES -> DESPUÉS).
- Requiere --apply explícito para ejecutar UPDATEs (activa = 0) en transacción.
- NUNCA modifica ni reactiva filas con en_revision = 1 (validado en lógica y SQL).
- NUNCA desactiva promos propias de Santander (ej. Supermiércoles, Natural Life,
  Menor Coste Pinamar, Watchlist Payway).
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

import requests

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

SANTANDER_BANK_UUID = "167504f6-caaf-4ead-b65b-6e6695ae6209"


def _cargar_env(env_path: Path) -> None:
    if not env_path.exists():
        return
    for raw in env_path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def consultar_comercios_santander_playdigital(timeout: float = 20.0) -> Tuple[Set[str], Set[str]]:
    """
    Consulta PlayDigital Santander en solo lectura y separa comercios normalizados en:
      - `adheridos`: cards con tag 'Bancos adheridos' (campañas multi-banco de MODO)
      - `propios`: cards exclusivas de Banco Santander
    """
    import actualizar_promos_turso as apt

    resp = requests.get(
        "https://rewards-handler.playdigital.com.ar/slots",
        params={
            "slots": "web-banco-hub-promos_corriendo",
            "source": "web_bank",
            "banks": SANTANDER_BANK_UUID,
            "origin": "web_bank",
            "slot_info": "false",
            "limit": 500,
            "page": 1,
            "fcalcstatus": "running",
        },
        headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"},
        timeout=timeout,
    )
    resp.raise_for_status()
    cards = (resp.json().get("data") or {}).get("cards") or []

    adheridos: Set[str] = set()
    propios: Set[str] = set()
    for c in cards:
        rows = [
            str(it.get("text") or "").strip()
            for it in (c.get("content") or {}).get("row", [])
            if str(it.get("text") or "").strip()
        ]
        if len(rows) < 2:
            continue
        com_n = apt.normalizar_clave(apt.limpiar_comercio(rows[0]))
        extras = [x for x in rows[2:] if not x.isdigit()]
        slug = str(c.get("slug") or "").strip()
        if apt._es_card_bancos_adheridos_playdigital(extras, slug=slug):
            adheridos.add(com_n)
        else:
            propios.add(com_n)
    return adheridos, propios


def construir_plan(
    filas_santander: Sequence[dict],
    comercios_modo_activos: Set[str],
    comercios_pd_adheridos: Set[str],
    comercios_pd_propios: Set[str],
    hoy_iso: str = "",
) -> List[dict]:
    """
    Clasifica cada fila activa de Banco Santander y genera el plan ANTES -> DESPUÉS:
      - `DESACTIVAR`: duplicadas de 'Bancos adheridos' ya cubiertas por MODO, vencidas
        verificadas, o duplicados exactos sin clave_externa de una promo propia con clave_externa.
      - `CONSERVAR`: promos propias vigentes de Santander (PlayDigital o Payway).
      - `OMITIDA_EN_REVISION`: cualquier fila con en_revision = 1 (jamás se toca).
    """
    import actualizar_promos_turso as apt

    # Detectar comercios propios que ya tienen una fila activa con clave_externa=playdigital:...
    propios_con_clave: Dict[Tuple[str, int], int] = {}
    for row in filas_santander:
        if int(row.get("en_revision") or 0) == 1:
            continue
        clave_ext = str(row.get("clave_externa") or "").strip()
        if clave_ext.startswith("playdigital:"):
            com_n = apt.normalizar_clave(apt.limpiar_comercio(row.get("comercio") or ""))
            pct = int(round(float(row.get("porcentaje") or 0)))
            propios_con_clave[(com_n, pct)] = int(row["id"])

    plan: List[dict] = []
    for row in filas_santander:
        pid = int(row["id"])
        com = str(row.get("comercio") or "").strip()
        com_n = apt.normalizar_clave(apt.limpiar_comercio(com))
        pct = int(round(float(row.get("porcentaje") or 0)))
        tope = row.get("tope_reintegro")
        ff = str(row.get("fecha_fin") or "").strip()
        fuente = str(row.get("fuente") or "").strip()
        clave_ext = str(row.get("clave_externa") or "").strip()
        activa_actual = int(row.get("activa") or 0)

        base = {
            "id": pid,
            "entidad": row.get("entidad"),
            "comercio": com,
            "porcentaje": pct,
            "tope_reintegro": tope,
            "fecha_fin": ff,
            "fuente": fuente,
            "clave_externa": clave_ext,
            "antes_activa": activa_actual,
        }

        if int(row.get("en_revision") or 0) == 1:
            plan.append({
                **base,
                "estado": "OMITIDA_EN_REVISION",
                "categoria": "en_revision",
                "motivo": "Protegida por en_revision = 1",
                "despues_activa": activa_actual,
            })
            continue

        # 1. Promos propias presentes en PlayDigital Santander
        if com_n in comercios_pd_propios:
            id_con_clave = propios_con_clave.get((com_n, pct))
            if not clave_ext and id_con_clave and id_con_clave != pid:
                plan.append({
                    **base,
                    "estado": "DESACTIVAR" if activa_actual == 1 else "YA_INACTIVA",
                    "categoria": "duplicado_propio_sin_clave",
                    "motivo": f"Duplicado sin clave_externa de promo propia activa ID={id_con_clave}",
                    "despues_activa": 0,
                })
            else:
                plan.append({
                    **base,
                    "estado": "CONSERVAR",
                    "categoria": "propia_playdigital",
                    "motivo": "Promo propia vigente en PlayDigital Santander",
                    "despues_activa": activa_actual,
                })
            continue

        # 2. Duplicadas de 'Bancos adheridos' (MODO multi-banco)
        en_pd_adh = com_n in comercios_pd_adheridos
        en_modo = com_n in comercios_modo_activos
        if fuente == "API PlayDigital" and (en_pd_adh or en_modo):
            ev = []
            if en_pd_adh:
                ev.append("PlayDigital:'Bancos adheridos'")
            if en_modo:
                ev.append("activa bajo MODO")
            plan.append({
                **base,
                "estado": "DESACTIVAR" if activa_actual == 1 else "YA_INACTIVA",
                "categoria": "bancos_adheridos_modo",
                "motivo": f"Campaña multi-banco ya cubierta ({' + '.join(ev)})",
                "despues_activa": 0,
            })
            continue

        # 3. Vencidas verificadas
        if hoy_iso and ff and ff < hoy_iso:
            plan.append({
                **base,
                "estado": "DESACTIVAR" if activa_actual == 1 else "YA_INACTIVA",
                "categoria": "vencida",
                "motivo": f"Fecha fin vencida ({ff} < {hoy_iso})",
                "despues_activa": 0,
            })
            continue

        # 4. Cualquier otra promo propia (ej. Payway o estacional con clave propia) -> CONSERVAR
        plan.append({
            **base,
            "estado": "CONSERVAR",
            "categoria": "otra_propia",
            "motivo": f"Promo propia de Santander ({fuente or 'sin fuente'})",
            "despues_activa": activa_actual,
        })

    return plan


def imprimir_plan(plan: Sequence[dict], modo_apply: bool, max_muestra: int = 15) -> None:
    etiqueta = "APPLY" if modo_apply else "DRY-RUN (solo lectura)"
    print(f"=== SANEAMIENTO BANCO SANTANDER 'BANCOS ADHERIDOS' [{etiqueta}] ===")

    desactivar = [x for x in plan if x["estado"] == "DESACTIVAR"]
    conservar = [x for x in plan if x["estado"] == "CONSERVAR"]
    omitidas_rev = [x for x in plan if x["estado"] == "OMITIDA_EN_REVISION"]

    por_cat: Dict[str, int] = {}
    for x in plan:
        por_cat[x["categoria"]] = por_cat.get(x["categoria"], 0) + 1

    print(f"\nTotal filas activas Banco Santander analizadas: {len(plan)}")
    print("Desglose por categoría:", por_cat)

    print(f"\n--- A CONSERVAR ({len(conservar)}) ---")
    for item in conservar:
        print(
            f"  [CONSERVAR] ID={item['id']} | {item['comercio']} ({item['porcentaje']}% · "
            f"tope=${item['tope_reintegro']} · ff={item['fecha_fin'] or 'vacío'} · {item['fuente']}) — {item['motivo']}"
        )

    if omitidas_rev:
        print(f"\n--- OMITIDAS POR en_revision=1 ({len(omitidas_rev)}) ---")
        for item in omitidas_rev:
            print(f"  [OMITIDA] ID={item['id']} | {item['comercio']}")

    print(f"\n--- A DESACTIVAR ({len(desactivar)}; mostrando hasta {max_muestra}) ---")
    for item in desactivar[:max_muestra]:
        print(
            f"  [DESACTIVAR] ID={item['id']} | {item['comercio']} ({item['porcentaje']}% · "
            f"tope=${item['tope_reintegro']} · ff={item['fecha_fin'] or 'vacío'}) — {item['motivo']}"
        )
        print(f"    ANTES -> DESPUÉS: activa={item['antes_activa']} -> activa=0")
    if len(desactivar) > max_muestra:
        print(f"  ... y {len(desactivar) - max_muestra} filas más en el mismo lote.")

    print(
        f"\nResumen: {len(desactivar)} a desactivar (activa 1 -> 0) | "
        f"{len(conservar)} a conservar | {len(omitidas_rev)} omitidas (en_revision=1)."
    )


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Desactiva duplicados 'Bancos adheridos' en Banco Santander (--dry-run por defecto)."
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
        help="Aplica los UPDATEs (activa = 0) en Turso en transacción respetando en_revision = 0.",
    )
    parser.add_argument(
        "--hoy",
        default="",
        help="Fecha de referencia YYYY-MM-DD (default: fecha actual ART).",
    )
    args = parser.parse_args(argv)
    modo_apply = bool(args.apply)

    _cargar_env(REPO_ROOT / ".env")
    import actualizar_promos_turso as apt  # noqa: E402
    import api_promos  # noqa: E402

    if not api_promos.usar_turso():
        print("ERROR: TURSO_DATABASE_URL y TURSO_AUTH_TOKEN no están configuradas.", file=sys.stderr)
        return 2

    from datetime import datetime

    hoy_iso = args.hoy.strip() or datetime.now(apt.TZ_AR).strftime("%Y-%m-%d")

    filas_santander = api_promos.turso_query(
        """
        SELECT id, entidad, comercio, porcentaje, tope_reintegro, dias_semana, fecha_fin,
               fuente, COALESCE(clave_externa, '') AS clave_externa,
               activa, COALESCE(en_revision, 0) AS en_revision
        FROM promociones
        WHERE COALESCE(activa, 0) = 1 AND UPPER(TRIM(entidad)) = 'BANCO SANTANDER'
        ORDER BY id
        """
    )
    filas_modo = api_promos.turso_query(
        """
        SELECT comercio
        FROM promociones
        WHERE COALESCE(activa, 0) = 1 AND COALESCE(en_revision, 0) = 0
          AND UPPER(TRIM(entidad)) = 'MODO'
        """
    )
    comercios_modo = {
        apt.normalizar_clave(apt.limpiar_comercio(r.get("comercio") or ""))
        for r in filas_modo
    }

    adheridos_pd, propios_pd = consultar_comercios_santander_playdigital()
    plan = construir_plan(
        filas_santander=filas_santander,
        comercios_modo_activos=comercios_modo,
        comercios_pd_adheridos=adheridos_pd,
        comercios_pd_propios=propios_pd,
        hoy_iso=hoy_iso,
    )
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
            "WHERE id = ? AND UPPER(TRIM(entidad)) = 'BANCO SANTANDER' AND COALESCE(en_revision, 0) = 0",
            (item["id"],),
        ))
        ids_desactivados.append(item["id"])

    if not ids_desactivados:
        print("\nNo hay filas pendientes para desactivar.")
        return 0

    stmts.append(("COMMIT", ()))
    api_promos.turso_execute_pipeline(stmts)
    print(
        f"\n[OK] Se desactivaron {len(ids_desactivados)} filas duplicadas de Banco Santander en Turso "
        f"(en_revision=1 y promos propias protegidas)."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
