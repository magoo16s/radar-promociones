#!/usr/bin/env python3
"""
Conector oficial de beneficios de Brubank (`https://www.brubank.com/beneficios`
+ artículos legales en `https://help.brubank.com/es/articles/...`) hacia Turso.

Modo seguro:
  - Dry-run por defecto (NO escribe en Turso sin `--apply`).
  - Nunca ejecuta DELETE ni desactiva verificación TLS.
  - En UPDATE protege filas con `en_revision = 1` y campos curados manualmente
    (`tope_reintegro`, `frecuencia_tope`, `dias_semana`, `vigencia_detalle`),
    actualizando solo el sufijo `Hasta YYYY-MM-DD` cuando cambia `fecha_fin`.
  - Nunca inventa topes ni vigencias si no figuran en la card o en los legales.

Uso:
  - Dry-run:
      .venv/bin/python scripts/sync_brubank_turso.py
  - Aplicar en Turso:
      .venv/bin/python scripts/sync_brubank_turso.py --apply
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import requests
from bs4 import BeautifulSoup

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import actualizar_promos_turso as apt  # noqa: E402

BRUBANK_BENEFICIOS_URL = "https://www.brubank.com/beneficios"
HTTP_TIMEOUT_SECONDS = 15.0
MAX_WORKERS_LEGALES = 8

_MESES_ES = {
    "enero": 1,
    "febrero": 2,
    "marzo": 3,
    "abril": 4,
    "mayo": 5,
    "junio": 6,
    "julio": 7,
    "agosto": 8,
    "septiembre": 9,
    "setiembre": 9,
    "octubre": 10,
    "noviembre": 11,
    "diciembre": 12,
}

_ORDEN_DIAS = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"]
_DIAS_IDX = {
    "lunes": 0,
    "martes": 1,
    "miercoles": 2,
    "jueves": 3,
    "viernes": 4,
    "sabado": 5,
    "sabados": 5,
    "domingo": 6,
    "domingos": 6,
}

_RE_CARD_CLASS = re.compile(
    r"special-card-carousel|card-promo-wrapper|promos-uruguay|decathlon|se-parte"
)
_RE_ARTICLE_ID = re.compile(r"/articles/(\d+)(?:-[^/?#]*)?", flags=re.IGNORECASE)
_RE_HASTA_ISO = re.compile(r"(\bHasta\s+)(\d{4}-\d{2}-\d{2})\b", flags=re.IGNORECASE)

_RE_FECHA_FIN_ES = re.compile(
    r"(?:hasta\s+el|al|a\s+el|y\s+el)\s+(\d{1,2})\s+de\s+([a-záéíóú]+)(?:\s+(?:de|del))?\s+(\d{4})",
    flags=re.IGNORECASE,
)
_RE_FECHA_FIN_NUM = re.compile(
    r"(?:hasta\s+el|al)\s+(\d{1,2})/(\d{1,2})/(\d{4})",
    flags=re.IGNORECASE,
)
_RE_TOPE_LEGAL = re.compile(
    r"tope(?:\s+m[aá]ximo)?(?:\s+de\s+(?:reintegro|devoluci[oó]n|descuento))?"
    r"[^$.\n]{0,60}?\$\s*([\d.]+)",
    flags=re.IGNORECASE,
)

# Alias de comercios frecuentes en Brubank que ayudan a asignar rubro canónico preciso
_RUBRO_EXTRA_BRUBANK: Dict[str, str] = {
    "nike": "Deportes y Calzado",
    "decathlon": "Deportes y Calzado",
    "grupo sporting": "Deportes y Calzado",
    "dexter": "Deportes y Calzado",
    "moov": "Deportes y Calzado",
    "stock center": "Deportes y Calzado",
    "aerolineas arg": "Turismo",
    "aerolineas argentinas": "Turismo",
    "despegar": "Turismo",
    "jetsmart": "Turismo",
    "atrapalo": "Turismo",
    "los silos hotel": "Turismo",
    "hotel los silos": "Turismo",
    "melincue resort": "Turismo",
    "axion energy": "Combustibles",
    "cabify": "Transporte y Movilidad",
    "taxi premium": "Transporte y Movilidad",
    "burger king": "Gastronomía",
    "rapanui": "Gastronomía",
    "freddo": "Gastronomía",
    "le pain quotidien": "Gastronomía",
    "lpq": "Gastronomía",
    "la cabrera": "Gastronomía",
    "rock fellers": "Gastronomía",
    "rock feller s": "Gastronomía",
    "cucina donore": "Gastronomía",
    "cucina d onore": "Gastronomía",
    "tucson": "Gastronomía",
    "chungo": "Gastronomía",
    "deniro": "Gastronomía",
    "molina": "Gastronomía",
    "molina cafe": "Gastronomía",
    "cervelar": "Gastronomía",
    "the food market": "Supermercados",
    "simplicity": "Farmacias y Perfumerías",
    "farmacity": "Farmacias y Perfumerías",
    "get the look": "Farmacias y Perfumerías",
    "cerini": "Farmacias y Perfumerías",
    "mala peluqueria": "Farmacias y Perfumerías",
    "kusta barber": "Farmacias y Perfumerías",
    "las margaritas": "Farmacias y Perfumerías",
    "motorola": "Electro y Tecnología",
    "samsung": "Electro y Tecnología",
    "jbl": "Electro y Tecnología",
    "lg": "Electro y Tecnología",
    "hisense": "Electro y Tecnología",
    "tienda newsan": "Electro y Tecnología",
    "thermomix": "Electro y Tecnología",
    "whirlpool": "Electro y Tecnología",
    "on city": "Electro y Tecnología",
    "arredo": "Hogar y Construcción",
    "ver": "Indumentaria y Shoppings",
    "eyelit": "Indumentaria y Shoppings",
    "devre": "Indumentaria y Shoppings",
    "macowens": "Indumentaria y Shoppings",
    "alto parque": "Indumentaria y Shoppings",
    "matter": "Indumentaria y Shoppings",
    "playmobil": "Jugueterías",
    "enter the exit": "Cines, Librerías y Ocio",
}


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", apt.normalizar_clave(s or ""))


def _slugify(s: str) -> str:
    base = apt.normalizar_clave(s or "")
    slug = re.sub(r"[^a-z0-9]+", "-", base).strip("-")
    return slug or "promo"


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


def normalizar_dias_brubank(raw_text: str) -> str:
    """Normaliza expresiones de días de Brubank ('Todos los días', 'Lunes a viernes', 'Jueves a domingos')."""
    s = " ".join(str(raw_text or "").replace("\u200d", " ").split()).strip()
    if not s:
        return "Todos los días"
    low = apt.normalizar_clave(s)
    if "todos los dias" in low:
        return "Todos los días"

    m_rango = re.search(
        r"\b(lunes|martes|miercoles|jueves|viernes|sabados?|domingos?)\s+a\s+"
        r"(lunes|martes|miercoles|jueves|viernes|sabados?|domingos?)\b",
        low,
    )
    if m_rango:
        d1 = _DIAS_IDX[m_rango.group(1)]
        d2 = _DIAS_IDX[m_rango.group(2)]
        idxs: List[int] = []
        cur = d1
        for _ in range(7):
            idxs.append(cur)
            if cur == d2:
                break
            cur = (cur + 1) % 7
        if len(idxs) == 7:
            return "Todos los días"
        return ", ".join(_ORDEN_DIAS[i] for i in sorted(set(idxs)))

    encontrados = set()
    for tok, idx in _DIAS_IDX.items():
        if re.search(rf"\b{tok}\b", low):
            encontrados.add(idx)
    if not encontrados or len(encontrados) == 7:
        return "Todos los días"
    return ", ".join(_ORDEN_DIAS[i] for i in sorted(encontrados))


def extraer_fecha_fin_legal(texto_legal: str) -> str:
    """Extrae fecha fin ISO desde el texto legal de un artículo de help.brubank.com."""
    txt = " ".join(str(texto_legal or "").split())
    if not txt:
        return ""
    candidatas: List[str] = []
    for m in _RE_FECHA_FIN_ES.finditer(txt):
        dia_i = int(m.group(1))
        mes_txt = apt.normalizar_clave(m.group(2))
        anio_i = int(m.group(3))
        mes_i = _MESES_ES.get(mes_txt)
        if not mes_i:
            continue
        try:
            iso = date(anio_i, mes_i, dia_i).isoformat()
            if apt.validar_fecha_iso_estricta(iso):
                candidatas.append(iso)
        except ValueError:
            continue
    for m in _RE_FECHA_FIN_NUM.finditer(txt):
        dia_i, mes_i, anio_i = int(m.group(1)), int(m.group(2)), int(m.group(3))
        try:
            iso = date(anio_i, mes_i, dia_i).isoformat()
            if apt.validar_fecha_iso_estricta(iso):
                candidatas.append(iso)
        except ValueError:
            continue
    return max(candidatas) if candidatas else ""


def _extraer_frecuencia_tope(texto: str) -> str:
    low = apt.normalizar_clave(texto or "")
    if any(k in low for k in ("sin tope", "sin limite")):
        return "Sin tope"
    if "seman" in low:
        return "Por semana"
    if "por compra" in low or "por transaccion" in low:
        return "Por transacción"
    if "por dia" in low or "diario" in low:
        return "Por día"
    if "por mes" in low or "mensual" in low:
        return "Por mes"
    return "Por mes"


def extraer_tope_y_frecuencia(card_text: str, legal_text: str, porcentaje: int, cuotas: int) -> Tuple[int, str]:
    """Extrae tope numérico y frecuencia desde la card o legales sin inventar montos."""
    if porcentaje == 0 and cuotas > 0:
        return 0, "Sin tope"

    for fuente_txt in (card_text, legal_text):
        txt = " ".join(str(fuente_txt or "").split())
        if not txt:
            continue
        m = _RE_TOPE_LEGAL.search(txt)
        if m:
            num_str = m.group(1).replace(".", "")
            if num_str.isdigit():
                val = int(num_str)
                if not apt.es_tope_anomalo(val)[0] and val < apt.TOPE_REINTEGRO_ANOMALO_UMBRAL:
                    ventana = txt[m.start() : min(len(txt), m.end() + 70)]
                    freq = _extraer_frecuencia_tope(ventana)
                    if freq == "Sin tope":
                        freq = "Por mes"
                    return val, freq
        if apt._menciona_sin_tope(txt) or re.search(r"\bsin\s+(?:un\s+)?tope\b", apt.normalizar_clave(txt)):
            return 0, "Sin tope"

    return 0, "Consultar"


def _inferir_medio_pago_brubank(href: str, card_text: str, legal_text: str) -> str:
    blob = apt.normalizar_clave(f"{href} {card_text} {legal_text}")
    tiene_cred = "credito" in blob
    tiene_deb = "debito" in blob
    if tiene_cred and tiene_deb:
        return "Tarjeta de Débito y Crédito Visa Brubank"
    if tiene_cred:
        return "Tarjeta de Crédito Visa Brubank"
    if tiene_deb:
        return "Tarjeta de Débito Visa Brubank"
    return "Tarjeta Visa Brubank"


_LOCALIDADES_EXPLICITAS_BRUBANK: Tuple[Tuple[re.Pattern, str], ...] = (
    (re.compile(r"\b(?:mar\s+del\s+plata|mardel)\b", re.I), "Mar del Plata"),
    (re.compile(r"\bpinamar\b", re.I), "Pinamar"),
    (re.compile(r"\bvilla\s+gesell\b", re.I), "Villa Gesell"),
    (re.compile(r"\bcaril[oó]\b", re.I), "Cariló"),
    (re.compile(r"\bmiramar\b", re.I), "Miramar"),
    (re.compile(r"\bnecochea\b", re.I), "Necochea"),
    (re.compile(r"\bmonte\s+hermoso\b", re.I), "Monte Hermoso"),
    (re.compile(r"\bcosta\s+atl[aá]ntica\b", re.I), "Costa Atlántica"),
)


def _inferir_zona_geografica_brubank(comercio: str, card_text: str) -> str:
    """Devuelve localidad explícita compatible con `coincide_zona_jerarquica` o 'Todo el país'."""
    fuente = f"{comercio} {card_text}"
    for patron, etiqueta in _LOCALIDADES_EXPLICITAS_BRUBANK:
        if patron.search(fuente):
            return etiqueta
    return "Todo el país"


def _inferir_rubro_brubank(comercio: str, texto_extra: str = "") -> str:
    c_norm = apt.normalizar_clave(comercio)
    c_ascii = re.sub(r"[^a-z0-9]+", " ", c_norm).strip()
    for key in (c_norm, c_ascii):
        if key in _RUBRO_EXTRA_BRUBANK:
            rubro = _RUBRO_EXTRA_BRUBANK[key]
            if rubro in ("Cine", "Librería"):
                rubro = "Cines, Librerías y Ocio"
            return rubro if rubro in apt.RUBROS_VALIDOS else "Otros"
        if key in apt.MAPA_RUBRO_POR_COMERCIO:
            rubro = apt.MAPA_RUBRO_POR_COMERCIO[key]
            if rubro in ("Cine", "Librería"):
                rubro = "Cines, Librerías y Ocio"
            return rubro if rubro in apt.RUBROS_VALIDOS else "Otros"
    rubro = apt._inferir_rubro_modo(f"{comercio} {texto_extra}")
    rubro_norm = apt.normalizar_rubro(rubro)
    if rubro_norm in ("Cine", "Librería"):
        rubro_norm = "Cines, Librerías y Ocio"
    return rubro_norm if rubro_norm in apt.RUBROS_VALIDOS else "Otros"


def _parsear_beneficio_texto(texto_beneficio: str) -> Tuple[int, int]:
    """Extrae (porcentaje, cuotas_sin_interes) desde el texto principal de la card."""
    txt = " ".join(str(texto_beneficio or "").replace("\u200d", " ").split())
    porcentaje = 0
    cuotas = 0

    m_pct = re.search(r"(\d{1,2})\s*%", txt)
    if m_pct:
        val_p = int(m_pct.group(1))
        if 0 < val_p <= 100:
            porcentaje = val_p

    if re.search(r"cuotas?\s+sin\s+inter[eé]s", txt, flags=re.IGNORECASE):
        nums = [int(n) for n in re.findall(r"\b(\d{1,2})\b", txt.split("cuota", 1)[0])]
        cuotas_validas = [n for n in nums if 1 <= n <= 36]
        if cuotas_validas:
            cuotas = max(cuotas_validas)

    return porcentaje, cuotas


def _es_promo_fuera_argentina(href: str, legal_text: str) -> bool:
    blob = apt.normalizar_clave(f"{href} {legal_text}")
    if "en-uruguay" in str(href or "").lower():
        return True
    if "unicamente dentro del territorio de la republica oriental del uruguay" in blob:
        return True
    return False


def _normalizar_comercio_brubank(raw: str) -> str:
    limpio = " ".join(str(raw or "").replace("\u200d", " ").split()).strip(" -·•|")
    limpio = re.sub(r"^en\s+", "", limpio, flags=re.IGNORECASE).strip()
    if not limpio:
        return ""
    clave = apt.normalizar_clave(limpio)
    alias_exactos = {
        "aerolineas arg": "Aerolíneas Argentinas",
        "get the look": "Get The Look",
        "la cabrera": "La Cabrera",
        "lpq": "Le Pain Quotidien",
        "jbl": "JBL",
        "lg": "LG",
        "atrapalo": "Atrápalo",
    }
    if clave in alias_exactos:
        return alias_exactos[clave]
    return apt.limpiar_comercio(limpio)


def extraer_cards_brubank_html(html: str) -> List[Dict[str, str]]:
    """Extrae las cards brutas de beneficios desde el HTML SSR de brubank.com/beneficios."""
    soup = BeautifulSoup(html or "", "html.parser")
    plan_actual = "Cartera General"
    cards: List[Dict[str, str]] = []

    for el in soup.find_all(["img", "h1", "a"]):
        eid = el.get("id")
        if eid in ("Ultra", "Plus", "One"):
            plan_actual = f"Plan {eid}"
            continue
        if el.name != "a":
            continue
        href = str(el.get("href") or "").strip()
        if "help.brubank.com/es/articles/" not in href:
            continue
        card = el.find_parent(class_=_RE_CARD_CLASS)
        if not card:
            continue

        href_https = href.replace("http://", "https://", 1)
        m_id = _RE_ARTICLE_ID.search(href_https)
        article_id = m_id.group(1) if m_id else ""

        card_cls = " ".join(card.get("class") or [])
        beneficio_txt = ""
        comercio_txt = ""
        dias_txt = ""
        tope_txt = ""

        h4 = card.find("h4")
        if h4 is not None:
            strong = h4.find("strong")
            if strong is not None:
                beneficio_txt = " ".join(strong.get_text(" ", strip=True).replace("\u200d", " ").split())
            h4_clone = BeautifulSoup(str(h4), "html.parser")
            for st_tag in h4_clone.find_all("strong"):
                st_tag.decompose()
            comercio_txt = " ".join(h4_clone.get_text(" ", strip=True).replace("\u200d", " ").split())

            p_tag = card.find("p")
            if p_tag is not None:
                p_clone = BeautifulSoup(str(p_tag), "html.parser")
                for a_in in p_clone.find_all("a"):
                    a_in.decompose()
                p_lines = [
                    " ".join(ln.replace("\u200d", " ").split()).strip()
                    for ln in p_clone.get_text("\n", strip=True).splitlines()
                    if ln.replace("\u200d", "").strip()
                ]
                for ln in p_lines:
                    if "tope" in ln.lower() or "$" in ln:
                        tope_txt = f"{tope_txt} {ln}".strip()
                    elif not dias_txt:
                        dias_txt = ln
        else:
            # Cards destacadas (ej. Decathlon Plan Ultra / Plan Plus o banner Uruguay)
            full_txt = " ".join(card.get_text(" ", strip=True).replace("\u200d", " ").split())
            m_dec = re.search(
                r"(Hasta\s+\d+\s+cuotas\s+sin\s+inter[eé]s|\d{1,2}%\s+de\s+(?:reintegro|descuento))\s+en\s+([A-Za-zÁÉÍÓÚÑáéíóúñ0-9 .&'-]{2,40}?)(?:\s+Con\s+tu\s+Plan|\s+Ir\s+a\s+Promo|$)",
                full_txt,
                flags=re.IGNORECASE,
            )
            if m_dec:
                beneficio_txt = m_dec.group(1).strip()
                comercio_txt = m_dec.group(2).strip()
            dias_txt = full_txt
            tope_txt = full_txt

        cards.append(
            {
                "article_id": article_id,
                "url_fuente": href_https,
                "plan_seccion": plan_actual,
                "card_class": card_cls,
                "beneficio_txt": beneficio_txt,
                "comercio_raw": comercio_txt,
                "dias_raw": dias_txt,
                "tope_raw": tope_txt,
                "card_full_text": " ".join(card.get_text(" ", strip=True).replace("\u200d", " ").split()),
            }
        )

    return cards


def fetch_legales_brubank(urls: Sequence[str], timeout: float = HTTP_TIMEOUT_SECONDS) -> Dict[str, str]:
    """Descarga artículos únicos de help.brubank.com en paralelo con verificación TLS estándar."""
    unicas = sorted({u for u in urls if u and "help.brubank.com/es/articles/" in u})
    if not unicas:
        return {}

    def _get_one(url: str) -> Tuple[str, str]:
        try:
            resp = requests.get(url, headers=apt.HEADERS_HTTP, timeout=timeout)
            if not resp.ok:
                return url, ""
            soup = BeautifulSoup(resp.text, "html.parser")
            article = soup.find("article") or soup.body
            if not article:
                return url, ""
            for t in article(["script", "style", "nav", "footer"]):
                t.decompose()
            return url, " ".join(article.get_text(" ", strip=True).split())
        except Exception:
            return url, ""

    salida: Dict[str, str] = {}
    with ThreadPoolExecutor(max_workers=MAX_WORKERS_LEGALES) as ex:
        futs = [ex.submit(_get_one, u) for u in unicas]
        for fut in as_completed(futs):
            u, txt = fut.result()
            salida[u] = txt
    return salida


def _resolver_segmento_brubank(plan_seccion: str, legal_text: str) -> str:
    low_legal = apt.normalizar_clave(legal_text or "")
    # Si el artículo restringe explícitamente a un plan concreto, respetarlo
    if "suscriptos a plan ultra" in low_legal or "exclusivo plan ultra" in low_legal:
        return "Plan Ultra"
    if "suscriptos a plan plus" in low_legal or "exclusivo plan plus" in low_legal:
        return "Plan Plus"
    if "suscriptos a plan one" in low_legal or "exclusivo plan one" in low_legal:
        return "Plan One"
    # Plan Ultra y Plan Plus son suscripciones pagas; la sección #One es el plan base gratuito
    # (en bases y condiciones figura "Para Clientes Brubank" -> Cartera General).
    if plan_seccion in ("Plan Ultra", "Plan Plus"):
        return plan_seccion
    return "Cartera General"


def parsear_brubank(
    html: str,
    hoy_iso: str,
    legales_por_url: Optional[Dict[str, str]] = None,
) -> Tuple[List[dict], Dict[str, Any]]:
    """Parsea el HTML de Brubank (+ legales opcionales) a candidatas listas para upsert."""
    hoy_valido = apt.validar_fecha_iso_estricta(hoy_iso)
    if not hoy_valido:
        raise ValueError(f"hoy_iso inválido: {hoy_iso!r}")

    cards = extraer_cards_brubank_html(html)
    legales_map = legales_por_url or {}

    stats: Dict[str, Any] = {
        "cards_crudas": len(cards),
        "validas": 0,
        "descartadas_sin_comercio_o_beneficio": 0,
        "descartadas_fuera_argentina": 0,
        "descartadas_vencidas": 0,
        "descartadas_guardrail": 0,
        "duplicadas_clave": 0,
    }

    candidatas: List[dict] = []
    vistas_clave: set[str] = set()

    for c in cards:
        url_fuente = c["url_fuente"]
        legal_txt = legales_map.get(url_fuente, "")

        if _es_promo_fuera_argentina(url_fuente, legal_txt):
            stats["descartadas_fuera_argentina"] += 1
            continue

        comercio = _normalizar_comercio_brubank(c["comercio_raw"])
        porcentaje, cuotas = _parsear_beneficio_texto(c["beneficio_txt"])
        if not comercio or (porcentaje <= 0 and cuotas <= 0):
            stats["descartadas_sin_comercio_o_beneficio"] += 1
            continue

        fecha_fin = extraer_fecha_fin_legal(legal_txt)
        if fecha_fin and fecha_fin < hoy_valido:
            stats["descartadas_vencidas"] += 1
            continue

        segmento = _resolver_segmento_brubank(c["plan_seccion"], legal_txt)
        dias_semana = normalizar_dias_brubank(c["dias_raw"])
        tope, frecuencia_tope = extraer_tope_y_frecuencia(
            c["tope_raw"],
            legal_txt,
            porcentaje=porcentaje,
            cuotas=cuotas,
        )
        medio_pago = _inferir_medio_pago_brubank(url_fuente, c["card_full_text"], legal_txt)
        rubro = _inferir_rubro_brubank(comercio, legal_txt[:200])
        zona_geografica = _inferir_zona_geografica_brubank(comercio, c["card_full_text"])

        partes_vig: List[str] = []
        if c["beneficio_txt"]:
            partes_vig.append(c["beneficio_txt"])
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

        article_id = c["article_id"] or _slugify(url_fuente)[-12:]
        clave_externa = f"brubank:{article_id}:{_slugify(comercio)}:{_slugify(segmento)}"
        if clave_externa in vistas_clave:
            stats["duplicadas_clave"] += 1
            continue

        promo_raw = {
            "entidad": "Brubank",
            "tipo_entidad": apt.inferir_tipo_entidad("Brubank"),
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
            "fuente": "Portal Brubank",
            "zona_geografica": zona_geografica,
            "canal_valido": "Presencial y tienda online oficial",
            "rail_pago": medio_pago,
            "url_fuente": url_fuente,
            "fecha_fin": fecha_fin,
            "estado_auditoria": estado_auditoria,
            "clave_externa": clave_externa,
            "en_revision": 0,
        }

        saneada, _ = apt.sanear_promo_antes_de_turso(promo_raw)
        pct_ok, _, _ = apt.validar_porcentaje_vs_vigencia_detalle(saneada)
        es_tope_anom, _ = apt.es_tope_anomalo(saneada.get("tope_reintegro", 0))
        if (not pct_ok) or es_tope_anom or saneada.get("rubro") not in apt.RUBROS_VALIDOS:
            stats["descartadas_guardrail"] += 1
            continue

        vistas_clave.add(clave_externa)
        candidatas.append(saneada)

    stats["validas"] = len(candidatas)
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


def planificar_sync(
    candidatas: Sequence[dict],
    existing_rows: Sequence[dict],
) -> Tuple[List[dict], List[Tuple[int, dict]], List[Tuple[str, str]]]:
    """Clasifica candidatas en (to_insert, to_update, protected) por clave_externa y fallback."""
    by_clave: Dict[str, dict] = {}
    by_key: Dict[Tuple[str, str, int, int], List[dict]] = {}

    for row in existing_rows:
        ce = str(row.get("clave_externa") or "").strip()
        if ce:
            by_clave[ce] = row
        key = (
            _norm(str(row.get("comercio") or "")),
            _norm(str(row.get("segmento") or "")),
            int(round(float(row.get("porcentaje") or 0))),
            int(round(float(row.get("cuotas_sin_interes") or 0))),
        )
        by_key.setdefault(key, []).append(row)

    to_insert: List[dict] = []
    to_update: List[Tuple[int, dict]] = []
    protected: List[Tuple[str, str]] = []
    ids_planificados: set[int] = set()

    for item in candidatas:
        clave = item["clave_externa"]
        match = by_clave.get(clave) if clave else None
        if not match:
            fb_key = (
                _norm(item["comercio"]),
                _norm(item["segmento"]),
                int(item["porcentaje"]),
                int(item["cuotas_sin_interes"]),
            )
            matches = by_key.get(fb_key, [])
            match = matches[0] if matches else None

        if not match:
            to_insert.append(item)
            continue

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

    return to_insert, to_update, protected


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
                        item.get("zona_geografica") or "Todo el país",
                        item.get("zona_geografica") or "Todo el país",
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
        description="Conector oficial de Brubank hacia Turso (dry-run por defecto)."
    )
    parser.add_argument("--url", default=BRUBANK_BENEFICIOS_URL, help="URL oficial de beneficios Brubank.")
    parser.add_argument("--env-file", default="", help="Ruta opcional a .env.")
    parser.add_argument("--hoy", default="", help="Fecha de referencia YYYY-MM-DD (default: hoy ART).")
    parser.add_argument("--sin-legales", action="store_true", help="No descarga artículos individuales de help.brubank.com.")
    parser.add_argument("--apply", action="store_true", help="Ejecuta INSERT/UPDATE en Turso (por defecto dry-run).")
    parser.add_argument("--sample", type=int, default=20, help="Cantidad de filas a mostrar en dry-run.")
    return parser.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)
    hoy_iso = args.hoy.strip() or datetime.now(apt.TZ_AR).strftime("%Y-%m-%d")
    if not apt.validar_fecha_iso_estricta(hoy_iso):
        raise ValueError(f"--hoy inválido: {hoy_iso!r}")

    resp = requests.get(args.url, headers=apt.HEADERS_HTTP, timeout=HTTP_TIMEOUT_SECONDS)
    resp.raise_for_status()
    html = resp.text

    legales_map: Dict[str, str] = {}
    if not args.sin_legales:
        cards_tmp = extraer_cards_brubank_html(html)
        legales_map = fetch_legales_brubank([c["url_fuente"] for c in cards_tmp])

    candidatas, stats = parsear_brubank(html, hoy_iso=hoy_iso, legales_por_url=legales_map)

    env_path = Path(args.env_file).expanduser() if args.env_file.strip() else None
    raw_url, token = _obtener_credenciales_turso(env_path=env_path)
    turso_disponible = bool(raw_url and token)

    if args.apply and not turso_disponible:
        raise RuntimeError("Faltan TURSO_DATABASE_URL / TURSO_AUTH_TOKEN para ejecutar --apply.")

    existing_rows: List[dict] = []
    if turso_disponible:
        res = _turso_exec(
            [
                {
                    "sql": """
                        SELECT id, comercio, segmento, porcentaje, cuotas_sin_interes,
                               clave_externa, activa, COALESCE(en_revision, 0) AS en_revision,
                               vigencia_detalle, fecha_fin, estado_auditoria
                        FROM promociones
                        WHERE LOWER(TRIM(entidad)) = 'brubank'
                    """,
                    "args": [],
                }
            ],
            env_path=env_path,
        )
        existing_rows = res[0]["rows"] if res else []

    to_insert, to_update, protected = planificar_sync(candidatas, existing_rows)

    print(f"Fuente: {args.url} (legales consultados: {len(legales_map)})")
    print(f"Modo: {'APPLY' if args.apply else 'DRY-RUN'} (fecha ref: {hoy_iso})")
    print(
        f"Parseo: cards_crudas={stats['cards_crudas']} -> validas={stats['validas']} | "
        f"sin_comercio_o_ben={stats['descartadas_sin_comercio_o_beneficio']} | "
        f"fuera_ar={stats['descartadas_fuera_argentina']} | "
        f"vencidas={stats['descartadas_vencidas']} | "
        f"guardrail={stats['descartadas_guardrail']} | "
        f"dupes_clave={stats['duplicadas_clave']}"
    )
    if turso_disponible:
        print(
            f"Turso Brubank existentes={len(existing_rows)} -> "
            f"INSERT={len(to_insert)} | UPDATE={len(to_update)} | PROTEGIDAS(en_rev=1)={len(protected)}"
        )

    if not args.apply:
        acciones_por_clave = {it["clave_externa"]: "INSERT" for it in to_insert}
        for pid, it in to_update:
            acciones_por_clave[it["clave_externa"]] = f"UPDATE #{pid}"
        n_sample = max(0, int(args.sample))
        if n_sample and candidatas:
            print(f"\nMuestra ({min(n_sample, len(candidatas))} de {len(candidatas)}):")
            for it in candidatas[:n_sample]:
                acc = acciones_por_clave.get(it["clave_externa"], "SKIP")
                print(
                    f"  - {it['comercio']} | {it['rubro']} | {it['segmento']} | "
                    f"{it['porcentaje']}% | {it['cuotas_sin_interes']}c | "
                    f"tope={it['tope_reintegro']} ({it['frecuencia_tope']}) | "
                    f"{it['dias_semana']} | fin={it['fecha_fin'] or '-'} | "
                    f"{it['clave_externa']} | {acc}"
                )
        return 0

    now_str = datetime.now(apt.TZ_AR).strftime("%d/%m/%Y %H:%M")
    stmts = construir_sentencias_turso(to_insert, to_update, now_str=now_str)
    for i in range(0, len(stmts), 50):
        _turso_exec(stmts[i : i + 50], env_path=env_path)
    print(f"[OK] Brubank sincronizado: {len(to_insert)} inserts + {len(to_update)} updates.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
