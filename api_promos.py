import base64
import copy
import difflib
import json
import logging
import os
import sqlite3
import re
import threading
import time
import traceback
import unicodedata
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeoutError
from datetime import datetime, timedelta, timezone
from typing import Any, Optional, List, Sequence, Tuple, Union
import requests
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from actualizar_promos_turso import (
    EXCLUSIONES_HABITUALES_SUPER_TEXTO,
    normalizar_exclusiones_tags,
    resolver_exclusiones_promo,
)
from seo_paginas import (
    DIA_NOMBRE_A_SLUG,
    generar_robots_txt,
    generar_sitemap_xml,
    obtener_base_url,
    render_pagina_404_seo,
    render_pagina_privacidad,
    render_pagina_promos_seo,
    resolver_dia_seo,
    resolver_rubro_seo,
)
from pydantic import BaseModel, Field
from slowapi import Limiter
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address

DB_PATH = "promos_bancarias.db"
TZ_ART = timezone(timedelta(hours=-3))
logger = logging.getLogger("uvicorn.error")

RATE_LIMIT_ASISTENTE = "10/minute"
RATE_LIMIT_ASISTENTE_MSG = "Hiciste muchas consultas seguidas. Esperá un minuto e intentá de nuevo."
ERROR_ALERT_COOLDOWN_SECONDS = 600  # 10 minutos


def ahora_art() -> datetime:
    """Devuelve la fecha y hora actual en horario argentino (ART, UTC-3)."""
    return datetime.now(TZ_ART)


def ahora_art_str() -> str:
    """Devuelve timestamp ART ordenable (YYYY-MM-DD HH:MM:SS)."""
    return ahora_art().strftime("%Y-%m-%d %H:%M:%S")


def obtener_ip_cliente(request: Request) -> str:
    """Obtiene la IP del cliente considerando proxies reversos (X-Forwarded-For)."""
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        primera_ip = forwarded.split(",")[0].strip()
        if primera_ip:
            return primera_ip
    return get_remote_address(request)


limiter = Limiter(key_func=obtener_ip_cliente)

app = FastAPI(
    title="Paseo de Beneficios API",
    description="API REST para consulta de promociones bancarias, simulador de ahorro real y reportes comunitarios (Web, Android e iOS).",
    version="1.0.0",
)
app.state.limiter = limiter


@app.exception_handler(RateLimitExceeded)
async def manejar_rate_limit_excedido(request: Request, exc: RateLimitExceeded):
    return JSONResponse(
        status_code=429,
        content={"detail": RATE_LIMIT_ASISTENTE_MSG},
    )


@app.exception_handler(Exception)
async def manejar_error_interno_global(request: Request, exc: Exception):
    mensaje = f"{type(exc).__name__}: {str(exc) or 'Error interno no manejado'}"
    tb = traceback.format_exc()
    detalle = f"{request.method} {request.url.path}\n{tb}".strip()
    try:
        registro = registrar_error_app(origen="backend", mensaje=mensaje, detalle=detalle)
        enviar_alerta_telegram_error(
            origen=registro["origen"],
            mensaje=registro["mensaje"],
            detalle=registro["detalle"],
            fecha_hora=registro["fecha_hora"],
            error_id=registro.get("id"),
        )
    except Exception:
        # El monitoreo nunca debe impedir responder un HTTP 500 limpio.
        pass
    return JSONResponse(
        status_code=500,
        content={"detail": "Error interno del servidor."},
    )

app.add_middleware(GZipMiddleware, minimum_size=1000)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

class ReporteIn(BaseModel):
    motivo: str


class ReporteComunitarioIn(BaseModel):
    promo_id: Optional[int] = Field(default=None, description="ID de la promoción en Turso")
    entidad: Optional[str] = Field(default=None, description="Banco o billetera de la promoción")
    comercio: Optional[str] = Field(default=None, description="Comercio de la promoción")
    dia: Optional[str] = Field(default=None, description="Día de la semana de la promoción")
    motivo: Optional[str] = Field(default=None, description="Motivo opcional del reporte comunitario")


class AsistenteIn(BaseModel):
    pregunta: str = Field(..., min_length=1, description="Consulta del usuario sobre promociones")
    bancos: Optional[List[str]] = Field(default=None, description="Entidades seleccionadas por el usuario")
    dia: Optional[str] = Field(default=None, description="Día de la semana opcional, ej: Miércoles")
    monto: Optional[float] = Field(default=None, ge=0, description="Monto estimado de compra opcional en pesos (None por defecto)")


class ErrorReporteIn(BaseModel):
    origen: str = Field(default="app", description="Origen del error: 'backend' o 'app'")
    mensaje: str = Field(..., min_length=1, description="Mensaje descriptivo del error")
    detalle: str = Field(default="", description="Detalle técnico o traza del error")


class MetricaEventoIn(BaseModel):
    evento: str = Field(..., min_length=1, description="Nombre del evento anónimo de uso")
    detalle: str = Field(default="", description="Detalle adicional del evento (texto o JSON)")


DIAS_SEMANA_ES = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"]
DIAS_MAP = {
    "lunes": "Lunes",
    "martes": "Martes",
    "miercoles": "Miércoles",
    "jueves": "Jueves",
    "viernes": "Viernes",
    "sabado": "Sábado",
    "domingo": "Domingo",
}

STOPWORDS_ES = {
    "que", "cual", "cuales", "como", "donde", "para", "con", "sin", "por",
    "una", "uno", "unos", "unas", "los", "las", "del", "hay", "tengo",
    "conviene", "mejor", "mejores", "descuento", "descuentos", "promo",
    "promos", "promocion", "promociones", "beneficio", "beneficios",
    "ahorro", "ahorrar", "pagar", "pago", "compra", "comprar", "pesos",
    "hoy", "manana", "dia", "dias", "semana", "este", "esta", "estos",
    "estas", "mis", "bancos", "banco", "tarjeta", "tarjetas", "usando",
    "usar", "quiero", "necesito", "gastar", "gasto", "monto", "calculame",
    "calcular", "cuanto", "sale", "queda", "seria", "hacer", "ir", "puedo",
    "tienen", "tiene", "mas", "menos", "algo", "algun", "alguna", "algunos",
    "sobre", "entre", "todos", "todas", "todo", "toda", "ahora", "estoy",
    "voy", "aprox", "pesos", "plata", "tope", "reintegro", "billetera",
}

SINONIMOS_RUBRO = {
    "Supermercados": {
        "super", "supermercado", "supermercados", "chango", "changomas", "coto",
        "carrefour", "jumbo", "disco", "vea", "dia", "compras", "mercaderia",
    },
    "Combustibles": {
        "nafta", "combustible", "combustibles", "ypf", "shell", "axion", "puma",
        "estacion", "cargar", "tanque", "diesel", "infinia", "vpower", "quantium",
    },
    "Gastronomía": {
        "gastronomia", "comer", "restaurante", "restaurantes", "resto", "bar",
        "bares", "cafe", "cafeteria", "cafeterias", "cena", "almuerzo",
        "merienda", "desayuno", "delivery", "pedidosya", "rappi", "helado",
        "heladeria", "pizza", "hamburguesa", "mcdonalds", "burger", "starbucks",
    },
    "Farmacias y Perfumerías": {
        "farmacia", "farmacias", "perfumeria", "perfumerias", "farmacity",
        "remedios", "medicamentos", "perfume", "cosmetica", "farma",
    },
    "Carnicerías y Granjas": {
        "carne", "carniceria", "carnicerias", "asado", "pollo", "granja",
        "granjas", "pescaderia", "pescaderias",
    },
    "Indumentaria y Shoppings": {
        "ropa", "indumentaria", "shopping", "shoppings", "campera", "jean",
        "zara", "abasto", "unicenter", "palermo", "alto palermo", "dot",
        "dot baires", "alcorta", "patio bullrich", "galerias pacifico", "remera",
        "regalo", "regalos", "navidad", "madre", "mama", "padre", "papa",
    },
    "Deportes y Calzado": {
        "deporte", "deportes", "zapatillas", "calzado", "gimnasio", "nike",
        "adidas", "dexter", "sportline", "regalo", "regalos", "navidad",
        "padre", "papa",
    },
    "Jugueterías": {
        "juguete", "juguetes", "jugueteria", "jugueterias", "chicos", "ninos",
        "navidad", "reyes", "carrousel", "city kids", "monococo", "apioverde",
        "somos los juguetes", "viumi",
    },
    "Cines, Librerías y Ocio": {
        "cine", "cines", "pelicula", "entradas", "libro", "libros", "libreria",
        "librerias", "teatro", "ocio", "hoyts", "cinemark", "yenny",
    },
    "Electro y Tecnología": {
        "electro", "electrodomesticos", "tecnologia", "celular", "celulares",
        "notebook", "tele", "televisor", "heladera", "lavarropas", "fravega",
        "megatone", "cetrogar", "musimundo", "regalo", "regalos", "navidad",
        "consola", "consolas", "playstation", "auriculares", "tablet", "smartwatch",
    },
    "Hogar y Construcción": {
        "hogar", "construccion", "ferreteria", "pintura", "pintureria",
        "muebles", "colchon", "easy", "sodimac", "arredo", "decoracion",
    },
    "Comercios de Barrio": {
        "barrio", "almacen", "almacenes", "verduleria", "verdulerias",
        "panaderia", "panaderias", "dietetica", "dieteticas", "kiosco",
    },
    "Ferias y Mercados": {
        "feria", "ferias", "mercado", "mercados",
    },
    "Turismo": {
        "turismo", "viaje", "viajes", "vuelo", "vuelos", "hotel", "hoteles",
        "pasaje", "pasajes", "aerolineas", "despegar", "almundo", "plataforma10",
        "vacaciones",
    },
    "Mascotas": {
        "mascota", "mascotas", "veterinaria", "veterinarias", "petshop", "pet",
        "perro", "gato", "balanceado", "ikeipet", "nutrican",
    },
    "Educación": {
        "educacion", "universidad", "facultad", "colegio", "curso", "cursos",
        "capacitacion", "posgrado", "cpce", "consejo", "matricula",
    },
    "Transporte y Movilidad": {
        "transporte", "movilidad", "subte", "colectivo", "colectivos", "tren",
        "sube", "telepase", "peaje", "peajes", "uber", "cabify",
    },
}

RUBROS_CERCANOS = {
    "indumentaria y shoppings": ("indumentaria y shoppings", "deportes y calzado"),
    "deportes y calzado": ("deportes y calzado", "indumentaria y shoppings"),
    "gastronomia": ("gastronomia",),
    "supermercados": ("supermercados", "comercios de barrio", "carnicerias y granjas"),
    "comercios de barrio": ("comercios de barrio", "supermercados", "ferias y mercados"),
    "carnicerias y granjas": ("carnicerias y granjas", "supermercados", "comercios de barrio"),
    "cines, librerias y ocio": ("cines, librerias y ocio", "cine", "libreria"),
    "cine": ("cine", "cines, librerias y ocio"),
    "libreria": ("libreria", "cines, librerias y ocio"),
    "electro y tecnologia": ("electro y tecnologia", "hogar y construccion"),
    "hogar y construccion": ("hogar y construccion", "electro y tecnologia"),
}

_RUBRO_CANONICO_MAP = {
    "combustible": "Combustibles",
    "combustibles": "Combustibles",
    "cine": "Cines, Librerías y Ocio",
    "cines": "Cines, Librerías y Ocio",
    "libreria": "Cines, Librerías y Ocio",
    "librerias": "Cines, Librerías y Ocio",
    "cines, librerias y ocio": "Cines, Librerías y Ocio",
}

_RUBROS_EQUIVALENTES_FILTRO = {
    "combustible": ("combustibles", "combustible"),
    "combustibles": ("combustibles", "combustible"),
    "cines, librerias y ocio": ("cines, librerias y ocio", "cine", "cines", "libreria", "librerias"),
    "cine": ("cines, librerias y ocio", "cine", "cines", "libreria", "librerias"),
    "cines": ("cines, librerias y ocio", "cine", "cines", "libreria", "librerias"),
    "libreria": ("cines, librerias y ocio", "cine", "cines", "libreria", "librerias"),
    "librerias": ("cines, librerias y ocio", "cine", "cines", "libreria", "librerias"),
}


def _normalizar_rubro_canonico(rubro: Any) -> str:
    limpio = str(rubro or "").strip()
    if not limpio:
        return ""
    return _RUBRO_CANONICO_MAP.get(normalizar_texto(limpio), limpio)

URLS_OFICIALES_ENTIDAD = {
    "banco macro": "https://www.macro.com.ar/beneficios",
    "banco galicia": "https://www.galicia.ar/personas/beneficios",
    "banco santander": "https://www.santander.com.ar/banco/online/personas/beneficios",
    "bbva": "https://www.bbva.com.ar/personas/beneficios.html",
    "banco provincia": "https://www.bancoprovincia.com.ar/cuentadni/contenidos/cdniBeneficios",
    "cuenta dni": "https://www.bancoprovincia.com.ar/cuentadni/contenidos/cdniBeneficios",
    "banco ciudad": "https://www.bancociudad.com.ar/beneficios/",
    "banco nacion": "https://www.bna.com.ar/Personas/Beneficios",
    "icbc": "https://www.beneficios.icbc.com.ar/",
    "banco supervielle": "https://www.supervielle.com.ar/personas/beneficios",
    "banco patagonia": "https://www.bancopatagonia.com.ar/personas/beneficios.php",
    "banco hipotecario": "https://www.hipotecario.com.ar/personas/beneficios/",
    "banco credicoop": "https://www.bancocredicoop.coop/personas/beneficios",
    "banco comafi": "https://www.comafi.com.ar/beneficios.html",
    "modo": "https://www.modo.com.ar/promos",
    "mercado pago": "https://www.mercadopago.com.ar/beneficios",
    "personal pay": "https://www.personalpay.com.ar/beneficios",
    "naranja x": "https://www.naranjax.com/beneficios",
    "uala": "https://www.uala.com.ar/beneficios",
    "buepp": "https://www.buepp.com.ar/",
    "brubank": "https://www.brubank.com/",
}


def normalizar_texto(texto: str) -> str:
    s = unicodedata.normalize("NFKD", str(texto or ""))
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    return s.lower().strip()


def resolver_url_fuente(entidad: str, url_fuente: Any = None) -> str:
    """Devuelve la URL oficial de la promoción o el portal oficial de la entidad."""
    limpia = str(url_fuente or "").strip()
    if limpia.startswith(("http://", "https://")):
        return limpia
    clave = normalizar_texto(entidad)
    if clave in URLS_OFICIALES_ENTIDAD:
        return URLS_OFICIALES_ENTIDAD[clave]
    for ent_key, url in URLS_OFICIALES_ENTIDAD.items():
        if ent_key in clave or clave in ent_key:
            return url
    return "https://www.modo.com.ar/promos"


def normalizar_url_fuente_es_generica(valor: Any) -> bool:
    """Normaliza url_fuente_es_generica a booleano (False si es None/vacío/0)."""
    if valor is None:
        return False
    if isinstance(valor, bool):
        return valor
    if isinstance(valor, (int, float)):
        return valor != 0
    texto = str(valor).strip().lower()
    if not texto or texto in {"0", "false", "f", "no", "n", "none", "null"}:
        return False
    if texto in {"1", "true", "t", "si", "sí", "yes", "y"}:
        return True
    try:
        return int(texto) != 0
    except ValueError:
        return False


def normalizar_url_comercio_oficial(valor: Any) -> Optional[str]:
    """Normaliza url_comercio_oficial a str no vacío o None."""
    if valor is None:
        return None
    limpia = str(valor).strip()
    return limpia if limpia else None


def serializar_exclusiones_respuesta(item: dict) -> Tuple[List[str], bool, Optional[str]]:
    """
    Normaliza para respuesta JSON de GET /promos:
    - exclusiones_tags: list[str]
    - exclusiones_habituales_super: bool
    - exclusiones_habituales_texto: Optional[str] (None cuando no aplica)
    """
    tags, habituales_super, habituales_texto = resolver_exclusiones_promo(item)
    if habituales_super:
        texto_guardado = str(item.get("exclusiones_habituales_texto") or "").strip()
        return tags, True, (texto_guardado or habituales_texto or EXCLUSIONES_HABITUALES_SUPER_TEXTO)
    return tags, False, None


def _normalizar_fecha_verificacion(valor: Any) -> str:
    texto = str(valor or "").strip()
    if not texto:
        return ""
    m_iso_dt = re.match(r"^(\d{4})-(\d{2})-(\d{2})[ T](\d{2}:\d{2})", texto)
    if m_iso_dt:
        yyyy, mm, dd, hhmm = m_iso_dt.groups()
        return f"{dd}/{mm}/{yyyy} {hhmm}"
    m_iso_d = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", texto)
    if m_iso_d:
        yyyy, mm, dd = m_iso_d.groups()
        return f"{dd}/{mm}/{yyyy}"
    return texto


def formatear_ultima_verificacion(ultima_verificacion: Any, ultima_actualizacion: Any = None) -> str:
    """Devuelve la fecha/hora de última verificación en formato legible (DD/MM/YYYY HH:MM)."""
    principal = _normalizar_fecha_verificacion(ultima_verificacion)
    if principal:
        return principal
    return _normalizar_fecha_verificacion(ultima_actualizacion)


def fmt_pesos_ar(valor: float) -> str:
    return f"${int(round(valor)):,}".replace(",", ".")


def fmt_pesos_ar_exacto(valor: float) -> str:
    """Formatea pesos argentinos conservando centavos solo cuando son distintos de cero."""
    redondeado = round(float(valor), 2)
    if abs(redondeado - round(redondeado)) < 0.005:
        return fmt_pesos_ar(redondeado)
    entero, dec = f"{redondeado:,.2f}".split(".")
    return f"${entero.replace(',', '.')},{dec}"


def _parsear_numero_ar(texto_num: str) -> Optional[float]:
    """Convierte importes escritos en formato argentino o estándar (ej. 110.000, 110.000,50, 150000)."""
    s = str(texto_num or "").strip()
    if not s:
        return None
    try:
        if "." in s and "," in s:
            if s.rfind(",") > s.rfind("."):
                s = s.replace(".", "").replace(",", ".")
            else:
                s = s.replace(",", "")
        elif "." in s:
            partes = s.split(".")
            if len(partes) > 2 or (len(partes) == 2 and len(partes[1]) == 3):
                s = s.replace(".", "")
        elif "," in s:
            partes = s.split(",")
            if len(partes) > 2 or (len(partes) == 2 and len(partes[1]) == 3):
                s = s.replace(",", "")
            else:
                s = s.replace(",", ".")
        val = float(s)
        return round(val, 2) if val > 0 else None
    except ValueError:
        return None


def detectar_dia_en_pregunta(pregunta_norm: str) -> Optional[str]:
    if re.search(r"\b(que dias?|cual dia|cuando conviene|cuando hay|toda la semana|todos los dias)\b", pregunta_norm):
        return ""
    for clave, nombre in DIAS_MAP.items():
        if re.search(rf"\b{clave}\b", pregunta_norm):
            return nombre
    if re.search(r"\bhoy\b", pregunta_norm):
        return DIAS_SEMANA_ES[datetime.now(TZ_ART).weekday()]
    if re.search(r"\bmanana\b", pregunta_norm):
        return DIAS_SEMANA_ES[(datetime.now(TZ_ART).weekday() + 1) % 7]
    return None


def detectar_monto_en_pregunta(pregunta: str) -> Optional[float]:
    texto = normalizar_texto(pregunta)

    m_mil = re.search(r"(?:\$\s*)?(\d+(?:[.,]\d+)?)\s*(mil|lucas?)\b", texto)
    if m_mil:
        num = _parsear_numero_ar(m_mil.group(1))
        if num and num > 0:
            return round(num * 1000.0, 2)

    m_pesos = re.search(
        r"\$\s*(\d{1,3}(?:[.,]\d{3})+(?:[.,]\d{1,2})?|\d+(?:[.,]\d{1,2})?)(?!\s*%)",
        pregunta,
    )
    if not m_pesos:
        m_pesos = re.search(
            r"\b(\d{1,3}(?:[.,]\d{3})+(?:[.,]\d{1,2})?|\d+(?:[.,]\d{1,2})?)\s*(?:pesos|ars)\b",
            texto,
        )
    if m_pesos:
        val = _parsear_numero_ar(m_pesos.group(1))
        if val and val > 0:
            return val

    # Importes con separador de miles argentino sin signo $ (ej: 110.000 o 1.250.000)
    m_miles = re.search(
        r"(?<![a-zA-Z0-9])(\d{1,3}(?:\.\d{3})+(?:,\d{1,2})?)(?!\s*%|[a-zA-Z0-9])",
        pregunta,
    )
    if m_miles:
        val = _parsear_numero_ar(m_miles.group(1))
        if val and val > 0:
            return val

    # Importes numéricos sueltos de 4+ dígitos (ej: 150000, 110000), ignorando años (1900-2099)
    for m_num in re.finditer(
        r"(?<![a-zA-Z0-9])(\d{4,}(?:[.,]\d{1,2})?)(?!\s*%|[a-zA-Z0-9])",
        pregunta,
    ):
        val = _parsear_numero_ar(m_num.group(1))
        if val and val > 0 and not (1900 <= val <= 2099):
            return val

    return None


_COMERCIOS_GENERICOS_EXACTOS = {
    "supermercados",
    "restaurantes",
    "cafeterias",
    "farmacias",
    "comercios",
    "almacenes",
    "carnicerias",
    "ferias",
    "librerias",
    "shoppings",
}
_COMERCIOS_GENERICOS_SUBSTRINGS = ("adherid", "seleccionad", "todos", "locales")
_TOKENS_GENERICOS_RUBRO = {
    "super", "supermercado", "supermercados", "farmacia", "farmacias",
    "perfumeria", "perfumerias", "restaurante", "restaurantes", "cafeteria",
    "cafeterias", "combustible", "combustibles", "nafta", "carniceria",
    "carnicerias", "feria", "ferias", "almacen", "almacenes", "shopping",
    "shoppings", "libreria", "librerias", "electro", "electrodomesticos",
    "hogar", "construccion", "deporte", "deportes", "calzado", "indumentaria",
    "ropa", "cine", "cines", "barrio", "comercio", "comercios",
    "tienda", "tiendas",
    "turismo", "viaje", "viajes", "hotel", "hoteles",
    "mascota", "mascotas", "veterinaria", "veterinarias",
    "educacion", "transporte", "movilidad",
}


def _extraer_comercios_promo(comercio: str) -> Optional[set]:
    """
    Devuelve el conjunto normalizado de comercios específicos de una promo,
    o None si la promo aplica de forma genérica dentro del rubro (o no especifica comercio).
    """
    limpio = re.sub(r"\([^)]*\)", "", str(comercio or "")).strip()
    if not limpio:
        return None

    partes = [normalizar_texto(p) for p in limpio.split("/") if p and p.strip()]
    if not partes:
        return None

    especificos = set()
    for p in partes:
        if p in _COMERCIOS_GENERICOS_EXACTOS or any(sub in p for sub in _COMERCIOS_GENERICOS_SUBSTRINGS):
            return None
        especificos.add(p)
    return especificos or None


def _interseccion_comercios(set_a: Optional[set], set_b: Optional[set]) -> Optional[set]:
    """Calcula la intersección compatible entre dos conjuntos de comercios (None = genérico)."""
    if set_a is None:
        return set(set_b) if set_b is not None else None
    if set_b is None:
        return set(set_a)

    comunes = set()
    for a in set_a:
        for b in set_b:
            if a == b:
                comunes.add(a)
            elif re.search(rf"\b{re.escape(a)}\b", b):
                comunes.add(a)
            elif re.search(rf"\b{re.escape(b)}\b", a):
                comunes.add(b)
    return comunes


def _formatear_etiqueta_entidad(entidad: str, segmento: str = "") -> str:
    seg = str(segmento or "").strip()
    if seg and normalizar_texto(seg) not in {"cartera general", "general", "todos"}:
        return f"{entidad} ({seg})"
    return entidad


def formatear_division_optima_texto(division: dict, dia_ref: Optional[str] = None) -> str:
    """Genera un resumen textual exacto y determinístico de la división óptima de pagos."""
    if not division or division.get("cantidad_pagos", 0) == 0:
        return ""

    monto_total = division["monto_total"]
    pagos = division["pagos"]
    mejor_unica = division.get("mejor_promo_unica")
    dia_txt = f" ({dia_ref})" if dia_ref else ""

    lineas = [
        f"Monto total de la compra{dia_txt}: {fmt_pesos_ar_exacto(monto_total)}",
    ]

    if mejor_unica:
        ent_u = _formatear_etiqueta_entidad(mejor_unica["entidad"], mejor_unica.get("segmento", ""))
        tope_u = (
            fmt_pesos_ar_exacto(mejor_unica["tope_reintegro"])
            if mejor_unica["tope_reintegro"] > 0
            else "Sin tope fijo"
        )
        lineas.append(
            f"- Pagando con 1 solo medio ({ent_u}, {mejor_unica['porcentaje']:g}% OFF, tope {tope_u}): "
            f"ahorrás {fmt_pesos_ar_exacto(division['ahorro_un_solo_medio'])} "
            f"y pagás {fmt_pesos_ar_exacto(division['neto_un_solo_medio'])}."
        )

    if division.get("conviene_dividir"):
        lineas.append(
            f"- Dividiendo el pago en {division['cantidad_pagos']} medios compatibles:"
        )
        for p in pagos:
            ent_lbl = _formatear_etiqueta_entidad(p["entidad"], p.get("segmento", ""))
            tope_lbl = (
                fmt_pesos_ar_exacto(p["tope_reintegro"])
                if p["tope_reintegro"] > 0
                else "Sin tope fijo"
            )
            detalle_extra = []
            if p.get("gasto_optimo"):
                detalle_extra.append(f"gasto óptimo de tope: {fmt_pesos_ar_exacto(p['gasto_optimo'])}")
            if p.get("excedente_sin_reintegro", 0) > 0:
                detalle_extra.append(
                    f"incluye {fmt_pesos_ar_exacto(p['excedente_sin_reintegro'])} por encima del tope sin reintegro adicional"
                )
            elif p.get("alcanza_tope"):
                detalle_extra.append("exprime el tope al máximo")
            else:
                detalle_extra.append("no alcanza el tope")

            pago_via = p.get("medio_pago") or ""
            via_txt = f" [{pago_via}]" if pago_via and pago_via != "Según condiciones" else ""
            nota_txt = f" ({'; '.join(detalle_extra)})" if detalle_extra else ""
            lineas.append(
                f"  Pago {p['orden']}: pagar {fmt_pesos_ar_exacto(p['monto_a_pagar'])} con {ent_lbl}{via_txt} "
                f"({p['porcentaje']:g}% OFF, tope {tope_lbl}) -> reintegro {fmt_pesos_ar_exacto(p['reintegro'])}, "
                f"neto {fmt_pesos_ar_exacto(p['neto_a_pagar'])}{nota_txt}."
            )

        lineas.append(
            f"- Ahorro total dividiendo: {fmt_pesos_ar_exacto(division['ahorro_total_dividido'])} "
            f"(neto total a pagar: {fmt_pesos_ar_exacto(division['neto_total_dividido'])})."
        )
        lineas.append(
            f"- Dinero extra ahorrado por dividir el pago: {fmt_pesos_ar_exacto(division['ahorro_extra'])}."
        )
    else:
        p0 = pagos[0]
        ent_lbl = _formatear_etiqueta_entidad(p0["entidad"], p0.get("segmento", ""))
        if p0.get("gasto_optimo") and monto_total <= p0["gasto_optimo"] + 0.01:
            motivo = (
                f"el monto no supera el gasto óptimo de {fmt_pesos_ar_exacto(p0['gasto_optimo'])} "
                f"de la mejor promoción ({ent_lbl})"
            )
        else:
            motivo = (
                f"no hay otro medio compatible de distinta entidad que mejore el ahorro de {ent_lbl}"
            )
        lineas.append(
            f"- No conviene dividir el pago: {motivo}. "
            f"Conviene abonar todo con {ent_lbl} para ahorrar {fmt_pesos_ar_exacto(division['ahorro_un_solo_medio'])} "
            f"(neto: {fmt_pesos_ar_exacto(division['neto_un_solo_medio'])})."
        )

    return "\n".join(lineas)


def calcular_division_optima(monto: float, promos: list, max_pagos: int = 3) -> dict:
    """
    Calcula la división óptima de pagos (hasta max_pagos=3 medios de distinta entidad/billetera)
    ordenando las promociones aplicables de mayor a menor porcentaje de descuento y exprimiendo
    el tope de cada una (gasto_optimo = tope / (porcentaje / 100)).
    Compara el ahorro total dividiendo vs pagar con 1 solo medio.
    """
    monto_total = round(float(monto or 0.0), 2)
    vacio = {
        "monto_total": max(monto_total, 0.0),
        "conviene_dividir": False,
        "cantidad_pagos": 0,
        "pagos": [],
        "ahorro_total_dividido": 0.0,
        "neto_total_dividido": max(monto_total, 0.0),
        "ahorro_un_solo_medio": 0.0,
        "neto_un_solo_medio": max(monto_total, 0.0),
        "mejor_promo_unica": None,
        "ahorro_extra": 0.0,
        "saldo_sin_descuento": max(monto_total, 0.0),
        "comercios_compatibles": [],
        "resumen_texto": "",
    }
    if monto_total <= 0 or not promos or max_pagos <= 0:
        return vacio

    candidatas = []
    for p in promos:
        if not isinstance(p, dict):
            continue
        porcentaje = float(p.get("porcentaje") or 0.0)
        if porcentaje <= 0:
            continue
        tope_raw = p.get("tope_reintegro") if p.get("tope_reintegro") is not None else p.get("tope", 0.0)
        tope = max(float(tope_raw or 0.0), 0.0)
        sin_tope = tope <= 0.0
        gasto_optimo = None if sin_tope else round(tope / (porcentaje / 100.0), 2)
        ahorro_unico, neto_unico = calcular_ahorro(porcentaje, tope, monto_total)

        entidad = str(p.get("entidad") or "Sin especificar").strip() or "Sin especificar"
        comercio = str(p.get("comercio") or "").strip()
        rubro = str(p.get("rubro") or "").strip()
        medio_pago = str(p.get("rail_pago") or p.get("medio_pago") or "Según condiciones").strip()
        segmento = str(p.get("segmento") or "").strip()
        dias_semana = str(p.get("dias_semana") or "").strip()

        candidatas.append({
            "promo_id": p.get("id"),
            "entidad": entidad,
            "entidad_key": normalizar_texto(entidad),
            "segmento": segmento,
            "comercio": comercio,
            "comercios_set": _extraer_comercios_promo(comercio),
            "rubro": rubro,
            "rubro_key": normalizar_texto(rubro),
            "medio_pago": medio_pago,
            "dias_semana": dias_semana,
            "porcentaje": round(porcentaje, 2),
            "tope": round(tope, 2),
            "sin_tope": sin_tope,
            "gasto_optimo": gasto_optimo,
            "ahorro_unico": ahorro_unico,
            "neto_unico": neto_unico,
        })

    if not candidatas:
        return vacio

    # Ordenar promociones aplicables de mayor a menor porcentaje de descuento
    ordenadas = sorted(
        candidatas,
        key=lambda c: (c["porcentaje"], float("inf") if c["sin_tope"] else c["tope"], c["ahorro_unico"]),
        reverse=True,
    )

    # Seleccionar hasta max_pagos promociones compatibles (distinta entidad/billetera y comercio/rubro compatible)
    seleccionadas = []
    entidades_usadas = set()
    rubro_base = ""
    comercios_comunes = None

    for c in ordenadas:
        if c["entidad_key"] in entidades_usadas:
            continue
        if seleccionadas:
            if rubro_base and c["rubro_key"] and c["rubro_key"] != rubro_base:
                continue
            nueva_inter = _interseccion_comercios(comercios_comunes, c["comercios_set"])
            if nueva_inter is not None and len(nueva_inter) == 0:
                continue
            comercios_comunes = nueva_inter
        else:
            rubro_base = c["rubro_key"]
            comercios_comunes = set(c["comercios_set"]) if c["comercios_set"] is not None else None

        entidades_usadas.add(c["entidad_key"])
        seleccionadas.append(c)
        if len(seleccionadas) >= max_pagos:
            break

    # Mejor opción pagando el 100% con 1 solo medio dentro del mismo rubro/ámbito compatible
    candidatas_comparacion = [
        c for c in candidatas
        if not rubro_base or not c["rubro_key"] or c["rubro_key"] == rubro_base
    ] or candidatas
    mejor_unica_raw = max(
        candidatas_comparacion,
        key=lambda c: (c["ahorro_unico"], c["porcentaje"], float("inf") if c["sin_tope"] else c["tope"]),
    )
    ahorro_un_solo_medio = mejor_unica_raw["ahorro_unico"]
    neto_un_solo_medio = mejor_unica_raw["neto_unico"]
    mejor_promo_unica = {
        "promo_id": mejor_unica_raw["promo_id"],
        "entidad": mejor_unica_raw["entidad"],
        "segmento": mejor_unica_raw["segmento"],
        "comercio": mejor_unica_raw["comercio"],
        "rubro": mejor_unica_raw["rubro"],
        "medio_pago": mejor_unica_raw["medio_pago"],
        "dias_semana": mejor_unica_raw["dias_semana"],
        "porcentaje": mejor_unica_raw["porcentaje"],
        "tope_reintegro": mejor_unica_raw["tope"],
        "gasto_optimo": mejor_unica_raw["gasto_optimo"],
        "reintegro": ahorro_un_solo_medio,
        "neto_a_pagar": neto_un_solo_medio,
    }

    pagos = []
    saldo_restante = monto_total
    saldo_sin_descuento = 0.0

    for idx, c in enumerate(seleccionadas):
        if saldo_restante <= 0.01:
            break

        es_ultima = idx == len(seleccionadas) - 1
        gasto_optimo = c["gasto_optimo"]

        if gasto_optimo is None:
            monto_pago = round(saldo_restante, 2)
            excedente = 0.0
        elif saldo_restante <= gasto_optimo + 0.01:
            monto_pago = round(saldo_restante, 2)
            excedente = 0.0
        elif es_ultima:
            monto_pago = round(saldo_restante, 2)
            excedente = round(max(monto_pago - gasto_optimo, 0.0), 2)
            saldo_sin_descuento = round(saldo_sin_descuento + excedente, 2)
        else:
            monto_pago = round(gasto_optimo, 2)
            excedente = 0.0

        reintegro, neto_parte = calcular_ahorro(c["porcentaje"], c["tope"], monto_pago)
        alcanza_tope = bool(c["tope"] > 0 and reintegro >= c["tope"] - 0.01)

        pagos.append({
            "orden": len(pagos) + 1,
            "promo_id": c["promo_id"],
            "entidad": c["entidad"],
            "segmento": c["segmento"],
            "comercio": c["comercio"],
            "rubro": c["rubro"],
            "medio_pago": c["medio_pago"],
            "dias_semana": c["dias_semana"],
            "porcentaje": c["porcentaje"],
            "tope_reintegro": c["tope"],
            "gasto_optimo": gasto_optimo,
            "monto_a_pagar": monto_pago,
            "reintegro": reintegro,
            "neto_a_pagar": neto_parte,
            "alcanza_tope": alcanza_tope,
            "excedente_sin_reintegro": excedente,
        })
        saldo_restante = round(saldo_restante - monto_pago, 2)

    ahorro_total_dividido = round(sum(p["reintegro"] for p in pagos), 2)

    if len(pagos) > 1 and ahorro_total_dividido > ahorro_un_solo_medio + 0.009:
        conviene_dividir = True
        ahorro_extra = round(ahorro_total_dividido - ahorro_un_solo_medio, 2)
        neto_total_dividido = round(max(monto_total - ahorro_total_dividido, 0.0), 2)
    else:
        conviene_dividir = False
        ahorro_extra = 0.0
        # Si un solo pago logra igual o mayor ahorro, devolver directamente la mejor opción única
        gasto_opt_u = mejor_unica_raw["gasto_optimo"]
        excedente_u = (
            round(max(monto_total - gasto_opt_u, 0.0), 2)
            if gasto_opt_u is not None and monto_total > gasto_opt_u
            else 0.0
        )
        alcanza_tope_u = bool(
            mejor_unica_raw["tope"] > 0 and ahorro_un_solo_medio >= mejor_unica_raw["tope"] - 0.01
        )
        pagos = [{
            "orden": 1,
            "promo_id": mejor_unica_raw["promo_id"],
            "entidad": mejor_unica_raw["entidad"],
            "segmento": mejor_unica_raw["segmento"],
            "comercio": mejor_unica_raw["comercio"],
            "rubro": mejor_unica_raw["rubro"],
            "medio_pago": mejor_unica_raw["medio_pago"],
            "dias_semana": mejor_unica_raw["dias_semana"],
            "porcentaje": mejor_unica_raw["porcentaje"],
            "tope_reintegro": mejor_unica_raw["tope"],
            "gasto_optimo": gasto_opt_u,
            "monto_a_pagar": monto_total,
            "reintegro": ahorro_un_solo_medio,
            "neto_a_pagar": neto_un_solo_medio,
            "alcanza_tope": alcanza_tope_u,
            "excedente_sin_reintegro": excedente_u,
        }]
        ahorro_total_dividido = ahorro_un_solo_medio
        neto_total_dividido = neto_un_solo_medio
        saldo_sin_descuento = excedente_u
        comercios_comunes = (
            set(mejor_unica_raw["comercios_set"])
            if mejor_unica_raw["comercios_set"] is not None
            else None
        )

    resultado = {
        "monto_total": monto_total,
        "conviene_dividir": conviene_dividir,
        "cantidad_pagos": len(pagos),
        "pagos": pagos,
        "ahorro_total_dividido": ahorro_total_dividido,
        "neto_total_dividido": neto_total_dividido,
        "ahorro_un_solo_medio": ahorro_un_solo_medio,
        "neto_un_solo_medio": neto_un_solo_medio,
        "mejor_promo_unica": mejor_promo_unica,
        "ahorro_extra": ahorro_extra,
        "saldo_sin_descuento": saldo_sin_descuento,
        "comercios_compatibles": sorted(c.title() for c in comercios_comunes) if comercios_comunes else [],
        "resumen_texto": "",
    }
    resultado["resumen_texto"] = formatear_division_optima_texto(resultado)
    return resultado


def _token_coincide_texto(tok: str, texto_norm: str) -> bool:
    if not tok or not texto_norm:
        return False
    if len(tok) <= 3:
        return bool(re.search(rf"\b{re.escape(tok)}\b", texto_norm))
    return tok in texto_norm


def _fuzzy_similar(a: str, b: str, threshold: float = 0.78) -> bool:
    if len(a) < 5 or len(b) < 5:
        return False
    lo, hi = (len(a), len(b)) if len(a) <= len(b) else (len(b), len(a))
    if (2.0 * lo) / (lo + hi) < threshold:
        return False
    return difflib.SequenceMatcher(None, a, b).ratio() >= threshold



_BUSQUEDA_ALIASES: dict[str, str] = {
    "carrefur": "carrefour",
    "carrefor": "carrefour",
    "blushep": "blue sheep",
    "farmasia": "farmacia",
    "farmasias": "farmacia",
    "farmacia": "farmacia",
    "mar del platta": "mar del plata",
    "mardel": "mar del plata",
}


def _expandir_aliases_busqueda(texto: Optional[str]) -> str:
    if not texto:
        return ""
    s = re.sub(r"\s+", " ", normalizar_texto(texto))
    for alias, canonico in _BUSQUEDA_ALIASES.items():
        if " " in alias and alias in s:
            s = s.replace(alias, canonico)
    tokens = [_BUSQUEDA_ALIASES.get(tok, tok) for tok in s.split(" ")]
    return " ".join(tokens)

_ENTIDAD_ALIASES = {
    "macro": "banco macro",
    "galicia": "banco galicia",
    "santander": "banco santander",
    "santander rio": "banco santander",
    "banco santander rio": "banco santander",
    "frances": "bbva",
    "banco frances": "bbva",
    "bbva frances": "bbva",
    "provincia": "banco provincia",
    "bapro": "banco provincia",
    "ciudad": "banco ciudad",
    "nacion": "banco nacion",
    "bna": "banco nacion",
    "supervielle": "banco supervielle",
    "patagonia": "banco patagonia",
    "hipotecario": "banco hipotecario",
    "credicoop": "banco credicoop",
    "comafi": "banco comafi",
    "mercadopago": "mercado pago",
    "mp": "mercado pago",
    "naranja": "naranja x",
    "personalpay": "personal pay",
    "cuentadni": "cuenta dni",
}
_TOKENS_ENTIDAD_GENERICOS = {"banco", "cuenta", "mercado", "personal"}


def _entidad_coincide_fuzzy(
    consulta_norm: str,
    entidad_norm: str,
    threshold: float = 0.82,
) -> bool:
    q = normalizar_texto(consulta_norm)
    e = normalizar_texto(entidad_norm)
    if not q or not e:
        return False
    q_compact = re.sub(r"\s+", "", q)
    e_compact = re.sub(r"\s+", "", e)
    if _fuzzy_similar(q, e, threshold=threshold) or _fuzzy_similar(q_compact, e_compact, threshold=threshold):
        return True
    e_sin_banco = re.sub(r"^banco\s+", "", e).strip()
    if e_sin_banco and _fuzzy_similar(q_compact, re.sub(r"\s+", "", e_sin_banco), threshold=threshold):
        return True
    q_tokens = [
        t for t in re.findall(r"[a-z0-9]+", q)
        if len(t) >= 5 and t not in _TOKENS_ENTIDAD_GENERICOS
    ]
    e_tokens = [
        t for t in re.findall(r"[a-z0-9]+", e)
        if len(t) >= 5 and t not in _TOKENS_ENTIDAD_GENERICOS
    ]
    for qt in q_tokens:
        for et in e_tokens:
            if _fuzzy_similar(qt, et, threshold=threshold):
                return True
    return False


def _resolver_entidades_filtro(
    bancos_norm: set,
    entidades_disponibles: set,
    threshold: float = 0.82,
) -> set:
    """
    Resuelve entidades consultadas contra las disponibles:
    1) Match exacto o por alias.
    2) Si no hubo match, fallback con _fuzzy_similar (threshold=0.82, >= 5 chars).
    """
    if not bancos_norm:
        return set()
    resueltas = set()
    for b_n in bancos_norm:
        if not b_n:
            continue
        if b_n in entidades_disponibles:
            resueltas.add(b_n)
            continue
        alias_target = _ENTIDAD_ALIASES.get(b_n)
        if alias_target and alias_target in entidades_disponibles:
            resueltas.add(alias_target)
            continue
        if b_n not in _TOKENS_ENTIDAD_GENERICOS:
            por_palabra = {
                ent for ent in entidades_disponibles
                if re.search(rf"\b{re.escape(b_n)}\b", ent)
            }
            if por_palabra:
                resueltas.update(por_palabra)
                continue
        for ent in entidades_disponibles:
            if _entidad_coincide_fuzzy(b_n, ent, threshold=threshold):
                resueltas.add(ent)
    return resueltas


def _coincide_rubro_fuzzy(
    consulta_norm: str,
    rubro_norm: str,
    threshold: float = 0.80,
) -> bool:
    q = normalizar_texto(consulta_norm)
    r = normalizar_texto(rubro_norm)
    if not q or not r:
        return False
    q_compact = re.sub(r"\s+", "", q)
    r_compact = re.sub(r"\s+", "", r)
    if _fuzzy_similar(q, r, threshold=threshold) or _fuzzy_similar(q_compact, r_compact, threshold=threshold):
        return True
    q_tokens = [t for t in re.findall(r"[a-z0-9]+", q) if len(t) >= 5]
    r_tokens = [t for t in re.findall(r"[a-z0-9]+", r) if len(t) >= 5]
    for qt in q_tokens:
        if _fuzzy_similar(qt, r_compact, threshold=threshold):
            return True
        for rt in r_tokens:
            if _fuzzy_similar(qt, rt, threshold=threshold):
                return True
    return False


def _resolver_rubros_filtro(
    rubro_consulta: str,
    rubros_disponibles: set,
    threshold: float = 0.80,
) -> set:
    """
    Resuelve un rubro consultado: equivalencia canónica -> coincidencia directa -> expandida/sinónimo -> fallback fuzzy.
    """
    rn = normalizar_texto(rubro_consulta)
    if not rn or rn == "todos":
        return set()
    equivalentes_exactos = _RUBROS_EQUIVALENTES_FILTRO.get(rn)
    if equivalentes_exactos is not None:
        return {r for r in equivalentes_exactos if r in rubros_disponibles}
    if rn in rubros_disponibles:
        return {rn}
    expandidos = {r for r in RUBROS_CERCANOS.get(rn, ()) if r in rubros_disponibles}
    if expandidos:
        return expandidos
    for rubro_nombre, sin_set in SINONIMOS_RUBRO.items():
        rubro_key = normalizar_texto(rubro_nombre)
        if rn in sin_set:
            candidatos_sin = _RUBROS_EQUIVALENTES_FILTRO.get(rubro_key, (rubro_key,))
            encontrados = {r for r in candidatos_sin if r in rubros_disponibles}
            if encontrados:
                return encontrados
    return {r for r in rubros_disponibles if _coincide_rubro_fuzzy(rn, r, threshold=threshold)}


def _evaluar_match_comercio(
    tokens_comercio_q: Sequence[str],
    query_compact: str,
    comercio_n: str,
) -> Tuple[bool, int]:
    """
    Evalúa match de comercio tolerando espacios faltantes/sobrantes y errores de tipeo.
    Devuelve (coincide, bonus_score), dando mayor puntaje a matches exactos que a fuzzy.
    """
    if not tokens_comercio_q or not comercio_n:
        return False, 0

    comercio_compact = re.sub(r"\s+", "", comercio_n)
    exact_token = any(_token_coincide_texto(tok, comercio_n) for tok in tokens_comercio_q)
    exact_tok_compact = any(len(tok) >= 5 and tok in comercio_compact for tok in tokens_comercio_q)
    exact_query_compact = len(query_compact) >= 5 and query_compact in comercio_compact

    if exact_token or exact_tok_compact or exact_query_compact:
        if exact_token:
            return True, (2 if exact_query_compact else 0)
        return True, (6 if exact_query_compact else 5)

    # Fuzzy match solo para tokens/frases de longitud >= 5 (evita falsos positivos cortos)
    if _fuzzy_similar(query_compact, comercio_compact):
        return True, 3

    comercio_tokens = re.findall(r"[a-z0-9]+", comercio_n)
    for tok in tokens_comercio_q:
        if len(tok) < 5:
            continue
        if _fuzzy_similar(tok, comercio_compact):
            return True, 3
        for ctok in comercio_tokens:
            if _fuzzy_similar(tok, ctok):
                return True, 3

    return False, 0


def _cargar_promos_payway_fallback(monto_efectivo: Optional[float] = None) -> List[dict]:
    """Lee promos_payway vigentes (best-effort) y las adapta al esquema del asistente."""
    sql = (
        "SELECT id_externo, comercio, banco, segmento, canal_pago, porcentaje_off, "
        "cuotas_sin_interes, tope_texto, vigencia_texto, rubro, zonas_json, url, resumen_corto "
        "FROM promos_payway "
        "WHERE COALESCE(porcentaje_off, 0) > 0 OR COALESCE(cuotas_sin_interes, 0) > 0"
    )
    try:
        if usar_turso():
            raw_rows = turso_query(sql)
        else:
            conn = get_db()
            try:
                raw_rows = [dict(r) for r in conn.execute(sql).fetchall()]
            finally:
                conn.close()
    except Exception:
        return []

    ruido_kw = ("cajero", "banelco", "red link", "sucursal", "planta baja", "horario de atencion")
    adaptadas: List[dict] = []
    for idx, r in enumerate(raw_rows):
        comercio = str(r.get("comercio") or "").strip()
        banco = str(r.get("banco") or "").strip()
        resumen = str(r.get("resumen_corto") or "").strip()
        vig = str(r.get("vigencia_texto") or "").strip()
        if not comercio or not banco:
            continue
        if any(k in normalizar_texto(f"{comercio} {resumen} {vig}") for k in ruido_kw):
            continue
        banco_n = normalizar_texto(banco)
        if banco_n == "santander":
            banco = "Banco Santander"
        elif "eminent" in banco_n:
            banco = "Banco Galicia"
        pct = float(r.get("porcentaje_off") or 0)
        cuotas = int(r.get("cuotas_sin_interes") or 0)
        if pct <= 0 and cuotas <= 0:
            continue
        if monto_efectivo is not None and monto_efectivo > 0:
            ahorro, neto = calcular_ahorro(pct, 0.0, monto_efectivo)
        else:
            ahorro, neto = 0.0, 0.0
        adaptadas.append({
            "id": f"payway:{r.get('id_externo') or idx}",
            "entidad": banco,
            "segmento": str(r.get("segmento") or "Cartera General").strip(),
            "rubro": str(r.get("rubro") or "Indumentaria y Shoppings").strip(),
            "comercio": comercio,
            "dias_semana": "Todos los días",
            "porcentaje": pct,
            "tope_reintegro": 0,
            "frecuencia_tope": str(r.get("tope_texto") or "").strip(),
            "medio_pago": str(r.get("canal_pago") or "Payway").strip(),
            "rail_pago": str(r.get("canal_pago") or "Payway").strip(),
            "cuotas_sin_interes": cuotas,
            "vigencia_detalle": f"{resumen} · {vig}".strip(" ·") or "Vigente según comercio",
            "exclusiones_criticas": "Verificar topes y tarjetas participantes en el comercio",
            "zona_geografica": "Todo el país",
            "fuente": "Watchlist Payway",
            "url_fuente": str(r.get("url") or "").strip(),
            "estado_auditoria": "Verificada",
            "aplica_dia_referencia": True,
            "ahorro_simulado": ahorro,
            "neto_simulado": neto,
        })
    return adaptadas


def consultar_promos_para_asistente(
    pregunta: str,
    bancos: Optional[List[str]] = None,
    dia: Optional[str] = None,
    monto: Optional[float] = None,
    max_items: int = 12,
):
    pregunta_norm = _expandir_aliases_busqueda(pregunta)
    dia_hoy = DIAS_SEMANA_ES[datetime.now(TZ_ART).weekday()]
    dia_pregunta = detectar_dia_en_pregunta(pregunta_norm)

    if dia_pregunta:
        dia_referencia = dia_pregunta
    elif dia and normalizar_texto(dia) not in {"todos", "todos los dias"}:
        dia_referencia = dia.strip()
    else:
        dia_referencia = dia_hoy

    monto_pregunta = detectar_monto_en_pregunta(pregunta)
    if monto_pregunta is not None and monto_pregunta > 0:
        monto_efectivo: Optional[float] = monto_pregunta
    elif monto is not None and monto > 0:
        monto_efectivo = float(monto)
    else:
        monto_efectivo = None

    bancos_limpios = [b.strip() for b in (bancos or []) if b and b.strip()]
    bancos_norm = {normalizar_texto(b) for b in bancos_limpios}

    rows = get_promos_vigentes()
    entidades_disponibles_norm = {
        normalizar_texto(r.get("entidad", "")) for r in rows if r.get("entidad")
    }
    bancos_resueltos = (
        _resolver_entidades_filtro(bancos_norm, entidades_disponibles_norm, threshold=0.82)
        if bancos_norm
        else set()
    )

    hoy_iso_art = ahora_art().strftime("%Y-%m-%d")
    dia_ref_norm = normalizar_texto(dia_referencia)
    filtradas = []
    todas_vigentes = []
    for r in rows:
        item = dict(r)
        estado_aud = str(item.get("estado_auditoria") or "Verificada").strip()
        if int(item.get("en_revision") or 0) == 1 or estado_aud in {
            "Vencida",
            "En revisión",
            "Pendiente_verificacion",
        }:
            continue
        fecha_fin_item = str(item.get("fecha_fin") or "").strip()
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", fecha_fin_item) and fecha_fin_item < hoy_iso_art:
            continue

        if monto_efectivo is not None:
            ahorro, neto = calcular_ahorro(
                float(item.get("porcentaje") or 0),
                float(item.get("tope_reintegro") or 0),
                monto_efectivo,
            )
        else:
            ahorro, neto = 0.0, 0.0
        item["ahorro_simulado"] = ahorro
        item["neto_simulado"] = neto
        item["aplica_dia_referencia"] = bool(
            dia_ref_norm
            and _coincide_dia_promo(str(item.get("dias_semana", "")), dia_referencia) > 0
        )
        todas_vigentes.append(item)
        if not bancos_norm or normalizar_texto(item.get("entidad", "")) in bancos_resueltos:
            filtradas.append(item)

    entidades_catalogo_norm = set(URLS_OFICIALES_ENTIDAD.keys()) | {
        normalizar_texto(it.get("entidad", "")) for it in filtradas if it.get("entidad")
    } | entidades_disponibles_norm
    entidades_mencionadas_pregunta, pregunta_sin_entidades = _detectar_entidades_en_consulta(
        pregunta_norm,
        entidades_catalogo_norm,
    )

    tokens = [
        t for t in re.findall(r"[a-z0-9]+", pregunta_sin_entidades if entidades_mencionadas_pregunta else pregunta_norm)
        if len(t) >= 3 and t not in STOPWORDS_ES and t not in DIAS_MAP and not t.isdigit()
    ]
    tokens_set = set(tokens)
    zona_detectada = _detectar_zona_consulta_asistente(pregunta_norm)
    zona_detectada_norm = _norm_zona(zona_detectada)
    zona_tokens = set(re.findall(r"[a-z0-9]+", normalizar_texto(zona_detectada)))
    tokens_zona_fuzzy = set()
    if zona_detectada_norm:
        zona_compact = re.sub(r"\s+", "", zona_detectada_norm)
        for t in tokens:
            if len(t) < 5 or t in zona_tokens or t in _TOKENS_ZONA_GENERICOS:
                continue
            if _fuzzy_similar(t, zona_compact) or any(
                _fuzzy_similar(t, zt) for zt in zona_tokens if len(zt) >= 5 and zt not in _TOKENS_ZONA_GENERICOS
            ):
                tokens_zona_fuzzy.add(t)

    tokens_entidades_set = set()
    for ent_key in entidades_catalogo_norm:
        tokens_entidades_set.update(re.findall(r"[a-z0-9]+", ent_key))
    tokens_entidades_set.update(_ENTIDAD_ALIASES.keys())

    comercios_tokens_exactos = set()
    for it in filtradas:
        comercios_tokens_exactos.update(re.findall(r"[a-z0-9]+", normalizar_texto(it.get("comercio", ""))))

    tokens_entidad_fuzzy = set()
    for t in tokens:
        if (
            len(t) < 5
            or t in tokens_entidades_set
            or t in _TOKENS_ENTIDAD_GENERICOS
            or t in _TOKENS_GENERICOS_RUBRO
            or t in zona_tokens
            or t in tokens_zona_fuzzy
            or t in comercios_tokens_exactos
        ):
            continue
        if any(_entidad_coincide_fuzzy(t, ent_k, threshold=0.82) for ent_k in entidades_catalogo_norm):
            tokens_entidad_fuzzy.add(t)

    rubros_objetivo = set()
    pregunta_para_rubros = pregunta_sin_entidades if entidades_mencionadas_pregunta else pregunta_norm
    for rubro_nombre, sin_set in SINONIMOS_RUBRO.items():
        if any(
            (re.search(rf"\b{re.escape(sin)}\b", pregunta_para_rubros) is not None)
            if " " in sin
            else (sin in tokens_set)
            for sin in sin_set
        ):
            rubros_objetivo.add(normalizar_texto(rubro_nombre))

    rubros_disponibles_norm = {normalizar_texto(r) for r in SINONIMOS_RUBRO} | {
        normalizar_texto(it.get("rubro", "")) for it in filtradas if it.get("rubro")
    }
    rubros_objetivo_fuzzy = set()
    tokens_rubro_fuzzy = set()
    if not rubros_objetivo:
        for t in tokens:
            if (
                len(t) < 5
                or t in _TOKENS_GENERICOS_RUBRO
                or t in tokens_entidades_set
                or t in tokens_entidad_fuzzy
                or t in zona_tokens
                or t in tokens_zona_fuzzy
                or t in comercios_tokens_exactos
            ):
                continue
            coincidencias_r = [r for r in rubros_disponibles_norm if _coincide_rubro_fuzzy(t, r, threshold=0.80)]
            if coincidencias_r:
                rubros_objetivo_fuzzy.update(coincidencias_r)
                tokens_rubro_fuzzy.add(t)

    tokens_comercio_q = [
        t for t in tokens
        if t not in _TOKENS_GENERICOS_RUBRO
        and t not in tokens_entidades_set
        and t not in tokens_entidad_fuzzy
        and t not in zona_tokens
        and t not in tokens_zona_fuzzy
        and t not in tokens_rubro_fuzzy
    ]
    query_compact = "".join(tokens_comercio_q)

    puntuadas = []
    for item in filtradas:
        score = 0
        comercio_n = normalizar_texto(item.get("comercio", ""))
        rubro_n = normalizar_texto(item.get("rubro", ""))
        entidad_n = normalizar_texto(item.get("entidad", ""))
        zona_n = normalizar_texto(item.get("zona_geografica", ""))
        extras_n = normalizar_texto(
            " ".join([
                str(item.get("medio_pago") or ""),
                str(item.get("rail_pago") or ""),
                str(item.get("segmento") or ""),
                str(item.get("vigencia_detalle") or ""),
                str(item.get("programa_loyalty") or ""),
                str(item.get("zona_geografica") or ""),
            ])
        )

        match_comercio, bonus_comercio = _evaluar_match_comercio(
            tokens_comercio_q, query_compact, comercio_n
        )
        score += bonus_comercio
        match_zona = False
        match_zona_explicita = False
        match_zona_fuzzy = False
        if zona_detectada:
            haystack_zona = _norm_zona(f"{zona_n} {comercio_n} {extras_n}")
            zi_item = _norm_zona(str(item.get("zona_geografica") or "Todo el país"))
            match_zona_exacta = _coincide_zona_exacta_jerarquica(
                zona_detectada_norm,
                zi_item,
                f"{comercio_n} {extras_n}",
            ) or (bool(zona_detectada_norm) and zona_detectada_norm in haystack_zona)
            if match_zona_exacta:
                match_zona = True
            elif _coincide_zona_fuzzy(zona_detectada_norm, zi_item, f"{comercio_n} {extras_n}"):
                match_zona = True
                match_zona_fuzzy = True
            match_zona_explicita = bool(zona_detectada_norm) and (
                zona_detectada_norm in haystack_zona
                or (
                    zona_detectada_norm == "costa atlantica"
                    and any(kw in haystack_zona for kw in COSTA_ATLANTICA_LOCALIDADES)
                )
            )

        if entidades_mencionadas_pregunta and entidad_n in entidades_mencionadas_pregunta:
            score += 10
        if rubro_n in rubros_objetivo:
            score += 4
        elif rubro_n in rubros_objetivo_fuzzy:
            score += 2
        if match_zona_explicita:
            score += 6
        elif match_zona and not match_zona_fuzzy and zona_n and "todo el pais" not in zona_n:
            score += 3
        elif match_zona_fuzzy:
            score += 2
        for tok in tokens:
            if tok in _TOKENS_GENERICOS_RUBRO:
                if _token_coincide_texto(tok, rubro_n):
                    score += 3
                continue
            if _token_coincide_texto(tok, comercio_n):
                score += 5
            elif _token_coincide_texto(tok, entidad_n):
                score += 4
            elif _token_coincide_texto(tok, rubro_n):
                score += 3
            elif _token_coincide_texto(tok, extras_n):
                score += 2
            elif tok in tokens_entidad_fuzzy and _entidad_coincide_fuzzy(tok, entidad_n, threshold=0.82):
                score += 2
            elif (
                tok in tokens_rubro_fuzzy
                and rubro_n not in rubros_objetivo
                and rubro_n not in rubros_objetivo_fuzzy
                and _coincide_rubro_fuzzy(tok, rubro_n, threshold=0.80)
            ):
                score += 2
        puntuadas.append((score, item, match_comercio, match_zona))

    dia_explicito = bool(dia_pregunta) or bool(
        dia and normalizar_texto(dia) not in {"todos", "todos los dias"}
    )
    tiene_criterio_busqueda = bool(
        tokens_comercio_q
        or rubros_objetivo
        or rubros_objetivo_fuzzy
        or zona_detectada
        or entidades_mencionadas_pregunta
        or tokens
    )

    # --- NIVEL 1: Match exacto (comercio / entidad / rubro / zona / día) ---
    nivel_match = 1
    fallback_nota = ""
    nivel1 = []
    for sc, it, m_com, m_zona in puntuadas:
        if entidades_mencionadas_pregunta and normalizar_texto(it.get("entidad", "")) not in entidades_mencionadas_pregunta:
            continue
        if tokens_comercio_q and not m_com:
            continue
        if zona_detectada and not m_zona:
            continue
        if not tokens_comercio_q and not zona_detectada and tiene_criterio_busqueda and sc <= 0:
            continue
        if dia_explicito and not it.get("aplica_dia_referencia"):
            continue
        nivel1.append((sc, it))

    matches_exactos = len(nivel1)

    if nivel1:
        seleccion = nivel1
    else:
        # --- NIVEL 2: Cercano / Sinónimos (rubros cercanos + promos_payway vigentes + relajar día) ---
        rubros_expandidos = set()
        for r_obj in (rubros_objetivo or rubros_objetivo_fuzzy):
            rubros_expandidos.update(RUBROS_CERCANOS.get(r_obj, (r_obj,)))

        nivel2 = []
        firmas_n2 = set()
        for sc, it, m_com, m_zona in puntuadas:
            rub_it = normalizar_texto(it.get("rubro", ""))
            en_rubro_cercano = bool(rubros_expandidos) and rub_it in rubros_expandidos
            en_rubro_fuzzy = (
                not en_rubro_cercano
                and bool(rub_it)
                and any(
                    _coincide_rubro_fuzzy(tok, rub_it, threshold=0.80)
                    for tok in tokens
                    if len(tok) >= 5 and tok not in tokens_entidades_set and tok not in tokens_entidad_fuzzy
                )
            )
            if en_rubro_cercano or en_rubro_fuzzy or m_com or (zona_detectada and m_zona and sc > 0) or (not tokens_comercio_q and sc > 0):
                bonus = 3 if en_rubro_cercano else (1 if en_rubro_fuzzy else 0)
                nivel2.append((sc + bonus, it))
                firmas_n2.add((
                    normalizar_texto(it.get("entidad", "")),
                    normalizar_texto(it.get("comercio", "")),
                    int(round(float(it.get("porcentaje") or 0))),
                    int(it.get("cuotas_sin_interes") or 0),
                ))

        if tokens_comercio_q or "indumentaria y shoppings" in rubros_expandidos:
            for pw in _cargar_promos_payway_fallback(monto_efectivo=monto_efectivo):
                if bancos_norm and normalizar_texto(pw["entidad"]) not in bancos_resueltos:
                    continue
                pw_com = normalizar_texto(pw["comercio"])
                pw_rub = normalizar_texto(pw["rubro"])
                pw_match_com, _ = _evaluar_match_comercio(tokens_comercio_q, query_compact, pw_com)
                if pw_match_com or pw_rub in rubros_expandidos:
                    firma_pw = (
                        normalizar_texto(pw["entidad"]),
                        pw_com,
                        int(round(float(pw.get("porcentaje") or 0))),
                        int(pw.get("cuotas_sin_interes") or 0),
                    )
                    if firma_pw not in firmas_n2:
                        firmas_n2.add(firma_pw)
                        nivel2.append((4, pw))

        cross_bank_fallback = False
        if not nivel2 and bancos_norm and (rubros_expandidos or tokens_comercio_q):
            for it in todas_vigentes:
                if normalizar_texto(it.get("entidad", "")) in bancos_resueltos:
                    continue
                if dia_explicito and not it.get("aplica_dia_referencia"):
                    continue
                rub_it = normalizar_texto(it.get("rubro", ""))
                com_it = normalizar_texto(it.get("comercio", ""))
                ok_rub = bool(rubros_expandidos) and rub_it in rubros_expandidos
                ok_com = bool(tokens_comercio_q) and _evaluar_match_comercio(
                    tokens_comercio_q, query_compact, com_it
                )[0]
                if not (ok_rub or ok_com):
                    continue
                if zona_detectada and not coincide_zona_jerarquica(
                    zona_detectada,
                    str(it.get("zona_geografica") or "Todo el país"),
                    com_it,
                ):
                    continue
                firma_cb = (
                    normalizar_texto(it.get("entidad", "")),
                    com_it,
                    int(round(float(it.get("porcentaje") or 0))),
                    int(it.get("cuotas_sin_interes") or 0),
                )
                if firma_cb not in firmas_n2:
                    firmas_n2.add(firma_cb)
                    nivel2.append((2, it))
            if nivel2:
                cross_bank_fallback = True
                max_items = min(max_items, 3)

        if nivel2:
            nivel_match = 2
            seleccion = nivel2
            if cross_bank_fallback:
                fallback_nota = (
                    f"No encontramos promociones vigentes de {', '.join(bancos_limpios)} para tu búsqueda, "
                    "pero sí estas opciones activas con otras entidades."
                )
            else:
                fallback_nota = (
                    "No encontramos una promoción exacta para tu búsqueda, "
                    "pero sí estas opciones vigentes en rubros o comercios cercanos."
                )
        else:
            # --- NIVEL 3: Top 3 alternativas del día / bancos del usuario ---
            nivel_match = 3
            base_alt = [it for it in filtradas if it.get("aplica_dia_referencia")] or filtradas
            if not base_alt:
                base_alt = [it for it in todas_vigentes if it.get("aplica_dia_referencia")] or todas_vigentes
            seleccion = [(0, it) for it in base_alt]
            max_items = min(max_items, 3)
            fallback_nota = (
                f"No encontramos promociones exactas para tu búsqueda, pero estas son las "
                f"3 mejores alternativas vigentes para {dia_referencia}."
            )

    if monto_efectivo is not None and monto_efectivo > 0:
        seleccion.sort(
            key=lambda x: (x[0], x[1]["ahorro_simulado"], x[1]["porcentaje"], x[1]["tope_reintegro"]),
            reverse=True,
        )
    else:
        seleccion.sort(
            key=lambda x: (x[0], x[1]["porcentaje"], x[1]["tope_reintegro"]),
            reverse=True,
        )

    # Garantizar cobertura de las mejores opciones de toda la semana Y del día de referencia
    cupo_hoy = min(6, max(max_items // 2, 1))
    mejores_dia_ref = [item for _, item in seleccion if item.get("aplica_dia_referencia")][:cupo_hoy]
    ids_incluidos = set()
    items_finales = []

    for _, item in seleccion[: max(max_items - len(mejores_dia_ref), 1)]:
        if item["id"] not in ids_incluidos:
            ids_incluidos.add(item["id"])
            items_finales.append(item)

    for item in mejores_dia_ref:
        if item["id"] not in ids_incluidos and len(items_finales) < max_items:
            ids_incluidos.add(item["id"])
            items_finales.append(item)

    for _, item in seleccion:
        if len(items_finales) >= max_items:
            break
        if item["id"] not in ids_incluidos:
            ids_incluidos.add(item["id"])
            items_finales.append(item)

    division_optima = None
    if monto_efectivo is not None and monto_efectivo > 0:
        puntuadas_dia = [(sc, it) for sc, it, _, _ in puntuadas if it.get("aplica_dia_referencia")]

        tokens_comercio = list(tokens_comercio_q)

        con_comercio_dia = []
        if tokens_comercio:
            q_comp_div = "".join(tokens_comercio)
            for _, it in puntuadas_dia:
                com_n = normalizar_texto(it.get("comercio", ""))
                if _evaluar_match_comercio(tokens_comercio, q_comp_div, com_n)[0]:
                    con_comercio_dia.append(it)

        rubros_div = rubros_objetivo or rubros_objetivo_fuzzy
        if con_comercio_dia:
            promos_para_division = con_comercio_dia
        elif rubros_div:
            por_rubro_dia = [
                it for _, it in puntuadas_dia
                if normalizar_texto(it.get("rubro", "")) in rubros_div
            ]
            promos_para_division = por_rubro_dia if por_rubro_dia else [it for _, it in puntuadas_dia]
        else:
            con_match_dia = [it for sc, it in puntuadas_dia if sc > 0]
            promos_para_division = con_match_dia if con_match_dia else [it for _, it in puntuadas_dia]

        if not promos_para_division and tokens_comercio:
            promos_para_division = [
                it for it in filtradas
                if _coincide_dia_promo(str(it.get("dias_semana") or ""), dia_referencia) > 0
                and any(tok in normalizar_texto(it.get("comercio", "")) for tok in tokens_comercio)
            ]

        division_optima = calcular_division_optima(monto_efectivo, promos_para_division)
        division_optima["dia_aplicado"] = dia_referencia
        if division_optima["cantidad_pagos"] > 0:
            division_optima["resumen_texto"] = formatear_division_optima_texto(
                division_optima, dia_ref=dia_referencia
            )

        ids_division = {
            p["promo_id"]
            for p in division_optima.get("pagos", [])
            if p.get("promo_id") is not None
        }
        mejor_u = division_optima.get("mejor_promo_unica")
        if mejor_u and mejor_u.get("promo_id") is not None:
            ids_division.add(mejor_u["promo_id"])
        if ids_division:
            por_id = {it["id"]: it for it in filtradas if "id" in it}
            for pid in ids_division:
                if pid not in ids_incluidos and pid in por_id:
                    ids_incluidos.add(pid)
                    items_finales.append(por_id[pid])

    return items_finales, {
        "bancos": bancos_limpios,
        "dia": dia_referencia,
        "dia_hoy": dia_hoy,
        "monto": monto_efectivo,
        "zona": zona_detectada,
        "nivel_match": nivel_match,
        "fallback_nota": fallback_nota,
        "matches_exactos": matches_exactos,
        "total_disponibles": len(filtradas),
        "division_optima": division_optima,
    }


MAX_ITEMS_CONTEXTO_IA = 12
MAX_CHARS_TEXTO_PROMO = 160


def _truncar_texto(valor: Any, max_chars: int = MAX_CHARS_TEXTO_PROMO) -> str:
    limpio = re.sub(r"\s+", " ", str(valor or "")).strip()
    if not limpio or len(limpio) <= max_chars:
        return limpio
    return limpio[: max_chars - 1].rstrip() + "…"


def armar_contexto_promos(items: List[dict], filtros: dict) -> str:
    bancos_txt = ", ".join(filtros["bancos"]) if filtros["bancos"] else "Todos"
    dia_ref = filtros["dia"] or DIAS_SEMANA_ES[datetime.now(TZ_ART).weekday()]
    dia_hoy = filtros.get("dia_hoy") or dia_ref
    monto = filtros["monto"]
    monto_txt = (
        fmt_pesos_ar_exacto(monto)
        if monto and monto > 0
        else "No especificado"
    )
    items_ctx = items[:MAX_ITEMS_CONTEXTO_IA]

    encabezado = (
        f"CONTEXTO: Bancos={bancos_txt} | Día ref={dia_ref} (hoy={dia_hoy}) | "
        f"Monto={monto_txt} | Disponibles={filtros['total_disponibles']} (mostrando {len(items_ctx)})\n\n"
    )
    nivel_match = int(filtros.get("nivel_match") or 1)
    fallback_nota = str(filtros.get("fallback_nota") or "").strip()
    if nivel_match > 1 and fallback_nota:
        etiqueta_nivel = "CERCANO_SINONIMOS" if nivel_match == 2 else "ALTERNATIVAS_DIA_BANCO"
        encabezado += f"NIVEL_COINCIDENCIA: {etiqueta_nivel}\nNOTA_FALLBACK: {fallback_nota}\n\n"

    if not items_ctx:
        return (
            encabezado
            + "PROMOCIONES DISPONIBLES:\n"
            + "(Ninguna promoción activa coincide con los bancos indicados.)"
        )

    lineas = ["PROMOCIONES DISPONIBLES DE TODA LA SEMANA (única fuente válida):"]
    for p in items_ctx:
        seg = str(p.get("segmento") or "").strip()
        ent_label = f"{p['entidad']} ({seg})" if seg and seg != "Cartera General" else p["entidad"]
        porcentaje = float(p.get("porcentaje") or 0)
        tope = float(p.get("tope_reintegro") or 0)
        freq = str(p.get("frecuencia_tope") or "").strip()
        pago = str(p.get("rail_pago") or p.get("medio_pago") or "").strip()
        marca_dia = dia_ref if p.get("aplica_dia_referencia") else "Otro día"

        partes = [
            f"[{marca_dia}] {ent_label}",
            str(p.get("rubro") or "").strip(),
            str(p.get("comercio") or "").strip(),
        ]
        if porcentaje > 0:
            partes.append(f"{_numero_limpio(porcentaje)}% OFF")
        if tope > 0:
            tope_lbl = f"Tope {fmt_pesos_ar(tope)}" + (f" ({freq})" if freq else "")
            if porcentaje > 0:
                gasto_max_tope = round(tope / (porcentaje / 100.0), 2)
                tope_lbl += f", máx {fmt_pesos_ar_exacto(gasto_max_tope)}"
            partes.append(tope_lbl)
        dias_txt = str(p.get("dias_semana") or "").strip()
        if dias_txt:
            partes.append(f"Días: {dias_txt}")
        if pago and pago != "Según condiciones":
            partes.append(f"Pago: {_truncar_texto(pago, 80)}")
        programa = str(p.get("programa_loyalty") or "").strip()
        if programa and programa != "Descuento Directo":
            partes.append(f"Prog: {programa}")
        if p.get("cuotas_sin_interes") and int(p["cuotas_sin_interes"]) > 0:
            partes.append(f"{int(p['cuotas_sin_interes'])} cuotas s/i")
        acum = str(p.get("estado_acumulable") or "").strip()
        if acum:
            partes.append(acum)
        excl = _truncar_texto(p.get("exclusiones_criticas"), MAX_CHARS_TEXTO_PROMO)
        if excl:
            partes.append(f"Excl: {excl}")
        fecha_fin_txt = str(p.get("fecha_fin") or "").strip()
        if fecha_fin_txt:
            partes.append(f"Hasta: {fecha_fin_txt}")
        fuente_txt = str(p.get("fuente") or "").strip()
        if fuente_txt:
            partes.append(f"Fuente: {fuente_txt}")
        estado_txt = str(p.get("estado_auditoria") or "").strip()
        if estado_txt:
            partes.append(f"Estado: {estado_txt}")
        if monto and monto > 0:
            partes.append(
                f"Para {fmt_pesos_ar_exacto(monto)}: ahorrás {fmt_pesos_ar_exacto(p['ahorro_simulado'])}, "
                f"pagás {fmt_pesos_ar_exacto(p['neto_simulado'])}"
            )
        lineas.append("- " + " | ".join(pt for pt in partes if pt))

    bloque_division = ""
    division = filtros.get("division_optima")
    if division and monto and monto > 0:
        if division.get("cantidad_pagos", 0) > 0 and division.get("resumen_texto"):
            bloque_division = (
                "\n\nCALCULO EXACTO DE DIVISION OPTIMA DE PAGOS PARA EL DIA DE REFERENCIA "
                "(RESULTADO VERIFICADO EN PYTHON — USAR ESTOS NUMEROS EXACTOS SIN RECALCULAR NI INVENTAR CUENTAS):\n"
                + division["resumen_texto"]
            )
        else:
            bloque_division = (
                f"\n\nCALCULO EXACTO DE DIVISION OPTIMA DE PAGOS PARA EL DIA DE REFERENCIA ({dia_ref}):\n"
                f"No hay promociones vigentes compatibles para {dia_ref} con los filtros aplicados."
            )

    return encabezado + "\n".join(lineas) + bloque_division


SYSTEM_PROMPT_ASISTENTE = (
    "Sos el asistente virtual de Radar de Promociones, una aplicación argentina de descuentos bancarios y billeteras.\n"
    "Respondé siempre en español rioplatense claro, cercano y profesional (usá voseo: podés, pagás, ahorrás, tenés).\n\n"
    "Reglas obligatorias:\n"
    "1. Usá EXCLUSIVAMENTE las promociones listadas en PROMOCIONES DISPONIBLES DE TODA LA SEMANA. "
    "Jamás inventes bancos, comercios, porcentajes, topes, programas, cuotas ni días que no estén explícitamente en esa lista.\n"
    "2. Formato breve y directo (MUY IMPORTANTE): cuando haya promociones encontradas, escribí una recomendación breve y directa de 2 a 4 líneas "
    "con el consejo práctico (qué banco y qué día conviene más, o cómo dividir el pago). "
    "NO repitas todo el listado técnico de promociones línea por línea ni enumeres cada promo con sus topes, días, cuotas y exclusiones, "
    "porque la aplicación ya las muestra en tarjetas debajo de tu texto.\n"
    "3. Evaluá toda la semana y compará el día actual/seleccionado de referencia contra el mejor día de la semana: "
    "si hoy (o el día de referencia) NO es el mejor día porque otro día tiene una promo superior, decilo directo en tu recomendación "
    "(si hubo monto, mencioná la diferencia de ahorro en pesos; si no hubo monto, compará brevemente por porcentaje y tope). "
    "Si el día de referencia ya es el mejor día, confirmalo brevemente.\n"
    "4. Si no hay promociones que coincidan con lo pedido, decilo con total honestidad en 1 o 2 líneas y sugerí agregar más bancos en 'Mis Bancos'.\n"
    "4b. Si figura NIVEL_COINCIDENCIA = CERCANO_SINONIMOS o ALTERNATIVAS_DIA_BANCO, aclaralo con total honestidad en la primera oración "
    "(por ejemplo: 'No hay promo exacta para ese comercio, pero tenés estas alternativas vigentes...') y recomendá brevemente las opciones listadas sin inventar nada.\n"
    "5. Manejo del monto de compra y división óptima de pagos:\n"
    "   - Si el usuario NO especifica un monto (ni en el campo de monto ni en el texto de su pregunta), JAMÁS inventes ni asumas un monto de compra (como $25.000 u otro importe de ejemplo).\n"
    "   - Cuando figure el bloque CALCULO EXACTO DE DIVISION OPTIMA DE PAGOS PARA EL DIA DE REFERENCIA, usá EXCLUSIVAMENTE esos importes, reintegros, totales y ahorro extra exactos: JAMÁS recalcules ni inventes cifras distintas.\n"
    "   - Si ese bloque indica que conviene dividir el pago, resumí en forma directa cuánto pagar con cada medio, el ahorro total dividiendo y el dinero extra ahorrado frente a pagar con un solo medio.\n"
    "   - Si indica que no conviene dividir, explicá brevemente con qué único medio conviene pagar y cuánto ahorrás usando esos números exactos.\n"
    "6. Mencioná solo si es clave para la recomendación cómo pagar (por ejemplo QR MODO) o alguna exclusión crítica puntual, sin extenderte.\n"
    "7. No uses emojis. Mantené respuestas concisas, claras y fáciles de leer tanto en celular como en escritorio."
)


AI_TIMEOUT_SECONDS = 12.0
GEMINI_TIMEOUT_SECONDS = 7.0
CLAUDE_TIMEOUT_SECONDS = 7.0
ASISTENTE_CACHE_TTL_SECONDS = 1800  # 30 minutos
_asistente_cache_lock = threading.Lock()
_asistente_cache: dict[Tuple[str, str, Tuple[str, ...], str, Optional[float]], dict[str, Any]] = {}


def normalizar_pregunta_cache(texto: str) -> str:
    """Normaliza texto para clave de caché: sin tildes, en minúsculas y con espacios colapsados."""
    s = normalizar_texto(texto)
    return re.sub(r"\s+", " ", s).strip()


def _construir_clave_cache_asistente(
    pregunta: str,
    bancos: Optional[List[str]] = None,
    dia: Optional[str] = None,
    monto: Optional[float] = None,
) -> Tuple[str, str, Tuple[str, ...], str, Optional[float]]:
    fecha_hoy = ahora_art().strftime("%Y-%m-%d")
    pregunta_normalizada = normalizar_pregunta_cache(pregunta)
    entidades_ordenadas = tuple(
        sorted({normalizar_pregunta_cache(b) for b in (bancos or []) if b and b.strip()})
    )
    dia_norm = normalizar_pregunta_cache(dia or "")
    monto_norm = round(float(monto), 2) if monto is not None and float(monto) > 0 else None
    return (fecha_hoy, pregunta_normalizada, entidades_ordenadas, dia_norm, monto_norm)


def _obtener_respuesta_cache_asistente(
    clave: Tuple[str, str, Tuple[str, ...], str, Optional[float]],
) -> Optional[dict]:
    ahora = time.monotonic()
    with _asistente_cache_lock:
        entrada = _asistente_cache.get(clave)
        if not entrada:
            return None
        if ahora >= entrada["expires_at"]:
            _asistente_cache.pop(clave, None)
            return None
        return copy.deepcopy(entrada["data"])


def _guardar_respuesta_cache_asistente(
    clave: Tuple[str, str, Tuple[str, ...], str, Optional[float]],
    data: dict,
) -> None:
    if data.get("fallback") or data.get("respaldo") or data.get("provider") == "respaldo_local":
        return
    ahora = time.monotonic()
    with _asistente_cache_lock:
        expiradas = [k for k, v in _asistente_cache.items() if ahora >= v["expires_at"]]
        for k in expiradas:
            _asistente_cache.pop(k, None)
        _asistente_cache[clave] = {
            "data": copy.deepcopy(data),
            "expires_at": ahora + ASISTENTE_CACHE_TTL_SECONDS,
        }


def clear_asistente_cache() -> None:
    """Invalida la caché en memoria de respuestas del Asistente."""
    with _asistente_cache_lock:
        _asistente_cache.clear()


def _llamar_claude_http(
    system_prompt: str,
    user_prompt: str,
    api_key: str,
    timeout: float = CLAUDE_TIMEOUT_SECONDS,
) -> str:
    import json as _json
    import urllib.request as _urllib_req

    claude_model = (
        os.getenv("ANTHROPIC_MODEL", "claude-haiku-4-5-20251001").strip()
        or "claude-haiku-4-5-20251001"
    )
    payload = {
        "model": claude_model,
        "max_tokens": 900,
        "temperature": 0.2,
        "system": system_prompt,
        "messages": [{"role": "user", "content": user_prompt}],
    }
    req = _urllib_req.Request(
        "https://api.anthropic.com/v1/messages",
        data=_json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
        },
        method="POST",
    )
    with _urllib_req.urlopen(req, timeout=max(float(timeout), 1.0)) as r:
        data = _json.loads(r.read().decode("utf-8"))
    bloques = data.get("content", [])
    texto_claude = "".join(
        b.get("text", "") for b in bloques if b.get("type") == "text"
    ).strip()
    if not texto_claude:
        raise RuntimeError("Respuesta vacía del modelo Claude (fallback).")
    return texto_claude


def _llamar_gemini(
    system_prompt: str,
    user_prompt: str,
    timeout: float = GEMINI_TIMEOUT_SECONDS,
) -> str:
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise HTTPException(
            status_code=503,
            detail="Falta configurar GEMINI_API_KEY en el servidor para usar el proveedor gemini.",
        )
    try:
        from google import genai
        from google.genai import types
    except ImportError:
        raise HTTPException(
            status_code=500,
            detail="Falta instalar el paquete 'google-genai' para usar el proveedor gemini.",
        )

    model_name = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip() or "gemini-3.5-flash-lite"
    timeout_ms = max(int(round(timeout * 1000)), 1000)
    client = genai.Client(
        api_key=api_key,
        http_options=types.HttpOptions(timeout=timeout_ms),
    )
    resp = client.models.generate_content(
        model=model_name,
        contents=user_prompt,
        config=types.GenerateContentConfig(
            system_instruction=system_prompt,
            temperature=0.2,
            max_output_tokens=900,
        ),
    )
    texto = (resp.text or "").strip()
    if not texto:
        raise RuntimeError("Respuesta vacía del modelo Gemini.")
    return texto


def _ejecutar_con_timeout(fn, timeout: float, *args):
    executor = ThreadPoolExecutor(max_workers=1)
    future = executor.submit(fn, *args)
    try:
        return future.result(timeout=timeout)
    except FuturesTimeoutError as exc:
        future.cancel()
        raise TimeoutError(
            f"La API de IA externa superó el tiempo máximo de espera de {timeout:g} segundos."
        ) from exc
    finally:
        executor.shutdown(wait=False, cancel_futures=True)


def llamar_proveedor_ia(
    system_prompt: str,
    user_prompt: str,
    timeout: float = AI_TIMEOUT_SECONDS,
) -> tuple[str, str]:
    provider = os.getenv("AI_PROVIDER", "gemini").strip().lower() or "gemini"

    if provider == "gemini":
        timeout_gemini = min(float(timeout), GEMINI_TIMEOUT_SECONDS)
        try:
            texto = _llamar_gemini(system_prompt, user_prompt, timeout_gemini)
            return texto, "gemini"
        except Exception as exc:
            anthropic_key = os.getenv("ANTHROPIC_API_KEY", "").strip()
            if anthropic_key:
                try:
                    texto_claude = _llamar_claude_http(
                        system_prompt,
                        user_prompt,
                        anthropic_key,
                        timeout=min(float(timeout), CLAUDE_TIMEOUT_SECONDS),
                    )
                    return texto_claude, "anthropic_fallback"
                except Exception as claude_exc:
                    logger.warning("[WARN] Fallback Claude también falló: %s", claude_exc)
            if isinstance(exc, HTTPException):
                raise
            raise HTTPException(
                status_code=502,
                detail=f"No se pudo obtener respuesta de Gemini: {exc}",
            )

    if provider == "anthropic":
        api_key = os.getenv("ANTHROPIC_API_KEY", "").strip()
        if not api_key:
            raise HTTPException(
                status_code=503,
                detail="Falta configurar ANTHROPIC_API_KEY en el servidor para usar el proveedor anthropic.",
            )
        try:
            import anthropic
        except ImportError:
            raise HTTPException(
                status_code=500,
                detail="Falta instalar el paquete 'anthropic' para usar el proveedor anthropic.",
            )

        model_name = os.getenv("ANTHROPIC_MODEL", "claude-haiku-4-5-20251001").strip() or "claude-haiku-4-5-20251001"
        try:
            client = anthropic.Anthropic(
                api_key=api_key,
                timeout=timeout,
                max_retries=0,
            )
            resp = client.messages.create(
                model=model_name,
                max_tokens=900,
                system=system_prompt,
                messages=[{"role": "user", "content": user_prompt}],
            )
            partes = [b.text for b in resp.content if getattr(b, "type", None) == "text" and getattr(b, "text", None)]
            texto = "\n".join(partes).strip()
            if not texto:
                raise RuntimeError("Respuesta vacía del modelo Anthropic.")
            return texto, "anthropic"
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(
                status_code=502,
                detail=f"No se pudo obtener respuesta de Anthropic: {exc}",
            )

    raise HTTPException(
        status_code=500,
        detail=f"AI_PROVIDER inválido ('{provider}'). Valores soportados: 'gemini' o 'anthropic'.",
    )


def llamar_proveedor_ia_con_timeout(
    system_prompt: str,
    user_prompt: str,
    timeout: float = AI_TIMEOUT_SECONDS,
) -> tuple[str, str]:
    """Ejecuta la llamada a la IA externa con timeouts acotados y fallback Gemini -> Claude."""
    provider = os.getenv("AI_PROVIDER", "gemini").strip().lower() or "gemini"
    if provider == "gemini":
        timeout_gemini = min(float(timeout), GEMINI_TIMEOUT_SECONDS)
        try:
            texto = _ejecutar_con_timeout(
                _llamar_gemini,
                timeout_gemini,
                system_prompt,
                user_prompt,
                timeout_gemini,
            )
            return texto, "gemini"
        except Exception as exc:
            anthropic_key = os.getenv("ANTHROPIC_API_KEY", "").strip()
            if anthropic_key:
                timeout_claude = min(float(timeout), CLAUDE_TIMEOUT_SECONDS)
                try:
                    texto_claude = _ejecutar_con_timeout(
                        _llamar_claude_http,
                        timeout_claude,
                        system_prompt,
                        user_prompt,
                        anthropic_key,
                        timeout_claude,
                    )
                    return texto_claude, "anthropic_fallback"
                except Exception as claude_exc:
                    logger.warning(
                        "[WARN] Fallback Claude tras fallo/timeout de Gemini (%s) también falló: %s",
                        exc,
                        claude_exc,
                    )
            if isinstance(exc, (TimeoutError, HTTPException)):
                raise
            raise HTTPException(
                status_code=502,
                detail=f"No se pudo obtener respuesta de Gemini: {exc}",
            )

    return _ejecutar_con_timeout(
        llamar_proveedor_ia,
        float(timeout),
        system_prompt,
        user_prompt,
        float(timeout),
    )


def _limpiar_texto_opcional(valor: Any) -> Optional[str]:
    if valor is None:
        return None
    texto = str(valor).strip()
    return texto if texto else None


def _numero_limpio(valor: float) -> Union[int, float]:
    redondeado = round(float(valor), 2)
    if abs(redondeado - round(redondeado)) < 1e-9:
        return int(round(redondeado))
    return redondeado


def _serializar_promo_asistente(p: dict) -> dict:
    """Convierte una promoción de `items` en un objeto limpio y consistente para el asistente."""
    porcentaje_raw = p.get("porcentaje")
    try:
        porcentaje = float(porcentaje_raw) if porcentaje_raw not in (None, "") else 0.0
    except (TypeError, ValueError):
        porcentaje = 0.0

    tope_raw = p.get("tope_reintegro")
    if tope_raw in (None, ""):
        tope_raw = p.get("tope")
    try:
        tope_val = float(tope_raw) if tope_raw not in (None, "") else 0.0
    except (TypeError, ValueError):
        tope_val = 0.0

    cuotas_raw = p.get("cuotas_sin_interes")
    if cuotas_raw in (None, ""):
        cuotas_raw = p.get("cuotas")
    try:
        cuotas_val = int(float(cuotas_raw)) if cuotas_raw not in (None, "") else 0
    except (TypeError, ValueError):
        cuotas_val = 0
    cuotas: Optional[int] = cuotas_val if cuotas_val > 0 else None

    if porcentaje > 0:
        descuento_pct: Any = _numero_limpio(porcentaje)
    elif cuotas is not None:
        descuento_pct = f"{cuotas} cuotas sin interés"
    else:
        programa = _limpiar_texto_opcional(p.get("programa_loyalty"))
        if programa and normalizar_texto(programa) != "descuento directo":
            descuento_pct = programa
        else:
            descuento_pct = None

    tope: Optional[Union[int, float]] = _numero_limpio(tope_val) if tope_val > 0 else None
    gasto_optimo: Optional[Union[int, float]] = (
        _numero_limpio(tope_val / (porcentaje / 100.0))
        if tope_val > 0 and porcentaje > 0
        else None
    )

    medio_pago = (
        _limpiar_texto_opcional(p.get("rail_pago"))
        or _limpiar_texto_opcional(p.get("medio_pago"))
    )

    return {
        "entidad": _limpiar_texto_opcional(p.get("entidad")),
        "segmento": _limpiar_texto_opcional(p.get("segmento")),
        "comercio": _limpiar_texto_opcional(p.get("comercio")),
        "rubro": _limpiar_texto_opcional(p.get("rubro")),
        "porcentaje": _numero_limpio(porcentaje) if porcentaje > 0 else None,
        "descuento_pct": descuento_pct,
        "tope": tope,
        "frecuencia_tope": _limpiar_texto_opcional(p.get("frecuencia_tope")),
        "gasto_optimo": gasto_optimo,
        "dias": _limpiar_texto_opcional(p.get("dias_semana")),
        "medio_pago": medio_pago,
        "cuotas": cuotas,
        "exclusiones": _limpiar_texto_opcional(p.get("exclusiones_criticas")),
        "fecha_fin": _limpiar_texto_opcional(p.get("fecha_fin")),
        "fuente": _limpiar_texto_opcional(p.get("fuente")),
        "url_fuente": _limpiar_texto_opcional(
            resolver_url_fuente(str(p.get("entidad") or ""), p.get("url_fuente"))
        ),
        "estado_auditoria": _limpiar_texto_opcional(p.get("estado_auditoria")) or "Verificada",
    }


def estructurar_promos_asistente(items: List[dict], limite: int = 5) -> List[dict]:
    """Devuelve hasta las `limite` mejores promociones de `items` en formato estructurado."""
    if not items or limite <= 0:
        return []
    return [_serializar_promo_asistente(p) for p in items[:limite] if isinstance(p, dict)]


def armar_respuesta_respaldo_local(
    pregunta: str,
    items: List[dict],
    filtros: dict,
    motivo: str = "error",
    error: Optional[BaseException] = None,
) -> str:
    """
    Arma una respuesta corta de respaldo local en español (encabezado, resumen de
    día/bancos y bloque de división óptima si hubo monto); el detalle de las
    promociones se envía estructurado en el campo `promos`.
    """
    if error is not None:
        if isinstance(error, HTTPException):
            detalle_error = f"{type(error).__name__}({error.status_code}): {error.detail}"
        else:
            detalle_error = f"{type(error).__name__}: {error}"
    else:
        detalle_error = "sin detalle de excepción"

    logger.warning(
        "[Asistente] Respaldo local activado (motivo=%s, proveedor=%s): %s",
        motivo,
        os.getenv("AI_PROVIDER", "gemini").strip() or "gemini",
        detalle_error,
    )

    dia_ref = filtros.get("dia") or DIAS_SEMANA_ES[datetime.now(TZ_ART).weekday()]
    bancos = filtros.get("bancos") or []
    monto = filtros.get("monto")
    division = filtros.get("division_optima")

    detalles_filtro = [f"Día de referencia: {dia_ref}"]
    if bancos:
        detalles_filtro.append(f"Entidades: {', '.join(bancos)}")
    else:
        detalles_filtro.append("Entidades: Todos los bancos y billeteras")
    if monto and monto > 0:
        detalles_filtro.append(f"Monto considerado: {fmt_pesos_ar_exacto(monto)}")
    resumen_filtros = " · ".join(detalles_filtro)

    if not items:
        return (
            "No encontré promociones vigentes que coincidan con tu consulta y los bancos seleccionados. "
            "Probá agregar más entidades en 'Mis Bancos' o consultar otro comercio o rubro.\n"
            + resumen_filtros
        )

    nivel_match = int(filtros.get("nivel_match") or 1)
    fallback_nota = str(filtros.get("fallback_nota") or "").strip()
    encabezado_local = (
        fallback_nota
        if nivel_match > 1 and fallback_nota
        else "Estas son las mejores promociones vigentes para tu consulta:"
    )
    lineas = [
        encabezado_local,
        resumen_filtros,
    ]

    if monto and monto > 0 and division:
        resumen_div = (division.get("resumen_texto") or "").strip()
        if not resumen_div and division.get("cantidad_pagos", 0) > 0:
            resumen_div = formatear_division_optima_texto(division, dia_ref=dia_ref)
        if resumen_div:
            lineas.append(f"\nCálculo de división óptima de pagos ({dia_ref}):")
            lineas.append(resumen_div)
        else:
            lineas.append(
                f"\nCálculo de división óptima de pagos ({dia_ref}):\n"
                f"No hay promociones vigentes compatibles para {dia_ref} con los filtros aplicados."
            )

    return "\n".join(lineas)

SQL_PROMOS_VIGENTES_FALLBACK = (
    "SELECT id, entidad, tipo_entidad, segmento, rubro, comercio, dias_semana, "
    "porcentaje, tope_reintegro, frecuencia_tope, medio_pago, cuotas_sin_interes, "
    "vigencia_detalle, fuente, activa, ultima_actualizacion, programa_loyalty, "
    "zona_geografica, estado_acumulable, detalle_acumulable, alerta_vencimiento, "
    "canal_valido, rail_pago, exclusiones_criticas, demora_acreditacion, "
    "url_fuente, fecha_fin, estado_auditoria, reportes_count, reportes, "
    "en_revision, ultima_verificacion, "
    "0 AS url_fuente_es_generica, NULL AS url_comercio_oficial, "
    "'' AS exclusiones_tags, 0 AS exclusiones_habituales_super, NULL AS exclusiones_habituales_texto "
    "FROM promociones "
    "WHERE activa = 1 AND COALESCE(en_revision, 0) = 0 AND COALESCE(estado_auditoria, 'Verificada') != 'Vencida'"
)
SQL_PROMOS_VIGENTES = (
    "SELECT id, entidad, tipo_entidad, segmento, rubro, comercio, dias_semana, "
    "porcentaje, tope_reintegro, frecuencia_tope, medio_pago, cuotas_sin_interes, "
    "vigencia_detalle, fuente, activa, ultima_actualizacion, programa_loyalty, "
    "zona_geografica, estado_acumulable, detalle_acumulable, alerta_vencimiento, "
    "canal_valido, rail_pago, exclusiones_criticas, demora_acreditacion, "
    "url_fuente, fecha_fin, estado_auditoria, reportes_count, reportes, "
    "en_revision, ultima_verificacion, "
    "url_fuente_es_generica, url_comercio_oficial, "
    "exclusiones_tags, exclusiones_habituales_super, exclusiones_habituales_texto "
    "FROM promociones "
    "WHERE activa = 1 AND COALESCE(en_revision, 0) = 0 AND COALESCE(estado_auditoria, 'Verificada') != 'Vencida'"
)
TURSO_TIMEOUT_SECONDS = 15.0


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def _turso_config() -> Tuple[str, str]:
    url = os.getenv("TURSO_DATABASE_URL", "").strip()
    token = os.getenv("TURSO_AUTH_TOKEN", "").strip()
    return url, token


def usar_turso() -> bool:
    url, token = _turso_config()
    return bool(url and token)


def _turso_pipeline_url(raw_url: str) -> str:
    url = raw_url.strip().rstrip("/")
    if url.startswith("libsql://"):
        url = "https://" + url[len("libsql://"):]
    elif url.startswith("wss://"):
        url = "https://" + url[len("wss://"):]
    elif url.startswith("ws://"):
        url = "http://" + url[len("ws://"):]
    if not url.endswith("/v2/pipeline"):
        url = f"{url}/v2/pipeline"
    return url


def _turso_encode_arg(value: Any) -> dict:
    if value is None:
        return {"type": "null"}
    if isinstance(value, bool):
        return {"type": "integer", "value": "1" if value else "0"}
    if isinstance(value, int):
        return {"type": "integer", "value": str(value)}
    if isinstance(value, float):
        return {"type": "float", "value": value}
    if isinstance(value, (bytes, bytearray, memoryview)):
        return {"type": "blob", "base64": base64.b64encode(bytes(value)).decode("ascii")}
    return {"type": "text", "value": str(value)}


def _turso_decode_value(cell: dict) -> Any:
    tipo = cell.get("type")
    if tipo == "null":
        return None
    if tipo == "integer":
        return int(cell["value"])
    if tipo == "float":
        return float(cell["value"])
    if tipo == "text":
        return str(cell["value"])
    if tipo == "blob":
        return base64.b64decode(cell.get("base64", ""))
    return cell.get("value")


def turso_execute_pipeline(
    statements: Sequence[Tuple[str, Sequence[Any]]],
    timeout: float = TURSO_TIMEOUT_SECONDS,
) -> List[List[dict]]:
    raw_url, token = _turso_config()
    if not raw_url or not token:
        raise RuntimeError("TURSO_DATABASE_URL y TURSO_AUTH_TOKEN no están configuradas.")

    pipeline_url = _turso_pipeline_url(raw_url)
    requests_body: List[dict] = []
    for sql, params in statements:
        stmt: dict = {"sql": sql}
        if params:
            stmt["args"] = [_turso_encode_arg(v) for v in params]
        requests_body.append({"type": "execute", "stmt": stmt})
    requests_body.append({"type": "close"})

    resp = requests.post(
        pipeline_url,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        },
        json={"requests": requests_body},
        timeout=timeout,
    )
    resp.raise_for_status()
    body = resp.json()

    resultados: List[List[dict]] = []
    for entry in body.get("results", []):
        if entry.get("type") == "error":
            err = entry.get("error") or {}
            code = err.get("code") or "TURSO_ERROR"
            msg = err.get("message") or "Error desconocido en Turso"
            raise RuntimeError(f"{code}: {msg}")
        response = entry.get("response") or {}
        if response.get("type") == "execute":
            res = response.get("result") or {}
            cols = [c["name"] for c in res.get("cols", [])]
            rows = [
                {col: _turso_decode_value(cell) for col, cell in zip(cols, row)}
                for row in res.get("rows", [])
            ]
            resultados.append(rows)
    return resultados


def turso_query(sql: str, params: Sequence[Any] = ()) -> List[dict]:
    resultados = turso_execute_pipeline([(sql, params)])
    return resultados[0] if resultados else []


CACHE_TTL_SECONDS = 600  # 10 minutos
COMBOS_CACHE_MAX_ENTRIES = 32
_cache_lock = threading.Lock()
_promos_cache = {
    "data": None,
    "expires_at": 0.0,
}
_promos_cache_version: int = 0
_combos_cache_lock = threading.Lock()
_combos_cache: dict[str, dict[str, Any]] = {}
_schema_lock = threading.Lock()
_schema_asegurado_por_backend: set = set()
_monitoreo_schema_lock = threading.Lock()
_monitoreo_schema_asegurado_por_backend: set = set()
_error_alert_lock = threading.Lock()
_error_alert_last_sent: dict[Tuple[str, str], float] = {}

SQL_CREATE_ERRORES_APP = """
CREATE TABLE IF NOT EXISTS errores_app (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    fecha_hora TEXT NOT NULL,
    origen TEXT NOT NULL,
    mensaje TEXT NOT NULL,
    detalle TEXT DEFAULT ''
)
"""

SQL_CREATE_METRICAS_USO = """
CREATE TABLE IF NOT EXISTS metricas_uso (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    fecha_hora TEXT NOT NULL,
    evento TEXT NOT NULL,
    detalle TEXT DEFAULT ''
)
"""

SQL_CREATE_BUSQUEDAS_FALLIDAS = """
CREATE TABLE IF NOT EXISTS busquedas_fallidas (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    query TEXT NOT NULL,
    entidad_filtro TEXT DEFAULT '',
    zona_filtro TEXT DEFAULT '',
    nivel_fallback INTEGER DEFAULT 0,
    origen TEXT DEFAULT 'chat',
    fecha TEXT NOT NULL
)
"""

SQL_TOP_BUSQUEDAS_FALLIDAS_7D = """
SELECT
    LOWER(TRIM(query)) AS query_norm,
    MIN(TRIM(query)) AS ejemplo_query,
    COUNT(*) AS total,
    GROUP_CONCAT(DISTINCT NULLIF(TRIM(entidad_filtro), '')) AS entidades,
    GROUP_CONCAT(DISTINCT NULLIF(TRIM(zona_filtro), '')) AS zonas,
    MAX(fecha) AS ultima_fecha
FROM busquedas_fallidas
WHERE fecha >= ?
GROUP BY LOWER(TRIM(query))
ORDER BY total DESC, ultima_fecha DESC
LIMIT ?
"""


def asegurar_tablas_monitoreo() -> None:
    """
    Crea de forma segura (idempotente) las tablas errores_app, metricas_uso
    y busquedas_fallidas en Turso (o en SQLite local si Turso no está configurado).
    """
    backend = "turso" if usar_turso() else "sqlite"
    with _monitoreo_schema_lock:
        if backend in _monitoreo_schema_asegurado_por_backend:
            return

        stmts: List[Tuple[str, Sequence[Any]]] = [
            (SQL_CREATE_ERRORES_APP, ()),
            (SQL_CREATE_METRICAS_USO, ()),
            (SQL_CREATE_BUSQUEDAS_FALLIDAS, ()),
            ("CREATE INDEX IF NOT EXISTS idx_errores_app_fecha ON errores_app(fecha_hora)", ()),
            ("CREATE INDEX IF NOT EXISTS idx_metricas_uso_fecha_evento ON metricas_uso(fecha_hora, evento)", ()),
            ("CREATE INDEX IF NOT EXISTS idx_busquedas_fallidas_fecha ON busquedas_fallidas(fecha)", ()),
        ]

        if backend == "turso":
            turso_execute_pipeline(stmts)
        else:
            conn = get_db()
            try:
                cur = conn.cursor()
                for sql, _ in stmts:
                    cur.execute(sql)
                conn.commit()
            finally:
                conn.close()

        _monitoreo_schema_asegurado_por_backend.add(backend)


def _normalizar_origen_error(origen: str, detalle: str) -> Tuple[str, str]:
    raw = str(origen or "").strip().lower()
    if raw == "backend":
        return "backend", detalle
    if not raw or raw == "app":
        return "app", detalle
    prefijo = f"[origen_original={raw}] "
    detalle_final = f"{prefijo}{detalle}".strip() if detalle else prefijo.strip()
    return "app", detalle_final


def registrar_error_app(origen: str, mensaje: str, detalle: str = "") -> dict:
    """Guarda un error en la tabla errores_app con fecha_hora en hora ART."""
    asegurar_tablas_monitoreo()
    fecha_hora = ahora_art_str()
    mensaje_limpio = str(mensaje or "").strip()[:500] or "Error sin mensaje"
    detalle_base = str(detalle or "").strip()[:4000]
    origen_norm, detalle_limpio = _normalizar_origen_error(origen, detalle_base)
    detalle_limpio = detalle_limpio[:4000]

    if usar_turso():
        resultados = turso_execute_pipeline([
            (
                "INSERT INTO errores_app (fecha_hora, origen, mensaje, detalle) VALUES (?, ?, ?, ?)",
                (fecha_hora, origen_norm, mensaje_limpio, detalle_limpio),
            ),
            ("SELECT last_insert_rowid() AS id", ()),
        ])
        error_id = int(resultados[1][0]["id"]) if len(resultados) > 1 and resultados[1] else None
    else:
        conn = get_db()
        try:
            cur = conn.cursor()
            cur.execute(
                "INSERT INTO errores_app (fecha_hora, origen, mensaje, detalle) VALUES (?, ?, ?, ?)",
                (fecha_hora, origen_norm, mensaje_limpio, detalle_limpio),
            )
            conn.commit()
            error_id = int(cur.lastrowid) if cur.lastrowid is not None else None
        finally:
            conn.close()

    return {
        "id": error_id,
        "fecha_hora": fecha_hora,
        "origen": origen_norm,
        "mensaje": mensaje_limpio,
        "detalle": detalle_limpio,
    }


def _clave_antispam_error(origen: str, mensaje: str) -> Tuple[str, str]:
    return (
        normalizar_pregunta_cache(origen),
        normalizar_pregunta_cache(mensaje)[:250],
    )


def enviar_alerta_telegram_error(
    origen: str,
    mensaje: str,
    detalle: str = "",
    fecha_hora: str = "",
    error_id: Optional[int] = None,
) -> Tuple[bool, bool]:
    """
    Envía alerta inmediata a Telegram ante un error, aplicando filtro anti-spam en memoria:
    no repite la alerta del mismo error más de una vez cada 10 minutos.
    Devuelve (telegram_notificado, omitida_por_antispam).
    """
    clave = _clave_antispam_error(origen, mensaje)
    ahora = time.monotonic()

    with _error_alert_lock:
        expiradas = [
            k for k, ts in _error_alert_last_sent.items()
            if (ahora - ts) >= ERROR_ALERT_COOLDOWN_SECONDS
        ]
        for k in expiradas:
            _error_alert_last_sent.pop(k, None)

        ultimo = _error_alert_last_sent.get(clave)
        if ultimo is not None and (ahora - ultimo) < ERROR_ALERT_COOLDOWN_SECONDS:
            return False, True

        bot_token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
        chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
        if not bot_token or not chat_id:
            return False, False

        # Reservar ventana antes de enviar para evitar alertas duplicadas concurrentes
        _error_alert_last_sent[clave] = ahora

    ts_mostrar = fecha_hora or ahora_art_str()
    lineas = [
        f"🚨 Error en {str(origen or 'backend').upper()} - Radar de Promociones",
        f"🕒 Fecha (ART): {ts_mostrar}",
    ]
    if error_id is not None:
        lineas.append(f"🆔 Error ID: {error_id}")
    lineas.append(f"❌ Mensaje: {str(mensaje or '').strip()[:500]}")
    if detalle:
        lineas.append(f"📋 Detalle:\n{str(detalle).strip()[:2000]}")

    url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    enviado = False
    try:
        resp = requests.post(
            url,
            json={"chat_id": chat_id, "text": "\n".join(lineas)[:4000]},
            timeout=10.0,
        )
        enviado = 200 <= resp.status_code < 300
    except requests.RequestException:
        enviado = False

    if not enviado:
        with _error_alert_lock:
            if _error_alert_last_sent.get(clave) == ahora:
                _error_alert_last_sent.pop(clave, None)

    return enviado, False


def registrar_metrica_uso(evento: str, detalle: str = "") -> dict:
    """Guarda un evento anónimo de uso en metricas_uso con fecha_hora en hora ART."""
    asegurar_tablas_monitoreo()
    fecha_hora = ahora_art_str()
    evento_limpio = str(evento or "").strip()[:120]
    detalle_limpio = str(detalle or "").strip()[:2000]

    if usar_turso():
        resultados = turso_execute_pipeline([
            (
                "INSERT INTO metricas_uso (fecha_hora, evento, detalle) VALUES (?, ?, ?)",
                (fecha_hora, evento_limpio, detalle_limpio),
            ),
            ("SELECT last_insert_rowid() AS id", ()),
        ])
        metrica_id = int(resultados[1][0]["id"]) if len(resultados) > 1 and resultados[1] else None
    else:
        conn = get_db()
        try:
            cur = conn.cursor()
            cur.execute(
                "INSERT INTO metricas_uso (fecha_hora, evento, detalle) VALUES (?, ?, ?)",
                (fecha_hora, evento_limpio, detalle_limpio),
            )
            conn.commit()
            metrica_id = int(cur.lastrowid) if cur.lastrowid is not None else None
        finally:
            conn.close()

    return {
        "id": metrica_id,
        "fecha_hora": fecha_hora,
        "evento": evento_limpio,
        "detalle": detalle_limpio,
    }


def _detectar_zona_consulta_asistente(pregunta_norm: str) -> str:
    """Detecta una zona o localidad conocida mencionada en la pregunta del usuario (exacta o fuzzy)."""
    p = _norm_zona(pregunta_norm)
    if not p:
        return ""
    etiquetas_costa = {
        "costa atlantica": "Costa Atlántica",
        "mar del plata": "Mar del Plata",
        "villa gesell": "Villa Gesell",
        "carilo": "Cariló",
        "mar de ajo": "Mar de Ajó",
        "san bernardo": "San Bernardo",
        "santa teresita": "Santa Teresita",
        "san clemente": "San Clemente",
        "partido de la costa": "Partido de la Costa",
        "monte hermoso": "Monte Hermoso",
        "costa esmeralda": "Costa Esmeralda",
        "valeria del mar": "Valeria del Mar",
        "mar chiquita": "Mar Chiquita",
        "santa clara": "Santa Clara",
    }
    for loc in sorted(COSTA_ATLANTICA_LOCALIDADES, key=len, reverse=True):
        if re.search(rf"\b{re.escape(loc)}\b", p):
            return etiquetas_costa.get(loc, loc.title())
    for z_key in sorted(JERARQUIA_ZONAS.keys(), key=len, reverse=True):
        zn = _norm_zona(z_key)
        if zn and re.search(rf"\b{re.escape(zn)}\b", p):
            return z_key.title()

    # Fallback fuzzy contra nombres normalizados de zonas/localidades (tokens >= 5 chars)
    palabras = re.findall(r"[a-z0-9]+", p)
    candidatos_tokens = [
        t for t in palabras
        if len(t) >= 5
        and t not in STOPWORDS_ES
        and t not in DIAS_MAP
        and t not in _TOKENS_GENERICOS_RUBRO
        and t not in _TOKENS_ZONA_GENERICOS
    ]
    if not palabras:
        return ""

    candidatos_zonas = [
        (loc, etiquetas_costa.get(loc, loc.title()))
        for loc in COSTA_ATLANTICA_LOCALIDADES
    ]
    for z_key in JERARQUIA_ZONAS.keys():
        zn = _norm_zona(z_key)
        if zn:
            candidatos_zonas.append((zn, z_key.title()))
    candidatos_zonas.extend([
        ("cordoba", "Córdoba"),
        ("santa fe", "Santa Fe"),
        ("buenos aires", "Buenos Aires"),
    ])

    mejor_etiqueta = ""
    mejor_ratio = 0.0
    for zn, etiqueta in candidatos_zonas:
        zn_words = re.findall(r"[a-z0-9]+", zn)
        if not zn_words:
            continue
        if len(zn_words) == 1:
            if len(zn) < 5 or zn in _TOKENS_ZONA_GENERICOS:
                continue
            for tok in candidatos_tokens:
                if _fuzzy_similar(tok, zn):
                    ratio = difflib.SequenceMatcher(None, tok, zn).ratio()
                    if ratio > mejor_ratio:
                        mejor_ratio = ratio
                        mejor_etiqueta = etiqueta
        else:
            n = len(zn_words)
            for i in range(0, len(palabras) - n + 1):
                ventana = " ".join(palabras[i : i + n])
                if _fuzzy_similar(ventana, zn):
                    ratio = difflib.SequenceMatcher(None, ventana, zn).ratio()
                    if ratio > mejor_ratio:
                        mejor_ratio = ratio
                        mejor_etiqueta = etiqueta
            zn_compact = "".join(zn_words)
            for tok in candidatos_tokens:
                if _fuzzy_similar(tok, zn_compact):
                    ratio = difflib.SequenceMatcher(None, tok, zn_compact).ratio()
                    if ratio > mejor_ratio:
                        mejor_ratio = ratio
                        mejor_etiqueta = etiqueta
    return mejor_etiqueta


def _sanitizar_query_busqueda_fallida(query: str, max_chars: int = 200) -> str:
    """Normaliza espacios, trunca a max_chars y remueve emails o números largos (DNI/tel/tarjeta)."""
    texto = re.sub(r"\s+", " ", str(query or "")).strip()
    if not texto:
        return ""
    texto = re.sub(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b", "[email]", texto)
    texto = re.sub(r"(?<!\d)(?:\+?\d[\d\s\-]{7,}\d)(?!\d)", "[num]", texto)
    return texto[:max_chars].strip()


def registrar_busqueda_fallida(
    query: str,
    entidad_filtro: str = "",
    zona_filtro: str = "",
    nivel_fallback: int = 0,
    origen: str = "chat",
) -> Optional[dict]:
    """Persiste una búsqueda sin resultado exacto en `busquedas_fallidas` (Turso o SQLite)."""
    query_limpia = _sanitizar_query_busqueda_fallida(query, max_chars=200)
    if not query_limpia:
        return None
    asegurar_tablas_monitoreo()
    fecha_iso = ahora_art().isoformat(timespec="seconds")
    entidad_limpia = re.sub(r"\s+", " ", str(entidad_filtro or "")).strip()[:200]
    zona_limpia = re.sub(r"\s+", " ", str(zona_filtro or "")).strip()[:120]
    origen_limpio = re.sub(r"\s+", " ", str(origen or "chat")).strip()[:40] or "chat"
    nivel_val = int(nivel_fallback or 0)

    sql_ins = (
        "INSERT INTO busquedas_fallidas "
        "(query, entidad_filtro, zona_filtro, nivel_fallback, origen, fecha) "
        "VALUES (?, ?, ?, ?, ?, ?)"
    )
    params = (query_limpia, entidad_limpia, zona_limpia, nivel_val, origen_limpio, fecha_iso)

    if usar_turso():
        turso_execute_pipeline([(sql_ins, params)])
    else:
        conn = get_db()
        try:
            cur = conn.cursor()
            cur.execute(sql_ins, params)
            conn.commit()
        finally:
            conn.close()

    return {
        "query": query_limpia,
        "entidad_filtro": entidad_limpia,
        "zona_filtro": zona_limpia,
        "nivel_fallback": nivel_val,
        "origen": origen_limpio,
        "fecha": fecha_iso,
    }


def _registrar_busqueda_fallida_no_bloqueante(
    query: str,
    entidad_filtro: str = "",
    zona_filtro: str = "",
    nivel_fallback: int = 0,
    origen: str = "chat",
) -> None:
    """Dispara el INSERT en un hilo daemon sin bloquear ni romper la respuesta al usuario."""
    def _worker() -> None:
        try:
            registrar_busqueda_fallida(
                query=query,
                entidad_filtro=entidad_filtro,
                zona_filtro=zona_filtro,
                nivel_fallback=nivel_fallback,
                origen=origen,
            )
        except Exception as exc:
            logger.warning("[WARN] No se pudo registrar busqueda_fallida: %s", exc)

    try:
        threading.Thread(target=_worker, daemon=True).start()
    except Exception as exc:
        logger.warning("[WARN] No se pudo lanzar hilo para busqueda_fallida: %s", exc)


def obtener_top_busquedas_fallidas(dias: int = 7, limite: int = 5) -> List[dict]:
    """Devuelve el Top N de búsquedas fallidas de los últimos N días agrupado por LOWER(TRIM(query))."""
    asegurar_tablas_monitoreo()
    desde_iso = (ahora_art() - timedelta(days=max(int(dias), 1))).isoformat(timespec="seconds")
    params = (desde_iso, max(int(limite), 1))
    if usar_turso():
        rows = turso_query(SQL_TOP_BUSQUEDAS_FALLIDAS_7D, params)
    else:
        conn = get_db()
        try:
            rows = [dict(r) for r in conn.execute(SQL_TOP_BUSQUEDAS_FALLIDAS_7D, params).fetchall()]
        finally:
            conn.close()
    return [
        {
            "query": str(r.get("ejemplo_query") or r.get("query_norm") or "").strip(),
            "query_norm": str(r.get("query_norm") or "").strip(),
            "total": int(r.get("total") or 0),
            "entidades": str(r.get("entidades") or "").strip(),
            "zonas": str(r.get("zonas") or "").strip(),
            "ultima_fecha": str(r.get("ultima_fecha") or "").strip(),
        }
        for r in rows
    ]


def _detectar_rubros_en_consulta(pregunta: str, items: Optional[List[dict]] = None) -> List[str]:
    pregunta_norm = _expandir_aliases_busqueda(pregunta)
    tokens = [
        t for t in re.findall(r"[a-z0-9]+", pregunta_norm)
        if len(t) >= 3 and t not in STOPWORDS_ES and t not in DIAS_MAP and not t.isdigit()
    ]
    tokens_set = set(tokens)
    rubros = []
    vistos = set()
    for rubro_nombre, sin_set in SINONIMOS_RUBRO.items():
        if any(
            (re.search(rf"\b{re.escape(sin)}\b", pregunta_norm) is not None)
            if " " in sin
            else (sin in tokens_set)
            for sin in sin_set
        ):
            if rubro_nombre not in vistos:
                vistos.add(rubro_nombre)
                rubros.append(rubro_nombre)
    if not rubros and items:
        top_rubro = str(items[0].get("rubro") or "").strip()
        if top_rubro:
            rubros.append(top_rubro)
    return rubros


def _registrar_metrica_asistente(
    pregunta: str,
    bancos: Optional[List[str]] = None,
    dia: Optional[str] = None,
    monto: Optional[float] = None,
    items: Optional[List[dict]] = None,
    cached: bool = False,
    fallback: bool = False,
) -> None:
    """Registra de forma anónima y best-effort cada uso del Asistente."""
    try:
        bancos_limpios = [b.strip() for b in (bancos or []) if b and b.strip()]
        rubros = _detectar_rubros_en_consulta(pregunta, items=items)
        detalle = json.dumps(
            {
                "consulta": pregunta.strip()[:200],
                "bancos": bancos_limpios,
                "rubros": rubros,
                "dia": dia or "",
                "con_monto": bool(monto and monto > 0),
                "cached": cached,
                "fallback": fallback,
            },
            ensure_ascii=False,
        )
        registrar_metrica_uso("consulta_asistente", detalle)
    except Exception:
        # El registro de métricas nunca debe interrumpir la respuesta al usuario.
        pass


def _normalizar_lista_valores(valor: Any) -> List[str]:
    if valor is None:
        return []
    if isinstance(valor, list):
        return [str(v).strip() for v in valor if str(v or "").strip()]
    if isinstance(valor, str):
        return [p.strip() for p in valor.split(",") if p.strip()]
    return [str(valor).strip()] if str(valor).strip() else []


def _sumar_contador_normalizado(
    contador: Counter,
    etiquetas: dict[str, str],
    valor: str,
) -> None:
    limpio = re.sub(r"\s+", " ", str(valor or "")).strip()
    if not limpio:
        return
    clave = normalizar_pregunta_cache(limpio)
    if not clave:
        return
    contador[clave] += 1
    if clave not in etiquetas:
        etiquetas[clave] = limpio


def obtener_resumen_metricas(dias: int = 7, limite_top: int = 10, limite_errores: int = 10) -> dict:
    """
    Devuelve resumen de bancos/rubros/consultas más usados en los últimos N días
    y los últimos errores registrados en errores_app.
    """
    asegurar_tablas_monitoreo()
    desde_art = (ahora_art() - timedelta(days=dias)).strftime("%Y-%m-%d %H:%M:%S")

    sql_metricas = (
        "SELECT id, fecha_hora, evento, detalle FROM metricas_uso "
        "WHERE fecha_hora >= ? ORDER BY id DESC"
    )
    sql_errores = (
        "SELECT id, fecha_hora, origen, mensaje, detalle FROM errores_app "
        "ORDER BY id DESC LIMIT ?"
    )

    if usar_turso():
        metricas_rows = turso_query(sql_metricas, (desde_art,))
        errores_rows = turso_query(sql_errores, (limite_errores,))
    else:
        conn = get_db()
        try:
            cur = conn.cursor()
            metricas_rows = [dict(r) for r in cur.execute(sql_metricas, (desde_art,)).fetchall()]
            errores_rows = [dict(r) for r in cur.execute(sql_errores, (limite_errores,)).fetchall()]
        finally:
            conn.close()

    eventos_por_tipo: Counter = Counter()
    bancos_cnt: Counter = Counter()
    bancos_lbl: dict[str, str] = {}
    rubros_cnt: Counter = Counter()
    rubros_lbl: dict[str, str] = {}
    consultas_cnt: Counter = Counter()
    consultas_lbl: dict[str, str] = {}

    for row in metricas_rows:
        evento = str(row.get("evento") or "").strip()
        detalle_raw = str(row.get("detalle") or "").strip()
        if evento:
            eventos_por_tipo[evento] += 1

        evento_norm = normalizar_texto(evento)
        parsed: Optional[dict] = None
        if detalle_raw.startswith("{"):
            try:
                obj = json.loads(detalle_raw)
                if isinstance(obj, dict):
                    parsed = obj
            except ValueError:
                parsed = None

        if parsed is not None:
            for k in ("bancos", "banco", "entidades", "entidad"):
                for b in _normalizar_lista_valores(parsed.get(k)):
                    _sumar_contador_normalizado(bancos_cnt, bancos_lbl, b)
            for k in ("rubros", "rubro"):
                for r in _normalizar_lista_valores(parsed.get(k)):
                    _sumar_contador_normalizado(rubros_cnt, rubros_lbl, r)
            consulta_txt = parsed.get("consulta") or parsed.get("pregunta")
            if isinstance(consulta_txt, str) and consulta_txt.strip():
                _sumar_contador_normalizado(consultas_cnt, consultas_lbl, consulta_txt)
        elif detalle_raw:
            if any(k in evento_norm for k in ("banco", "entidad")):
                for b in _normalizar_lista_valores(detalle_raw):
                    _sumar_contador_normalizado(bancos_cnt, bancos_lbl, b)
            elif any(k in evento_norm for k in ("rubro", "categoria")):
                for r in _normalizar_lista_valores(detalle_raw):
                    _sumar_contador_normalizado(rubros_cnt, rubros_lbl, r)
            elif any(k in evento_norm for k in ("consulta", "asistente", "busqueda")):
                _sumar_contador_normalizado(consultas_cnt, consultas_lbl, detalle_raw)

    return {
        "ventana_dias": dias,
        "desde_art": desde_art,
        "generado_en": ahora_art_str(),
        "total_eventos": len(metricas_rows),
        "eventos_por_tipo": dict(eventos_por_tipo.most_common()),
        "bancos_mas_usados": [
            {"banco": bancos_lbl[k], "cantidad": cnt}
            for k, cnt in bancos_cnt.most_common(limite_top)
        ],
        "rubros_mas_usados": [
            {"rubro": rubros_lbl[k], "cantidad": cnt}
            for k, cnt in rubros_cnt.most_common(limite_top)
        ],
        "consultas_mas_usadas": [
            {"consulta": consultas_lbl[k], "cantidad": cnt}
            for k, cnt in consultas_cnt.most_common(limite_top)
        ],
        "ultimos_errores": errores_rows,
    }


def _es_error_solo_lectura_o_permisos(exc: BaseException) -> bool:
    msg = str(exc).lower()
    return any(
        kw in msg
        for kw in ("readonly", "read-only", "read only", "permission", "unauthorized", "forbidden")
    )


def _es_error_columna_inexistente(exc: BaseException) -> bool:
    return "no such column" in str(exc).lower()


def asegurar_columnas_reportes() -> None:
    """
    Asegura de forma segura (idempotente) que la tabla promociones tenga las columnas
    reportes (INTEGER DEFAULT 0), en_revision (INTEGER DEFAULT 0),
    ultima_verificacion (TEXT DEFAULT ''), url_fuente (TEXT DEFAULT ''),
    url_fuente_es_generica (INTEGER DEFAULT 0) y url_comercio_oficial (TEXT DEFAULT ''),
    además de la tabla reportes_usuarios para auditoría.
    """
    backend = "turso" if usar_turso() else "sqlite"
    with _schema_lock:
        if backend in _schema_asegurado_por_backend:
            return

        if backend == "turso":
            cols = turso_query("PRAGMA table_info(promociones)")
            existentes = {str(c.get("name") or "").lower() for c in cols}
            alter_stmts: List[Tuple[str, Sequence[Any]]] = [
                (
                    """
                    CREATE TABLE IF NOT EXISTS reportes_usuarios (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        promo_id INTEGER,
                        motivo TEXT,
                        fecha_hora TEXT
                    )
                    """,
                    (),
                ),
            ]
            if "reportes" not in existentes:
                alter_stmts.append(("ALTER TABLE promociones ADD COLUMN reportes INTEGER DEFAULT 0", ()))
            if "en_revision" not in existentes:
                alter_stmts.append(("ALTER TABLE promociones ADD COLUMN en_revision INTEGER DEFAULT 0", ()))
            if "ultima_verificacion" not in existentes:
                alter_stmts.append(("ALTER TABLE promociones ADD COLUMN ultima_verificacion TEXT DEFAULT ''", ()))
            if "url_fuente" not in existentes:
                alter_stmts.append(("ALTER TABLE promociones ADD COLUMN url_fuente TEXT DEFAULT ''", ()))
            if "url_fuente_es_generica" not in existentes:
                alter_stmts.append(("ALTER TABLE promociones ADD COLUMN url_fuente_es_generica INTEGER DEFAULT 0", ()))
            if "url_comercio_oficial" not in existentes:
                alter_stmts.append(("ALTER TABLE promociones ADD COLUMN url_comercio_oficial TEXT DEFAULT ''", ()))
            if "exclusiones_tags" not in existentes:
                alter_stmts.append(("ALTER TABLE promociones ADD COLUMN exclusiones_tags TEXT DEFAULT ''", ()))
            if "exclusiones_habituales_super" not in existentes:
                alter_stmts.append(("ALTER TABLE promociones ADD COLUMN exclusiones_habituales_super INTEGER DEFAULT 0", ()))
            if "exclusiones_habituales_texto" not in existentes:
                alter_stmts.append(("ALTER TABLE promociones ADD COLUMN exclusiones_habituales_texto TEXT DEFAULT ''", ()))

            for sql, params in alter_stmts:
                try:
                    turso_execute_pipeline([(sql, params)])
                except RuntimeError as exc:
                    if "duplicate column name" in str(exc).lower():
                        continue
                    if _es_error_solo_lectura_o_permisos(exc):
                        logger.warning("Entorno Turso solo lectura al asegurar columnas: %s", exc)
                        break
                    raise
        else:
            conn = get_db()
            try:
                cur = conn.cursor()
                try:
                    cur.execute(
                        """
                        CREATE TABLE IF NOT EXISTS reportes_usuarios (
                            id INTEGER PRIMARY KEY AUTOINCREMENT,
                            promo_id INTEGER,
                            motivo TEXT,
                            fecha_hora TEXT
                        )
                        """
                    )
                    cols = cur.execute("PRAGMA table_info(promociones)").fetchall()
                    existentes = {str(c["name"]).lower() for c in cols}
                    if "reportes" not in existentes:
                        cur.execute("ALTER TABLE promociones ADD COLUMN reportes INTEGER DEFAULT 0")
                    if "en_revision" not in existentes:
                        cur.execute("ALTER TABLE promociones ADD COLUMN en_revision INTEGER DEFAULT 0")
                    if "ultima_verificacion" not in existentes:
                        cur.execute("ALTER TABLE promociones ADD COLUMN ultima_verificacion TEXT DEFAULT ''")
                    if "url_fuente" not in existentes:
                        cur.execute("ALTER TABLE promociones ADD COLUMN url_fuente TEXT DEFAULT ''")
                    if "url_fuente_es_generica" not in existentes:
                        cur.execute("ALTER TABLE promociones ADD COLUMN url_fuente_es_generica INTEGER DEFAULT 0")
                    if "url_comercio_oficial" not in existentes:
                        cur.execute("ALTER TABLE promociones ADD COLUMN url_comercio_oficial TEXT DEFAULT ''")
                    if "exclusiones_tags" not in existentes:
                        cur.execute("ALTER TABLE promociones ADD COLUMN exclusiones_tags TEXT DEFAULT ''")
                    if "exclusiones_habituales_super" not in existentes:
                        cur.execute("ALTER TABLE promociones ADD COLUMN exclusiones_habituales_super INTEGER DEFAULT 0")
                    if "exclusiones_habituales_texto" not in existentes:
                        cur.execute("ALTER TABLE promociones ADD COLUMN exclusiones_habituales_texto TEXT DEFAULT ''")
                    conn.commit()
                except sqlite3.OperationalError as exc:
                    if _es_error_solo_lectura_o_permisos(exc):
                        logger.warning("Entorno SQLite solo lectura al asegurar columnas: %s", exc)
                    else:
                        raise
            finally:
                conn.close()

        _schema_asegurado_por_backend.add(backend)


def enviar_notificacion_telegram_revision(
    entidad: str,
    comercio: str,
    reportes: int,
    promo_id: int,
    dias_semana: str = "",
    motivo: str = "",
) -> bool:
    """Envía alerta por Telegram cuando una promoción entra en revisión comunitaria."""
    bot_token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not bot_token or not chat_id:
        return False

    lineas = [
        "⚠️ Promoción marcada EN REVISIÓN por reportes comunitarios",
        f"🏦 Entidad: {entidad}",
        f"🏪 Comercio: {comercio}",
        f"📣 Cantidad de reportes: {reportes}",
        f"🆔 Promo ID: {promo_id}",
    ]
    if dias_semana:
        lineas.append(f"📅 Días: {dias_semana}")
    if motivo:
        lineas.append(f"💬 Último motivo: {motivo}")

    url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    try:
        resp = requests.post(
            url,
            json={"chat_id": chat_id, "text": "\n".join(lineas)[:4000]},
            timeout=10.0,
        )
        return 200 <= resp.status_code < 300
    except requests.RequestException:
        return False


_DIAS_ORDEN_INDICE = {
    "lunes": 0,
    "lun": 0,
    "martes": 1,
    "mar": 1,
    "miercoles": 2,
    "mie": 2,
    "jueves": 3,
    "jue": 3,
    "viernes": 4,
    "vie": 4,
    "sabado": 5,
    "sabados": 5,
    "sab": 5,
    "domingo": 6,
    "domingos": 6,
    "dom": 6,
}
_RANGO_DIAS_RE = re.compile(
    r"\b(lunes|lun|martes|mar|miercoles|mie|jueves|jue|viernes|vie|sabados?|sab|domingos?|dom)"
    r"\s*(?:a|al|-)\s*"
    r"(lunes|lun|martes|mar|miercoles|mie|jueves|jue|viernes|vie|sabados?|sab|domingos?|dom)\b"
)


def _coincide_dia_promo(dias_semana: str, dia_buscado: str) -> int:
    """Devuelve 2 si coincide el día exacto (o rango), 1 si es 'Todos los días'/'Consultar', 0 si no coincide."""
    dia_norm = normalizar_texto(dia_buscado)
    if not dia_norm or dia_norm in {"todos", "todos los dias"}:
        return 2
    dias_norm = normalizar_texto(dias_semana)
    if not dias_norm:
        return 1
    if re.search(rf"\b{re.escape(dia_norm)}\b", dias_norm):
        return 2
    dia_idx = _DIAS_ORDEN_INDICE.get(dia_norm)
    if dia_idx is not None:
        if ("fin de semana" in dias_norm or "fines de semana" in dias_norm) and dia_idx in (5, 6):
            return 2
        if ("dias habiles" in dias_norm or "habiles" in dias_norm) and 0 <= dia_idx <= 4:
            return 2
        for m in _RANGO_DIAS_RE.finditer(dias_norm):
            ini = _DIAS_ORDEN_INDICE.get(m.group(1))
            fin = _DIAS_ORDEN_INDICE.get(m.group(2))
            if ini is not None and fin is not None:
                if ini <= fin and ini <= dia_idx <= fin:
                    return 2
                if ini > fin and (dia_idx >= ini or dia_idx <= fin):
                    return 2
    if (
        "todos los dias" in dias_norm
        or dias_norm == "todos"
        or "diario" in dias_norm
        or "toda la semana" in dias_norm
        or "consultar" in dias_norm
    ):
        return 1
    return 0


def _buscar_promo_para_reporte(
    promo_id: Optional[int],
    entidad: Optional[str],
    comercio: Optional[str],
    dia: Optional[str],
) -> Optional[dict]:
    """Busca una promoción en Turso (o SQLite) por promo_id o por entidad + comercio + dia."""
    sql_by_id = (
        "SELECT id, entidad, comercio, dias_semana, activa, "
        "COALESCE(reportes, 0) AS reportes, COALESCE(reportes_count, 0) AS reportes_count, "
        "COALESCE(en_revision, 0) AS en_revision, estado_auditoria "
        "FROM promociones WHERE id = ?"
    )
    sql_all = (
        "SELECT id, entidad, comercio, dias_semana, activa, "
        "COALESCE(reportes, 0) AS reportes, COALESCE(reportes_count, 0) AS reportes_count, "
        "COALESCE(en_revision, 0) AS en_revision, estado_auditoria "
        "FROM promociones"
    )

    if promo_id is not None:
        if usar_turso():
            rows = turso_query(sql_by_id, (promo_id,))
            return rows[0] if rows else None
        conn = get_db()
        try:
            row = conn.execute(sql_by_id, (promo_id,)).fetchone()
            return dict(row) if row else None
        finally:
            conn.close()

    ent_norm = normalizar_texto(entidad or "")
    com_norm = normalizar_texto(comercio or "")
    dia_limpio = (dia or "").strip()
    if not ent_norm or not com_norm:
        raise HTTPException(
            status_code=400,
            detail="Debe enviar 'promo_id' o los campos 'entidad' y 'comercio' (con 'dia' opcional).",
        )

    if usar_turso():
        candidatas = turso_query(sql_all)
    else:
        conn = get_db()
        try:
            candidatas = [dict(r) for r in conn.execute(sql_all).fetchall()]
        finally:
            conn.close()

    mejor_score: Tuple[int, int, int, int] = (-1, -1, -1, -1)
    mejor_row: Optional[dict] = None
    for row in candidatas:
        r_ent = normalizar_texto(row.get("entidad", ""))
        r_com = normalizar_texto(row.get("comercio", ""))

        if r_ent == ent_norm:
            ent_score = 2
        elif ent_norm in r_ent or r_ent in ent_norm:
            ent_score = 1
        else:
            continue

        if r_com == com_norm:
            com_score = 2
        elif com_norm in r_com or r_com in com_norm:
            com_score = 1
        else:
            continue

        dia_score = _coincide_dia_promo(str(row.get("dias_semana") or ""), dia_limpio) if dia_limpio else 2
        if dia_score == 0:
            continue

        activa_score = 1 if int(row.get("activa") or 0) == 1 else 0
        score = (activa_score, ent_score, com_score, dia_score)
        if score > mejor_score:
            mejor_score = score
            mejor_row = row

    return mejor_row


def _registrar_reporte_en_db(promo_id: int, motivo: str) -> dict:
    """Incrementa reportes en Turso (o SQLite) y marca en_revision = 1 si reportes >= 2."""
    ahora = datetime.now(TZ_ART).strftime("%d/%m/%Y %H:%M")

    if usar_turso():
        resultados = turso_execute_pipeline([
            ("BEGIN", ()),
            (
                "INSERT INTO reportes_usuarios (promo_id, motivo, fecha_hora) VALUES (?, ?, ?)",
                (promo_id, motivo, ahora),
            ),
            (
                "UPDATE promociones "
                "SET reportes = COALESCE(reportes, 0) + 1, "
                "    reportes_count = COALESCE(reportes_count, 0) + 1 "
                "WHERE id = ?",
                (promo_id,),
            ),
            (
                "UPDATE promociones "
                "SET en_revision = 1, estado_auditoria = 'En revisión' "
                "WHERE id = ? AND COALESCE(reportes, 0) >= 2",
                (promo_id,),
            ),
            (
                "SELECT id, entidad, comercio, dias_semana, "
                "COALESCE(reportes, 0) AS reportes, "
                "COALESCE(reportes_count, 0) AS reportes_count, "
                "COALESCE(en_revision, 0) AS en_revision, "
                "estado_auditoria "
                "FROM promociones WHERE id = ?",
                (promo_id,),
            ),
            ("COMMIT", ()),
        ])
        return resultados[4][0]

    conn = get_db()
    try:
        cur = conn.cursor()
        cur.execute(
            "INSERT INTO reportes_usuarios (promo_id, motivo, fecha_hora) VALUES (?, ?, ?)",
            (promo_id, motivo, ahora),
        )
        cur.execute(
            "UPDATE promociones "
            "SET reportes = COALESCE(reportes, 0) + 1, "
            "    reportes_count = COALESCE(reportes_count, 0) + 1 "
            "WHERE id = ?",
            (promo_id,),
        )
        cur.execute(
            "UPDATE promociones "
            "SET en_revision = 1, estado_auditoria = 'En revisión' "
            "WHERE id = ? AND COALESCE(reportes, 0) >= 2",
            (promo_id,),
        )
        conn.commit()
        row = cur.execute(
            "SELECT id, entidad, comercio, dias_semana, "
            "COALESCE(reportes, 0) AS reportes, "
            "COALESCE(reportes_count, 0) AS reportes_count, "
            "COALESCE(en_revision, 0) AS en_revision, "
            "estado_auditoria "
            "FROM promociones WHERE id = ?",
            (promo_id,),
        ).fetchone()
        return dict(row)
    finally:
        conn.close()


@app.on_event("startup")
def startup_asegurar_esquema():
    try:
        asegurar_columnas_reportes()
    except Exception:
        # Si Turso no responde durante el arranque, se reintentará al primer request.
        pass
    try:
        asegurar_tablas_monitoreo()
    except Exception:
        # Si Turso no responde durante el arranque, se reintentará al primer uso.
        pass


def get_promos_vigentes() -> List[dict]:
    """Devuelve las promociones activas y no vencidas desde caché en memoria (TTL 10 min)."""
    with _cache_lock:
        ahora = time.monotonic()
        if _promos_cache["data"] is not None and ahora < _promos_cache["expires_at"]:
            return _promos_cache["data"]

        if usar_turso():
            try:
                asegurar_columnas_reportes()
                try:
                    data = turso_query(SQL_PROMOS_VIGENTES)
                except RuntimeError as exc:
                    if _es_error_columna_inexistente(exc):
                        logger.warning(
                            "Columnas opcionales aún ausentes en Turso; usando SELECT de respaldo: %s",
                            exc,
                        )
                        data = turso_query(SQL_PROMOS_VIGENTES_FALLBACK)
                    else:
                        raise
            except (requests.RequestException, RuntimeError, ValueError) as exc:
                raise HTTPException(
                    status_code=502,
                    detail=f"Error al consultar promociones en Turso: {exc}",
                )
        else:
            asegurar_columnas_reportes()
            conn = get_db()
            try:
                cur = conn.cursor()
                try:
                    rows = cur.execute(SQL_PROMOS_VIGENTES).fetchall()
                except sqlite3.OperationalError as exc:
                    if _es_error_columna_inexistente(exc):
                        logger.warning(
                            "Columnas opcionales aún ausentes en SQLite; usando SELECT de respaldo: %s",
                            exc,
                        )
                        rows = cur.execute(SQL_PROMOS_VIGENTES_FALLBACK).fetchall()
                    else:
                        raise
                data = [dict(r) for r in rows]
            finally:
                conn.close()

        global _promos_cache_version
        _promos_cache["data"] = data
        _promos_cache["expires_at"] = time.monotonic() + CACHE_TTL_SECONDS
        _promos_cache_version += 1
        clear_combos_cache()
        return data


def _obtener_promos_cache_version() -> int:
    """Devuelve la versión entera monotónica actual del caché de /promos."""
    with _cache_lock:
        return _promos_cache_version


def clear_combos_cache() -> None:
    """Invalida el caché en memoria de /combos."""
    with _combos_cache_lock:
        _combos_cache.clear()


def clear_promos_cache() -> None:
    """Invalida el caché en memoria de promociones y sus derivados (/combos)."""
    global _promos_cache_version
    with _cache_lock:
        _promos_cache["data"] = None
        _promos_cache["expires_at"] = 0.0
        _promos_cache_version += 1
    clear_combos_cache()


def calcular_ahorro(porcentaje: float, tope: float, monto: float):
    if monto <= 0 or porcentaje <= 0:
        return 0.0, float(monto)
    bruto = monto * (porcentaje / 100.0)
    reintegro = min(bruto, tope) if tope > 0 else bruto
    neto = max(float(monto) - reintegro, 0.0)
    return round(reintegro, 2), round(neto, 2)

@app.get("/health")
def health_check():
    return {"status": "ok"}

@app.post("/cache/clear")
def limpiar_cache():
    clear_promos_cache()
    clear_asistente_cache()
    clear_combos_cache()
    return {
        "status": "ok",
        "cache_cleared": True,
        "asistente_cache_cleared": True,
        "combos_cache_cleared": True,
    }


# Mapa de jerarquía geográfica: localidad/región -> etiquetas padre aceptadas
JERARQUIA_ZONAS = {
    "mar del plata": ["buenos aires (costa)", "prov. de bs. as.", "buenos aires", "pba"],
    "pinamar / cariló": ["buenos aires (costa)", "prov. de bs. as.", "buenos aires", "pba", "pinamar", "cariló", "carilo"],
    "villa gesell": ["buenos aires (costa)", "prov. de bs. as.", "buenos aires", "pba", "gesell"],
    "necochea / miramar": ["buenos aires (costa)", "prov. de bs. as.", "buenos aires", "pba"],
    "partido de la costa": ["buenos aires (costa)", "prov. de bs. as.", "buenos aires", "pba"],
    "la plata": ["prov. de bs. as.", "buenos aires", "pba"],
    "tandil": ["prov. de bs. as.", "buenos aires", "pba"],
    "bahía blanca": ["prov. de bs. as.", "buenos aires", "pba"],
    "tigre / nordelta": ["gba", "amba", "prov. de bs. as.", "buenos aires"],
    "pilar": ["gba", "amba", "prov. de bs. as.", "buenos aires"],
    "bariloche": ["río negro", "rio negro", "patagonia"],
    "san martín de los andes": ["neuquén", "neuquen", "patagonia"],
    "villa la angostura": ["neuquén", "neuquen", "patagonia"],
    "el calafate": ["santa cruz", "patagonia"],
    "ushuaia": ["tierra del fuego", "patagonia"],
    "puerto madryn": ["chubut", "patagonia"],
    "villa carlos paz": ["córdoba", "cordoba"],
    "córdoba capital": ["córdoba", "cordoba"],
    "rosario": ["santa fe"],
    "mendoza capital": ["mendoza"],
    "salta capital": ["salta"],
    "san miguel de tucumán": ["tucumán", "tucuman"],
    "caba": ["caba y gba", "amba", "prov. de bs. as."],
    "gba": ["caba y gba", "amba", "prov. de bs. as."],
    "noa": ['salta', 'tucumán', 'tucuman', 'jujuy', 'catamarca', 'la rioja', 'santiago del estero'],
    "nea": ['misiones', 'corrientes', 'chaco', 'formosa'],
    "litoral": ['santa fe', 'rosario', 'entre ríos', 'entre rios', 'corrientes', 'misiones', 'chaco', 'formosa'],
    "cuyo": ['mendoza', 'san juan', 'san luis'],
    "patagonia": ['río negro', 'rio negro', 'neuquén', 'neuquen', 'chubut', 'santa cruz', 'tierra del fuego', 'bariloche'],
    "salta": ['noa'],
    "tucumán": ['noa'],
    "jujuy": ['noa'],
    "misiones": ['nea', 'litoral'],
    "corrientes": ['nea', 'litoral'],
    "chaco": ['nea', 'litoral'],
    "entre ríos": ['litoral'],
    "mendoza": ['cuyo'],
    "san juan": ['cuyo'],
    "san luis": ['cuyo'],
    "neuquén": ['patagonia'],
    "chubut": ['patagonia'],
    "santa cruz": ['patagonia'],
    "tierra del fuego": ['patagonia'],
}

# Macro-regiones: expandir a provincias/localidades hijas
import unicodedata

COSTA_ATLANTICA_LOCALIDADES = (
    "costa atlantica",
    "mar del plata",
    "miramar",
    "pinamar",
    "villa gesell",
    "gesell",
    "carilo",
    "mar de ajo",
    "san bernardo",
    "santa teresita",
    "san clemente",
    "partido de la costa",
    "necochea",
    "monte hermoso",
    "costa esmeralda",
    "ostende",
    "valeria del mar",
    "chapadmalal",
    "mar chiquita",
    "santa clara",
)

_TOKENS_ZONA_GENERICOS = {
    "villa", "santa", "puerto", "monte", "costa", "partido",
    "capital", "provincia", "buenos", "aires", "ciudad", "region",
    "todos", "todas", "norte", "sur", "este", "oeste",
}


def _norm_zona(texto: str) -> str:
    n = unicodedata.normalize("NFD", str(texto or ""))
    return "".join(ch for ch in n if unicodedata.category(ch) != "Mn").lower().strip()

def _expandir_zona_consulta(zona_q: str) -> set:
    z = _norm_zona(zona_q)
    if not z:
        return set()
    if z == "costa atlantica":
        return set(COSTA_ATLANTICA_LOCALIDADES)
    return {z}

def _coincide_zona_exacta_jerarquica(zf: str, zi: str, item_texto: str = "") -> bool:
    if not zf or zf in ("todas las zonas", "todo el país", "todo el pais", "todos"):
        return True
    if zf == "costa atlantica":
        haystack = _norm_zona(f"{zi} {item_texto}")
        return any(kw in haystack for kw in COSTA_ATLANTICA_LOCALIDADES)
    if not zi or "todo el pais" in zi:
        return True
    if zf in zi or zi in zf:
        return True
    expandidas = _expandir_zona_consulta(zf)
    return any(ex in zi or zi in ex for ex in expandidas)

def _coincide_zona_fuzzy(zf: str, zi: str, item_texto: str = "") -> bool:
    if not zf:
        return False
    zona_resuelta = _detectar_zona_consulta_asistente(zf)
    if zona_resuelta:
        zr = _norm_zona(zona_resuelta)
        if zr and zr != zf and _coincide_zona_exacta_jerarquica(zr, zi, item_texto):
            return True

    if zi and "todo el pais" not in zi:
        zf_compact = re.sub(r"\s+", "", zf)
        zi_compact = re.sub(r"\s+", "", zi)
        if _fuzzy_similar(zf, zi) or _fuzzy_similar(zf_compact, zi_compact):
            return True
        zf_tokens = [
            t for t in re.findall(r"[a-z0-9]+", zf)
            if len(t) >= 5 and t not in _TOKENS_ZONA_GENERICOS
        ]
        zi_tokens = [
            t for t in re.findall(r"[a-z0-9]+", zi)
            if len(t) >= 5 and t not in _TOKENS_ZONA_GENERICOS
        ]
        for zt in zf_tokens:
            for itok in zi_tokens:
                if _fuzzy_similar(zt, itok):
                    return True

    zf_efectiva = _norm_zona(zona_resuelta) if zona_resuelta else zf
    if zf_efectiva == "costa atlantica":
        haystack = _norm_zona(f"{zi} {item_texto}")
        h_tokens = [
            t for t in re.findall(r"[a-z0-9]+", haystack)
            if len(t) >= 5 and t not in _TOKENS_ZONA_GENERICOS
        ]
        costa_tokens = [kw for kw in COSTA_ATLANTICA_LOCALIDADES if " " not in kw and len(kw) >= 5]
        for ht in h_tokens:
            if any(_fuzzy_similar(ht, kw) for kw in costa_tokens):
                return True

    return False

def coincide_zona_jerarquica(zona_filtro: str, zona_item: str, item_texto: str = "") -> bool:
    zf = _norm_zona(zona_filtro)
    zi = _norm_zona(zona_item or "todo el país")
    if _coincide_zona_exacta_jerarquica(zf, zi, item_texto):
        return True
    return _coincide_zona_fuzzy(zf, zi, item_texto)

def _detectar_entidades_en_consulta(
    consulta_norm: str,
    entidades_disponibles: set,
) -> Tuple[set, str]:
    """
    Detecta entidades explícitamente mencionadas en una consulta libre
    (priorizando frases compuestas como 'mercado pago', 'cuenta dni', 'naranja x')
    y devuelve (entidades_resueltas, consulta_sin_frases_entidad).
    """
    if not consulta_norm:
        return set(), ""

    candidatos_frase = sorted(
        set(entidades_disponibles) | set(_ENTIDAD_ALIASES.keys()),
        key=lambda s: (len(s.split()), len(s)),
        reverse=True,
    )
    encontradas: set = set()
    restante = consulta_norm

    for cand in candidatos_frase:
        if not cand or cand in _TOKENS_ENTIDAD_GENERICOS:
            continue
        if len(cand) < 2:
            continue
        if re.search(rf"\b{re.escape(cand)}\b", restante):
            target = _ENTIDAD_ALIASES.get(cand, cand)
            if target in entidades_disponibles:
                encontradas.add(target)
                restante = re.sub(rf"\b{re.escape(cand)}\b", " ", restante)
            elif cand in entidades_disponibles:
                encontradas.add(cand)
                restante = re.sub(rf"\b{re.escape(cand)}\b", " ", restante)

    restante = re.sub(r"\s+", " ", restante).strip()
    return encontradas, restante


def _preparar_busqueda_libre(
    q_raw: Optional[str],
    entidades_disp_norm: set,
    rubros_disp_norm: set,
) -> Optional[dict]:
    """Prepara contexto para el parámetro `q` en GET /promos."""
    q_exp = _expandir_aliases_busqueda(q_raw)
    if not q_exp:
        return None

    entidades_q, resto_q = _detectar_entidades_en_consulta(q_exp, entidades_disp_norm)
    if not entidades_q and q_exp not in _TOKENS_GENERICOS_RUBRO:
        # Fallback fuzzy solo si la consulta completa apunta a una entidad (ej: "galisia", "santader")
        fuzzy_ent = {
            ent for ent in entidades_disp_norm
            if _entidad_coincide_fuzzy(q_exp, ent, threshold=0.84)
        }
        if fuzzy_ent:
            entidades_q = fuzzy_ent
            resto_q = ""

    texto_termino = resto_q if entidades_q else q_exp
    tokens_q = [
        t for t in re.findall(r"[a-z0-9]+", texto_termino)
        if len(t) >= 2 and t not in STOPWORDS_ES
    ]
    query_compact = "".join(tokens_q)

    es_rubro_generico = bool(
        texto_termino
        and (
            texto_termino in rubros_disp_norm
            or any(t in _TOKENS_GENERICOS_RUBRO for t in tokens_q)
            or any(
                texto_termino in sin_set and texto_termino in _TOKENS_GENERICOS_RUBRO
                for sin_set in SINONIMOS_RUBRO.values()
            )
        )
    )
    rubros_q = (
        _resolver_rubros_filtro(texto_termino, rubros_disp_norm, threshold=0.80)
        if es_rubro_generico
        else set()
    )
    if not rubros_q and texto_termino and not entidades_q:
        # También cubre sinónimos de rubro exactos tipo "nafta", "combustible", "super", "farmacia"
        for rubro_nombre, sin_set in SINONIMOS_RUBRO.items():
            if texto_termino in _TOKENS_GENERICOS_RUBRO and texto_termino in sin_set:
                rubros_q = _resolver_rubros_filtro(rubro_nombre, rubros_disp_norm, threshold=0.80)
                break

    return {
        "q_exp": q_exp,
        "entidades_q": entidades_q,
        "tokens_q": tokens_q,
        "query_compact": query_compact,
        "rubros_q": rubros_q,
    }


def _score_busqueda_libre_promo(item: dict, ctx_q: dict) -> int:
    """Devuelve score > 0 si la promo coincide con `q`, o 0 si no coincide."""
    entidad_n = normalizar_texto(item.get("entidad", ""))
    comercio_n = normalizar_texto(item.get("comercio", ""))
    rubro_n = normalizar_texto(item.get("rubro", ""))

    entidades_q = ctx_q["entidades_q"]
    tokens_q = ctx_q["tokens_q"]
    query_compact = ctx_q["query_compact"]
    rubros_q = ctx_q["rubros_q"]

    if entidades_q and entidad_n not in entidades_q:
        return 0

    if entidades_q and not tokens_q and not rubros_q:
        return 10

    score = 8 if entidades_q else 0

    matched_term = False
    if tokens_q:
        match_com, bonus_com = _evaluar_match_comercio(tokens_q, query_compact, comercio_n)
        if match_com:
            matched_term = True
            com_compact = re.sub(r"\s+", "", comercio_n)
            if query_compact and com_compact == query_compact:
                score += 12
            elif query_compact and com_compact.startswith(query_compact):
                score += 10
            else:
                score += 6 + bonus_com

    if rubros_q and rubro_n in rubros_q:
        matched_term = True
        score += 5

    if not matched_term and tokens_q:
        # Fallback para búsquedas por palabra dentro de comercio/rubro (y entidad solo si no es token genérico de rubro)
        if all(
            _token_coincide_texto(tok, comercio_n)
            or _token_coincide_texto(tok, rubro_n)
            or (tok not in _TOKENS_GENERICOS_RUBRO and _token_coincide_texto(tok, entidad_n))
            for tok in tokens_q
        ):
            matched_term = True
            score += 4

    return score if matched_term else 0


@app.get("/promos")
def listar_promociones(
    entidades: Optional[str] = Query(None, description="Entidades separadas por coma, ej: Banco Macro,BBVA"),
    rubro: Optional[str] = Query(None, description="Rubro exacto, ej: Supermercados, Gastronomía"),
    dia: Optional[str] = Query(None, description="Día puntual, ej: Miércoles, Domingo"),
    zona: Optional[str] = Query(None, description="Zona geográfica, ej: AMBA"),
    q: Optional[str] = Query(None, description="Búsqueda libre por comercio, entidad o rubro (tolera typos)"),
    solo_verificadas: bool = Query(False, description="Excluir promociones en revisión o no verificadas"),
    excluir_pendientes: bool = Query(False, description="Excluir promociones con estado_auditoria = Pendiente_verificacion"),
    monto_simulador: float = Query(0.0, ge=0, description="Monto de compra para calcular reintegro real en pesos"),
):
    rows = get_promos_vigentes()

    ent_norm_set = {normalizar_texto(e) for e in entidades.split(",") if e.strip()} if entidades else set()
    entidades_disp_norm = {normalizar_texto(r.get("entidad", "")) for r in rows if r.get("entidad")}
    ent_resueltas = (
        _resolver_entidades_filtro(ent_norm_set, entidades_disp_norm, threshold=0.82)
        if ent_norm_set
        else set()
    )
    rubro_exp = _expandir_aliases_busqueda(rubro)
    zona_exp = _expandir_aliases_busqueda(zona)
    rubros_disp_norm = {normalizar_texto(r.get("rubro", "")) for r in rows if r.get("rubro")}
    rubro_activo = bool(rubro_exp and normalizar_texto(rubro_exp) != "todos")
    rubros_resueltos = (
        _resolver_rubros_filtro(rubro_exp, rubros_disp_norm, threshold=0.80)
        if rubro_activo
        else set()
    )
    q_texto = q.strip() if isinstance(q, str) else ""
    ctx_q = _preparar_busqueda_libre(q_texto, entidades_disp_norm, rubros_disp_norm) if q_texto else None
    resultados = []
    q_scores: dict[int, int] = {}

    for r in rows:
        item = dict(r)
        en_revision = bool(
            int(item.get("en_revision") or 0) == 1
            or item.get("estado_auditoria") == "En revisión"
        )
        item["en_revision"] = en_revision
        item["reportes"] = int(item.get("reportes") or 0)
        item["ultima_verificacion"] = formatear_ultima_verificacion(
            item.get("ultima_verificacion"),
            item.get("ultima_actualizacion"),
        )
        item["url_fuente"] = resolver_url_fuente(
            str(item.get("entidad") or ""),
            item.get("url_fuente"),
        )
        item["url_fuente_es_generica"] = normalizar_url_fuente_es_generica(
            item.get("url_fuente_es_generica")
        )
        texto_tope = " ".join(
            str(item.get(k) or "") for k in ("vigencia_detalle", "exclusiones_criticas", "condiciones")
        ).lower()
        tope_val = float(item.get("tope_reintegro") or 0)
        sin_tope_confirmado = (
            tope_val == 0
            and any(frase in texto_tope for frase in ("sin tope", "sin límite", "sin limite"))
        )
        item["sin_tope_confirmado"] = sin_tope_confirmado
        item["tope_label"] = (
            f"Tope ${int(round(tope_val)):,}".replace(",", ".")
            if tope_val > 0
            else ("Sin tope" if sin_tope_confirmado else "Consultar tope en legales")
        )
        item["url_comercio_oficial"] = normalizar_url_comercio_oficial(
            item.get("url_comercio_oficial")
        )
        excl_tags, excl_hab_super, excl_hab_texto = serializar_exclusiones_respuesta(item)
        item["exclusiones_tags"] = excl_tags
        item["exclusiones_habituales_super"] = excl_hab_super
        item["exclusiones_habituales_texto"] = excl_hab_texto
        item["fecha_fin"] = str(item.get("fecha_fin") or "").strip()
        item["fuente"] = str(item.get("fuente") or "").strip()
        item["estado_auditoria"] = str(item.get("estado_auditoria") or "Verificada").strip() or "Verificada"
        if solo_verificadas and (en_revision or item["estado_auditoria"] != "Verificada"):
            continue
        if excluir_pendientes and item["estado_auditoria"] == "Pendiente_verificacion":
            continue
        if ent_norm_set and normalizar_texto(item["entidad"]) not in ent_resueltas:
            continue
        if rubro_activo and normalizar_texto(item["rubro"]) not in rubros_resueltos:
            continue
        item["rubro"] = _normalizar_rubro_canonico(item.get("rubro")) or item.get("rubro")
        if dia and normalizar_texto(dia) not in {"todos", "todos los dias"}:
            if _coincide_dia_promo(str(item.get("dias_semana", "")), dia) == 0:
                continue
        texto_zona = " ".join(str(item.get(k) or "") for k in ("comercio", "vigencia_detalle", "exclusiones_criticas"))
        if zona_exp and not coincide_zona_jerarquica(zona_exp, str(item.get("zona_geografica", "Todo el país")), texto_zona):
            continue
        if ctx_q is not None:
            q_score = _score_busqueda_libre_promo(item, ctx_q)
            if q_score <= 0:
                continue
            q_scores[id(item)] = q_score

        ahorro, neto = calcular_ahorro(
            float(item.get("porcentaje") or 0),
            float(item.get("tope_reintegro") or 0),
            monto_simulador,
        )
        item["ahorro_simulado"] = ahorro
        item["neto_simulado"] = neto
        resultados.append(item)

    if ctx_q is not None:
        if monto_simulador > 0:
            resultados.sort(
                key=lambda x: (q_scores.get(id(x), 0), x["ahorro_simulado"], x["porcentaje"]),
                reverse=True,
            )
        else:
            resultados.sort(
                key=lambda x: (q_scores.get(id(x), 0), x["porcentaje"], x["tope_reintegro"]),
                reverse=True,
            )
    elif monto_simulador > 0:
        resultados.sort(key=lambda x: (x["ahorro_simulado"], x["porcentaje"]), reverse=True)
    else:
        resultados.sort(key=lambda x: (x["porcentaje"], x["tope_reintegro"]), reverse=True)

    return {"total": len(resultados), "items": resultados}


@app.post("/promos/reportar")
def reportar_promocion_comunitaria(payload: ReporteComunitarioIn):
    motivo = (payload.motivo or "").strip() or "Promoción desactualizada"

    try:
        asegurar_columnas_reportes()
        promo = _buscar_promo_para_reporte(
            promo_id=payload.promo_id,
            entidad=payload.entidad,
            comercio=payload.comercio,
            dia=payload.dia,
        )
        if not promo:
            raise HTTPException(status_code=404, detail="Promoción no encontrada")

        target_id = int(promo["id"])
        nuevo_estado = _registrar_reporte_en_db(target_id, motivo)
    except HTTPException:
        raise
    except (requests.RequestException, RuntimeError, ValueError, IndexError) as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Error al registrar el reporte en Turso: {exc}",
        )

    reportes = int(nuevo_estado.get("reportes") or 0)
    en_revision = bool(int(nuevo_estado.get("en_revision") or 0) == 1)
    cache_cleared = False
    telegram_notificado = False

    if reportes >= 2:
        clear_promos_cache()
        clear_asistente_cache()
        cache_cleared = True
        telegram_notificado = enviar_notificacion_telegram_revision(
            entidad=str(nuevo_estado.get("entidad") or payload.entidad or ""),
            comercio=str(nuevo_estado.get("comercio") or payload.comercio or ""),
            reportes=reportes,
            promo_id=target_id,
            dias_semana=str(nuevo_estado.get("dias_semana") or payload.dia or ""),
            motivo=motivo,
        )

    return {
        "ok": True,
        "promo_id": target_id,
        "entidad": nuevo_estado.get("entidad"),
        "comercio": nuevo_estado.get("comercio"),
        "dias_semana": nuevo_estado.get("dias_semana"),
        "reportes": reportes,
        "reportes_count": int(nuevo_estado.get("reportes_count") or reportes),
        "en_revision": en_revision,
        "estado_auditoria": nuevo_estado.get("estado_auditoria"),
        "cache_cleared": cache_cleared,
        "telegram_notificado": telegram_notificado,
    }


@app.post("/promos/{promo_id}/reportar")
def reportar_promocion(promo_id: int, payload: ReporteIn):
    motivos_validos = {"Ya venció", "No aplicó en el local", "Cambió el tope o día"}
    if payload.motivo not in motivos_validos:
        raise HTTPException(status_code=400, detail=f"Motivo inválido. Usar uno de: {sorted(motivos_validos)}")

    try:
        asegurar_columnas_reportes()
        promo = _buscar_promo_para_reporte(promo_id=promo_id, entidad=None, comercio=None, dia=None)
        if not promo:
            raise HTTPException(status_code=404, detail="Promoción no encontrada")
        nuevo_estado = _registrar_reporte_en_db(promo_id, payload.motivo)
    except HTTPException:
        raise
    except (requests.RequestException, RuntimeError, ValueError, IndexError) as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Error al registrar el reporte en Turso: {exc}",
        )

    reportes = int(nuevo_estado.get("reportes") or 0)
    en_revision = bool(int(nuevo_estado.get("en_revision") or 0) == 1)

    clear_promos_cache()
    clear_asistente_cache()
    if reportes >= 2:
        enviar_notificacion_telegram_revision(
            entidad=str(nuevo_estado.get("entidad") or ""),
            comercio=str(nuevo_estado.get("comercio") or ""),
            reportes=reportes,
            promo_id=promo_id,
            dias_semana=str(nuevo_estado.get("dias_semana") or ""),
            motivo=payload.motivo,
        )

    return {
        "ok": True,
        "promo_id": promo_id,
        "reportes": reportes,
        "reportes_count": int(nuevo_estado.get("reportes_count") or reportes),
        "en_revision": en_revision,
        "estado_auditoria": nuevo_estado["estado_auditoria"],
    }

_COMBOS_BILLETERAS = frozenset({
    "MODO",
    "Mercado Pago",
    "Personal Pay",
    "Ualá",
    "Naranja X",
    "Cuenta DNI",
    "Buepp",
})
_COMBOS_MAX_ITEMS = 10


def _calcular_combos(rows: Sequence[dict], dia: Optional[str] = None) -> dict[str, Any]:
    """
    Calcula combinaciones Banco + Billetera en el mismo rubro y comercio en tiempo
    casi lineal:
      1. Pre-filtra en una sola pasada y cachea la normalización canónica de rubro.
      2. Indexa por (rubro_canonico, comercio_normalizado) separando billeteras y bancos.
      3. Deduplica por (rubro, comercio, entidad) conservando el mejor nivel (mayor
         porcentaje y tope) antes de cruzar pares, evitando explosiones combinatorias
         cuando una entidad aporta múltiples niveles/segmentos en el mismo comercio.
    """
    dia_limpio = str(dia or "").strip()
    patron_dia = re.compile(rf"\b{re.escape(dia_limpio)}\b", flags=re.I) if dia_limpio else None

    rubro_cache: dict[Any, str] = {}
    billeteras_idx: dict[Tuple[str, str], dict[str, Tuple[Tuple[int, float, int], int, int, dict]]] = {}
    bancos_idx: dict[Tuple[str, str], dict[str, Tuple[Tuple[int, float, int], int, int, dict]]] = {}

    for idx, item in enumerate(rows):
        if int(item.get("en_revision") or 0) == 1:
            continue
        estado_auditoria = "Verificada" if item.get("estado_auditoria") is None else item.get("estado_auditoria")
        if estado_auditoria != "Verificada":
            continue
        pct_float = float(item.get("porcentaje") or 0)
        if pct_float <= 0:
            continue
        if str(item.get("estado_acumulable", "")).startswith("No acumulable"):
            continue
        if patron_dia is not None and not patron_dia.search(str(item.get("dias_semana", ""))):
            continue

        comercio_raw = str(item.get("comercio") or "")
        if not comercio_raw.strip():
            continue
        comercios_norm = {c.strip().lower() for c in comercio_raw.split("/") if c.strip()}
        if not comercios_norm:
            continue

        entidad = str(item.get("entidad") or "").strip()
        if not entidad:
            continue

        raw_rubro = item.get("rubro")
        rubro = rubro_cache.get(raw_rubro)
        if rubro is None:
            rubro = _normalizar_rubro_canonico(raw_rubro) or str(raw_rubro or "")
            rubro_cache[raw_rubro] = rubro

        pct_int = int(pct_float)
        tope_float = float(item.get("tope_reintegro") or 0)
        rank = (pct_int, tope_float, -idx)
        target_idx = billeteras_idx if entidad in _COMBOS_BILLETERAS else bancos_idx

        for com in comercios_norm:
            clave_bucket = (rubro, com)
            bucket = target_idx.get(clave_bucket)
            if bucket is None:
                bucket = {}
                target_idx[clave_bucket] = bucket
            prev = bucket.get(entidad)
            if prev is None or rank > prev[0]:
                bucket[entidad] = (rank, idx, pct_int, item)

    if not billeteras_idx or not bancos_idx:
        return {"total": 0, "items": []}

    if len(billeteras_idx) <= len(bancos_idx):
        buckets_iter = (
            (clave_bucket, bills_map, bancos_idx.get(clave_bucket))
            for clave_bucket, bills_map in billeteras_idx.items()
        )
    else:
        buckets_iter = (
            (clave_bucket, billeteras_idx.get(clave_bucket), bancs_map)
            for clave_bucket, bancs_map in bancos_idx.items()
        )

    mejores_por_clave: dict[Tuple[str, str, str], Tuple[Tuple[int, int, int], dict[str, Any]]] = {}

    for (rubro, com), bills_map, bancs_map in buckets_iter:
        if not bills_map or not bancs_map:
            continue
        com_nombre = com.title()
        for ent_bill, (_, idx_bill, pct_bill, item_bill) in bills_map.items():
            for ent_banc, (_, idx_banc, pct_banc, item_banc) in bancs_map.items():
                if ent_bill == ent_banc:
                    continue
                clave = (
                    ent_bill if ent_bill < ent_banc else ent_banc,
                    ent_banc if ent_bill < ent_banc else ent_bill,
                    com_nombre,
                )
                pct_total = pct_bill + pct_banc
                if idx_bill < idx_banc:
                    e1, p1, it1 = ent_bill, pct_bill, item_bill
                    e2, p2, it2 = ent_banc, pct_banc, item_banc
                else:
                    e1, p1, it1 = ent_banc, pct_banc, item_banc
                    e2, p2, it2 = ent_bill, pct_bill, item_bill

                combo_rank = (pct_total, -min(idx_bill, idx_banc), -max(idx_bill, idx_banc))
                prev_combo = mejores_por_clave.get(clave)
                if prev_combo is None or combo_rank > prev_combo[0]:
                    mejores_por_clave[clave] = (
                        combo_rank,
                        {
                            "comercio": com_nombre,
                            "rubro": rubro,
                            "entidad_1": e1,
                            "porcentaje_1": p1,
                            "entidad_2": e2,
                            "porcentaje_2": p2,
                            "porcentaje_combinado": pct_total,
                            "paso_1": it1.get("rail_pago") or it1.get("medio_pago") or "",
                            "paso_2": it2.get("rail_pago") or it2.get("medio_pago") or "",
                        },
                    )

    combos_ordenados = [
        entry[1]
        for entry in sorted(
            mejores_por_clave.values(),
            key=lambda entry: (
                -entry[1]["porcentaje_combinado"],
                entry[1]["comercio"],
                entry[1]["entidad_1"],
                entry[1]["entidad_2"],
            ),
        )
    ]
    return {"total": len(combos_ordenados), "items": combos_ordenados[:_COMBOS_MAX_ITEMS]}


@app.get("/combos")
def listar_combos(dia: Optional[str] = Query(None, description="Día de la semana, ej: Domingo")):
    rows = get_promos_vigentes()
    clave_dia = str(dia or "").strip().lower()
    cache_version = _obtener_promos_cache_version()
    ahora = time.monotonic()

    with _combos_cache_lock:
        entrada = _combos_cache.get(clave_dia)
        if (
            entrada is not None
            and entrada["cache_version"] == cache_version
            and ahora < entrada["expires_at"]
        ):
            return entrada["data"]

    resultado = _calcular_combos(rows, dia=dia)

    with _combos_cache_lock:
        expiradas = [k for k, v in _combos_cache.items() if ahora >= v["expires_at"]]
        for k in expiradas:
            _combos_cache.pop(k, None)
        if len(_combos_cache) >= COMBOS_CACHE_MAX_ENTRIES and clave_dia not in _combos_cache:
            _combos_cache.clear()
        _combos_cache[clave_dia] = {
            "cache_version": cache_version,
            "expires_at": time.monotonic() + CACHE_TTL_SECONDS,
            "data": resultado,
        }

    return resultado


def _asegurar_division_en_respuesta(respuesta: str, division_optima: Optional[dict]) -> str:
    """
    Garantiza que, cuando conviene dividir el pago, la respuesta textual incluya
    los números exactos calculados en Python (sin depender de que la IA no los omita).
    """
    if not division_optima or not division_optima.get("conviene_dividir"):
        return respuesta
    resumen = (division_optima.get("resumen_texto") or "").strip()
    if not resumen:
        return respuesta

    ahorro_div = division_optima["ahorro_total_dividido"]
    ahorro_extra = division_optima["ahorro_extra"]
    contiene_total = (
        fmt_pesos_ar_exacto(ahorro_div) in respuesta
        or fmt_pesos_ar(ahorro_div) in respuesta
    )
    contiene_extra = (
        fmt_pesos_ar_exacto(ahorro_extra) in respuesta
        or fmt_pesos_ar(ahorro_extra) in respuesta
    )
    if contiene_total and contiene_extra:
        return respuesta
    return f"{respuesta}\n\nDesglose exacto de división óptima de pagos:\n{resumen}"


@app.post("/asistente")
@limiter.limit(RATE_LIMIT_ASISTENTE)
def consultar_asistente(request: Request, payload: AsistenteIn):
    pregunta = payload.pregunta.strip()
    if not pregunta:
        raise HTTPException(status_code=400, detail="La pregunta no puede estar vacía.")

    clave_cache = _construir_clave_cache_asistente(
        pregunta,
        payload.bancos,
        payload.dia,
        payload.monto,
    )
    respuesta_cacheada = _obtener_respuesta_cache_asistente(clave_cache)
    if respuesta_cacheada is not None:
        respuesta_cacheada["cached"] = True
        respuesta_cacheada.setdefault("respaldo", False)
        filtros_cache = respuesta_cacheada.get("filtros_aplicados") or {}
        _registrar_metrica_asistente(
            pregunta=pregunta,
            bancos=payload.bancos or filtros_cache.get("bancos"),
            dia=filtros_cache.get("dia") or payload.dia,
            monto=filtros_cache.get("monto") if filtros_cache.get("monto") is not None else payload.monto,
            cached=True,
            fallback=False,
        )
        promos_cache = respuesta_cacheada.get("promos") or []
        nivel_cache = int(respuesta_cacheada.get("nivel_match") or 0)
        if not promos_cache or nivel_cache in (2, 3):
            bancos_cache = payload.bancos or filtros_cache.get("bancos") or []
            _registrar_busqueda_fallida_no_bloqueante(
                query=pregunta,
                entidad_filtro=", ".join(b.strip() for b in bancos_cache if b and b.strip()),
                zona_filtro=str(filtros_cache.get("zona") or _detectar_zona_consulta_asistente(normalizar_texto(pregunta))),
                nivel_fallback=0 if not promos_cache else nivel_cache,
                origen="chat",
            )
        return respuesta_cacheada

    items, filtros = consultar_promos_para_asistente(
        pregunta=pregunta,
        bancos=payload.bancos,
        dia=payload.dia,
        monto=payload.monto,
    )
    division_optima = filtros.get("division_optima")
    nivel_match = int(filtros.get("nivel_match") or 1)
    limite_tarjetas = 3 if nivel_match == 3 else 5
    promos_estructuradas = estructurar_promos_asistente(items, limite=limite_tarjetas)
    contexto = armar_contexto_promos(items, filtros)
    user_prompt = f"{contexto}\n\nPREGUNTA DEL USUARIO:\n{pregunta}"

    fallback = False
    try:
        respuesta, provider = llamar_proveedor_ia_con_timeout(
            SYSTEM_PROMPT_ASISTENTE,
            user_prompt,
            timeout=AI_TIMEOUT_SECONDS,
        )
        respuesta = _asegurar_division_en_respuesta(respuesta, division_optima)
    except TimeoutError as exc:
        fallback = True
        provider = "respaldo_local"
        respuesta = armar_respuesta_respaldo_local(
            pregunta=pregunta,
            items=items,
            filtros=filtros,
            motivo="timeout",
            error=exc,
        )
    except (HTTPException, Exception) as exc:
        fallback = True
        provider = "respaldo_local"
        respuesta = armar_respuesta_respaldo_local(
            pregunta=pregunta,
            items=items,
            filtros=filtros,
            motivo="error",
            error=exc,
        )

    resp_norm = (respuesta or "").lower()
    sin_coincidencia = any(
        frase in resp_norm
        for frase in (
            "no encontré promociones",
            "no encontre promociones",
            "no hay promociones",
            "sin promociones disponibles",
        )
    )
    promos_finales = (
        []
        if (not items or (nivel_match == 1 and sin_coincidencia))
        else promos_estructuradas
    )

    resultado = {
        "respuesta": respuesta,
        "promos": promos_finales,
        "nivel_match": nivel_match,
        "fallback_nota": filtros.get("fallback_nota") or None,
        "provider": provider,
        "fallback": fallback,
        "respaldo": fallback,
        "cached": False,
        "promos_consultadas": len(items),
        "filtros_aplicados": {
            "bancos": filtros["bancos"],
            "dia": filtros["dia"],
            "monto": filtros["monto"],
        },
        "division_optima": division_optima,
    }
    if not fallback:
        _guardar_respuesta_cache_asistente(clave_cache, resultado)
    _registrar_metrica_asistente(
        pregunta=pregunta,
        bancos=filtros["bancos"],
        dia=filtros["dia"],
        monto=filtros["monto"],
        items=items,
        cached=False,
        fallback=fallback,
    )
    nivel_match_actual = int(filtros.get("nivel_match") or 0)
    matches_exactos_actual = int(filtros.get("matches_exactos", len(items)))
    if not promos_finales or matches_exactos_actual == 0 or nivel_match_actual in (2, 3):
        if not promos_finales:
            nivel_fb_log = 0
        elif nivel_match_actual in (2, 3):
            nivel_fb_log = nivel_match_actual
        else:
            nivel_fb_log = 3
        _registrar_busqueda_fallida_no_bloqueante(
            query=pregunta,
            entidad_filtro=", ".join(filtros.get("bancos") or []),
            zona_filtro=str(filtros.get("zona") or ""),
            nivel_fallback=nivel_fb_log,
            origen="chat",
        )
    return resultado


@app.post("/errores/reportar")
def reportar_error_app(payload: ErrorReporteIn):
    mensaje = payload.mensaje.strip()
    if not mensaje:
        raise HTTPException(status_code=400, detail="El campo 'mensaje' no puede estar vacío.")

    try:
        registro = registrar_error_app(
            origen=payload.origen,
            mensaje=mensaje,
            detalle=payload.detalle,
        )
    except (requests.RequestException, RuntimeError, ValueError, sqlite3.Error) as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Error al guardar el reporte de error: {exc}",
        )

    telegram_notificado, omitida_antispam = enviar_alerta_telegram_error(
        origen=registro["origen"],
        mensaje=registro["mensaje"],
        detalle=registro["detalle"],
        fecha_hora=registro["fecha_hora"],
        error_id=registro.get("id"),
    )

    return {
        "ok": True,
        "id": registro["id"],
        "fecha_hora": registro["fecha_hora"],
        "origen": registro["origen"],
        "telegram_notificado": telegram_notificado,
        "alerta_omitida_antispam": omitida_antispam,
    }


@app.post("/metricas/evento")
def registrar_evento_metrica(payload: MetricaEventoIn):
    evento = payload.evento.strip()
    if not evento:
        raise HTTPException(status_code=400, detail="El campo 'evento' no puede estar vacío.")

    try:
        registro = registrar_metrica_uso(evento=evento, detalle=payload.detalle)
    except (requests.RequestException, RuntimeError, ValueError, sqlite3.Error) as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Error al registrar la métrica de uso: {exc}",
        )

    return {
        "ok": True,
        "id": registro["id"],
        "fecha_hora": registro["fecha_hora"],
        "evento": registro["evento"],
    }


@app.get("/metricas/resumen")
def consultar_resumen_metricas():
    try:
        return obtener_resumen_metricas(dias=7, limite_top=10, limite_errores=10)
    except (requests.RequestException, RuntimeError, ValueError, sqlite3.Error) as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Error al consultar el resumen de métricas: {exc}",
        )


def _filtrar_promos_seo(rubro_db: str, dia_nombre: str) -> List[dict]:
    """Filtra promociones vigentes (desde Turso/caché) por rubro y día para páginas SEO."""
    rows = get_promos_vigentes()
    rubro_norm = normalizar_texto(rubro_db)
    resultados = []
    for r in rows:
        item = dict(r)
        if normalizar_texto(item.get("rubro", "")) != rubro_norm:
            continue
        if _coincide_dia_promo(str(item.get("dias_semana") or ""), dia_nombre) <= 0:
            continue
        resultados.append(item)

    resultados.sort(
        key=lambda x: (
            float(x.get("porcentaje") or 0),
            float(x.get("tope_reintegro") or 0),
        ),
        reverse=True,
    )
    return resultados


def _resumen_meta_seo(promos: List[dict], rubro_label: str, dia_label: str) -> Tuple[str, str]:
    """Genera sufijo de título y meta description dinámicos con datos reales."""
    if not promos:
        return (
            "",
            f"Consultá las promociones bancarias y billeteras en {rubro_label.lower()} para {dia_label.lower()} "
            f"y compará descuentos de toda la semana en Radar de Promociones.",
        )

    max_pct = max((float(p.get("porcentaje") or 0) for p in promos), default=0.0)
    pct_str = f"{int(round(max_pct))}%" if abs(max_pct - round(max_pct)) < 0.01 else f"{max_pct:g}%"
    entidades = []
    for p in promos:
        ent = str(p.get("entidad") or "").strip()
        if ent and ent not in entidades:
            entidades.append(ent)
        if len(entidades) >= 4:
            break
    ent_txt = f" con {', '.join(entidades)}" if entidades else ""
    plural = "promoción vigente" if len(promos) == 1 else "promociones vigentes"
    sufijo = f" — Hasta {pct_str} OFF" if max_pct > 0 else ""
    descripcion = (
        f"Encontrá {len(promos)} {plural} en {rubro_label.lower()} para {dia_label.lower()} "
        f"(hasta {pct_str} OFF){ent_txt}. Topes, medios de pago y bases oficiales en Radar de Promociones."
    )
    return sufijo, descripcion


@app.get("/descuentos-nafta-hoy", response_class=HTMLResponse, include_in_schema=False)
def seo_descuentos_nafta_hoy(request: Request):
    ahora = ahora_art()
    dia_hoy = DIAS_SEMANA_ES[ahora.weekday()]
    dia_slug = DIA_NOMBRE_A_SLUG.get(dia_hoy, normalizar_texto(dia_hoy))
    promos = _filtrar_promos_seo("Combustibles", dia_hoy)
    sufijo, meta_desc = _resumen_meta_seo(promos, "combustibles y nafta", f"hoy {dia_hoy}")
    html_out = render_pagina_promos_seo(
        titulo_h1=f"Descuentos en nafta y combustibles hoy ({dia_hoy})",
        title_tag=f"Descuentos en Nafta Hoy ({dia_hoy}){sufijo} | Radar de Promociones",
        meta_description=meta_desc,
        eyebrow=f"Combustibles hoy · {dia_hoy} (hora ART)",
        subtitulo=(
            f"Listado actualizado con los descuentos bancarios y billeteras vigentes hoy {dia_hoy} "
            f"en estaciones de servicio de Argentina (YPF, Shell, Axion, Puma y adheridas)."
        ),
        canonical_path="/descuentos-nafta-hoy",
        base_url=obtener_base_url(request),
        rubro_slug="combustibles",
        rubro_titulo="Combustibles y Nafta",
        dia_nombre=dia_hoy,
        dia_slug=dia_slug,
        fecha_art_str=ahora.strftime("%d/%m/%Y %H:%M"),
        promos=promos,
        resolver_url_fuente_fn=resolver_url_fuente,
        formatear_verificacion_fn=formatear_ultima_verificacion,
    )
    return HTMLResponse(content=html_out)


@app.get("/promos-supermercados-hoy", response_class=HTMLResponse, include_in_schema=False)
def seo_promos_supermercados_hoy(request: Request):
    ahora = ahora_art()
    dia_hoy = DIAS_SEMANA_ES[ahora.weekday()]
    dia_slug = DIA_NOMBRE_A_SLUG.get(dia_hoy, normalizar_texto(dia_hoy))
    promos = _filtrar_promos_seo("Supermercados", dia_hoy)
    sufijo, meta_desc = _resumen_meta_seo(promos, "supermercados", f"hoy {dia_hoy}")
    html_out = render_pagina_promos_seo(
        titulo_h1=f"Promos en supermercados hoy ({dia_hoy})",
        title_tag=f"Promos Supermercados Hoy ({dia_hoy}){sufijo} | Radar de Promociones",
        meta_description=meta_desc,
        eyebrow=f"Supermercados hoy · {dia_hoy} (hora ART)",
        subtitulo=(
            f"Todos los descuentos bancarios y billeteras vigentes hoy {dia_hoy} "
            f"en Coto, Carrefour, Jumbo, Disco, Vea, Changomás, Día y supermercados adheridos."
        ),
        canonical_path="/promos-supermercados-hoy",
        base_url=obtener_base_url(request),
        rubro_slug="supermercados",
        rubro_titulo="Supermercados",
        dia_nombre=dia_hoy,
        dia_slug=dia_slug,
        fecha_art_str=ahora.strftime("%d/%m/%Y %H:%M"),
        promos=promos,
        resolver_url_fuente_fn=resolver_url_fuente,
        formatear_verificacion_fn=formatear_ultima_verificacion,
    )
    return HTMLResponse(content=html_out)


@app.get("/promos/{rubro}/{dia}", response_class=HTMLResponse, include_in_schema=False)
def seo_promos_rubro_dia(request: Request, rubro: str, dia: str):
    ahora = ahora_art()
    dia_hoy = DIAS_SEMANA_ES[ahora.weekday()]
    base_url = obtener_base_url(request)

    rows_vigentes = get_promos_vigentes()
    rubros_db = sorted({str(r.get("rubro") or "").strip() for r in rows_vigentes if r.get("rubro")})

    rubro_info = resolver_rubro_seo(rubro, rubros_disponibles=rubros_db)
    dia_info = resolver_dia_seo(dia, dia_hoy_art=dia_hoy)
    if not rubro_info or not dia_info:
        return HTMLResponse(
            content=render_pagina_404_seo(base_url=base_url, path_solicitado=request.url.path),
            status_code=404,
        )

    promos = _filtrar_promos_seo(rubro_info["nombre_db"], dia_info["nombre"])
    dia_display = dia_info["nombre"]
    plural_dia_map = {
        "Lunes": "los lunes",
        "Martes": "los martes",
        "Miércoles": "los miércoles",
        "Jueves": "los jueves",
        "Viernes": "los viernes",
        "Sábado": "los sábados",
        "Domingo": "los domingos",
    }
    dia_frase = plural_dia_map.get(dia_display, dia_display.lower())
    sufijo, meta_desc = _resumen_meta_seo(promos, rubro_info["titulo"], dia_frase)
    canonical_path = f"/promos/{rubro_info['slug']}/{dia_info['slug']}"

    titulo_h1 = (
        f"Promos en {rubro_info['titulo']} {dia_frase}"
        if dia_display != "Todos los días"
        else f"Promos en {rubro_info['titulo']} (Todos los días)"
    )

    html_out = render_pagina_promos_seo(
        titulo_h1=titulo_h1,
        title_tag=f"Promos en {rubro_info['titulo']} {dia_display}{sufijo} | Radar de Promociones",
        meta_description=meta_desc,
        eyebrow=f"{rubro_info['titulo']} · {dia_display}",
        subtitulo=(
            f"Descuentos bancarios y billeteras vigentes en {rubro_info['titulo'].lower()} "
            f"para {dia_frase} en Argentina, con topes de reintegro y medios de pago verificados."
        ),
        canonical_path=canonical_path,
        base_url=base_url,
        rubro_slug=rubro_info["slug"],
        rubro_titulo=rubro_info["titulo"],
        dia_nombre=dia_display,
        dia_slug=dia_info["slug"],
        fecha_art_str=ahora.strftime("%d/%m/%Y %H:%M"),
        promos=promos,
        resolver_url_fuente_fn=resolver_url_fuente,
        formatear_verificacion_fn=formatear_ultima_verificacion,
    )
    return HTMLResponse(content=html_out)


@app.get("/privacidad", response_class=HTMLResponse, include_in_schema=False)
def pagina_privacidad(request: Request):
    return HTMLResponse(content=render_pagina_privacidad(base_url=obtener_base_url(request)))


@app.get("/robots.txt", response_class=PlainTextResponse, include_in_schema=False)
def serve_robots(request: Request):
    return PlainTextResponse(
        content=generar_robots_txt(base_url=obtener_base_url(request)),
        media_type="text/plain; charset=utf-8",
    )


@app.get("/sitemap.xml", include_in_schema=False)
def serve_sitemap(request: Request):
    fecha_iso = ahora_art().strftime("%Y-%m-%d")
    xml_body = generar_sitemap_xml(base_url=obtener_base_url(request), fecha_iso=fecha_iso)
    return Response(content=xml_body, media_type="application/xml; charset=utf-8")


BASE_DIR = os.path.dirname(os.path.abspath(__file__))
WEB_DIST_DIR = os.path.join(BASE_DIR, "web_dist")
WEB_DIST_INDEX = os.path.join(WEB_DIST_DIR, "index.html")
WEB_DIST_FAVICON = os.path.join(WEB_DIST_DIR, "favicon.ico")
WEB_DIST_EXPO_DIR = os.path.join(WEB_DIST_DIR, "_expo")
WEB_DIST_ASSETS_DIR = os.path.join(WEB_DIST_DIR, "assets")


@app.get("/app")
def servir_pwa():
    return FileResponse("mobile_pwa/index.html")

@app.api_route("/", methods=["GET", "HEAD"], include_in_schema=False)
def serve_root():
    if os.path.isfile(WEB_DIST_INDEX):
        return FileResponse(
            WEB_DIST_INDEX,
            media_type="text/html; charset=utf-8",
            headers={"Cache-Control": "no-cache"},
        )
    return FileResponse("mobile_pwa/index.html")

@app.api_route("/favicon.ico", methods=["GET", "HEAD"], include_in_schema=False)
def serve_favicon():
    if os.path.isfile(WEB_DIST_FAVICON):
        return FileResponse(WEB_DIST_FAVICON, media_type="image/x-icon")
    return FileResponse("mobile_pwa/icons/favicon.png", media_type="image/png")

@app.get("/manifest.json", include_in_schema=False)
def serve_manifest():
    return FileResponse("mobile_pwa/manifest.json", media_type="application/manifest+json")

@app.get("/sw.js", include_in_schema=False)
def serve_sw_root():
    return FileResponse(
        "mobile_pwa/sw.js",
        media_type="application/javascript",
        headers={"Cache-Control": "no-cache", "Service-Worker-Allowed": "/"},
    )

@app.get("/service-worker.js", include_in_schema=False)
def serve_sw():
    return FileResponse(
        "mobile_pwa/service-worker.js",
        media_type="application/javascript",
        headers={"Cache-Control": "no-cache", "Service-Worker-Allowed": "/"},
    )

@app.get("/icon-192.png", include_in_schema=False)
def serve_icon_192():
    return FileResponse("mobile_pwa/icons/icon-192.png", media_type="image/png")

@app.get("/icon-512.png", include_in_schema=False)
def serve_icon_512():
    return FileResponse("mobile_pwa/icons/icon-512.png", media_type="image/png")

@app.get("/icon.svg", include_in_schema=False)
def serve_icon():
    return FileResponse("mobile_pwa/icon.svg", media_type="image/svg+xml")

if os.path.isdir(WEB_DIST_EXPO_DIR):
    app.mount("/_expo", StaticFiles(directory=WEB_DIST_EXPO_DIR), name="expo_static")

if os.path.isdir(WEB_DIST_ASSETS_DIR):
    app.mount("/assets", StaticFiles(directory=WEB_DIST_ASSETS_DIR), name="web_assets")

app.mount("/pwa", StaticFiles(directory="mobile_pwa", html=True), name="pwa")

