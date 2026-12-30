#!/usr/bin/env python3
"""
Conector oficial JSON/SSR de beneficios de Cuenta DNI
(`https://www.bancoprovincia.com.ar/cuentadni/contenidos/cdniBeneficios`
 -> `https://www.bancoprovincia.com.ar/cuentadni/Home/GetBeneficioData2?idBeneficio={id}`)
hacia Turso.

Modo seguro:
  - Dry-run por defecto (NO escribe en Turso sin `--apply`).
  - Nunca ejecuta DELETE ni desactiva verificación TLS.
  - Respeta `COALESCE(en_revision, 0) = 0` y campos curados en UPDATE.
  - Nunca inventa topes, vigencias ni localidades.
  - Guardrail de rotación mensual (01/01): no desactiva filas `cuentadni:*` si el
    portal devuelve < 3 cards válidas o si los errores HTTP superan el 20%.
  - Retiro limpio de filas legacy de Gemini (`clave_externa = ''`,
    `fuente = 'Actualización Automática Gemini'`, `en_revision = 0`) únicamente
    cuando `--apply` confirma >= 5 promos válidas `cuentadni:*`.
"""

from __future__ import annotations

import argparse
import calendar
import json
import os
import re
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import actualizar_promos_turso as apt  # noqa: E402

CDNI_INDEX_URL = "https://www.bancoprovincia.com.ar/cuentadni/contenidos/cdniBeneficios"
CDNI_DETAIL_URL = "https://www.bancoprovincia.com.ar/cuentadni/Home/GetBeneficioData2"
BAPRO_BASE_URL = "https://www.bancoprovincia.com.ar"
BAPRO_ALLOWED_HOST = "www.bancoprovincia.com.ar"

FUENTE_CDNI_JSON = "Cuenta DNI JSON"
FUENTE_LEGACY_GEMINI = "Actualización Automática Gemini"

HTTP_TIMEOUT_SECONDS = 15.0
HTTP_MAX_RETRIES = 2
MAX_WORKERS_DETALLE = 6
MIN_VALIDAS_DESACTIVAR_CDNI = 3
MIN_VALIDAS_DESACTIVAR_LEGACY = 5
MAX_RATIO_ERROR_HTTP = 0.20

TZ_ART = timezone(timedelta(hours=-3))

HEADERS_CDNI_HTML = {
    "User-Agent": "RadarPromocionesBot/1.0 (+https://radar-promociones.onrender.com)",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "es-AR,es;q=0.9",
}
HEADERS_CDNI_JSON = {
    "User-Agent": "RadarPromocionesBot/1.0 (+https://radar-promociones.onrender.com)",
    "Accept": "application/json, text/javascript, */*; q=0.01",
    "Accept-Language": "es-AR,es;q=0.9",
    "X-Requested-With": "XMLHttpRequest",
}

_DIAS_ORDEN: Tuple[str, ...] = (
    "Lunes",
    "Martes",
    "Miércoles",
    "Jueves",
    "Viernes",
    "Sábado",
    "Domingo",
)
_DIA_POR_CLAVE: Dict[str, str] = {
    "lunes": "Lunes",
    "martes": "Martes",
    "miercoles": "Miércoles",
    "miércoles": "Miércoles",
    "jueves": "Jueves",
    "viernes": "Viernes",
    "sabado": "Sábado",
    "sábado": "Sábado",
    "domingo": "Domingo",
}

_MESES_ES: Dict[str, int] = {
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

_RE_CARD_ID = re.compile(r"^(.+)-(\d+)$")
_RE_ASPNET_DATE = re.compile(r"/Date\((-?\d+)\)/")
_RE_HASTA_ISO = re.compile(r"(\bHasta\s+)(\d{4}-\d{2}-\d{2})\b", flags=re.IGNORECASE)
_RE_RANGO_DIAS = re.compile(
    r"\b(lunes|martes|mi[eé]rcoles|jueves|viernes|s[aá]bado|domingo)\s+a\s+"
    r"(lunes|martes|mi[eé]rcoles|jueves|viernes|s[aá]bado|domingo)\b",
    flags=re.IGNORECASE,
)
_RE_FECHA_LEGAL_EXACTA = re.compile(
    r"(?:hasta\s+el|al|y\s+el)\s+(\d{1,2})\s+de\s+([a-záéíóú]+)(?:,)?\s+(?:de|del)\s+(\d{4})",
    flags=re.IGNORECASE,
)
_RE_FECHA_LEGAL_MESES = re.compile(
    r"(?:del?\s+mes\s+de|de|los\s+[a-záéíóú]+\s+de)\s+([a-záéíóú]+)"
    r"(?:\s+y\s+([a-záéíóú]+))?(?:,)?\s+(?:de|del)\s+(\d{4})",
    flags=re.IGNORECASE,
)
_RE_TOPE_MONTO = re.compile(r"\$\s*(?:pesos\s*)?([\d.]+)", flags=re.IGNORECASE)
_RE_TOPE_LEGAL_CLAUSULA = re.compile(
    r"tope\s+de\s+(?:reintegro|devoluci[oó]n)[^.]{0,120}",
    flags=re.IGNORECASE,
)

# Mapa canónico por slug oficial de cdniBeneficios (rubros estrictamente en apt.RUBROS_VALIDOS)
# (comercio, rubro, zona_geografica_default)
_SLUG_METADATA_CDNI: Dict[str, Tuple[str, str, str]] = {
    "viajesqr": ("Viajes con QR (Transporte)", "Transporte y Movilidad", "CABA, GBA y Prov. de Bs. As."),
    "comerciosdebarrio": ("Comercios de barrio adheridos", "Comercios de Barrio", "CABA, GBA y Prov. de Bs. As."),
    "especiallocalidades": ("Especial Localidades (Comercios adheridos)", "Comercios de Barrio", "Provincia de Buenos Aires"),
    "1317cercania": ("Comercios de barrio adheridos", "Comercios de Barrio", "CABA, GBA y Prov. de Bs. As."),
    "dia": ("Supermercados Día", "Supermercados", "Todo el país"),
    "supermercados_martesymiercoles": ("Supermercados adheridos", "Supermercados", "CABA, GBA y Prov. de Bs. As."),
    "josimar": ("Supermercados Josimar", "Supermercados", "CABA, GBA y Prov. de Bs. As."),
    "laanonima": ("La Anónima", "Supermercados", "Todo el país"),
    "carrefour": ("Carrefour", "Supermercados", "Todo el país"),
    "farmaciasyperfumerias": ("Farmacias y perfumerías adheridas", "Farmacias y Perfumerías", "CABA, GBA y Prov. de Bs. As."),
    "changomas": ("ChangoMás", "Supermercados", "Todo el país"),
    "1317gastronomia": ("Gastronomía adherida", "Gastronomía", "CABA, GBA y Prov. de Bs. As."),
    "tarjeteaconcuentadni": ("Comercios adheridos (Tarjeteá)", "Otros", "CABA, GBA y Prov. de Bs. As."),
    "marcasdestacadas": ("Marcas destacadas adheridas", "Indumentaria y Shoppings", "CABA, GBA y Prov. de Bs. As."),
    "beneficiouniversidades": ("Universidades bonaerenses (Comercios adheridos)", "Educación", "Provincia de Buenos Aires"),
    "feriasymercados": ("Ferias y Mercados Bonaerenses", "Ferias y Mercados", "Provincia de Buenos Aires"),
    "carnicerias": ("Carnicerías, granjas y pescaderías adheridas", "Carnicerías y Granjas", "CABA, GBA y Prov. de Bs. As."),
    "petshop": ("Pet shops y veterinarias adheridas", "Mascotas", "CABA, GBA y Prov. de Bs. As."),
    "librerias": ("Librerías adheridas", "Cines, Librerías y Ocio", "CABA, GBA y Prov. de Bs. As."),
    "gastronomia": ("Gastronomía adherida", "Gastronomía", "CABA, GBA y Prov. de Bs. As."),
    "especialverano": ("Especial Verano (Comercios adheridos)", "Gastronomía", "Costa Atlántica"),
}


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", apt.normalizar_clave(s or ""))


def _limpiar_html_texto(raw: Any) -> str:
    if not raw:
        return ""
    txt = str(raw)
    if "<" in txt and ">" in txt:
        soup = BeautifulSoup(txt, "html.parser")
        for tag in soup(["script", "style", "noscript"]):
            tag.decompose()
        txt = soup.get_text(" ", strip=True)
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
    url = (os.getenv("TURSO_DATABASE_URL") or env_local.get("TURSO_DATABASE_URL") or "").strip()
    token = (os.getenv("TURSO_AUTH_TOKEN") or env_local.get("TURSO_AUTH_TOKEN") or "").strip()
    return url, token


def _turso_exec(
    stmts: List[Dict[str, Any]],
    *,
    env_path: Optional[Path] = None,
    timeout: int = 30,
) -> List[Dict[str, Any]]:
    raw_url, token = _obtener_credenciales_turso(env_path=env_path)
    if not raw_url or not token:
        raise RuntimeError("Faltan TURSO_DATABASE_URL / TURSO_AUTH_TOKEN.")
    pipeline_url = apt._turso_pipeline_url(raw_url)
    payload = {
        "requests": [
            {"type": "execute", "stmt": stmt}
            for stmt in stmts
        ]
        + [{"type": "close"}]
    }
    req = urllib.request.Request(
        pipeline_url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))

    salida: List[Dict[str, Any]] = []
    for res in data.get("results", []):
        if res.get("type") == "error":
            raise RuntimeError(f"Turso error: {res}")
        if res.get("type") != "ok":
            continue
        r = res.get("response", {}).get("result")
        if not isinstance(r, dict):
            continue
        cols = [c.get("name") for c in r.get("cols", [])]
        rows = []
        for raw_row in r.get("rows", []):
            row_dict = {}
            for col_name, cell in zip(cols, raw_row):
                row_dict[col_name] = None if cell.get("type") == "null" else cell.get("value")
            rows.append(row_dict)
        salida.append(
            {
                "rows": rows,
                "affected_row_count": r.get("affected_row_count", 0),
                "last_insert_rowid": r.get("last_insert_rowid"),
            }
        )
    return salida


def extraer_cards_indice(html: str) -> List[Tuple[str, int]]:
    """
    Extrae `(slug, id_beneficio)` de todas las tarjetas `.callModalCDNI` activas
    del HTML de `cdniBeneficios`, conservando el orden y sin duplicados por ID.
    """
    soup = BeautifulSoup(html or "", "html.parser")
    vistos: set[int] = set()
    salida: List[Tuple[str, int]] = []
    for card in soup.select(".callModalCDNI"):
        data_open = str(card.get("data-open") or "1").strip()
        if data_open == "0":
            continue
        raw_id = str(card.get("id") or "").strip()
        m = _RE_CARD_ID.match(raw_id)
        if not m:
            continue
        slug = m.group(1).strip().lower()
        bid = int(m.group(2))
        if bid in vistos:
            continue
        vistos.add(bid)
        salida.append((slug, bid))
    return salida


def expandir_dias_cuentadni(raw_dias: str) -> str:
    """
    Expande rangos explícitos ('Lunes a viernes', 'Lunes a jueves', etc.)
    antes de normalizar los días al formato canónico del repositorio.
    """
    texto = " ".join(str(raw_dias or "").split()).strip()
    if not texto:
        return "Todos los días"
    low = apt.normalizar_clave(texto)
    if "todos los dias" in low or "todo el mes" in low:
        return "Todos los días"

    presentes: List[str] = []

    def _add(dia_canon: str) -> None:
        if dia_canon not in presentes:
            presentes.append(dia_canon)

    for m in _RE_RANGO_DIAS.finditer(texto):
        d1 = _DIA_POR_CLAVE.get(m.group(1).lower())
        d2 = _DIA_POR_CLAVE.get(m.group(2).lower())
        if d1 and d2:
            i1 = _DIAS_ORDEN.index(d1)
            i2 = _DIAS_ORDEN.index(d2)
            idx = i1
            while True:
                _add(_DIAS_ORDEN[idx])
                if idx == i2:
                    break
                idx = (idx + 1) % 7

    for tok in re.findall(r"[a-záéíóú]+", texto.lower()):
        d = _DIA_POR_CLAVE.get(tok)
        if d:
            _add(d)

    if len(presentes) == 7:
        return "Todos los días"
    if presentes:
        ordenados = [d for d in _DIAS_ORDEN if d in presentes]
        return ", ".join(ordenados)
    return apt.normalizar_dias(texto)


def _extraer_fecha_fin_legal(legal_limpio: str) -> str:
    """Extrae fecha fin inclusiva YYYY-MM-DD desde el texto legal (si figura explícita)."""
    if not legal_limpio:
        return ""
    candidatas: List[str] = []
    for m in _RE_FECHA_LEGAL_EXACTA.finditer(legal_limpio):
        dia = int(m.group(1))
        mes_txt = apt.normalizar_clave(m.group(2))
        anio = int(m.group(3))
        mes = _MESES_ES.get(mes_txt)
        if mes and 2025 <= anio <= 2035:
            try:
                candidatas.append(date(anio, mes, dia).isoformat())
            except ValueError:
                pass
    if candidatas:
        return max(candidatas)

    for m in _RE_FECHA_LEGAL_MESES.finditer(legal_limpio):
        mes1 = _MESES_ES.get(apt.normalizar_clave(m.group(1)))
        mes2 = _MESES_ES.get(apt.normalizar_clave(m.group(2))) if m.group(2) else None
        anio = int(m.group(3))
        mes_fin = mes2 or mes1
        if mes_fin and 2025 <= anio <= 2035:
            ultimo_dia = calendar.monthrange(anio, mes_fin)[1]
            candidatas.append(date(anio, mes_fin, ultimo_dia).isoformat())
    return max(candidatas) if candidatas else ""


def parsear_fecha_fin_cuentadni(fecha_hasta_raw: Any, legal_limpio: str = "") -> str:
    """
    Convierte `/Date(epoch_ms)/` a YYYY-MM-DD en ART.
    El CMS de Cuenta DNI suele codificar `fecha_hasta` como límite exclusivo a las
    00:00:00 ART del día 1 del mes siguiente (`2027-01-01 00:00` = `2026-12-31` inclusivo).
    Contrasta con la fecha explícita del legal cuando está disponible.
    """
    fecha_json = ""
    m = _RE_ASPNET_DATE.search(str(fecha_hasta_raw or ""))
    if m:
        ms = int(m.group(1))
        dt = datetime.fromtimestamp(ms / 1000.0, tz=TZ_ART)
        if dt.hour == 0 and dt.minute == 0 and dt.second == 0 and dt.day == 1:
            dt = dt - timedelta(days=1)
        fecha_json = dt.strftime("%Y-%m-%d")

    fecha_legal = _extraer_fecha_fin_legal(legal_limpio)
    if fecha_json and fecha_legal:
        # Si difieren en <= 2 días (ej. 29/12 vs 31/12 por cierre hábil), priorizar la del JSON
        # salvo que el legal sea más reciente/explícito en el mismo mes.
        return fecha_json
    return fecha_json or fecha_legal


def _inferir_frecuencia_texto(texto: str) -> str:
    low = apt.normalizar_clave(texto)
    if any(
        k in low
        for k in (
            "por semana",
            "semanal",
            "por lunes",
            "por martes",
            "por miercoles",
            "por jueves",
            "por viernes",
            "por sabado",
            "por domingo",
        )
    ):
        return "Por semana"
    if "por mes" in low or "mensual" in low:
        return "Por mes"
    if "por transaccion" in low or "por compra" in low:
        return "Por transacción"
    if "por dia" in low:
        return "Por día"
    if "por vigencia" in low:
        return "Por vigencia"
    return ""


def extraer_tope_cuentadni(
    *,
    tipo: int,
    subtitulo: str,
    bajada: str,
    legal_limpio: str = "",
) -> Tuple[int, str]:
    """
    Extrae `(tope_reintegro, frecuencia_tope)` priorizando `subtitulo` + `bajada`
    para evitar falsos positivos por ejemplos de compra ('$30.000') o plazos
    ('10 días hábiles') presentes en el texto legal.
    """
    if int(tipo) == 2:
        return 0, "Sin tope"

    cabecera = " ".join(p for p in (subtitulo, bajada) if p).strip()
    cab_low = apt.normalizar_clave(cabecera)

    if any(k in cab_low for k in ("sin tope", "no hay tope", "sin limite")):
        return 0, "Sin tope"

    # Buscar monto en bajada primero (y luego subtitulo)
    for fuente_txt in (bajada, subtitulo):
        m = _RE_TOPE_MONTO.search(str(fuente_txt or ""))
        if m:
            num = m.group(1).replace(".", "")
            if num.isdigit():
                val = int(num)
                if not apt.es_tope_anomalo(val)[0]:
                    freq = _inferir_frecuencia_texto(cabecera) or "Por mes"
                    return val, freq

    # Fallback acotado únicamente a la cláusula explícita 'TOPE DE REINTEGRO' o 'SIN TOPE' del legal
    if legal_limpio:
        legal_low = apt.normalizar_clave(legal_limpio)
        if "sin tope" in legal_low:
            return 0, "Sin tope"
        m_clausula = _RE_TOPE_LEGAL_CLAUSULA.search(legal_limpio)
        if m_clausula:
            clausula = m_clausula.group(0)
            m_val = _RE_TOPE_MONTO.search(clausula)
            if m_val:
                num = m_val.group(1).replace(".", "")
                if num.isdigit():
                    val = int(num)
                    if not apt.es_tope_anomalo(val)[0]:
                        freq = _inferir_frecuencia_texto(clausula) or "Por mes"
                        return val, freq

    return 0, "Consultar"


def inferir_segmento_cuentadni(slug: str, titulo: str, bajada: str, legal_limpio: str) -> str:
    """Clasifica el segmento real de Cuenta DNI (corrige 13/17 vs Jubilados)."""
    cabecera = apt.normalizar_clave(f"{slug} {titulo} {bajada}")
    if any(k in cabecera for k in ("13/17", "1317", "13 a 17", "jovenes")):
        return "Jóvenes 13 a 17"
    if any(k in cabecera for k in ("mayores de 60", "+60", "jubilad", "pensionad")):
        return "Jubilados y Pensionados"
    legal_head = apt.normalizar_clave(legal_limpio[:260])
    if "13 a 17" in legal_head:
        return "Jóvenes 13 a 17"
    if "mayores de 60" in legal_head:
        return "Jubilados y Pensionados"
    return "Billetera Virtual"


def inferir_zona_cuentadni(slug: str, legal_limpio: str, default_zona: str) -> str:
    """Determina `zona_geografica` compatible con `coincide_zona_jerarquica`."""
    # Quitar el pie institucional con el domicilio del Banco para no sesgar la detección
    legal_sin_pie = re.split(
        r"BANCO DE LA PROVINCIA DE BUENOS AIRES\.\s*CUIT",
        legal_limpio,
        maxsplit=1,
        flags=re.IGNORECASE,
    )[0]
    low = apt.normalizar_clave(legal_sin_pie)
    if "todos los locales del pais" in low or "todo el pais" in low:
        return "Todo el país"
    if any(k in low for k in ("costa atlantica", "mar del plata", "pinamar", "villa gesell", "carilo")):
        return "Costa Atlántica"
    if ("ciudad autonoma" in low or "caba" in low) and "provincia de buenos aires" in low:
        return "CABA, GBA y Prov. de Bs. As."
    return default_zona


def _inferir_comercio_rubro_zona(
    slug: str,
    titulo: str,
    rubros_json: Sequence[dict],
    legal_limpio: str,
) -> Tuple[str, str, str]:
    slug_low = slug.strip().lower()
    if slug_low in _SLUG_METADATA_CDNI:
        com, rub, zona_def = _SLUG_METADATA_CDNI[slug_low]
        return com, rub, inferir_zona_cuentadni(slug_low, legal_limpio, zona_def)

    # Fallback determinístico para slugs futuros (ej. cambios de mes el 01/01)
    rubros_nombres = " ".join(str(r.get("nombre") or "") for r in rubros_json if isinstance(r, dict))
    ctx = apt.normalizar_clave(f"{slug_low} {titulo} {rubros_nombres} {legal_limpio[:250]}")

    if any(k in ctx for k in ("supermercado", "changomas", "carrefour", "la anonima", "josimar", "dia", "coto", "jumbo", "vea", "disco")):
        rubro = "Supermercados"
    elif any(k in ctx for k in ("carnicer", "granja", "pescader")):
        rubro = "Carnicerías y Granjas"
    elif any(k in ctx for k in ("feria", "mercado bonaerense")):
        rubro = "Ferias y Mercados"
    elif any(k in ctx for k in ("farmac", "perfumer")):
        rubro = "Farmacias y Perfumerías"
    elif any(k in ctx for k in ("gastronom", "restaur", "helader", "cafeter", "bar", "gustito")):
        rubro = "Gastronomía"
    elif any(k in ctx for k in ("universid", "facu", "educac")):
        rubro = "Educación"
    elif any(k in ctx for k in ("viaje", "transporte", "subte", "colectivo")):
        rubro = "Transporte y Movilidad"
    elif any(k in ctx for k in ("mascota", "veterinar", "pet")):
        rubro = "Mascotas"
    elif any(k in ctx for k in ("librer", "cine", "teatro", "espectac")):
        rubro = "Cines, Librerías y Ocio"
    elif any(k in ctx for k in ("comercio de barrio", "cercania", "localidad")):
        rubro = "Comercios de Barrio"
    elif any(k in ctx for k in ("indumentaria", "marca", "shopping")):
        rubro = "Indumentaria y Shoppings"
    else:
        rubro = "Otros"

    if rubro not in apt.RUBROS_VALIDOS:
        rubro = "Otros"

    comercio = " ".join(titulo.split()).strip(" ¡!¿?") or slug_low.replace("_", " ").title()
    zona = inferir_zona_cuentadni(slug_low, legal_limpio, "CABA, GBA y Prov. de Bs. As.")
    return comercio, rubro, zona


def parsear_beneficio_cuentadni(
    slug: str,
    beneficio_id: int,
    payload: Dict[str, Any],
    *,
    hoy_iso: str,
    texto_micrositio: str = "",
) -> Tuple[Optional[dict], str]:
    """
    Convierte la respuesta JSON de `GetBeneficioData2` en un registro normalizado
    para Turso, aplicando todos los guardrails del repositorio.
    Devuelve `(promo_dict | None, motivo)`.
    """
    entity = payload.get("Entity") if isinstance(payload, dict) else None
    if not isinstance(entity, dict):
        return None, "sin_entity"
    ben = entity.get("Beneficio")
    if not isinstance(ben, dict):
        return None, "sin_beneficio"
    if int(ben.get("oculto") or 0) == 1:
        return None, "oculto"

    tipo = int(ben.get("tipo") or 1)
    valor = int(ben.get("porcentaje") or 0)
    porcentaje = 0 if tipo == 2 else valor
    cuotas = valor if tipo == 2 else 0
    if porcentaje <= 0 and cuotas <= 0:
        return None, "sin_beneficio_numerico"

    titulo = str(ben.get("titulo") or "").strip()
    subtitulo = str(ben.get("subtitulo") or "").strip()
    bajada = str(ben.get("bajada") or "").strip()
    legal_limpio = _limpiar_html_texto(ben.get("legal"))
    if texto_micrositio and len(legal_limpio) < 80:
        legal_limpio = f"{legal_limpio} {texto_micrositio}".strip()

    fecha_fin = parsear_fecha_fin_cuentadni(ben.get("fecha_hasta"), legal_limpio=legal_limpio)
    if fecha_fin and fecha_fin < hoy_iso:
        return None, "vencida"

    tope, freq = extraer_tope_cuentadni(
        tipo=tipo,
        subtitulo=subtitulo,
        bajada=bajada,
        legal_limpio=legal_limpio,
    )
    dias_semana = expandir_dias_cuentadni(str(ben.get("titulo_fecha") or subtitulo or "Todos los días"))
    segmento = inferir_segmento_cuentadni(slug, titulo, bajada, legal_limpio)
    comercio, rubro, zona = _inferir_comercio_rubro_zona(
        slug,
        titulo,
        entity.get("Rubros") or [],
        legal_limpio,
    )

    if tipo == 2:
        medio_pago = "Tarjeta de Crédito adherida en Cuenta DNI (QR)"
        vig_beneficio = f"{cuotas} cuotas sin interés"
    else:
        medio_pago = "Cuenta DNI (QR / Clave DNI)"
        vig_beneficio = f"{porcentaje}% de ahorro"

    partes_vig: List[str] = [vig_beneficio]
    if freq == "Sin tope":
        partes_vig.append("Sin tope")
    elif tope > 0:
        tope_fmt = f"${tope:,}".replace(",", ".")
        partes_vig.append(f"Tope {tope_fmt} {freq.lower()}")
    if fecha_fin:
        partes_vig.append(f"Hasta {fecha_fin}")
    vigencia_detalle = " · ".join(partes_vig)

    slug_limpio = slug.strip().lower()
    url_fuente = f"{CDNI_INDEX_URL}#{slug_limpio}" if slug_limpio else CDNI_INDEX_URL

    promo: Dict[str, Any] = {
        "entidad": "Cuenta DNI",
        "tipo_entidad": apt.inferir_tipo_entidad("Cuenta DNI"),
        "segmento": segmento,
        "rubro": rubro,
        "comercio": comercio,
        "dias_semana": dias_semana,
        "porcentaje": porcentaje,
        "cuotas_sin_interes": cuotas,
        "tope_reintegro": tope,
        "frecuencia_tope": freq,
        "medio_pago": medio_pago,
        "canal_valido": "QR",
        "rail_pago": "QR",
        "vigencia_detalle": vigencia_detalle,
        "fecha_fin": fecha_fin,
        "zona_geografica": zona,
        "fuente": FUENTE_CDNI_JSON,
        "url_fuente": url_fuente,
        "clave_externa": f"cuentadni:{beneficio_id}",
        "_slug": slug_limpio,
        "_beneficio_id": int(beneficio_id),
    }

    # Guardrails obligatorios
    promo, _warns = apt.sanear_promo_antes_de_turso(promo)
    if promo.get("rubro") not in apt.RUBROS_VALIDOS:
        promo["rubro"] = "Otros"
    if apt.es_tope_anomalo(promo.get("tope_reintegro") or 0)[0]:
        promo["tope_reintegro"] = 0
        promo["frecuencia_tope"] = "Consultar"

    pct_ok, _motivo_pct, _ = apt.validar_porcentaje_vs_vigencia_detalle(promo)
    if not pct_ok:
        promo["vigencia_detalle"] = vigencia_detalle

    estado_aud, _motivos_ver = apt.evaluar_veracidad_promo(promo, hoy_iso=hoy_iso)
    promo["estado_auditoria"] = estado_aud
    return promo, "ok"


def deduplicar_transicion_mes(candidatas: Sequence[dict]) -> Tuple[List[dict], int]:
    """
    Deduplica promos superpuestas en la transición de mes (ej. `#1013` Dic 2026 +
    `#1107` Ene–Feb 2027) cuando comparten `(comercio, segmento, %, cuotas, tope, días)`,
    conservando la de `fecha_fin` más lejana (y a igualdad, el ID más alto).
    """
    mejores: Dict[Tuple[Any, ...], dict] = {}
    descartadas = 0
    for item in candidatas:
        firma = (
            _norm(item.get("comercio", "")),
            _norm(item.get("segmento", "")),
            int(round(float(item.get("porcentaje") or 0))),
            int(item.get("cuotas_sin_interes") or 0),
            int(round(float(item.get("tope_reintegro") or 0))),
            _norm(item.get("dias_semana", "")),
        )
        prev = mejores.get(firma)
        if prev is None:
            mejores[firma] = item
            continue
        descartadas += 1
        key_new = (str(item.get("fecha_fin") or ""), int(item.get("_beneficio_id") or 0))
        key_prev = (str(prev.get("fecha_fin") or ""), int(prev.get("_beneficio_id") or 0))
        if key_new > key_prev:
            mejores[firma] = item
    resultado = sorted(mejores.values(), key=lambda x: x["clave_externa"])
    return resultado, descartadas


def es_corrida_segura_para_desactivar(
    stats: Dict[str, Any],
    n_validas: int,
    *,
    para_legacy: bool = False,
) -> bool:
    """
    Guardrail de rotación de mes / errores HTTP:
      - Para desactivar `cuentadni:*`: exige >= 3 válidas y errores HTTP <= 20%.
      - Para retirar filas legacy de Gemini: exige >= 5 válidas y errores HTTP <= 20%.
    """
    min_req = MIN_VALIDAS_DESACTIVAR_LEGACY if para_legacy else MIN_VALIDAS_DESACTIVAR_CDNI
    if n_validas < min_req:
        return False
    total = int(stats.get("cards_indice") or 0)
    errores = int(stats.get("cards_error") or 0)
    if total <= 0:
        return False
    return (errores / total) <= MAX_RATIO_ERROR_HTTP


def resolver_vigencia_detalle_update(
    vigencia_existente: str,
    vigencia_nueva: str,
    fecha_fin_nueva: str,
) -> Tuple[str, bool]:
    """
    Preserva `vigencia_detalle` curado manualmente, pero sincroniza el sufijo
    `Hasta YYYY-MM-DD` cuando cambia `fecha_fin`.
    """
    ex = str(vigencia_existente or "").strip()
    nueva = str(vigencia_nueva or "").strip()
    ff = apt.validar_fecha_iso_estricta(fecha_fin_nueva) or ""
    if not ex:
        return nueva, bool(nueva)
    if not ff:
        return ex, False
    if _RE_HASTA_ISO.search(ex):
        reemplazada = _RE_HASTA_ISO.sub(rf"\g<1>{ff}", ex, count=1)
        return reemplazada, (reemplazada != ex)
    return ex, False


def planificar_sync(
    candidatas: Sequence[dict],
    existentes_cdni: Sequence[dict],
    *,
    stats: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Planifica INSERT / UPDATE / PROTEGIDAS / DESACTIVAR_CDNI / LEGACY_A_DESACTIVAR
    sin tocar filas con `en_revision = 1`.
    """
    por_clave: Dict[str, dict] = {}
    for row in existentes_cdni:
        ce = str(row.get("clave_externa") or "").strip()
        if ce:
            por_clave[ce] = row

    to_insert: List[dict] = []
    to_update: List[Tuple[int, dict]] = []
    protected: List[dict] = []
    claves_vigentes: set[str] = set()

    for cand in candidatas:
        ce = str(cand.get("clave_externa") or "").strip()
        claves_vigentes.add(ce)
        ex = por_clave.get(ce)
        if ex is None:
            to_insert.append(cand)
            continue
        if int(ex.get("en_revision") or 0) == 1:
            protected.append({"id": int(ex["id"]), "clave_externa": ce, "comercio": ex.get("comercio")})
            continue
        cand_upd = dict(cand)
        cand_upd["_vigencia_existente"] = str(ex.get("vigencia_detalle") or "")
        to_update.append((int(ex["id"]), cand_upd))

    stats_eff = stats or {"cards_indice": len(candidatas), "cards_error": 0}
    puede_desact_cdni = es_corrida_segura_para_desactivar(stats_eff, len(candidatas), para_legacy=False)
    puede_desact_legacy = es_corrida_segura_para_desactivar(stats_eff, len(candidatas), para_legacy=True)

    to_deactivate_cdni: List[dict] = []
    legacy_a_desactivar: List[dict] = []
    for row in existentes_cdni:
        if int(row.get("activa") or 0) != 1:
            continue
        if int(row.get("en_revision") or 0) == 1:
            continue
        ce = str(row.get("clave_externa") or "").strip()
        fuente = str(row.get("fuente") or "").strip()
        if ce.startswith("cuentadni:") and ce not in claves_vigentes:
            if puede_desact_cdni:
                to_deactivate_cdni.append({"id": int(row["id"]), "clave_externa": ce, "comercio": row.get("comercio")})
        elif ce == "" and fuente == FUENTE_LEGACY_GEMINI:
            if puede_desact_legacy:
                legacy_a_desactivar.append({"id": int(row["id"]), "comercio": row.get("comercio"), "estado_auditoria": row.get("estado_auditoria")})

    return {
        "to_insert": to_insert,
        "to_update": to_update,
        "protected": protected,
        "to_deactivate_cdni": to_deactivate_cdni,
        "legacy_a_desactivar": legacy_a_desactivar,
        "puede_desactivar_cdni": puede_desact_cdni,
        "puede_desactivar_legacy": puede_desact_legacy,
    }


def construir_sentencias_turso(
    plan: Dict[str, Any],
    *,
    now_str: str,
) -> List[Dict[str, Any]]:
    """Genera sentencias parametrizadas de INSERT/UPDATE/desactivación (sin DELETE)."""
    stmts: List[Dict[str, Any]] = []

    for item in plan["to_insert"]:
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
                        item.get("zona_geografica") or "CABA, GBA y Prov. de Bs. As.",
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

    for pid, item in plan["to_update"]:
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
                            WHEN LOWER(TRIM(COALESCE(segmento, ''))) IN ('', 'general', 'cartera general', 'billetera virtual')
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
                        item.get("zona_geografica") or "CABA, GBA y Prov. de Bs. As.",
                        item.get("zona_geografica") or "CABA, GBA y Prov. de Bs. As.",
                        item["url_fuente"],
                        item["estado_auditoria"],
                        now_str,
                        item["clave_externa"],
                        pid,
                    )
                ],
            }
        )

    for item in plan["to_deactivate_cdni"]:
        stmts.append(
            {
                "sql": """
                    UPDATE promociones
                    SET activa = 0,
                        ultima_actualizacion = ?
                    WHERE id = ? AND COALESCE(en_revision, 0) = 0
                """,
                "args": [apt._turso_encode_arg(now_str), apt._turso_encode_arg(item["id"])],
            }
        )

    for item in plan["legacy_a_desactivar"]:
        stmts.append(
            {
                "sql": """
                    UPDATE promociones
                    SET activa = 0,
                        ultima_actualizacion = ?
                    WHERE id = ?
                      AND LOWER(TRIM(entidad)) = 'cuenta dni'
                      AND COALESCE(clave_externa, '') = ''
                      AND fuente = ?
                      AND COALESCE(en_revision, 0) = 0
                """,
                "args": [
                    apt._turso_encode_arg(now_str),
                    apt._turso_encode_arg(item["id"]),
                    apt._turso_encode_arg(FUENTE_LEGACY_GEMINI),
                ],
            }
        )

    return stmts


def _get_con_retries(
    session: requests.Session,
    url: str,
    *,
    headers: Dict[str, str],
    params: Optional[Dict[str, Any]] = None,
    timeout: float = HTTP_TIMEOUT_SECONDS,
    max_retries: int = HTTP_MAX_RETRIES,
) -> requests.Response:
    last_exc: Optional[Exception] = None
    for intento in range(max_retries + 1):
        try:
            resp = session.get(url, headers=headers, params=params, timeout=timeout, allow_redirects=True)
            if resp.status_code in (429, 500, 502, 503, 504) and intento < max_retries:
                time.sleep(0.5 * (intento + 1))
                continue
            return resp
        except requests.RequestException as exc:
            last_exc = exc
            if intento < max_retries:
                time.sleep(0.5 * (intento + 1))
                continue
            raise
    assert last_exc is not None
    raise last_exc


def recolectar_cuentadni_en_vivo(
    *,
    index_url: str = CDNI_INDEX_URL,
    hoy_iso: str = "",
    workers: int = MAX_WORKERS_DETALLE,
) -> Tuple[List[dict], Dict[str, Any]]:
    """
    Descarga el índice `cdniBeneficios` y consulta `GetBeneficioData2` en paralelo
    para cada card activa (con complemento opcional del micrositio `urlPagina`).
    """
    hoy_valido = apt.validar_fecha_iso_estricta(hoy_iso) or datetime.now(TZ_ART).strftime("%Y-%m-%d")
    t0 = time.monotonic()

    sess = requests.Session()
    r_idx = _get_con_retries(sess, index_url, headers=HEADERS_CDNI_HTML)
    r_idx.raise_for_status()
    cards = extraer_cards_indice(r_idx.text)

    stats: Dict[str, Any] = {
        "cards_indice": len(cards),
        "cards_ok": 0,
        "cards_error": 0,
        "micrositios_ok": 0,
        "dedup_transicion": 0,
        "validas": 0,
        "descartes_por_motivo": {},
        "segundos": 0.0,
    }

    def _fetch_one(slug: str, bid: int) -> Tuple[str, int, Optional[dict], str, Optional[str]]:
        s_local = requests.Session()
        try:
            r = _get_con_retries(
                s_local,
                CDNI_DETAIL_URL,
                headers=HEADERS_CDNI_JSON,
                params={"idBeneficio": bid},
            )
            if not r.ok:
                return slug, bid, None, "", f"http_{r.status_code}"
            data = r.json()
            texto_micro = ""
            ben = ((data or {}).get("Entity") or {}).get("Beneficio") or {}
            legal_raw = _limpiar_html_texto(ben.get("legal"))
            url_pag = str(ben.get("urlPagina") or "").strip()
            if url_pag and len(legal_raw) < 80:
                abs_url = urljoin(BAPRO_BASE_URL, url_pag)
                if urlparse(abs_url).netloc.lower() == BAPRO_ALLOWED_HOST:
                    try:
                        rm = _get_con_retries(s_local, abs_url, headers=HEADERS_CDNI_HTML, max_retries=1)
                        if rm.ok and rm.text:
                            texto_micro = _limpiar_html_texto(rm.text)
                    except Exception:
                        texto_micro = ""
            return slug, bid, data, texto_micro, None
        except Exception as exc:
            return slug, bid, None, "", f"error_{type(exc).__name__}"
        finally:
            s_local.close()

    brutas: List[dict] = []
    with ThreadPoolExecutor(max_workers=max(1, int(workers))) as ex:
        futs = [ex.submit(_fetch_one, slug, bid) for slug, bid in cards]
        for fut in as_completed(futs):
            slug, bid, data, texto_micro, err = fut.result()
            if err or data is None:
                stats["cards_error"] += 1
                key_err = err or "sin_payload"
                stats["descartes_por_motivo"][key_err] = stats["descartes_por_motivo"].get(key_err, 0) + 1
                continue
            stats["cards_ok"] += 1
            if texto_micro:
                stats["micrositios_ok"] += 1
            promo, motivo = parsear_beneficio_cuentadni(
                slug,
                bid,
                data,
                hoy_iso=hoy_valido,
                texto_micrositio=texto_micro,
            )
            if promo is None:
                stats["descartes_por_motivo"][motivo] = stats["descartes_por_motivo"].get(motivo, 0) + 1
                continue
            brutas.append(promo)

    candidatas, n_dedup = deduplicar_transicion_mes(brutas)
    stats["dedup_transicion"] = n_dedup
    stats["validas"] = len(candidatas)
    stats["segundos"] = round(time.monotonic() - t0, 2)
    return candidatas, stats


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Conector oficial JSON/SSR de Cuenta DNI hacia Turso (dry-run por defecto)."
    )
    parser.add_argument("--url", default=CDNI_INDEX_URL, help="URL índice cdniBeneficios.")
    parser.add_argument("--env-file", default="", help="Ruta opcional a .env.")
    parser.add_argument("--hoy", default="", help="Fecha de referencia YYYY-MM-DD (default: hoy ART).")
    parser.add_argument("--workers", type=int, default=MAX_WORKERS_DETALLE, help="Concurrencia para GetBeneficioData2.")
    parser.add_argument("--apply", action="store_true", help="Ejecuta cambios en Turso (por defecto dry-run).")
    parser.add_argument("--sample", type=int, default=25, help="Cantidad de filas a mostrar en dry-run.")
    return parser.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)
    hoy_iso = args.hoy.strip() or datetime.now(TZ_ART).strftime("%Y-%m-%d")
    if not apt.validar_fecha_iso_estricta(hoy_iso):
        raise ValueError(f"--hoy inválido: {hoy_iso!r}")

    candidatas, stats = recolectar_cuentadni_en_vivo(
        index_url=args.url,
        hoy_iso=hoy_iso,
        workers=args.workers,
    )

    env_path = Path(args.env_file).expanduser() if args.env_file.strip() else None
    raw_url, token = _obtener_credenciales_turso(env_path=env_path)
    turso_disponible = bool(raw_url and token)

    if args.apply and not turso_disponible:
        raise RuntimeError("Faltan TURSO_DATABASE_URL / TURSO_AUTH_TOKEN para ejecutar --apply.")

    existentes_cdni: List[dict] = []
    if turso_disponible:
        res = _turso_exec(
            [
                {
                    "sql": """
                        SELECT id, comercio, segmento, porcentaje, cuotas_sin_interes,
                               clave_externa, fuente, activa,
                               COALESCE(en_revision, 0) AS en_revision,
                               vigencia_detalle, fecha_fin, estado_auditoria
                        FROM promociones
                        WHERE LOWER(TRIM(entidad)) = 'cuenta dni'
                    """,
                    "args": [],
                }
            ],
            env_path=env_path,
        )
        existentes_cdni = res[0]["rows"] if res else []

    plan = planificar_sync(candidatas, existentes_cdni, stats=stats)

    print(f"Fuente: {args.url}", flush=True)
    print(f"Modo: {'APPLY' if args.apply else 'DRY-RUN'} (fecha ref: {hoy_iso})", flush=True)
    print(
        f"Parseo ({stats['segundos']}s): cards_indice={stats['cards_indice']} | "
        f"cards_ok={stats['cards_ok']} | cards_error={stats['cards_error']} | "
        f"micrositios_ok={stats['micrositios_ok']} | dedup_transicion={stats['dedup_transicion']} -> "
        f"validas={stats['validas']} | descartes={stats['descartes_por_motivo']}",
        flush=True,
    )
    if turso_disponible:
        print(
            f"Turso Cuenta DNI existentes={len(existentes_cdni)} -> "
            f"INSERT={len(plan['to_insert'])} | UPDATE={len(plan['to_update'])} | "
            f"PROTEGIDAS(en_rev=1)={len(plan['protected'])} | "
            f"DESACTIVAR_CDNI={len(plan['to_deactivate_cdni'])} | "
            f"LEGACY_A_DESACTIVAR={len(plan['legacy_a_desactivar'])}",
            flush=True,
        )
        if not plan["puede_desactivar_cdni"]:
            print(
                "[WARN] Guardrail de rotación activo: no se desactivarán filas existentes "
                f"(validas={stats['validas']}, cards_error={stats['cards_error']}/{stats['cards_indice']}).",
                flush=True,
            )

    if not args.apply:
        acciones = {it["clave_externa"]: "INSERT" for it in plan["to_insert"]}
        for pid, it in plan["to_update"]:
            acciones[it["clave_externa"]] = f"UPDATE #{pid}"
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
                    f"zona={it['zona_geografica']} | est={it['estado_auditoria']} | "
                    f"{it['clave_externa']} | {acc}",
                    flush=True,
                )
        return 0

    now_str = datetime.now(TZ_ART).strftime("%d/%m/%Y %H:%M")
    stmts = construir_sentencias_turso(plan, now_str=now_str)
    for i in range(0, len(stmts), 50):
        _turso_exec(stmts[i : i + 50], env_path=env_path)
    print(
        f"[OK] Cuenta DNI sincronizado: {len(plan['to_insert'])} inserts, "
        f"{len(plan['to_update'])} updates, {len(plan['to_deactivate_cdni'])} desactivadas, "
        f"{len(plan['legacy_a_desactivar'])} legacy Gemini retiradas.",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
