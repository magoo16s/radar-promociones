#!/usr/bin/env python3
"""
Sanitizador global idempotente de invariantes en Turso para Radar Promociones.

Reglas estrictamente determinísticas (cero LLM, 100% idempotente):
  - Fecha de referencia `hoy_ART` calculada en `ZoneInfo("America/Argentina/Buenos_Aires")`.
  - Invariante 1: expira (`activa = 0`, `estado_auditoria = 'Vencida'`) filas activas con
    `COALESCE(en_revision, 0) = 0` y `fecha_fin` ISO estricta (`YYYY-MM-DD`) `< hoy_ART`.
    Nunca toca `en_revision = 1` ni `fecha_fin = ''` / `NULL` / no-ISO.
  - Invariante 2 (solo diagnóstico, cero mutaciones): cuenta activas con `en_revision = 1`
    (y cuántas de ellas tienen `fecha_fin < hoy_ART`), `tope_reintegro IS NULL`,
    `fecha_fin` vacía y `fecha_fin` no vacía con formato no-ISO.
  - Invariante 3 (opcional): con `--apply --refresh-if-changed`, dispara
    `disparar_refresh_render` solo si `expiradas > 0`.

Uso:
  .venv/bin/python scripts/sanitizar_invariantes.py --dry-run
  .venv/bin/python scripts/sanitizar_invariantes.py --apply
  .venv/bin/python scripts/sanitizar_invariantes.py --apply --refresh-if-changed
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple
from zoneinfo import ZoneInfo

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from actualizar_promos_turso import (  # noqa: E402
    _turso_pipeline_url,
    turso_query,
    validar_fecha_iso_estricta,
)
from scripts.audit_and_curate_promos import disparar_refresh_render  # noqa: E402

TZ_ART = ZoneInfo("America/Argentina/Buenos_Aires")
_ISO_DATE_GLOB = "[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]"

SQL_SELECT_VENCIDAS_ELEGIBLES = f"""
SELECT
    id,
    entidad,
    comercio,
    TRIM(COALESCE(fecha_fin, '')) AS fecha_fin,
    COALESCE(estado_auditoria, '') AS estado_auditoria
FROM promociones
WHERE COALESCE(activa, 0) = 1
  AND COALESCE(en_revision, 0) = 0
  AND TRIM(COALESCE(fecha_fin, '')) GLOB '{_ISO_DATE_GLOB}'
  AND TRIM(fecha_fin) < ?
ORDER BY id ASC
"""

SQL_SELECT_DIAGNOSTICO_ACTIVAS = """
SELECT
    id,
    entidad,
    comercio,
    tope_reintegro,
    fecha_fin,
    COALESCE(en_revision, 0) AS en_revision
FROM promociones
WHERE COALESCE(activa, 0) = 1
ORDER BY id ASC
"""


def _cargar_env_local(env_path: Optional[Path] = None) -> Dict[str, str]:
    valores: Dict[str, str] = {}
    ruta = env_path or (ROOT_DIR / ".env")
    if ruta.is_file():
        for linea in ruta.read_text(encoding="utf-8").splitlines():
            limpia = linea.strip()
            if not limpia or limpia.startswith("#") or "=" not in limpia:
                continue
            k, v = limpia.split("=", 1)
            k = k.strip()
            v = v.strip().strip('"').strip("'")
            if k:
                valores[k] = v
    return valores


def obtener_credenciales_turso(env_path: Optional[Path] = None) -> Tuple[str, str]:
    env_local = _cargar_env_local(env_path)
    url = (os.getenv("TURSO_DATABASE_URL") or env_local.get("TURSO_DATABASE_URL") or "").strip()
    token = (os.getenv("TURSO_AUTH_TOKEN") or env_local.get("TURSO_AUTH_TOKEN") or "").strip()
    return url, token


def resolver_ahora_art(now_art: Optional[datetime] = None) -> datetime:
    """Devuelve un datetime aware en `America/Argentina/Buenos_Aires`."""
    if now_art is None:
        return datetime.now(TZ_ART)
    if now_art.tzinfo is None:
        return now_art.replace(tzinfo=TZ_ART)
    return now_art.astimezone(TZ_ART)


def _hacer_turso_runner(turso_url: str, turso_token: str) -> Callable[[str, Sequence[Any]], List[dict]]:
    pipeline_url = _turso_pipeline_url(turso_url)

    def _runner(sql: str, params: Sequence[Any] = ()) -> List[dict]:
        return turso_query(pipeline_url, turso_token, sql, params)

    return _runner


def sanitizar_invariantes(
    sql_runner: Callable[[str, Sequence[Any]], List[dict]],
    *,
    hoy_iso: Optional[str] = None,
    apply: bool = False,
    now_art: Optional[datetime] = None,
    batch_size: int = 100,
) -> Dict[str, Any]:
    """
    Ejecuta las reglas determinísticas de invariantes en modo dry-run o apply.

    `sql_runner(sql, params)` debe ejecutar un statement SQL parametrizado y devolver
    `list[dict]` con las filas resultantes (o `[]` si el statement no devuelve filas).
    """
    ahora_art = resolver_ahora_art(now_art)
    if hoy_iso is not None and str(hoy_iso).strip():
        hoy_ref = validar_fecha_iso_estricta(hoy_iso)
        if not hoy_ref:
            raise ValueError(f"hoy_iso inválido: {hoy_iso!r}")
    else:
        hoy_ref = ahora_art.strftime("%Y-%m-%d")

    candidatas_raw = sql_runner(SQL_SELECT_VENCIDAS_ELEGIBLES, (hoy_ref,))
    candidatas: List[Dict[str, Any]] = []
    for row in candidatas_raw:
        ff_valida = validar_fecha_iso_estricta(row.get("fecha_fin"))
        if ff_valida and ff_valida < hoy_ref:
            candidatas.append(
                {
                    "id": int(row["id"]),
                    "entidad": str(row.get("entidad") or "").strip(),
                    "comercio": str(row.get("comercio") or "").strip(),
                    "fecha_fin": ff_valida,
                    "estado_auditoria": str(row.get("estado_auditoria") or "").strip(),
                }
            )

    ids_expirados: List[int] = []
    if apply and candidatas:
        ahora_str = ahora_art.strftime("%d/%m/%Y %H:%M")
        ids_candidatos = [c["id"] for c in candidatas]
        step = max(1, int(batch_size))
        for i in range(0, len(ids_candidatos), step):
            lote = ids_candidatos[i : i + step]
            ph = ",".join("?" for _ in lote)
            sql_upd = (
                "UPDATE promociones "
                "SET activa = 0, estado_auditoria = 'Vencida', ultima_actualizacion = ? "
                f"WHERE id IN ({ph}) "
                "AND COALESCE(activa, 0) = 1 "
                "AND COALESCE(en_revision, 0) = 0 "
                f"AND TRIM(COALESCE(fecha_fin, '')) GLOB '{_ISO_DATE_GLOB}' "
                "AND TRIM(fecha_fin) < ? "
                "RETURNING id"
            )
            params = [ahora_str, *lote, hoy_ref]
            res_upd = sql_runner(sql_upd, params)
            for r in res_upd:
                if r.get("id") is not None:
                    ids_expirados.append(int(r["id"]))

    # Invariante 2: conteos de diagnóstico sobre activas actuales (solo lectura)
    activas_diag = sql_runner(SQL_SELECT_DIAGNOSTICO_ACTIVAS, ())
    en_revision_activas = 0
    en_revision_vencidas = 0
    tope_reintegro_null = 0
    fecha_fin_vacia = 0
    fecha_fin_no_iso: List[Dict[str, Any]] = []

    for row in activas_diag:
        en_rev = int(row.get("en_revision") or 0) == 1
        ff_raw = "" if row.get("fecha_fin") is None else str(row.get("fecha_fin")).strip()
        ff_iso = validar_fecha_iso_estricta(ff_raw) if ff_raw else ""

        if en_rev:
            en_revision_activas += 1
            if ff_iso and ff_iso < hoy_ref:
                en_revision_vencidas += 1

        if row.get("tope_reintegro") is None:
            tope_reintegro_null += 1

        if not ff_raw:
            fecha_fin_vacia += 1
        elif not ff_iso:
            fecha_fin_no_iso.append(
                {
                    "id": int(row["id"]) if row.get("id") is not None else None,
                    "entidad": str(row.get("entidad") or "").strip(),
                    "comercio": str(row.get("comercio") or "").strip(),
                    "fecha_fin": ff_raw,
                }
            )

    return {
        "modo": "apply" if apply else "dry-run",
        "hoy_art": hoy_ref,
        "a_expirar": len(candidatas),
        "expiradas": len(ids_expirados),
        "ids_a_expirar": [c["id"] for c in candidatas],
        "ids_expirados": sorted(ids_expirados),
        "muestra_a_expirar": candidatas[:10],
        "diagnostico": {
            "activas_totales": len(activas_diag),
            "en_revision_activas": en_revision_activas,
            "en_revision_vencidas": en_revision_vencidas,
            "tope_reintegro_null": tope_reintegro_null,
            "fecha_fin_vacia": fecha_fin_vacia,
            "fecha_fin_no_iso": len(fecha_fin_no_iso),
            "muestra_fecha_fin_no_iso": fecha_fin_no_iso[:10],
        },
        "refresh_render": "not_requested",
    }


def formatear_resumen(res: Dict[str, Any]) -> str:
    diag = res["diagnostico"]
    lineas = [
        (
            f"[SANITIZAR][{res['modo'].upper()}] hoy_ART={res['hoy_art']} | "
            f"a_expirar={res['a_expirar']} | expiradas={res['expiradas']} | "
            f"refresh={res.get('refresh_render', 'not_requested')}"
        ),
        (
            f"[DIAGNOSTICO] activas={diag['activas_totales']} | "
            f"en_revision={diag['en_revision_activas']} (vencidas={diag['en_revision_vencidas']}) | "
            f"tope_null={diag['tope_reintegro_null']} | "
            f"fecha_fin_vacia={diag['fecha_fin_vacia']} | "
            f"fecha_fin_no_iso={diag['fecha_fin_no_iso']}"
        ),
    ]
    if res["muestra_a_expirar"]:
        muestra = ", ".join(
            f"#{c['id']} {c['entidad']}·{c['comercio']} ({c['fecha_fin']})"
            for c in res["muestra_a_expirar"][:5]
        )
        lineas.append(f"[MUESTRA] {muestra}")
    if diag["muestra_fecha_fin_no_iso"]:
        muestra_raras = ", ".join(
            f"#{c['id']} {c['entidad']}·{c['comercio']} ({c['fecha_fin']!r})"
            for c in diag["muestra_fecha_fin_no_iso"][:5]
        )
        lineas.append(f"[FECHA_FIN_NO_ISO] {muestra_raras}")
    return "\n".join(lineas)


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Sanitizador global idempotente de invariantes en Turso."
    )
    modo_group = parser.add_mutually_exclusive_group()
    modo_group.add_argument(
        "--dry-run",
        action="store_true",
        default=True,
        help="Solo lectura y reporte de cambios potenciales (default).",
    )
    modo_group.add_argument(
        "--apply",
        action="store_true",
        help="Aplica expiración de vencidas con en_revision=0 en Turso.",
    )
    parser.add_argument(
        "--refresh-if-changed",
        action="store_true",
        help="Con --apply, invalida caché de Render vía RENDER_REFRESH_URL solo si expiradas > 0.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Imprime el resultado estructurado en JSON.",
    )
    parser.add_argument(
        "--hoy",
        default="",
        help="Fecha de referencia YYYY-MM-DD (default: fecha actual en America/Argentina/Buenos_Aires).",
    )
    parser.add_argument(
        "--env-file",
        default="",
        help="Ruta opcional a archivo .env.",
    )
    return parser.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)
    env_path = Path(args.env_file).expanduser() if args.env_file.strip() else None
    env_local = _cargar_env_local(env_path)
    for k, v in env_local.items():
        if k not in os.environ:
            os.environ[k] = v

    turso_url, turso_token = obtener_credenciales_turso(env_path=env_path)
    if not turso_url or not turso_token:
        print(
            "[ERROR] Faltan credenciales TURSO_DATABASE_URL y/o TURSO_AUTH_TOKEN.",
            file=sys.stderr,
            flush=True,
        )
        return 2

    apply_flag = bool(args.apply)
    runner = _hacer_turso_runner(turso_url, turso_token)
    try:
        res = sanitizar_invariantes(
            runner,
            hoy_iso=args.hoy.strip() or None,
            apply=apply_flag,
        )
    except Exception as exc:
        print(f"[ERROR] Falló sanitizar_invariantes: {exc}", file=sys.stderr, flush=True)
        return 2

    if apply_flag and args.refresh_if_changed:
        if res["expiradas"] > 0:
            ok_ref, detalle_ref = disparar_refresh_render(timeout=45.0)
            res["refresh_render"] = f"ok:{detalle_ref}" if ok_ref else f"error:{detalle_ref}"
        else:
            res["refresh_render"] = "skipped_no_changes"
    elif args.refresh_if_changed:
        res["refresh_render"] = "skipped_dry_run"

    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2), flush=True)
    else:
        print(formatear_resumen(res), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
