#!/usr/bin/env python3
"""
Conector oficial de beneficios de Banco Santander Argentina
(`https://www.santander.com.ar/bff-benefits/`) hacia Turso.

Modo seguro:
  - Dry-run por defecto (NO escribe en Turso sin `--apply`).
  - Cliente HTTP `requests.Session()` con `Accept: application/json`,
    `User-Agent` honesto (NO `Mozilla/5.0 Chrome/...`), verificación TLS estándar,
    timeouts explícitos y retries acotados con backoff ante 429/5xx.
  - Nunca ejecuta DELETE ni desactiva verificación TLS.
  - Clave externa determinística: `santander:{brand_id}:{pub_id}`.
  - En UPDATE protege filas con `en_revision = 1` y campos curados manualmente
    (`tope_reintegro`, `frecuencia_tope`, `dias_semana`, `zona_geografica`,
    `vigencia_detalle`), reactiva desde `'Vencida'` y actualiza solo el sufijo
    `Hasta YYYY-MM-DD` cuando cambia `fecha_fin`.
  - Deduplica en memoria contra filas activas existentes de `Banco Santander`
    provenientes de `playdigital:banco santander:*` y `payway:*`.

Uso:
  - Dry-run completo:
      .venv/bin/python scripts/sync_santander_turso.py
  - Dry-run acotado:
      .venv/bin/python scripts/sync_santander_turso.py --max-brands 50 --sample 20
  - Aplicar en Turso:
      .venv/bin/python scripts/sync_santander_turso.py --apply
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import threading
import time
import urllib.request
from collections import Counter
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

SANTANDER_BFF_BASE_URL = "https://www.santander.com.ar/bff-benefits"
SANTANDER_PORTAL_URL = "https://www.santander.com.ar/personas/beneficios"
SANTANDER_USER_AGENT = "RadarPromociones/1.0"
HTTP_TIMEOUT_SECONDS = 15.0
DEFAULT_PAGE_LIMIT = 100
DEFAULT_WORKERS = 3
DEFAULT_DELAY_MS = 120
DEFAULT_SCOPE = "core"
DEFAULT_FAIL_FAST_ERRORS = 5
MAX_HTTP_RETRIES = 3


class SantanderFailFastError(RuntimeError):
    """Error lanzado al abortar temprano por bloqueo/tarpit consecutivo (Akamai/red)."""

# Scope `core` (default): colecciones de alto valor confirmadas contra /categories?type=STA|EXC.
# Excluye `VAR` (Otros, ~412 marcas), `IND` no destacadas (boutiques locales), `CPE` y `PELU`.
CORE_CATEGORIES_SANTANDER: Tuple[str, ...] = (
    "DES",  # Destacados (cadenas top de indumentaria/shoppings y campañas principales)
    "COM",  # Combustible (YPF)
    "SUP",  # Supermercados
    "FAR",  # Farmacias
    "PER",  # Perfumerías / Shoppings adheridos
    "GAS",  # Gastronomía
    "DEP",  # Deporte
    "HOG",  # Hogar
    "VIA",  # Viajes
    "LIB",  # Librerías (unificado en Cines, Librerías y Ocio)
    "ESP",  # Espectáculos (unificado en Cines, Librerías y Ocio)
    "JUG",  # Infantiles / Jugueterías
    "PET",  # Mascotas
    "AUT",  # Automotor
    "EDU",  # Formación / Educación
)
CORE_EXCLUSIVES_SANTANDER: Tuple[str, ...] = (
    "SEC",  # Select
)

_RE_HASTA_ISO = re.compile(r"(\bHasta\s+)(\d{4}-\d{2}-\d{2})\b", flags=re.IGNORECASE)

_DIAS_BOOL_COLS: Tuple[Tuple[str, str], ...] = (
    ("monday", "Lunes"),
    ("tuesday", "Martes"),
    ("wednesday", "Miércoles"),
    ("thursday", "Jueves"),
    ("friday", "Viernes"),
    ("saturday", "Sábado"),
    ("sunday", "Domingo"),
)

# Mapa canónico de códigos de categoría STA/especiales -> apt.RUBROS_VALIDOS
# (Librerías y Espectáculos unificados en "Cines, Librerías y Ocio" como en ef30d30)
_MAPA_CATEGORIA_RUBRO_SANTANDER: Dict[str, str] = {
    "COM": "Combustibles",
    "SUP": "Supermercados",
    "GAS": "Gastronomía",
    "DIN": "Gastronomía",
    "FAR": "Farmacias y Perfumerías",
    "PER": "Farmacias y Perfumerías",
    "CPE": "Farmacias y Perfumerías",
    "PELU": "Farmacias y Perfumerías",
    "IND": "Indumentaria y Shoppings",
    "DEP": "Deportes y Calzado",
    "HOG": "Hogar y Construcción",
    "VIA": "Turismo",
    "LIB": "Cines, Librerías y Ocio",
    "ESP": "Cines, Librerías y Ocio",
    "JUG": "Jugueterías",
    "PET": "Mascotas",
    "EDU": "Educación",
    "AUT": "Transporte y Movilidad",
}

# Prioridad de categorías cuando una publicación trae más de un código STA
_PRIORIDAD_CATEGORIAS_SANTANDER: Tuple[str, ...] = (
    "COM",
    "SUP",
    "FAR",
    "PER",
    "GAS",
    "DIN",
    "DEP",
    "IND",
    "HOG",
    "JUG",
    "LIB",
    "ESP",
    "PET",
    "EDU",
    "AUT",
    "VIA",
    "CPE",
    "PELU",
)

# Códigos de categoría / patrones que indican promos fuera de Argentina (ej. Uruguay)
_CODIGOS_FUERA_AR = {"VUR"}

# Localidades/provincias explícitas compatibles con `coincide_zona_jerarquica` en api_promos.py
_LOCALIDADES_EXPLICITAS_SANTANDER: Tuple[Tuple[re.Pattern, str], ...] = (
    (re.compile(r"\b(?:mar\s+del\s+plata|mardel)\b", re.I), "Mar del Plata"),
    (re.compile(r"\bpinamar\b", re.I), "Pinamar"),
    (re.compile(r"\bvilla\s+gesell\b", re.I), "Villa Gesell"),
    (re.compile(r"\bcaril[oó]\b", re.I), "Cariló"),
    (re.compile(r"\bmiramar\b", re.I), "Miramar"),
    (re.compile(r"\bnecochea\b", re.I), "Necochea"),
    (re.compile(r"\bmonte\s+hermoso\b", re.I), "Monte Hermoso"),
    (re.compile(r"\bcosta\s+esmeralda\b", re.I), "Costa Esmeralda"),
    (re.compile(r"\bmar\s+de\s+aj[oó]\b", re.I), "Mar de Ajó"),
    (re.compile(r"\bsan\s+bernardo\b", re.I), "San Bernardo"),
    (re.compile(r"\bsanta\s+teresita\b", re.I), "Santa Teresita"),
    (re.compile(r"\bsan\s+clemente\b", re.I), "San Clemente"),
    (re.compile(r"\bpartido\s+de\s+la\s+costa\b", re.I), "Partido de la Costa"),
    (re.compile(r"\bcosta\s+atl[aá]ntica\b", re.I), "Costa Atlántica"),
    (re.compile(r"\btandil\b", re.I), "Tandil"),
    (re.compile(r"\bc[oó]rdoba\b", re.I), "Córdoba"),
    (re.compile(r"\brosario\b", re.I), "Rosario"),
    (re.compile(r"\bmendoza\b", re.I), "Mendoza"),
    (re.compile(r"\bbariloche\b", re.I), "Bariloche"),
    (re.compile(r"\bneuqu[eé]n\b", re.I), "Neuquén"),
    (re.compile(r"\bsalta\b", re.I), "Salta"),
    (re.compile(r"\btucum[aá]n\b", re.I), "Tucumán"),
)


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", apt.normalizar_clave(s or ""))


def _html_a_texto(raw: Any) -> str:
    txt = str(raw or "").strip()
    if not txt:
        return ""
    if "<" in txt and ">" in txt:
        txt = BeautifulSoup(txt, "html.parser").get_text(" ", strip=True)
    return " ".join(txt.split()).strip()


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
    raw_url = (os.environ.get("TURSO_DATABASE_URL") or env_local.get("TURSO_DATABASE_URL") or "").strip()
    token = (os.environ.get("TURSO_AUTH_TOKEN") or env_local.get("TURSO_AUTH_TOKEN") or "").strip()
    return raw_url, token


def _turso_exec(statements: List[dict], env_path: Optional[Path] = None) -> List[dict]:
    raw_url, token = _obtener_credenciales_turso(env_path=env_path)
    url = apt._turso_pipeline_url(raw_url) if raw_url else ""
    if not url or not token:
        raise RuntimeError("Faltan TURSO_DATABASE_URL / TURSO_AUTH_TOKEN en el entorno o .env")

    requests_payload: List[dict] = [{"type": "execute", "stmt": st} for st in statements]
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
    with urllib.request.urlopen(req, timeout=apt.TURSO_TIMEOUT_SECONDS) as resp:
        payload = json.loads(resp.read().decode("utf-8"))

    results: List[dict] = []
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
            results.append({"cols": cols, "rows": rows})
    return results


def crear_session_santander() -> requests.Session:
    """Crea una sesión HTTP honesta y TLS estándar compatible con Akamai en santander.com.ar."""
    session = requests.Session()
    session.headers.update(
        {
            "Accept": "application/json",
            "User-Agent": SANTANDER_USER_AGENT,
        }
    )
    return session


def _get_json_con_retry(
    session: requests.Session,
    url: str,
    params: Optional[Dict[str, Any]] = None,
    timeout: float = HTTP_TIMEOUT_SECONDS,
    max_retries: int = MAX_HTTP_RETRIES,
) -> Tuple[Optional[Any], Optional[str]]:
    """GET JSON con retries acotados y backoff exponencial ante 429/5xx, 403 aislado o red."""
    last_err = ""
    for intento in range(1, max(1, int(max_retries)) + 1):
        try:
            resp = session.get(url, params=params, timeout=timeout)
            if resp.ok:
                return resp.json(), None
            last_err = f"http_{resp.status_code}"
            if resp.status_code == 403 and intento == 1 and max_retries >= 2:
                # Backoff corto ante un 403 aislado de micro-ráfaga (máximo 1 reintento)
                time.sleep(1.5)
                continue
            if resp.status_code in (429, 500, 502, 503, 504) and intento < max_retries:
                time.sleep(0.8 * (2 ** (intento - 1)))
                continue
            return None, last_err
        except (requests.RequestException, ValueError) as exc:
            last_err = f"err_{type(exc).__name__}"
            if intento < max_retries:
                time.sleep(0.8 * (2 ** (intento - 1)))
                continue
            return None, last_err
    return None, last_err or "error_desconocido"


def _parsear_fecha_iso_santander(raw: Any) -> str:
    txt = str(raw or "").strip()
    if len(txt) >= 10:
        iso = txt[:10]
        if apt.validar_fecha_iso_estricta(iso):
            return iso
    return ""


def _extraer_dias_santander(item: dict) -> str:
    if bool(item.get("fullWeek")):
        return "Todos los días"
    presentes = [es for campo, es in _DIAS_BOOL_COLS if bool(item.get(campo))]
    if not presentes or len(presentes) == 7:
        return "Todos los días"
    return ", ".join(presentes)


def _extraer_cuotas_sin_interes_santander(item: dict) -> Tuple[int, bool]:
    """
    Devuelve (cuotas_sin_interes, tiene_cuotas_con_interes_solamente).
    Si `interestFreeFees` es True toma `max(initialQuote, finalQuote)`.
    Si `interestFreeFees` es False pero `finalQuote`/`initialQuote` > 0 (cuotas con interés),
    devuelve cuotas=0 y flag `tiene_cuotas_con_interes=True`.
    """
    iq = int(item.get("initialQuote") or 0)
    fq = int(item.get("finalQuote") or 0)
    max_q = max(iq, fq)
    if bool(item.get("interestFreeFees")):
        if 1 <= max_q <= 36:
            return max_q, False
        texts = item.get("texts") or {}
        fees_t = int(texts.get("fees") or 0) if isinstance(texts, dict) else 0
        if 1 <= fees_t <= 36:
            return fees_t, False
        return 0, False
    return 0, max_q > 0


def _es_promo_fuera_argentina_santander(item: dict, codigos_cat: Sequence[str], legal_txt: str) -> bool:
    if any(c in _CODIGOS_FUERA_AR for c in codigos_cat):
        return True
    low = apt.normalizar_clave(legal_txt)
    if "republica oriental del uruguay" in low and "republica argentina" not in low:
        return True
    if re.search(r"\bpesos\s+uruguayos\b|\buyu\b|\busd\b|\bu\$s\b", low):
        if "en uruguay" in low or "en brasil" in low or "en chile" in low or "en el exterior" in low:
            return True
    return False


def _extraer_tope_y_frecuencia_santander(
    item: dict,
    porcentaje: int,
    cuotas: int,
    texts_desc: str,
    legal_txt: str,
) -> Tuple[int, str]:
    """Extrae tope numérico y frecuencia desde los campos estructurados sin inventar montos."""
    if porcentaje == 0 and cuotas > 0:
        return 0, "Sin tope"

    top_raw = item.get("topAmount")
    tope = 0
    if top_raw not in (None, "", False):
        try:
            cand = int(round(float(top_raw)))
            if cand > 0 and not apt.es_tope_anomalo(cand)[0] and cand < apt.TOPE_REINTEGRO_ANOMALO_UMBRAL:
                tope = cand
        except (TypeError, ValueError):
            tope = 0

    freq_obj = item.get("frecuency") if isinstance(item.get("frecuency"), dict) else {}
    freq_code = str(freq_obj.get("code") or "").strip().upper()
    freq_desc = apt.normalizar_clave(str(freq_obj.get("description") or ""))
    blob_txt = apt.normalizar_clave(f"{texts_desc} {legal_txt}")

    if tope > 0:
        if freq_code == "A" or "transaccion" in freq_desc or "por compra" in apt.normalizar_clave(texts_desc):
            return tope, "Por transacción"
        if freq_code == "S" or "seman" in freq_desc or "por semana" in apt.normalizar_clave(texts_desc):
            return tope, "Por semana"
        if freq_code == "V" or "vigencia" in freq_desc or "campan" in freq_desc:
            return tope, "Por vigencia"
        if freq_code == "M" or "mensual" in freq_desc or bool(item.get("monthlyCut")):
            return tope, "Por mes"
        if "por transaccion" in blob_txt or "por compra" in blob_txt:
            return tope, "Por transacción"
        if "semanal" in blob_txt or "por semana" in blob_txt:
            return tope, "Por semana"
        return tope, "Por mes"

    # tope == 0: distinguir solo con evidencia explícita entre "Sin tope" y "Consultar"
    if apt._menciona_sin_tope(texts_desc) or apt._menciona_sin_tope(legal_txt) or re.search(r"\bsin\s+(?:un\s+)?tope\b", blob_txt):
        return 0, "Sin tope"
    return 0, "Consultar"


def _inferir_rubro_santander(comercio: str, codigos_cat: Sequence[str]) -> str:
    # Primero chequear mapa exacto por comercio conocido (ej. Cabify -> Transporte y Movilidad aunque venga en VIA)
    c_norm = apt.normalizar_clave(comercio)
    if c_norm in apt.MAPA_RUBRO_POR_COMERCIO:
        rubro_com = apt.MAPA_RUBRO_POR_COMERCIO[c_norm]
        if rubro_com in ("Cine", "Librería"):
            rubro_com = "Cines, Librerías y Ocio"
        if rubro_com in apt.RUBROS_VALIDOS:
            return rubro_com

    codes_set = {c.upper() for c in codigos_cat if c}
    for code in _PRIORIDAD_CATEGORIAS_SANTANDER:
        if code in codes_set and code in _MAPA_CATEGORIA_RUBRO_SANTANDER:
            rubro = _MAPA_CATEGORIA_RUBRO_SANTANDER[code]
            if rubro in apt.RUBROS_VALIDOS:
                return rubro

    rubro_fb = apt.normalizar_rubro(apt._inferir_rubro_modo(comercio))
    if rubro_fb in ("Cine", "Librería"):
        rubro_fb = "Cines, Librerías y Ocio"
    return rubro_fb if rubro_fb in apt.RUBROS_VALIDOS else "Otros"


def _inferir_segmento_santander(
    codigos_cat: Sequence[str],
    tag_obj: Optional[dict],
    additional_txt: str,
    legal_txt: str,
) -> str:
    codes_set = {c.upper() for c in codigos_cat if c}
    tag_code = str((tag_obj or {}).get("code") or "").strip().upper()
    tag_desc = str((tag_obj or {}).get("description") or "").strip()

    partes_texto_seg = f"{tag_desc} {additional_txt} {legal_txt}"
    low_txt = apt.normalizar_clave(partes_texto_seg)

    es_select = (
        "SEC" in codes_set
        or tag_code == "EXS"
        or apt._normalizar_segmento_entidad("Banco Santander", f"{tag_desc} {additional_txt}") == "Select"
        or bool(re.search(r"\b(?:clientes|exclusivo|paquete|tarjetas?)\s+(?:santander\s+)?select\b", low_txt))
    )
    es_sorpresa = (
        "SOR" in codes_set
        or tag_code in ("SOR", "SMX")
        or bool(re.search(r"\bsorpresa\s+santander\b|\bprograma\s+sorpresa\b|\bsuscriptos\s+al\s+programa\s+sorpresa\b", low_txt))
    )
    es_women = (
        "WOM" in codes_set
        or bool(re.search(r"\bsantander\s+women\b|\bexclusivo\s+(?:clientes\s+)?women\b|\btarjetas?\s+(?:santander\s+)?women\b", low_txt))
    )
    es_black = bool(re.search(r"\b(?:exclusivo|solo|unicamente)\b[^.]{0,60}\b(?:visa\s+signature|black|amex\s+black|mastercard\s+black)\b", low_txt))
    es_platinum = bool(re.search(r"\b(?:exclusivo|solo|unicamente)\b[^.]{0,60}\bplatinum\b", low_txt))

    segmentos: List[str] = []
    if es_select:
        segmentos.append("Select")
    if es_sorpresa:
        segmentos.append("Sorpresa")
    if es_women:
        segmentos.append("Women")
    if not segmentos:
        if es_black and es_platinum:
            segmentos.append("Black / Platinum")
        elif es_black:
            segmentos.append("Black")
        elif es_platinum:
            segmentos.append("Platinum")

    return " / ".join(segmentos) if segmentos else "Cartera General"


def _inferir_medio_pago_santander(
    item: dict,
    codigos_cat: Sequence[str],
    tag_obj: Optional[dict],
) -> Tuple[str, str]:
    codes_set = {c.upper() for c in codigos_cat if c}
    tag_code = str((tag_obj or {}).get("code") or "").strip().upper()
    ptype = item.get("paymentType") if isinstance(item.get("paymentType"), dict) else {}
    ptype_code = str(ptype.get("code") or "").strip().upper()
    ptype_desc = str(ptype.get("description") or "").strip()

    partes: List[str] = []
    if "EXV" in codes_set or tag_code == "EXV":
        partes.append("Tarjeta Santander Visa")
    elif "EXA" in codes_set or tag_code == "EXA":
        partes.append("Tarjeta Santander American Express")
    else:
        partes.append("Tarjetas Santander")

    if "MOD" in codes_set or tag_code == "PQR" or ptype_code == "M" or "modo" in ptype_desc.lower():
        partes.append("QR App Santander / MODO")
        rail = "QR MODO / App Santander"
    elif ptype_code == "A" or "app" in ptype_desc.lower():
        partes.append("App Santander / App adherida")
        rail = "App Santander / Tarjeta"
    else:
        rail = "Tarjeta Santander"

    return " · ".join(partes), rail


def _inferir_zona_geografica_santander(
    comercio: str,
    codigos_cat: Sequence[str],
    additional_txt: str,
    legal_txt: str,
) -> str:
    """Detecta localidad explícita compatible con `coincide_zona_jerarquica` o 'Todo el país'."""
    # Si el comercio mismo nombra una localidad (ej. "Antares Tandil", "La Fonte D'Oro Mar del Plata")
    for patron, etiqueta in _LOCALIDADES_EXPLICITAS_SANTANDER:
        if patron.search(comercio):
            return etiqueta

    # Si los legales/condiciones restringen explícitamente a una localidad concreta
    acotado = f"{additional_txt} {legal_txt[:500]}"
    low_ac = apt.normalizar_clave(acotado)
    if "todo el pais" in low_ac or "republica argentina" in low_ac:
        # Solo si no dice "válido en la ciudad de Mar del Plata" etc.
        m_en_loc = re.search(
            r"\b(?:valido|valida|exclusivo|exclusiva|unicamente|solo)\s+(?:en\s+)?(?:la\s+ciudad\s+de\s+|locales?\s+de\s+|sucursales?\s+de\s+)([^.,;]{3,40})",
            acotado,
            flags=re.IGNORECASE,
        )
        if m_en_loc:
            for patron, etiqueta in _LOCALIDADES_EXPLICITAS_SANTANDER:
                if patron.search(m_en_loc.group(1)):
                    return etiqueta
        return "Todo el país"

    for patron, etiqueta in _LOCALIDADES_EXPLICITAS_SANTANDER:
        if patron.search(acotado):
            return etiqueta

    return "Todo el país"


def parsear_publicacion_santander(
    brand_id: int,
    brand_name: str,
    item: dict,
    hoy_iso: str,
) -> Tuple[Optional[dict], str]:
    """
    Convierte una publicación de `/bff-benefits/brands/{brand_id}` en una promo canónica
    saneada, o devuelve `(None, motivo_descarte)`.
    """
    hoy_valido = apt.validar_fecha_iso_estricta(hoy_iso)
    if not hoy_valido:
        raise ValueError(f"hoy_iso inválido: {hoy_iso!r}")

    if not isinstance(item, dict):
        return None, "item_invalido"

    pub_id = item.get("id")
    if pub_id in (None, ""):
        return None, "sin_pub_id"

    comercio = apt.limpiar_comercio(str(brand_name or "").strip())
    if not comercio:
        brands_arr = item.get("brands") or []
        if brands_arr and isinstance(brands_arr[0], dict):
            comercio = apt.limpiar_comercio(str(brands_arr[0].get("name") or "").strip())
    if not comercio:
        return None, "sin_comercio"

    fecha_fin = _parsear_fecha_iso_santander(item.get("endDatePublication") or item.get("endDate"))
    if fecha_fin and fecha_fin < hoy_valido:
        return None, "vencida"

    cats = item.get("categories") or []
    codigos_cat = [
        str(c.get("code") or "").strip().upper()
        for c in cats
        if isinstance(c, dict) and c.get("code")
    ]
    additional_txt = _html_a_texto(item.get("additionalText"))
    legal_txt = _html_a_texto(item.get("legal"))

    if _es_promo_fuera_argentina_santander(item, codigos_cat, f"{additional_txt} {legal_txt}"):
        return None, "fuera_argentina"

    try:
        porcentaje = int(round(float(item.get("customerDiscount") or 0)))
    except (TypeError, ValueError):
        porcentaje = 0
    if porcentaje < 0 or porcentaje > 100:
        porcentaje = 0

    cuotas, cuotas_con_interes = _extraer_cuotas_sin_interes_santander(item)
    if porcentaje == 0 and cuotas == 0:
        if cuotas_con_interes:
            return None, "solo_cuotas_con_interes"
        return None, "sin_beneficio"

    texts = item.get("texts") if isinstance(item.get("texts"), dict) else {}
    texts_desc = str(texts.get("description") or "").strip()

    dias_semana = _extraer_dias_santander(item)
    tope, frecuencia_tope = _extraer_tope_y_frecuencia_santander(
        item,
        porcentaje=porcentaje,
        cuotas=cuotas,
        texts_desc=texts_desc,
        legal_txt=legal_txt,
    )

    tag_obj = item.get("tag") if isinstance(item.get("tag"), dict) else None
    segmento = _inferir_segmento_santander(codigos_cat, tag_obj, additional_txt, legal_txt)
    rubro = _inferir_rubro_santander(comercio, codigos_cat)
    medio_pago, rail_pago = _inferir_medio_pago_santander(item, codigos_cat, tag_obj)
    zona_geografica = _inferir_zona_geografica_santander(comercio, codigos_cat, additional_txt, legal_txt)

    partes_vig: List[str] = []
    if porcentaje > 0 and cuotas > 0:
        partes_vig.append(f"{porcentaje}% de ahorro y hasta {cuotas} cuotas sin interés")
    elif porcentaje > 0:
        partes_vig.append(f"{porcentaje}% de ahorro")
    elif cuotas > 0:
        partes_vig.append(f"Hasta {cuotas} cuotas sin interés")
    if segmento != "Cartera General":
        partes_vig.append(segmento)
    if tope > 0:
        partes_vig.append(f"Tope ${tope:,}".replace(",", ".") + f" ({frecuencia_tope.lower()})")
    elif frecuencia_tope == "Sin tope":
        partes_vig.append("Sin tope")
    if fecha_fin:
        partes_vig.append(f"Hasta {fecha_fin}")
    vigencia_detalle = " · ".join(partes_vig)[:260]

    solo_cuotas = porcentaje == 0 and cuotas > 0
    if (tope > 0 or frecuencia_tope == "Sin tope" or solo_cuotas) and fecha_fin:
        estado_auditoria = "Verificada"
    elif tope > 0 or frecuencia_tope == "Sin tope" or solo_cuotas or fecha_fin:
        estado_auditoria = "Verificada_parcial"
    else:
        estado_auditoria = "Pendiente_verificacion"

    clave_externa = f"santander:{int(brand_id)}:{int(pub_id)}"
    url_fuente = f"{SANTANDER_PORTAL_URL}#/brand/{int(brand_id)}"

    promo_raw = {
        "entidad": "Banco Santander",
        "tipo_entidad": apt.inferir_tipo_entidad("Banco Santander"),
        "segmento": segmento,
        "rubro": rubro,
        "comercio": comercio,
        "dias_semana": dias_semana,
        "porcentaje": porcentaje,
        "tope_reintegro": tope,
        "frecuencia_tope": frecuencia_tope,
        "medio_pago": medio_pago,
        "cuotas_sin_interes": cuotas,
        "vigencia_detalle": vigencia_detalle,
        "fuente": "API Santander Beneficios",
        "zona_geografica": zona_geografica,
        "canal_valido": "Presencial y tienda online oficial",
        "rail_pago": rail_pago,
        "url_fuente": url_fuente,
        "fecha_fin": fecha_fin,
        "estado_auditoria": estado_auditoria,
        "clave_externa": clave_externa,
        "en_revision": 0,
        "_tiene_cat_modo": "MOD" in codigos_cat,
    }

    saneada, _ = apt.sanear_promo_antes_de_turso(promo_raw)
    saneada["_tiene_cat_modo"] = promo_raw["_tiene_cat_modo"]
    pct_ok, _, _ = apt.validar_porcentaje_vs_vigencia_detalle(saneada)
    es_tope_anom, _ = apt.es_tope_anomalo(saneada.get("tope_reintegro", 0))
    if (not pct_ok) or es_tope_anom or saneada.get("rubro") not in apt.RUBROS_VALIDOS:
        return None, "descartada_guardrail"

    return saneada, ""


def recolectar_marcas_santander(
    session: requests.Session,
    base_url: str,
    scope: str = DEFAULT_SCOPE,
    page_limit: int = DEFAULT_PAGE_LIMIT,
    max_brands: int = 0,
    delay_ms: int = DEFAULT_DELAY_MS,
    fail_fast_errors: int = DEFAULT_FAIL_FAST_ERRORS,
) -> Tuple[List[dict], int, int]:
    """
    Lista marcas únicas desde `/bff-benefits/brands` según `scope`:
      - `core`: consulta `CORE_CATEGORIES_SANTANDER` + `CORE_EXCLUSIVES_SANTANDER`
        (excluyendo `VAR` y boutiques de `IND` fuera de `DES`/`SEC`).
      - `all`: pagina el catálogo completo `/brands`.
    Aplica fail-fast si fallan `fail_fast_errors` consultas consecutivas sin ningún éxito
    (o si termina con 0 marcas y errores de listado), evitando timeouts largos ante tarpit.
    Devuelve `(marcas_unicas, total_reportado_ref, errores_listado)`.
    """
    base = base_url.rstrip("/")
    lim = max(1, int(page_limit))
    umbral_ff = max(1, int(fail_fast_errors))
    marcas: List[dict] = []
    vistas_brand: set[int] = set()
    total_reportado = 0
    errores_listado = 0
    errores_consecutivos = 0
    exitos_listado = 0
    ultimo_error = ""

    def _paginar_consulta(extra_params: Dict[str, Any]) -> None:
        nonlocal total_reportado, errores_listado, errores_consecutivos, exitos_listado, ultimo_error
        page = 1
        while True:
            if delay_ms > 0 and (page > 1 or marcas):
                time.sleep(delay_ms / 1000.0)
            params = {"limit": lim, "page": page, **extra_params}
            data, err = _get_json_con_retry(session, f"{base}/brands", params=params)
            if err or not isinstance(data, dict):
                errores_listado += 1
                errores_consecutivos += 1
                ultimo_error = err or "respuesta_invalida"
                if exitos_listado == 0 and errores_consecutivos >= umbral_ff:
                    raise SantanderFailFastError(
                        f"Fail-fast en listado /brands: {errores_consecutivos} errores consecutivos "
                        f"sin ningún éxito (último: {ultimo_error})"
                    )
                break
            errores_consecutivos = 0
            exitos_listado += 1
            tot_q = int(data.get("totalItems") or 0)
            if not extra_params and page == 1:
                total_reportado = tot_q
            batch = data.get("items") or []
            if not batch:
                break
            for b in batch:
                bid = b.get("id")
                if bid is None:
                    continue
                bid_int = int(bid)
                if bid_int not in vistas_brand:
                    vistas_brand.add(bid_int)
                    marcas.append(b)
            if max_brands > 0 and len(marcas) >= max_brands:
                break
            if len(batch) < lim or (tot_q > 0 and page * lim >= tot_q):
                break
            page += 1

    scope_norm = str(scope or DEFAULT_SCOPE).strip().lower()
    if scope_norm == "all":
        _paginar_consulta({})
    elif scope_norm == "core":
        for cat_code in CORE_CATEGORIES_SANTANDER:
            _paginar_consulta({"categories": cat_code})
            if max_brands > 0 and len(marcas) >= max_brands:
                break
        if not (max_brands > 0 and len(marcas) >= max_brands):
            for exc_code in CORE_EXCLUSIVES_SANTANDER:
                _paginar_consulta({"exclusive": exc_code})
                if max_brands > 0 and len(marcas) >= max_brands:
                    break
        total_reportado = len(marcas)
    else:
        raise ValueError(f"scope inválido: {scope!r} (esperado 'core' o 'all')")

    if not marcas and errores_listado > 0:
        raise SantanderFailFastError(
            f"Fail-fast en listado /brands: 0 marcas obtenidas tras {errores_listado} error(es) "
            f"(último: {ultimo_error or 'desconocido'})"
        )

    if max_brands > 0:
        marcas = marcas[:max_brands]
    return marcas, total_reportado, errores_listado


def es_corrida_completa_para_desactivar(
    stats: Dict[str, Any],
    max_errores_abs: int = 10,
    max_errores_pct: float = 5.0,
) -> Tuple[bool, str]:
    """
    Guardrail de seguridad: impide desactivar filas `santander:*` existentes si la corrida
    sufrió errores HTTP/timeout parciales (>5% o >10 marcas) o errores de listado.
    """
    err_list = int(stats.get("errores_listado") or 0)
    if err_list > 0:
        return False, f"errores_listado={err_list}"
    consultadas = int(stats.get("marcas_consultadas") or 0)
    validas = int(stats.get("validas") or 0)
    if consultadas <= 0 or validas <= 0:
        return False, f"corrida_vacia(consultadas={consultadas},validas={validas})"
    errores = int(stats.get("marcas_error") or 0)
    pct_err = (errores / consultadas) * 100.0
    if errores > int(max_errores_abs) or pct_err > float(max_errores_pct):
        return False, f"errores_marcas={errores}/{consultadas} ({pct_err:.1f}%)"
    return True, "ok"


def planificar_desactivacion_faltantes(
    candidatas: Sequence[dict],
    existing_rows: Sequence[dict],
    stats: Dict[str, Any],
) -> Tuple[List[int], str]:
    """
    Devuelve `(ids_a_desactivar, motivo)` aplicando el guardrail de seguridad:
    - Si `es_corrida_completa_para_desactivar(stats)` es False, devuelve `([], motivo_bloqueo)`
      y NO desactiva ninguna fila `santander:*`.
    - Nunca incluye filas con `en_revision = 1` ni filas de otras fuentes (`playdigital:*`, `payway:*`).
    """
    seguro, motivo = es_corrida_completa_para_desactivar(stats)
    if not seguro:
        return [], f"bloqueado_por_guardrail:{motivo}"

    claves_presentes = {str(p.get("clave_externa") or "").strip().lower() for p in candidatas if p.get("clave_externa")}
    ids_baja: List[int] = []
    for row in existing_rows:
        if int(row.get("activa") or 0) != 1:
            continue
        if int(row.get("en_revision") or 0) == 1:
            continue
        ce = str(row.get("clave_externa") or "").strip().lower()
        if not ce.startswith("santander:"):
            continue
        if ce not in claves_presentes:
            ids_baja.append(int(row["id"]))
    return ids_baja, "ok"


def recolectar_santander_en_vivo(
    base_url: str = SANTANDER_BFF_BASE_URL,
    hoy_iso: str = "",
    page_limit: int = DEFAULT_PAGE_LIMIT,
    max_workers: int = DEFAULT_WORKERS,
    max_brands: int = 0,
    delay_ms: int = DEFAULT_DELAY_MS,
    scope: str = DEFAULT_SCOPE,
    fail_fast_errors: int = DEFAULT_FAIL_FAST_ERRORS,
) -> Tuple[List[dict], Dict[str, Any]]:
    """
    Lista marcas según `scope` (`core` por defecto o `all`) y consulta `/bff-benefits/brands/{id}`
    en paralelo con concurrencia conservadora, retries acotados y fail-fast ante bloqueo total.
    """
    hoy_valido = apt.validar_fecha_iso_estricta(hoy_iso) or datetime.now(apt.TZ_AR).strftime("%Y-%m-%d")
    base = base_url.rstrip("/")
    umbral_ff = max(1, int(fail_fast_errors))
    t0 = time.perf_counter()

    session = crear_session_santander()
    try:
        print(
            f"[INFO] Listando marcas Santander (scope={scope}, base={base})...",
            flush=True,
        )
        marcas, total_reportado, errores_listado = recolectar_marcas_santander(
            session=session,
            base_url=base,
            scope=scope,
            page_limit=page_limit,
            max_brands=max_brands,
            delay_ms=delay_ms,
            fail_fast_errors=umbral_ff,
        )
    except Exception:
        session.close()
        raise

    print(
        f"[INFO] Consultando detalle de {len(marcas)} marcas "
        f"(workers={max_workers}, delay_ms={delay_ms}, fail_fast={umbral_ff})...",
        flush=True,
    )

    stats: Dict[str, Any] = {
        "scope": str(scope or DEFAULT_SCOPE).strip().lower(),
        "marcas_total_reportado": total_reportado,
        "marcas_consultadas": len(marcas),
        "marcas_ok": 0,
        "marcas_error": 0,
        "errores_listado": errores_listado,
        "publicaciones_crudas": 0,
        "validas": 0,
        "descartes_por_motivo": Counter(),
        "con_categoria_modo": 0,
        "duracion_segundos": 0.0,
    }

    thread_local = threading.local()
    sesiones_creadas: List[requests.Session] = []
    sesiones_lock = threading.Lock()
    state_lock = threading.Lock()
    cancel_event = threading.Event()
    worker_state = {"ok": 0, "consec_err": 0, "fail_fast_msg": ""}

    def _get_worker_session() -> requests.Session:
        sess = getattr(thread_local, "session", None)
        if sess is None:
            sess = crear_session_santander()
            thread_local.session = sess
            with sesiones_lock:
                sesiones_creadas.append(sess)
        return sess

    def _fetch_brand(b: dict) -> Tuple[int, str, Optional[List[dict]], Optional[str]]:
        bid = int(b["id"])
        bname = str(b.get("name") or "").strip()
        if cancel_event.is_set():
            return bid, bname, None, "cancelado_fail_fast"
        if delay_ms > 0:
            time.sleep(delay_ms / 1000.0)
        if cancel_event.is_set():
            return bid, bname, None, "cancelado_fail_fast"
        s_local = _get_worker_session()
        d, err = _get_json_con_retry(s_local, f"{base}/brands/{bid}")
        if err or not isinstance(d, dict):
            err_final = err or "sin_datos"
            with state_lock:
                worker_state["consec_err"] += 1
                if worker_state["ok"] == 0 and worker_state["consec_err"] >= umbral_ff:
                    if not worker_state["fail_fast_msg"]:
                        worker_state["fail_fast_msg"] = (
                            f"Fail-fast en /brands/{{id}}: {worker_state['consec_err']} errores consecutivos "
                            f"sin ningún éxito (último: {err_final})"
                        )
                    cancel_event.set()
            return bid, bname, None, err_final
        with state_lock:
            worker_state["ok"] += 1
            worker_state["consec_err"] = 0
        return bid, bname, d.get("items") or [], None

    candidatas: List[dict] = []
    vistas_clave: set[str] = set()

    try:
        with ThreadPoolExecutor(max_workers=max(1, int(max_workers))) as ex:
            futs = [ex.submit(_fetch_brand, b) for b in marcas]
            for fut in as_completed(futs):
                bid, bname, items, err = fut.result()
                if err == "cancelado_fail_fast":
                    continue
                if err is not None or items is None:
                    stats["marcas_error"] += 1
                    stats["descartes_por_motivo"][f"brand_{err or 'error'}"] += 1
                    if cancel_event.is_set():
                        for pending in futs:
                            pending.cancel()
                        break
                    continue
                stats["marcas_ok"] += 1
                for it in items:
                    stats["publicaciones_crudas"] += 1
                    promo, motivo = parsear_publicacion_santander(bid, bname, it, hoy_iso=hoy_valido)
                    if not promo:
                        stats["descartes_por_motivo"][motivo] += 1
                        continue
                    ce = promo["clave_externa"]
                    if ce in vistas_clave:
                        stats["descartes_por_motivo"]["duplicada_clave"] += 1
                        continue
                    vistas_clave.add(ce)
                    if promo.get("_tiene_cat_modo"):
                        stats["con_categoria_modo"] += 1
                    candidatas.append(promo)
    finally:
        session.close()
        for s_w in sesiones_creadas:
            s_w.close()

    if worker_state["fail_fast_msg"]:
        raise SantanderFailFastError(worker_state["fail_fast_msg"])

    candidatas.sort(key=lambda x: (x["comercio"].lower(), x["clave_externa"]))
    stats["validas"] = len(candidatas)
    stats["descartes_por_motivo"] = dict(stats["descartes_por_motivo"])
    stats["duracion_segundos"] = round(time.perf_counter() - t0, 2)
    return candidatas, stats


def resolver_vigencia_detalle_update(
    vig_existente: Any,
    vig_nueva: Any,
    fecha_fin_nueva: Any,
) -> Tuple[str, bool]:
    ex = str(vig_existente or "").strip()
    nu = str(vig_nueva or "").strip()
    ff = apt.validar_fecha_iso_estricta(fecha_fin_nueva)
    if not ex:
        return nu, bool(nu)
    if ff:
        m = _RE_HASTA_ISO.search(ex)
        if m and m.group(2) != ff:
            actualizada = _RE_HASTA_ISO.sub(rf"\g<1>{ff}", ex, count=1)
            return actualizada, actualizada != ex
    return ex, False


def _firma_dedup_externa(row: dict) -> Tuple[str, str, int, int, str]:
    seg = _norm(str(row.get("segmento") or "Cartera General"))
    if seg in ("", "general"):
        seg = "carterageneral"
    return (
        _norm(str(row.get("comercio") or "")),
        seg,
        int(round(float(row.get("porcentaje") or 0))),
        int(round(float(row.get("cuotas_sin_interes") or 0))),
        _norm(str(row.get("dias_semana") or "")),
    )


def detectar_colisiones_modo(
    candidatas_santander: Sequence[dict],
    activas_modo: Sequence[dict],
) -> List[Dict[str, Any]]:
    """Detecta candidatas Santander etiquetadas con `MOD` que coinciden en firma con activas de entidad `MODO`."""
    firmas_modo = {
        (
            _norm(str(r.get("comercio") or "")),
            int(round(float(r.get("porcentaje") or 0))),
            _norm(str(r.get("dias_semana") or "")),
        ): int(r.get("id") or 0)
        for r in activas_modo
    }
    colisiones: List[Dict[str, Any]] = []
    for p in candidatas_santander:
        if not p.get("_tiene_cat_modo"):
            continue
        firma = (
            _norm(p["comercio"]),
            int(p["porcentaje"]),
            _norm(p["dias_semana"]),
        )
        if p["porcentaje"] > 0 and firma in firmas_modo:
            colisiones.append(
                {
                    "candidata": p["clave_externa"],
                    "comercio": p["comercio"],
                    "porcentaje": p["porcentaje"],
                    "dias_semana": p["dias_semana"],
                    "modo_id": firmas_modo[firma],
                }
            )
    return colisiones


def planificar_sync(
    candidatas: Sequence[dict],
    existing_rows: Sequence[dict],
) -> Tuple[List[dict], List[Tuple[int, dict]], List[Tuple[str, str]], List[Dict[str, Any]]]:
    """
    Clasifica candidatas de Banco Santander en:
      (to_insert, to_update, protected_en_rev, dedup_externas)

    - Match exacto por `clave_externa` (`santander:...`) -> UPDATE (salvo `en_revision = 1`).
    - Si existe una fila ACTIVA proveniente de `playdigital:banco santander:*` o `payway:*`
      con misma firma `(comercio_norm, segmento_norm, porcentaje, cuotas_sin_interes, dias_norm)`,
      se omite en `dedup_externas` para evitar duplicar las filas activas de esas fuentes.
    """
    by_clave: Dict[str, dict] = {}
    activas_otras_fuentes: Dict[Tuple[str, str, int, int, str], dict] = {}
    by_fallback_santander: Dict[Tuple[str, str, int, int, str], dict] = {}

    for row in existing_rows:
        ce = str(row.get("clave_externa") or "").strip()
        ce_low = ce.lower()
        if ce:
            by_clave[ce] = row
        firma = _firma_dedup_externa(row)
        es_otra_activa = (
            int(row.get("activa") or 0) == 1
            and (ce_low.startswith("playdigital:banco santander:") or ce_low.startswith("payway:"))
        )
        if es_otra_activa:
            activas_otras_fuentes.setdefault(firma, row)
        elif ce_low.startswith("santander:"):
            by_fallback_santander.setdefault(firma, row)

    to_insert: List[dict] = []
    to_update: List[Tuple[int, dict]] = []
    protected: List[Tuple[str, str]] = []
    dedup_externas: List[Dict[str, Any]] = []
    ids_planificados: set[int] = set()

    for item in candidatas:
        clave = item["clave_externa"]
        match = by_clave.get(clave) if clave else None
        if match:
            if int(match.get("en_revision") or 0) == 1:
                protected.append((item["comercio"], item["segmento"]))
                continue
            pid = int(match["id"])
            if pid not in ids_planificados:
                ids_planificados.add(pid)
                item_ctx = dict(item)
                if "vigencia_detalle" in match:
                    item_ctx["_vigencia_existente"] = match.get("vigencia_detalle") or ""
                to_update.append((pid, item_ctx))
            continue

        firma = _firma_dedup_externa(item)
        dup_ext = activas_otras_fuentes.get(firma)
        if dup_ext:
            dedup_externas.append(
                {
                    "candidata": clave,
                    "comercio": item["comercio"],
                    "existente_id": int(dup_ext["id"]),
                    "existente_clave": dup_ext.get("clave_externa") or "",
                }
            )
            continue

        fb_match = by_fallback_santander.get(firma)
        if fb_match:
            if int(fb_match.get("en_revision") or 0) == 1:
                protected.append((item["comercio"], item["segmento"]))
                continue
            pid = int(fb_match["id"])
            if pid not in ids_planificados:
                ids_planificados.add(pid)
                item_ctx = dict(item)
                if "vigencia_detalle" in fb_match:
                    item_ctx["_vigencia_existente"] = fb_match.get("vigencia_detalle") or ""
                to_update.append((pid, item_ctx))
            continue

        to_insert.append(item)

    return to_insert, to_update, protected, dedup_externas


def construir_sentencias_turso(
    to_insert: Sequence[dict],
    to_update: Sequence[Tuple[int, dict]],
    now_str: str,
) -> List[dict]:
    """Construye INSERT y UPDATE parametrizados con guardas en_revision=0 y protección de curados."""
    stmts: List[dict] = []

    for item in to_insert:
        stmts.append(
            {
                "sql": """
                    INSERT INTO promociones (
                        entidad, tipo_entidad, segmento, rubro, comercio,
                        dias_semana, porcentaje, tope_reintegro, frecuencia_tope,
                        medio_pago, cuotas_sin_interes, vigencia_detalle,
                        fuente, activa, ultima_actualizacion, zona_geografica,
                        canal_valido, rail_pago, url_fuente, fecha_fin,
                        estado_auditoria, en_revision, clave_externa
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?, ?, ?, ?, 0, ?)
                """,
                "args": [
                    apt._turso_encode_arg(v)
                    for v in (
                        item["entidad"],
                        item["tipo_entidad"],
                        item["segmento"],
                        item["rubro"],
                        item["comercio"],
                        item["dias_semana"],
                        item["porcentaje"],
                        item["tope_reintegro"],
                        item["frecuencia_tope"],
                        item["medio_pago"],
                        item["cuotas_sin_interes"],
                        item["vigencia_detalle"],
                        item["fuente"],
                        now_str,
                        item.get("zona_geografica") or "Todo el país",
                        item["canal_valido"],
                        item["rail_pago"],
                        item["url_fuente"],
                        item["fecha_fin"],
                        item["estado_auditoria"],
                        item["clave_externa"],
                    )
                ],
            }
        )

    for pid, item in to_update:
        fecha_fin_iso = apt.validar_fecha_iso_estricta(item.get("fecha_fin")) or ""
        tiene_ctx = "_vigencia_existente" in item
        vig_ex = str(item.get("_vigencia_existente") or "").strip() if tiene_ctx else ""
        vig_res, vig_cambia = (
            resolver_vigencia_detalle_update(vig_ex, item["vigencia_detalle"], fecha_fin_iso)
            if tiene_ctx
            else (item["vigencia_detalle"], False)
        )
        zona_nueva = item.get("zona_geografica") or "Todo el país"
        stmts.append(
            {
                "sql": """
                    UPDATE promociones
                    SET tipo_entidad = ?,
                        segmento = CASE
                            WHEN LOWER(TRIM(COALESCE(segmento, ''))) IN ('', 'general', 'cartera general')
                            THEN ?
                            ELSE segmento
                        END,
                        rubro = COALESCE(NULLIF(rubro, ''), ?),
                        porcentaje = ?,
                        cuotas_sin_interes = ?,
                        tope_reintegro = CASE
                            WHEN COALESCE(tope_reintegro, 0) > 0 THEN tope_reintegro
                            ELSE ?
                        END,
                        frecuencia_tope = CASE
                            WHEN TRIM(COALESCE(frecuencia_tope, '')) NOT IN ('', 'Consultar', 'Consultar en app')
                            THEN frecuencia_tope
                            ELSE ?
                        END,
                        dias_semana = CASE
                            WHEN TRIM(COALESCE(dias_semana, '')) IN ('', 'Consultar')
                            THEN COALESCE(NULLIF(?, ''), dias_semana)
                            ELSE dias_semana
                        END,
                        vigencia_detalle = CASE
                            WHEN TRIM(COALESCE(vigencia_detalle, '')) = '' THEN ?
                            WHEN ? = 1 AND TRIM(COALESCE(vigencia_detalle, '')) = ? THEN ?
                            WHEN ? != '' AND COALESCE(fecha_fin, '') != '' AND fecha_fin != ?
                                 AND instr(vigencia_detalle, 'Hasta ' || fecha_fin) > 0
                            THEN replace(vigencia_detalle, 'Hasta ' || fecha_fin, 'Hasta ' || ?)
                            ELSE vigencia_detalle
                        END,
                        fecha_fin = COALESCE(NULLIF(?, ''), fecha_fin),
                        zona_geografica = CASE
                            WHEN LOWER(TRIM(COALESCE(zona_geografica, ''))) IN ('', 'todo el país', 'todo el pais')
                                 AND TRIM(COALESCE(?, '')) != ''
                            THEN ?
                            ELSE zona_geografica
                        END,
                        url_fuente = COALESCE(NULLIF(url_fuente, ''), ?),
                        estado_auditoria = CASE
                            WHEN COALESCE(estado_auditoria, '') IN ('', 'Pendiente_verificacion', 'Vencida')
                            THEN ?
                            ELSE estado_auditoria
                        END,
                        ultima_actualizacion = ?,
                        activa = 1,
                        clave_externa = COALESCE(NULLIF(clave_externa, ''), ?)
                    WHERE id = ? AND COALESCE(en_revision, 0) = 0
                """,
                "args": [
                    apt._turso_encode_arg(v)
                    for v in (
                        item["tipo_entidad"],
                        item["segmento"],
                        item["rubro"],
                        item["porcentaje"],
                        item["cuotas_sin_interes"],
                        item["tope_reintegro"],
                        item["frecuencia_tope"],
                        item["dias_semana"],
                        item["vigencia_detalle"],
                        1 if vig_cambia else 0,
                        vig_ex,
                        vig_res,
                        fecha_fin_iso,
                        fecha_fin_iso,
                        fecha_fin_iso,
                        item["fecha_fin"],
                        zona_nueva,
                        zona_nueva,
                        item["url_fuente"],
                        item["estado_auditoria"],
                        now_str,
                        item["clave_externa"],
                        pid,
                    )
                ],
            }
        )

    return stmts


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Conector oficial de Banco Santander (/bff-benefits/) hacia Turso (dry-run por defecto)."
    )
    parser.add_argument("--base-url", default=SANTANDER_BFF_BASE_URL, help="URL base BFF Santander.")
    parser.add_argument("--env-file", default="", help="Ruta opcional a .env.")
    parser.add_argument("--hoy", default="", help="Fecha de referencia YYYY-MM-DD (default: hoy ART).")
    parser.add_argument(
        "--scope",
        choices=("core", "all"),
        default=DEFAULT_SCOPE,
        help="Alcance del catálogo: 'core' (rubros principales + DES + Select, default) o 'all' (todas las marcas).",
    )
    parser.add_argument("--workers", type=int, default=DEFAULT_WORKERS, help="Concurrencia paralela de /brands/{id}.")
    parser.add_argument("--delay-ms", type=int, default=DEFAULT_DELAY_MS, help="Pausa amable (ms) por marca para evitar rate-limit Akamai.")
    parser.add_argument(
        "--fail-fast-errors",
        type=int,
        default=DEFAULT_FAIL_FAST_ERRORS,
        help="Errores consecutivos sin ningún éxito tras los cuales aborta temprano (default: 5).",
    )
    parser.add_argument("--max-brands", type=int, default=0, help="Límite opcional de marcas para pruebas acotadas (0=todas).")
    parser.add_argument("--apply", action="store_true", help="Ejecuta INSERT/UPDATE en Turso (por defecto dry-run).")
    parser.add_argument("--sample", type=int, default=20, help="Cantidad de filas a mostrar en dry-run.")
    return parser.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)
    hoy_iso = args.hoy.strip() or datetime.now(apt.TZ_AR).strftime("%Y-%m-%d")
    if not apt.validar_fecha_iso_estricta(hoy_iso):
        raise ValueError(f"--hoy inválido: {hoy_iso!r}")

    try:
        candidatas, stats = recolectar_santander_en_vivo(
            base_url=args.base_url,
            hoy_iso=hoy_iso,
            max_workers=max(1, int(args.workers)),
            max_brands=max(0, int(args.max_brands)),
            delay_ms=max(0, int(args.delay_ms)),
            scope=args.scope,
            fail_fast_errors=max(1, int(args.fail_fast_errors)),
        )
    except SantanderFailFastError as exc:
        print(f"[ERROR][FAIL-FAST] {exc}", file=sys.stderr, flush=True)
        return 1

    env_path = Path(args.env_file).expanduser() if args.env_file.strip() else None
    raw_url, token = _obtener_credenciales_turso(env_path=env_path)
    turso_disponible = bool(raw_url and token)

    if args.apply and not turso_disponible:
        raise RuntimeError("Faltan TURSO_DATABASE_URL / TURSO_AUTH_TOKEN para ejecutar --apply.")

    existing_san: List[dict] = []
    activas_modo: List[dict] = []
    if turso_disponible:
        res = _turso_exec(
            [
                {
                    "sql": """
                        SELECT id, comercio, segmento, porcentaje, cuotas_sin_interes,
                               dias_semana, clave_externa, activa, COALESCE(en_revision, 0) AS en_revision,
                               vigencia_detalle, fecha_fin, estado_auditoria
                        FROM promociones
                        WHERE LOWER(TRIM(entidad)) = 'banco santander'
                    """,
                    "args": [],
                },
                {
                    "sql": """
                        SELECT id, comercio, porcentaje, dias_semana, clave_externa
                        FROM promociones
                        WHERE LOWER(TRIM(entidad)) = 'modo'
                          AND COALESCE(activa, 0) = 1
                    """,
                    "args": [],
                },
            ],
            env_path=env_path,
        )
        existing_san = res[0]["rows"] if len(res) > 0 else []
        activas_modo = res[1]["rows"] if len(res) > 1 else []

    to_insert, to_update, protected, dedup_ext = planificar_sync(candidatas, existing_san)
    colisiones_modo = detectar_colisiones_modo(candidatas, activas_modo)
    corrida_segura, motivo_guardrail = es_corrida_completa_para_desactivar(stats)

    dist_rubro = Counter(p["rubro"] for p in candidatas)
    dist_seg = Counter(p["segmento"] for p in candidatas)

    print(f"Fuente: {args.base_url} (scope={stats['scope']}, duración: {stats['duracion_segundos']}s)", flush=True)
    print(f"Modo: {'APPLY' if args.apply else 'DRY-RUN'} (fecha ref: {hoy_iso})", flush=True)
    print(
        f"Marcas: total_scope={stats['marcas_total_reportado']} | consultadas={stats['marcas_consultadas']} | "
        f"ok={stats['marcas_ok']} | error={stats['marcas_error']} | err_listado={stats['errores_listado']}",
        flush=True,
    )
    if not corrida_segura:
        print(
            f"[WARN][GUARDRAIL] Corrida parcial ({motivo_guardrail}): "
            "NO se desactivan filas santander:* existentes (solo upsert seguro de las obtenidas).",
            flush=True,
        )
    print(
        f"Publicaciones: crudas={stats['publicaciones_crudas']} -> validas={stats['validas']} | "
        f"descartes={stats['descartes_por_motivo']}",
        flush=True,
    )
    print(
        f"Etiqueta MOD en candidatas={stats['con_categoria_modo']} | "
        f"colisiones firma vs entidad MODO (activas={len(activas_modo)})={len(colisiones_modo)}",
        flush=True,
    )
    if turso_disponible:
        activas_san = sum(1 for r in existing_san if int(r.get("activa") or 0) == 1)
        print(
            f"Turso Santander existentes={len(existing_san)} (activas={activas_san}) -> "
            f"INSERT={len(to_insert)} | UPDATE={len(to_update)} | "
            f"DEDUP_EXTERNAS={len(dedup_ext)} | PROTEGIDAS(en_rev=1)={len(protected)}",
            flush=True,
        )
    print(f"Distribución por segmento: {dict(dist_seg.most_common())}", flush=True)
    print(f"Distribución por rubro: {dict(dist_rubro.most_common())}", flush=True)

    if not args.apply:
        acciones = {it["clave_externa"]: "INSERT" for it in to_insert}
        for pid, it in to_update:
            acciones[it["clave_externa"]] = f"UPDATE #{pid}"
        for d in dedup_ext:
            acciones[d["candidata"]] = f"DEDUP #{d['existente_id']}"
        n_sample = max(0, int(args.sample))
        if n_sample and candidatas:
            print(f"\nMuestra ({min(n_sample, len(candidatas))} de {len(candidatas)}):", flush=True)
            for it in candidatas[:n_sample]:
                acc = acciones.get(it["clave_externa"], "SKIP")
                print(
                    f"  - {it['comercio']} | {it['rubro']} | {it['segmento']} | "
                    f"{it['porcentaje']}% | {it['cuotas_sin_interes']}c | "
                    f"tope={it['tope_reintegro']} ({it['frecuencia_tope']}) | "
                    f"{it['dias_semana']} | fin={it['fecha_fin'] or '-'} | "
                    f"zona={it['zona_geografica']} | {it['clave_externa']} | {acc}",
                    flush=True,
                )
        return 0

    now_str = datetime.now(apt.TZ_AR).strftime("%d/%m/%Y %H:%M")
    stmts = construir_sentencias_turso(to_insert, to_update, now_str=now_str)
    chunk_size = 40
    for i in range(0, len(stmts), chunk_size):
        _turso_exec(stmts[i : i + chunk_size], env_path=env_path)
    print(f"Aplicado en Turso: {len(to_insert)} INSERT, {len(to_update)} UPDATE.", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
