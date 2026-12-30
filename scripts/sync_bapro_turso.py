#!/usr/bin/env python3
"""
Conector oficial de beneficios de Tarjetas de Banco Provincia
(`https://www.bancoprovincia.com.ar/mvc/Beneficios/` -> fichas `/mvc/banca-personal/*`
y `/web/electro`) hacia Turso.

Regla explícita anti-duplicación con Cuenta DNI:
  - Excluye en el índice cualquier enlace a `/cuentadni/` o `cdniBeneficios`
    (que se ingesta por separado bajo la entidad `Cuenta DNI`).
  - Excluye a nivel de ficha cualquier promoción exclusiva de Cuenta DNI
    (menciona Cuenta DNI sin mencionar tarjetas de crédito/débito).
  - Conserva beneficios propios de tarjetas de crédito/débito Banco Provincia
    (aunque permitan pago con tarjeta digitalizada en Cuenta DNI/NFC).
  - En dry-run verifica explícitamente 0 colisiones contra las filas activas
    de `Cuenta DNI` en Turso.

Modo seguro:
  - Dry-run por defecto (NO escribe en Turso sin `--apply`).
  - Nunca ejecuta DELETE ni desactiva verificación TLS.
  - Respeta `COALESCE(en_revision, 0) = 0` y campos curados en UPDATE.
  - Nunca inventa topes ni fechas de vigencia.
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
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import actualizar_promos_turso as apt  # noqa: E402

BAPRO_BENEFICIOS_INDEX_URL = "https://www.bancoprovincia.com.ar/mvc/Beneficios/"
BAPRO_BASE_URL = "https://www.bancoprovincia.com.ar"
HTTP_TIMEOUT_SECONDS = 15.0
MAX_WORKERS_FICHAS = 8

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

_RE_HASTA_ISO = re.compile(r"(\bHasta\s+)(\d{4}-\d{2}-\d{2})\b", flags=re.IGNORECASE)
_RE_FECHA_ES = re.compile(
    r"(?:hasta\s+el|al)\s+(\d{1,2})\s+de\s+([a-záéíóú]+)(?:\s+(?:de|del))?\s+(\d{4})",
    flags=re.IGNORECASE,
)
_RE_FECHA_NUM = re.compile(
    r"(?:hasta\s+el|al)\s+(\d{1,2})/(\d{1,2})/(\d{4})",
    flags=re.IGNORECASE,
)
_RE_TOPE_BAPRO = re.compile(
    r"tope(?:\s+de\s+(?:reintegro|devoluci[oó]n))?[^$\n]{0,30}?\$\s*(?:pesos\s*)?([\d.]+)",
    flags=re.IGNORECASE,
)

# Mapa canónico (estrictamente dentro de apt.RUBROS_VALIDOS) + comercio legible por slug oficial
_SLUG_METADATA_BAPRO: Dict[str, Tuple[str, str]] = {
    "decathlon": ("Decathlon", "Deportes y Calzado"),
    "casa_de_deportes": ("Casas de Deportes adheridas", "Deportes y Calzado"),
    "marcas_indumentaria": ("Indumentaria adherida", "Indumentaria y Shoppings"),
    "farmacias_perfumerias": ("Farmacias y Perfumerías adheridas", "Farmacias y Perfumerías"),
    "centro_estetica": ("Centros de Estética adheridos", "Farmacias y Perfumerías"),
    "opticas": ("Ópticas adheridas", "Farmacias y Perfumerías"),
    "servicios_salud": ("Servicios de Salud adheridos", "Farmacias y Perfumerías"),
    "especial_gastronomia": ("Gastronomía adherida", "Gastronomía"),
    "delivery": ("Delivery adheridos", "Gastronomía"),
    "confiterias_panaderias_y_chocolaterias": ("Confiterías, Panaderías y Chocolaterías", "Gastronomía"),
    "vinotecas": ("Vinotecas adheridas", "Gastronomía"),
    "beneficio_construccion": ("Construcción adherida", "Hogar y Construcción"),
    "regular_pinturerias": ("Pinturerías adheridas", "Hogar y Construcción"),
    "viveros": ("Viveros adheridos", "Hogar y Construcción"),
    "electro": ("Electro y Tecnología adheridos", "Electro y Tecnología"),
    "beneficios_librerias": ("Librerías adheridas", "Cines, Librerías y Ocio"),
    "jugueterias_art_libreria": ("Jugueterías y Librerías adheridas", "Jugueterías"),
    "shows_en_mardel": ("Shows en Mar del Plata", "Cines, Librerías y Ocio"),
    "casas_de_musica": ("Casas de Música adheridas", "Cines, Librerías y Ocio"),
    "petshop": ("Pet Shop y Veterinarias adheridas", "Mascotas"),
    "beneficio_siglo_21": ("Universidad Siglo 21", "Educación"),
    "hoteles": ("Hoteles adheridos", "Turismo"),
    "balnearios": ("Balnearios adheridos", "Turismo"),
    "omnibus": ("Ómnibus de larga distancia", "Turismo"),
    "turismo": ("Rentcars", "Turismo"),
    "automotores": ("Automotores y Servicios adheridos", "Transporte y Movilidad"),
    "bicicleterias": ("Bicicleterías adheridas", "Deportes y Calzado"),
    "gimnasios": ("Gimnasios adheridos", "Deportes y Calzado"),
    "sustentabilidad": ("Comercios Sustentables adheridos", "Hogar y Construcción"),
}


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", apt.normalizar_clave(s or ""))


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


def es_url_excluida_indice_bapro(href: str) -> bool:
    """Excluye enlaces de Cuenta DNI, sitios externos (Visa/Master/Provincia Compras) y PDFs."""
    low = str(href or "").strip().lower()
    if not low:
        return True
    if any(k in low for k in ("cuentadni", "cdnibeneficios", "provinciacompras", "mastercard.com", "visa.com", "/cdn/get/", "searchbeneficio")):
        return True
    return not ("/mvc/banca-personal/" in low or "/mvc/web/" in low or low.rstrip("/").endswith("/web/electro"))


def es_promo_exclusiva_cuenta_dni(url: str, texto: str) -> bool:
    """
    Regla determinística anti-duplicación con Cuenta DNI:
      - True si la URL apunta a Cuenta DNI (`cuentadni` / `cdnibeneficios`).
      - True si el texto menciona `Cuenta DNI` y NO menciona `tarjeta` de crédito/débito
        (o declara 'exclusivo Cuenta DNI' / 'solo con Cuenta DNI' sin tarjetas).
      - False si es beneficio de tarjetas Visa/Mastercard Banco Provincia (aunque permita
        pago con la tarjeta digitalizada en Cuenta DNI/NFC).
    """
    u_low = str(url or "").lower()
    if "cuentadni" in u_low or "cdnibeneficios" in u_low:
        return True
    txt_norm = apt.normalizar_clave(texto or "")
    if not txt_norm:
        return False
    menciona_cdni = "cuenta dni" in txt_norm or "cuentadni" in txt_norm
    if not menciona_cdni:
        return False
    menciona_tarjetas = bool(
        re.search(r"\btarjetas?\s+de\s+(?:credito|debito)\b|\bvisa\b|\bmastercard\b", txt_norm)
    )
    if not menciona_tarjetas:
        return True
    if re.search(r"\b(?:exclusivo|solo|unicamente)\s+(?:con\s+|para\s+)?cuenta\s*dni\b", txt_norm):
        return True
    return False


def extraer_urls_fichas_indice(html_indice: str, base_url: str = BAPRO_BASE_URL) -> List[str]:
    """Extrae y deduplica las URLs de fichas propias de tarjetas Banco Provincia desde `/mvc/Beneficios/`."""
    soup = BeautifulSoup(html_indice or "", "html.parser")
    urls: List[str] = []
    vistas: set[str] = set()
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if es_url_excluida_indice_bapro(href):
            continue
        full = urljoin(base_url, href)
        norm_u = full.rstrip("/").lower()
        if norm_u not in vistas:
            vistas.add(norm_u)
            urls.append(full)
    return urls


def _extraer_texto_ficha(html: str) -> Tuple[str, str]:
    """Devuelve (texto_cabecera, texto_legales) limpios sin boilerplate de modales."""
    soup = BeautifulSoup(html or "", "html.parser")
    for t in soup(["script", "style", "nav", "footer", "header"]):
        t.decompose()
    full_txt = re.sub(r"\s+", " ", soup.get_text(" | ", strip=True))
    # El HTML de Banco Provincia inserta un span accesible "Pesos" entre "$" y el monto
    full_txt = re.sub(r"\$\s*\|\s*Pesos\s*\|\s*", "$ ", full_txt, flags=re.IGNORECASE)
    cut = full_txt.find("AVISO | Estás por abandonar")
    if cut > 0:
        full_txt = full_txt[:cut]
    # Quitar prefijo institucional repetido
    full_txt = re.sub(r"^Banco de la Provincia de Buenos Aires\s*\|\s*", "", full_txt).strip()

    m_cft = re.search(r"\(\*\)\s*CFTNA|PROMOCI[OÓ]N\s+V[ÁA]LIDA", full_txt, flags=re.IGNORECASE)
    if m_cft:
        return full_txt[: m_cft.start()].strip(" |"), full_txt[m_cft.start() :].strip(" |")
    return full_txt, ""


def _extraer_fecha_fin_bapro(texto: str) -> str:
    txt = " ".join(str(texto or "").split())
    if not txt:
        return ""
    candidatas: List[str] = []
    for m in _RE_FECHA_ES.finditer(txt):
        d, mes_s, y = int(m.group(1)), apt.normalizar_clave(m.group(2)), int(m.group(3))
        mes_i = _MESES_ES.get(mes_s)
        if not mes_i:
            continue
        try:
            iso = date(y, mes_i, d).isoformat()
            if apt.validar_fecha_iso_estricta(iso):
                candidatas.append(iso)
        except ValueError:
            continue
    for m in _RE_FECHA_NUM.finditer(txt):
        d, mes_i, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        try:
            iso = date(y, mes_i, d).isoformat()
            if apt.validar_fecha_iso_estricta(iso):
                candidatas.append(iso)
        except ValueError:
            continue
    return max(candidatas) if candidatas else ""


_ORDEN_DIAS_BAPRO = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"]
_DIAS_IDX_BAPRO = {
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


def _extraer_dias_bapro(texto: str) -> str:
    low = apt.normalizar_clave(texto or "")
    if not low:
        return "Todos los días"
    if "todos los dias" in low:
        return "Todos los días"
    m_rango = re.search(
        r"\b(lunes|martes|miercoles|jueves|viernes|sabados?|domingos?)\s+a\s+"
        r"(lunes|martes|miercoles|jueves|viernes|sabados?|domingos?)\b",
        low,
    )
    if m_rango:
        d1 = _DIAS_IDX_BAPRO[m_rango.group(1)]
        d2 = _DIAS_IDX_BAPRO[m_rango.group(2)]
        idxs: List[int] = []
        cur = d1
        for _ in range(7):
            idxs.append(cur)
            if cur == d2:
                break
            cur = (cur + 1) % 7
        if len(idxs) == 7:
            return "Todos los días"
        return ", ".join(_ORDEN_DIAS_BAPRO[i] for i in sorted(set(idxs)))

    encontrados = {idx for tok, idx in _DIAS_IDX_BAPRO.items() if re.search(rf"\b{tok}\b", low)}
    if not encontrados or len(encontrados) == 7:
        return "Todos los días"
    return ", ".join(_ORDEN_DIAS_BAPRO[i] for i in sorted(encontrados))


def _extraer_tope_bapro(cabecera: str, legales: str, porcentaje: int, cuotas: int) -> Tuple[int, str]:
    if porcentaje == 0 and cuotas > 0:
        return 0, "Sin tope"
    for txt in (cabecera, legales):
        if not txt:
            continue
        m = _RE_TOPE_BAPRO.search(txt)
        if m:
            num = m.group(1).replace(".", "")
            if num.isdigit():
                val = int(num)
                if not apt.es_tope_anomalo(val)[0] and val < apt.TOPE_REINTEGRO_ANOMALO_UMBRAL:
                    ventana = apt.normalizar_clave(txt[m.start() : min(len(txt), m.end() + 60)])
                    if "transaccion" in ventana or "compra" in ventana:
                        return val, "Por transacción"
                    if "seman" in ventana:
                        return val, "Por semana"
                    return val, "Por mes"
        if apt._menciona_sin_tope(txt):
            return 0, "Sin tope"
    return 0, "Consultar"


def _extraer_cuotas_sin_interes_bapro(texto: str) -> int:
    """Extrae el máximo de cuotas SIN interés ignorando bloques 'cuotas fijas (**)' con interés."""
    cuotas = 0
    for m in re.finditer(
        r"(?:solo|hasta)?\s*([\d,\sy|]{1,20})\s*cuotas?\s+(?:fijas\s+)?sin\s+inter[eé]s",
        texto,
        flags=re.IGNORECASE,
    ):
        nums = [int(n) for n in re.findall(r"\b(\d{1,2})\b", m.group(1))]
        validos = [n for n in nums if 1 <= n <= 36]
        if validos:
            cuotas = max(cuotas, max(validos))
    return cuotas


def _extraer_porcentaje_bapro(texto: str) -> int:
    # Evitar tasas financieras 0,00%
    limpio = re.sub(r"\d+[.,]\d+\s*%", " ", texto)
    pcts = [int(n) for n in re.findall(r"(?<!\d)(\d{1,2})\s*%", limpio) if 0 < int(n) <= 80]
    return max(pcts) if pcts else 0


def _inferir_segmento_bapro(cabecera: str, legales: str) -> str:
    blob = apt.normalizar_clave(f"{cabecera} {legales}")
    if "paquetes logros" in blob or "signature" in blob and "black" in blob:
        return "Black / Signature / Platinum"
    if "jubilados" in blob:
        return "Jubilados y Pensionados"
    return "Cartera General"


_LOCALIDADES_EXPLICITAS_BAPRO: Tuple[Tuple[re.Pattern, str], ...] = (
    (re.compile(r"\b(?:mar\s+del\s+plata|mardel)\b", re.I), "Mar del Plata"),
    (re.compile(r"\bpinamar\b", re.I), "Pinamar"),
    (re.compile(r"\bvilla\s+gesell\b", re.I), "Villa Gesell"),
    (re.compile(r"\bcaril[oó]\b", re.I), "Cariló"),
    (re.compile(r"\bmiramar\b", re.I), "Miramar"),
    (re.compile(r"\bnecochea\b", re.I), "Necochea"),
    (re.compile(r"\bmonte\s+hermoso\b", re.I), "Monte Hermoso"),
    (re.compile(r"\bpartido\s+de\s+la\s+costa\b", re.I), "Partido de la Costa"),
    (re.compile(r"\bcosta\s+atl[aá]ntica\b", re.I), "Costa Atlántica"),
)


def _inferir_zona_geografica_bapro(slug: str, comercio: str, cabecera: str) -> str:
    """Devuelve la localidad explícita compatible con `coincide_zona_jerarquica` o 'Todo el país'."""
    fuente = f"{slug.replace('_', ' ')} {comercio} {cabecera}"
    for patron, etiqueta in _LOCALIDADES_EXPLICITAS_BAPRO:
        if patron.search(fuente):
            return etiqueta
    return "Todo el país"


def _inferir_comercio_y_rubro_bapro(slug: str, cabecera: str) -> Tuple[str, str]:
    slug_low = slug.strip().lower()
    if slug_low in _SLUG_METADATA_BAPRO:
        comercio, rubro = _SLUG_METADATA_BAPRO[slug_low]
        # Si la cabecera nombra un comercio específico tipo "En Rentcars" / "En Decathlon"
        m_en = re.search(r"\bEn\s+([A-ZÁÉÍÓÚÑ][A-Za-zÁÉÍÓÚÑ0-9 &'-]{2,35})", cabecera)
        if slug_low == "turismo" and m_en and "rentcars" in m_en.group(1).lower():
            comercio = "Rentcars"
        if rubro in ("Cine", "Librería"):
            rubro = "Cines, Librerías y Ocio"
        return comercio, rubro if rubro in apt.RUBROS_VALIDOS else "Otros"

    com_fb = slug.replace("_", " ").replace("-", " ").strip().title()
    rubro_fb = apt.normalizar_rubro(apt._inferir_rubro_modo(f"{com_fb} {cabecera}"))
    if rubro_fb in ("Cine", "Librería"):
        rubro_fb = "Cines, Librerías y Ocio"
    return com_fb, rubro_fb if rubro_fb in apt.RUBROS_VALIDOS else "Otros"


def _dividir_subbloques_bapro(cabecera: str) -> List[Tuple[str, str, str]]:
    """
    Divide una ficha en sub-beneficios limpios [(sub_id, texto_subbloque, medio_pago_override)].
    Descarta bloques exclusivos de 'cuotas fijas (**)' sin interés=0.
    """
    txt = str(cabecera or "").strip()
    if not txt:
        return []

    # Caso especial tarjetas diferenciadas (ej. delivery: Mastercard 25% vs Visa 20%,
    # o shows_en_mardel: bloque general 12c + Mastercard 9c + Visa 6c)
    m_mc_card = re.search(r"Tarjetas de cr[eé]dito Mastercard(?!\s*(?:y\s*/\s*o|o)\s*Visa)", txt, re.I)
    m_vi_card = re.search(r"Tarjetas de cr[eé]dito Visa(?!\s*(?:y\s*/\s*o|o)\s*Mastercard)", txt, re.I)
    if m_mc_card and m_vi_card:
        idx_mc = m_mc_card.start()
        idx_vi = m_vi_card.start()
        prefijo = txt[: min(idx_mc, idx_vi)].strip(" |")
        prefijo_tiene_beneficio = (
            _extraer_porcentaje_bapro(prefijo) > 0
            or _extraer_cuotas_sin_interes_bapro(prefijo) > 0
        )
        salida_tarj: List[Tuple[str, str, str]] = []
        if prefijo_tiene_beneficio:
            salida_tarj.append(("b1", prefijo, ""))
            if idx_mc < idx_vi:
                b_mc = txt[idx_mc:idx_vi].strip(" |")
                b_vi = txt[idx_vi:].strip(" |")
            else:
                b_vi = txt[idx_vi:idx_mc].strip(" |")
                b_mc = txt[idx_mc:].strip(" |")
        else:
            if idx_mc < idx_vi:
                b_mc = f"{prefijo} | {txt[idx_mc:idx_vi].strip(' |')}"
                b_vi = f"{prefijo} | {txt[idx_vi:].strip(' |')}"
            else:
                b_vi = f"{prefijo} | {txt[idx_vi:idx_mc].strip(' |')}"
                b_mc = f"{prefijo} | {txt[idx_mc:].strip(' |')}"
        for sid, blk, mp in (
            ("mastercard", b_mc, "Tarjeta de Crédito Mastercard Banco Provincia"),
            ("visa", b_vi, "Tarjeta de Crédito Visa Banco Provincia"),
        ):
            if _extraer_porcentaje_bapro(blk) > 0 or _extraer_cuotas_sin_interes_bapro(blk) > 0:
                salida_tarj.append((sid, blk, mp))
        if salida_tarj:
            return salida_tarj

    # Caso bloques numerados (1) y (2) (ej. marcas_indumentaria, farmacias_perfumerias, construccion)
    if "(1)" in txt and "(2)" in txt:
        partes = re.split(r"(?=Todos los (?:d[ií]as|lunes|martes|mi[eé]rcoles|jueves|viernes|s[aá]bados|domingos)|Solo\s+\d+\s+cuotas)", txt, flags=re.I)
        bloques: List[Tuple[str, str, str]] = []
        for p in partes:
            p_clean = p.strip(" |")
            if not p_clean:
                continue
            # Descartar "cuotas fijas (**)" que NO son sin interés
            if re.search(r"cuotas\s+fijas\s*\(\*\*\)", p_clean, re.I) and not re.search(r"sin\s+inter[eé]s", p_clean, re.I):
                continue
            if _extraer_porcentaje_bapro(p_clean) > 0 or _extraer_cuotas_sin_interes_bapro(p_clean) > 0:
                bloques.append((f"b{len(bloques) + 1}", p_clean, ""))
        if bloques:
            return bloques

    # Bloque único: quitar cola de "Solo 12 cuotas fijas (**)" si coexiste con beneficio sin interés
    sin_fijas = re.split(r"\|\s*Solo\s*\|\s*\d+\s*\|\s*cuotas\s+fijas\s*\(\*\*\)", txt, maxsplit=1, flags=re.I)[0]
    if _extraer_porcentaje_bapro(sin_fijas) > 0 or _extraer_cuotas_sin_interes_bapro(sin_fijas) > 0:
        return [("b1", sin_fijas, "")]
    return []


def parsear_ficha_bapro(
    url_final: str,
    html: str,
    hoy_iso: str,
) -> Tuple[List[dict], str]:
    """
    Parsea una ficha `/mvc/web/<slug>` de Banco Provincia.
    Devuelve (lista_promos_validas, motivo_descarte_si_vacia).
    """
    hoy_valido = apt.validar_fecha_iso_estricta(hoy_iso)
    if not hoy_valido:
        raise ValueError(f"hoy_iso inválido: {hoy_iso!r}")

    cabecera, legales = _extraer_texto_ficha(html)
    texto_total = f"{cabecera} {legales}".strip()
    if not texto_total or len(texto_total) < 180:
        return [], "ficha_indice_o_vacia"

    if es_promo_exclusiva_cuenta_dni(url_final, texto_total):
        return [], "exclusiva_cuenta_dni"

    fecha_fin = _extraer_fecha_fin_bapro(legales) or _extraer_fecha_fin_bapro(cabecera)
    if fecha_fin and fecha_fin < hoy_valido:
        return [], "vencida"

    slug = url_final.rstrip("/").split("/")[-1].strip() or "promo"
    comercio, rubro = _inferir_comercio_y_rubro_bapro(slug, cabecera)
    zona_geografica = _inferir_zona_geografica_bapro(slug, comercio, cabecera)
    segmento = _inferir_segmento_bapro(cabecera, legales)
    subbloques = _dividir_subbloques_bapro(cabecera)
    if not subbloques:
        return [], "sin_beneficio_sin_interes"

    promos: List[dict] = []
    for sub_id, blk, mp_override in subbloques:
        porcentaje = _extraer_porcentaje_bapro(blk)
        cuotas = _extraer_cuotas_sin_interes_bapro(blk)
        if porcentaje <= 0 and cuotas <= 0:
            continue

        dias_semana = _extraer_dias_bapro(blk) if re.search(r"lunes|martes|mi[eé]rcoles|jueves|viernes|s[aá]bado|domingo|todos los d", blk, re.I) else _extraer_dias_bapro(cabecera)
        tope, freq = _extraer_tope_bapro(blk, legales, porcentaje=porcentaje, cuotas=cuotas)
        medio_pago = mp_override or "Tarjetas de Crédito Visa / Mastercard Banco Provincia"

        partes_vig: List[str] = []
        if porcentaje > 0 and cuotas > 0:
            partes_vig.append(f"{porcentaje}% de ahorro y hasta {cuotas} cuotas sin interés")
        elif porcentaje > 0:
            partes_vig.append(f"{porcentaje}% de ahorro")
        elif cuotas > 0:
            partes_vig.append(f"Hasta {cuotas} cuotas sin interés")
        if mp_override:
            partes_vig.append("Mastercard" if "mastercard" in mp_override.lower() else "Visa")
        if tope > 0:
            partes_vig.append(f"Tope ${tope:,}".replace(",", ".") + f" ({freq.lower()})")
        elif freq == "Sin tope":
            partes_vig.append("Sin tope")
        if fecha_fin:
            partes_vig.append(f"Hasta {fecha_fin}")
        vigencia_detalle = " · ".join(partes_vig)[:260]

        solo_cuotas = porcentaje == 0 and cuotas > 0
        if (tope > 0 or freq == "Sin tope" or solo_cuotas) and fecha_fin:
            estado_auditoria = "Verificada"
        elif tope > 0 or freq == "Sin tope" or solo_cuotas or fecha_fin:
            estado_auditoria = "Verificada_parcial"
        else:
            estado_auditoria = "Pendiente_verificacion"

        clave_externa = f"bapro:{slug.lower()}:{sub_id}"

        promo_raw = {
            "entidad": "Banco Provincia",
            "tipo_entidad": "Banco",
            "segmento": segmento,
            "rubro": rubro,
            "comercio": comercio,
            "dias_semana": dias_semana,
            "porcentaje": porcentaje,
            "tope_reintegro": tope,
            "frecuencia_tope": freq,
            "medio_pago": medio_pago,
            "cuotas_sin_interes": cuotas,
            "vigencia_detalle": vigencia_detalle,
            "fuente": "Portal Banco Provincia",
            "zona_geografica": zona_geografica,
            "canal_valido": "Presencial y tienda online oficial",
            "rail_pago": medio_pago,
            "url_fuente": url_final,
            "fecha_fin": fecha_fin,
            "estado_auditoria": estado_auditoria,
            "clave_externa": clave_externa,
            "en_revision": 0,
        }

        saneada, _ = apt.sanear_promo_antes_de_turso(promo_raw)
        pct_ok, _, _ = apt.validar_porcentaje_vs_vigencia_detalle(saneada)
        es_tope_anom, _ = apt.es_tope_anomalo(saneada.get("tope_reintegro", 0))
        if (not pct_ok) or es_tope_anom or saneada.get("rubro") not in apt.RUBROS_VALIDOS:
            continue
        promos.append(saneada)

    if not promos:
        return [], "descartada_guardrail"
    return promos, ""


def detectar_colisiones_cuenta_dni(
    candidatas_bapro: Sequence[dict],
    activas_cuenta_dni: Sequence[dict],
) -> List[Dict[str, Any]]:
    """
    Verifica que ninguna candidata de Banco Provincia colisione con las filas activas
    de `Cuenta DNI` (por clave_externa, URL `cuentadni`, o firma idéntica de comercio+%+días).
    """
    claves_cdni = {
        str(r.get("clave_externa") or "").strip().lower()
        for r in activas_cuenta_dni
        if str(r.get("clave_externa") or "").strip()
    }
    firmas_cdni = {
        (
            _norm(str(r.get("comercio") or "")),
            int(round(float(r.get("porcentaje") or 0))),
            _norm(str(r.get("dias_semana") or "")),
        ): int(r.get("id") or 0)
        for r in activas_cuenta_dni
    }

    colisiones: List[Dict[str, Any]] = []
    for p in candidatas_bapro:
        ce = str(p.get("clave_externa") or "").strip().lower()
        if ce and ce in claves_cdni:
            colisiones.append({"motivo": "clave_externa", "candidata": p["clave_externa"]})
            continue
        if es_promo_exclusiva_cuenta_dni(p.get("url_fuente", ""), p.get("vigencia_detalle", "")):
            colisiones.append({"motivo": "exclusiva_cuenta_dni", "candidata": p["clave_externa"]})
            continue
        firma = (
            _norm(p["comercio"]),
            int(p["porcentaje"]),
            _norm(p["dias_semana"]),
        )
        if p["porcentaje"] > 0 and firma in firmas_cdni:
            colisiones.append(
                {
                    "motivo": "firma_identica_cuenta_dni",
                    "candidata": p["clave_externa"],
                    "cuenta_dni_id": firmas_cdni[firma],
                }
            )
    return colisiones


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
    """Clasifica candidatas de Banco Provincia en (to_insert, to_update, protected)."""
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
    """Construye INSERT/UPDATE parametrizados con en_revision=0 y protección de curados."""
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
                    SET tipo_entidad = 'Banco',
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


def recolectar_bapro_en_vivo(
    index_url: str = BAPRO_BENEFICIOS_INDEX_URL,
    hoy_iso: str = "",
) -> Tuple[List[dict], Dict[str, Any]]:
    """Descarga `/mvc/Beneficios/` y sus fichas oficiales de tarjetas en paralelo."""
    hoy_valido = apt.validar_fecha_iso_estricta(hoy_iso) or datetime.now(apt.TZ_AR).strftime("%Y-%m-%d")
    r_idx = requests.get(index_url, headers=apt.HEADERS_HTTP, timeout=HTTP_TIMEOUT_SECONDS)
    r_idx.raise_for_status()
    urls = extraer_urls_fichas_indice(r_idx.text)

    stats: Dict[str, Any] = {
        "fichas_indice": len(urls),
        "fichas_ok": 0,
        "fichas_error": 0,
        "validas": 0,
        "descartes_por_motivo": {},
    }

    def _fetch_one(u: str) -> Tuple[str, Optional[str], Optional[str]]:
        try:
            r = requests.get(u, headers=apt.HEADERS_HTTP, timeout=HTTP_TIMEOUT_SECONDS, allow_redirects=True)
            if not r.ok:
                return u, None, f"http_{r.status_code}"
            return r.url, r.text, None
        except Exception as exc:
            return u, None, f"error_{type(exc).__name__}"

    candidatas: List[dict] = []
    vistas_clave: set[str] = set()
    vistas_url: set[str] = set()

    with ThreadPoolExecutor(max_workers=MAX_WORKERS_FICHAS) as ex:
        futs = [ex.submit(_fetch_one, u) for u in urls]
        for fut in as_completed(futs):
            url_final, html, err = fut.result()
            if err or html is None:
                stats["fichas_error"] += 1
                stats["descartes_por_motivo"][err or "sin_html"] = (
                    stats["descartes_por_motivo"].get(err or "sin_html", 0) + 1
                )
                continue
            norm_u = url_final.rstrip("/").lower()
            if norm_u in vistas_url:
                continue
            vistas_url.add(norm_u)
            stats["fichas_ok"] += 1

            promos_ficha, motivo = parsear_ficha_bapro(url_final, html, hoy_iso=hoy_valido)
            if not promos_ficha:
                stats["descartes_por_motivo"][motivo] = stats["descartes_por_motivo"].get(motivo, 0) + 1
                continue
            for p in promos_ficha:
                if p["clave_externa"] in vistas_clave:
                    continue
                vistas_clave.add(p["clave_externa"])
                candidatas.append(p)

    candidatas.sort(key=lambda x: x["clave_externa"])
    stats["validas"] = len(candidatas)
    return candidatas, stats


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Conector oficial de Tarjetas Banco Provincia hacia Turso (dry-run por defecto)."
    )
    parser.add_argument("--url", default=BAPRO_BENEFICIOS_INDEX_URL, help="URL índice /mvc/Beneficios/.")
    parser.add_argument("--env-file", default="", help="Ruta opcional a .env.")
    parser.add_argument("--hoy", default="", help="Fecha de referencia YYYY-MM-DD (default: hoy ART).")
    parser.add_argument("--apply", action="store_true", help="Ejecuta INSERT/UPDATE en Turso (por defecto dry-run).")
    parser.add_argument("--sample", type=int, default=25, help="Cantidad de filas a mostrar en dry-run.")
    return parser.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)
    hoy_iso = args.hoy.strip() or datetime.now(apt.TZ_AR).strftime("%Y-%m-%d")
    if not apt.validar_fecha_iso_estricta(hoy_iso):
        raise ValueError(f"--hoy inválido: {hoy_iso!r}")

    candidatas, stats = recolectar_bapro_en_vivo(index_url=args.url, hoy_iso=hoy_iso)

    env_path = Path(args.env_file).expanduser() if args.env_file.strip() else None
    raw_url, token = _obtener_credenciales_turso(env_path=env_path)
    turso_disponible = bool(raw_url and token)

    if args.apply and not turso_disponible:
        raise RuntimeError("Faltan TURSO_DATABASE_URL / TURSO_AUTH_TOKEN para ejecutar --apply.")

    existing_bapro: List[dict] = []
    activas_cdni: List[dict] = []
    if turso_disponible:
        res = _turso_exec(
            [
                {
                    "sql": """
                        SELECT id, comercio, segmento, porcentaje, cuotas_sin_interes,
                               clave_externa, activa, COALESCE(en_revision, 0) AS en_revision,
                               vigencia_detalle, fecha_fin, estado_auditoria
                        FROM promociones
                        WHERE LOWER(TRIM(entidad)) = 'banco provincia'
                    """,
                    "args": [],
                },
                {
                    "sql": """
                        SELECT id, comercio, porcentaje, dias_semana, clave_externa
                        FROM promociones
                        WHERE LOWER(TRIM(entidad)) = 'cuenta dni'
                          AND COALESCE(activa, 0) = 1
                    """,
                    "args": [],
                },
            ],
            env_path=env_path,
        )
        existing_bapro = res[0]["rows"] if len(res) > 0 else []
        activas_cdni = res[1]["rows"] if len(res) > 1 else []

    colisiones_cdni = detectar_colisiones_cuenta_dni(candidatas, activas_cdni)
    to_insert, to_update, protected = planificar_sync(candidatas, existing_bapro)

    print(f"Fuente: {args.url}")
    print(f"Modo: {'APPLY' if args.apply else 'DRY-RUN'} (fecha ref: {hoy_iso})")
    print(
        f"Parseo: fichas_indice={stats['fichas_indice']} | fichas_ok={stats['fichas_ok']} | "
        f"fichas_error={stats['fichas_error']} -> validas={stats['validas']} | "
        f"descartes={stats['descartes_por_motivo']}"
    )
    if turso_disponible:
        print(
            f"Turso Banco Provincia existentes={len(existing_bapro)} -> "
            f"INSERT={len(to_insert)} | UPDATE={len(to_update)} | PROTEGIDAS(en_rev=1)={len(protected)}"
        )
        print(
            f"Verificación anti-duplicación Cuenta DNI (activas={len(activas_cdni)}): "
            f"colisiones={len(colisiones_cdni)}"
        )
        for col in colisiones_cdni[:10]:
            print(f"  ! Colisión Cuenta DNI: {col}")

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
    print(f"[OK] Banco Provincia sincronizado: {len(to_insert)} inserts + {len(to_update)} updates.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
