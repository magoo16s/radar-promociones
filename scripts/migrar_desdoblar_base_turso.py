"""
Migra en Turso las promociones activas agrupadas (ej. 'Carrefour / Coto / Día')
de fuentes base/legacy/Gemini a filas individuales desdobladas usando
`desdoblar_promos_agrupadas` de `actualizar_promos_turso.py`.

Comportamiento:
- Por defecto corre en modo dry-run (solo lectura, no escribe en Turso ni limpia caché).
- Con `--apply`:
  1. Asegura las columnas de trazabilidad (`clave_externa`, `url_fuente_es_generica`,
     `url_comercio_oficial`, etc.) en `promociones`.
  2. Consulta en Turso las promos activas (`activa = 1`) cuya `fuente` esté en:
     - Universo Ampliado
     - Base Inicial
     - Inclusión Social
     - Base Loyalty
     - Actualización Automática Gemini
  3. Aplica `desdoblar_promos_agrupadas` de `actualizar_promos_turso.py`.
  4. Hace UPSERT de las filas hijas (matcheando por `clave_externa` determinista).
  5. Setea `activa = 0` únicamente en las filas padre que hayan sido desdobladas,
     agrupando hijos + desactivación del padre en la misma transacción.
  6. Muestra el conteo antes/después (global y por fuente).
  7. Refresca la caché de Render (`POST /cache/clear`).

Ejemplos:
    .venv/bin/python scripts/migrar_desdoblar_base_turso.py
    .venv/bin/python scripts/migrar_desdoblar_base_turso.py --dry-run
    .venv/bin/python scripts/migrar_desdoblar_base_turso.py --apply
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

from actualizar_promos_turso import (  # noqa: E402
    BATCH_SIZE,
    RENDER_CACHE_CLEAR_URL_DEFAULT,
    TZ_AR,
    _turso_pipeline_url,
    asegurar_columnas_promociones_turso,
    desdoblar_promos_agrupadas,
    limpiar_cache_render,
    normalizar_exclusiones_tags,
    serializar_exclusiones_tags,
    turso_execute_pipeline,
    turso_query,
)

FUENTES_OBJETIVO: Tuple[str, ...] = (
    "Universo Ampliado",
    "Base Inicial",
    "Inclusión Social",
    "Base Loyalty",
    "Actualización Automática Gemini",
)

COLUMNAS_EXCLUIDAS_INSERT = {"id"}
COLUMNAS_EXCLUIDAS_UPDATE = {"id", "reportes", "reportes_count", "en_revision"}
COLUMNAS_RESET_INSERT_CERO = {"reportes", "reportes_count", "en_revision"}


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


def _obtener_credenciales_turso(env_path: Optional[Path] = None) -> Tuple[str, str]:
    env_local = _cargar_env_local(env_path)
    url = (os.getenv("TURSO_DATABASE_URL") or env_local.get("TURSO_DATABASE_URL") or "").strip()
    token = (os.getenv("TURSO_AUTH_TOKEN") or env_local.get("TURSO_AUTH_TOKEN") or "").strip()
    return url, token


def _obtener_cache_clear_url(override: str = "", env_path: Optional[Path] = None) -> str:
    if override and override.strip():
        return override.strip()
    env_local = _cargar_env_local(env_path)
    return (
        os.getenv("RENDER_CACHE_CLEAR_URL")
        or env_local.get("RENDER_CACHE_CLEAR_URL")
        or RENDER_CACHE_CLEAR_URL_DEFAULT
    ).strip()


def _quote_ident(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _placeholders(cantidad: int) -> str:
    return ", ".join("?" for _ in range(cantidad))


def obtener_columnas_tabla(pipeline_url: str, auth_token: str) -> List[str]:
    cols = turso_query(pipeline_url, auth_token, "PRAGMA table_info(promociones)")
    return [str(c["name"]) for c in cols if c.get("name")]


def consultar_conteos_activas(
    pipeline_url: str,
    auth_token: str,
    fuentes: Sequence[str] = FUENTES_OBJETIVO,
) -> Dict[str, Any]:
    ph = _placeholders(len(fuentes))
    resultados = turso_execute_pipeline(
        pipeline_url,
        auth_token,
        [
            ("SELECT COUNT(*) AS total FROM promociones WHERE activa = 1", ()),
            (
                f"SELECT fuente, COUNT(*) AS total FROM promociones "
                f"WHERE activa = 1 AND fuente IN ({ph}) GROUP BY fuente",
                tuple(fuentes),
            ),
        ],
    )
    total_activas = int(resultados[0][0]["total"]) if resultados and resultados[0] else 0
    por_fuente: Dict[str, int] = {f: 0 for f in fuentes}
    if len(resultados) > 1:
        for row in resultados[1]:
            fuente = str(row.get("fuente") or "")
            if fuente in por_fuente:
                por_fuente[fuente] = int(row.get("total") or 0)
    return {
        "total_activas": total_activas,
        "objetivo_activas": sum(por_fuente.values()),
        "por_fuente": por_fuente,
    }


def consultar_promos_objetivo(
    pipeline_url: str,
    auth_token: str,
    fuentes: Sequence[str] = FUENTES_OBJETIVO,
) -> List[dict]:
    ph = _placeholders(len(fuentes))
    sql = (
        f"SELECT * FROM promociones "
        f"WHERE activa = 1 AND fuente IN ({ph}) "
        f"ORDER BY id ASC"
    )
    return turso_query(pipeline_url, auth_token, sql, tuple(fuentes))


def consultar_existentes_por_clave_externa(
    pipeline_url: str,
    auth_token: str,
    columnas_tabla: Sequence[str],
) -> Dict[str, dict]:
    if "clave_externa" not in {c.lower() for c in columnas_tabla}:
        return {}
    rows = turso_query(
        pipeline_url,
        auth_token,
        "SELECT id, clave_externa, activa, fuente FROM promociones "
        "WHERE clave_externa IS NOT NULL AND TRIM(clave_externa) != ''",
    )
    mapa: Dict[str, dict] = {}
    for row in rows:
        clave = str(row.get("clave_externa") or "").strip()
        if clave and clave not in mapa:
            mapa[clave] = row
    return mapa


def planificar_migracion(
    filas_objetivo: Sequence[dict],
    existentes_por_clave: Optional[Dict[str, dict]] = None,
) -> Dict[str, Any]:
    """
    Aplica `desdoblar_promos_agrupadas` a las filas objetivo y arma el plan de UPSERT
    de hijas + desactivación únicamente de las filas padre desdobladas.
    """
    existentes_map = existentes_por_clave or {}
    padres_por_id: Dict[int, dict] = {}
    for row in filas_objetivo:
        if row.get("id") is not None:
            padres_por_id[int(row["id"])] = row

    desdobladas = desdoblar_promos_agrupadas(list(filas_objetivo))

    hijas_por_padre: Dict[int, List[dict]] = {}
    for fila in desdobladas:
        id_origen_raw = fila.get("id_origen")
        if id_origen_raw is None:
            continue
        try:
            id_origen = int(id_origen_raw)
        except (TypeError, ValueError):
            continue
        if id_origen not in padres_por_id:
            continue
        hijas_por_padre.setdefault(id_origen, []).append(fila)

    grupos: List[Dict[str, Any]] = []
    padres_desdoblados: List[dict] = []
    hijas_totales: List[dict] = []
    a_insertar = 0
    a_actualizar = 0
    a_reactivar = 0
    delta_total_activas = 0
    delta_por_fuente: Dict[str, int] = {}
    claves_planificadas: set = set()

    for padre in filas_objetivo:
        if padre.get("id") is None:
            continue
        pid = int(padre["id"])
        hijas_raw = hijas_por_padre.get(pid, [])
        if len(hijas_raw) < 2:
            continue

        hijas_plan: List[Dict[str, Any]] = []
        fuente_padre = str(padre.get("fuente") or "")

        for hija in hijas_raw:
            clave_ext = str(hija.get("clave_externa") or "").strip()
            if clave_ext and clave_ext in claves_planificadas:
                continue
            if clave_ext:
                claves_planificadas.add(clave_ext)

            existente = existentes_map.get(clave_ext) if clave_ext else None
            if existente is not None:
                accion = "update"
                a_actualizar += 1
                existente_activa = int(existente.get("activa") or 0) == 1
                existente_fuente = str(existente.get("fuente") or "")
                if not existente_activa:
                    a_reactivar += 1
                    delta_total_activas += 1
                    delta_por_fuente[fuente_padre] = delta_por_fuente.get(fuente_padre, 0) + 1
                elif existente_fuente != fuente_padre:
                    delta_por_fuente[fuente_padre] = delta_por_fuente.get(fuente_padre, 0) + 1
                    if existente_fuente:
                        delta_por_fuente[existente_fuente] = delta_por_fuente.get(existente_fuente, 0) - 1
            else:
                accion = "insert"
                a_insertar += 1
                delta_total_activas += 1
                delta_por_fuente[fuente_padre] = delta_por_fuente.get(fuente_padre, 0) + 1

            hijas_plan.append(
                {
                    "accion": accion,
                    "existente_id": int(existente["id"]) if existente is not None else None,
                    "fila": hija,
                }
            )
            hijas_totales.append(hija)

        if len(hijas_plan) < 2:
            continue

        padres_desdoblados.append(padre)
        delta_total_activas -= 1
        delta_por_fuente[fuente_padre] = delta_por_fuente.get(fuente_padre, 0) - 1
        grupos.append({"padre": padre, "hijas": hijas_plan})

    return {
        "analizadas": len(filas_objetivo),
        "padres_desdoblados": padres_desdoblados,
        "no_desdobladas": len(filas_objetivo) - len(padres_desdoblados),
        "hijas_totales": hijas_totales,
        "a_insertar": a_insertar,
        "a_actualizar": a_actualizar,
        "a_reactivar": a_reactivar,
        "delta_total_activas": delta_total_activas,
        "delta_por_fuente": delta_por_fuente,
        "grupos": grupos,
    }


def _preparar_valores_hija(
    hija: dict,
    columnas: Sequence[str],
    hoy_iso: str,
    es_insert: bool,
) -> Dict[str, Any]:
    valores: Dict[str, Any] = {}
    for col in columnas:
        col_low = col.lower()
        if col_low == "activa":
            valores[col] = 1
        elif col_low == "url_fuente_es_generica":
            valores[col] = 1 if bool(hija.get("url_fuente_es_generica")) else 0
        elif col_low == "url_comercio_oficial":
            valores[col] = str(hija.get("url_comercio_oficial") or "").strip()
        elif col_low == "url_fuente":
            valores[col] = str(hija.get("url_fuente") or "").strip()
        elif col_low == "clave_externa":
            valores[col] = str(hija.get("clave_externa") or "").strip()
        elif col_low == "exclusiones_tags":
            valores[col] = serializar_exclusiones_tags(normalizar_exclusiones_tags(hija.get("exclusiones_tags")))
        elif col_low == "exclusiones_habituales_super":
            valores[col] = 1 if bool(hija.get("exclusiones_habituales_super")) else 0
        elif col_low == "exclusiones_habituales_texto":
            valores[col] = str(hija.get("exclusiones_habituales_texto") or "").strip()
        elif col_low == "ultima_actualizacion":
            valores[col] = hoy_iso
        elif col_low == "fecha_baja":
            valores[col] = ""
        elif es_insert and col_low in COLUMNAS_RESET_INSERT_CERO:
            valores[col] = 0
        else:
            valores[col] = hija.get(col)
    return valores


def construir_lotes_migracion(
    grupos: Sequence[Dict[str, Any]],
    columnas_tabla: Sequence[str],
    hoy_iso: str,
    batch_size: int = BATCH_SIZE,
) -> List[List[Tuple[str, Sequence[Any]]]]:
    """
    Construye lotes transaccionales donde cada fila padre y todas sus filas hijas
    quedan siempre juntas en la misma transacción (hijas primero, padre activa=0 al final).
    """
    cols_insert = [c for c in columnas_tabla if c.lower() not in COLUMNAS_EXCLUIDAS_INSERT]
    cols_update = [c for c in columnas_tabla if c.lower() not in COLUMNAS_EXCLUIDAS_UPDATE]

    sql_insert = (
        f"INSERT INTO promociones ({', '.join(_quote_ident(c) for c in cols_insert)}) "
        f"VALUES ({_placeholders(len(cols_insert))})"
    )
    sql_update = (
        f"UPDATE promociones SET {', '.join(f'{_quote_ident(c)} = ?' for c in cols_update)} "
        f"WHERE id = ?"
    )
    sql_desactivar_padre = "UPDATE promociones SET activa = 0 WHERE id = ?"

    lotes: List[List[Tuple[str, Sequence[Any]]]] = []
    lote_actual: List[Tuple[str, Sequence[Any]]] = []

    for grupo in grupos:
        padre_id = int(grupo["padre"]["id"])
        stmts_grupo: List[Tuple[str, Sequence[Any]]] = []

        for item in grupo["hijas"]:
            hija = item["fila"]
            if item["accion"] == "update":
                vals = _preparar_valores_hija(hija, cols_update, hoy_iso=hoy_iso, es_insert=False)
                params = tuple(vals[c] for c in cols_update) + (int(item["existente_id"]),)
                stmts_grupo.append((sql_update, params))
            else:
                vals = _preparar_valores_hija(hija, cols_insert, hoy_iso=hoy_iso, es_insert=True)
                params = tuple(vals[c] for c in cols_insert)
                stmts_grupo.append((sql_insert, params))

        stmts_grupo.append((sql_desactivar_padre, (padre_id,)))

        if lote_actual and len(lote_actual) + len(stmts_grupo) > batch_size:
            lotes.append(lote_actual)
            lote_actual = []
        lote_actual.extend(stmts_grupo)

    if lote_actual:
        lotes.append(lote_actual)

    return lotes


def proyectar_conteos_despues(
    conteos_antes: Dict[str, Any],
    plan: Dict[str, Any],
    fuentes: Sequence[str] = FUENTES_OBJETIVO,
) -> Dict[str, Any]:
    por_fuente: Dict[str, int] = {}
    delta_fuentes = plan.get("delta_por_fuente") or {}
    for fuente in fuentes:
        antes_f = int((conteos_antes.get("por_fuente") or {}).get(fuente, 0))
        por_fuente[fuente] = antes_f + int(delta_fuentes.get(fuente, 0))
    return {
        "total_activas": int(conteos_antes.get("total_activas", 0)) + int(plan.get("delta_total_activas", 0)),
        "objetivo_activas": sum(por_fuente.values()),
        "por_fuente": por_fuente,
    }


def _fmt_delta(antes: int, despues: int) -> str:
    diff = despues - antes
    signo = "+" if diff > 0 else ""
    return f"{signo}{diff}"


def imprimir_resumen(
    *,
    aplicar: bool,
    conteos_antes: Dict[str, Any],
    conteos_despues: Dict[str, Any],
    plan: Dict[str, Any],
    fuentes: Sequence[str] = FUENTES_OBJETIVO,
    cache_status: str = "",
    max_ejemplos: int = 15,
) -> None:
    modo = "APPLY" if aplicar else "DRY-RUN"
    etiqueta_despues = "después" if aplicar else "después (estimado)"

    print(f"=== Migración desdoble de promos agrupadas en Turso [{modo}] ===")
    print(f"Filas analizadas (activas en fuentes objetivo): {plan['analizadas']}")
    print(f"Filas padre desdobladas (activa = 0):           {len(plan['padres_desdoblados'])}")
    print(f"Filas sin cambios (se mantienen activa = 1):    {plan['no_desdobladas']}")
    print(
        f"Filas hijas (UPSERT):                           {len(plan['hijas_totales'])} "
        f"(INSERT: {plan['a_insertar']} | UPDATE: {plan['a_actualizar']})"
    )
    print("")
    print(f"Conteo antes -> {etiqueta_despues}:")
    print(
        f"  Total activas en Turso:      {conteos_antes['total_activas']} -> "
        f"{conteos_despues['total_activas']} "
        f"({_fmt_delta(conteos_antes['total_activas'], conteos_despues['total_activas'])})"
    )
    print(
        f"  Activas en fuentes objetivo: {conteos_antes['objetivo_activas']} -> "
        f"{conteos_despues['objetivo_activas']} "
        f"({_fmt_delta(conteos_antes['objetivo_activas'], conteos_despues['objetivo_activas'])})"
    )
    for fuente in fuentes:
        a = int(conteos_antes["por_fuente"].get(fuente, 0))
        d = int(conteos_despues["por_fuente"].get(fuente, 0))
        print(f"    - {fuente}: {a} -> {d} ({_fmt_delta(a, d)})")

    grupos = plan.get("grupos") or []
    if grupos and max_ejemplos > 0:
        print("")
        mostrar = min(len(grupos), max_ejemplos)
        print(f"Ejemplos de desdoble ({mostrar} de {len(grupos)} filas padre):")
        for grupo in grupos[:mostrar]:
            padre = grupo["padre"]
            hijas_txt = ", ".join(
                f"{item['fila']['comercio']} [{item['fila']['rubro']}]"
                for item in grupo["hijas"]
            )
            print(
                f"  #{padre['id']} [{padre.get('fuente', '')}] {padre.get('entidad', '')} | "
                f"{padre.get('comercio', '')} -> {hijas_txt}"
            )

    if cache_status:
        print("")
        print(f"Caché Render: {cache_status}")


def ejecutar_migracion(
    *,
    turso_url: str,
    turso_token: str,
    aplicar: bool = False,
    fuentes: Sequence[str] = FUENTES_OBJETIVO,
    cache_clear_url: str = RENDER_CACHE_CLEAR_URL_DEFAULT,
    refrescar_cache: bool = True,
    max_ejemplos: int = 15,
) -> Dict[str, Any]:
    pipeline_url = _turso_pipeline_url(turso_url)
    hoy_iso = datetime.now(TZ_AR).strftime("%Y-%m-%d")

    if aplicar:
        asegurar_columnas_promociones_turso(pipeline_url, turso_token)

    columnas_tabla = obtener_columnas_tabla(pipeline_url, turso_token)
    conteos_antes = consultar_conteos_activas(pipeline_url, turso_token, fuentes=fuentes)
    filas_objetivo = consultar_promos_objetivo(pipeline_url, turso_token, fuentes=fuentes)
    existentes_por_clave = consultar_existentes_por_clave_externa(
        pipeline_url,
        turso_token,
        columnas_tabla=columnas_tabla,
    )

    plan = planificar_migracion(filas_objetivo, existentes_por_clave=existentes_por_clave)

    lotes_ejecutados = 0
    cache_cleared = False
    cache_status = "omitido (modo dry-run)"

    if aplicar:
        lotes = construir_lotes_migracion(
            plan["grupos"],
            columnas_tabla=columnas_tabla,
            hoy_iso=hoy_iso,
        )
        for lote in lotes:
            transaccion: List[Tuple[str, Sequence[Any]]] = [("BEGIN", ())] + lote + [("COMMIT", ())]
            turso_execute_pipeline(pipeline_url, turso_token, transaccion)
            lotes_ejecutados += 1

        conteos_despues = consultar_conteos_activas(pipeline_url, turso_token, fuentes=fuentes)

        if refrescar_cache and cache_clear_url:
            cache_cleared = limpiar_cache_render(cache_clear_url)
            cache_status = "OK (refrescada)" if cache_cleared else "Falló (expirará por TTL)"
        else:
            cache_status = "omitido por configuración"
    else:
        conteos_despues = proyectar_conteos_despues(conteos_antes, plan, fuentes=fuentes)

    imprimir_resumen(
        aplicar=aplicar,
        conteos_antes=conteos_antes,
        conteos_despues=conteos_despues,
        plan=plan,
        fuentes=fuentes,
        cache_status=cache_status,
        max_ejemplos=max_ejemplos,
    )

    if not aplicar:
        print("\n[DRY-RUN] No se escribieron cambios en Turso. Ejecutá con --apply para aplicar.")

    return {
        "aplicar": aplicar,
        "conteos_antes": conteos_antes,
        "conteos_despues": conteos_despues,
        "analizadas": plan["analizadas"],
        "padres_desdoblados": len(plan["padres_desdoblados"]),
        "no_desdobladas": plan["no_desdobladas"],
        "hijas_totales": len(plan["hijas_totales"]),
        "a_insertar": plan["a_insertar"],
        "a_actualizar": plan["a_actualizar"],
        "lotes_ejecutados": lotes_ejecutados,
        "cache_cleared": cache_cleared,
    }


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Desdobla promos agrupadas activas en Turso (Universo Ampliado, Base Inicial, "
            "Inclusión Social, Base Loyalty y Actualización Automática Gemini). "
            "Por defecto corre en dry-run."
        )
    )
    modo = parser.add_mutually_exclusive_group()
    modo.add_argument(
        "--dry-run",
        action="store_true",
        help="Simula la migración en modo solo lectura sin modificar Turso (default).",
    )
    modo.add_argument(
        "--apply",
        action="store_true",
        help="Aplica los cambios en Turso y refresca la caché de Render al finalizar.",
    )
    parser.add_argument(
        "--cache-clear-url",
        default="",
        help=(
            "URL del endpoint POST /cache/clear de Render "
            f"(default: RENDER_CACHE_CLEAR_URL o {RENDER_CACHE_CLEAR_URL_DEFAULT})."
        ),
    )
    parser.add_argument(
        "--no-cache-clear",
        action="store_true",
        help="No llamar al endpoint de limpieza de caché de Render tras --apply.",
    )
    parser.add_argument(
        "--ejemplos",
        type=int,
        default=15,
        help="Cantidad máxima de filas padre desdobladas a mostrar en el resumen (default: 15).",
    )
    return parser.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)
    turso_url, turso_token = _obtener_credenciales_turso()
    if not turso_url or not turso_token:
        print(
            "Error: faltan TURSO_DATABASE_URL o TURSO_AUTH_TOKEN en el entorno o en .env.",
            file=sys.stderr,
        )
        return 1

    cache_clear_url = _obtener_cache_clear_url(args.cache_clear_url)
    ejecutar_migracion(
        turso_url=turso_url,
        turso_token=turso_token,
        aplicar=bool(args.apply),
        fuentes=FUENTES_OBJETIVO,
        cache_clear_url=cache_clear_url,
        refrescar_cache=not bool(args.no_cache_clear),
        max_ejemplos=max(0, int(args.ejemplos)),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
