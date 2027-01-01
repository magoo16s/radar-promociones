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
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple
from zoneinfo import ZoneInfo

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
TZ_ART = ZoneInfo("America/Argentina/Buenos_Aires")
STALENESS_HORAS_DEFAULT = 48.0
PARITY_RETRY_DELAY_DEFAULT = 15.0
MP_MIN_PROMOS_ESPERADAS_DEFAULT = 15
MP_COMERCIOS_ESPERADOS_DEFAULT: Tuple[str, ...] = (
    "Coto",
    "Carrefour",
    "Mercado Libre",
    "Burger King",
    "Farmacity",
)

# Entidades validadas contra los nombres exactos existentes en Turso:
# - Tier 1: fuentes API/estructuradas principales (staleness >48h o 0 activas = alerta roja)
# - Tier 2: fuentes web/estacionales/bloqueadas en datacenter/baja rotación (warnings semanales)
TIER_1_ENTIDADES: Tuple[str, ...] = (
    "Banco Macro",
    "Banco Galicia",
    "Banco Santander",
    "MODO",
    "Mercado Pago",
    "Banco Nación",
    "Banco Ciudad",
    "Banco Comafi",
    "ICBC",
    "BBVA",
    "Banco Hipotecario",
    "Banco Credicoop",
    "Brubank",
    "Banco Supervielle",
)

TIER_2_ENTIDADES: Tuple[str, ...] = (
    "Banco Provincia",
    "Banco Patagonia",
    "Ualá",
    "Cuenta DNI",
    "Naranja X",
    "Personal Pay",
    "Banco de Corrientes",
    "Grupo Petersen",
)

_TIER_1_NORM = {normalizar_clave(e) for e in TIER_1_ENTIDADES}
_TIER_2_NORM = {normalizar_clave(e) for e in TIER_2_ENTIDADES}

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
    COALESCE(ultima_actualizacion, '') AS ultima_actualizacion,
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


def consultar_health_render(
    base_url: str = DEFAULT_RENDER_BASE_URL,
    timeout: int = 20,
    retries: int = 2,
    retry_delay: float = 5.0,
) -> Dict[str, Any]:
    """Ejecuta GET /health contra Render (solo lectura) con reintento acotado por cold start."""
    url = f"{base_url.rstrip('/')}/health"
    last_error = ""
    last_status = 0
    for intento in range(1, max(1, retries) + 1):
        try:
            resp = requests.get(
                url,
                headers={"User-Agent": "radar-promociones-auditoria/1.0"},
                timeout=timeout,
            )
            last_status = int(resp.status_code)
            if 200 <= last_status < 300:
                try:
                    data = resp.json()
                except ValueError:
                    data = {}
                if isinstance(data, dict):
                    status_txt = str(data.get("status") or "ok").strip().lower()
                    if status_txt not in ("error", "down", "unhealthy", "fail", "failed"):
                        return {
                            "ok": True,
                            "status_code": last_status,
                            "status": status_txt or "ok",
                            "intentos": intento,
                        }
                    last_error = f"status={status_txt}"
                else:
                    return {
                        "ok": True,
                        "status_code": last_status,
                        "status": "ok",
                        "intentos": intento,
                    }
            else:
                last_error = f"HTTP {last_status}"
        except requests.RequestException as exc:
            last_error = str(exc)
        if intento < retries and retry_delay > 0:
            time.sleep(retry_delay)
    return {
        "ok": False,
        "status_code": last_status,
        "error": last_error or "sin respuesta válida",
        "intentos": max(1, retries),
    }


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


def obtener_datos_con_reintento_paridad(
    turso_fetcher: Callable[[], List[dict]],
    render_fetcher: Callable[[], List[dict]],
    *,
    retry_delay: float = PARITY_RETRY_DELAY_DEFAULT,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> Tuple[List[dict], List[dict], Dict[str, Any], bool]:
    """
    Obtiene Turso y Render evaluando paridad; si la primera lectura muestra desfase
    (ej. caché/TTL en transición), espera `retry_delay` segundos y realiza 1 reintento.
    Devuelve `(promos_turso, promos_render, paridad, recuperada_en_reintento)`.
    """
    promos_turso = turso_fetcher()
    promos_render = render_fetcher()
    paridad = verificar_paridad_turso_render(promos_turso, promos_render)
    if paridad["ok"]:
        return promos_turso, promos_render, paridad, False

    if retry_delay > 0:
        sleep_fn(retry_delay)
    promos_turso_2 = turso_fetcher()
    promos_render_2 = render_fetcher()
    paridad_2 = verificar_paridad_turso_render(promos_turso_2, promos_render_2)
    return promos_turso_2, promos_render_2, paridad_2, bool(paridad_2["ok"])


def parsear_ultima_actualizacion_art(valor: Any) -> Optional[datetime]:
    """
    Parsea `ultima_actualizacion` a un datetime aware en `America/Argentina/Buenos_Aires`.

    Formatos reales verificados en Turso:
      - `DD/MM/YYYY HH:MM[:SS]` -> ya está en hora ART (conectores Brubank/MP/Santander/CDNI/NaranjaX).
      - `YYYY-MM-DD HH:MM:SS`   -> UTC (`datetime('now')` SQLite / `sync_uala_next.py`), convertido a ART.
      - `YYYY-MM-DDTHH:MM:SS...` -> ISO-8601 con offset o `Z`, convertido a ART.
      - `YYYY-MM-DD`            -> fecha pura ART (`actualizar_promos_turso.py`), anclada a 12:00 ART
                                   para evitar falsos positivos en cambios de día respecto a 48h.
    """
    s = str(valor or "").strip()
    if not s:
        return None

    # 1) DD/MM/YYYY HH:MM[:SS] (ART)
    for fmt in ("%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M"):
        try:
            return datetime.strptime(s, fmt).replace(tzinfo=TZ_ART)
        except ValueError:
            pass

    # 2) ISO-8601 con T (y posible Z u offset)
    if "T" in s or "t" in s:
        try:
            iso_norm = s[:-1] + "+00:00" if s.endswith(("Z", "z")) else s
            dt = datetime.fromisoformat(iso_norm)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(TZ_ART)
        except ValueError:
            pass

    # 3) YYYY-MM-DD HH:MM[:SS] (SQLite datetime('now') / UTC)
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            return datetime.strptime(s, fmt).replace(tzinfo=timezone.utc).astimezone(TZ_ART)
        except ValueError:
            pass

    # 4) Fecha pura YYYY-MM-DD (ART)
    iso_fecha = validar_fecha_iso_estricta(s)
    if iso_fecha:
        d = date.fromisoformat(iso_fecha)
        return datetime(d.year, d.month, d.day, 12, 0, 0, tzinfo=TZ_ART)

    return None


def evaluar_staleness_entidades(
    promos_turso_activas: Sequence[dict],
    *,
    ahora_art: Optional[datetime] = None,
    tier1: Sequence[str] = TIER_1_ENTIDADES,
    tier2: Sequence[str] = TIER_2_ENTIDADES,
    max_horas: float = STALENESS_HORAS_DEFAULT,
) -> Dict[str, Any]:
    """
    Evalúa frescura (`ultima_actualizacion`) y presencia de activas separando Tier 1 vs Tier 2.
    Calcula `max(dt_art)` cronológico en Python (evita el bug lexicográfico de `DD/MM/YYYY` en SQL).
    """
    if ahora_art is None:
        ref = datetime.now(TZ_ART)
    elif ahora_art.tzinfo is None:
        ref = ahora_art.replace(tzinfo=TZ_ART)
    else:
        ref = ahora_art.astimezone(TZ_ART)

    conteos: Counter[str] = Counter()
    max_dt_por_ent: Dict[str, datetime] = {}

    for row in promos_turso_activas:
        if int(row.get("activa", 1) or 0) != 1:
            continue
        ent_norm = normalizar_clave(str(row.get("entidad") or ""))
        if not ent_norm:
            continue
        conteos[ent_norm] += 1
        dt_art = parsear_ultima_actualizacion_art(row.get("ultima_actualizacion"))
        if dt_art is not None:
            prev = max_dt_por_ent.get(ent_norm)
            if prev is None or dt_art > prev:
                max_dt_por_ent[ent_norm] = dt_art

    umbral_h = float(max_horas)

    def _evaluar_lista(entidades: Sequence[str], tier_num: int) -> Tuple[List[dict], List[dict], List[dict]]:
        en_cero: List[dict] = []
        stale: List[dict] = []
        detalle: List[dict] = []
        for ent in entidades:
            ent_n = normalizar_clave(ent)
            cnt = int(conteos.get(ent_n, 0))
            max_dt = max_dt_por_ent.get(ent_n)
            edad_h: Optional[float] = None
            if max_dt is not None:
                delta_h = (ref - max_dt).total_seconds() / 3600.0
                edad_h = round(max(0.0, delta_h), 1)
            item = {
                "entidad": ent,
                "tier": tier_num,
                "activas": cnt,
                "ultima_actualizacion_art": max_dt.strftime("%Y-%m-%d %H:%M") if max_dt else "",
                "edad_horas": edad_h,
            }
            detalle.append(item)
            if cnt == 0:
                en_cero.append({**item, "motivo": "sin_activas"})
            elif edad_h is not None and edad_h > umbral_h:
                stale.append({**item, "motivo": f"stale_{edad_h:.0f}h"})
            elif edad_h is None:
                stale.append({**item, "motivo": "sin_timestamp"})
        return en_cero, stale, detalle

    t1_cero, t1_stale, t1_det = _evaluar_lista(tier1, 1)
    t2_cero, t2_stale, t2_det = _evaluar_lista(tier2, 2)

    return {
        "evaluado": True,
        "ahora_art": ref.strftime("%Y-%m-%d %H:%M"),
        "max_horas": umbral_h,
        "tier1_en_cero": t1_cero,
        "tier1_stale": t1_stale,
        "tier2_en_cero": t2_cero,
        "tier2_stale": t2_stale,
        "detalle_tier1": t1_det,
        "detalle_tier2": t2_det,
    }


def detectar_vencidas_activas(
    promos_turso_activas: Sequence[dict],
    hoy_iso: str,
    *,
    incluir_en_revision: bool = False,
) -> List[Dict[str, Any]]:
    """
    Detecta promos con activa=1 cuya fecha_fin válida ISO sea anterior a hoy_iso.
    Por defecto excluye `en_revision = 1` (que no bloquean ni se tocan en el sanitizador).
    """
    hoy_valido = validar_fecha_iso_estricta(hoy_iso)
    if not hoy_valido:
        raise ValueError(f"hoy_iso inválido: {hoy_iso!r}")

    hallazgos: List[Dict[str, Any]] = []
    for row in promos_turso_activas:
        if int(row.get("activa", 1) or 0) != 1:
            continue
        if (not incluir_en_revision) and int(row.get("en_revision") or 0) == 1:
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
                    "en_revision": int(row.get("en_revision") or 0),
                }
            )
    hallazgos.sort(key=lambda x: (x["fecha_fin"], int(x["id"] or 0)))
    return hallazgos


def contar_pendientes_tope_en_memoria(promos_turso_activas: Sequence[dict]) -> Dict[str, int]:
    """Calcula pendientes de tope en memoria (para el digest semanal, sin queries extra)."""
    pendientes = 0
    solo_cuotas = 0
    sin_tope = 0
    for row in promos_turso_activas:
        if int(row.get("activa", 1) or 0) != 1 or int(row.get("en_revision") or 0) == 1:
            continue
        tope = _to_int_safe(row.get("tope_reintegro"))
        if tope > 0:
            continue
        pct = _to_int_safe(row.get("porcentaje"))
        cuotas = _to_int_safe(row.get("cuotas_sin_interes"))
        if pct == 0 and cuotas > 0:
            solo_cuotas += 1
            continue
        texto_tope = " ".join(
            str(row.get(k) or "")
            for k in ("frecuencia_tope", "vigencia_detalle", "exclusiones_criticas")
        )
        if _menciona_sin_tope(texto_tope):
            sin_tope += 1
            continue
        pendientes += 1
    return {
        "pendientes": pendientes,
        "solo_cuotas": solo_cuotas,
        "sin_tope_explicito": sin_tope,
    }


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


def resolver_modo_auditoria(modo: str, hoy_iso: str) -> str:
    """Resuelve `--mode {daily,weekly,auto}` usando el día de la semana en ART (lunes => weekly)."""
    m = str(modo or "daily").strip().lower()
    if m == "weekly":
        return "weekly"
    if m == "auto":
        hoy_ok = validar_fecha_iso_estricta(hoy_iso)
        if hoy_ok and date.fromisoformat(hoy_ok).weekday() == 0:
            return "weekly"
        return "daily"
    return "daily"


def _es_entidad_tier2(entidad: str) -> bool:
    return normalizar_clave(entidad) in _TIER_2_NORM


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
    render_health: Optional[Dict[str, Any]] = None,
    ahora_art: Optional[datetime] = None,
    evaluar_staleness: bool = False,
    staleness_horas: float = STALENESS_HORAS_DEFAULT,
    paridad_recuperada_en_reintento: bool = False,
    modo: str = "daily",
) -> Dict[str, Any]:
    """
    Ejecuta todas las validaciones de auditoría en memoria separando:
      - `alertas_rojas` (y `alertas`): único motivo para `ok = False` / `exit = 1`.
      - `warnings_semanales`: avisos estacionales/Tier 2/informativos (`exit = 0`).
    """
    modo_efectivo = resolver_modo_auditoria(modo, hoy_iso)
    health_info = (
        dict(render_health)
        if isinstance(render_health, dict)
        else {"ok": True, "status_code": 200, "status": "ok", "omitido": True}
    )
    paridad = verificar_paridad_turso_render(promos_turso_activas, promos_render)
    paridad["recuperada_en_reintento"] = bool(paridad_recuperada_en_reintento)

    # Invariante crítico post-sanitizador: solo en_revision = 0.
    vencidas = detectar_vencidas_activas(
        promos_turso_activas, hoy_iso=hoy_iso, incluir_en_revision=False
    )
    todas_vencidas = detectar_vencidas_activas(
        promos_turso_activas, hoy_iso=hoy_iso, incluir_en_revision=True
    )
    vencidas_en_revision = [v for v in todas_vencidas if int(v.get("en_revision") or 0) == 1]

    conteo = contar_por_entidad_y_tipo(promos_turso_activas)
    pendientes_tope = contar_pendientes_tope_en_memoria(promos_turso_activas)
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

    if evaluar_staleness:
        staleness = evaluar_staleness_entidades(
            promos_turso_activas,
            ahora_art=ahora_art,
            max_horas=staleness_horas,
        )
    else:
        staleness = {
            "evaluado": False,
            "max_horas": float(staleness_horas),
            "tier1_en_cero": [],
            "tier1_stale": [],
            "tier2_en_cero": [],
            "tier2_stale": [],
            "detalle_tier1": [],
            "detalle_tier2": [],
        }

    alertas_rojas: List[str] = []
    warnings_semanales: List[str] = []

    # 1. Render /health
    if not health_info.get("ok", True):
        alertas_rojas.append(
            f"render_health_caido({health_info.get('error') or health_info.get('status_code')})"
        )

    # 2. Paridad Turso vs Render persistente
    if not paridad["ok"]:
        alertas_rojas.append(
            f"paridad_turso_render(activas={paridad['total_activas_turso']},"
            f"visibles={paridad['total_visibles_turso']},render={paridad['total_render']})"
        )

    # 3. Invariante roto post-sanitizador (vencidas con activa=1 y en_revision=0)
    if vencidas:
        alertas_rojas.append(f"vencidas_activas={len(vencidas)}")

    # 4. Staleness Tier 1 (>48h o 0 activas) -> alerta roja; Tier 2 -> warning semanal
    if staleness["evaluado"]:
        if staleness["tier1_en_cero"]:
            ents = ",".join(x["entidad"] for x in staleness["tier1_en_cero"])
            alertas_rojas.append(f"tier1_en_cero({ents})")
        if staleness["tier1_stale"]:
            ents = ",".join(f"{x['entidad']}:{x['motivo']}" for x in staleness["tier1_stale"])
            alertas_rojas.append(f"staleness_tier1({ents})")
        if staleness["tier2_en_cero"]:
            ents = ", ".join(x["entidad"] for x in staleness["tier2_en_cero"])
            warnings_semanales.append(f"Tier 2 en 0: {ents}")
        if staleness["tier2_stale"]:
            ents = ", ".join(f"{x['entidad']} ({x['motivo']})" for x in staleness["tier2_stale"])
            warnings_semanales.append(f"Tier 2 >{int(staleness_horas)}h sin actualizar: {ents}")

    # 5. Integridad crítica de datos
    if not mercado_pago["ok"]:
        alertas_rojas.append(
            f"mercado_pago(total={mercado_pago['total']},"
            f"faltantes={len(mercado_pago['faltantes_esperados'])},"
            f"dupes={len(mercado_pago['duplicados'])})"
        )
    if topes_sospechosos:
        alertas_rojas.append(f"topes_sospechosos={len(topes_sospechosos)}")
    if discrepancias_pct:
        alertas_rojas.append(f"discrepancias_pct={len(discrepancias_pct)}")

    # 6. Cobertura y niveles: separar fallos críticos (roja) vs estacionales/Tier 2 (semanal)
    cob_paq = cobertura_niveles.get("cobertura_paquetes") or {}
    if cobertura_niveles.get("truncamientos_api"):
        alertas_rojas.append(f"truncamientos_api={len(cobertura_niveles['truncamientos_api'])}")
    if cobertura_niveles.get("saltos_nivel_nuevos"):
        etiqueta = "saltos_nivel_nuevos" if not cobertura_niveles.get("saltos_baseline_inicial") else "saltos_nivel"
        alertas_rojas.append(f"{etiqueta}={len(cobertura_niveles['saltos_nivel_nuevos'])}")
    if cobertura_niveles.get("anclas_fallidas"):
        alertas_rojas.append(f"anclas_criticas={len(cobertura_niveles['anclas_fallidas'])}")
    if cobertura_niveles.get("fugas_modo"):
        alertas_rojas.append(f"fugas_modo={len(cobertura_niveles['fugas_modo'])}")

    ents_cero_all = list(cob_paq.get("entidades_en_cero") or [])
    ents_cero_t1 = [e for e in ents_cero_all if not _es_entidad_tier2(e)]
    ents_cero_t2 = [e for e in ents_cero_all if _es_entidad_tier2(e)]
    if ents_cero_t1:
        alertas_rojas.append(f"entidades_en_cero={len(ents_cero_t1)}")
    if ents_cero_t2:
        warnings_semanales.append(f"Entidades Tier 2 en 0: {', '.join(ents_cero_t2)}")

    caidas_all = list(cob_paq.get("caidas_fuertes") or [])
    caidas_t1 = [c for c in caidas_all if not _es_entidad_tier2(str(c.get("entidad") or ""))]
    caidas_t2 = [c for c in caidas_all if _es_entidad_tier2(str(c.get("entidad") or ""))]
    if caidas_t1:
        alertas_rojas.append(f"caidas_fuertes={len(caidas_t1)}")
    if caidas_t2:
        txt_c2 = ", ".join(
            f"{c['entidad']} ({c['anterior']}→{c['actual']}, -{c['caida_pct']}%)"
            for c in caidas_t2
        )
        warnings_semanales.append(f"Caídas Tier 2 vs corrida anterior: {txt_c2}")

    paqs_cero = list(cob_paq.get("paquetes_en_cero") or [])
    if paqs_cero:
        muestra_paq = " | ".join(
            f"{p['entidad']}: {', '.join(p['segmentos_faltantes'][:4])}"
            for p in paqs_cero
        )
        warnings_semanales.append(f"Paquetes en 0 ({len(paqs_cero)} ent.): {muestra_paq}")

    if paridad["en_revision_turso"]:
        extra_rev = f" ({len(vencidas_en_revision)} vencida(s))" if vencidas_en_revision else ""
        warnings_semanales.append(f"Filas en_revision=1: {paridad['en_revision_turso']}{extra_rev}")

    # Deduplicar warnings manteniendo orden
    warnings_unicos: List[str] = []
    for w in warnings_semanales:
        if w not in warnings_unicos:
            warnings_unicos.append(w)

    return {
        "fecha": validar_fecha_iso_estricta(hoy_iso) or hoy_iso,
        "modo": modo_efectivo,
        "ok": len(alertas_rojas) == 0,
        "alertas": alertas_rojas,
        "alertas_rojas": alertas_rojas,
        "warnings_semanales": warnings_unicos,
        "render_health": health_info,
        "paridad": paridad,
        "vencidas_activas": vencidas,
        "vencidas_en_revision": vencidas_en_revision,
        "staleness": staleness,
        "conteo_entidad_tipo": conteo,
        "pendientes_tope": pendientes_tope,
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


def _formatear_alertas_cobertura_criticas(
    cob_diag: Dict[str, Any],
    max_items: int = 5,
) -> List[str]:
    """Filtra únicamente los hallazgos críticos (rojos) de cobertura, excluyendo paquetes en 0 y Tier 2."""
    if not isinstance(cob_diag, dict):
        return []
    cob_paq = dict(cob_diag.get("cobertura_paquetes") or {})
    cob_filtrado = dict(cob_diag)
    cob_filtrado["cobertura_paquetes"] = {
        **cob_paq,
        "paquetes_en_cero": [],
        "entidades_en_cero": [
            e for e in (cob_paq.get("entidades_en_cero") or []) if not _es_entidad_tier2(e)
        ],
        "caidas_fuertes": [
            c
            for c in (cob_paq.get("caidas_fuertes") or [])
            if not _es_entidad_tier2(str(c.get("entidad") or ""))
        ],
    }
    return formatear_alertas_cobertura(cob_filtrado, max_items=max_items)


def formatear_reporte_telegram(
    resultado: Dict[str, Any],
    max_muestra: int = 5,
    modo: Optional[str] = None,
) -> str:
    """Formatea un reporte breve (daily) o digest completo (weekly) para Telegram (<4096 chars)."""
    ok = bool(resultado.get("ok"))
    fecha = resultado.get("fecha", "")
    modo_out = str(modo or resultado.get("modo") or "daily").strip().lower()
    alertas = resultado.get("alertas_rojas") or resultado.get("alertas") or []
    warnings_sem = resultado.get("warnings_semanales") or []
    health = resultado.get("render_health") or {"ok": True}
    paridad = resultado["paridad"]
    conteo = resultado["conteo_entidad_tipo"]
    vencidas = resultado["vencidas_activas"]
    mp = resultado["mercado_pago"]
    topes = resultado["topes_sospechosos"]
    pcts = resultado["discrepancias_pct"]
    staleness = resultado.get("staleness") or {"evaluado": False}
    pendientes_tope = resultado.get("pendientes_tope") or {}

    if modo_out == "weekly":
        icono = "📊" if ok else "🚨"
        estado_txt = "OK" if ok else f"{len(alertas)} alerta(s) roja(s)"
        header = f"{icono} Resumen semanal Radar Promos ({fecha}) · {estado_txt}"
    else:
        icono = "✅" if ok else "⚠️"
        estado_txt = "OK" if ok else f"{len(alertas)} alerta(s)"
        header = f"{icono} Auditoría diaria Radar Promos ({fecha}) · {estado_txt}"

    lineas: List[str] = [header, ""]

    # 0. Render /health (siempre si falla, o compacto en weekly)
    if not health.get("ok", True):
        err_h = health.get("error") or f"HTTP {health.get('status_code', 0)}"
        lineas.append(f"🚨 Render /health: CAÍDO ({err_h})")
    elif modo_out == "weekly" and not health.get("omitido"):
        lineas.append(f"✅ Render /health: HTTP {health.get('status_code', 200)} ({health.get('status', 'ok')})")

    # 1. Paridad Turso vs Render (compara visibles vs Render; activas/excluidas como info)
    ico_par = "✅" if paridad["ok"] else "🚨"
    linea_par = (
        f"{ico_par} Turso vs Render: "
        f"{paridad['total_activas_turso']} activas "
        f"(visibles {paridad['total_visibles_turso']}) vs {paridad['total_render']} Render "
        f"(Δ {paridad['diff_visibles']:+d})"
    )
    extras_par: List[str] = []
    if paridad.get("recuperada_en_reintento"):
        extras_par.append("recuperada en reintento")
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

    # 2. Vencidas activas (invariante post-sanitizador: en_revision = 0)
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
    ico_tope = "✅" if not topes else "🚨"
    if not topes:
        lineas.append(f"{ico_tope} Topes sospechosos: 0")
    else:
        muestra = _resumir_muestra(
            [f"#{t['id']} {t['entidad']}·{t['comercio']} ({t['motivo']})" for t in topes],
            max_muestra,
        )
        lineas.append(f"{ico_tope} Topes sospechosos: {len(topes)} → {muestra}")

    # 5. Discrepancias porcentaje vs vigencia_detalle
    ico_pct = "✅" if not pcts else "🚨"
    if not pcts:
        lineas.append(f"{ico_pct} Discrepancias % vs vigencia: 0")
    else:
        muestra = _resumir_muestra(
            [f"#{p['id']} {p['entidad']}·{p['comercio']} ({p['motivo']})" for p in pcts],
            max_muestra,
        )
        lineas.append(f"{ico_pct} Discrepancias % vs vigencia: {len(pcts)} → {muestra}")

    # 5b. Staleness Tier 1 (solo cuando fue evaluado)
    if staleness.get("evaluado"):
        t1_prob = (staleness.get("tier1_en_cero") or []) + (staleness.get("tier1_stale") or [])
        if not t1_prob:
            lineas.append(
                f"✅ Frescura Tier 1 ({len(staleness.get('detalle_tier1') or [])} ent.): todas <{int(staleness.get('max_horas', 48))}h"
            )
        else:
            muestra_t1 = _resumir_muestra(
                [f"{x['entidad']} ({x['motivo']})" for x in t1_prob],
                max_muestra,
            )
            lineas.append(f"🚨 Frescura Tier 1 ({len(t1_prob)}): {muestra_t1}")

    # 5c. Cobertura crítica (rojas) + informativas/semanales
    cob_diag = resultado.get("cobertura_niveles")
    if isinstance(cob_diag, dict):
        alertas_cob = _formatear_alertas_cobertura_criticas(cob_diag, max_items=max_muestra)
        if alertas_cob:
            lineas.append(f"🚨 Cobertura crítica y MODO ({len(alertas_cob)} hallazgo(s)):")
            for al_c in alertas_cob:
                lineas.append(f"  • {al_c}")

    if warnings_sem:
        titulo_w = "⚠️ Avisos semanales (Tier 2 / estacionales):" if modo_out == "weekly" else "ℹ️ Avisos semanales (no bloquean):"
        lineas.append(titulo_w)
        for w in warnings_sem[: max(max_muestra, 8)]:
            lineas.append(f"  • {w}")

    if isinstance(cob_diag, dict):
        infos_cob = formatear_informativas_cobertura(cob_diag, max_items=max_muestra)
        for inf_c in infos_cob:
            lineas.append(f"ℹ️ {inf_c}")

    # 6. Conteo por tipo/entidad (y detalle por Tier + pendientes de tope en weekly)
    tipos_resumen = " · ".join(
        f"{tipo}: {cnt} ({conteo['entidades_unicas_por_tipo'].get(tipo, 0)} ent.)"
        for tipo, cnt in conteo["por_tipo"].items()
    )
    lineas.append("")
    lineas.append(f"🏦 Por tipo: {tipos_resumen or 'sin datos'}")

    if modo_out == "weekly":
        if pendientes_tope:
            lineas.append(
                f"🧾 Topes en activas: pendientes={pendientes_tope.get('pendientes', 0)} · "
                f"solo_cuotas={pendientes_tope.get('solo_cuotas', 0)} · "
                f"sin_tope={pendientes_tope.get('sin_tope_explicito', 0)}"
            )
        if staleness.get("evaluado"):
            t1_str = ", ".join(
                f"{x['entidad']} {x['activas']}"
                + (f" ({x['edad_horas']:.0f}h)" if x.get("edad_horas") is not None else "")
                for x in (staleness.get("detalle_tier1") or [])
            )
            t2_str = ", ".join(
                f"{x['entidad']} {x['activas']}"
                + (f" ({x['edad_horas']:.0f}h)" if x.get("edad_horas") is not None else "")
                for x in (staleness.get("detalle_tier2") or [])
            )
            if t1_str:
                lineas.append(f"• Tier 1: {t1_str}")
            if t2_str:
                lineas.append(f"• Tier 2: {t2_str}")
        else:
            por_tipo_entidades: Dict[str, List[str]] = defaultdict(list)
            for item in conteo["detalle"]:
                por_tipo_entidades[item["tipo_entidad"]].append(f"{item['entidad']} {item['total']}")
            for tipo, lista_ent in por_tipo_entidades.items():
                lineas.append(f"• {tipo}: {', '.join(lista_ent)}")

        # 7. Top búsquedas sin match exacto (7 días) — solo en digest semanal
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
    else:
        por_tipo_entidades = defaultdict(list)
        for item in conteo["detalle"]:
            por_tipo_entidades[item["tipo_entidad"]].append(f"{item['entidad']} {item['total']}")
        for tipo, lista_ent in por_tipo_entidades.items():
            lineas.append(f"• {tipo}: {', '.join(lista_ent)}")

    return "\n".join(lineas)


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Auditoría diaria/semanal de solo lectura (Turso /v2/pipeline vs Render GET /promos)."
    )
    parser.add_argument(
        "--mode",
        choices=("daily", "weekly", "auto"),
        default="daily",
        help="Modo de reporte: daily (default), weekly (digest completo), auto (weekly los lunes ART, daily mar-dom).",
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
        "--parity-retry-delay",
        type=float,
        default=float(os.environ.get("AUDIT_PARITY_RETRY_DELAY", str(PARITY_RETRY_DELAY_DEFAULT))),
        help=f"Segundos de espera antes del reintento de paridad Turso vs Render (default: {PARITY_RETRY_DELAY_DEFAULT}s).",
    )
    parser.add_argument(
        "--staleness-horas",
        type=float,
        default=STALENESS_HORAS_DEFAULT,
        help=f"Umbral en horas para staleness Tier 1 / Tier 2 (default: {STALENESS_HORAS_DEFAULT}h).",
    )
    parser.add_argument(
        "--sin-staleness",
        action="store_true",
        help="Desactiva el chequeo de frescura (staleness) por Tier.",
    )
    parser.add_argument(
        "--forzar-staleness",
        action="store_true",
        help="Fuerza el chequeo de frescura (staleness) incluso en bases chicas.",
    )
    parser.add_argument(
        "--skip-health",
        action="store_true",
        help="Omite el chequeo HTTP GET /health contra Render.",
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
    ahora_art = datetime.now(TZ_ART)
    hoy_iso = args.hoy.strip() or ahora_art.strftime("%Y-%m-%d")
    if not validar_fecha_iso_estricta(hoy_iso):
        print(f"[ERROR] --hoy debe tener formato YYYY-MM-DD válido (recibido: {hoy_iso!r})", file=sys.stderr)
        return 2
    modo_efectivo = resolver_modo_auditoria(args.mode, hoy_iso)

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

    if args.skip_health:
        render_health: Dict[str, Any] = {"ok": True, "status_code": 200, "status": "ok", "omitido": True}
    else:
        render_health = consultar_health_render(base_url=args.base_url)

    paridad_recuperada = False
    try:
        promos_turso, promos_render, _, paridad_recuperada = obtener_datos_con_reintento_paridad(
            lambda: consultar_activas_turso(turso_url, turso_token),
            lambda: consultar_promos_render(base_url=args.base_url),
            retry_delay=max(0.0, float(args.parity_retry_delay)),
        )
    except Exception as exc:
        if not render_health.get("ok", True):
            print(
                f"🚨 Auditoría diaria Radar Promos ({hoy_iso}) · Render /health caído ({render_health.get('error')}) y error leyendo datos: {exc}"
            )
            return 1
        print(f"[ERROR] No se pudo completar la auditoría de solo lectura: {exc}", file=sys.stderr)
        return 2

    busquedas_fallidas_7d = (
        consultar_top_busquedas_fallidas_turso(
            turso_url=turso_url,
            turso_token=turso_token,
            dias=7,
            limite=5,
            hoy_iso=hoy_iso,
        )
        if modo_efectivo == "weekly"
        else []
    )

    cobertura_config: Optional[Dict[str, Any]] = None
    snapshot_anterior: Optional[Dict[str, Any]] = None
    if not args.sin_cobertura and (args.cobertura_config.strip() or len(promos_turso) >= 50):
        cfg_path = Path(args.cobertura_config).expanduser() if args.cobertura_config.strip() else None
        cobertura_config = cargar_config_cobertura(cfg_path)
        snapshot_anterior = cargar_snapshot_cobertura()

    evaluar_staleness = (not args.sin_staleness) and (
        bool(args.forzar_staleness) or len(promos_turso) >= 50
    )

    resultado = ejecutar_auditoria(
        promos_turso_activas=promos_turso,
        promos_render=promos_render,
        hoy_iso=hoy_iso,
        mp_min_promos=args.mp_min_promos,
        mp_comercios_esperados=comercios_mp,
        busquedas_fallidas_7d=busquedas_fallidas_7d,
        cobertura_config=cobertura_config,
        snapshot_anterior=snapshot_anterior,
        render_health=render_health,
        ahora_art=ahora_art,
        evaluar_staleness=evaluar_staleness,
        staleness_horas=float(args.staleness_horas),
        paridad_recuperada_en_reintento=paridad_recuperada,
        modo=modo_efectivo,
    )

    if args.json:
        print(json.dumps(resultado, ensure_ascii=False, indent=2))
    else:
        print(
            formatear_reporte_telegram(
                resultado,
                max_muestra=max(1, args.max_muestra),
                modo=modo_efectivo,
            )
        )

    return 0 if resultado["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
