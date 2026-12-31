#!/usr/bin/env python3
"""
Agente auditor y curador post-scraping para Radar Promociones.

Reutiliza exactamente el esquema de `promociones` y el cliente HTTP de Turso
definidos en `actualizar_promos_turso.py`, `scripts/sync_mp_hub_turso.py` y
`scripts/enrich_mp_topes.py`.

Criterio unificado de candidatas sin tope confirmado:
  `COALESCE(activa, 0) = 1 AND COALESCE(en_revision, 0) = 0
   AND COALESCE(estado_auditoria, 'Verificada') != 'Vencida'
   AND (tope_reintegro IS NULL OR (tope_reintegro = 0 AND no menciona 'sin tope'))`

Uso:
  - Dry-run (por defecto, NO escribe en Turso, guarda logs/audit_last.json y avisa por Telegram):
      .venv/bin/python scripts/audit_and_curate_promos.py --dry-run --limit 25
  - Aplicar sugerencias confiables en Turso (solo donde tope_reintegro IS NULL o 0 y en_revision = 0):
      .venv/bin/python scripts/audit_and_curate_promos.py --apply --limit 25
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import actualizar_promos_turso as apt  # noqa: E402

TZ_ART = timezone(timedelta(hours=-3))
DEFAULT_REPORT_PATH = ROOT_DIR / "logs" / "audit_last.json"
DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"
DEFAULT_ANTHROPIC_MODEL = "claude-haiku-4-5-20251001"
DEFAULT_LIMIT = 25

FRECUENCIAS_VALIDAS = {
    "Por mes",
    "Por semana",
    "Por transacción",
    "Por compra",
    "Por día",
    "Por vigencia",
    "Sin tope",
}

_SIN_TOPE_FRASES: Tuple[str, ...] = ("sin tope", "sin límite", "sin limite")

_BOILERPLATE_FRASES: Tuple[str, ...] = (
    "verificar topes, tarjetas participantes y vigencia en el portal oficial",
    "verificar comercios adheridos, topes y vigencias en app modo",
    "verificar comercios adheridos y tope por banco en app modo",
    "verificar niveles, topes y vigencia en personal pay",
    "verificar tarjetas participantes, locales adheridos y vigencia",
    "ver tope y condiciones en legales de banco patagonia",
    "ver tope y condiciones en legales",
    "sincronizado automáticamente desde modo",
    "sincronizado automaticamente desde modo",
    "consultar vigencia en app",
    "consultar condiciones en la app",
    "vigente según portal oficial",
    "vigente segun portal oficial",
    "habitualmente quedan excluidos electrodomésticos, bebidas alcohólicas, ciertos cortes de carne y leches maternizadas; verificar condiciones en el portal oficial.",
    "habitualmente quedan excluidos electrodomésticos, bebidas alcohólicas, ciertos cortes de carne y leches maternizadas",
)

_RE_FECHA_ISO = re.compile(r"\b20\d{2}-\d{2}-\d{2}\b")
_RE_FECHA_BARRA = re.compile(r"\b\d{1,2}[/-]\d{1,2}(?:[/-]\d{2,4})?\b")
_RE_FECHA_ES = re.compile(
    r"\b\d{1,2}\s+de\s+(?:enero|febrero|marzo|abril|mayo|junio|julio|agosto|septiembre|setiembre|octubre|noviembre|diciembre)"
    r"(?:\s+(?:de|del)\s+20\d{2}|\s+20\d{2})?\b",
    flags=re.IGNORECASE,
)
_RE_PORCENTAJE = re.compile(r"\b\d+(?:[.,]\d+)?\s*%")
_RE_CUOTAS = re.compile(r"\b\d{1,2}\s*cuotas?\b", flags=re.IGNORECASE)
_RE_ANIO = re.compile(r"\b20(?:2\d|3[0-5])\b")
_RE_NIVEL = re.compile(r"\bnivel\s*\d+\b", flags=re.IGNORECASE)

_RE_MONEDA_CON_MONTO = re.compile(
    r"(?:\$\s*\d+(?:[.,]\d{3})*(?:[.,]\d+)?|\b(?:ars|pesos?)\s*\$?\s*\d+(?:[.,]\d{3})*"
    r"|\b\d+(?:[.,]\d{3})+\s*(?:pesos?|ars)\b|\b\d{3,7}\s*(?:pesos?|ars)\b"
    r"|\b\d+(?:[.,]\d+)?\s*(?:mil|k)\s*(?:pesos?|ars)\b)",
    flags=re.IGNORECASE,
)
_RE_CIFRA_MILES = re.compile(r"\b\d{1,3}(?:[.,]\d{3})+\b")
_RE_MIL_O_K = re.compile(r"\b\d+(?:[.,]\d+)?\s*(?:mil|k)\b", flags=re.IGNORECASE)
_RE_CONTEXTO_TOPE = re.compile(
    r"(?:\$|\b(?:tope|reintegro|devoluci[oó]n|m[aá]x(?:imo)?|hasta|pesos?|ars)\b)",
    flags=re.IGNORECASE,
)
_RE_ENTERO_3_7 = re.compile(r"\b\d{3,7}\b")

_SQL_TEXTO_TOPE_LOWER = (
    "LOWER("
    "COALESCE(frecuencia_tope, '') || ' ' || "
    "COALESCE(vigencia_detalle, '') || ' ' || "
    "COALESCE(exclusiones_criticas, '') || ' ' || "
    "COALESCE(exclusiones_habituales_texto, '')"
    ")"
)

_SQL_ES_SIN_TOPE = (
    f"({_SQL_TEXTO_TOPE_LOWER} LIKE '%sin tope%' "
    f"OR {_SQL_TEXTO_TOPE_LOWER} LIKE '%sin límite%' "
    f"OR {_SQL_TEXTO_TOPE_LOWER} LIKE '%sin limite%')"
)

_SQL_ES_SOLO_CUOTAS = (
    "(COALESCE(porcentaje, 0) = 0 AND COALESCE(cuotas_sin_interes, 0) > 0)"
)


@dataclass
class EstadoCircuitoIA:
    """Circuit-breaker por corrida para desactivar Gemini ante 401/403."""

    gemini_deshabilitado: bool = False
    motivo_gemini: Optional[str] = None
    aviso_emitido: bool = False

_SCHEMA_TOPE_JSON: Dict[str, Any] = {
    "type": "object",
    "properties": {
        "tope_reintegro": {"type": ["integer", "null"]},
        "frecuencia_tope": {"type": ["string", "null"]},
        "evidencia": {"type": ["string", "null"]},
    },
    "required": ["tope_reintegro", "frecuencia_tope", "evidencia"],
}


def load_dotenv(env_path: Optional[Path] = None) -> None:
    """Carga variables desde .env sin sobrescribir variables ya presentes en os.environ."""
    ruta = env_path or (ROOT_DIR / ".env")
    if not ruta.is_file():
        return
    for raw_line in ruta.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export "):].strip()
        if "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
            val = val[1:-1]
        if key and key not in os.environ:
            os.environ[key] = val


def ia_disponible() -> bool:
    """Indica si existe al menos una API key de IA (Gemini o Anthropic) configurada."""
    return bool(
        os.getenv("GEMINI_API_KEY", "").strip()
        or os.getenv("ANTHROPIC_API_KEY", "").strip()
    )


def es_promo_sin_tope_explicito(promo: Dict[str, Any]) -> bool:
    """Devuelve True si la promo declara explícitamente 'sin tope' / 'sin límite'."""
    blob = " ".join(
        str(promo.get(k) or "")
        for k in (
            "frecuencia_tope",
            "vigencia_detalle",
            "exclusiones_criticas",
            "exclusiones_habituales_texto",
        )
    ).lower()
    return any(frase in blob for frase in _SIN_TOPE_FRASES)


def es_promo_solo_cuotas(promo: Dict[str, Any]) -> bool:
    """Devuelve True si la promo es exclusivamente cuotas sin interés (porcentaje = 0 y cuotas > 0)."""
    try:
        pct = float(promo.get("porcentaje") or 0)
    except (TypeError, ValueError):
        pct = 0.0
    try:
        cuotas = int(promo.get("cuotas_sin_interes") or 0)
    except (TypeError, ValueError):
        cuotas = 0
    return pct == 0.0 and cuotas > 0


def es_promo_pendiente_tope(promo: Dict[str, Any]) -> bool:
    """
    Criterio unificado para detectar promos visibles sin tope confirmado:
      - en_revision == 0
      - tope_reintegro IS NULL, o bien tope_reintegro == 0 sin mención explícita de
        'sin tope' y sin ser exclusivamente cuotas sin interés (porcentaje = 0 y cuotas > 0).
    Nunca incluye filas con tope_reintegro > 0 ni filas con en_revision = 1.
    """
    if int(promo.get("en_revision") or 0) == 1:
        return False
    tope = promo.get("tope_reintegro")
    if tope is None:
        return True
    try:
        tope_val = float(tope)
    except (TypeError, ValueError):
        return False
    if tope_val > 0:
        return False
    if es_promo_sin_tope_explicito(promo) or es_promo_solo_cuotas(promo):
        return False
    return True


def tiene_evidencia_potencial_tope(promo: Dict[str, Any]) -> Tuple[bool, str]:
    """
    Pre-filtro determinístico previo al LLM sobre los textos de condiciones/legales
    (`vigencia_detalle`, `exclusiones_criticas`, `exclusiones_habituales_texto`).

    Elimina placeholders repetidos y falsos positivos numéricos (porcentajes, cuotas,
    fechas, años, niveles) y devuelve `(True, motivo)` únicamente si queda señal real
    de posible monto/tope.
    """
    texto_bruto = " | ".join(
        str(promo.get(k) or "").strip()
        for k in (
            "vigencia_detalle",
            "exclusiones_criticas",
            "exclusiones_habituales_texto",
        )
        if str(promo.get(k) or "").strip()
    )
    if not texto_bruto:
        return False, "sin_texto"

    limpio = texto_bruto
    for bp in _BOILERPLATE_FRASES:
        limpio = re.sub(re.escape(bp), " ", limpio, flags=re.IGNORECASE)

    limpio = _RE_FECHA_ISO.sub(" ", limpio)
    limpio = _RE_FECHA_BARRA.sub(" ", limpio)
    limpio = _RE_FECHA_ES.sub(" ", limpio)
    limpio = _RE_PORCENTAJE.sub(" ", limpio)
    limpio = _RE_CUOTAS.sub(" ", limpio)
    limpio = _RE_ANIO.sub(" ", limpio)
    limpio = _RE_NIVEL.sub(" ", limpio)
    limpio = " ".join(limpio.split()).strip(" |·-—")

    if not limpio:
        return False, "solo_boilerplate"

    if _RE_MONEDA_CON_MONTO.search(limpio):
        return True, "moneda_con_monto"
    if _RE_CIFRA_MILES.search(limpio):
        return True, "cifra_con_miles"
    if _RE_MIL_O_K.search(limpio) and _RE_CONTEXTO_TOPE.search(limpio):
        return True, "monto_mil_o_k"
    for m_num in _RE_ENTERO_3_7.findall(limpio):
        if int(m_num) >= 500:
            return True, "monto_entero_ge_500"

    return False, "sin_candidato_numerico"


def turso_exec(statements: Sequence[Dict[str, Any]], timeout: int = 30) -> List[Dict[str, Any]]:
    """Ejecuta sentencias en Turso reutilizando el pipeline y codificación de `actualizar_promos_turso`."""
    raw_url = os.environ.get("TURSO_DATABASE_URL", "").strip()
    url = apt._turso_pipeline_url(raw_url) if raw_url else ""
    token = os.environ.get("TURSO_AUTH_TOKEN", "").strip()
    if not url or not token:
        raise RuntimeError("Faltan TURSO_DATABASE_URL / TURSO_AUTH_TOKEN en el entorno o en .env")

    requests_payload = [{"type": "execute", "stmt": st} for st in statements]
    requests_payload.append({"type": "close"})

    req = urllib.request.Request(
        url,
        data=json.dumps({"requests": requests_payload}).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        payload = json.loads(resp.read().decode("utf-8"))

    results: List[Dict[str, Any]] = []
    for item in payload.get("results", []):
        if item.get("type") == "error":
            raise RuntimeError(f"Error Turso: {item.get('error')}")
        if item.get("type") == "ok":
            res = item.get("response", {}).get("result", {})
            cols = [c.get("name") for c in res.get("cols", [])]
            rows = [
                {cols[i]: apt._turso_decode_value(r[i]) for i in range(len(cols))}
                for r in res.get("rows", [])
            ]
            results.append(
                {
                    "cols": cols,
                    "rows": rows,
                    "affected_row_count": int(res.get("affected_row_count") or 0),
                }
            )
    return results


def disparar_refresh_render(timeout: float = 20.0) -> Tuple[bool, str]:
    """
    Dispara un POST best-effort a `RENDER_REFRESH_URL` (mismo patrón del repo:
    POST `/cache/clear` con headers opcionales `X-Admin-Secret` / `Authorization`).
    Nunca lanza excepción si Render está en cold start.
    """
    url = os.getenv("RENDER_REFRESH_URL", "").strip()
    if not url:
        return False, "RENDER_REFRESH_URL no configurada (caché expira por TTL)"

    headers = {"User-Agent": "RadarAuditCurator/1.0"}
    token = (os.getenv("ADMIN_SECRET") or os.getenv("CACHE_REFRESH_TOKEN") or "").strip()
    if token:
        headers["X-Admin-Secret"] = token
        headers["Authorization"] = f"Bearer {token}"

    req = urllib.request.Request(url, data=b"", headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            code = int(getattr(resp, "status", 200) or 200)
            if 200 <= code < 300:
                return True, f"POST caché Render OK (HTTP {code})"
            return False, f"POST caché Render devolvió HTTP {code} (se reflejará al expirar TTL)"
    except Exception as exc:
        return False, f"Refresh Render pendiente ({type(exc).__name__}; posible cold start o TTL)"


def consultar_promos_sin_tope(limit: Optional[int] = DEFAULT_LIMIT) -> Tuple[List[Dict[str, Any]], Dict[str, int]]:
    """
    Consulta promociones vigentes visibles (`COALESCE(en_revision, 0) = 0`) con
    `tope_reintegro IS NULL` o `tope_reintegro = 0` sin mención explícita de 'sin tope'
    ni solo cuotas sin interés, priorizando NULL y entidades principales (`id DESC`).
    Si `limit` es None o <= 0, devuelve todas las pendientes sin cláusula LIMIT.
    """
    usa_limit = limit is not None and int(limit) > 0
    sql_select = f"""
                    SELECT id, entidad, rubro, comercio, dias_semana, porcentaje,
                           cuotas_sin_interes, tope_reintegro, frecuencia_tope,
                           medio_pago, vigencia_detalle, exclusiones_criticas,
                           exclusiones_habituales_texto, fecha_fin, fuente,
                           ultima_actualizacion,
                           COALESCE(en_revision, 0) AS en_revision
                    FROM promociones
                    WHERE COALESCE(activa, 0) = 1
                      AND COALESCE(en_revision, 0) = 0
                      AND COALESCE(estado_auditoria, 'Verificada') != 'Vencida'
                      AND (
                        tope_reintegro IS NULL
                        OR (
                          tope_reintegro = 0
                          AND NOT {_SQL_ES_SIN_TOPE}
                          AND NOT {_SQL_ES_SOLO_CUOTAS}
                        )
                      )
                    ORDER BY
                      CASE WHEN tope_reintegro IS NULL THEN 0 ELSE 1 END ASC,
                      CASE
                        WHEN LOWER(TRIM(entidad)) IN (
                          'mercado pago', 'banco macro', 'banco galicia',
                          'banco santander', 'banco nación', 'banco nacion',
                          'modo', 'cuenta dni'
                        ) THEN 0
                        ELSE 1
                      END ASC,
                      id DESC
                    {"LIMIT ?" if usa_limit else ""}
                """
    res = turso_exec(
        [
            {
                "sql": f"""
                    SELECT
                        COUNT(*) AS total_activas,
                        SUM(CASE WHEN COALESCE(en_revision, 0) = 1 THEN 1 ELSE 0 END) AS total_en_revision,
                        SUM(
                            CASE WHEN COALESCE(en_revision, 0) = 0
                                  AND COALESCE(estado_auditoria, 'Verificada') != 'Vencida'
                                  AND tope_reintegro IS NULL
                            THEN 1 ELSE 0 END
                        ) AS total_sin_tope_null,
                        SUM(
                            CASE WHEN COALESCE(en_revision, 0) = 0
                                  AND COALESCE(estado_auditoria, 'Verificada') != 'Vencida'
                                  AND tope_reintegro = 0
                                  AND {_SQL_ES_SIN_TOPE}
                            THEN 1 ELSE 0 END
                        ) AS total_explicito_sin_tope,
                        SUM(
                            CASE WHEN COALESCE(en_revision, 0) = 0
                                  AND COALESCE(estado_auditoria, 'Verificada') != 'Vencida'
                                  AND tope_reintegro = 0
                                  AND NOT {_SQL_ES_SIN_TOPE}
                                  AND {_SQL_ES_SOLO_CUOTAS}
                            THEN 1 ELSE 0 END
                        ) AS total_solo_cuotas,
                        SUM(
                            CASE WHEN COALESCE(en_revision, 0) = 0
                                  AND COALESCE(estado_auditoria, 'Verificada') != 'Vencida'
                                  AND tope_reintegro = 0
                                  AND NOT {_SQL_ES_SIN_TOPE}
                                  AND NOT {_SQL_ES_SOLO_CUOTAS}
                            THEN 1 ELSE 0 END
                        ) AS total_tope_cero_sin_confirmar
                    FROM promociones
                    WHERE COALESCE(activa, 0) = 1
                """,
                "args": [],
            },
            {
                "sql": sql_select,
                "args": [apt._turso_encode_arg(int(limit))] if usa_limit else [],
            },
        ]
    )
    stats_row = res[0]["rows"][0] if res and res[0]["rows"] else {}
    total_null = int(stats_row.get("total_sin_tope_null") or 0)
    total_cero = int(stats_row.get("total_tope_cero_sin_confirmar") or 0)
    stats = {
        "total_activas": int(stats_row.get("total_activas") or 0),
        "total_en_revision": int(stats_row.get("total_en_revision") or 0),
        "total_sin_tope_null": total_null,
        "total_explicito_sin_tope": int(stats_row.get("total_explicito_sin_tope") or 0),
        "total_solo_cuotas": int(stats_row.get("total_solo_cuotas") or 0),
        "total_tope_cero_sin_confirmar": total_cero,
        "total_pendientes": total_null + total_cero,
    }
    rows_raw = res[1]["rows"] if len(res) > 1 else []
    rows = [r for r in rows_raw if es_promo_pendiente_tope(r)]
    return rows, stats


def _armar_texto_fuente_promo(promo: Dict[str, Any]) -> str:
    partes = [
        f"Entidad: {promo.get('entidad') or ''}",
        f"Comercio: {promo.get('comercio') or ''}",
        f"Rubro: {promo.get('rubro') or ''}",
        f"Beneficio: {promo.get('porcentaje') or 0}% / {promo.get('cuotas_sin_interes') or 0} cuotas",
        f"Días: {promo.get('dias_semana') or ''}",
        f"Medio de pago: {promo.get('medio_pago') or ''}",
        f"Vigencia/Detalle: {promo.get('vigencia_detalle') or ''}",
        f"Exclusiones/Legales: {promo.get('exclusiones_criticas') or ''}",
        f"Notas adicionales: {promo.get('exclusiones_habituales_texto') or ''}",
    ]
    return "\n".join(p for p in partes if p.split(":", 1)[1].strip())


def _monto_aparece_explicito_en_texto(monto: int, texto: str) -> bool:
    """
    Guardrail anti-alucinación: verifica que el número sugerido exista explícitamente
    en el texto analizado (ej. '$10.000', '10000', '10.000').
    """
    if monto <= 0 or not texto:
        return False
    numeros_raw = re.findall(r"\d{1,3}(?:[.,]\d{3})+|\d{3,7}", texto)
    for raw in numeros_raw:
        limpio = re.sub(r"[.,]", "", raw)
        if limpio.isdigit() and int(limpio) == monto:
            return True
    return False


def _normalizar_frecuencia(raw_freq: Any) -> Optional[str]:
    if raw_freq is None:
        return None
    s = " ".join(str(raw_freq).split()).strip()
    if not s:
        return None
    low = apt.normalizar_clave(s)
    if "sin tope" in low or "sin limite" in low:
        return "Sin tope"
    if "seman" in low:
        return "Por semana"
    if "mes" in low or "mensual" in low:
        return "Por mes"
    if "transacc" in low:
        return "Por transacción"
    if "compra" in low:
        return "Por compra"
    if "dia" in low:
        return "Por día"
    if "vigencia" in low:
        return "Por vigencia"
    return s if s in FRECUENCIAS_VALIDAS else None


def _llamar_gemini_texto(
    prompt: str,
    *,
    json_schema: Optional[Dict[str, Any]] = None,
    model: Optional[str] = None,
) -> Optional[str]:
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        return None
    try:
        from google import genai
    except ImportError:
        return None

    model_name = (model or os.getenv("GEMINI_MODEL", DEFAULT_GEMINI_MODEL)).strip() or DEFAULT_GEMINI_MODEL
    client = genai.Client(api_key=api_key)
    kwargs: Dict[str, Any] = {
        "model": model_name,
        "input": prompt,
        "store": False,
    }
    if json_schema is not None:
        kwargs["response_format"] = {
            "type": "text",
            "mime_type": "application/json",
            "schema_": json_schema,
        }
    interaction = client.interactions.create(**kwargs)
    return (getattr(interaction, "output_text", None) or "").strip() or None


def _llamar_claude_texto(
    prompt: str,
    *,
    max_tokens: int = 800,
    model: Optional[str] = None,
) -> Optional[str]:
    api_key = os.getenv("ANTHROPIC_API_KEY", "").strip()
    if not api_key:
        return None
    model_name = (model or os.getenv("ANTHROPIC_MODEL", DEFAULT_ANTHROPIC_MODEL)).strip() or DEFAULT_ANTHROPIC_MODEL
    payload = {
        "model": model_name,
        "max_tokens": max_tokens,
        "temperature": 0.0,
        "messages": [{"role": "user", "content": prompt}],
    }
    req = urllib.request.Request(
        "https://api.anthropic.com/v1/messages",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=45) as resp:
        body = json.loads(resp.read().decode("utf-8"))
    bloques = body.get("content") or []
    texto = "".join(b.get("text", "") for b in bloques if isinstance(b, dict) and b.get("type") == "text")
    return texto.strip() or None


def _detectar_error_auth_http(exc: Exception) -> Optional[int]:
    """Detecta HTTP 401/403 desde atributos del error o del mensaje para activar el circuit-breaker."""
    for attr in ("status_code", "code"):
        val = getattr(exc, attr, None)
        if val in (401, 403):
            return int(val)
    resp = getattr(exc, "response", None)
    if resp is not None:
        sc = getattr(resp, "status_code", None)
        if sc in (401, 403):
            return int(sc)
    txt = str(exc)
    m = re.search(r"\b(401|403)\b", txt)
    if m:
        return int(m.group(1))
    upper = txt.upper()
    if "UNAUTHENTICATED" in upper or "API_KEY_INVALID" in upper:
        return 401
    if "PERMISSION_DENIED" in upper:
        return 403
    return None


def llamar_ia_con_fallback(
    prompt: str,
    *,
    json_schema: Optional[Dict[str, Any]] = None,
    max_tokens_claude: int = 800,
    circuito: Optional[EstadoCircuitoIA] = None,
) -> Tuple[Optional[str], str]:
    """
    Invoca `gemini-3.5-flash-lite` y, si falla o no hay clave, hace fallback a
    Anthropic Claude (`ANTHROPIC_API_KEY`).
    Si Gemini devuelve HTTP 401/403, el `circuito` lo desactiva por el resto del lote
    emitiendo una única advertencia.
    Devuelve `(texto | None, proveedor)` donde proveedor ∈ {'gemini', 'claude', 'ninguno'}.
    """
    gemini_bloqueado = bool(circuito and circuito.gemini_deshabilitado)
    if not gemini_bloqueado:
        try:
            out = _llamar_gemini_texto(prompt, json_schema=json_schema)
            if out:
                return out, "gemini"
        except Exception as exc:
            auth_code = _detectar_error_auth_http(exc)
            if auth_code in (401, 403) and circuito is not None:
                circuito.gemini_deshabilitado = True
                circuito.motivo_gemini = (
                    f"Gemini devolvió HTTP {auth_code}; desactivado por el resto del lote "
                    "(usando fallback Claude si está disponible)."
                )
                if not circuito.aviso_emitido:
                    circuito.aviso_emitido = True
                    print(f"[WARN] Circuit-breaker IA: {circuito.motivo_gemini}", flush=True)
            else:
                print(f"[WARN] Gemini falló ({type(exc).__name__}: {exc}); intentando fallback Claude...", flush=True)

    try:
        out_claude = _llamar_claude_texto(prompt, max_tokens=max_tokens_claude)
        if out_claude:
            return out_claude, "claude"
    except Exception as exc:
        print(f"[WARN] Anthropic Claude falló ({type(exc).__name__}: {exc}).", flush=True)

    return None, "ninguno"


def extraer_tope_con_ia(
    promo: Dict[str, Any],
    *,
    circuito: Optional[EstadoCircuitoIA] = None,
) -> Dict[str, Any]:
    """
    Analiza la descripción/legales de una promo para extraer `tope_reintegro` y
    `frecuencia_tope` ÚNICAMENTE si el monto figura explícito en el texto.
    """
    if es_promo_sin_tope_explicito(promo):
        return {
            "tope_reintegro": None,
            "frecuencia_tope": None,
            "evidencia": "explicito_sin_tope",
            "proveedor": "ninguno",
            "confiable": False,
        }
    if es_promo_solo_cuotas(promo):
        return {
            "tope_reintegro": None,
            "frecuencia_tope": None,
            "evidencia": "solo_cuotas_sin_interes",
            "proveedor": "ninguno",
            "confiable": False,
        }

    texto_fuente = _armar_texto_fuente_promo(promo)
    prompt = (
        "Sos un auditor estricto de promociones bancarias en Argentina.\n"
        "Analizá el siguiente texto de una promoción y extraé `tope_reintegro` (entero en ARS) "
        "y `frecuencia_tope` ('Por mes', 'Por semana', 'Por transacción', 'Por compra', 'Por día', 'Por vigencia' o 'Sin tope') "
        "SOLO si el monto del tope aparece de forma EXPLÍCITA en el texto.\n"
        "REGLAS ESTRICTAS:\n"
        "1. PROHIBIDO estimar, deducir o inventar montos.\n"
        "2. Si el monto NO aparece explícito (o es solo un mínimo de compra o ejemplo), devolvé tope_reintegro = null.\n"
        "3. Devolvé exclusivamente JSON con claves: tope_reintegro, frecuencia_tope, evidencia.\n\n"
        f"TEXTO:\n{texto_fuente}"
    )

    raw, proveedor = llamar_ia_con_fallback(
        prompt,
        json_schema=_SCHEMA_TOPE_JSON,
        max_tokens_claude=400,
        circuito=circuito,
    )
    if not raw:
        return {
            "tope_reintegro": None,
            "frecuencia_tope": None,
            "evidencia": None,
            "proveedor": proveedor,
            "confiable": False,
        }

    limpio = raw.strip().replace("```json", "").replace("```", "").strip()
    try:
        parsed = json.loads(limpio)
    except json.JSONDecodeError:
        m_obj = re.search(r"\{.*\}", limpio, flags=re.S)
        if not m_obj:
            return {
                "tope_reintegro": None,
                "frecuencia_tope": None,
                "evidencia": None,
                "proveedor": proveedor,
                "confiable": False,
            }
        try:
            parsed = json.loads(m_obj.group(0))
        except json.JSONDecodeError:
            return {
                "tope_reintegro": None,
                "frecuencia_tope": None,
                "evidencia": None,
                "proveedor": proveedor,
                "confiable": False,
            }

    tope_raw = parsed.get("tope_reintegro") if isinstance(parsed, dict) else None
    freq_norm = _normalizar_frecuencia(parsed.get("frecuencia_tope") if isinstance(parsed, dict) else None)
    evidencia = str(parsed.get("evidencia") or "").strip()[:160] or None if isinstance(parsed, dict) else None

    if tope_raw is None or isinstance(tope_raw, bool):
        return {
            "tope_reintegro": None,
            "frecuencia_tope": None,
            "evidencia": evidencia,
            "proveedor": proveedor,
            "confiable": False,
        }

    try:
        tope_int = int(round(float(tope_raw)))
    except (TypeError, ValueError):
        return {
            "tope_reintegro": None,
            "frecuencia_tope": None,
            "evidencia": evidencia,
            "proveedor": proveedor,
            "confiable": False,
        }

    if tope_int <= 0 or apt.es_tope_anomalo(tope_int)[0]:
        return {
            "tope_reintegro": None,
            "frecuencia_tope": None,
            "evidencia": evidencia,
            "proveedor": proveedor,
            "confiable": False,
        }

    # Verificación determinística: el número debe figurar literalmente en el texto de la promo.
    if not _monto_aparece_explicito_en_texto(tope_int, texto_fuente):
        return {
            "tope_reintegro": None,
            "frecuencia_tope": None,
            "evidencia": f"descartado_por_guardrail_texto:{tope_int}",
            "proveedor": proveedor,
            "confiable": False,
        }

    return {
        "tope_reintegro": tope_int,
        "frecuencia_tope": freq_norm,
        "evidencia": evidencia,
        "proveedor": proveedor,
        "confiable": True,
    }


def enviar_resumen_telegram(texto: str) -> bool:
    """Envía un mensaje compacto por Telegram usando TELEGRAM_BOT_TOKEN y TELEGRAM_CHAT_ID."""
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        print("[WARN] TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID no configurados; se omite envío.", flush=True)
        return False
    payload = json.dumps(
        {
            "chat_id": chat_id,
            "text": texto[:3900],
            "disable_web_page_preview": True,
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/sendMessage",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return 200 <= int(getattr(resp, "status", 200)) < 300
    except Exception as exc:
        print(f"[WARN] No se pudo enviar resumen Telegram: {exc}", flush=True)
        return False


def formatear_resumen_telegram(reporte: Dict[str, Any]) -> str:
    stats = reporte["stats"]
    sugs = reporte["sugerencias"]
    provs = reporte.get("proveedores_usados") or {}
    prov_resumen = ", ".join(f"{k}={v}" for k, v in provs.items() if v) if provs else "ninguno"
    omitidas_txt = int(reporte.get("omitidas_sin_evidencia_texto") or 0)
    lineas = [
        "🔎 Auditoría de topes (dry-run)",
        f"• Promos activas: {stats['total_activas']} (en_rev=1: {stats['total_en_revision']})",
        f"• Pendientes sin tope: {stats['total_pendientes']} (NULL: {stats['total_sin_tope_null']} · tope=0 sin confirmar: {stats['total_tope_cero_sin_confirmar']})",
        f"• Excluidas: 'Sin tope'={stats['total_explicito_sin_tope']} · solo cuotas={stats['total_solo_cuotas']}",
        f"• Pre-filtro texto: omitidas_sin_evidencia_texto={omitidas_txt} · analizadas_LLM={reporte['analizadas']} ({prov_resumen})",
        f"• Sugerencias confiables: {len(sugs)}",
    ]
    if reporte.get("aviso_ia"):
        lineas.append(f"⚠️ {reporte['aviso_ia']}")
    if sugs:
        lineas.append("")
        for s in sugs[:8]:
            monto_fmt = f"${int(s['tope_reintegro']):,}".replace(",", ".")
            freq_txt = f" ({s['frecuencia_tope']})" if s.get("frecuencia_tope") else ""
            lineas.append(f"  - #{s['id']} {s['entidad']} · {s['comercio']}: {monto_fmt}{freq_txt} [{s.get('proveedor', 'ninguno')}]")
        lineas.append("")
        lineas.append("Aprobar por bot: /aprobar <id> <tope> [frecuencia]")
        lineas.append("O masivo: .venv/bin/python scripts/audit_and_curate_promos.py --apply")
    else:
        lineas.append("• Sin sugerencias automáticas listas para aplicar.")
    return "\n".join(lineas)


def construir_sentencias_apply(
    sugerencias: Sequence[Dict[str, Any]],
    *,
    now_str: str,
) -> List[Dict[str, Any]]:
    """
    Construye sentencias UPDATE estrictamente acotadas a:
      `WHERE id = ? AND COALESCE(en_revision, 0) = 0 AND (tope_reintegro IS NULL OR tope_reintegro = 0)`
    Nunca pisa filas con `tope_reintegro > 0`, `en_revision = 1` ni campos curados.
    """
    stmts: List[Dict[str, Any]] = []
    for sug in sugerencias:
        pid = int(sug["id"])
        tope = int(sug["tope_reintegro"])
        if tope <= 0 or apt.es_tope_anomalo(tope)[0]:
            continue
        freq = sug.get("frecuencia_tope")
        if freq:
            stmts.append(
                {
                    "sql": """
                        UPDATE promociones
                        SET tope_reintegro = ?,
                            frecuencia_tope = CASE
                                WHEN TRIM(COALESCE(frecuencia_tope, '')) IN ('', 'Consultar', 'Consultar en app')
                                THEN ?
                                ELSE frecuencia_tope
                            END,
                            ultima_actualizacion = ?
                        WHERE id = ?
                          AND COALESCE(en_revision, 0) = 0
                          AND (tope_reintegro IS NULL OR tope_reintegro = 0)
                    """,
                    "args": [
                        apt._turso_encode_arg(tope),
                        apt._turso_encode_arg(freq),
                        apt._turso_encode_arg(now_str),
                        apt._turso_encode_arg(pid),
                    ],
                }
            )
        else:
            stmts.append(
                {
                    "sql": """
                        UPDATE promociones
                        SET tope_reintegro = ?,
                            ultima_actualizacion = ?
                        WHERE id = ?
                          AND COALESCE(en_revision, 0) = 0
                          AND (tope_reintegro IS NULL OR tope_reintegro = 0)
                    """,
                    "args": [
                        apt._turso_encode_arg(tope),
                        apt._turso_encode_arg(now_str),
                        apt._turso_encode_arg(pid),
                    ],
                }
            )
    return stmts


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Audita promos vigentes sin tope confirmado (NULL o 0 sin 'sin tope') y sugiere/aplica curación segura."
    )
    grupo = parser.add_mutually_exclusive_group()
    grupo.add_argument(
        "--dry-run",
        action="store_true",
        default=True,
        help="Modo solo lectura (por defecto): genera logs/audit_last.json y notifica por Telegram.",
    )
    grupo.add_argument(
        "--apply",
        action="store_true",
        help="Aplica en Turso únicamente filas con tope_reintegro IS NULL o 0 y COALESCE(en_revision, 0) = 0.",
    )
    parser.add_argument("--limit", type=int, default=DEFAULT_LIMIT, help="Máximo de promos a analizar por corrida (default: 25).")
    parser.add_argument(
        "--report-path",
        default=str(DEFAULT_REPORT_PATH),
        help="Ruta del reporte JSON (default: logs/audit_last.json).",
    )
    parser.add_argument(
        "--incluir-sin-texto",
        action="store_true",
        help="Fuerza el análisis LLM incluso sobre promos sin evidencia textual potencial de tope.",
    )
    parser.add_argument(
        "--no-telegram",
        action="store_true",
        help="Omitir envío del resumen por Telegram.",
    )
    return parser.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)
    load_dotenv(ROOT_DIR / ".env")

    es_apply = bool(args.apply)
    incluir_sin_texto = bool(args.incluir_sin_texto)
    limite = max(1, int(args.limit))
    ahora = datetime.now(TZ_ART)
    now_iso = ahora.isoformat(timespec="seconds")
    now_str = ahora.strftime("%d/%m/%Y %H:%M")

    if incluir_sin_texto:
        promos, stats = consultar_promos_sin_tope(limit=limite)
        omitidas_sin_evidencia_texto = 0
    else:
        todas_pendientes, stats = consultar_promos_sin_tope(limit=None)
        con_evidencia: List[Dict[str, Any]] = []
        omitidas_sin_evidencia_texto = 0
        for p in todas_pendientes:
            ok_ev, _motivo_ev = tiene_evidencia_potencial_tope(p)
            if ok_ev:
                con_evidencia.append(p)
            else:
                omitidas_sin_evidencia_texto += 1
        promos = con_evidencia[:limite]

    hay_ia = ia_disponible()
    aviso_ia: Optional[str] = None
    circuito = EstadoCircuitoIA()
    sugerencias: List[Dict[str, Any]] = []
    sin_evidencia: List[Dict[str, Any]] = []

    if not hay_ia:
        aviso_ia = (
            "IA deshabilitada: faltan GEMINI_API_KEY y ANTHROPIC_API_KEY en entorno/.env; "
            "se omitió la extracción automática de topes."
        )
        print(f"[WARN] {aviso_ia}", flush=True)
        for promo in promos:
            sin_evidencia.append(
                {
                    "id": int(promo["id"]),
                    "entidad": str(promo.get("entidad") or ""),
                    "comercio": str(promo.get("comercio") or ""),
                    "rubro": str(promo.get("rubro") or ""),
                    "porcentaje": promo.get("porcentaje"),
                    "tope_actual": promo.get("tope_reintegro"),
                    "frecuencia_actual": promo.get("frecuencia_tope"),
                    "tope_reintegro": None,
                    "frecuencia_tope": None,
                    "evidencia": "sin_api_keys_ia",
                    "proveedor": "ninguno",
                }
            )
    else:
        for promo in promos:
            res_ia = extraer_tope_con_ia(promo, circuito=circuito)
            registro = {
                "id": int(promo["id"]),
                "entidad": str(promo.get("entidad") or ""),
                "comercio": str(promo.get("comercio") or ""),
                "rubro": str(promo.get("rubro") or ""),
                "porcentaje": promo.get("porcentaje"),
                "tope_actual": promo.get("tope_reintegro"),
                "frecuencia_actual": promo.get("frecuencia_tope"),
                "tope_reintegro": res_ia["tope_reintegro"],
                "frecuencia_tope": res_ia["frecuencia_tope"],
                "evidencia": res_ia["evidencia"],
                "proveedor": res_ia["proveedor"],
            }
            if res_ia["confiable"] and res_ia["tope_reintegro"] is not None:
                sugerencias.append(registro)
            else:
                sin_evidencia.append(registro)

        if circuito.gemini_deshabilitado and circuito.motivo_gemini:
            aviso_ia = circuito.motivo_gemini

    proveedores_usados: Dict[str, int] = {"gemini": 0, "claude": 0, "ninguno": 0}
    for reg in sugerencias + sin_evidencia:
        prov = str(reg.get("proveedor") or "ninguno")
        proveedores_usados[prov] = proveedores_usados.get(prov, 0) + 1

    reporte: Dict[str, Any] = {
        "timestamp_art": now_iso,
        "modo": "APPLY" if es_apply else "DRY-RUN",
        "limit": limite,
        "incluir_sin_texto": incluir_sin_texto,
        "omitidas_sin_evidencia_texto": omitidas_sin_evidencia_texto,
        "ia_disponible": hay_ia,
        "aviso_ia": aviso_ia,
        "gemini_circuit_breaker": {
            "activado": circuito.gemini_deshabilitado,
            "motivo": circuito.motivo_gemini,
        },
        "proveedores_usados": proveedores_usados,
        "stats": stats,
        "analizadas": len(promos),
        "sugerencias": sugerencias,
        "sin_evidencia": sin_evidencia,
    }

    report_path = Path(args.report_path)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(reporte, ensure_ascii=False, indent=2), encoding="utf-8")

    print(
        f"Modo: {reporte['modo']} | Fecha: {now_iso} | Limit: {reporte['limit']} | "
        f"incluir_sin_texto={incluir_sin_texto}",
        flush=True,
    )
    print(
        f"Turso -> activas={stats['total_activas']} | en_rev=1={stats['total_en_revision']} | "
        f"pendientes={stats['total_pendientes']} (NULL={stats['total_sin_tope_null']}, "
        f"tope=0 sin confirmar={stats['total_tope_cero_sin_confirmar']}) | "
        f"excluidas: sin_tope={stats['total_explicito_sin_tope']}, solo_cuotas={stats['total_solo_cuotas']}",
        flush=True,
    )
    print(
        f"Pre-filtro -> omitidas_sin_evidencia_texto={omitidas_sin_evidencia_texto} | "
        f"analizadas={len(promos)} | ia_disponible={hay_ia} | proveedores={proveedores_usados} | "
        f"sugerencias_confiables={len(sugerencias)} | sin_evidencia={len(sin_evidencia)} | "
        f"reporte={report_path}",
        flush=True,
    )

    for s in sugerencias:
        print(
            f"  ANTES -> DESPUÉS | #{s['id']} {s['entidad']} · {s['comercio']}: "
            f"tope {s['tope_actual']} -> {s['tope_reintegro']} | "
            f"frec {s['frecuencia_actual']!r} -> {s['frecuencia_tope']!r} "
            f"({s['proveedor']})",
            flush=True,
        )

    if not es_apply:
        if not args.no_telegram:
            enviado = enviar_resumen_telegram(formatear_resumen_telegram(reporte))
            print(f"Telegram resumen enviado: {enviado}", flush=True)
        return 0

    if not sugerencias:
        print("No hay sugerencias confiables para aplicar en Turso.", flush=True)
        return 0

    stmts = construir_sentencias_apply(sugerencias, now_str=now_str)
    aplicadas = 0
    for i in range(0, len(stmts), 25):
        res_batch = turso_exec(stmts[i : i + 25])
        aplicadas += sum(r.get("affected_row_count", 0) for r in res_batch)
    print(f"[OK] Actualizadas en Turso: {aplicadas}/{len(sugerencias)} fila(s).", flush=True)

    if aplicadas > 0:
        ok_ref, detalle_ref = disparar_refresh_render()
        print(f"[{'OK' if ok_ref else 'WARN'}] {detalle_ref}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
