#!/usr/bin/env python3
"""
Enriquecedor determinístico (0 LLM) de `tope_reintegro`, `frecuencia_tope` y
legales/condiciones reales para promociones pendientes de Banco Galicia y MODO.

Fuentes públicas verificadas:
  - Banco Galicia: `GET https://loyalty.bff.bancogalicia.com.ar/api/portal/personalizacion/v1/promociones/idPromocion/{id}`
  - MODO: `GET https://www.modo.com.ar/promos/api/rewards/v2/slots` (mapa `card_id -> slug`)
          + `GET https://www.modo.com.ar/promos/{slug}` (JSON embebido en Next.js RSC)

Reglas de seguridad:
  - Dry-run por defecto (NO modifica Turso sin `--apply`).
  - Nunca toca `clave_externa`, `en_revision` ni filas con `tope_reintegro > 0`.
  - Nunca inventa montos: si el detalle no informa tope ni confirma "sin tope", marca `sin_dato`.
  - Reutiliza `es_tope_anomalo`, `es_promo_solo_cuotas`, `disparar_refresh_render` y el cliente Turso del repo.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import requests
from bs4 import BeautifulSoup

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import actualizar_promos_turso as apt  # noqa: E402
from scripts import audit_and_curate_promos as aud  # noqa: E402

DEFAULT_REPORT_PATH = ROOT_DIR / "logs" / "enrich_galicia_modo_last.json"
DEFAULT_WORKERS = 3
MAX_WORKERS_ALLOWED = 6
HTTP_TIMEOUT_SECONDS = 12.0
HTTP_MAX_RETRIES = 1

GALICIA_DETAIL_URL_TPL = (
    "https://loyalty.bff.bancogalicia.com.ar/api/portal/personalizacion/v1/promociones/idPromocion/{promo_id}"
)
GALICIA_HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36",
    "Origin": "https://beneficios.galicia.ar",
    "Referer": "https://beneficios.galicia.ar/",
    "Accept": "application/json",
    "Accept-Language": "es-AR,es;q=0.9",
}

MODO_SLOTS_URL = "https://www.modo.com.ar/promos/api/rewards/v2/slots"
MODO_SLOTS_IDS = (
    "web-modo-hub-carrousel_principal,"
    "web-modo-hub-supermercados,"
    "web-modo-hub-exclusivas-online,"
    "web-modo-hub-destacadas,"
    "web-modo-hub-promos-financiacion,"
    "web-modo-hub-mas-promos"
)
MODO_PROMO_URL_TPL = "https://www.modo.com.ar/promos/{slug}"
MODO_HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36",
    "Accept": "text/html,application/json;q=0.9,*/*;q=0.8",
    "Accept-Language": "es-AR,es;q=0.9",
}

BOILERPLATE_GALICIA_EXCL = {
    "",
    "verificar topes, tarjetas participantes y vigencia en el portal oficial",
}
BOILERPLATE_MODO_EXCL = {
    "",
    "verificar comercios adheridos, topes y vigencias en app modo",
    "verificar comercios adheridos y tope por banco en app modo",
    "verificar topes, tarjetas participantes y vigencia en el portal oficial",
}

_RE_GALICIA_ID = re.compile(r"/detalle/(\d+)")
_RE_SIN_TOPE = re.compile(r"\bsin\s+tope\b|\bsin\s+l[ií]mite\b", flags=re.IGNORECASE)
_RE_TOPE_UNICO = re.compile(
    r"\bmientras\s+dure\b"
    r"|\ben\s+total\s+(?:durante|mientras|por\s+vigencia|en\s+toda\s+la\s+vigencia)"
    r"|\bpor\s+[uú]nica\s+vez\b"
    r"|\bpor\s+vigencia\b"
    r"|\ben\s+toda\s+la\s+vigencia\b",
    flags=re.IGNORECASE,
)
_RE_RSC_PUSH = re.compile(r'self\.__next_f\.push\(\[1,"((?:\\.|[^"\\])*)"\]\)')

_MODO_CAP_PERIOD_MAP: Dict[str, str] = {
    "month": "Por mes",
    "monthly": "Por mes",
    "week": "Por semana",
    "weekly": "Por semana",
    "day": "Por día",
    "daily": "Por día",
    "transaction": "Por compra",
    "purchase": "Por compra",
    "promotion": "Por vigencia",
    "campaign": "Por vigencia",
    "once": "Por vigencia",
    "total": "Por vigencia",
}

_MODO_CAP_TYPE_LABEL: Dict[str, str] = {
    "bank": "por banco",
    "account": "por cuenta",
    "user": "por usuario",
    "client": "por cliente",
    "card": "por tarjeta",
    "merchant": "por comercio",
}

MAX_CHARS_EXCLUSIONES = 320


def _limpiar_html(raw: Any) -> str:
    txt = str(raw or "").strip()
    if not txt:
        return ""
    if "<" in txt and ">" in txt:
        soup = BeautifulSoup(txt, "html.parser")
        for tag in soup(["script", "style"]):
            tag.decompose()
        txt = soup.get_text(" ", strip=True)
    return " ".join(txt.split()).strip()


def _acotar_texto(txt: str, max_chars: int = MAX_CHARS_EXCLUSIONES) -> str:
    limpio = " ".join((txt or "").split()).strip()
    if len(limpio) <= max_chars:
        return limpio
    corte = limpio[: max_chars - 1]
    ultimo_espacio = corte.rfind(" ")
    if ultimo_espacio >= int(max_chars * 0.6):
        corte = corte[:ultimo_espacio]
    return corte.rstrip(" ,.;:-") + "…"


def _es_boilerplate_excl(entidad: str, texto: Any) -> bool:
    norm = " ".join(str(texto or "").strip().lower().split())
    if entidad == "Banco Galicia":
        return norm in BOILERPLATE_GALICIA_EXCL
    if entidad == "MODO":
        return norm in BOILERPLATE_MODO_EXCL
    return not norm


def _agregar_sufijo_sin_tope(vigencia: str) -> str:
    v = " ".join(str(vigencia or "").split()).strip()
    if not v:
        return "Sin tope de reintegro"
    if _RE_SIN_TOPE.search(v):
        return v
    return f"{v} · Sin tope"


def _http_get_con_reintento(
    session: requests.Session,
    url: str,
    *,
    headers: Dict[str, str],
    params: Optional[Dict[str, Any]] = None,
    timeout: float = HTTP_TIMEOUT_SECONDS,
    retries: int = HTTP_MAX_RETRIES,
) -> requests.Response:
    last_exc: Optional[Exception] = None
    for intento in range(max(0, int(retries)) + 1):
        try:
            resp = session.get(url, headers=headers, params=params, timeout=timeout, allow_redirects=True)
            if resp.status_code in (429, 500, 502, 503, 504) and intento < retries:
                time.sleep(1.0 * (intento + 1))
                continue
            return resp
        except requests.RequestException as exc:
            last_exc = exc
            if intento < retries:
                time.sleep(1.0 * (intento + 1))
                continue
            raise
    assert last_exc is not None
    raise last_exc


def consultar_pendientes_galicia_modo(
    *,
    entidad_filtro: str = "all",
    limit: int = 0,
) -> List[Dict[str, Any]]:
    """
    Selecciona en Turso las promos activas visibles pendientes de Banco Galicia y/o MODO
    reutilizando el criterio exacto de `scripts/audit_and_curate_promos.py` (excluye
    `en_revision = 1`, `tope_reintegro > 0`, `"sin tope"` explícito y `es_promo_solo_cuotas`).
    """
    entidades: List[str]
    if entidad_filtro == "galicia":
        entidades = ["Banco Galicia"]
    elif entidad_filtro == "modo":
        entidades = ["MODO"]
    else:
        entidades = ["Banco Galicia", "MODO"]

    ph = ", ".join("?" for _ in entidades)
    usa_limit = int(limit or 0) > 0
    sql = f"""
        SELECT id, entidad, rubro, comercio, dias_semana, porcentaje,
               cuotas_sin_interes, tope_reintegro, frecuencia_tope,
               medio_pago, vigencia_detalle, exclusiones_criticas,
               exclusiones_habituales_texto, fecha_fin, fuente,
               url_fuente, clave_externa,
               COALESCE(en_revision, 0) AS en_revision
        FROM promociones
        WHERE COALESCE(activa, 0) = 1
          AND COALESCE(en_revision, 0) = 0
          AND COALESCE(estado_auditoria, 'Verificada') != 'Vencida'
          AND entidad IN ({ph})
          AND (
            tope_reintegro IS NULL
            OR (
              tope_reintegro = 0
              AND NOT {aud._SQL_ES_SIN_TOPE}
              AND NOT {aud._SQL_ES_SOLO_CUOTAS}
            )
          )
        ORDER BY entidad ASC, id DESC
        {"LIMIT ?" if usa_limit else ""}
    """
    args = [apt._turso_encode_arg(e) for e in entidades]
    if usa_limit:
        args.append(apt._turso_encode_arg(int(limit)))

    res = aud.turso_exec([{"sql": sql, "args": args}])
    rows = res[0]["rows"] if res else []
    return [r for r in rows if aud.es_promo_pendiente_tope(r)]


def extraer_galicia_promo_id(url_fuente: Any) -> Optional[str]:
    m = _RE_GALICIA_ID.search(str(url_fuente or ""))
    return m.group(1) if m else None


def _normalizar_periodicidad_galicia(raw: Any) -> Optional[str]:
    s = apt.normalizar_clave(str(raw or ""))
    if not s:
        return None
    if "mensual" in s or "mes" in s:
        return "Por mes"
    if "semanal" in s or "semana" in s:
        return "Por semana"
    if "diar" in s or "dia" in s:
        return "Por día"
    if "transacc" in s or "compra" in s:
        return "Por compra"
    if "unic" in s or "vigencia" in s or "total" in s or "oneshot" in s:
        return "Por vigencia"
    return None


def _extraer_resumen_legal(legales: str, leyenda_tope: str = "", compra_min: Any = None) -> str:
    partes: List[str] = []
    if leyenda_tope:
        partes.append(leyenda_tope)
    if compra_min:
        try:
            cm_int = int(round(float(compra_min)))
            if cm_int > 0:
                partes.append(f"Compra mínima ${cm_int:,}.".replace(",", "."))
        except (TypeError, ValueError):
            pass

    if legales:
        # Priorizar la frase del legal donde figure tope/sin tope/válida
        oraciones = [o.strip() for o in re.split(r"(?<=[.])\s+", legales) if o.strip()]
        relevantes = [
            o for o in oraciones
            if re.search(r"tope|sin\s+l[ií]mite|m[ií]nim|v[aá]lida|exclusiv|no\s+aplica", o, flags=re.IGNORECASE)
        ]
        elegidas = relevantes[:2] if relevantes else oraciones[:2]
        for o in elegidas:
            if o not in " ".join(partes):
                partes.append(o)

    return _acotar_texto(" ".join(partes), max_chars=MAX_CHARS_EXCLUSIONES)


def parsear_detalle_galicia(promo: Dict[str, Any], payload: Dict[str, Any]) -> Dict[str, Any]:
    """
    Parsea la respuesta JSON de `idPromocion/{id}` de Banco Galicia de forma determinística.
    Devuelve dict con: `estado`, `cambios`, `discrepancia_frecuencia`, `evidencia`.
    """
    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, dict):
        return {
            "estado": "sin_dato",
            "cambios": None,
            "discrepancia_frecuencia": False,
            "evidencia": "payload_sin_data",
        }

    fin = data.get("financiero") or {}
    vig = data.get("vigencia") or {}
    ley = data.get("leyendas") or {}
    cond = data.get("condiciones") or {}

    tope_raw = fin.get("topeReintegro")
    tipo_tope = str(fin.get("tipoTope") or "").strip()
    compra_min = (fin.get("compra") or {}).get("minimo")
    periodicidad_raw = str(vig.get("periodicidad") or "").strip()
    one_shot = bool(cond.get("oneShot"))

    leyenda_tope = _limpiar_html(ley.get("tope"))
    legales = _limpiar_html(ley.get("legales"))
    texto_sin_tope = f"{leyenda_tope} {legales}"

    frec_api = _normalizar_periodicidad_galicia(periodicidad_raw)
    legal_es_unico = bool(_RE_TOPE_UNICO.search(legales))
    discrepancia_frecuencia = bool(
        (legal_es_unico or one_shot)
        and frec_api in ("Por mes", "Por semana", "Por día")
    )

    if discrepancia_frecuencia:
        frec_resuelta = "Por vigencia"
    else:
        frec_resuelta = frec_api or str(promo.get("frecuencia_tope") or "Por mes").strip() or "Por mes"

    tope_int = 0
    if tope_raw is not None and not isinstance(tope_raw, bool):
        try:
            tope_int = int(round(float(tope_raw)))
        except (TypeError, ValueError):
            tope_int = 0

    excl_actual = str(promo.get("exclusiones_criticas") or "").strip()
    puede_actualizar_excl = _es_boilerplate_excl("Banco Galicia", excl_actual)
    encabezado_tope = leyenda_tope
    if discrepancia_frecuencia and tope_int > 0:
        fmt_tope = f"${tope_int:,}".replace(",", ".")
        per_lbl = (periodicidad_raw or "mensual").strip().lower()
        encabezado_tope = (
            f"Tope de reintegro: {fmt_tope} por vigencia "
            f"(BFF informó {per_lbl}; prevalece legal)."
        )
    nueva_excl = _extraer_resumen_legal(legales, leyenda_tope=encabezado_tope, compra_min=compra_min)

    if tope_int > 0:
        es_anom, motivo_anom = apt.es_tope_anomalo(tope_int)
        if es_anom:
            return {
                "estado": "anomalo_descartado",
                "cambios": None,
                "discrepancia_frecuencia": discrepancia_frecuencia,
                "evidencia": f"topeReintegro={tope_int} descartado ({motivo_anom})",
            }

        ev_parts = [f"topeReintegro={tope_int}"]
        if tipo_tope:
            ev_parts.append(f"tipoTope={tipo_tope}")
        if periodicidad_raw:
            ev_parts.append(f"periodicidad={periodicidad_raw}")
        if discrepancia_frecuencia:
            causas = []
            if legal_es_unico:
                causas.append("legal='mientras dure/única vez'")
            if one_shot:
                causas.append("oneShot=True")
            ev_parts.append(f"CONFLICTO_FRECUENCIA({'+'.join(causas)} -> Por vigencia)")
        elif leyenda_tope:
            ev_parts.append(f"leyenda_tope={leyenda_tope[:100]!r}")

        cambios: Dict[str, Any] = {
            "tope_reintegro": tope_int,
            "frecuencia_tope": frec_resuelta,
        }
        if puede_actualizar_excl and nueva_excl:
            cambios["exclusiones_criticas"] = nueva_excl

        return {
            "estado": "con_tope_extraido",
            "cambios": cambios,
            "discrepancia_frecuencia": discrepancia_frecuencia,
            "evidencia": " | ".join(ev_parts),
        }

    # topeReintegro == 0 o null -> confirmar únicamente si legales dice explícitamente 'sin tope'
    if _RE_SIN_TOPE.search(texto_sin_tope):
        cambios_st: Dict[str, Any] = {
            "tope_reintegro": 0,
            "frecuencia_tope": "Sin tope",
            "vigencia_detalle": _agregar_sufijo_sin_tope(str(promo.get("vigencia_detalle") or "")),
        }
        if puede_actualizar_excl and nueva_excl:
            cambios_st["exclusiones_criticas"] = nueva_excl
        return {
            "estado": "sin_tope_confirmado",
            "cambios": cambios_st,
            "discrepancia_frecuencia": False,
            "evidencia": f"sin_tope_explicito ({(leyenda_tope or legales)[:120]})",
        }

    return {
        "estado": "sin_dato",
        "cambios": None,
        "discrepancia_frecuencia": False,
        "evidencia": f"topeReintegro={tope_raw!r} sin mención de 'sin tope'",
    }


def obtener_mapa_slugs_modo(
    session: Optional[requests.Session] = None,
    *,
    max_pages: int = 5,
    page_limit: int = 100,
) -> Dict[str, str]:
    """
    Consulta `/promos/api/rewards/v2/slots` una sola vez (paginado) para construir
    el mapa en memoria `card_id -> benefit.publication.slug`.
    """
    own_session = session is None
    sess = session or requests.Session()
    mapa: Dict[str, str] = {}
    try:
        for page in range(1, max(1, int(max_pages)) + 1):
            resp = _http_get_con_reintento(
                sess,
                MODO_SLOTS_URL,
                headers=MODO_HEADERS,
                params={
                    "ids": MODO_SLOTS_IDS,
                    "limit": min(100, max(1, int(page_limit))),
                    "page": page,
                    "source": "web_modo",
                    "origin": "WEB_MODO",
                    "slot_info": "true",
                },
            )
            if not resp.ok:
                break
            data = resp.json() or {}
            slots = data.get("slots") or []
            if not slots:
                break
            hay_mas = False
            for sl in slots:
                cards = sl.get("cards") or []
                pag = sl.get("pagination") or {}
                if isinstance(pag.get("total_pages"), int) and pag["total_pages"] > page:
                    hay_mas = True
                elif not pag and len(cards) >= page_limit:
                    hay_mas = True
                for item in cards:
                    cid = str(item.get("card_id") or "").strip()
                    slug = str(((item.get("benefit") or {}).get("publication") or {}).get("slug") or "").strip()
                    if cid and slug and cid not in mapa:
                        mapa[cid] = slug
            if not hay_mas:
                break
    finally:
        if own_session:
            sess.close()
    return mapa


def resolver_slug_modo(promo: Dict[str, Any], mapa_slugs: Dict[str, str]) -> Optional[str]:
    ce = str(promo.get("clave_externa") or "").strip()
    if ce.startswith("modo_slug:"):
        slug = ce[len("modo_slug:"):].strip()
        return slug or None
    if ce.startswith("modo_slot:"):
        cid = ce[len("modo_slot:"):].strip()
        return mapa_slugs.get(cid)
    return None


def decodificar_rsc_modo(html: str) -> str:
    """Decodifica los bloques `self.__next_f.push([1,"..."])` de Next.js RSC a texto plano/JSON."""
    chunks = _RE_RSC_PUSH.findall(html or "")
    partes: List[str] = []
    for ch in chunks:
        try:
            partes.append(json.loads(f'"{ch}"'))
        except Exception:
            partes.append(ch.replace('\\"', '"'))
    if partes:
        return "\n".join(partes)
    return html or ""


def _extraer_cap_modo_desde_rsc(rsc_texto: str) -> Dict[str, Any]:
    """Extrae los campos de tope estructurados del bloque JSON RSC de MODO."""
    info: Dict[str, Any] = {
        "cap_amount_period": None,
        "cap_transaction": None,
        "cap_period": "",
        "cap_type": "",
        "min_amount": None,
        "offer_caps": [],
    }
    m_cap = re.search(r'"cap_amount_period"\s*:\s*(\d+)', rsc_texto)
    if m_cap:
        info["cap_amount_period"] = int(m_cap.group(1))
    m_tx = re.search(r'"cap_transaction"\s*:\s*(\d+)', rsc_texto)
    if m_tx:
        info["cap_transaction"] = int(m_tx.group(1))
    m_per = re.search(r'"cap_period"\s*:\s*"([^"]*)"', rsc_texto)
    if m_per:
        info["cap_period"] = m_per.group(1).strip().lower()
    m_type = re.search(r'"cap_type"\s*:\s*"([^"]*)"', rsc_texto)
    if m_type:
        info["cap_type"] = m_type.group(1).strip().lower()
    m_min = re.search(r'"min_amount"\s*:\s*(\d+)', rsc_texto)
    if m_min:
        info["min_amount"] = int(m_min.group(1))

    m_oc = re.search(r'"offer_caps"\s*:\s*(\[[^\]]*\])', rsc_texto)
    if m_oc:
        try:
            parsed_oc = json.loads(m_oc.group(1))
            if isinstance(parsed_oc, list):
                info["offer_caps"] = parsed_oc
        except json.JSONDecodeError:
            pass
    return info


def _extraer_legal_tope_modo(rsc_texto: str) -> str:
    """Extrae el fragmento legal limpio (en límites de oración/palabra) que menciona 'tope de reintegro' o 'sin tope'."""
    for pat in (r"tope de reintegro", r"sin tope"):
        m = re.search(pat, rsc_texto, flags=re.IGNORECASE)
        if m:
            # Buscar inicio de oración o límite limpio hacia atrás (hasta 140 chars)
            win_start = max(0, m.start() - 140)
            prefijo = rsc_texto[win_start : m.start()]
            # Preferir corte tras salto de línea, comilla JSON o punto seguido de espacio
            cortes = [
                prefijo.rfind("\n"),
                prefijo.rfind('\\"'),
                prefijo.rfind('"'),
                prefijo.rfind(". "),
            ]
            mejor_corte = max(cortes)
            if mejor_corte >= 0:
                salto = 2 if prefijo[mejor_corte : mejor_corte + 2] in (". ", '\\"') else 1
                s = win_start + mejor_corte + salto
            else:
                # Avanzar al primer límite de palabra para no cortar una palabra por la mitad
                esp = prefijo.find(" ")
                s = win_start + esp + 1 if esp >= 0 else win_start

            # Buscar cierre limpio hacia adelante (hasta 240 chars)
            win_end = min(len(rsc_texto), m.end() + 240)
            sufijo = rsc_texto[m.end() : win_end]
            # Cortar antes de cerrar el string JSON si aparece comilla sin escapar
            fin_json = sufijo.find('","')
            if fin_json >= 0:
                sufijo = sufijo[:fin_json]
            e = m.end() + len(sufijo)
            frag = _limpiar_html(rsc_texto[s:e]).lstrip(" ,.;:-)\"")
            return _acotar_texto(frag, max_chars=MAX_CHARS_EXCLUSIONES)
    return ""


def parsear_rsc_modo(promo: Dict[str, Any], html: str, *, slug: str = "") -> Dict[str, Any]:
    """
    Parsea la página de detalle `https://www.modo.com.ar/promos/{slug}` de MODO.
    Regla de prioridad:
      1. `cap_amount_period > 0` (con `cap_period` y `cap_type`).
      2. Si `cap_amount_period == 0` y `cap_transaction > 0`: usar `cap_transaction` (`Por compra`).
      3. Si ambos son 0: verificar si el legal declara explícitamente `"sin tope"` (`sin_tope_confirmado`).
      4. Caso contrario: `sin_dato` (nunca inventar).
    """
    rsc = decodificar_rsc_modo(html)
    caps = _extraer_cap_modo_desde_rsc(rsc)
    legal_frag = _extraer_legal_tope_modo(rsc)

    cap_per = int(caps["cap_amount_period"] or 0)
    cap_tx = int(caps["cap_transaction"] or 0)
    period_raw = str(caps["cap_period"] or "").strip().lower()
    cap_type_raw = str(caps["cap_type"] or "").strip().lower()
    min_amount = int(caps["min_amount"] or 0)

    excl_actual = str(promo.get("exclusiones_criticas") or "").strip()
    puede_actualizar_excl = _es_boilerplate_excl("MODO", excl_actual)

    def _armar_nota_modo(monto_tope: int, frec_txt: str) -> str:
        partes: List[str] = []
        cap_type_lbl = _MODO_CAP_TYPE_LABEL.get(cap_type_raw, "")
        if monto_tope > 0:
            fmt = f"${monto_tope:,}".replace(",", ".")
            s_tope = f"Tope de reintegro {fmt} {frec_txt.lower()}"
            if cap_type_lbl:
                s_tope += f" ({cap_type_lbl})"
            partes.append(s_tope + ".")
        if min_amount > 0:
            fmt_min = f"${min_amount:,}".replace(",", ".")
            partes.append(f"Compra mínima {fmt_min}.")
        if legal_frag:
            partes.append(legal_frag)
        return _acotar_texto(" ".join(partes), max_chars=MAX_CHARS_EXCLUSIONES)

    if cap_per > 0:
        es_anom, motivo_anom = apt.es_tope_anomalo(cap_per)
        if es_anom:
            return {
                "estado": "anomalo_descartado",
                "cambios": None,
                "discrepancia_frecuencia": False,
                "evidencia": f"slug={slug} cap_amount_period={cap_per} descartado ({motivo_anom})",
            }
        frec = _MODO_CAP_PERIOD_MAP.get(period_raw, "Por mes")
        nota_excl = _armar_nota_modo(cap_per, frec)
        cambios: Dict[str, Any] = {
            "tope_reintegro": cap_per,
            "frecuencia_tope": frec,
        }
        if puede_actualizar_excl and nota_excl:
            cambios["exclusiones_criticas"] = nota_excl
        ev = f"slug={slug} | cap_amount_period={cap_per} | cap_period={period_raw!r} | cap_type={cap_type_raw!r}"
        if min_amount > 0:
            ev += f" | min_amount={min_amount}"
        return {
            "estado": "con_tope_extraido",
            "cambios": cambios,
            "discrepancia_frecuencia": False,
            "evidencia": ev,
        }

    if cap_tx > 0:
        es_anom, motivo_anom = apt.es_tope_anomalo(cap_tx)
        if es_anom:
            return {
                "estado": "anomalo_descartado",
                "cambios": None,
                "discrepancia_frecuencia": False,
                "evidencia": f"slug={slug} cap_transaction={cap_tx} descartado ({motivo_anom})",
            }
        frec = "Por compra"
        nota_excl = _armar_nota_modo(cap_tx, frec)
        cambios_tx: Dict[str, Any] = {
            "tope_reintegro": cap_tx,
            "frecuencia_tope": frec,
        }
        if puede_actualizar_excl and nota_excl:
            cambios_tx["exclusiones_criticas"] = nota_excl
        return {
            "estado": "con_tope_extraido",
            "cambios": cambios_tx,
            "discrepancia_frecuencia": False,
            "evidencia": f"slug={slug} | cap_transaction={cap_tx} | cap_type={cap_type_raw!r}",
        }

    if _RE_SIN_TOPE.search(legal_frag or rsc):
        cambios_st: Dict[str, Any] = {
            "tope_reintegro": 0,
            "frecuencia_tope": "Sin tope",
            "vigencia_detalle": _agregar_sufijo_sin_tope(str(promo.get("vigencia_detalle") or "")),
        }
        if puede_actualizar_excl:
            if legal_frag:
                if legal_frag.lower().startswith("sin tope de reintegro"):
                    excl_st = _acotar_texto(legal_frag, max_chars=MAX_CHARS_EXCLUSIONES)
                else:
                    excl_st = _acotar_texto(
                        f"Sin tope de reintegro. {legal_frag}",
                        max_chars=MAX_CHARS_EXCLUSIONES,
                    )
            else:
                excl_st = "Sin tope de reintegro."
            cambios_st["exclusiones_criticas"] = excl_st
        return {
            "estado": "sin_tope_confirmado",
            "cambios": cambios_st,
            "discrepancia_frecuencia": False,
            "evidencia": f"slug={slug} | sin_tope_explicito ({legal_frag[:100]})",
        }

    return {
        "estado": "sin_dato",
        "cambios": None,
        "discrepancia_frecuencia": False,
        "evidencia": f"slug={slug} | cap_amount_period={caps['cap_amount_period']} cap_transaction={caps['cap_transaction']}",
    }


def construir_sentencias_apply(
    cambios_propuestos: Sequence[Dict[str, Any]],
    *,
    now_str: str,
) -> List[Dict[str, Any]]:
    """
    Construye UPDATE estrictamente protegidos:
      `WHERE id = ? AND COALESCE(en_revision, 0) = 0 AND (tope_reintegro IS NULL OR tope_reintegro = 0)`
    Nunca modifica `clave_externa`, `en_revision` ni filas con `tope_reintegro > 0`.
    """
    stmts: List[Dict[str, Any]] = []
    for item in cambios_propuestos:
        desp = item.get("despues")
        if not isinstance(desp, dict) or not desp:
            continue
        pid = int(item["id"])
        set_clauses: List[str] = []
        args: List[Dict[str, Any]] = []

        if "tope_reintegro" in desp:
            tope_val = int(desp["tope_reintegro"])
            if tope_val > 0 and apt.es_tope_anomalo(tope_val)[0]:
                continue
            set_clauses.append("tope_reintegro = ?")
            args.append(apt._turso_encode_arg(tope_val))
        if "frecuencia_tope" in desp and desp["frecuencia_tope"] is not None:
            set_clauses.append("frecuencia_tope = ?")
            args.append(apt._turso_encode_arg(str(desp["frecuencia_tope"])))
        if "vigencia_detalle" in desp and desp["vigencia_detalle"] is not None:
            set_clauses.append("vigencia_detalle = ?")
            args.append(apt._turso_encode_arg(str(desp["vigencia_detalle"])))
        if "exclusiones_criticas" in desp and desp["exclusiones_criticas"] is not None:
            set_clauses.append("exclusiones_criticas = ?")
            args.append(apt._turso_encode_arg(str(desp["exclusiones_criticas"])))

        if not set_clauses:
            continue

        set_clauses.append("ultima_actualizacion = ?")
        args.append(apt._turso_encode_arg(now_str))
        args.append(apt._turso_encode_arg(pid))

        stmts.append(
            {
                "sql": (
                    f"UPDATE promociones SET {', '.join(set_clauses)} "
                    "WHERE id = ? "
                    "AND COALESCE(en_revision, 0) = 0 "
                    "AND (tope_reintegro IS NULL OR tope_reintegro = 0)"
                ),
                "args": args,
            }
        )
    return stmts


def _nuevo_contador_entidad() -> Dict[str, int]:
    return {
        "elegibles": 0,
        "con_tope_extraido": 0,
        "sin_tope_confirmado": 0,
        "sin_dato": 0,
        "sin_slug": 0,
        "discrepancias_frecuencia": 0,
        "anomalos_descartados": 0,
        "errores_http": 0,
    }


def procesar_promos(
    promos: Sequence[Dict[str, Any]],
    *,
    workers: int = DEFAULT_WORKERS,
    mapa_slugs_modo: Optional[Dict[str, str]] = None,
) -> Tuple[Dict[str, Dict[str, int]], List[Dict[str, Any]], List[Dict[str, Any]]]:
    """
    Descarga y parsea en paralelo acotado los detalles de Galicia y MODO.
    Devuelve `(resumen_por_entidad, cambios_propuestos, sin_cambio)`.
    """
    resumen: Dict[str, Dict[str, int]] = {}
    cambios_propuestos: List[Dict[str, Any]] = []
    sin_cambio: List[Dict[str, Any]] = []

    hay_modo = any(p.get("entidad") == "MODO" for p in promos)
    if mapa_slugs_modo is None:
        mapa_slugs_modo = obtener_mapa_slugs_modo() if hay_modo else {}

    def _procesar_una(promo: Dict[str, Any]) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        ent = str(promo.get("entidad") or "")
        sess = requests.Session()
        try:
            if ent == "Banco Galicia":
                gal_id = extraer_galicia_promo_id(promo.get("url_fuente"))
                if not gal_id:
                    return promo, {
                        "estado": "sin_slug",
                        "cambios": None,
                        "discrepancia_frecuencia": False,
                        "evidencia": f"sin_id_en_url_fuente ({promo.get('url_fuente')!r})",
                    }
                url = GALICIA_DETAIL_URL_TPL.format(promo_id=gal_id)
                resp = _http_get_con_reintento(sess, url, headers=GALICIA_HEADERS)
                if not resp.ok:
                    return promo, {
                        "estado": "errores_http",
                        "cambios": None,
                        "discrepancia_frecuencia": False,
                        "evidencia": f"HTTP {resp.status_code} en {url}",
                    }
                return promo, parsear_detalle_galicia(promo, resp.json())

            if ent == "MODO":
                slug = resolver_slug_modo(promo, mapa_slugs_modo or {})
                if not slug:
                    return promo, {
                        "estado": "sin_slug",
                        "cambios": None,
                        "discrepancia_frecuencia": False,
                        "evidencia": f"sin_slug_en_slots ({promo.get('clave_externa')!r})",
                    }
                url = MODO_PROMO_URL_TPL.format(slug=slug)
                resp = _http_get_con_reintento(sess, url, headers=MODO_HEADERS)
                if not resp.ok:
                    return promo, {
                        "estado": "errores_http",
                        "cambios": None,
                        "discrepancia_frecuencia": False,
                        "evidencia": f"HTTP {resp.status_code} en {url}",
                    }
                return promo, parsear_rsc_modo(promo, resp.text, slug=slug)

            return promo, {
                "estado": "sin_dato",
                "cambios": None,
                "discrepancia_frecuencia": False,
                "evidencia": "entidad_no_soportada",
            }
        except Exception as exc:
            return promo, {
                "estado": "errores_http",
                "cambios": None,
                "discrepancia_frecuencia": False,
                "evidencia": f"{type(exc).__name__}: {exc}",
            }
        finally:
            sess.close()

    n_workers = max(1, min(int(workers or DEFAULT_WORKERS), MAX_WORKERS_ALLOWED))
    with ThreadPoolExecutor(max_workers=n_workers) as pool:
        futs = [pool.submit(_procesar_una, p) for p in promos]
        for fut in as_completed(futs):
            promo, res = fut.result()
            ent = str(promo.get("entidad") or "")
            cnt = resumen.setdefault(ent, _nuevo_contador_entidad())
            cnt["elegibles"] += 1

            est = str(res.get("estado") or "sin_dato")
            if est in cnt:
                cnt[est] += 1
            elif est == "anomalo_descartado":
                cnt["anomalos_descartados"] += 1
            else:
                cnt["sin_dato"] += 1

            if res.get("discrepancia_frecuencia"):
                cnt["discrepancias_frecuencia"] += 1

            antes = {
                "tope_reintegro": promo.get("tope_reintegro"),
                "frecuencia_tope": promo.get("frecuencia_tope"),
                "vigencia_detalle": promo.get("vigencia_detalle"),
                "exclusiones_criticas": promo.get("exclusiones_criticas"),
            }
            registro = {
                "id": int(promo["id"]),
                "entidad": ent,
                "comercio": str(promo.get("comercio") or ""),
                "porcentaje": promo.get("porcentaje"),
                "estado": est,
                "discrepancia_frecuencia": bool(res.get("discrepancia_frecuencia")),
                "antes": antes,
                "despues": res.get("cambios"),
                "evidencia": res.get("evidencia"),
            }
            if res.get("cambios"):
                cambios_propuestos.append(registro)
            else:
                sin_cambio.append(registro)

    cambios_propuestos.sort(key=lambda x: (x["entidad"], -x["id"]))
    sin_cambio.sort(key=lambda x: (x["entidad"], -x["id"]))
    return resumen, cambios_propuestos, sin_cambio


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Enriquecedor determinístico (0 LLM) de topes para Banco Galicia y MODO."
    )
    grupo = parser.add_mutually_exclusive_group()
    grupo.add_argument("--dry-run", action="store_true", default=True, help="Solo lectura (default).")
    grupo.add_argument("--apply", action="store_true", help="Aplica UPDATEs protegidos en Turso.")
    parser.add_argument(
        "--entidad",
        choices=("all", "galicia", "modo"),
        default="all",
        help="Entidad a procesar (default: all).",
    )
    parser.add_argument("--limit", type=int, default=0, help="Máximo de promos a procesar (0 = todas).")
    parser.add_argument(
        "--workers",
        type=int,
        default=DEFAULT_WORKERS,
        help=f"Concurrencia HTTP acotada (default: {DEFAULT_WORKERS}, max: {MAX_WORKERS_ALLOWED}).",
    )
    parser.add_argument(
        "--report-path",
        default=str(DEFAULT_REPORT_PATH),
        help="Ruta del reporte JSON (default: logs/enrich_galicia_modo_last.json).",
    )
    return parser.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)
    aud.load_dotenv(ROOT_DIR / ".env")

    es_apply = bool(args.apply)
    ahora = datetime.now(aud.TZ_ART)
    now_iso = ahora.isoformat(timespec="seconds")
    now_str = ahora.strftime("%d/%m/%Y %H:%M")

    t0 = time.monotonic()
    promos = consultar_pendientes_galicia_modo(
        entidad_filtro=args.entidad,
        limit=args.limit,
    )
    resumen, cambios_propuestos, sin_cambio = procesar_promos(
        promos,
        workers=args.workers,
    )
    segundos = round(time.monotonic() - t0, 2)

    reporte: Dict[str, Any] = {
        "timestamp_art": now_iso,
        "modo": "APPLY" if es_apply else "DRY-RUN",
        "entidad_filtro": args.entidad,
        "limit": int(args.limit or 0),
        "workers": max(1, min(int(args.workers or DEFAULT_WORKERS), MAX_WORKERS_ALLOWED)),
        "segundos": segundos,
        "resumen_por_entidad": resumen,
        "total_cambios_propuestos": len(cambios_propuestos),
        "total_sin_cambio": len(sin_cambio),
        "cambios_propuestos": cambios_propuestos,
        "sin_cambio": sin_cambio,
    }

    report_path = Path(args.report_path)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(reporte, ensure_ascii=False, indent=2), encoding="utf-8")

    print(
        f"Modo: {reporte['modo']} | Entidad: {args.entidad} | Fecha: {now_iso} | "
        f"Elegibles: {len(promos)} | Tiempo: {segundos}s | Reporte: {report_path}",
        flush=True,
    )
    for ent, cnt in sorted(resumen.items()):
        print(
            f"  [{ent}] elegibles={cnt['elegibles']} | con_tope={cnt['con_tope_extraido']} | "
            f"sin_tope_conf={cnt['sin_tope_confirmado']} | sin_dato={cnt['sin_dato']} | "
            f"sin_slug={cnt['sin_slug']} | disc_frec={cnt['discrepancias_frecuencia']} | "
            f"anomalos={cnt['anomalos_descartados']} | err_http={cnt['errores_http']}",
            flush=True,
        )

    if not es_apply:
        print(f"Total cambios propuestos (DRY-RUN): {len(cambios_propuestos)}", flush=True)
        return 0

    if not cambios_propuestos:
        print("No hay cambios propuestos para aplicar en Turso.", flush=True)
        return 0

    stmts = construir_sentencias_apply(cambios_propuestos, now_str=now_str)
    for c in cambios_propuestos:
        print(
            f"  ANTES -> DESPUÉS | #{c['id']} {c['entidad']} · {c['comercio']}: "
            f"tope {c['antes']['tope_reintegro']} -> {c['despues'].get('tope_reintegro')} | "
            f"frec {c['antes']['frecuencia_tope']!r} -> {c['despues'].get('frecuencia_tope')!r}",
            flush=True,
        )

    aplicadas = 0
    for i in range(0, len(stmts), 25):
        res_batch = aud.turso_exec(stmts[i : i + 25])
        aplicadas += sum(r.get("affected_row_count", 0) for r in res_batch)
    print(f"[OK] Actualizadas en Turso: {aplicadas}/{len(stmts)} fila(s).", flush=True)

    if aplicadas > 0 and os.getenv("RENDER_REFRESH_URL", "").strip():
        ok_ref, detalle_ref = aud.disparar_refresh_render()
        print(f"[{'OK' if ok_ref else 'WARN'}] {detalle_ref} (contemplar TTL/cold start).", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
