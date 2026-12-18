"""
Limpia fechas repetidas en `promociones.vigencia_detalle` reutilizando
`normalizar_vigencia_detalle` de `actualizar_promos_turso.py`.

Por defecto corre en modo `--dry-run` (solo lectura). Solo escribe con `--apply`.
Ejemplos:
    .venv/bin/python limpiar_vigencia_duplicada.py --sqlite
    .venv/bin/python limpiar_vigencia_duplicada.py --turso
    .venv/bin/python limpiar_vigencia_duplicada.py --turso --apply
"""

from __future__ import annotations

import argparse
import os
import sqlite3
import sys
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

from actualizar_promos_turso import (
    _ejecutar_en_lotes,
    _turso_pipeline_url,
    normalizar_vigencia_detalle,
    turso_query,
)

SQL_SELECT_PROMOS = "SELECT id, vigencia_detalle, fecha_fin FROM promociones ORDER BY id ASC"
SQL_UPDATE_VIGENCIA = "UPDATE promociones SET vigencia_detalle = ? WHERE id = ?"


def _cargar_env_local(env_path: Optional[Path] = None) -> Dict[str, str]:
    valores: Dict[str, str] = {}
    ruta = env_path or (Path(__file__).resolve().parent / ".env")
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


def _obtener_credenciales_turso() -> Tuple[str, str]:
    env_local = _cargar_env_local()
    url = (os.getenv("TURSO_DATABASE_URL") or env_local.get("TURSO_DATABASE_URL") or "").strip()
    token = (os.getenv("TURSO_AUTH_TOKEN") or env_local.get("TURSO_AUTH_TOKEN") or "").strip()
    return url, token


def calcular_cambios(rows: Sequence[dict]) -> List[Tuple[int, str, str]]:
    """Devuelve lista de (id, antes, despues) para las filas que cambian."""
    cambios: List[Tuple[int, str, str]] = []
    for row in rows:
        pid = int(row["id"])
        antes_raw = row.get("vigencia_detalle")
        antes = "" if antes_raw is None else str(antes_raw)
        despues = normalizar_vigencia_detalle(antes, row.get("fecha_fin"))
        if antes != despues:
            cambios.append((pid, antes, despues))
    return cambios


def _leer_sqlite(db_path: Path, solo_lectura: bool) -> List[dict]:
    if not db_path.is_file():
        raise FileNotFoundError(f"No existe la base SQLite: {db_path}")
    if solo_lectura:
        conn = sqlite3.connect(f"file:{db_path.resolve()}?mode=ro", uri=True)
    else:
        conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in conn.execute(SQL_SELECT_PROMOS).fetchall()]
    finally:
        conn.close()


def _aplicar_sqlite(db_path: Path, cambios: Sequence[Tuple[int, str, str]]) -> None:
    if not cambios:
        return
    conn = sqlite3.connect(str(db_path))
    try:
        cur = conn.cursor()
        cur.executemany(
            SQL_UPDATE_VIGENCIA,
            [(despues, pid) for pid, _, despues in cambios],
        )
        conn.commit()
    finally:
        conn.close()


def _corto(texto: str, max_len: int = 60) -> str:
    limpio = " ".join(texto.split())
    if not limpio:
        return '""'
    if len(limpio) > max_len:
        return limpio[: max_len - 1] + "…"
    return limpio


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Limpia fechas duplicadas en vigencia_detalle (dry-run por defecto)."
    )
    destino = parser.add_mutually_exclusive_group(required=True)
    destino.add_argument("--sqlite", action="store_true", help="Usar base SQLite local.")
    destino.add_argument("--turso", action="store_true", help="Usar base remota Turso.")

    modo = parser.add_mutually_exclusive_group()
    modo.add_argument("--dry-run", action="store_true", default=True, help="Solo simular sin escribir (default).")
    modo.add_argument("--apply", action="store_true", help="Aplicar cambios en la base seleccionada.")

    parser.add_argument(
        "--db-path",
        default="promos_bancarias.db",
        help="Ruta a la base SQLite local cuando se usa --sqlite (default: promos_bancarias.db).",
    )
    return parser.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)
    aplicar = bool(args.apply)
    modo_txt = "apply" if aplicar else "dry-run"

    if args.sqlite:
        db_path = Path(args.db_path)
        rows = _leer_sqlite(db_path, solo_lectura=not aplicar)
        cambios = calcular_cambios(rows)
        if aplicar and cambios:
            _aplicar_sqlite(db_path, cambios)
        destino_txt = "sqlite"
    else:
        raw_url, token = _obtener_credenciales_turso()
        if not raw_url or not token:
            print("Error: faltan TURSO_DATABASE_URL o TURSO_AUTH_TOKEN en entorno o .env.", file=sys.stderr)
            return 1
        pipeline_url = _turso_pipeline_url(raw_url)
        rows = turso_query(pipeline_url, token, SQL_SELECT_PROMOS)
        cambios = calcular_cambios(rows)
        if aplicar and cambios:
            stmts = [(SQL_UPDATE_VIGENCIA, (despues, pid)) for pid, _, despues in cambios]
            _ejecutar_en_lotes(pipeline_url, token, stmts)
        destino_txt = "turso"

    quedan_vacias = sum(1 for _, _, despues in cambios if despues == "")
    verbo = "actualizadas" if aplicar else "cambiarían"
    print(f"[{destino_txt} | {modo_txt}] Analizadas: {len(rows)} | {verbo.capitalize()}: {len(cambios)} (quedan vacías: {quedan_vacias})")
    for pid, antes, despues in cambios[:5]:
        print(f"  {pid} | {_corto(antes)} -> {_corto(despues)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
