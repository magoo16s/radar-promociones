#!/usr/bin/env python3
"""
Auditoría diaria de solo lectura para Radar de Promociones.

Consulta únicamente:
  - Turso `/v2/pipeline` (solo SELECT sobre promociones activas)
  - Render `GET /promos` (solo lectura)

Verifica:
  1. Paridad de total activas/visibles en Turso vs Render (y duplicados/desfase de IDs).
  2. Promociones con `fecha_fin` vencida y `activa = 1`.
  3. Conteo por `tipo_entidad` y `entidad`.
  4. Integridad de Mercado Pago (cantidad mínima, comercios esperados y ausencia de duplicados).
  5. Topes sospechosos (años 2020..2039, < 100, > 5.000.000, negativos, o desfase vs `vigencia_detalle`).
  6. Discrepancias entre `porcentaje` y el porcentaje explícito en `vigencia_detalle`
     (ignorando 2x1 y promociones de solo cuotas sin interés).

Imprime un reporte corto apto para enviar por Telegram y sale con código 0 si todo está OK
o 1 si se detectan alertas. No ejecuta ningún UPDATE/INSERT/DELETE ni modifica cachés.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

import requests

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from actualizar_promos_turso import (  # noqa: E402
    TOPE_REINTEGRO_ANOMALO_UMBRAL,
    TOPE_REINTEGRO_API_ESTRUCTURADA_MAX,
    TZ_AR,
    _es_fuente_tope_estructurado_confiable,
    _menciona_sin_tope,
    _turso_pipeline_url,
    es_tope_anomalo,
    inferir_tipo_entidad,
    normalizar_clave,
    turso_query,
    validar_fecha_iso_estricta,
    validar_porcentaje_vs_vigencia_detalle,
)
from cobertura_niveles import (  # noqa: E402
    cargar_config_cobertura,
    cargar_snapshot_cobertura,
    formatear_alertas_cobertura,
    formatear_informativas_cobertura,
    verificar_cobertura_y_niveles,
)

DEFAULT_RENDER_BASE_URL = "https://radar-promociones.onrender.com"
MP_MIN_PROMOS_ESPERADAS_DEFAULT = 15
MP_COMERCIOS_ESPERADOS_DEFAULT: Tuple[str, ...] = (
    "Supermercados adheridos",
    "Mercado Pago",
    "Mercado Libre",
    "Burger King",
    "Farmacity",
)

_RE_TOPE_EN_VIGENCIA = re.compile(
    r"tope(?:\s+m[aá]ximo)?(?:\s+de\s+(?:reintegro|devoluci[oó]n|descuento|ahorro))?"
    r"(?:[^.$\n]{0,35}?)\$\s*([\d.]+)",
    flags=re.IGNORECASE,
)

TOPE_API_GALICIA_VERIFICADO_MAX = 500_000
_RE_URL_GALICIA_DETALLE = re.compile(
    r"^https?://(?:www\.)?beneficios\.galicia\.ar/detalle/\d+",
    flags=re.IGNORECASE,
)
_RE_MONTO_NUMERICO = re.compile(r"(?<!\d)\d{1,3}(?:[.,]\d{3})+(?!\d)|(?<!\d)\d{4,}(?!\d)")

SQL_SELECT_ACTIVAS_TURSO = """
SELECT
    id,
    entidad,
    tipo_entidad,
    segmento,
    rubro,
    comercio,
    COALESCE(canal_valido, '') AS canal_valido,
    dias_semana,
    porcentaje,
    tope_reintegro,
    frecuencia_tope,
    cuotas_sin_interes,
    vigencia_detalle,
    COALESCE(exclusiones_criticas, '') AS exclusiones_criticas,
    fuente,
    COALESCE(url_fuente, '') AS url_fuente,
    fecha_fin,
    estado_auditoria,
    COALESCE(en_revision, 0) AS en_revision,
    COALESCE(activa, 0) AS activa,
    COALESCE(clave_externa, '') AS clave_externa
FROM promociones
WHERE COALESCE(activa, 0) = 1
ORDER BY id ASC
"""

SQL_TOP_BUSQUEDAS_FALLIDAS_7D = """
SELECT
    LOWER(TRIM(query)) AS query_norm,
    COUNT(*) AS total
FROM busquedas_fallidas
WHERE fecha >= ?
  AND TRIM(COALESCE(query, '')) != ''
GROUP BY LOWER(TRIM(query))
ORDER BY COUNT(*) DESC, MAX(fecha) DESC
LIMIT ?
"""


def cargar_env_local(env_path: Optional[Path] = None) -> Dict[str, str]:
    """Lee variables de un archivo .env local sin sobrescribir os.environ."""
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
    env_local = cargar_env_local(env_path)
    url = (os.getenv("TURSO_DATABASE_URL") or env_local.get("TURSO_DATABASE_URL") or "").strip()
    token = (os.getenv("TURSO_AUTH_TOKEN") or env_local.get("TURSO_AUTH_TOKEN") or "").strip()
    return url, token


def consultar_activas_turso(turso_url: str, turso_token: str) -> List[dict]:
    """Consulta en modo estrictamente solo lectura todas las promociones con activa=1 en Turso."""
    pipeline_url = _turso_pipeline_url(turso_url)
    return turso_query(pipeline_url, turso_token, SQL_SELECT_ACTIVAS_TURSO)


def consultar_top_busquedas_fallidas_turso(
    turso_url: str,
    turso_token: str,
    dias: int = 7,
    limite: int = 5,
    hoy_iso: str = "",
) -> List[dict]:
    """
    Consulta en modo solo lectura y no bloqueante el Top N de busquedas_fallidas
    de los últimos N días agrupado por LOWER(TRIM(query)).
    Si la tabla aún no existe o ocurre cualquier error, devuelve [] sin ensuciar logs.
    """
    try:
        ref_date = (
            date.fromisoformat(hoy_iso)
            if validar_fecha_iso_estricta(hoy_iso)
            else datetime.now(TZ_AR).date()
        )
        desde_iso = (ref_date - timedelta(days=max(1, int(dias)))).isoformat()
        pipeline_url = _turso_pipeline_url(turso_url)
        rows = turso_query(
            pipeline_url,
            turso_token,
            SQL_TOP_BUSQUEDAS_FALLIDAS_7D,
            (desde_iso, max(1, int(limite))),
        )
        resultados: List[dict] = []
        for row in rows:
            q_norm = str(row.get("query_norm") or "").strip()
            total = int(row.get("total") or 0)
            if q_norm and total > 0:
                resultados.append({"query_norm": q_norm, "total": total})
        return resultados
    except Exception:
        return []


def consultar_promos_render(
    base_url: str = DEFAULT_RENDER_BASE_URL,
    timeout: int = 45,
    retries: int = 3,
) -> List[dict]:
    """Ejecuta GET /promos contra Render (solo lectura) y devuelve la lista de promos."""
    url = f"{base_url.rstrip('/')}/promos"
    last_exc: Optional[Exception] = None
    for intento in range(1, max(1, retries) + 1):
        try:
            resp = requests.get(
                url,
                headers={"User-Agent": "radar-promociones-auditoria/1.0"},
                timeout=timeout,
            )
            resp.raise_for_status()
            data = resp.json()
            if isinstance(data, list):
                return [item for item in data if isinstance(item, dict)]
            if isinstance(data, dict):
                items = data.get("items", data.get("promos"))
                if isinstance(items, list):
                    return [item for item in items if isinstance(item, dict)]
            raise ValueError(f"Formato inesperado en GET {url}: {type(data).__name__}")
        except (requests.RequestException, ValueError) as exc:
            last_exc = exc
            if intento < retries:
                time.sleep(2 * intento)
    raise RuntimeError(f"Error consultando GET {url}: {last_exc}")


def _es_visible_en_render(row: dict) -> bool:
    """Replica el criterio de visibilidad pública de GET /promos en api_promos.py."""
    activa = int(row.get("activa") or 0) == 1
    en_rev = int(row.get("en_revision") or 0) == 1
    estado = str(row.get("estado_auditoria") or "Verificada").strip()
    return activa and (not en_rev) and estado != "Vencida"


def verificar_paridad_turso_render(
    promos_turso_activas: Sequence[dict],
    promos_render: Sequence[dict],
) -> Dict[str, Any]:
    """Compara totales e IDs de promos activas/visibles en Turso frente a GET /promos de Render."""
    total_activas_turso = len(promos_turso_activas)
    visibles_turso = [r for r in promos_turso_activas if _es_visible_en_render(r)]
    en_revision_turso = sum(1 for r in promos_turso_activas if int(r.get("en_revision") or 0) == 1)
    vencidas_estado_turso = sum(
        1
        for r in promos_turso_activas
        if str(r.get("estado_auditoria") or "Verificada").strip() == "Vencida"
    )

    ids_visibles_turso = {
        int(r["id"]) for r in visibles_turso if r.get("id") is not None
    }
    ids_render_list = [
        int(r["id"]) for r in promos_render if isinstance(r, dict) and r.get("id") is not None
    ]
    ids_render_set = set(ids_render_list)

    duplicados_render = len(ids_render_list) - len(ids_render_set)
    faltan_en_render = sorted(ids_visibles_turso - ids_render_set)
    sobran_en_render = sorted(ids_render_set - ids_visibles_turso)

    total_render = len(promos_render)
    total_visibles_turso = len(visibles_turso)
    diff_activas = total_render - total_activas_turso
    diff_visibles = total_render - total_visibles_turso

    ok = (
        diff_visibles == 0
        and duplicados_render == 0
        and not faltan_en_render
        and not sobran_en_render
    )
    return {
        "ok": ok,
        "total_activas_turso": total_activas_turso,
        "total_visibles_turso": total_visibles_turso,
        "en_revision_turso": en_revision_turso,
        "vencidas_estado_turso": vencidas_estado_turso,
        "total_render": total_render,
        "diff_activas": diff_activas,
        "diff_visibles": diff_visibles,
        "duplicados_render": duplicados_render,
        "faltan_en_render": faltan_en_render,
        "sobran_en_render": sobran_en_render,
    }


def detectar_vencidas_activas(
    promos_turso_activas: Sequence[dict],
    hoy_iso: str,
) -> List[Dict[str, Any]]:
    """Detecta promos con activa=1 cuya fecha_fin válida ISO sea anterior a hoy_iso."""
    hoy_valido = validar_fecha_iso_estricta(hoy_iso)
    if not hoy_valido:
        raise ValueError(f"hoy_iso inválido: {hoy_iso!r}")

    hallazgos: List[Dict[str, Any]] = []
    for row in promos_turso_activas:
        if int(row.get("activa", 1) or 0) != 1:
            continue
        fecha_fin = validar_fecha_iso_estricta(row.get("fecha_fin"))
        if fecha_fin and fecha_fin < hoy_valido:
            hallazgos.append(
                {
                    "id": row.get("id"),
                    "entidad": str(row.get("entidad") or "").strip(),
                    "comercio": str(row.get("comercio") or "").strip(),
                    "fecha_fin": fecha_fin,
                    "estado_auditoria": str(row.get("estado_auditoria") or "").strip(),
                }
            )
    hallazgos.sort(key=lambda x: (x["fecha_fin"], int(x["id"] or 0)))
    return hallazgos


def contar_por_entidad_y_tipo(promos_turso_activas: Sequence[dict]) -> Dict[str, Any]:
    """Agrupa conteos de promos activas por tipo_entidad y por par (tipo_entidad, entidad)."""
    por_tipo: Counter[str] = Counter()
    por_entidad_tipo: Counter[Tuple[str, str]] = Counter()
    entidades_por_tipo: Dict[str, set[str]] = defaultdict(set)

    for row in promos_turso_activas:
        entidad = str(row.get("entidad") or "").strip() or "(Sin entidad)"
        tipo_raw = str(row.get("tipo_entidad") or "").strip()
        tipo = tipo_raw or inferir_tipo_entidad(entidad)
        por_tipo[tipo] += 1
        por_entidad_tipo[(tipo, entidad)] += 1
        entidades_por_tipo[tipo].add(entidad)

    detalle = [
        {"tipo_entidad": tipo, "entidad": ent, "total": cnt}
        for (tipo, ent), cnt in sorted(
            por_entidad_tipo.items(),
            key=lambda kv: (-kv[1], kv[0][0], kv[0][1]),
        )
    ]
    return {
        "total": len(promos_turso_activas),
        "por_tipo": dict(sorted(por_tipo.items(), key=lambda kv: (-kv[1], kv[0]))),
        "entidades_unicas_por_tipo": {
            t: len(s) for t, s in sorted(entidades_por_tipo.items())
        },
        "detalle": detalle,
    }


def _to_int_safe(val: Any) -> int:
    try:
        return int(round(float(0 if val in (None, "", False) else val)))
    except (TypeError, ValueError):
        return 0


def verificar_mercado_pago(
    promos_turso_activas: Sequence[dict],
    min_esperadas: int = MP_MIN_PROMOS_ESPERADAS_DEFAULT,
    comercios_esperados: Sequence[str] = MP_COMERCIOS_ESPERADOS_DEFAULT,
) -> Dict[str, Any]:
    """
    Audita las promociones activas de Mercado Pago:
    - Cantidad total >= min_esperadas.
    - Presencia de comercios esperados (normalizados).
    - Ausencia de duplicados por clave_externa no vacía o por firma semántica
      (comercio + días + porcentaje + cuotas + canal_valido, y si ambos son 0, incluye vigencia_detalle),
      evitando falsos positivos cuando un comercio ofrece descuento % y cuotas por separado
      o beneficios diferenciados por canal (online vs presencial).
    """
    mp_rows = [
        r
        for r in promos_turso_activas
        if normalizar_clave(str(r.get("entidad") or "")) == "mercado pago"
    ]

    comercios_presentes = {
        normalizar_clave(str(r.get("comercio") or "")) for r in mp_rows
    }
    faltantes_esperados = [
        c for c in comercios_esperados if normalizar_clave(c) not in comercios_presentes
    ]

    duplicados: List[Dict[str, Any]] = []
    por_clave_ext: Dict[str, List[dict]] = defaultdict(list)
    por_firma: Dict[Tuple[Any, ...], List[dict]] = defaultdict(list)

    for row in mp_rows:
        clave_ext = str(row.get("clave_externa") or "").strip().lower()
        if clave_ext:
            por_clave_ext[clave_ext].append(row)

        com_n = normalizar_clave(str(row.get("comercio") or ""))
        dias_n = normalizar_clave(str(row.get("dias_semana") or ""))
        canal_n = normalizar_clave(str(row.get("canal_valido") or ""))
        pct = _to_int_safe(row.get("porcentaje"))
        cuotas = _to_int_safe(row.get("cuotas_sin_interes"))
        if pct == 0 and cuotas == 0:
            vig_n = normalizar_clave(str(row.get("vigencia_detalle") or ""))
            firma: Tuple[Any, ...] = (com_n, dias_n, pct, cuotas, canal_n, vig_n)
        else:
            firma = (com_n, dias_n, pct, cuotas, canal_n)
        por_firma[firma].append(row)

    pares_reportados: set[Tuple[int, ...]] = set()
    for clave_ext, grupo in por_clave_ext.items():
        if len(grupo) > 1:
            ids = tuple(sorted(_to_int_safe(r.get("id")) for r in grupo))
            pares_reportados.add(ids)
            duplicados.append(
                {
                    "criterio": "clave_externa",
                    "clave": clave_ext,
                    "comercio": str(grupo[0].get("comercio") or "").strip(),
                    "ids": list(ids),
                }
            )

    for firma, grupo in por_firma.items():
        if len(grupo) > 1:
            ids = tuple(sorted(_to_int_safe(r.get("id")) for r in grupo))
            if ids in pares_reportados:
                continue
            pares_reportados.add(ids)
            duplicados.append(
                {
                    "criterio": "comercio_beneficio",
                    "clave": " | ".join(str(x) for x in firma),
                    "comercio": str(grupo[0].get("comercio") or "").strip(),
                    "ids": list(ids),
                }
            )

    bajo_minimo = len(mp_rows) < int(min_esperadas)
    ok = (not bajo_minimo) and (not faltantes_esperados) and (not duplicados)
    return {
        "ok": ok,
        "total": len(mp_rows),
        "min_esperadas": int(min_esperadas),
        "bajo_minimo": bajo_minimo,
        "faltantes_esperados": faltantes_esperados,
        "duplicados": duplicados,
    }


def _extraer_topes_explicitos_vigencia(vigencia_detalle: Any) -> List[int]:
    txt = str(vigencia_detalle or "").strip()
    if not txt:
        return []
    encontrados: List[int] = []
    for m in _RE_TOPE_EN_VIGENCIA.finditer(txt):
        num = m.group(1).replace(".", "")
        if not num.isdigit():
            continue
        val = int(num)
        if not es_tope_anomalo(val)[0] and val not in encontrados:
            encontrados.append(val)
    return encontrados


def _es_tope_verificado_api_galicia(row: dict, tope_int: int) -> bool:
    """
    Excepción estricta para topes verificados de `API Galicia` (ej. Galicia Uruguay
    con tope ARS $250.000 / $500.000 en el BFF oficial):
      - `fuente == 'API Galicia'`
      - `url_fuente` apunta a `beneficios.galicia.ar/detalle/<id>`
      - `0 < tope_reintegro <= 500000`
      - el monto exacto figura en `exclusiones_criticas` (normalizando separadores de miles).
    """
    if tope_int <= 0 or tope_int > TOPE_API_GALICIA_VERIFICADO_MAX:
        return False
    if str(row.get("fuente") or "").strip() != "API Galicia":
        return False
    url = str(row.get("url_fuente") or "").strip()
    if not _RE_URL_GALICIA_DETALLE.search(url):
        return False
    excl = str(row.get("exclusiones_criticas") or "")
    if not excl:
        return False
    for m in _RE_MONTO_NUMERICO.finditer(excl):
        digitos = m.group(0).replace(".", "").replace(",", "")
        if digitos.isdigit() and int(digitos) == tope_int:
            return True
    return False


def detectar_topes_sospechosos(promos_turso_activas: Sequence[dict]) -> List[Dict[str, Any]]:
    """
    Detecta topes sospechosos en promos activas:
    - Topes anómalos vía `es_tope_anomalo` (años 2020..2039, < 100, > 5.000.000, negativos).
    - Tope positivo cuando `vigencia_detalle` declara explícitamente 'sin tope' / 'sin límite'.
    - Desfase entre `tope_reintegro` y un monto `Tope: $X` explícito en `vigencia_detalle`.
    """
    hallazgos: List[Dict[str, Any]] = []
    for row in promos_turso_activas:
        tope_raw = row.get("tope_reintegro", 0)
        vig = str(row.get("vigencia_detalle") or "").strip()
        es_anom, motivo = es_tope_anomalo(tope_raw)
        if es_anom:
            hallazgos.append(
                {
                    "id": row.get("id"),
                    "entidad": str(row.get("entidad") or "").strip(),
                    "comercio": str(row.get("comercio") or "").strip(),
                    "tope_reintegro": tope_raw,
                    "motivo": motivo,
                    "vigencia_detalle": vig,
                }
            )
            continue

        tope_int = _to_int_safe(tope_raw)
        fuente_row = str(row.get("fuente") or "").strip()
        es_api_galicia = normalizar_clave(fuente_row) == "api galicia"
        respaldado = (
            _es_tope_verificado_api_galicia(row, tope_int)
            if es_api_galicia
            else (
                _es_fuente_tope_estructurado_confiable(fuente_row)
                and tope_int <= TOPE_REINTEGRO_API_ESTRUCTURADA_MAX
            )
        )
        if tope_int >= TOPE_REINTEGRO_ANOMALO_UMBRAL and not respaldado:
            hallazgos.append(
                {
                    "id": row.get("id"),
                    "entidad": str(row.get("entidad") or "").strip(),
                    "comercio": str(row.get("comercio") or "").strip(),
                    "tope_reintegro": tope_int,
                    "motivo": f"tope_excesivo_sin_respaldo_api:{tope_int}",
                    "vigencia_detalle": vig,
                }
            )
            continue

        if tope_int > 0 and _menciona_sin_tope(vig):
            hallazgos.append(
                {
                    "id": row.get("id"),
                    "entidad": str(row.get("entidad") or "").strip(),
                    "comercio": str(row.get("comercio") or "").strip(),
                    "tope_reintegro": tope_int,
                    "motivo": "tope_positivo_con_texto_sin_tope",
                    "vigencia_detalle": vig,
                }
            )
            continue

        topes_vig = _extraer_topes_explicitos_vigencia(vig)
        if topes_vig and tope_int not in topes_vig:
            vig_str = ",".join(str(t) for t in topes_vig)
            hallazgos.append(
                {
                    "id": row.get("id"),
                    "entidad": str(row.get("entidad") or "").strip(),
                    "comercio": str(row.get("comercio") or "").strip(),
                    "tope_reintegro": tope_int,
                    "motivo": f"tope_difiere_de_vigencia:{tope_int}_vs_{vig_str}",
                    "vigencia_detalle": vig,
                }
            )

    hallazgos.sort(key=lambda x: int(x["id"] or 0))
    return hallazgos


def detectar_discrepancias_porcentaje(promos_turso_activas: Sequence[dict]) -> List[Dict[str, Any]]:
    """
    Detecta discrepancias entre `porcentaje` y el porcentaje explícito en `vigencia_detalle`,
    reutilizando `validar_porcentaje_vs_vigencia_detalle` (ignora 2x1 y solo cuotas sin interés).
    """
    hallazgos: List[Dict[str, Any]] = []
    for row in promos_turso_activas:
        ok, motivo, pcts_vig = validar_porcentaje_vs_vigencia_detalle(row)
        if not ok:
            hallazgos.append(
                {
                    "id": row.get("id"),
                    "entidad": str(row.get("entidad") or "").strip(),
                    "comercio": str(row.get("comercio") or "").strip(),
                    "porcentaje": row.get("porcentaje"),
                    "porcentajes_vigencia": pcts_vig,
                    "motivo": motivo,
                    "vigencia_detalle": str(row.get("vigencia_detalle") or "").strip(),
                }
            )
    hallazgos.sort(key=lambda x: int(x["id"] or 0))
    return hallazgos


def ejecutar_auditoria(
    promos_turso_activas: Sequence[dict],
    promos_render: Sequence[dict],
    hoy_iso: str,
    mp_min_promos: int = MP_MIN_PROMOS_ESPERADAS_DEFAULT,
    mp_comercios_esperados: Sequence[str] = MP_COMERCIOS_ESPERADOS_DEFAULT,
    busquedas_fallidas_7d: Sequence[dict] = (),
    cobertura_config: Optional[Dict[str, Any]] = None,
    api_metrics: Sequence[dict] = (),
    snapshot_anterior: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Ejecuta todas las validaciones de auditoría diaria en memoria y devuelve el diagnóstico."""
    paridad = verificar_paridad_turso_render(promos_turso_activas, promos_render)
    vencidas = detectar_vencidas_activas(promos_turso_activas, hoy_iso=hoy_iso)
    conteo = contar_por_entidad_y_tipo(promos_turso_activas)
    mercado_pago = verificar_mercado_pago(
        promos_turso_activas,
        min_esperadas=mp_min_promos,
        comercios_esperados=mp_comercios_esperados,
    )
    topes_sospechosos = detectar_topes_sospechosos(promos_turso_activas)
    discrepancias_pct = detectar_discrepancias_porcentaje(promos_turso_activas)
    cobertura_niveles = verificar_cobertura_y_niveles(
        promos_activas=promos_turso_activas,
        config=cobertura_config,
        api_metrics=api_metrics,
        snapshot_anterior=snapshot_anterior,
        evaluar_cobertura_global=bool(cobertura_config),
    )

    alertas: List[str] = []
    if not paridad["ok"]:
        alertas.append(
            f"paridad_turso_render(activas={paridad['total_activas_turso']},"
            f"visibles={paridad['total_visibles_turso']},render={paridad['total_render']})"
        )
    if vencidas:
        alertas.append(f"vencidas_activas={len(vencidas)}")
    if not mercado_pago["ok"]:
        alertas.append(
            f"mercado_pago(total={mercado_pago['total']},"
            f"faltantes={len(mercado_pago['faltantes_esperados'])},"
            f"dupes={len(mercado_pago['duplicados'])})"
        )
    if topes_sospechosos:
        alertas.append(f"topes_sospechosos={len(topes_sospechosos)}")
    if discrepancias_pct:
        alertas.append(f"discrepancias_pct={len(discrepancias_pct)}")
    if not cobertura_niveles["ok"]:
        alertas.extend(cobertura_niveles["alertas"])

    return {
        "fecha": validar_fecha_iso_estricta(hoy_iso) or hoy_iso,
        "ok": len(alertas) == 0,
        "alertas": alertas,
        "paridad": paridad,
        "vencidas_activas": vencidas,
        "conteo_entidad_tipo": conteo,
        "mercado_pago": mercado_pago,
        "topes_sospechosos": topes_sospechosos,
        "discrepancias_pct": discrepancias_pct,
        "cobertura_niveles": cobertura_niveles,
        "busquedas_fallidas_7d": list(busquedas_fallidas_7d),
    }


def _resumir_muestra(items: Sequence[str], max_muestra: int) -> str:
    if not items:
        return ""
    mostrados = list(items[:max_muestra])
    restantes = len(items) - len(mostrados)
    if restantes > 0:
        mostrados.append(f"+{restantes} más")
    return " | ".join(mostrados)


def formatear_reporte_telegram(
    resultado: Dict[str, Any],
    max_muestra: int = 5,
) -> str:
    """Formatea un reporte breve y legible para enviar por Telegram (sin exceder 4096 chars)."""
    ok = bool(resultado.get("ok"))
    fecha = resultado.get("fecha", "")
    alertas = resultado.get("alertas") or []
    paridad = resultado["paridad"]
    conteo = resultado["conteo_entidad_tipo"]
    vencidas = resultado["vencidas_activas"]
    mp = resultado["mercado_pago"]
    topes = resultado["topes_sospechosos"]
    pcts = resultado["discrepancias_pct"]

    icono = "✅" if ok else "⚠️"
    estado_txt = "OK" if ok else f"{len(alertas)} alerta(s)"
    lineas: List[str] = [
        f"{icono} Auditoría diaria Radar Promos ({fecha}) · {estado_txt}",
        "",
    ]

    # 1. Paridad Turso vs Render (compara visibles vs Render; activas/excluidas como info)
    ico_par = "✅" if paridad["ok"] else "🚨"
    linea_par = (
        f"{ico_par} Turso vs Render: "
        f"{paridad['total_activas_turso']} activas "
        f"(visibles {paridad['total_visibles_turso']}) vs {paridad['total_render']} Render "
        f"(Δ {paridad['diff_visibles']:+d})"
    )
    extras_par: List[str] = []
    if paridad["en_revision_turso"]:
        extras_par.append(f"en_rev={paridad['en_revision_turso']}")
    if paridad["vencidas_estado_turso"]:
        extras_par.append(f"venc_estado={paridad['vencidas_estado_turso']}")
    if paridad["duplicados_render"]:
        extras_par.append(f"dupes_render={paridad['duplicados_render']}")
    if paridad["faltan_en_render"]:
        extras_par.append(f"faltan={len(paridad['faltan_en_render'])}")
    if paridad["sobran_en_render"]:
        extras_par.append(f"sobran={len(paridad['sobran_en_render'])}")
    if extras_par:
        linea_par += f" [{', '.join(extras_par)}]"
    lineas.append(linea_par)

    # 2. Vencidas activas
    ico_ven = "✅" if not vencidas else "🚨"
    if not vencidas:
        lineas.append(f"{ico_ven} Vencidas con activa=1: 0")
    else:
        muestra = _resumir_muestra(
            [f"#{v['id']} {v['entidad']}·{v['comercio']} ({v['fecha_fin']})" for v in vencidas],
            max_muestra,
        )
        lineas.append(f"{ico_ven} Vencidas con activa=1: {len(vencidas)} → {muestra}")

    # 3. Mercado Pago
    ico_mp = "✅" if mp["ok"] else "🚨"
    if mp["ok"]:
        lineas.append(
            f"{ico_mp} Mercado Pago: {mp['total']} activas (mín {mp['min_esperadas']}), sin duplicados"
        )
    else:
        det_mp: List[str] = []
        if mp["bajo_minimo"]:
            det_mp.append(f"bajo mínimo ({mp['total']}<{mp['min_esperadas']})")
        if mp["faltantes_esperados"]:
            det_mp.append(f"faltan: {', '.join(mp['faltantes_esperados'][:max_muestra])}")
        if mp["duplicados"]:
            dupes_txt = _resumir_muestra(
                [f"{d['comercio']} ({d['ids']})" for d in mp["duplicados"]],
                max_muestra,
            )
            det_mp.append(f"dupes={len(mp['duplicados'])} ({dupes_txt})")
        lineas.append(f"{ico_mp} Mercado Pago: {mp['total']} activas · {'; '.join(det_mp)}")

    # 4. Topes sospechosos
    ico_tope = "✅" if not topes else "⚠️"
    if not topes:
        lineas.append(f"{ico_tope} Topes sospechosos: 0")
    else:
        muestra = _resumir_muestra(
            [f"#{t['id']} {t['entidad']}·{t['comercio']} ({t['motivo']})" for t in topes],
            max_muestra,
        )
        lineas.append(f"{ico_tope} Topes sospechosos: {len(topes)} → {muestra}")

    # 5. Discrepancias porcentaje vs vigencia_detalle
    ico_pct = "✅" if not pcts else "⚠️"
    if not pcts:
        lineas.append(f"{ico_pct} Discrepancias % vs vigencia: 0")
    else:
        muestra = _resumir_muestra(
            [f"#{p['id']} {p['entidad']}·{p['comercio']} ({p['motivo']})" for p in pcts],
            max_muestra,
        )
        lineas.append(f"{ico_pct} Discrepancias % vs vigencia: {len(pcts)} → {muestra}")

    # 5b. Cobertura de paquetes, saltos de nivel, truncamientos y fuga MODO
    cob_diag = resultado.get("cobertura_niveles")
    if isinstance(cob_diag, dict):
        alertas_cob = formatear_alertas_cobertura(cob_diag, max_items=max_muestra)
        if alertas_cob:
            lineas.append(f"⚠️ Cobertura, niveles y MODO ({len(alertas_cob)} hallazgo(s)):")
            for al_c in alertas_cob:
                lineas.append(f"  • {al_c}")
        infos_cob = formatear_informativas_cobertura(cob_diag, max_items=max_muestra)
        for inf_c in infos_cob:
            lineas.append(f"ℹ️ {inf_c}")

    # 6. Conteo compacto por tipo y entidad
    tipos_resumen = " · ".join(
        f"{tipo}: {cnt} ({conteo['entidades_unicas_por_tipo'].get(tipo, 0)} ent.)"
        for tipo, cnt in conteo["por_tipo"].items()
    )
    lineas.append("")
    lineas.append(f"🏦 Por tipo: {tipos_resumen or 'sin datos'}")

    por_tipo_entidades: Dict[str, List[str]] = defaultdict(list)
    for item in conteo["detalle"]:
        por_tipo_entidades[item["tipo_entidad"]].append(f"{item['entidad']} {item['total']}")
    for tipo, lista_ent in por_tipo_entidades.items():
        lineas.append(f"• {tipo}: {', '.join(lista_ent)}")

    # 7. Top búsquedas sin match exacto (últimos 7 días) — solo si hay al menos 1 fila
    fallidas_validas: List[Tuple[str, int]] = []
    for item in (resultado.get("busquedas_fallidas_7d") or [])[:5]:
        if not isinstance(item, dict):
            continue
        q_txt = str(item.get("query_norm") or item.get("query") or "").strip()
        tot = int(item.get("total") or 0)
        if q_txt and tot > 0:
            fallidas_validas.append((q_txt, tot))
    if fallidas_validas:
        lineas.append("")
        lineas.append("🔎 Top búsquedas sin match exacto (7 días):")
        for q_txt, tot in fallidas_validas:
            lineas.append(f"• {q_txt} ({tot})")

    return "\n".join(lineas)


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Auditoría diaria de solo lectura (Turso /v2/pipeline vs Render GET /promos)."
    )
    parser.add_argument(
        "--base-url",
        default=os.environ.get("RADAR_BASE_URL", DEFAULT_RENDER_BASE_URL),
        help=f"URL base de Render (default: {DEFAULT_RENDER_BASE_URL}).",
    )
    parser.add_argument(
        "--env-file",
        default="",
        help="Ruta opcional a archivo .env con TURSO_DATABASE_URL y TURSO_AUTH_TOKEN.",
    )
    parser.add_argument(
        "--hoy",
        default="",
        help="Fecha de referencia YYYY-MM-DD (default: fecha actual ART).",
    )
    parser.add_argument(
        "--mp-min-promos",
        type=int,
        default=MP_MIN_PROMOS_ESPERADAS_DEFAULT,
        help=f"Mínimo de promos activas esperadas para Mercado Pago (default: {MP_MIN_PROMOS_ESPERADAS_DEFAULT}).",
    )
    parser.add_argument(
        "--mp-comercios-esperados",
        default=",".join(MP_COMERCIOS_ESPERADOS_DEFAULT),
        help="Lista separada por comas de comercios esperados en Mercado Pago (vacío para desactivar).",
    )
    parser.add_argument(
        "--max-muestra",
        type=int,
        default=5,
        help="Máximo de ejemplos por categoría de alerta en el reporte Telegram (default: 5).",
    )
    parser.add_argument(
        "--cobertura-config",
        default="",
        help="Ruta opcional a JSON de cobertura (default: config/cobertura_entidades.json en bases reales).",
    )
    parser.add_argument(
        "--sin-cobertura",
        action="store_true",
        help="Desactiva el chequeo de matriz de paquetes/anclas críticas contra config/cobertura_entidades.json.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Imprime el resultado completo en formato JSON en lugar del reporte Telegram.",
    )
    return parser.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)
    hoy_iso = args.hoy.strip() or datetime.now(TZ_AR).strftime("%Y-%m-%d")
    if not validar_fecha_iso_estricta(hoy_iso):
        print(f"[ERROR] --hoy debe tener formato YYYY-MM-DD válido (recibido: {hoy_iso!r})", file=sys.stderr)
        return 2

    env_path = Path(args.env_file).expanduser() if args.env_file.strip() else None
    turso_url, turso_token = obtener_credenciales_turso(env_path=env_path)
    if not turso_url or not turso_token:
        print(
            "[ERROR] Faltan credenciales TURSO_DATABASE_URL y/o TURSO_AUTH_TOKEN (entorno o .env).",
            file=sys.stderr,
        )
        return 2

    comercios_mp = tuple(
        c.strip() for c in str(args.mp_comercios_esperados or "").split(",") if c.strip()
    )

    try:
        promos_turso = consultar_activas_turso(turso_url, turso_token)
        promos_render = consultar_promos_render(base_url=args.base_url)
    except Exception as exc:
        print(f"[ERROR] No se pudo completar la auditoría de solo lectura: {exc}", file=sys.stderr)
        return 2

    busquedas_fallidas_7d = consultar_top_busquedas_fallidas_turso(
        turso_url=turso_url,
        turso_token=turso_token,
        dias=7,
        limite=5,
        hoy_iso=hoy_iso,
    )

    cobertura_config: Optional[Dict[str, Any]] = None
    snapshot_anterior: Optional[Dict[str, Any]] = None
    if not args.sin_cobertura and (args.cobertura_config.strip() or len(promos_turso) >= 50):
        cfg_path = Path(args.cobertura_config).expanduser() if args.cobertura_config.strip() else None
        cobertura_config = cargar_config_cobertura(cfg_path)
        snapshot_anterior = cargar_snapshot_cobertura()

    resultado = ejecutar_auditoria(
        promos_turso_activas=promos_turso,
        promos_render=promos_render,
        hoy_iso=hoy_iso,
        mp_min_promos=args.mp_min_promos,
        mp_comercios_esperados=comercios_mp,
        busquedas_fallidas_7d=busquedas_fallidas_7d,
        cobertura_config=cobertura_config,
        snapshot_anterior=snapshot_anterior,
    )

    if args.json:
        print(json.dumps(resultado, ensure_ascii=False, indent=2))
    else:
        print(formatear_reporte_telegram(resultado, max_muestra=max(1, args.max_muestra)))

    return 0 if resultado["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
