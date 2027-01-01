import argparse
import base64
import calendar
import hashlib
import html
import json
import os
import re
import sys
import time
import unicodedata
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Sequence, Tuple
from urllib.parse import urlparse

import requests

try:
    from bs4 import BeautifulSoup
except ImportError:
    BeautifulSoup = None

TZ_AR = timezone(timedelta(hours=-3))
TURSO_TIMEOUT_SECONDS = 25.0
HTTP_TIMEOUT_SECONDS = 15.0
RENDER_CACHE_CLEAR_URL_DEFAULT = "https://radar-promociones.onrender.com/cache/clear"
BATCH_SIZE = 80
UMBRAL_CAIDA_MAXIMA = 0.65  # Abortar fuente si cae más del 50% respecto a Turso

HEADERS_HTTP = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/html;q=0.9, */*;q=0.8",
    "Accept-Language": "es-AR,es;q=0.9",
}

FEEDS_OFICIALES = [
    {"entidad": "MODO", "tipo_entidad": "Billetera", "nombre": "MODO Catálogo Web", "url": "https://www.modo.com.ar/promos"},
    {"entidad": "Banco Macro", "tipo_entidad": "Banco", "nombre": "Banco Macro Beneficios", "url": "https://www.macro.com.ar/beneficios"},
    {"entidad": "Banco Galicia", "tipo_entidad": "Banco", "nombre": "Banco Galicia Beneficios", "url": "https://www.galicia.ar/personas/promociones"},
    {"entidad": "Ualá", "tipo_entidad": "Billetera", "nombre": "Ualá Next.js", "url": "https://www.uala.com.ar/promociones"},
    {"entidad": "Banco Santander", "tipo_entidad": "Banco", "nombre": "Banco Santander Beneficios", "url": "https://www.santander.com.ar/banco/online/personas/beneficios"},
    {"entidad": "Banco Ciudad", "tipo_entidad": "Banco", "nombre": "Banco Ciudad Beneficios", "url": "https://www.bancociudad.com.ar/beneficios/"},
    {"entidad": "Banco Nación", "tipo_entidad": "Banco", "nombre": "Banco Nación Beneficios", "url": "https://semananacion.com.ar/semananacion"},
    {"entidad": "Banco Supervielle", "tipo_entidad": "Banco", "nombre": "Banco Supervielle Beneficios", "url": "https://www.supervielle.com.ar/personas/beneficios"},
]

URLS_OFICIALES_ENTIDAD = {
    "banco macro": "https://www.macro.com.ar/beneficios",
    "banco galicia": "https://www.galicia.ar/personas/promociones",
    "banco santander": "https://www.santander.com.ar/banco/online/personas/beneficios",
    "bbva": "https://go.bbva.com.ar/fgo/#/",
    "banco provincia": "https://www.bancoprovincia.com.ar/cuentadni/contenidos/cdniBeneficios",
    "cuenta dni": "https://www.bancoprovincia.com.ar/cuentadni/contenidos/cdniBeneficios",
    "banco ciudad": "https://www.bancociudad.com.ar/beneficios/",
    "banco nacion": "https://semananacion.com.ar/semananacion",
    "icbc": "https://www.beneficios.icbc.com.ar/",
    "banco supervielle": "https://www.supervielle.com.ar/personas/beneficios",
    "banco patagonia": "https://ahorrosybeneficios.bancopatagonia.com.ar/ahorrosybeneficios/",
    "banco hipotecario": "https://www.hipotecario.com.ar/personas/beneficios-personas/",
    "banco credicoop": "https://www.beneficios.bancocredicoop.coop/coop/beneficios/",
    "banco comafi": "https://www.comafi.com.ar/beneficios-unico.aspx",
    "modo": "https://www.modo.com.ar/promos",
    "mercado pago": "https://www.mercadopago.com.ar/beneficios",
    "personal pay": "https://www.personal.com.ar/pay/beneficios",
    "naranja x": "https://www.naranjax.com/beneficios",
    "uala": "https://www.uala.com.ar/promociones",
    "buepp": "https://www.buepp.com.ar/",
    "brubank": "https://www.brubank.com/",
}

BILLETERAS = {"modo", "mercado pago", "cuenta dni", "personal pay", "uala", "naranja x", "buepp"}
ENTIDADES_MEDIODIA = {"modo", "mercado pago", "cuenta dni"}
PATRON_COMBUSTIBLES_MEDIODIA = re.compile(
    r"\b(?:combustibles?|estacion(?:es)? de servicio|nafta|ypf|shell|axion(?:\s+energy)?|puma(?:\s+energy)?|gulf|dapsa|refinor)\b",
    flags=re.I,
)

DIAS_MAP = {
    "monday": "Lunes", "lunes": "Lunes",
    "tuesday": "Martes", "martes": "Martes",
    "wednesday": "Miércoles", "miercoles": "Miércoles", "miércoles": "Miércoles",
    "thursday": "Jueves", "jueves": "Jueves",
    "friday": "Viernes", "viernes": "Viernes",
    "saturday": "Sábado", "sabado": "Sábado", "sábado": "Sábado",
    "sunday": "Domingo", "domingo": "Domingo",
}

RUBROS_VALIDOS = {
    "Supermercados",
    "Combustibles",
    "Gastronomía",
    "Farmacias y Perfumerías",
    "Carnicerías y Granjas",
    "Indumentaria y Shoppings",
    "Deportes y Calzado",
    "Jugueterías",
    "Cine",
    "Librería",
    "Cines, Librerías y Ocio",
    "Electro y Tecnología",
    "Hogar y Construcción",
    "Comercios de Barrio",
    "Ferias y Mercados",
    "Turismo",
    "Mascotas",
    "Educación",
    "Transporte y Movilidad",
    "Otros",
}

# ---------------------------------------------------------------------------
# Desdoble de promos agrupadas: mapas de rubros, dominios oficiales y reglas
# ---------------------------------------------------------------------------
# Contrato de `url_fuente` y campos auxiliares para la app / API:
# - `url_fuente`: conserva SIEMPRE la URL oficial de trazabilidad de la entidad
#   o de la promoción sin inventar deep-links que puedan devolver 404.
# - `url_fuente_es_generica` (bool en dict, INTEGER 0/1 en Turso): True cuando
#   `url_fuente` apunta a la home/portal genérico de beneficios de la entidad
#   (p. ej. https://www.macro.com.ar/beneficios) y False cuando apunta a una
#   landing específica de la promo.
# - `url_comercio_oficial` (str, TEXT en Turso): cuando `url_fuente_es_generica`
#   es True y el comercio tiene un dominio/landing oficial conocido en
#   `DOMINIOS_OFICIALES_COMERCIOS`, expone esa URL oficial como enlace auxiliar
#   opcional para la UI; en caso contrario queda "".

MAPA_RUBRO_POR_COMERCIO: Dict[str, str] = {
    # Automotor / Transporte y Movilidad
    "daytona": "Transporte y Movilidad",
    # Cine
    "hoyts": "Cine",
    "cinemark": "Cine",
    "cinemark hoyts": "Cine",
    "cinepolis": "Cine",
    "showcase": "Cine",
    "showcase cinemas": "Cine",
    "multiplex": "Cine",
    "cines multiplex": "Cine",
    "atlas": "Cine",
    "atlas cines": "Cine",
    "village cines": "Cine",
    "cinema la plata": "Cine",
    "cinema paradiso": "Cine",
    "cinema adrogue": "Cine",
    "cinema devoto": "Cine",
    "imax": "Cine",
    "imax showcase": "Cine",
    "sunstar": "Cine",
    "cines sunstar": "Cine",
    "las tipas": "Cine",
    # Librería
    "yenny": "Librería",
    "el ateneo": "Librería",
    "yenny el ateneo": "Librería",
    "cuspide": "Librería",
    "cuspide libros": "Librería",
    "kel": "Librería",
    "kel ediciones": "Librería",
    "sbs": "Librería",
    "sbs libreria": "Librería",
    "distal": "Librería",
    "boutique del libro": "Librería",
    "libreria hernandez": "Librería",
    "eterna cadencia": "Librería",
    "waldhuter": "Librería",
    "libreria santa fe": "Librería",
    "tematika": "Librería",
    # Combustibles (nota: "puma" sin "energy" se resuelve por rubro original para no colisionar con deportes)
    "ypf": "Combustibles",
    "ypf serviclub": "Combustibles",
    "axion": "Combustibles",
    "axion energy": "Combustibles",
    "shell": "Combustibles",
    "shell box": "Combustibles",
    "puma energy": "Combustibles",
    "gulf": "Combustibles",
    "dapsa": "Combustibles",
    "refinor": "Combustibles",
    "voy": "Combustibles",
    "voy con energia": "Combustibles",
    # Supermercados
    "carrefour": "Supermercados",
    "carrefour express": "Supermercados",
    "carrefour market": "Supermercados",
    "carrefour maxi": "Supermercados",
    "coto": "Supermercados",
    "coto digital": "Supermercados",
    "jumbo": "Supermercados",
    "disco": "Supermercados",
    "vea": "Supermercados",
    "dia": "Supermercados",
    "supermercados dia": "Supermercados",
    "supermercado dia": "Supermercados",
    "changomas": "Supermercados",
    "chango mas": "Supermercados",
    "hiper changomas": "Supermercados",
    "makro": "Supermercados",
    "diarco": "Supermercados",
    "vital": "Supermercados",
    "libertad": "Supermercados",
    "hiper libertad": "Supermercados",
    "toledo": "Supermercados",
    "cooperativa obrera": "Supermercados",
    "yaguar": "Supermercados",
    "la anonima": "Supermercados",
    "josimar": "Supermercados",
    "la gallega": "Supermercados",
    "la reina": "Supermercados",
    "cordiez": "Supermercados",
    "mariano max": "Supermercados",
    "super mami": "Supermercados",
    "nini": "Supermercados",
    "maxiconsumo": "Supermercados",
    # Farmacias y Perfumerías
    "farmacity": "Farmacias y Perfumerías",
    "simplicity": "Farmacias y Perfumerías",
    "openfarma": "Farmacias y Perfumerías",
    "farmaplus": "Farmacias y Perfumerías",
    "pigmento": "Farmacias y Perfumerías",
    "juleriaque": "Farmacias y Perfumerías",
    "leloir": "Farmacias y Perfumerías",
    "farmacia leloir": "Farmacias y Perfumerías",
    "rouge": "Farmacias y Perfumerías",
    "selma": "Farmacias y Perfumerías",
    "dr ahorro": "Farmacias y Perfumerías",
    "dr. ahorro": "Farmacias y Perfumerías",
    "farmacias lider": "Farmacias y Perfumerías",
    "farmavita": "Farmacias y Perfumerías",
    "get the look": "Farmacias y Perfumerías",
    "parfumerie": "Farmacias y Perfumerías",
    # Electro y Tecnología
    "fravega": "Electro y Tecnología",
    "cetrogar": "Electro y Tecnología",
    "megatone": "Electro y Tecnología",
    "naldo": "Electro y Tecnología",
    "on city": "Electro y Tecnología",
    "musimundo": "Electro y Tecnología",
    "samsung": "Electro y Tecnología",
    "motorola": "Electro y Tecnología",
    "casa del audio": "Electro y Tecnología",
    "start_": "Electro y Tecnología",
    "philips": "Electro y Tecnología",
    "tienda bna+": "Electro y Tecnología",
    "provincia compras": "Electro y Tecnología",
    "icbc mall": "Electro y Tecnología",
    "tienda macro": "Electro y Tecnología",
    "compumundo": "Electro y Tecnología",
    "macstation": "Electro y Tecnología",
    "ipoint": "Electro y Tecnología",
    "bidcom": "Electro y Tecnología",
    "hendel": "Electro y Tecnología",
    "pardo": "Electro y Tecnología",
    # Hogar y Construcción
    "easy": "Hogar y Construcción",
    "sodimac": "Hogar y Construcción",
    "blaisten": "Hogar y Construcción",
    "arredo": "Hogar y Construcción",
    "simmons": "Hogar y Construcción",
    "morph": "Hogar y Construcción",
    "pinturerias prestigio": "Hogar y Construcción",
    "rex pinturerias": "Hogar y Construcción",
    "pinturerias rex": "Hogar y Construcción",
    "pinturerias del centro": "Hogar y Construcción",
    "sommiercenter": "Hogar y Construcción",
    "piero": "Hogar y Construcción",
    "cannon": "Hogar y Construcción",
    "la cardeuse": "Hogar y Construcción",
    # Deportes y Calzado
    "decathlon": "Deportes y Calzado",
    "decathlon argentina": "Deportes y Calzado",
    "dexter": "Deportes y Calzado",
    "stock center": "Deportes y Calzado",
    "moov": "Deportes y Calzado",
    "sporting": "Deportes y Calzado",
    "adidas": "Deportes y Calzado",
    "nike": "Deportes y Calzado",
    "topper": "Deportes y Calzado",
    "open sports": "Deportes y Calzado",
    "solo deportes": "Deportes y Calzado",
    "grid": "Deportes y Calzado",
    "sportline": "Deportes y Calzado",
    "fila": "Deportes y Calzado",
    "reebok": "Deportes y Calzado",
    "converse": "Deportes y Calzado",
    "vans": "Deportes y Calzado",
    "new balance": "Deportes y Calzado",
    "under armour": "Deportes y Calzado",
    "montagne": "Deportes y Calzado",
    "grimoldi": "Deportes y Calzado",
    "hush puppies": "Deportes y Calzado",
    # Indumentaria y Shoppings
    "alto palermo": "Indumentaria y Shoppings",
    "abasto": "Indumentaria y Shoppings",
    "abasto shopping": "Indumentaria y Shoppings",
    "dot": "Indumentaria y Shoppings",
    "dot baires": "Indumentaria y Shoppings",
    "unicenter": "Indumentaria y Shoppings",
    "alcorta": "Indumentaria y Shoppings",
    "alcorta shopping": "Indumentaria y Shoppings",
    "patio bullrich": "Indumentaria y Shoppings",
    "galerias pacifico": "Indumentaria y Shoppings",
    "palmas del pilar": "Indumentaria y Shoppings",
    "alto rosario": "Indumentaria y Shoppings",
    "alto avellaneda": "Indumentaria y Shoppings",
    "distrito arcos": "Indumentaria y Shoppings",
    "zara": "Indumentaria y Shoppings",
    "cheeky": "Indumentaria y Shoppings",
    "bowen": "Indumentaria y Shoppings",
    "prune": "Indumentaria y Shoppings",
    "mimo & co": "Indumentaria y Shoppings",
    "bensimon": "Indumentaria y Shoppings",
    "portsaid": "Indumentaria y Shoppings",
    "key biscayne": "Indumentaria y Shoppings",
    "grisino": "Indumentaria y Shoppings",
    "lazaro": "Indumentaria y Shoppings",
    "lacoste": "Indumentaria y Shoppings",
    "levis": "Indumentaria y Shoppings",
    "levi's": "Indumentaria y Shoppings",
    "kevingston": "Indumentaria y Shoppings",
    "rapsodia": "Indumentaria y Shoppings",
    "jazmin chebar": "Indumentaria y Shoppings",
    "kosiuko": "Indumentaria y Shoppings",
    "wanama": "Indumentaria y Shoppings",
    "vitamina": "Indumentaria y Shoppings",
    "maria cher": "Indumentaria y Shoppings",
    "penguin": "Indumentaria y Shoppings",
    "cardon": "Indumentaria y Shoppings",
    "etiqueta negra": "Indumentaria y Shoppings",
    # Gastronomía
    "pedidosya": "Gastronomía",
    "rappi": "Gastronomía",
    "mcdonalds": "Gastronomía",
    "mcdonald's": "Gastronomía",
    "burger king": "Gastronomía",
    "mostaza": "Gastronomía",
    "starbucks": "Gastronomía",
    "havanna": "Gastronomía",
    "grido": "Gastronomía",
    "freddo": "Gastronomía",
    "luccianos": "Gastronomía",
    "lucciano's": "Gastronomía",
    "cafe martinez": "Gastronomía",
    "tienda de cafe": "Gastronomía",
    "tostado": "Gastronomía",
    "le pain quotidien": "Gastronomía",
    "kentucky": "Gastronomía",
    "la continental": "Gastronomía",
    "wendys": "Gastronomía",
    "wendy's": "Gastronomía",
    "rapanui": "Gastronomía",
    "bonafide": "Gastronomía",
    # Cines, Librerías y Ocio (jugueterías, parques y espectáculos)
    "el mundo del juguete": "Cines, Librerías y Ocio",
    "giro didactico": "Cines, Librerías y Ocio",
    "cebra": "Cines, Librerías y Ocio",
    "citykids": "Cines, Librerías y Ocio",
    "temaiken": "Cines, Librerías y Ocio",
    "parque de la costa": "Cines, Librerías y Ocio",
    "plateanet": "Cines, Librerías y Ocio",
    "ticketek": "Cines, Librerías y Ocio",
    "allaccess": "Cines, Librerías y Ocio",
    # Turismo
    "aerolineas argentinas": "Turismo",
    "almundo": "Turismo",
    "despegar": "Turismo",
    "plataforma 10": "Turismo",
    "plataforma10": "Turismo",
    "flybondi": "Turismo",
    "jetsmart": "Turismo",
    "buquebus": "Turismo",
    "colonia express": "Turismo",
    "smiles": "Turismo",
    # Mascotas
    "ikeipet": "Mascotas",
    "centro pet": "Mascotas",
    "puppis": "Mascotas",
    "natural life": "Mascotas",
    "petba": "Mascotas",
    "nutrican": "Mascotas",
    # Transporte y Movilidad
    "sube": "Transporte y Movilidad",
    "telepase": "Transporte y Movilidad",
    "cabify": "Transporte y Movilidad",
    "uber": "Transporte y Movilidad",
    "didi": "Transporte y Movilidad",
    "subte": "Transporte y Movilidad",
}

_HEURISTICAS_RUBRO_COMERCIO: Tuple[Tuple[str, re.Pattern], ...] = (
    ("Cine", re.compile(r"\b(?:cine|cines|cinema|cinemas|hoyts|cinemark|cinepolis|showcase|multiplex|imax)\b", re.I)),
    ("Librería", re.compile(r"\b(?:libreria|librerias|libros|yenny|el ateneo|cuspide|editorial)\b", re.I)),
    ("Combustibles", re.compile(r"\b(?:ypf|shell|axion|puma energy|gulf|dapsa|refinor|combustible|combustibles|nafta|estacion(?:es)? de servicio)\b", re.I)),
    ("Supermercados", re.compile(r"\b(?:supermercado|supermercados|hipermercado|mayorista|carrefour|coto|jumbo|disco|vea|changomas|makro|diarco|vital|toledo)\b", re.I)),
    ("Farmacias y Perfumerías", re.compile(r"\b(?:farmacia|farmacias|perfumeria|perfumerias|farmacity|simplicity|openfarma|farmaplus|pigmento|juleriaque)\b", re.I)),
    ("Electro y Tecnología", re.compile(r"\b(?:fravega|cetrogar|megatone|naldo|musimundo|electrodomesticos|tecnologia)\b", re.I)),
    ("Hogar y Construcción", re.compile(r"\b(?:pintureria|pinturerias|ferreteria|colchoneria|sodimac|easy|blaisten)\b", re.I)),
    ("Deportes y Calzado", re.compile(r"\b(?:deportes|calzado|zapatillas|dexter|sporting|sportline)\b", re.I)),
    ("Gastronomía", re.compile(r"\b(?:restaurante|restaurantes|cafeteria|heladeria|pizzeria|hamburgueseria|cerveceria|gastronomia)\b", re.I)),
    ("Indumentaria y Shoppings", re.compile(r"\b(?:shopping|indumentaria|outlet)\b", re.I)),
    ("Turismo", re.compile(r"\b(?:aerolineas|turismo|viajes|hoteles|pasajes)\b", re.I)),
    ("Mascotas", re.compile(r"\b(?:veterinaria|pet\s?shop|mascotas)\b", re.I)),
    ("Educación", re.compile(r"\b(?:universidad|facultad|colegio|instituto|educacion)\b", re.I)),
    ("Transporte y Movilidad", re.compile(r"\b(?:subte|colectivo|telepase|peaje|transporte|movilidad)\b", re.I)),
)

DOMINIOS_OFICIALES_COMERCIOS: Dict[str, str] = {
    # Cines
    "hoyts": "https://www.cinemarkhoyts.com.ar/",
    "cinemark": "https://www.cinemarkhoyts.com.ar/",
    "cinemark hoyts": "https://www.cinemarkhoyts.com.ar/",
    "cinepolis": "https://www.cinepolis.com.ar/",
    "showcase": "https://todoshowcase.com/",
    "showcase cinemas": "https://todoshowcase.com/",
    "multiplex": "https://cinesmultiplex.com.ar/",
    "cines multiplex": "https://cinesmultiplex.com.ar/",
    # Librerías
    "yenny": "https://www.yenny-elateneo.com/",
    "el ateneo": "https://www.yenny-elateneo.com/",
    "yenny el ateneo": "https://www.yenny-elateneo.com/",
    "cuspide": "https://www.cuspide.com/",
    "cuspide libros": "https://www.cuspide.com/",
    "sbs": "https://www.sbs.com.ar/",
    "kel": "https://www.kelediciones.com/",
    # Combustibles
    "ypf": "https://www.ypf.com/",
    "axion": "https://www.axionenergy.com/",
    "axion energy": "https://www.axionenergy.com/",
    "shell": "https://www.shell.com.ar/",
    "puma energy": "https://www.pumaenergyarg.com.ar/",
    # Supermercados
    "carrefour": "https://www.carrefour.com.ar/",
    "carrefour express": "https://www.carrefour.com.ar/",
    "coto": "https://www.coto.com.ar/",
    "coto digital": "https://www.cotodigital3.com.ar/",
    "jumbo": "https://www.jumbo.com.ar/",
    "disco": "https://www.disco.com.ar/",
    "vea": "https://www.vea.com.ar/",
    "dia": "https://diaonline.supermercadosdia.com.ar/",
    "supermercados dia": "https://diaonline.supermercadosdia.com.ar/",
    "changomas": "https://www.masonline.com.ar/",
    "chango mas": "https://www.masonline.com.ar/",
    "makro": "https://www.makro.com.ar/",
    "diarco": "https://www.diarco.com.ar/",
    "vital": "https://www.vital.com.ar/",
    "cooperativa obrera": "https://www.cooperativaobrera.coop/",
    "la anonima": "https://www.laanonima.com.ar/",
    # Farmacias y Perfumerías
    "farmacity": "https://www.farmacity.com/",
    "simplicity": "https://www.simplicity.com.ar/",
    "openfarma": "https://www.openfarma.com.ar/",
    "farmaplus": "https://www.farmaplus.com.ar/",
    "pigmento": "https://www.perfumeriaspigmento.com.ar/",
    "juleriaque": "https://www.juleriaque.com.ar/",
    # Electro y Tecnología
    "fravega": "https://www.fravega.com/",
    "cetrogar": "https://www.cetrogar.com.ar/",
    "megatone": "https://www.megatone.net/",
    "naldo": "https://www.naldo.com.ar/",
    "musimundo": "https://www.musimundo.com/",
    "samsung": "https://shop.samsung.com/ar/",
    "motorola": "https://www.motorola.com.ar/",
    # Hogar y Construcción
    "easy": "https://www.easy.com.ar/",
    "sodimac": "https://www.sodimac.com.ar/",
    "blaisten": "https://www.blaisten.com.ar/",
    "arredo": "https://www.arredo.com.ar/",
    # Deportes y Calzado
    "dexter": "https://www.dexter.com.ar/",
    "stock center": "https://www.stockcenter.com.ar/",
    "moov": "https://www.moov.com.ar/",
    "sporting": "https://www.sporting.com.ar/",
    "solo deportes": "https://www.solodeportes.com.ar/",
    "open sports": "https://www.opensports.com.ar/",
    "adidas": "https://www.adidas.com.ar/",
    "nike": "https://www.nike.com.ar/",
    "topper": "https://www.topper.com.ar/",
    # Indumentaria y Shoppings
    "zara": "https://www.zara.com/ar/",
    "unicenter": "https://www.unicenter.com.ar/",
    "alto palermo": "https://www.altopalermo.com.ar/",
    "abasto": "https://www.abasto-shopping.com.ar/",
    "abasto shopping": "https://www.abasto-shopping.com.ar/",
    # Gastronomía
    "pedidosya": "https://www.pedidosya.com.ar/",
    "rappi": "https://www.rappi.com.ar/",
    "starbucks": "https://www.starbucks.com.ar/",
    "havanna": "https://www.havanna.com.ar/",
    "grido": "https://www.gridohelado.com/",
    "freddo": "https://www.freddo.com.ar/",
    # Turismo
    "aerolineas argentinas": "https://www.aerolineas.com.ar/",
    "despegar": "https://www.despegar.com.ar/",
    "almundo": "https://almundo.com.ar/",
    "plataforma 10": "https://www.plataforma10.com.ar/",
}

_PATRON_BARRA_NO_SEPARADOR = re.compile(
    r"(?:"
    r"\b\d+\s*/\s*\d+(?:\s*/\s*\d+)?\b"  # 24/7, 3/6, 31/12/2026
    r"|\b[a-záéíóúñ]/[a-záéíóúñ]\b"     # s/i, c/u, y/o, s/t, s/c, s/n, a/c, p/p, b/n
    r"|\b(?:c/iva|s/iva|hs/d[ií]a|km/h)\b"
    r")",
    flags=re.IGNORECASE,
)

_COMERCIOS_GENERICOS_EXACTOS = {
    "marcas de moda",
    "marcas seleccionadas",
    "marcas adheridas",
    "marcas participantes",
    "todas las marcas",
    "universidades",
    "universidad",
    "facu",
    "facultad",
    "facultades",
    "institutos",
    "colegios",
    "educacion",
    "cursos",
    "comercios",
    "comercios adheridos",
    "comercios de barrio",
    "comercios participantes",
    "locales",
    "locales adheridos",
    "locales caba",
    "locales seleccionados",
    "todos los comercios",
    "todos los rubros",
    "varios comercios",
    "tiendas adheridas",
    "tiendas seleccionadas",
    "supermercados",
    "supermercados adheridos",
    "hipermercados",
    "mayoristas",
    "almacenes",
    "autoservicios",
    "combustibles",
    "combustible",
    "estaciones de servicio",
    "estaciones adheridas",
    "nafta",
    "naftas",
    "farmacias",
    "farmacias adheridas",
    "perfumerias",
    "perfumerias adheridas",
    "restaurantes",
    "restaurantes adheridos",
    "restaurantes seleccionados",
    "bares",
    "cafeterias",
    "cafeterias adheridas",
    "gastronomia",
    "heladerias",
    "delivery",
    "fast food",
    "comida rapida",
    "cines",
    "cines adheridos",
    "teatros",
    "librerias",
    "librerias adheridas",
    "jugueterias",
    "entretenimiento",
    "ocio",
    "indumentaria",
    "ropa",
    "moda",
    "shoppings",
    "shoppings adheridos",
    "centros comerciales",
    "calzado",
    "deportes",
    "casa de deportes",
    "casas de deportes",
    "hogar",
    "construccion",
    "pinturerias",
    "ferreterias",
    "decoracion",
    "electro",
    "electrodomesticos",
    "tecnologia",
    "carnicerias",
    "granjas",
    "pescaderias",
    "verdulerias",
    "panaderias",
    "dieteticas",
    "kioscos",
    "ferias",
    "mercados",
    "turismo",
    "viajes",
    "hoteles",
    "pasajes",
    "aerolineas",
    "vuelos",
    "mascotas",
    "veterinarias",
    "pet shop",
    "pet shops",
    "petshops",
    "transporte",
    "movilidad",
    "subte",
    "colectivos",
    "peajes",
    "credito",
    "debito",
    "tarjeta",
    "tarjetas",
    "online",
    "presencial",
    "sucursales",
    "web",
    "app",
    "tienda online",
    "ecommerce",
    "e-commerce",
}

_PATRONES_COMERCIO_GENERICO: Tuple[re.Pattern, ...] = (
    re.compile(r"^marcas\s+de\s+", re.I),
    re.compile(r"^tod[oa]s\s+l[oa]s?\s+", re.I),
    re.compile(
        r"^(?:locales|comercios|marcas|tiendas|farmacias|supermercados|restaurantes|"
        r"librerias|cines|shoppings|estaciones|sucursales|casas|centros)\b.*"
        r"\b(?:adherid[oa]s?|seleccionad[oa]s?|participantes|caba|gba|pba|cercania|pais)\b",
        re.I,
    ),
)

_PATRON_NOTA_GRUPAL_PARENTESIS = re.compile(
    r"^(?P<base>.+?)\s*\((?P<nota>[^()]+)\)\s*$"
)
_KEYWORDS_NOTA_GRUPAL = (
    "canje",
    "voucher",
    "puntos",
    "ahorro",
    "consumos",
    "premia",
    "quiero",
    "superclub",
    "uala+",
    "modo",
)

_PATHS_PORTAL_GENERICO = {
    "",
    "/",
    "/beneficios",
    "/beneficios.html",
    "/beneficios.php",
    "/promos",
    "/promociones",
    "/personas",
    "/personas/beneficios",
    "/personas/beneficios.html",
    "/personas/beneficios.php",
    "/personas/promos",
    "/personas/promociones",
    "/banco/online/personas/beneficios",
    "/semananacion",
    "/cuentadni/contenidos/cdnibeneficios",
}

ALIAS_COMERCIOS = {
    "changomas": "ChangoMás",
    "chango mas": "ChangoMás",
    "dia": "Supermercados Día",
    "supermercado dia": "Supermercados Día",
    "carrefour": "Carrefour",
    "coto": "Coto",
    "jumbo": "Jumbo",
    "disco": "Disco",
    "vea": "Vea",
    "ypf": "YPF",
    "shell": "Shell",
    "axion": "Axion Energy",
}


# ---------------------------------------------------------------------------
# Cliente HTTP para Turso (/v2/pipeline)
# ---------------------------------------------------------------------------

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
    pipeline_url: str,
    auth_token: str,
    statements: Sequence[Tuple[str, Sequence[Any]]],
    timeout: float = TURSO_TIMEOUT_SECONDS,
) -> List[List[dict]]:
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
            "Authorization": f"Bearer {auth_token}",
            "Content-Type": "application/json",
        },
        json={"requests": requests_body},
        timeout=timeout,
    )
    resp.raise_for_status()
    body = resp.json()

    resultados: List[List[dict]] = []
    for idx, entry in enumerate(body.get("results", [])):
        if entry.get("type") == "error":
            err = entry.get("error") or {}
            code = err.get("code") or "TURSO_ERROR"
            msg = err.get("message") or "Error desconocido en Turso"
            sql_preview = statements[idx][0][:120] if idx < len(statements) else ""
            raise RuntimeError(f"Error en sentencia #{idx + 1} ({code}): {msg} | SQL: {sql_preview}")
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


def turso_query(pipeline_url: str, auth_token: str, sql: str, params: Sequence[Any] = ()) -> List[dict]:
    res = turso_execute_pipeline(pipeline_url, auth_token, [(sql, params)])
    return res[0] if res else []


# ---------------------------------------------------------------------------
# Normalización y utilidades
# ---------------------------------------------------------------------------

def normalizar_clave(texto: str) -> str:
    if not texto:
        return ""
    sin_tildes = "".join(
        c for c in unicodedata.normalize("NFKD", str(texto))
        if not unicodedata.combining(c)
    )
    return " ".join(sin_tildes.lower().split())


def limpiar_comercio(nombre: str) -> str:
    clave = normalizar_clave(nombre)
    if clave in ALIAS_COMERCIOS:
        return ALIAS_COMERCIOS[clave]
    limpio = " ".join(str(nombre or "").split())
    return limpio.title() if limpio.islower() or limpio.isupper() else limpio


def inferir_tipo_entidad(entidad: str) -> str:
    return "Billetera" if normalizar_clave(entidad) in BILLETERAS else "Banco"


def normalizar_dias(raw_dias: Any) -> str:
    if not raw_dias:
        return "Todos los días"
    if isinstance(raw_dias, list):
        tokens = [str(x).strip().lower() for x in raw_dias]
    else:
        tokens = re.split(r"[,;/|\s]+", str(raw_dias).lower())
    orden = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"]
    encontrados = {DIAS_MAP[t] for t in tokens if t in DIAS_MAP}
    if len(encontrados) == 7 or not encontrados:
        return "Todos los días"
    return ", ".join(d for d in orden if d in encontrados)


_RUBRO_ALIASES_NORM = {
    "combustible": "Combustibles",
    "salud y bienestar": "Farmacias y Perfumerías",
    "farmacia": "Farmacias y Perfumerías",
    "farmacias": "Farmacias y Perfumerías",
    "perfumeria": "Farmacias y Perfumerías",
    "perfumerias": "Farmacias y Perfumerías",
    "belleza": "Farmacias y Perfumerías",
}


def normalizar_rubro(rubro: str) -> str:
    limpio = " ".join(str(rubro or "").split())
    if limpio in RUBROS_VALIDOS:
        return limpio
    clave = normalizar_clave(limpio)
    if clave in _RUBRO_ALIASES_NORM:
        return _RUBRO_ALIASES_NORM[clave]
    for r in RUBROS_VALIDOS:
        if normalizar_clave(r) == clave:
            return r
    return "Otros"


def validar_fecha_iso_estricta(valor: Any) -> str:
    """Valida formato estricto YYYY-MM-DD y fecha real de calendario con date.fromisoformat."""
    txt = str(valor or "").strip()
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", txt):
        return ""
    try:
        date.fromisoformat(txt)
    except ValueError:
        return ""
    return txt


def extraer_fecha_fin_desde_texto(*textos: Any) -> str:
    """
    Busca patrones '(vigente) hasta YYYY-MM-DD' (case-insensitive) en uno o más textos
    y devuelve la primera fecha ISO estricta válida, o '' si no hay coincidencia válida.
    """
    for texto in textos:
        s = " ".join(str(texto or "").split()).strip()
        if not s:
            continue
        for m in re.finditer(r"(?:vigente\s+)?hasta\s+(\d{4}-\d{2}-\d{2})\b", s, flags=re.IGNORECASE):
            valida = validar_fecha_iso_estricta(m.group(1))
            if valida:
                return valida
    return ""


def normalizar_vigencia_detalle(vigencia_detalle: Any, fecha_fin: Any) -> str:
    """
    Devuelve "" cuando vigencia_detalle coincide únicamente con
    "hasta YYYY-MM-DD" o "vigente hasta YYYY-MM-DD" (con punto final opcional)
    y esa fecha es igual a fecha_fin (ISO estricto válido).
    """
    texto = " ".join(str(vigencia_detalle or "").split()).strip()
    if not texto:
        return ""
    fecha_fin_limpia = validar_fecha_iso_estricta(fecha_fin)
    m = re.fullmatch(
        r"(?:vigente\s+)?hasta\s+(\d{4}-\d{2}-\d{2})\.?",
        texto,
        flags=re.IGNORECASE,
    )
    if m and fecha_fin_limpia and validar_fecha_iso_estricta(m.group(1)) == fecha_fin_limpia:
        return ""
    return texto


VIGENCIA_DETALLE_GENERICA_CLAVE = normalizar_clave("Vigente según portal oficial")
VIGENCIA_DETALLE_GENERICAS_CLAVE = {
    VIGENCIA_DETALLE_GENERICA_CLAVE,
    normalizar_clave("Sincronizado automáticamente desde MODO"),
}


def elegir_vigencia_detalle_merge(
    vig_existente: Any,
    vig_nueva: Any,
    fecha_fin: Any,
    porcentaje_nuevo: Optional[Any] = None,
    tope_nuevo: Optional[Any] = None,
) -> str:
    """
    Combina vigencia_detalle en UPDATE evitando que textos genéricos
    ('Vigente según portal oficial', 'Sincronizado automáticamente desde MODO')
    pisen un valor más específico ya guardado o un dato nuevo más completo.
    Si la nueva vigencia es específica y coincide con `porcentaje_nuevo` mientras
    la existente explicita un porcentaje distinto (o menciona 'Sin tope' cuando
    `tope_nuevo > 0`), adopta la nueva vigencia para evitar desincronización.
    """
    ex = normalizar_vigencia_detalle(vig_existente, fecha_fin)
    nu = normalizar_vigencia_detalle(vig_nueva, fecha_fin)
    ex_es_gen = normalizar_clave(ex) in VIGENCIA_DETALLE_GENERICAS_CLAVE
    nu_es_gen = normalizar_clave(nu) in VIGENCIA_DETALLE_GENERICAS_CLAVE

    if (
        ex
        and not ex_es_gen
        and nu
        and not nu_es_gen
        and tope_nuevo not in (None, "", False)
    ):
        try:
            tope_val = int(round(float(tope_nuevo)))
        except (TypeError, ValueError):
            tope_val = 0
        if tope_val > 0 and _menciona_sin_tope(ex) and not _menciona_sin_tope(nu):
            return nu

    if (
        ex
        and not ex_es_gen
        and nu
        and not nu_es_gen
        and porcentaje_nuevo not in (None, "", False)
    ):
        ex_ok, _, ex_pcts = validar_porcentaje_vs_vigencia_detalle(
            {"porcentaje": porcentaje_nuevo, "vigencia_detalle": ex}
        )
        nu_ok, _, nu_pcts = validar_porcentaje_vs_vigencia_detalle(
            {"porcentaje": porcentaje_nuevo, "vigencia_detalle": nu}
        )
        if ex_pcts and not ex_ok and nu_pcts and nu_ok:
            return nu

    if ex and not ex_es_gen:
        return ex
    if nu and not nu_es_gen:
        return nu
    return ex or nu


ESTADO_ACUMULABLE_DEFAULT = "Ver requisitos"
DETALLE_ACUMULABLE_DEFAULT = (
    "Verificá en caja o en los legales si acumula con otras ofertas vigentes."
)

EXCLUSIONES_HABITUALES_SUPER_TEXTO = (
    "Habitualmente quedan excluidos electrodomésticos, bebidas alcohólicas, "
    "ciertos cortes de carne y leches maternizadas; verificá en legales."
)

_PATRON_DISPARADOR_EXCLUSION = re.compile(
    r"\b(?:"
    r"excluy(?:e|en|endo|ese|ense)"
    r"|excluid[oa]s?"
    r"|exclusi(?:on|ones)"
    r"|excepto"
    r"|exceptu(?:a|an|ando|ad[oa]s?)"
    r"|a\s+excepcion\s+de"
    r"|salvo"
    r"|sin\s+incluir"
    r"|fuera\s+de\s+(?:la\s+)?promocion"
    r"|no\s+(?:incluye|incluyen|aplica(?:\s+(?:a|en|para))?|valido\s+para|valida\s+para|participa(?:n)?|abarca|comprende|alcanza|rige\s+para|estan\s+incluid[oa]s?)"
    r")\b",
    flags=re.IGNORECASE,
)

_PATRON_EXCLUSION_SUJETO_PREVIO = re.compile(
    r"\b(?:"
    r"(?:quedan|estan|se\s+encuentran|resultan)\s+excluid[oa]s?"
    r"|no\s+(?:participa(?:n)?|estan\s+incluid[oa]s?|aplica(?:n)?\s+(?:en|para|a)\s+esta\s+promocion)"
    r"|quedan\s+fuera\s+de\s+(?:la\s+)?promocion"
    r")\b",
    flags=re.IGNORECASE,
)

_PATRON_CONTEXTO_POSITIVO_BENEFICIO = re.compile(
    r"(?:%|\b(?:descuento|reintegro|ahorro|cuotas?\s+sin\s+interes|valido\s+en|aplica\s+en|beneficio\s+en)\b)",
    flags=re.IGNORECASE,
)

_PATRON_FIN_CLAUSULA_EXCLUSION = re.compile(
    r"\b(?:"
    r"aplica\s+(?:solo|unicamente|exclusivamente)"
    r"|valido\s+(?:solo|unicamente|exclusivamente|en|para)"
    r"|valida\s+(?:solo|unicamente|exclusivamente|en|para)"
    r"|vigente\s+(?:del|desde|hasta)"
    r"|tope\s+de\s+reintegro"
    r")\b",
    flags=re.IGNORECASE,
)

_REGLAS_EXCLUSIONES_TAGS: Tuple[Tuple[str, re.Pattern], ...] = (
    (
        "Electrodomésticos",
        re.compile(
            r"\b(?:electrodomesticos?|electro|linea\s+blanca|aires?\s+acondicionados?|heladeras?|lavarropas?|televisores?|tv|pequenos\s+electro)\b",
            flags=re.IGNORECASE,
        ),
    ),
    (
        "Bebidas alcohólicas",
        re.compile(
            r"\b(?:bebidas?\s+alcoholicas?|alcohol(?:es|icas?)?|bodegas?|vinos?|espumantes?|cervezas?|fernet|whisk(?:y|ies)|destilad[oa]s?|licores?)\b",
            flags=re.IGNORECASE,
        ),
    ),
    (
        "Carnicería",
        re.compile(
            r"\b(?:carnicerias?|cortes?\s+de\s+carne|carne\s+vacuna|carnes?|frigorificos?|achuras)\b",
            flags=re.IGNORECASE,
        ),
    ),
    (
        "Leches infantiles",
        re.compile(
            r"\b(?:leches?\s+(?:infantiles?|maternizadas?|de\s+formula|en\s+polvo\s+infantiles?|para\s+bebes?|lactantes?)|formulas?\s+(?:infantiles?|lacteas?|maternizadas?)|nutricion\s+infantil)\b",
            flags=re.IGNORECASE,
        ),
    ),
    (
        "Tecnología",
        re.compile(
            r"\b(?:tecnologia|celulares?|telefonia|smartphones?|informatica|computacion|notebooks?|tablets?|consolas?|videojuegos?|electronica)\b",
            flags=re.IGNORECASE,
        ),
    ),
    (
        "Precios Cuidados / Diferenciados",
        re.compile(
            r"\b(?:precios?\s+(?:cuidados?|justos?|diferenciados?|maximos?|esenciales?|claros?|transparentes?|corajudos?|congelados?|controlados?)|canasta\s+basica)\b",
            flags=re.IGNORECASE,
        ),
    ),
    (
        "Cigarrillos y tabaco",
        re.compile(r"\b(?:cigarrillos?|tabaco)\b", flags=re.IGNORECASE),
    ),
    (
        "Compras mayoristas",
        re.compile(r"\b(?:compras?\s+mayoristas?|venta\s+mayorista|mayoristas?)\b", flags=re.IGNORECASE),
    ),
    (
        "Gift cards y recargas",
        re.compile(
            r"\b(?:gift\s*cards?|tarjetas?\s+(?:de\s+)?regalo|recargas?\s+(?:de\s+)?(?:sube|celular|saldo))\b",
            flags=re.IGNORECASE,
        ),
    ),
)

_ORDEN_TAGS_CANONICOS: Dict[str, int] = {
    etiqueta: idx for idx, (etiqueta, _) in enumerate(_REGLAS_EXCLUSIONES_TAGS)
}


def _deduplicar_y_ordenar_tags_exclusiones(tags: Sequence[str]) -> List[str]:
    canonicos: set = set()
    extras: List[str] = []
    vistos_extra: set = set()
    for tag in tags:
        limpio = " ".join(str(tag or "").split()).strip()
        if not limpio:
            continue
        if limpio in _ORDEN_TAGS_CANONICOS:
            canonicos.add(limpio)
        else:
            clave = normalizar_clave(limpio)
            if clave and clave not in vistos_extra:
                vistos_extra.add(clave)
                extras.append(limpio)
    ordenados = [etiqueta for etiqueta, _ in _REGLAS_EXCLUSIONES_TAGS if etiqueta in canonicos]
    return ordenados + extras


def _mapear_tag_exclusion_canonico(texto: str) -> List[str]:
    norm = normalizar_clave(texto)
    if not norm:
        return []
    encontrados = [
        etiqueta for etiqueta, patron in _REGLAS_EXCLUSIONES_TAGS if patron.search(norm)
    ]
    return encontrados


def normalizar_exclusiones_tags(valor: Any) -> List[str]:
    """
    Normaliza un campo `exclusiones_tags` (lista, JSON array string o texto separado por comas)
    a una lista limpia y deduplicada de etiquetas canónicas sin inventar datos.
    """
    if valor is None:
        return []
    elementos: List[str] = []
    if isinstance(valor, (list, tuple, set)):
        elementos = [str(x) for x in valor if x is not None]
    elif isinstance(valor, str):
        texto = valor.strip()
        if not texto or texto == "[]":
            return []
        if texto.startswith("["):
            try:
                parsed = json.loads(texto)
                if isinstance(parsed, list):
                    elementos = [str(x) for x in parsed if x is not None]
                else:
                    elementos = [texto]
            except (ValueError, TypeError):
                elementos = re.split(r"[,;|]+", texto)
        else:
            elementos = re.split(r"[,;|]+", texto)
    else:
        return []

    resultado: List[str] = []
    for elem in elementos:
        limpio = " ".join(str(elem or "").split()).strip(" -·•")
        if not limpio:
            continue
        canonicos = _mapear_tag_exclusion_canonico(limpio)
        if canonicos:
            resultado.extend(canonicos)
        else:
            resultado.append(limpio)
    return _deduplicar_y_ordenar_tags_exclusiones(resultado)


_PATRON_SPLIT_CLAUSULAS_EXCLUSION = re.compile(
    r"(?:\r?\n+|;|\||·|(?<!\bej)(?<!\bart)(?<!\bnro)(?<!\binc)(?<!\bcap)(?<!\bcuit)\.\s+)",
    flags=re.IGNORECASE,
)


def extraer_exclusiones_tags(*textos: Any) -> List[str]:
    """
    Extrae etiquetas normalizadas únicamente cuando los textos (legales, descripción,
    exclusiones_criticas) declaran exclusiones explícitas. No infiere ni inventa
    exclusiones a partir de descripciones positivas del beneficio.
    """
    encontrados: List[str] = []
    for raw in textos:
        if raw is None:
            continue
        texto = str(raw).strip()
        if not texto:
            continue
        clausulas = _PATRON_SPLIT_CLAUSULAS_EXCLUSION.split(texto)
        for clausula in clausulas:
            clausula_norm = normalizar_clave(clausula).strip(" .,:;")
            if not clausula_norm:
                continue
            m_disp = _PATRON_DISPARADOR_EXCLUSION.search(clausula_norm)
            if not m_disp:
                continue

            fragmentos: List[str] = []
            posterior = clausula_norm[m_disp.start() :]
            m_fin = _PATRON_FIN_CLAUSULA_EXCLUSION.search(posterior[m_disp.end() - m_disp.start() :])
            if m_fin:
                corte = (m_disp.end() - m_disp.start()) + m_fin.start()
                posterior = posterior[:corte]
            fragmentos.append(posterior)

            m_suj = _PATRON_EXCLUSION_SUJETO_PREVIO.search(clausula_norm)
            if m_suj and m_suj.start() > 0:
                previo = clausula_norm[: m_suj.start()].strip(" ,:-")
                if previo and not _PATRON_CONTEXTO_POSITIVO_BENEFICIO.search(previo):
                    fragmentos.append(previo)

            for frag in fragmentos:
                encontrados.extend(_mapear_tag_exclusion_canonico(frag))

    return _deduplicar_y_ordenar_tags_exclusiones(encontrados)


def serializar_exclusiones_tags(tags: Sequence[str]) -> str:
    limpios = normalizar_exclusiones_tags(list(tags))
    if not limpios:
        return ""
    return json.dumps(limpios, ensure_ascii=False)


_EXCLUSIONES_CRITICAS_BOILERPLATE = {
    "",
    "verificar topes, tarjetas participantes y vigencia en el portal oficial",
    "verificar comercios adheridos, topes y vigencias en app modo",
    "verificar comercios adheridos y tope por banco en app modo",
}


def _elegir_exclusiones_criticas_para_update(excl_existente: Any, excl_entrante: Any) -> str:
    """
    Evita que el boilerplate de un listado (Galicia/MODO/genérico) tape las
    `exclusiones_criticas` enriquecidas o curadas al recalcular `exclusiones_tags`.
    """
    ex_txt = str(excl_existente or "").strip()
    nu_txt = str(excl_entrante or "").strip()
    ex_norm = " ".join(ex_txt.lower().split())
    nu_norm = " ".join(nu_txt.lower().split())
    if ex_norm not in _EXCLUSIONES_CRITICAS_BOILERPLATE and nu_norm in _EXCLUSIONES_CRITICAS_BOILERPLATE:
        return ex_txt
    return nu_txt or ex_txt


def resolver_exclusiones_promo(
    promo: dict,
    rubro_override: Optional[str] = None,
) -> Tuple[List[str], bool, str]:
    """
    Devuelve `(exclusiones_tags, exclusiones_habituales_super, exclusiones_habituales_texto)`:
    - Extrae y normaliza exclusiones explícitas desde `exclusiones_tags`, `legales`,
      `descripcion`/`descripción`, `exclusiones_criticas` y `vigencia_detalle`.
    - Solo activa `exclusiones_habituales_super=True` (con leyenda orientativa) cuando
      `rubro == 'Supermercados'` y no existen exclusiones explícitas confirmadas.
    """
    tags_previos = normalizar_exclusiones_tags(promo.get("exclusiones_tags"))
    tags_texto = extraer_exclusiones_tags(
        promo.get("legales"),
        promo.get("descripcion"),
        promo.get("descripción"),
        promo.get("exclusiones_criticas"),
        promo.get("vigencia_detalle"),
    )
    tags = _deduplicar_y_ordenar_tags_exclusiones(tags_previos + tags_texto)

    rubro_efectivo = rubro_override if rubro_override is not None else promo.get("rubro")
    es_supermercados = normalizar_clave(str(rubro_efectivo or "")) == "supermercados"
    habituales_super = bool(es_supermercados and not tags)
    habituales_texto = EXCLUSIONES_HABITUALES_SUPER_TEXTO if habituales_super else ""
    return tags, habituales_super, habituales_texto


def _anotar_exclusiones(promo: dict, rubro_override: Optional[str] = None) -> None:
    tags, habituales_super, habituales_texto = resolver_exclusiones_promo(
        promo,
        rubro_override=rubro_override,
    )
    promo["exclusiones_tags"] = tags
    promo["exclusiones_habituales_super"] = habituales_super
    promo["exclusiones_habituales_texto"] = habituales_texto


def normalizar_estado_acumulable(estado: Any, entidad: str = "") -> str:
    """Normaliza estado_acumulable evitando 'Condicional*' y usando 'Ver requisitos' como default."""
    es_modo = str(entidad or "").strip().upper() == "MODO"
    limpio = " ".join(str(estado or "").split()).strip()
    if not limpio or normalizar_clave(limpio).startswith("condicional"):
        return "Acumulable · Con bancos adheridos" if es_modo else ESTADO_ACUMULABLE_DEFAULT
    return limpio


_FRASES_SIN_TOPE = ("sin tope", "sin límite", "sin limite")
_PALABRAS_CINE_2X1 = ("cine", "cinema", "2x1", "dos por uno")

TOPE_MIN_VALIDO = 100
TOPE_MAX_VALIDO = 5_000_000
TOPE_REINTEGRO_ANOMALO_UMBRAL = 250_000
TOPE_REINTEGRO_API_ESTRUCTURADA_MAX = 600_000
TOPE_ANIO_ANOMALO_MIN = 2020
TOPE_ANIO_ANOMALO_MAX = 2039

_FUENTES_TOPE_ESTRUCTURADO_CONFIABLE = {
    "api playdigital",
    "api bna",
    "api galicia",
    "api banco ciudad",
}


def _es_fuente_tope_estructurado_confiable(fuente: Any) -> bool:
    """Devuelve True solo para fuentes API oficiales con campo numérico literal de tope."""
    return normalizar_clave(str(fuente or "")) in _FUENTES_TOPE_ESTRUCTURADO_CONFIABLE


def es_tope_excesivo_sin_respaldo(tope: Any, fuente: Any = "") -> Tuple[bool, str]:
    """
    Detecta topes >= TOPE_REINTEGRO_ANOMALO_UMBRAL (250.000) que no provienen de una
    fuente API estructurada confiable (o que superan TOPE_REINTEGRO_API_ESTRUCTURADA_MAX).
    """
    if tope in (None, "", False) or isinstance(tope, bool):
        return False, ""
    try:
        val = int(round(float(tope)))
    except (TypeError, ValueError):
        return False, ""
    if val < TOPE_REINTEGRO_ANOMALO_UMBRAL:
        return False, ""
    if _es_fuente_tope_estructurado_confiable(fuente) and val <= TOPE_REINTEGRO_API_ESTRUCTURADA_MAX:
        return False, ""
    return True, f"tope_excesivo_sin_respaldo:{val}"

_SEGMENTOS_GENERALES_NORM = {
    "",
    "cartera general",
    "general",
    "todos",
    "todas",
    "sin especificar",
    "n/a",
}

_RE_NIVEL_SEGMENTO = re.compile(r"\bnivel\s*([1-5])\b", flags=re.IGNORECASE)

_PATRONES_SEGMENTO_PAQUETE: Tuple[Tuple[re.Pattern, str], ...] = (
    (re.compile(r"\bblack\b(?!\s+friday\b)", flags=re.IGNORECASE), "Black"),
    (re.compile(r"\bpreferencial\b", flags=re.IGNORECASE), "Preferencial"),
    (re.compile(r"\bsignature\b", flags=re.IGNORECASE), "Signature"),
    (re.compile(r"\bplatinum\b", flags=re.IGNORECASE), "Platinum"),
)


def _extraer_nivel_segmento(texto_norm: str) -> str:
    """Extrae 'Nivel 1'..'Nivel 5' desde texto normalizado si aparece explícitamente."""
    m = _RE_NIVEL_SEGMENTO.search(texto_norm or "")
    if m:
        return f"Nivel {m.group(1)}"
    return ""


def inferir_segmento_paquete(promo: dict) -> str:
    """
    Si `segmento` viene vacío, 'General' o 'Cartera General', infiere el paquete/segmento
    a partir de menciones explícitas en `comercio`, `vigencia_detalle` o `exclusiones_criticas`,
    conservando segmentos compuestos como 'Selecta · Nivel 1..5'.
    Nunca pisa un segmento específico ya cargado.
    """
    if not isinstance(promo, dict):
        return "Cartera General"
    seg_actual = str(promo.get("segmento") or "").strip()
    if normalizar_clave(seg_actual) not in _SEGMENTOS_GENERALES_NORM:
        return seg_actual

    texto_norm = normalizar_clave(
        " ".join(
            str(promo.get(k) or "")
            for k in ("comercio", "vigencia_detalle", "exclusiones_criticas")
        )
    )
    if not texto_norm:
        return seg_actual or "Cartera General"

    tiene_plan_sueldo = bool(re.search(r"\bplan\s+sueldo\b", texto_norm))
    tiene_jubilados = bool(re.search(r"\bjubilad[oa]s?\b", texto_norm))
    if tiene_plan_sueldo and tiene_jubilados:
        return "Plan Sueldo / Jubilados"
    if tiene_plan_sueldo:
        return "Plan Sueldo"
    if tiene_jubilados:
        return "Jubilados"

    ent_norm = normalizar_clave(str(promo.get("entidad") or ""))
    nivel = _extraer_nivel_segmento(texto_norm)

    # Paquetes exclusivos de cada entidad: acotados estrictamente a su banco para evitar
    # falsos positivos sobre nombres de comercios (ej. "Banco Macro · Buho Cafe").
    if "patagonia" in ent_norm:
        if re.search(r"\b(?:patagonia\s+)?singular\b", texto_norm):
            return "Patagonia Singular"
        if re.search(r"\bclasica\s+plus\b", texto_norm):
            return "Clásica Plus"

    if "hipotecario" in ent_norm and re.search(r"\bbuho(?:\s+one)?\b", texto_norm):
        return "Búho One"

    if "galicia" in ent_norm and re.search(r"\beminent\b", texto_norm):
        return "Éminent"

    if "supervielle" in ent_norm and re.search(r"\bidentite\b", texto_norm):
        return "Identité"

    if "macro" in ent_norm:
        if re.search(r"\bselecta\b", texto_norm):
            return f"Selecta · {nivel}" if nivel else "Selecta"
        if re.search(r"\bmacro\s*business\b", texto_norm):
            return f"Macro Business · {nivel}" if nivel else "Macro Business"
        if re.search(r"\bpreferencial\b", texto_norm):
            return f"Preferencial · {nivel}" if nivel else "Preferencial"

    for patron, etiqueta in _PATRONES_SEGMENTO_PAQUETE:
        if patron.search(texto_norm):
            return etiqueta

    if nivel:
        return nivel

    return seg_actual or "Cartera General"

_RE_PROMO_2X1 = re.compile(r"\b(?:2\s*x\s*1|dos\s+por\s+uno)\b", flags=re.IGNORECASE)
_RE_PCT_EXPLICITO = re.compile(r"(?<!\d)(\d{1,3})(?:[.,](\d{1,2}))?\s*%")
_RE_PREFIJO_TASA_FINANCIERA = re.compile(
    r"\b(?:tna|tea|cft|cftna|cftea|iva)\s*:?\s*$",
    flags=re.IGNORECASE,
)
_RE_SUFIJO_INTERES = re.compile(r"^\s*(?:de\s+)?inter[eé]s\b", flags=re.IGNORECASE)


def _menciona_sin_tope(texto: Any) -> bool:
    """Devuelve True si el texto menciona explícitamente ausencia de tope (case-insensitive)."""
    low = str(texto or "").lower()
    return any(frase in low for frase in _FRASES_SIN_TOPE)


def es_tope_anomalo(tope: Any) -> Tuple[bool, str]:
    """
    Detecta topes numéricos anómalos que no corresponden a un monto real de reintegro:
    - Valores negativos (< 0).
    - Años calendario capturados por error (2020..2039, p. ej. 2026/2027).
    - Montos positivos absurdamente bajos (0 < tope < 100, p. ej. cuotas o días).
    - Montos desproporcionados (> 5.000.000, p. ej. presupuestos totales de campaña).
    Devuelve (es_anomalo, motivo). Para 0/None/vacío devuelve (False, "").
    """
    if tope in (None, "", False):
        return False, ""
    if isinstance(tope, bool):
        return True, "tope_booleano"
    try:
        val = int(round(float(tope)))
    except (TypeError, ValueError):
        return True, f"tope_no_numerico:{tope}"
    if val == 0:
        return False, ""
    if val < 0:
        return True, f"tope_negativo:{val}"
    if TOPE_ANIO_ANOMALO_MIN <= val <= TOPE_ANIO_ANOMALO_MAX:
        return True, f"tope_parece_anio:{val}"
    if val < TOPE_MIN_VALIDO:
        return True, f"tope_muy_bajo:{val}"
    if val > TOPE_MAX_VALIDO:
        return True, f"tope_excesivo:{val}"
    return False, ""


def _es_promo_2x1(pm: dict) -> bool:
    """Devuelve True si la promoción corresponde a un beneficio 2x1 / dos por uno."""
    if not isinstance(pm, dict):
        return False
    if bool(pm.get("promo_dos_por_uno")):
        return True
    if str(pm.get("promoDosPorUno") or "").strip().upper() == "S":
        return True
    texto = " ".join(str(pm.get(k) or "") for k in ("vigencia_detalle", "comercio"))
    return bool(_RE_PROMO_2X1.search(texto))


def _es_promo_solo_cuotas_sin_interes(pm: dict) -> bool:
    """
    Devuelve True si la promo es de solo cuotas sin interés:
    porcentaje == 0 y (cuotas_sin_interes > 0 o mención de cuotas en vigencia_detalle).
    """
    try:
        pct = float(pm.get("porcentaje") or 0)
    except (TypeError, ValueError):
        pct = -1.0
    if pct != 0:
        return False
    try:
        cuotas = int(pm.get("cuotas_sin_interes") or 0)
    except (TypeError, ValueError):
        cuotas = 0
    if cuotas > 0:
        return True
    vig = str(pm.get("vigencia_detalle") or "")
    return bool(re.search(r"\bcuotas?\b", vig, flags=re.IGNORECASE))


def extraer_porcentajes_explicitos_vigencia(vigencia_detalle: Any) -> List[float]:
    """
    Extrae porcentajes explícitos de descuento (> 0 y <= 100) desde vigencia_detalle,
    ignorando tasas financieras (TNA/TEA/CFT/CFTNA/CFTEA/IVA) y menciones de interés.
    """
    texto = str(vigencia_detalle or "").strip()
    if not texto:
        return []
    encontrados: List[float] = []
    for m in _RE_PCT_EXPLICITO.finditer(texto):
        prefijo = texto[max(0, m.start() - 18) : m.start()]
        sufijo = texto[m.end() : min(len(texto), m.end() + 20)]
        if _RE_PREFIJO_TASA_FINANCIERA.search(prefijo):
            continue
        if _RE_SUFIJO_INTERES.search(sufijo):
            continue
        ent_part = m.group(1)
        dec_part = m.group(2)
        val = float(f"{ent_part}.{dec_part}") if dec_part else float(int(ent_part))
        if val <= 0 or val > 100:
            continue
        if all(abs(val - prev) > 1e-6 for prev in encontrados):
            encontrados.append(val)
    return encontrados


def validar_porcentaje_vs_vigencia_detalle(pm: dict) -> Tuple[bool, str, List[float]]:
    """
    Verifica que `porcentaje` coincida con alguno de los porcentajes explícitos en `vigencia_detalle`.
    - Ignora promos 2x1 / dos por uno.
    - Ignora promos de solo cuotas sin interés (porcentaje == 0 con cuotas).
    - Si `vigencia_detalle` no menciona un porcentaje explícito, se considera válido.
    - Admite sumas explícitas tipo '20% + 5%' cuando hay '+' entre dos porcentajes.
    Devuelve (es_valido, motivo, porcentajes_en_vigencia).
    """
    if not isinstance(pm, dict):
        return False, "promo_no_dict", []
    if _es_promo_2x1(pm) or _es_promo_solo_cuotas_sin_interes(pm):
        return True, "", []

    vig = str(pm.get("vigencia_detalle") or "").strip()
    pcts_vig = extraer_porcentajes_explicitos_vigencia(vig)
    if not pcts_vig:
        return True, "", []

    pct_raw = pm.get("porcentaje", 0)
    if isinstance(pct_raw, bool):
        return False, f"porcentaje_invalido:{pct_raw}", pcts_vig
    try:
        pct = float(0 if pct_raw in (None, "") else pct_raw)
    except (TypeError, ValueError):
        return False, f"porcentaje_invalido:{pct_raw}", pcts_vig

    if any(abs(pct - p) < 1e-6 for p in pcts_vig):
        return True, "", pcts_vig

    if len(pcts_vig) >= 2 and "+" in vig:
        suma_dos = pcts_vig[0] + pcts_vig[1]
        if suma_dos <= 100 and abs(pct - suma_dos) < 1e-6:
            return True, "", pcts_vig

    pct_fmt = str(int(pct)) if pct.is_integer() else str(pct)
    vig_fmt = ",".join(str(int(p)) if p.is_integer() else str(p) for p in pcts_vig)
    return False, f"pct_no_coincide_vigencia:{pct_fmt}_vs_{vig_fmt}", pcts_vig


def sanear_promo_antes_de_turso(promo: dict) -> tuple[dict, list[str]]:
    """Valida y sanea porcentaje, tope, segmento y rubro antes de persistir en Turso."""
    motivos: list[str] = []
    if not isinstance(promo, dict):
        return {}, ["promo_no_dict"]
    out = dict(promo)

    # Respetar filas en revisión sin pisar campos curados ni reactivarlas
    if int(out.get("en_revision") or 0) == 1:
        out["en_revision"] = 1
        return out, ["en_revision_protegida"]

    comercio = str(out.get("comercio") or "").strip()
    rubro = str(out.get("rubro") or "").strip()
    fuente = str(out.get("fuente") or "").strip()
    texto_legal = " ".join(
        str(out.get(k) or "")
        for k in ("vigencia_detalle", "exclusiones_criticas", "condiciones", "forma_pago")
    ).lower()

    com_norm = normalizar_clave(comercio)
    if re.search(r"\bdaytona\b", com_norm) and normalizar_clave(rubro) in {
        "",
        "otros",
        "gastronomia",
        "deportes y calzado",
    }:
        out["rubro"] = "Transporte y Movilidad"
        rubro = "Transporte y Movilidad"
        motivos.append("rubro_corregido_transporte_daytona")

    if rubro.lower() == "supermercados":
        if re.search(r"\b(?:transporte|telepase|subte|colectivo|movilidad)\b", com_norm):
            out["rubro"] = "Transporte y Movilidad"
            motivos.append("rubro_corregido_transporte")
        elif (
            com_norm == "ver"
            or re.search(
                r"\b(?:47\s+street|tienda\s+nova|selu|indumentaria|shoppings?)\b|^ver\s+(?:indumentaria|ropa|mujer|store|online)\b",
                com_norm,
            )
        ):
            out["rubro"] = "Indumentaria y Shoppings"
            motivos.append("rubro_corregido_indumentaria")
        elif re.search(
            r"\b(?:samsung|samshop|fravega|musimundo|cetrogar|megatone|naldo|on\s+city|"
            r"motorola|philips|electrodomesticos?|tecnologia)\b",
            com_norm,
        ):
            out["rubro"] = "Electro y Tecnología"
            motivos.append("rubro_corregido_electro")
        elif re.search(
            r"\b(?:decathlon|dexter|moov|stock\s+center|sporting|solo\s+deportes|"
            r"showsport|mizuno|under\s+armour|adidas|nike)\b",
            com_norm,
        ):
            out["rubro"] = "Deportes y Calzado"
            motivos.append("rubro_corregido_deportes")

    pct_raw = out.get("porcentaje", 0)
    try:
        pct = float(0 if pct_raw in (None, "", False) else pct_raw)
    except (TypeError, ValueError):
        pct = 0.0
    pct = max(0.0, min(100.0, pct))

    es_cine_2x1 = ("cine" in str(out.get("rubro") or "").lower()) or any(
        k in texto_legal for k in _PALABRAS_CINE_2X1
    )
    pcts_texto = [int(m) for m in re.findall(r"(?<!\d)(\d{1,2})\s*%", texto_legal) if int(m) > 0]
    if pct > 0 and not es_cine_2x1 and pcts_texto:
        max_pct = max(pcts_texto)
        if pct > max_pct and (pct - max_pct) >= 5:
            if "gemini" in fuente.lower() or "portal" in fuente.lower():
                pct = float(max_pct)
                motivos.append(f"pct_ajustado_a_texto_{max_pct}")
            else:
                motivos.append(f"pct_contradice_texto_{int(pct)}_vs_{pcts_texto}")

    out["porcentaje"] = int(pct) if pct.is_integer() else pct

    pct_vig_ok, motivo_pct_vig, _ = validar_porcentaje_vs_vigencia_detalle(out)
    if not pct_vig_ok and motivo_pct_vig:
        motivos.append(motivo_pct_vig)

    tope_raw = out.get("tope_reintegro", 0)
    try:
        tope = max(0, int(round(float(0 if tope_raw in (None, "", False) else tope_raw))))
    except (TypeError, ValueError):
        tope = 0
    tope_anom, motivo_tope_anom = es_tope_anomalo(tope)
    if tope_anom:
        motivos.append(f"tope_anomalo_anulado:{motivo_tope_anom}")
        print(
            f"[WARN][SANEAMIENTO] Tope anómalo ({motivo_tope_anom}) en "
            f"{out.get('entidad') or '?'} · {comercio or '?'}: {tope} -> 0"
        )
        tope = 0
    elif tope >= TOPE_REINTEGRO_ANOMALO_UMBRAL:
        if (
            _es_fuente_tope_estructurado_confiable(fuente)
            and tope <= TOPE_REINTEGRO_API_ESTRUCTURADA_MAX
        ):
            motivos.append(f"tope_alto_respaldado_api:{tope}")
        else:
            motivos.append(f"tope_anomalo_excesivo:{tope}")
            print(
                f"[WARN][SANEAMIENTO] Tope excesivo (>= {TOPE_REINTEGRO_ANOMALO_UMBRAL}) en "
                f"{out.get('entidad') or '?'} · {comercio or '?'}: {tope} -> 0"
            )
            tope = 0
    out["tope_reintegro"] = tope

    seg_previo = str(out.get("segmento") or "").strip()
    seg_inferido = inferir_segmento_paquete(out)
    if seg_inferido and normalizar_clave(seg_inferido) != normalizar_clave(seg_previo):
        if normalizar_clave(seg_inferido) not in _SEGMENTOS_GENERALES_NORM:
            out["segmento"] = seg_inferido
            motivos.append(f"segmento_inferido:{seg_inferido}")

    sin_tope_ok = tope == 0 and any(f in texto_legal for f in _FRASES_SIN_TOPE)
    if tope == 0 and not sin_tope_ok and pct > 0:
        motivos.append("tope_0_sin_confirmar_en_legales")

    cuotas = int(out.get("cuotas_sin_interes") or 0)
    tiene_respaldo_cuotas = (
        "sin cuotas" not in texto_legal
        and bool(re.search(r"(?:hasta\s+)?\d{1,2}\s*(?:cuotas?(?:\s+sin\s+inter[eé]s)?|csi)\b", texto_legal, re.I))
    )
    if cuotas > 0 and not tiene_respaldo_cuotas:
        motivos.append(f"cuotas_sin_respaldo_texto_{cuotas}")

    if cuotas >= 12 and pct >= 25 and not es_cine_2x1:
        motivos.append("cuotas_12_mas_pct_alto")

    es_llm = "gemini" in fuente.lower() or "claude" in fuente.lower()
    texto_generico = any(
        k in texto_legal
        for k in ("vigente según portal oficial", "verificar topes, tarjetas participantes")
    )
    contradiccion_dura = any(
        m.startswith(("pct_contradice_texto", "pct_no_coincide_vigencia", "cuotas_12_mas_pct_alto"))
        for m in motivos
    ) or (cuotas > 0 and not tiene_respaldo_cuotas and (not texto_legal.strip() or texto_generico))
    if contradiccion_dura and es_llm:
        out["en_revision"] = 1
    elif "en_revision" not in out:
        out["en_revision"] = 0

    return out, motivos


def preparar_promo_para_guardado(pm: Any, hoy_iso: str = "") -> Optional[dict]:
    """
    Guardrail defensivo previo a insertar/actualizar una promoción en Turso.
    - Maneja claves faltantes sin lanzar KeyError (incluyendo fecha_fin).
    - Valida descuento en [0, 100] y cuotas_sin_interes >= 0.
    - Detecta y anula topes anómalos (años 2020..2039 como 2026/2027, montos < 100 o > 5.000.000).
    - Verifica que porcentaje coincida con el porcentaje explícito en vigencia_detalle
      (ignorando 2x1 y promos de solo cuotas sin interés).
    - Asegura que estado_acumulable nunca caiga en 'Condicional' (default: 'Ver requisitos').
    - Limpia vigencia_detalle cuando solo repite fecha_fin.
    Devuelve un dict normalizado listo para guardar, o None si la promo es inválida/vencida/inconsistente.
    """
    if not isinstance(pm, dict):
        return None

    entidad = " ".join(str(pm.get("entidad") or "").split()).strip()
    comercio = " ".join(str(pm.get("comercio") or "").split()).strip()
    if not entidad or not comercio:
        return None

    porcentaje_raw = pm.get("porcentaje", 0)
    if isinstance(porcentaje_raw, bool):
        return None
    try:
        porcentaje = int(round(float(0 if porcentaje_raw in (None, "") else porcentaje_raw)))
    except (TypeError, ValueError):
        return None
    if porcentaje < 0 or porcentaje > 100:
        return None

    fuente_pm = str(pm.get("fuente") or "").strip()
    tope_raw = pm.get("tope_reintegro", 0)
    if isinstance(tope_raw, bool):
        tope_reintegro = 0
    else:
        try:
            tope_reintegro = max(0, int(round(float(0 if tope_raw in (None, "") else tope_raw))))
        except (TypeError, ValueError):
            tope_reintegro = 0
    tope_anom, motivo_tope_anom = es_tope_anomalo(tope_reintegro)
    if tope_anom:
        print(
            f"[GUARDRAIL] Tope anómalo anulado ({motivo_tope_anom}) en "
            f"{entidad} · {comercio}: {tope_reintegro} -> 0"
        )
        tope_reintegro = 0
    elif tope_reintegro >= TOPE_REINTEGRO_ANOMALO_UMBRAL:
        if not (
            _es_fuente_tope_estructurado_confiable(fuente_pm)
            and tope_reintegro <= TOPE_REINTEGRO_API_ESTRUCTURADA_MAX
        ):
            print(
                f"[GUARDRAIL] Tope excesivo anulado (>= {TOPE_REINTEGRO_ANOMALO_UMBRAL}) en "
                f"{entidad} · {comercio}: {tope_reintegro} -> 0"
            )
            tope_reintegro = 0

    cuotas_raw = pm.get("cuotas_sin_interes", 0)
    if isinstance(cuotas_raw, bool):
        return None
    try:
        cuotas_sin_interes = int(round(float(0 if cuotas_raw in (None, "") else cuotas_raw)))
    except (TypeError, ValueError):
        return None
    if cuotas_sin_interes < 0:
        return None

    fecha_fin = (
        validar_fecha_iso_estricta(pm.get("fecha_fin"))
        or extraer_fecha_fin_desde_texto(pm.get("vigencia_detalle"))
    )
    hoy_valido = validar_fecha_iso_estricta(hoy_iso)
    if hoy_valido and fecha_fin and date.fromisoformat(fecha_fin) < date.fromisoformat(hoy_valido):
        return None

    es_modo = entidad.upper() == "MODO"
    estado_acumulable = normalizar_estado_acumulable(pm.get("estado_acumulable"), entidad=entidad)
    detalle_acumulable = " ".join(str(pm.get("detalle_acumulable") or "").split()).strip()
    if not detalle_acumulable:
        detalle_acumulable = (
            "Acumula con promociones bancarias vigentes pagando con QR MODO"
            if es_modo
            else DETALLE_ACUMULABLE_DEFAULT
        )

    tipo_entidad = str(pm.get("tipo_entidad") or "").strip() or inferir_tipo_entidad(entidad)
    segmento = inferir_segmento_paquete(
        {
            "entidad": entidad,
            "segmento": pm.get("segmento"),
            "comercio": comercio,
            "vigencia_detalle": pm.get("vigencia_detalle"),
            "exclusiones_criticas": pm.get("exclusiones_criticas"),
        }
    )
    rubro = normalizar_rubro(str(pm.get("rubro") or "Otros"))
    dias_semana = str(pm.get("dias_semana") or "").strip() or "Todos los días"
    frecuencia_tope = str(pm.get("frecuencia_tope") or "").strip() or "Por mes"
    medio_pago = str(pm.get("medio_pago") or "").strip() or ("QR MODO" if es_modo else "QR MODO / Tarjeta")
    fuente = str(pm.get("fuente") or "").strip() or "Actualización Automática"
    exclusiones_criticas = (
        str(pm.get("exclusiones_criticas") or "").strip()
        or "Verificar topes, tarjetas participantes y vigencia en el portal oficial"
    )
    vigencia_detalle = normalizar_vigencia_detalle(pm.get("vigencia_detalle"), fecha_fin)
    promo_dos_por_uno = _es_promo_2x1({**pm, "comercio": comercio, "vigencia_detalle": vigencia_detalle})
    pct_vig_ok, motivo_pct_vig, _ = validar_porcentaje_vs_vigencia_detalle(
        {
            "porcentaje": porcentaje,
            "cuotas_sin_interes": cuotas_sin_interes,
            "vigencia_detalle": vigencia_detalle,
            "comercio": comercio,
            "promo_dos_por_uno": promo_dos_por_uno,
        }
    )
    if not pct_vig_ok:
        print(
            f"[GUARDRAIL] Promo descartada antes de upsert ({motivo_pct_vig}) en "
            f"{entidad} · {comercio}"
        )
        return None
    if tope_reintegro == 0 and (
        _menciona_sin_tope(vigencia_detalle) or _menciona_sin_tope(pm.get("vigencia_detalle"))
    ):
        frecuencia_tope = "Sin tope"
    url_fuente = str(pm.get("url_fuente") or "").strip()
    clave_externa = str(pm.get("clave_externa") or "").strip()
    if not clave_externa and isinstance(pm.get("id"), str) and "::" in pm["id"]:
        clave_externa = pm["id"].strip()
    if "url_fuente_es_generica" in pm:
        url_fuente_es_generica = bool(pm.get("url_fuente_es_generica"))
    else:
        url_fuente_es_generica = es_url_fuente_generica(url_fuente, entidad)
    url_comercio_oficial = str(pm.get("url_comercio_oficial") or "").strip()
    if not url_comercio_oficial and url_fuente_es_generica:
        url_comercio_oficial = resolver_dominio_oficial_comercio(comercio)
    exclusiones_tags, exclusiones_habituales_super, exclusiones_habituales_texto = (
        resolver_exclusiones_promo(pm, rubro_override=rubro)
    )

    return {
        "entidad": entidad,
        "tipo_entidad": tipo_entidad,
        "segmento": segmento,
        "rubro": rubro,
        "comercio": comercio,
        "dias_semana": dias_semana,
        "porcentaje": porcentaje,
        "tope_reintegro": tope_reintegro,
        "frecuencia_tope": frecuencia_tope,
        "medio_pago": medio_pago,
        "cuotas_sin_interes": cuotas_sin_interes,
        "vigencia_detalle": vigencia_detalle,
        "fuente": fuente,
        "fecha_fin": fecha_fin,
        "url_fuente": url_fuente,
        "zona_geografica": str(pm.get("zona_geografica") or "").strip() or "Todo el país",
        "clave_externa": clave_externa,
        "url_fuente_es_generica": url_fuente_es_generica,
        "url_comercio_oficial": url_comercio_oficial,
        "exclusiones_criticas": exclusiones_criticas,
        "exclusiones_tags": exclusiones_tags,
        "exclusiones_habituales_super": exclusiones_habituales_super,
        "exclusiones_habituales_texto": exclusiones_habituales_texto,
        "estado_auditoria": str(pm.get("estado_auditoria") or "").strip(),
        "estado_acumulable": estado_acumulable,
        "detalle_acumulable": detalle_acumulable,
        "solo_actualizar_si_no_es_modo": bool(pm.get("solo_actualizar_si_no_es_modo")),
        "promo_dos_por_uno": promo_dos_por_uno,
    }


def resolver_url_fuente(
    entidad: str,
    url_candidata: Optional[str] = None,
    url_respaldo: Optional[str] = None,
) -> str:
    """Devuelve la URL oficial válida de la promoción o del portal de la entidad."""
    for candidata in (url_candidata, url_respaldo):
        limpia = str(candidata or "").strip()
        if limpia.startswith(("http://", "https://")):
            return limpia
    clave = normalizar_clave(entidad)
    if clave in URLS_OFICIALES_ENTIDAD:
        return URLS_OFICIALES_ENTIDAD[clave]
    for ent_key, url in URLS_OFICIALES_ENTIDAD.items():
        if ent_key in clave or clave in ent_key:
            return url
    return "https://www.modo.com.ar/promos"


def _normalizar_url_comparacion(url: Any) -> Tuple[str, str, str]:
    raw = str(url or "").strip()
    if not raw or not raw.startswith(("http://", "https://")):
        return "", "", ""
    parsed = urlparse(raw)
    host = (parsed.netloc or "").lower()
    if host.startswith("www."):
        host = host[4:]
    path = (parsed.path or "").rstrip("/").lower()
    query = (parsed.query or "").strip()
    return host, path, query


_URLS_GENERICAS_CONOCIDAS = {
    (_normalizar_url_comparacion(u)[0], _normalizar_url_comparacion(u)[1])
    for u in (
        *URLS_OFICIALES_ENTIDAD.values(),
        *(f["url"] for f in FEEDS_OFICIALES),
        "https://www.galicia.ar/personas/beneficios",
        "https://beneficios.galicia.ar/",
        "https://www.bna.com.ar/Personas/Beneficios",
        "https://promoshub.modo.com.ar/promos",
    )
    if _normalizar_url_comparacion(u)[0]
}


def es_url_fuente_generica(url_fuente: Any, entidad: str = "") -> bool:
    """
    Devuelve True si `url_fuente` está vacía o apunta a una home/portal genérico
    de beneficios de la entidad en lugar de una landing específica de la promo.
    """
    host, path, query = _normalizar_url_comparacion(url_fuente)
    if not host:
        return True
    if query:
        return False
    if (host, path) in _URLS_GENERICAS_CONOCIDAS:
        return True
    if path in _PATHS_PORTAL_GENERICO:
        return True
    if entidad:
        ent_url = resolver_url_fuente(entidad)
        ent_host, ent_path, _ = _normalizar_url_comparacion(ent_url)
        if ent_host and host == ent_host and path == ent_path:
            return True
    return False


def resolver_dominio_oficial_comercio(comercio: str) -> str:
    """Devuelve el dominio/landing oficial conocido del comercio o '' si no está en el mapa."""
    base = re.sub(r"\s*\([^)]*\)\s*", " ", str(comercio or "")).strip()
    for candidato in (comercio, base):
        clave = normalizar_clave(candidato)
        if clave in DOMINIOS_OFICIALES_COMERCIOS:
            return DOMINIOS_OFICIALES_COMERCIOS[clave]
    return ""


def inferir_rubro_por_comercio(comercio: str, rubro_original: str = "") -> str:
    """
    Reasigna rubro por comercio usando `MAPA_RUBRO_POR_COMERCIO` y heurísticas explícitas.
    Si no hay match seguro, conserva `rubro_original` (o 'Otros' si está vacío).
    """
    base = re.sub(r"\s*\([^)]*\)\s*", " ", str(comercio or "")).strip()
    for candidato in (comercio, base):
        clave = normalizar_clave(candidato)
        if clave in MAPA_RUBRO_POR_COMERCIO:
            return MAPA_RUBRO_POR_COMERCIO[clave]

    clave_base = normalizar_clave(base or comercio)
    if clave_base:
        for rubro, patron in _HEURISTICAS_RUBRO_COMERCIO:
            if patron.search(clave_base):
                return rubro

    rubro_limpio = " ".join(str(rubro_original or "").split()).strip()
    return rubro_limpio or "Otros"


def _es_comercio_generico(texto: str) -> bool:
    clave = normalizar_clave(texto)
    if not clave or len(clave) < 2 or clave.isdigit():
        return True
    if clave in _COMERCIOS_GENERICOS_EXACTOS:
        return True
    return any(pat.search(clave) for pat in _PATRONES_COMERCIO_GENERICO)


def _split_barra_fuera_parentesis(texto: str) -> List[str]:
    """Divide por '/' fuera de paréntesis respetando tokens protegidos (24/7, s/i, c/u, etc.)."""
    placeholders: List[str] = []

    def _mask(match: re.Match) -> str:
        idx = len(placeholders)
        placeholders.append(match.group(0))
        return f"\x00MASK{idx}\x00"

    protegido = _PATRON_BARRA_NO_SEPARADOR.sub(_mask, texto)
    if "/" not in protegido:
        return [texto]

    partes: List[str] = []
    actual: List[str] = []
    profundidad = 0
    for ch in protegido:
        if ch == "(":
            profundidad += 1
            actual.append(ch)
        elif ch == ")":
            profundidad = max(0, profundidad - 1)
            actual.append(ch)
        elif ch == "/" and profundidad == 0:
            partes.append("".join(actual))
            actual = []
        else:
            actual.append(ch)
    partes.append("".join(actual))

    restauradas: List[str] = []
    for p in partes:
        for idx, orig in enumerate(placeholders):
            p = p.replace(f"\x00MASK{idx}\x00", orig)
        limpio = " ".join(p.split()).strip(" -·|")
        if limpio:
            restauradas.append(limpio)
    return restauradas


def _extraer_comercios_agrupados(comercio: str) -> Tuple[List[str], str]:
    """
    Detecta si `comercio` agrupa múltiples comercios/marcas separados por '/'.
    Ignora abreviaturas/ratios (24/7, s/i, c/u, etc.), barras dentro de paréntesis
    y descripciones genéricas (Marcas de Moda, Universidades / Facu, etc.).
    Devuelve (lista_comercios_limpios, nota_grupal_parentesis) o ([], '') si no aplica desdoble.
    """
    texto = " ".join(str(comercio or "").split()).strip()
    if not texto or "/" not in texto:
        return [], ""

    partes = _split_barra_fuera_parentesis(texto)
    if len(partes) < 2:
        return [], ""

    nota_grupal = ""
    if all("(" not in p for p in partes[:-1]):
        m_nota = _PATRON_NOTA_GRUPAL_PARENTESIS.match(partes[-1])
        if m_nota:
            nota_cand = m_nota.group("nota").strip()
            nota_norm = normalizar_clave(nota_cand)
            if any(kw in nota_norm for kw in _KEYWORDS_NOTA_GRUPAL):
                partes[-1] = m_nota.group("base").strip()
                nota_grupal = nota_cand

    concretos: List[str] = []
    vistos: set = set()
    for parte in partes:
        if _es_comercio_generico(parte):
            continue
        limpio = limpiar_comercio(parte)
        if _es_comercio_generico(limpio):
            continue
        clave = normalizar_clave(limpio)
        if clave in vistos:
            continue
        vistos.add(clave)
        concretos.append(limpio)

    if len(concretos) < 2:
        return [], ""
    return concretos, nota_grupal


def generar_id_desdoblado(promo_original: dict, comercio: str) -> str:
    """
    Genera un ID determinista derivado del registro original + comercio extraído
    para garantizar idempotencia ante re-runs.
    """
    id_orig = promo_original.get("id")
    id_orig_str = str(id_orig).strip() if id_orig is not None else ""
    if id_orig_str:
        prefijo_origen = id_orig_str
        semilla_origen = f"id:{id_orig_str}"
    else:
        campos_identidad = (
            normalizar_clave(str(promo_original.get("entidad") or "")),
            normalizar_clave(str(promo_original.get("segmento") or "")),
            normalizar_clave(str(promo_original.get("comercio") or "")),
            normalizar_clave(str(promo_original.get("dias_semana") or promo_original.get("dias") or "")),
            str(promo_original.get("porcentaje") or 0).strip(),
            str(promo_original.get("tope_reintegro") or promo_original.get("tope") or 0).strip(),
            normalizar_clave(str(promo_original.get("medio_pago") or "")),
            str(promo_original.get("cuotas_sin_interes") or 0).strip(),
            str(promo_original.get("fecha_fin") or promo_original.get("vigencia") or "").strip(),
        )
        hash_origen = hashlib.sha256("|".join(campos_identidad).encode("utf-8")).hexdigest()[:10]
        prefijo_origen = f"promo_{hash_origen}"
        semilla_origen = "|".join(campos_identidad)

    comercio_norm = normalizar_clave(comercio)
    slug = re.sub(r"[^a-z0-9]+", "-", comercio_norm).strip("-") or "comercio"
    digest = hashlib.sha256(f"{semilla_origen}|{comercio_norm}".encode("utf-8")).hexdigest()[:10]
    return f"{prefijo_origen}::{slug}::{digest}"


def _anotar_trazabilidad_url(promo: dict, comercio: str) -> None:
    entidad = str(promo.get("entidad") or "").strip()
    url_actual = str(promo.get("url_fuente") or "").strip()
    if not url_actual and entidad:
        url_actual = resolver_url_fuente(entidad, url_actual)
    es_generica = es_url_fuente_generica(url_actual, entidad)
    url_comercio = resolver_dominio_oficial_comercio(comercio) if es_generica else ""
    promo["url_fuente"] = url_actual
    promo["url_fuente_es_generica"] = es_generica
    promo["url_comercio_oficial"] = url_comercio


def desdoblar_promos_agrupadas(promos: list[dict]) -> list[dict]:
    """
    Desdobla promociones cuyo campo `comercio` agrupa múltiples comercios/marcas
    separados por `/` en filas independientes idempotentes antes del UPSERT a Turso.

    - Ignora barras no separadoras (`24/7`, `s/i`, `c/u`, etc.) y textos genéricos
      (`Marcas de Moda`, `Universidades / Facu`, etc.).
    - Hereda entidad, días, porcentaje, tope, vigencia, medio de pago y `url_fuente`.
    - Asigna un `id` determinista (y `clave_externa`) derivado del registro original
      + comercio extraído para evitar duplicados en re-runs.
    - Reasigna `rubro` por comercio cuando existe match en `MAPA_RUBRO_POR_COMERCIO`
      o heurísticas, cayendo al rubro original si no hay match.
    - Preserva `url_fuente` sin inventar deep-links rotos y anota `url_fuente_es_generica`
      y `url_comercio_oficial` cuando corresponde.
    """
    if not promos:
        return []

    resultado: list[dict] = []
    ids_emitidos: set = set()

    for pm in promos:
        if not isinstance(pm, dict):
            continue

        comercio_orig = str(pm.get("comercio") or "").strip()
        comercios_extraidos, nota_grupal = _extraer_comercios_agrupados(comercio_orig)

        if not comercios_extraidos:
            fila = dict(pm)
            _anotar_trazabilidad_url(fila, comercio_orig)
            _anotar_exclusiones(fila)
            id_actual = fila.get("id")
            clave_dedup = str(fila.get("clave_externa") or (id_actual if isinstance(id_actual, str) else "")).strip()
            if clave_dedup:
                if clave_dedup in ids_emitidos:
                    continue
                ids_emitidos.add(clave_dedup)
            resultado.append(fila)
            continue

        rubro_original = str(pm.get("rubro") or "").strip()
        id_origen = pm.get("id")
        for comercio_ind in comercios_extraidos:
            fila = dict(pm)
            id_det = generar_id_desdoblado(pm, comercio_ind)
            if id_det in ids_emitidos:
                continue
            ids_emitidos.add(id_det)

            fila["id"] = id_det
            fila["clave_externa"] = id_det
            if id_origen is not None and str(id_origen).strip() != "":
                fila["id_origen"] = id_origen
            fila["comercio"] = comercio_ind
            fila["rubro"] = inferir_rubro_por_comercio(comercio_ind, rubro_original=rubro_original)

            if nota_grupal:
                vig_actual = str(fila.get("vigencia_detalle") or "").strip()
                if not vig_actual:
                    fila["vigencia_detalle"] = nota_grupal
                elif normalizar_clave(nota_grupal) not in normalizar_clave(vig_actual):
                    fila["vigencia_detalle"] = f"{vig_actual} · {nota_grupal}"

            _anotar_trazabilidad_url(fila, comercio_ind)
            _anotar_exclusiones(fila)
            resultado.append(fila)

    resultado_saneado: list[dict] = []
    for item in resultado:
        item_saneado, motivos_item = sanear_promo_antes_de_turso(item)
        if motivos_item:
            print(f"[SANEAMIENTO] {item_saneado.get('comercio')}: {','.join(motivos_item)}")
        resultado_saneado.append(item_saneado)
    return resultado_saneado


def calcular_alerta_vencimiento(hoy: datetime, vig_detalle: str, freq_tope: str) -> str:
    ultimo_dia_mes = calendar.monthrange(hoy.year, hoy.month)[1]
    dias_restantes_mes = ultimo_dia_mes - hoy.day
    txt = f"{vig_detalle} {freq_tope}".lower()

    match_fecha = re.search(r"(\d{1,2})/(\d{1,2})", txt)
    if match_fecha:
        d, m = int(match_fecha.group(1)), int(match_fecha.group(2))
        if m == hoy.month:
            if d == hoy.day:
                return "Vence hoy"
            if 0 < (d - hoy.day) <= 3:
                return f"Vence en {d - hoy.day} días"

    if dias_restantes_mes == 0 and ("mes" in txt or "mensual" in txt):
        return "Último día del mes"
    if dias_restantes_mes <= 4 and ("mes" in txt or "mensual" in txt):
        return "Últimos días del mes"
    return ""


# ---------------------------------------------------------------------------
# Scraping de fuentes oficiales (MODO Flight stream + portales bancarios)
# ---------------------------------------------------------------------------

def obtener_promos_modo() -> Tuple[List[dict], str]:
    """Extrae promociones vigentes desde el stream Next.js Flight de MODO."""
    urls_modo = [
        "https://promoshub.modo.com.ar/promos",
        "https://www.modo.com.ar/promos",
    ]
    html = ""
    fuente_usada = ""
    for url in urls_modo:
        try:
            resp = requests.get(url, headers=HEADERS_HTTP, timeout=HTTP_TIMEOUT_SECONDS)
            if resp.status_code == 200:
                html = resp.text
                fuente_usada = url
                break
        except Exception:
            continue

    if not html:
        return [], ""

    raw_chunks = re.findall(r'self\.__next_f\.push\(\[1,"(.*?)"\]\)', html, flags=re.S)
    textos_decodificados = []
    for rc in raw_chunks:
        try:
            textos_decodificados.append(json.loads(f'"{rc}"'))
        except Exception:
            textos_decodificados.append(rc)

    texto = "\n".join(textos_decodificados)
    normalizadas: List[dict] = []
    vistas = set()

    patrones = [
        r'(\d{1,2})\s*%\s*(?:de\s+reintegro|de\s+descuento|off)?\s*[·\-–|]?\s*([A-Za-zÁÉÍÓÚáéíóúñÑ0-9 .&/+-]{2,45}?)(?:\s*[·|]\s*vigente\s+hasta\s+(\d{4}-\d{2}-\d{2})|["\]}])',
        r'(\d{1,2})\s*%\s+en\s+([A-Za-zÁÉÍÓÚáéíóúñÑ0-9 .&/+-]{2,40}?)(?:["\]},]|$)',
    ]

    mapa_bancos = [
        ("macro", "Banco Macro"),
        ("galicia", "Banco Galicia"),
        ("bbva", "BBVA"),
        ("santander", "Banco Santander"),
        ("bna", "Banco Nación"),
        ("nacion", "Banco Nación"),
        ("nación", "Banco Nación"),
        ("ciudad", "Banco Ciudad"),
        ("icbc", "ICBC"),
        ("provincia", "Banco Provincia"),
        ("supervielle", "Banco Supervielle"),
        ("patagonia", "Banco Patagonia"),
    ]

    for pat in patrones:
        for m in re.finditer(pat, texto, flags=re.I):
            pct_val = int(m.group(1))
            if pct_val <= 0 or pct_val > 80:
                continue

            comercio = re.sub(r"^(?:de\s+reintegro|de\s+descuento|en)\s+", "", m.group(2).strip(), flags=re.I)
            comercio = re.sub(r"\s+", " ", comercio).strip(" .·-|\"'}")
            if not comercio or len(comercio) < 2 or len(comercio) > 45:
                continue
            if any(
                bad in comercio.lower()
                for bad in ("http", "children", "href", "class", "script", "schema.org", "qr ", "nfc", "celular", "en el local", "app modo")
            ):
                continue

            fecha_fin = (
                validar_fecha_iso_estricta(m.group(3))
                if (m.lastindex and m.lastindex >= 3 and m.group(3))
                else ""
            )
            inicio_ctx = max(0, m.start() - 120)
            ctx = texto[inicio_ctx : m.end() + 80]

            entidad = "MODO"
            for kw, nom_banco in mapa_bancos:
                if re.search(rf"\b{re.escape(kw)}\b", ctx, flags=re.I):
                    entidad = nom_banco
                    break

            comercio_limpio = limpiar_comercio(comercio)
            clave = (entidad.lower(), comercio_limpio.lower(), pct_val, fecha_fin)
            if clave in vistas:
                continue
            vistas.add(clave)

            rubro_inferido = _inferir_rubro_modo(comercio_limpio)
            if rubro_inferido == "Otros":
                rubro_inferido = _inferir_rubro_modo(m.group(0))

            normalizadas.append({
                "entidad": entidad,
                "tipo_entidad": inferir_tipo_entidad(entidad),
                "segmento": "Cartera General",
                "rubro": rubro_inferido,
                "comercio": comercio_limpio,
                "porcentaje": pct_val,
                "tope_reintegro": 0,
                "frecuencia_tope": "Por banco / campaña",
                "dias_semana": normalizar_dias(ctx),
                "medio_pago": "QR MODO",
                "cuotas_sin_interes": 0,
                "vigencia_detalle": "Sincronizado automáticamente desde MODO",
                "fuente": "API Pública MODO",
                "fecha_fin": fecha_fin,
                "url_fuente": "https://www.modo.com.ar/promos",
                "exclusiones_criticas": "Verificar comercios adheridos, topes y vigencias en app MODO",
                "solo_actualizar_si_no_es_modo": True,
            })

    return normalizadas, fuente_usada


def _filtrar_promos_modo_legacy_paso_3a(promos: Sequence[dict]) -> Tuple[List[dict], int]:
    """
    Excluye del paso 3a (`obtener_promos_modo` / `API Pública MODO`) las candidatas
    de `entidad == 'MODO'` sin `clave_externa`, ya que MODO se ingesta de forma
    determinística en el paso 3b (`API MODO` con `clave_externa = 'modo_slot:*'`)
    y se enriquece vía `scripts/enrich_galicia_modo_topes.py`.
    Conserva intactas las candidatas de otras entidades/bancos (`solo_actualizar_si_no_es_modo=True`).
    """
    conservadas: List[dict] = []
    omitidas = 0
    for p in promos:
        ent_norm = normalizar_clave(str(p.get("entidad") or ""))
        clave_ext = str(p.get("clave_externa") or "").strip()
        if ent_norm == "modo" and not clave_ext:
            omitidas += 1
            continue
        conservadas.append(p)
    return conservadas, omitidas


def _consultar_macro_curl(url: str) -> Tuple[bool, str, str]:
    import subprocess
    res = subprocess.run(
        [
            "curl", "-sL", "-A",
            "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36",
            url,
        ],
        capture_output=True, text=True, timeout=20,
    )
    patron = chr(34) + r"name" + chr(34) + r"\s*:\s*" + chr(34) + r"([^" + chr(34) + r"]+)" + chr(34) + r".{0,300}?" + chr(34) + r"description" + chr(34) + r"\s*:\s*" + chr(34) + r"([^" + chr(34) + r"]+)" + chr(34)
    pares = re.findall(patron, res.stdout, re.S)
    texto = "\n".join(f"- {n}: {d}" for n, d in pares)[:15000]
    return bool(texto), f"curl · {len(pares)} bloques JSON", texto


def _consultar_playwright(url: str) -> Tuple[bool, str, str]:
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        ctx = browser.new_context(
            user_agent="Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
            locale="es-AR",
        )
        page = ctx.new_page()
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=30000)
            try:
                page.wait_for_function("() => /\\d+%/.test(document.body.innerText)", timeout=15000)
                page.wait_for_timeout(3000)
            except Exception:
                page.wait_for_timeout(5000)
            texto = page.inner_text("body")
        finally:
            page.close()
            browser.close()
    pcts = len(re.findall(r"\d{1,2}\s*%", texto))
    return bool(texto.strip()), f"Playwright · {pcts} señales %", texto


_DIAS_PLAYDIGITAL_MAP = {
    "L": "Lunes",
    "M": "Martes",
    "X": "Miércoles",
    "J": "Jueves",
    "V": "Viernes",
    "S": "Sábado",
    "D": "Domingo",
}

# Bancos Ola 1 integrados vía Play Digital Slots (UUIDs oficiales verificados en /banks)
PLAYDIGITAL_BANCOS_OLA1: Tuple[Dict[str, Any], ...] = (
    {
        "entidad": "BBVA",
        "tipo_entidad": "Banco",
        "bank_uuid": "049ad22b-c0f0-4733-be35-e31256801ce8",
        "url": "https://go.bbva.com.ar/fgo/#/",
        "limit": 250,
    },
    {
        "entidad": "ICBC",
        "tipo_entidad": "Banco",
        "bank_uuid": "bcfcac03-6f79-4995-bfab-7b8916b0747a",
        "url": "https://www.beneficios.icbc.com.ar/",
        "limit": 250,
    },
    {
        "entidad": "Banco Patagonia",
        "tipo_entidad": "Banco",
        "bank_uuid": "467504f6-caaf-4ead-b65b-1e6695ae6202",
        "url": "https://ahorrosybeneficios.bancopatagonia.com.ar/ahorrosybeneficios/",
        "limit": 250,
    },
    {
        "entidad": "Banco Hipotecario",
        "tipo_entidad": "Banco",
        "bank_uuid": "b164059a-b71a-11ea-b3de-0242ac130004",
        "url": "https://www.hipotecario.com.ar/personas/beneficios-personas/",
        "limit": 250,
    },
    {
        "entidad": "Banco Credicoop",
        "tipo_entidad": "Banco",
        "bank_uuid": "b59fbc01-420f-4d88-8d53-be17029bc4ba",
        "url": "https://www.beneficios.bancocredicoop.coop/coop/beneficios/",
        "limit": 250,
    },
    {
        "entidad": "Banco Comafi",
        "tipo_entidad": "Banco",
        "bank_uuid": "ce8aabb1-f663-4832-82ec-de9b5b572aa1",
        "url": "https://www.comafi.com.ar/beneficios-unico.aspx",
        "limit": 250,
    },
)


def _decodificar_dias_playdigital(dias_raw: Any) -> str:
    """Decodifica days_of_week de Play Digital (string compacto 'LMXJVSD'/'L' o lista)."""
    if not dias_raw:
        return ""
    if isinstance(dias_raw, list):
        return ", ".join(str(d).strip() for d in dias_raw if str(d).strip())
    txt = str(dias_raw).strip()
    if not txt:
        return ""
    compacto = txt.upper()
    if re.fullmatch(r"[LMXJVSD]+", compacto):
        orden = ["L", "M", "X", "J", "V", "S", "D"]
        presentes = [_DIAS_PLAYDIGITAL_MAP[ch] for ch in orden if ch in compacto]
        return ", ".join(presentes)
    return txt


def _normalizar_segmento_entidad(entidad: str, texto: str = "") -> str:
    """
    Normaliza segmento bancario según entidad y señales textuales sin aplanar niveles
    (ej. conserva 'Selecta · Nivel 1..5', 'Macro Business', 'Preferencial', 'Éminent',
    'Identité', 'Patagonia Singular', 'Clásica Plus', 'Plan Sueldo / Jubilados').
    """
    ent_n = normalizar_clave(entidad)
    txt_n = normalizar_clave(texto)
    if not txt_n:
        return "Cartera General"
    nivel = _extraer_nivel_segmento(txt_n)
    if "icbc" in ent_n and re.search(r"\bexclusive\b", txt_n):
        return "Exclusive Banking"
    if "patagonia" in ent_n:
        if "singular" in txt_n:
            return "Patagonia Singular"
        if "clasica plus" in txt_n or ("clasica" in txt_n and "plus" in txt_n):
            return "Clásica Plus"
    if "hipotecario" in ent_n and ("buho one" in txt_n or "buho" in txt_n):
        return "Búho One"
    if "comafi" in ent_n and "unico" in txt_n:
        return "Comafi Único"
    if "macro" in ent_n:
        if "selecta" in txt_n or "macroselecta" in txt_n:
            return f"Selecta · {nivel}" if nivel else "Selecta"
        if "macro business" in txt_n or "macrobusiness" in txt_n or re.search(r"\bbusiness\b", txt_n):
            return f"Macro Business · {nivel}" if nivel else "Macro Business"
        if "preferencial" in txt_n or "macropreferencial" in txt_n:
            return f"Preferencial · {nivel}" if nivel else "Preferencial"
        if "platinum" in txt_n:
            return f"Platinum · {nivel}" if nivel else "Platinum"
        if nivel:
            return nivel
    if "galicia" in ent_n and "eminent" in txt_n:
        return "Éminent"
    if "santander" in ent_n and "select" in txt_n:
        return "Select"
    if "bbva" in ent_n and ("premium" in txt_n or "world" in txt_n):
        return "Premium"
    if "supervielle" in ent_n and "identite" in txt_n:
        return "Identité"
    if any(k in txt_n for k in ("jubilados", "haberes", "plan sueldo")):
        return "Plan Sueldo / Jubilados"
    if nivel:
        return nivel
    return "Cartera General"


_API_FETCH_METRICS: List[Dict[str, Any]] = []


def resetear_metricas_api() -> None:
    """Reinicia el registro en memoria de telemetría de paginación/truncamiento por corrida."""
    _API_FETCH_METRICS.clear()


def obtener_metricas_api() -> List[Dict[str, Any]]:
    """Devuelve una copia de las métricas de consulta API acumuladas en la corrida actual."""
    return [dict(m) for m in _API_FETCH_METRICS]


def _registrar_metrica_api(
    fuente: str,
    entidad: str,
    limit_usado: int,
    recibidas: int,
    total_reportado: Optional[int] = None,
    paginas_leidas: int = 1,
    total_pages: Optional[int] = None,
    truncada: bool = False,
    detalle: str = "",
) -> None:
    _API_FETCH_METRICS.append({
        "fuente": str(fuente or "").strip(),
        "entidad": str(entidad or "").strip(),
        "limit_usado": int(limit_usado or 0),
        "recibidas": int(recibidas or 0),
        "total_reportado": int(total_reportado) if isinstance(total_reportado, int) and total_reportado >= 0 else None,
        "paginas_leidas": int(paginas_leidas or 0),
        "total_pages": int(total_pages) if isinstance(total_pages, int) and total_pages >= 0 else None,
        "truncada": bool(truncada),
        "detalle": str(detalle or "").strip(),
    })


_PLAYDIGITAL_MAP_CATEGORY: Dict[int, str] = {
    1: "Supermercados",
    2: "Gastronomía",
    3: "Indumentaria y Shoppings",
    4: "Farmacias y Perfumerías",
    5: "Combustibles",
    6: "Deportes y Calzado",
    7: "Hogar y Construcción",
    8: "Transporte y Movilidad",
    10: "Electro y Tecnología",
    11: "Hogar y Construcción",
    12: "Mascotas",
    13: "Cines, Librerías y Ocio",
    14: "Turismo",
}

_REGLAS_RUBRO_PLAYDIGITAL_TAGS: Tuple[Tuple[re.Pattern, str], ...] = (
    (re.compile(r"\b(?:supermercados?|hipermercados?|mayoristas?|autoservicios?|super)\b", re.I), "Supermercados"),
    (re.compile(r"\b(?:combustibles?|nafta|estaciones?\s+de\s+servicio)\b", re.I), "Combustibles"),
    (re.compile(r"\b(?:gastronomia|restaurantes?|resto|heladerias?|cafeterias?|cafe|bares?|bar|pizzerias?|parrillas?|confiterias?|panaderias?|chocolaterias?|cervecerias?|bodegas?|vinotecas?)\b", re.I), "Gastronomía"),
    (re.compile(r"\b(?:farmacias?|perfumerias?|estetica|belleza|peluquerias?|opticas?|cosmetica|salud|wellness|spa)\b", re.I), "Farmacias y Perfumerías"),
    (re.compile(r"\b(?:carnicerias?|granjas?|pollerias?|pescaderias?|verduleria)\b", re.I), "Carnicerías y Granjas"),
    (re.compile(r"\b(?:deportes?|calzado|zapatillas|gimnasios?|padel|fitness)\b", re.I), "Deportes y Calzado"),
    (re.compile(r"\b(?:indumentaria|ropa|moda|shoppings?|accesorios|marroquineria|lenceria|joyeria)\b", re.I), "Indumentaria y Shoppings"),
    (re.compile(r"\b(?:electro|tecnologia|celulares|informatica|computacion|electrodomesticos)\b", re.I), "Electro y Tecnología"),
    (re.compile(r"\b(?:hogar|deco|decoracion|muebles|colchones|sommier|construccion|pinturerias?|ferreterias?|sanitarios|bazar|blanqueria|jardin)\b", re.I), "Hogar y Construcción"),
    (re.compile(r"\b(?:jugueterias?|juguetes)\b", re.I), "Jugueterías"),
    (re.compile(r"\b(?:librerias?|libros|papeleria|cines?|teatros?|espectaculos?|shows?|recitales?|entretenimiento|ocio|balnearios?)\b", re.I), "Cines, Librerías y Ocio"),
    (re.compile(r"\b(?:turismo|viajes|hoteles?|vuelos|pasajes|aereos|alojamiento)\b", re.I), "Turismo"),
    (re.compile(r"\b(?:mascotas?|veterinarias?|pet\s*shops?|forrajeria)\b", re.I), "Mascotas"),
    (re.compile(r"\b(?:transporte|telepase|sube|peajes?|automotor|neumaticos|gomerias?|talleres?|lubricentros?)\b", re.I), "Transporte y Movilidad"),
    (re.compile(r"\b(?:educacion|universidad|cursos?|colegios?|institutos?)\b", re.I), "Educación"),
)

_RE_BANCO_EXPLICITO_EN_CARD = re.compile(
    r"(?:^|[^a-z0-9])(macro(?:selecta|business|platinum|preferencial)?\d*|santander|bbva|icbc|hipotecario|credicoop|comafi|patagonia|galicia|nacion|bna|ciudad|supervielle)(?:$|[^a-z0-9])",
    flags=re.IGNORECASE,
)


def _es_card_bancos_adheridos_playdigital(
    extras_texto: Sequence[str],
    slug: str = "",
) -> bool:
    """
    Devuelve True si una card de PlayDigital corresponde a una campaña multi-banco genérica
    etiquetada 'Bancos adheridos' (ya cubierta por API MODO) y no menciona un banco propio.
    """
    if not extras_texto:
        return False
    tiene_bancos_adh = any(normalizar_clave(t) == "bancos adheridos" for t in extras_texto)
    if not tiene_bancos_adh:
        return False
    otros_extras = " ".join(
        str(t or "") for t in extras_texto if normalizar_clave(t) != "bancos adheridos"
    )
    if _RE_BANCO_EXPLICITO_EN_CARD.search(normalizar_clave(otros_extras)):
        return False
    if _RE_BANCO_EXPLICITO_EN_CARD.search(normalizar_clave(slug)):
        return False
    return True


def _inferir_rubro_playdigital_desde_card(
    categories_whitelist: Any = None,
    search_tags: Any = None,
    title: str = "",
) -> str:
    """
    Clasifica el rubro canónico de una card de PlayDigital a partir de `categories_whitelist`
    (`map_category` + `sub_categories`) y `search_tags` (costo LLM $0).
    Devuelve '' si no hay señal confiable.
    """
    cats_list: List[dict] = []
    if isinstance(categories_whitelist, dict):
        raw_cats = categories_whitelist.get("categories") or []
        if isinstance(raw_cats, list):
            cats_list = [x for x in raw_cats if isinstance(x, dict)]
    elif isinstance(categories_whitelist, list):
        cats_list = [x for x in categories_whitelist if isinstance(x, dict)]

    tags_txt = ""
    if isinstance(search_tags, list):
        tags_txt = " ".join(str(t or "") for t in search_tags)
    elif isinstance(search_tags, str):
        tags_txt = search_tags
    tags_norm = normalizar_clave(f"{tags_txt} {title}")

    for entry in cats_list:
        mc_raw = entry.get("map_category")
        try:
            mc = int(mc_raw)
        except (TypeError, ValueError):
            continue
        subs_raw = entry.get("sub_categories") or []
        subs = set()
        for sc in subs_raw:
            try:
                subs.add(int(sc))
            except (TypeError, ValueError):
                continue

        if mc == 1:
            if subs and subs == {44}:
                return "Carnicerías y Granjas"
            return "Supermercados"
        if mc == 3:
            if (subs and subs == {35}) or re.search(r"\b(?:deportes?|calzado|zapatillas)\b", tags_norm):
                return "Deportes y Calzado"
            return "Indumentaria y Shoppings"
        if mc == 13:
            if 15 in subs and 20 not in subs:
                return "Jugueterías"
            return "Cines, Librerías y Ocio"
        if mc == 14:
            if 7 in subs and 31 not in subs and 57 not in subs:
                return "Transporte y Movilidad"
            if 9 in subs and 31 not in subs and 57 not in subs:
                return "Cines, Librerías y Ocio"
            return "Turismo"
        if mc in _PLAYDIGITAL_MAP_CATEGORY:
            return _PLAYDIGITAL_MAP_CATEGORY[mc]

    if tags_norm:
        for patron, rubro in _REGLAS_RUBRO_PLAYDIGITAL_TAGS:
            if patron.search(tags_norm):
                return rubro
    return ""


def _consultar_playdigital_api(
    bank_uuid: str,
    entidad: str,
    limit: int = 250,
    timeout: float = 20.0,
    max_intentos: int = 2,
    max_pages: int = 15,
    filtrar_bancos_adheridos: bool = True,
) -> Tuple[bool, str, str]:
    api_url = "https://rewards-handler.playdigital.com.ar/slots"
    headers = {
        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36",
        "Accept": "application/json",
    }
    page_size = max(1, min(int(limit or 250), 1000))
    limite_paginas = max(1, int(max_pages or 1))
    cards_unicas: List[dict] = []
    claves_vistas: set = set()
    total_results_meta: Optional[int] = None
    total_pages_meta: Optional[int] = None
    paginas_leidas = 0
    truncada = False

    try:
        for page in range(1, limite_paginas + 1):
            r = None
            for intento in range(max(1, max_intentos)):
                try:
                    r = requests.get(
                        api_url,
                        params={
                            "slots": "web-banco-hub-promos_corriendo",
                            "source": "web_bank",
                            "banks": bank_uuid,
                            "origin": "web_bank",
                            "slot_info": "false",
                            "limit": page_size,
                            "page": page,
                            "fcalcstatus": "running",
                        },
                        headers=headers,
                        timeout=timeout,
                    )
                except requests.RequestException:
                    if intento + 1 >= max_intentos:
                        if page == 1:
                            raise
                        r = None
                        break
                    time.sleep(1.0)
                    continue
                if r.ok or r.status_code == 403 or intento + 1 >= max_intentos:
                    break
                if r.status_code in (429, 500, 502, 503, 504):
                    time.sleep(1.0 * (intento + 1))
                    continue
                break

            if r is None or not r.ok:
                if page == 1:
                    code = r.status_code if r is not None else "sin_respuesta"
                    return False, f"API PlayDigital {entidad} HTTP {code}", ""
                truncada = True
                break

            payload = r.json() or {}
            paginas_leidas = page
            meta_pag = ((payload.get("metadata") or {}).get("pagination") or {})
            if isinstance(meta_pag.get("total_results"), int) and meta_pag["total_results"] > 0:
                total_results_meta = meta_pag["total_results"]
            if isinstance(meta_pag.get("total_pages"), int) and meta_pag["total_pages"] > 0:
                total_pages_meta = meta_pag["total_pages"]

            cards = (payload.get("data") or {}).get("cards") or []
            if not cards:
                break

            nuevos_en_pagina = 0
            for idx_c, c in enumerate(cards):
                slug_c = str(c.get("slug") or "").strip()
                cid_c = str(c.get("id") or "").strip()
                if slug_c:
                    clave_c = f"slug:{slug_c}"
                elif cid_c:
                    clave_c = f"id:{cid_c}"
                else:
                    rows_sig = "|".join(
                        str(item.get("text") or "").strip()
                        for item in (c.get("content") or {}).get("row", [])
                    )
                    clave_c = f"row:{rows_sig or f'{page}:{idx_c}'}"
                if clave_c in claves_vistas:
                    continue
                claves_vistas.add(clave_c)
                cards_unicas.append(c)
                nuevos_en_pagina += 1

            # Condiciones de corte limpias y guarda anti-loop
            if total_pages_meta is not None:
                if page >= total_pages_meta:
                    break
                if nuevos_en_pagina == 0:
                    break
            else:
                if len(cards) < page_size or nuevos_en_pagina == 0:
                    break

            if page >= limite_paginas:
                truncada = True

        if total_pages_meta is not None and paginas_leidas < total_pages_meta:
            truncada = True

        lineas = []
        omitidas_bancos_adheridos = 0
        for c in cards_unicas:
            rows = [str(item.get("text")).strip() for item in c.get("content", {}).get("row", []) if item.get("text")]
            if len(rows) >= 2:
                comercio, beneficio = rows[0], rows[1]
                extras_texto = [
                    r_txt for r_txt in rows[2:]
                    if not r_txt.isdigit() and len(r_txt) <= 80
                ]
                slug = str(c.get("slug") or "").strip()
                if filtrar_bancos_adheridos and _es_card_bancos_adheridos_playdigital(extras_texto, slug=slug):
                    omitidas_bancos_adheridos += 1
                    continue
                extra_txt = f"{c.get('title') or ''} {c.get('search_tags') or ''}".lower()
                for loc_kw, loc_label in [
                    ("pinamar", "Pinamar"),
                    ("carilo", "Cariló"),
                    ("mar del plata", "Mar del Plata"),
                    ("villa gesell", "Villa Gesell"),
                    ("gesell", "Villa Gesell"),
                    ("miramar", "Miramar"),
                    ("necochea", "Necochea"),
                    ("costa esmeralda", "Costa Esmeralda"),
                ]:
                    if loc_kw in extra_txt and loc_kw not in comercio.lower():
                        comercio = f"{comercio} ({loc_label})"
                        break
                tope = next(
                    (
                        r_txt
                        for r_txt in rows[2:]
                        if r_txt.isdigit()
                        and int(r_txt) > 0
                        and not es_tope_anomalo(int(r_txt))[0]
                    ),
                    "",
                )
                tope_txt = f" | Tope ${tope}" if tope else ""
                extras_txt = f" | {' · '.join(extras_texto)}" if extras_texto else ""
                stop_raw = str(c.get("stop_date") or "").strip()
                hasta = _parsear_fecha_ciudad_art(stop_raw) or (stop_raw[:10] if len(stop_raw) >= 10 else "")
                hasta_txt = f" | hasta {hasta}" if hasta else ""
                dias_dec = _decodificar_dias_playdigital(c.get("days_of_week"))
                dias_txt = f" | {dias_dec}" if dias_dec else ""
                slug_txt = f" | slug:{slug}" if slug else ""
                short_desc = " ".join(str(c.get("short_description") or "").replace("|", " ").split()).strip()
                short_desc_txt = f" | short_desc:{short_desc}" if short_desc else ""
                rubro_pd = _inferir_rubro_playdigital_desde_card(
                    categories_whitelist=c.get("categories_whitelist"),
                    search_tags=c.get("search_tags"),
                    title=str(c.get("title") or ""),
                )
                rubro_txt = f" | rubro:{rubro_pd}" if rubro_pd else ""
                lineas.append(
                    f"- {comercio}: {beneficio}{tope_txt}{extras_txt}{dias_txt}{hasta_txt}{rubro_txt}{slug_txt}{short_desc_txt} | Banco {entidad}"
                )
        texto = "\n".join(lineas)
        _registrar_metrica_api(
            fuente="API PlayDigital",
            entidad=entidad,
            limit_usado=page_size,
            recibidas=len(cards_unicas),
            total_reportado=total_results_meta,
            paginas_leidas=paginas_leidas,
            total_pages=total_pages_meta,
            truncada=truncada,
            detalle=f"pags={paginas_leidas}/{total_pages_meta or paginas_leidas},omit_adh={omitidas_bancos_adheridos}",
        )
        pags_info = f" ({paginas_leidas} pág.)" if paginas_leidas > 1 else ""
        omit_info = f", -{omitidas_bancos_adheridos} adh." if omitidas_bancos_adheridos else ""
        return bool(texto), f"API PlayDigital {entidad} · {len(lineas)} promos{pags_info}{omit_info}", texto
    except Exception as exc:
        return False, f"API PlayDigital {entidad} error ({type(exc).__name__})", ""


PATAGONIA_BENEFICIOS_URL = "https://ahorrosybeneficios.bancopatagonia.com.ar/ahorrosybeneficios/"
PATAGONIA_FICHA_MAX_FETCHES = 25
PATAGONIA_FICHA_TIMEOUT = 10.0

_MESES_ES_PATAGONIA: Dict[str, int] = {
    "ene": 1,
    "enero": 1,
    "feb": 2,
    "febrero": 2,
    "mar": 3,
    "marzo": 3,
    "abr": 4,
    "abril": 4,
    "may": 5,
    "mayo": 5,
    "jun": 6,
    "junio": 6,
    "jul": 7,
    "julio": 7,
    "ago": 8,
    "agosto": 8,
    "sep": 9,
    "sept": 9,
    "septiembre": 9,
    "setiembre": 9,
    "oct": 10,
    "octubre": 10,
    "nov": 11,
    "noviembre": 11,
    "dic": 12,
    "diciembre": 12,
}

_MAPA_RUBROS_PATAGONIA_COMERCIO: Dict[str, str] = {
    "galerias pacifico": "Indumentaria y Shoppings",
    "awada": "Indumentaria y Shoppings",
    "rapanui": "Gastronomía",
    "open sports": "Deportes y Calzado",
    "casa elvira": "Electro y Tecnología",
    "carlos isla": "Hogar y Construcción",
}

_ORDEN_DIAS_ES = ("Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo")


def _normalizar_dias_patagonia(texto: str) -> str:
    """Normaliza días incluyendo rangos como 'Lunes a Viernes' o 'Viernes a Domingos'."""
    s = " ".join(str(texto or "").split()).strip()
    if not s:
        return "Todos los días"
    s_norm = normalizar_clave(s)
    if "todos los dias" in s_norm:
        return "Todos los días"

    m_rango = re.search(
        r"\b(lunes|martes|miercoles|jueves|viernes|sabados?|domingos?)\s+a\s+"
        r"(lunes|martes|miercoles|jueves|viernes|sabados?|domingos?)\b",
        s_norm,
    )
    if m_rango:
        d_ini_key = m_rango.group(1).rstrip("s") if m_rango.group(1).endswith("os") else m_rango.group(1)
        d_fin_key = m_rango.group(2).rstrip("s") if m_rango.group(2).endswith("os") else m_rango.group(2)
        d_ini = DIAS_MAP.get(d_ini_key)
        d_fin = DIAS_MAP.get(d_fin_key)
        if d_ini and d_fin:
            i_ini = _ORDEN_DIAS_ES.index(d_ini)
            i_fin = _ORDEN_DIAS_ES.index(d_fin)
            if i_ini <= i_fin:
                return ", ".join(_ORDEN_DIAS_ES[i_ini : i_fin + 1])
            return ", ".join(list(_ORDEN_DIAS_ES[i_ini:]) + list(_ORDEN_DIAS_ES[: i_fin + 1]))

    # Normalizar plurales Sábados/Domingos antes de delegar a normalizar_dias
    s_limpio = re.sub(r"\bsabados\b", "sabado", s_norm)
    s_limpio = re.sub(r"\bdomingos\b", "domingo", s_limpio)
    return normalizar_dias(s_limpio)


def _parsear_fecha_fin_patagonia(texto_vigencia: str, hoy_iso: str = "") -> str:
    """Extrae fecha_fin YYYY-MM-DD desde 'DESDE DD/MM AL DD/MM' resolviendo cambio de año."""
    s = " ".join(str(texto_vigencia or "").split()).strip()
    if not s:
        return ""
    fecha_explicita = _parsear_fecha_supervielle(s)
    if fecha_explicita:
        return fecha_explicita

    m = re.search(
        r"desde\s+(\d{1,2})/(\d{1,2})\s+al\s+(\d{1,2})/(\d{1,2})",
        s,
        flags=re.IGNORECASE,
    )
    if not m:
        return ""
    _, m_ini, d_fin, m_fin = int(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4))
    ref = date.fromisoformat(hoy_iso) if validar_fecha_iso_estricta(hoy_iso) else datetime.now(TZ_AR).date()
    anio_fin = ref.year
    if m_fin < m_ini and ref.month >= m_ini:
        anio_fin = ref.year + 1
    try:
        cand = date(anio_fin, m_fin, d_fin)
        if cand < ref and m_fin < m_ini:
            cand = date(anio_fin + 1, m_fin, d_fin)
        return cand.isoformat()
    except ValueError:
        return ""


def _extraer_tiers_patagonia_footer(footer_txt: str, nota_p6: str = "") -> List[Tuple[str, int]]:
    """
    Extrae pares (segmento, porcentaje) desde el footer de una card de Banco Patagonia.
    Cuando el footer contiene múltiples paquetes (ej. 'CLASICA PLUS 20% SINGULAR 30%'),
    desdobla en un item por paquete para no colapsar tiers en una sola fila.
    """
    nota_norm = normalizar_clave(nota_p6)
    es_plan_sueldo = any(k in nota_norm for k in ("acreditar tu sueldo", "plan sueldo", "jubilados"))
    footer_norm = normalizar_clave(footer_txt)

    matches = [
        m for m in re.finditer(r"(\d{1,2})\s*%", footer_txt or "")
        if 0 < int(m.group(1)) <= 80
    ]
    if len(matches) >= 2:
        tiers: List[Tuple[str, int]] = []
        vistos_tier: set = set()
        prev_end = 0
        for m in matches:
            pct = int(m.group(1))
            etiqueta_raw = (footer_txt or "")[prev_end:m.start()]
            prev_end = m.end()
            et_norm = normalizar_clave(etiqueta_raw)
            if "singular" in et_norm:
                seg = "Patagonia Singular"
            elif "clasica" in et_norm and "plus" in et_norm:
                seg = "Plan Sueldo / Jubilados" if es_plan_sueldo else "Clásica Plus"
            elif "plus" in et_norm:
                seg = "Plan Sueldo / Jubilados" if es_plan_sueldo else "Clásica Plus"
            elif "clasica" in et_norm:
                seg = "Plan Sueldo / Jubilados" if es_plan_sueldo else "Cartera General"
            else:
                seg = "Plan Sueldo / Jubilados" if es_plan_sueldo else "Cartera General"
            clave_t = (normalizar_clave(seg), pct)
            if clave_t not in vistos_tier:
                vistos_tier.add(clave_t)
                tiers.append((seg, pct))
        return tiers

    pct_unico = int(matches[0].group(1)) if matches else 0
    if es_plan_sueldo:
        seg_unico = "Plan Sueldo / Jubilados"
    elif "singular" in footer_norm and "clasica" not in footer_norm and "plus" not in footer_norm:
        seg_unico = "Patagonia Singular"
    elif "clasica" in footer_norm and "plus" in footer_norm:
        seg_unico = "Clásica Plus"
    else:
        seg_unico = "Cartera General"
    return [(seg_unico, pct_unico)]


def _parsear_patagonia_html(
    html_text: str,
    base_url: str = PATAGONIA_BENEFICIOS_URL,
    hoy_iso: str = "",
) -> List[dict]:
    """Parsea cards <li class='product-item'> de ahorrosybeneficios.bancopatagonia.com.ar."""
    if not html_text or BeautifulSoup is None:
        return []

    soup = BeautifulSoup(html_text, "html.parser")
    promos: List[dict] = []
    vistos: set = set()

    for card in soup.select("li.product-item"):
        nom_el = card.select_one(".product-item-name") or card.select_one(".list-detalles-name")
        img_el = card.find("img", alt=True)
        comercio_raw = (
            " ".join(nom_el.get_text(" ", strip=True).split()).strip()
            if nom_el
            else (str(img_el.get("alt") or "").strip() if img_el else "")
        )
        if not comercio_raw:
            continue
        comercio = limpiar_comercio(comercio_raw)

        href = ""
        for a_tag in card.find_all("a", href=True):
            h = str(a_tag.get("href") or "").strip()
            if h.startswith(("http://", "https://")):
                href = h
                break
        url_fuente = href or base_url

        dias_el = card.select_one(".dias") or card.select_one(".list-dias")
        vig_el = card.select_one(".list-vigencia") or card.select_one(".list-detalles-vigencia")
        tope_el = card.select_one(".list-tope") or card.select_one(".list-detalles-tope")
        p6_el = card.select_one(".list-promo6-price")
        footer_el = card.select_one(".list-promo-footer")

        dias_txt = " ".join(dias_el.get_text(" ", strip=True).split()) if dias_el else ""
        vig_txt = " ".join(vig_el.get_text(" ", strip=True).split()) if vig_el else ""
        tope_txt = " ".join(tope_el.get_text(" ", strip=True).split()) if tope_el else ""
        nota_p6 = " ".join(p6_el.get_text(" ", strip=True).split()) if p6_el else ""
        footer_txt = " ".join(footer_el.get_text(" ", strip=True).split()) if footer_el else ""

        dias_semana = _normalizar_dias_patagonia(dias_txt or vig_txt)
        fecha_fin = _parsear_fecha_fin_patagonia(vig_txt, hoy_iso=hoy_iso)
        if hoy_iso and fecha_fin and fecha_fin < hoy_iso:
            continue

        # Extraer cuotas (clases ncuotas/cuotas o nota p6)
        cuotas = 0
        ncuotas_el = card.select_one(".ncuotas")
        if ncuotas_el:
            m_nc = re.search(r"(\d{1,2})", ncuotas_el.get_text(" ", strip=True))
            if m_nc:
                cuotas = int(m_nc.group(1))
        if cuotas == 0:
            m_cuo = re.search(r"(\d{1,2})\s*cuotas", f"{footer_txt} {nota_p6}", flags=re.IGNORECASE)
            if m_cuo:
                cuotas = int(m_cuo.group(1))

        # Extraer porcentajes por tier (CLASICA / PLUS / SINGULAR) desdoblando multi-paquete
        tiers = _extraer_tiers_patagonia_footer(footer_txt, nota_p6=nota_p6)
        tiers_validos = [(seg, pct) for seg, pct in tiers if pct > 0 or cuotas > 0]
        if not tiers_validos:
            continue

        nota_norm = normalizar_clave(nota_p6)

        # Tope: nunca inventar monto si dice 'Ver tope'
        tope_norm = normalizar_clave(tope_txt)
        tope_reintegro: Optional[int] = None
        frecuencia_tope = ""
        es_sin_tope = "sin tope" in tope_norm
        es_ver_tope = "ver tope" in tope_norm
        if es_sin_tope:
            tope_reintegro = 0
            frecuencia_tope = "Sin tope"
        else:
            m_monto = re.search(r"\$\s*([\d.]+)", tope_txt)
            if m_monto and m_monto.group(1).replace(".", "").isdigit():
                val_tope = int(m_monto.group(1).replace(".", ""))
                if 100 <= val_tope <= 5_000_000:
                    tope_reintegro = val_tope
                    frecuencia_tope = "Por mes"

        # Estado de auditoría conservador cuando falta tope ('Ver tope') o fecha_fin
        if es_ver_tope and tope_reintegro is None:
            estado_auditoria = "Verificada_parcial" if fecha_fin else "Pendiente_verificacion"
        elif fecha_fin and (es_sin_tope or (tope_reintegro is not None and tope_reintegro > 0)):
            estado_auditoria = "Verificada"
        else:
            estado_auditoria = "Verificada_parcial"

        # Rubro: mapa directo + inferencia normalizada
        com_norm = normalizar_clave(comercio)
        rubro = _MAPA_RUBROS_PATAGONIA_COMERCIO.get(com_norm) or _inferir_rubro_modo(
            f"{comercio} {nota_p6}"
        )
        if rubro == "Otros" and "electro" in nota_norm:
            rubro = "Electro y Tecnología"

        exclusiones = (
            "Ver tope y condiciones en legales de Banco Patagonia"
            if es_ver_tope and tope_reintegro is None
            else "Verificar tarjetas participantes, locales adheridos y vigencia en Banco Patagonia"
        )

        es_multi_tier = len(tiers_validos) > 1
        for segmento, porcentaje in tiers_validos:
            partes_vig: List[str] = []
            if es_multi_tier and porcentaje > 0:
                partes_vig.append(f"{porcentaje}% ({segmento})")
            elif cuotas > 0:
                partes_vig.append(f"{cuotas} cuotas sin interés")
            if es_sin_tope:
                partes_vig.append("Sin tope")
            if nota_p6:
                partes_vig.append(nota_p6)
            if vig_txt and not fecha_fin:
                partes_vig.append(vig_txt)
            vigencia_detalle = normalizar_vigencia_detalle(" · ".join(partes_vig)[:260], fecha_fin)

            clave_dedup = (com_norm, normalizar_clave(segmento), dias_semana, porcentaje, cuotas)
            if clave_dedup in vistos:
                continue
            vistos.add(clave_dedup)

            promos.append({
                "entidad": "Banco Patagonia",
                "tipo_entidad": "Banco",
                "segmento": segmento,
                "rubro": rubro,
                "comercio": comercio,
                "dias_semana": dias_semana,
                "porcentaje": porcentaje,
                "tope_reintegro": tope_reintegro,
                "frecuencia_tope": frecuencia_tope,
                "medio_pago": "Tarjeta Banco Patagonia",
                "cuotas_sin_interes": cuotas,
                "vigencia_detalle": vigencia_detalle,
                "fuente": "Portal Banco Patagonia",
                "fecha_fin": fecha_fin,
                "url_fuente": url_fuente,
                "exclusiones_criticas": exclusiones,
                "estado_auditoria": estado_auditoria,
                "solo_actualizar_si_no_es_modo": False,
            })

    return promos


def _parsear_fecha_mes_es_patagonia(texto: str) -> str:
    """Parsea fechas con mes en español abreviado o completo, ej. '30 dic. 2026' -> '2026-12-30'."""
    s = " ".join(str(texto or "").split()).strip()
    if not s:
        return ""
    for m in re.finditer(
        r"\b(\d{1,2})\s+(?:de\s+)?([a-záéíóúñ]{3,12})\.?\s+(?:de\s+)?(\d{4})\b",
        s,
        flags=re.IGNORECASE,
    ):
        dia = int(m.group(1))
        mes_key = normalizar_clave(m.group(2))
        anio = int(m.group(3))
        mes = _MESES_ES_PATAGONIA.get(mes_key)
        if not mes:
            continue
        try:
            return date(anio, mes, dia).isoformat()
        except ValueError:
            continue
    return ""


def _extraer_tope_patagonia_texto(
    texto: str,
    permitir_monto_suelto: bool = False,
) -> Tuple[Optional[int], str]:
    """
    Extrae (tope_reintegro, frecuencia_tope) desde texto de ficha o legales de Banco Patagonia.
    Soporta 'Sin tope', 'Tope: $12500' y 'TOPE POR PLAZO DE VIGENCIA $12.500'.
    Devuelve (None, '') si no encuentra un tope verificable.
    """
    s = " ".join(str(texto or "").split()).strip()
    if not s:
        return None, ""
    low = s.lower()
    if any(frase in low for frase in ("sin tope", "sin límite", "sin limite")):
        return 0, "Sin tope"

    m = re.search(
        r"tope(?:\s+(?:de\s+reintegro|por\s+plazo\s+de\s+vigencia|por\s+vigencia|"
        r"por\s+cuenta|por\s+mes|mensual|semanal|diario|por\s+transacci[oó]n|m[aá]ximo))?"
        r"\s*:?\s*(?:de\s+)?\$\s*(\d+(?:\.\d{3})*|\d+)(?:,\d{1,2})?",
        s,
        flags=re.IGNORECASE,
    )
    if not m and permitir_monto_suelto:
        m = re.search(r"\$\s*(\d+(?:\.\d{3})*|\d+)(?:,\d{1,2})?", s)
    if not m:
        return None, ""

    num_str = m.group(1).replace(".", "")
    if not num_str.isdigit():
        return None, ""
    val = int(num_str)
    if es_tope_anomalo(val)[0]:
        return None, ""

    ctx_low = m.group(0).lower()
    if "plazo de vigencia" in ctx_low or "por vigencia" in ctx_low:
        freq = "Por vigencia"
    elif "seman" in ctx_low:
        freq = "Por semana"
    elif "transacci" in ctx_low or "compra" in ctx_low:
        freq = "Por transacción"
    elif "diario" in ctx_low or "por día" in ctx_low or "por dia" in ctx_low:
        freq = "Por día"
    else:
        freq = "Por mes"
    return val, freq


def _parsear_ficha_patagonia_html(
    html_text: str,
    porcentaje: int = 0,
    segmento: str = "",
) -> Dict[str, Any]:
    """
    Extrae fecha_fin, tope_reintegro y frecuencia_tope desde el HTML de una ficha
    individual de ahorrosybeneficios.bancopatagonia.com.ar.
    """
    resultado: Dict[str, Any] = {
        "fecha_fin": "",
        "tope_reintegro": None,
        "frecuencia_tope": "",
    }
    if not html_text or BeautifulSoup is None:
        return resultado

    soup = BeautifulSoup(html_text, "html.parser")

    # 1. Extraer fecha_fin: priorizar rango 'al DD/MM/YYYY' de la ficha y soportar 'VIGENCIA HASTA <d> <mes>. <YYYY>'
    fecha_fin = ""
    vig_el = soup.select_one(".block-info-detalles .vigencia") or soup.select_one(".vigencia")
    if vig_el:
        vig_txt = " ".join(vig_el.get_text(" ", strip=True).split())
        fecha_fin = _parsear_fecha_supervielle(vig_txt) or _parsear_fecha_mes_es_patagonia(vig_txt)

    if not fecha_fin:
        td_vig = soup.find("td", attrs={"data-th": re.compile(r"vigencia\s+hasta", re.I)})
        if td_vig:
            td_txt = " ".join(td_vig.get_text(" ", strip=True).split())
            fecha_fin = _parsear_fecha_mes_es_patagonia(td_txt) or _parsear_fecha_supervielle(td_txt)

    texto_completo = " ".join(soup.get_text(" ", strip=True).split())
    if not fecha_fin:
        m_vh = re.search(
            r"vigencia\s+hasta\s+(\d{1,2}\s+(?:de\s+)?[a-záéíóúñ]{3,12}\.?\s+(?:de\s+)?\d{4}|\d{1,2}/\d{1,2}/\d{2,4})",
            texto_completo,
            flags=re.IGNORECASE,
        )
        if m_vh:
            fecha_fin = _parsear_fecha_mes_es_patagonia(m_vh.group(1)) or _parsear_fecha_supervielle(
                f"al {m_vh.group(1)}"
            )

    if not fecha_fin:
        tyc_el = soup.select_one("#TyC") or soup.select_one("#popup-modal")
        tyc_txt = " ".join(tyc_el.get_text(" ", strip=True).split()) if tyc_el else texto_completo
        fecha_fin = _parsear_fecha_supervielle(tyc_txt) or _parsear_fecha_supervielle(texto_completo)

    resultado["fecha_fin"] = validar_fecha_iso_estricta(fecha_fin)

    # 2. Extraer tope_reintegro priorizando el bloque/segmento que coincida con el porcentaje de la promo
    seg_norm = normalizar_clave(segmento)
    busca_singular = "singular" in seg_norm
    candidatos: List[Tuple[Tuple[int, int, int], int, str]] = []

    for idx, bloque in enumerate(soup.select(".list-benef")):
        bloque_txt = " ".join(bloque.get_text(" ", strip=True).split())
        pct_el = bloque.select_one(".list-benef-price-percentage")
        pct_src = " ".join(pct_el.get_text(" ", strip=True).split()) if pct_el else bloque_txt
        m_pct = re.search(r"(\d{1,2})\s*%", pct_src)
        pct_bloque = int(m_pct.group(1)) if m_pct else 0

        seg_el = (
            bloque.select_one(".list-benef-price-text-sueldo")
            or bloque.select_one(".list-benef-price-text")
        )
        seg_bloque = normalizar_clave(
            " ".join(seg_el.get_text(" ", strip=True).split()) if seg_el else bloque_txt
        )

        tope_el = bloque.find(attrs={"data-th": re.compile(r"^tope$", re.I)})
        if tope_el:
            tope_b, freq_b = _extraer_tope_patagonia_texto(
                tope_el.get_text(" ", strip=True),
                permitir_monto_suelto=True,
            )
        else:
            tope_b, freq_b = _extraer_tope_patagonia_texto(bloque_txt, permitir_monto_suelto=False)

        if tope_b is None:
            continue

        pct_match = 1 if (porcentaje > 0 and pct_bloque == porcentaje) else 0
        seg_match = 1 if (
            (busca_singular and "singular" in seg_bloque)
            or (not busca_singular and ("clasica" in seg_bloque or "plus" in seg_bloque))
        ) else 0
        candidatos.append(((pct_match, seg_match, -idx), tope_b, freq_b))

    if not candidatos:
        tyc_el = soup.select_one("#TyC") or soup.select_one("#popup-modal")
        fuente_legales = " ".join(tyc_el.get_text(" ", strip=True).split()) if tyc_el else texto_completo
        secciones = [
            s.strip()
            for s in re.split(r"(?=Legales\s+Patagonia)", fuente_legales, flags=re.IGNORECASE)
            if s.strip()
        ] or [fuente_legales]

        for idx, sec in enumerate(secciones):
            tope_s, freq_s = _extraer_tope_patagonia_texto(sec, permitir_monto_suelto=False)
            if tope_s is None:
                continue
            sec_norm = normalizar_clave(sec)
            pct_match = 1 if (porcentaje > 0 and re.search(rf"\b{porcentaje}\s*%", sec)) else 0
            seg_match = 1 if (
                (busca_singular and "singular" in sec_norm)
                or (not busca_singular and ("clasica" in sec_norm or "plus" in sec_norm))
            ) else 0
            candidatos.append(((pct_match, seg_match, -idx), tope_s, freq_s))

    if candidatos:
        candidatos.sort(key=lambda item: item[0], reverse=True)
        _, tope_ganador, freq_ganadora = candidatos[0]
        resultado["tope_reintegro"] = tope_ganador
        resultado["frecuencia_tope"] = freq_ganadora

    return resultado


def _promo_patagonia_tiene_tope_valido(promo: dict) -> bool:
    """Devuelve True si la promo tiene tope numérico > 0 o frecuencia explícita 'Sin tope'."""
    freq = str(promo.get("frecuencia_tope") or "").strip().lower()
    if freq == "sin tope":
        return True
    tope = promo.get("tope_reintegro")
    try:
        return tope is not None and float(tope) > 0
    except (TypeError, ValueError):
        return False


def _promo_patagonia_necesita_enrichment(
    promo: dict,
    base_url: str = PATAGONIA_BENEFICIOS_URL,
) -> bool:
    """Devuelve True solo si la promo tiene url_fuente individual y le falta tope o fecha_fin."""
    url_f = str(promo.get("url_fuente") or "").strip()
    if not url_f.startswith(("http://", "https://")):
        return False
    if url_f.rstrip("/") == base_url.rstrip("/"):
        return False
    fecha_ok = bool(validar_fecha_iso_estricta(promo.get("fecha_fin")))
    tope_ok = _promo_patagonia_tiene_tope_valido(promo)
    return not (fecha_ok and tope_ok)


def _enriquecer_promos_patagonia_con_fichas(
    promos: List[dict],
    hoy_iso: str = "",
    base_url: str = PATAGONIA_BENEFICIOS_URL,
    max_fetches: int = PATAGONIA_FICHA_MAX_FETCHES,
    timeout: float = PATAGONIA_FICHA_TIMEOUT,
) -> Tuple[int, int, int]:
    """
    Completa tope_reintegro y/o fecha_fin consultando la ficha individual (url_fuente)
    solo para promos de Banco Patagonia incompletas, acotado a max_fetches por corrida.
    Devuelve (fetches_realizados, promos_enriquecidas, errores_fetch).
    """
    fetches = 0
    enriquecidas = 0
    errores = 0
    cache_html: Dict[str, Optional[str]] = {}

    for promo in promos:
        if not _promo_patagonia_necesita_enrichment(promo, base_url=base_url):
            continue

        url_f = str(promo.get("url_fuente") or "").strip()
        if url_f not in cache_html:
            if fetches >= max_fetches:
                continue
            fetches += 1
            try:
                resp = requests.get(url_f, headers=HEADERS_HTTP, timeout=timeout, allow_redirects=True)
                if getattr(resp, "status_code", None) == 403:
                    cache_html[url_f] = None
                    errores += 1
                    break
                if resp.ok and resp.text:
                    cache_html[url_f] = resp.text
                else:
                    cache_html[url_f] = None
                    errores += 1
            except Exception:
                cache_html[url_f] = None
                errores += 1

        html_ficha = cache_html.get(url_f)
        if not html_ficha:
            continue

        try:
            pct = int(round(float(promo.get("porcentaje") or 0)))
        except (TypeError, ValueError):
            pct = 0
        datos = _parsear_ficha_patagonia_html(
            html_ficha,
            porcentaje=pct,
            segmento=str(promo.get("segmento") or ""),
        )

        cambio = False
        if not validar_fecha_iso_estricta(promo.get("fecha_fin")) and datos["fecha_fin"]:
            promo["fecha_fin"] = datos["fecha_fin"]
            promo["vigencia_detalle"] = normalizar_vigencia_detalle(
                promo.get("vigencia_detalle"),
                promo["fecha_fin"],
            )
            cambio = True

        if not _promo_patagonia_tiene_tope_valido(promo) and datos["tope_reintegro"] is not None:
            promo["tope_reintegro"] = datos["tope_reintegro"]
            promo["frecuencia_tope"] = datos["frecuencia_tope"] or "Por mes"
            if promo["frecuencia_tope"].lower() == "sin tope":
                vig_actual = str(promo.get("vigencia_detalle") or "").strip()
                if "sin tope" not in vig_actual.lower():
                    promo["vigencia_detalle"] = (
                        f"{vig_actual} · Sin tope" if vig_actual else "Sin tope"
                    )[:260]
            if "ver tope" in str(promo.get("exclusiones_criticas") or "").lower():
                promo["exclusiones_criticas"] = (
                    "Verificar tarjetas participantes, locales adheridos y vigencia en Banco Patagonia"
                )
            cambio = True

        if cambio:
            enriquecidas += 1
            tiene_fecha = bool(validar_fecha_iso_estricta(promo.get("fecha_fin")))
            tiene_tope = _promo_patagonia_tiene_tope_valido(promo)
            no_vencida = not (hoy_iso and tiene_fecha and str(promo["fecha_fin"]) < hoy_iso)
            if tiene_fecha and tiene_tope and no_vencida:
                promo["estado_auditoria"] = "Verificada"
            elif (tiene_fecha or tiene_tope) and promo.get("estado_auditoria") == "Pendiente_verificacion":
                promo["estado_auditoria"] = "Verificada_parcial"

    return fetches, enriquecidas, errores


def obtener_promos_patagonia_html(
    url: str = PATAGONIA_BENEFICIOS_URL,
    hoy_iso: str = "",
    timeout: float = 12.0,
    enriquecer_fichas: bool = True,
    max_fetches: int = PATAGONIA_FICHA_MAX_FETCHES,
    ficha_timeout: float = PATAGONIA_FICHA_TIMEOUT,
) -> Tuple[List[dict], str]:
    """Descarga y parsea el portal estático ahorrosybeneficios.bancopatagonia.com.ar de forma aislada."""
    try:
        resp = requests.get(url, headers=HEADERS_HTTP, timeout=timeout, allow_redirects=True)
        if getattr(resp, "status_code", None) == 403:
            return [], "Portal Patagonia HTML HTTP 403 (aislado; se continúa con Play Digital)"
        if not resp.ok:
            return [], f"Portal Patagonia HTML HTTP {resp.status_code}"
        promos = _parsear_patagonia_html(resp.text, base_url=url, hoy_iso=hoy_iso)
        if not promos:
            return [], "Portal Patagonia HTML sin promos parseables"
        enr_flag = enriquecer_fichas and os.getenv("ENABLE_PATAGONIA_FICHA_ENRICHMENT", "1").strip().lower() not in {
            "0",
            "false",
            "no",
        }
        if enr_flag and max_fetches > 0:
            fetches, enriquecidas, errores = _enriquecer_promos_patagonia_con_fichas(
                promos,
                hoy_iso=hoy_iso,
                base_url=url,
                max_fetches=max_fetches,
                timeout=ficha_timeout,
            )
            return (
                promos,
                f"Portal Patagonia HTML · {len(promos)} promos "
                f"(fichas={fetches}, enriquecidas={enriquecidas}, err={errores})",
            )
        return promos, f"Portal Patagonia HTML · {len(promos)} promos"
    except Exception as exc:
        return [], f"Portal Patagonia HTML error ({type(exc).__name__})"


def _deduplicar_patagonia_html_vs_playdigital(
    promos_pd: Sequence[dict],
    promos_html: Sequence[dict],
) -> List[dict]:
    """
    Combina promos de Banco Patagonia (Play Digital + HTML) deduplicando coincidencias
    por comercio normalizado + segmento + porcentaje/cuotas sin inflar conteos.
    """
    combinadas: List[dict] = list(promos_pd)
    claves_pd = set()
    for p in promos_pd:
        com_n = normalizar_clave(str(p.get("comercio") or ""))
        seg_n = normalizar_clave(str(p.get("segmento") or "Cartera General"))
        pct = int(round(float(p.get("porcentaje") or 0)))
        cuo = int(p.get("cuotas_sin_interes") or 0)
        claves_pd.add((com_n, seg_n, pct, cuo))
        claves_pd.add((com_n, pct))

    for h in promos_html:
        com_n = normalizar_clave(str(h.get("comercio") or ""))
        seg_n = normalizar_clave(str(h.get("segmento") or "Cartera General"))
        pct = int(round(float(h.get("porcentaje") or 0)))
        cuo = int(h.get("cuotas_sin_interes") or 0)
        if (com_n, seg_n, pct, cuo) in claves_pd or (pct > 0 and (com_n, pct) in claves_pd):
            continue
        combinadas.append(h)

    return deduplicar_candidatas_inteligente(combinadas)


def _filtrar_bancos_ola1(filtro: str = "") -> List[Dict[str, Any]]:
    """Filtra PLAYDIGITAL_BANCOS_OLA1 por entidad, URL o alias 'ola1'."""
    f_norm = normalizar_clave(filtro)
    if not f_norm:
        return list(PLAYDIGITAL_BANCOS_OLA1)
    return [
        cfg
        for cfg in PLAYDIGITAL_BANCOS_OLA1
        if f_norm in normalizar_clave(f"{cfg['entidad']} {cfg['url']} ola1")
    ]


def recolectar_promos_bancos_ola1(
    hoy_iso: str = "",
    filtro_entidad: str = "",
) -> Tuple[List[dict], List[str]]:
    """
    Recolecta promos de bancos Ola 1 (BBVA, ICBC, Patagonia, Hipotecario, Credicoop, Comafi)
    vía Play Digital Slots (y portal HTML dedicado para Banco Patagonia) con aislamiento
    por banco (un fallo/403 jamás corta el pipeline).
    """
    if os.getenv("ENABLE_OLA1_BANCOS", "1").strip().lower() in {"0", "false", "no"}:
        return [], ["Ola 1 Bancos: deshabilitada por ENABLE_OLA1_BANCOS=0"]

    promos_total: List[dict] = []
    logs_ola1: List[str] = []
    bancos_objetivo = _filtrar_bancos_ola1(filtro_entidad)
    for cfg in bancos_objetivo:
        entidad = cfg["entidad"]
        extraidas_pd: List[dict] = []
        try:
            ok, estado, texto = _consultar_playdigital_api(
                bank_uuid=cfg["bank_uuid"],
                entidad=entidad,
                limit=int(cfg.get("limit", 60)),
            )
            if not ok or not texto:
                print(f"[WARN] Ola 1 Bancos · {entidad}: {estado}")
                logs_ola1.append(f"{entidad} (Ola 1): {estado}")
            else:
                extraidas_pd = _parsear_playdigital_directo(
                    entidad=entidad,
                    tipo_entidad=cfg.get("tipo_entidad", "Banco"),
                    url_fuente=cfg["url"],
                    texto_web=texto,
                    hoy_iso=hoy_iso,
                )
                logs_ola1.append(f"{entidad} (Ola 1): {estado} · parseadas={len(extraidas_pd)}")
                print(f"[INFO] Ola 1 Bancos · {entidad}: {len(extraidas_pd)} promos vigentes (Play Digital)")
        except Exception as exc:
            msg = f"error aislado ({type(exc).__name__}: {exc})"
            print(f"[WARN] Ola 1 Bancos · {entidad}: {msg}")
            logs_ola1.append(f"{entidad} (Ola 1): {msg}")

        if normalizar_clave(entidad) == "banco patagonia":
            promos_html: List[dict] = []
            patagonia_html_habilitada = (
                os.getenv("ENABLE_PATAGONIA_HTML", "1").strip().lower() not in {"0", "false", "no"}
            )
            if not patagonia_html_habilitada:
                estado_html = "deshabilitada por ENABLE_PATAGONIA_HTML=0"
                logs_ola1.append(f"Banco Patagonia (HTML): {estado_html}")
                print(f"[INFO] Ola 1 Bancos · Banco Patagonia HTML: {estado_html}")
            else:
                try:
                    promos_html, estado_html = obtener_promos_patagonia_html(
                        url=cfg["url"],
                        hoy_iso=hoy_iso,
                    )
                    logs_ola1.append(f"Banco Patagonia (HTML): {estado_html}")
                    nivel_html = "INFO" if promos_html else "WARN"
                    print(f"[{nivel_html}] Ola 1 Bancos · Banco Patagonia HTML: {estado_html}")
                except Exception as exc:
                    msg_html = f"error aislado HTML ({type(exc).__name__}: {exc})"
                    print(f"[WARN] Ola 1 Bancos · Banco Patagonia HTML: {msg_html}")
                    logs_ola1.append(f"Banco Patagonia (HTML): {msg_html}")
            combinadas_pat = _deduplicar_patagonia_html_vs_playdigital(extraidas_pd, promos_html)
            promos_total.extend(combinadas_pat)
        else:
            promos_total.extend(extraidas_pd)
    return promos_total, logs_ola1


def _evaluar_alertas_ola1(
    promos_ola1: Sequence[dict],
    logs_ola1: Sequence[str],
) -> List[str]:
    """
    Evalúa si Ola 1 requiere alerta en fuentes_protegidas/Telegram:
    - Silencia si Ola 1 está deshabilitada o sin logs (ej. mocks vacíos).
    - Alerta si len(promos_ola1) == 0 (caída total de Ola 1).
    - Alerta si Banco Patagonia queda sin cobertura (Play Digital sin promos y HTML HTTP 403
      con ENABLE_PATAGONIA_HTML=1).
    """
    if os.getenv("ENABLE_OLA1_BANCOS", "1").strip().lower() in {"0", "false", "no"}:
        return []
    if not logs_ola1:
        return []
    if any("deshabilitada por ENABLE_OLA1_BANCOS" in str(line) for line in logs_ola1):
        return []

    alertas: List[str] = []
    if len(promos_ola1) == 0:
        alertas.append("Ola 1 Bancos sin promos (0 recolectadas en todos los bancos)")
        return alertas

    patagonia_html_habilitada = (
        os.getenv("ENABLE_PATAGONIA_HTML", "1").strip().lower() not in {"0", "false", "no"}
    )
    if patagonia_html_habilitada:
        pat_tiene_promos = any(
            normalizar_clave(str(p.get("entidad") or "")) == "banco patagonia"
            for p in promos_ola1
        )
        pat_html_403 = any(
            "Banco Patagonia (HTML):" in str(line) and "403" in str(line)
            for line in logs_ola1
        )
        if not pat_tiene_promos and pat_html_403:
            alertas.append(
                "Banco Patagonia (Ola 1): sin cobertura (Play Digital sin promos y Portal Patagonia HTML HTTP 403)"
            )
    return alertas


_MAPA_RUBROS_PERSONAL_PAY = {
    "supermercado": "Supermercados",
    "supermercados": "Supermercados",
    "combustible": "Combustibles",
    "combustibles": "Combustibles",
    "gastronomia": "Gastronomía",
    "belleza": "Farmacias y Perfumerías",
    "farmacia": "Farmacias y Perfumerías",
    "farmacias": "Farmacias y Perfumerías",
    "salud": "Farmacias y Perfumerías",
    "indumentaria": "Indumentaria y Shoppings",
    "moda": "Indumentaria y Shoppings",
    "deportes": "Deportes y Calzado",
    "entretenimiento": "Cines, Librerías y Ocio",
    "jugueterias": "Jugueterías",
    "hogar": "Hogar y Construcción",
    "tecnologia": "Electro y Tecnología",
    "electro": "Electro y Tecnología",
    "turismo": "Turismo",
    "viajes": "Turismo",
    "mascotas": "Mascotas",
    "educacion": "Educación",
    "transporte": "Transporte y Movilidad",
}

FINTECH_CONECTORES_CONFIG: Tuple[Dict[str, str], ...] = (
    {
        "entidad": "Personal Pay",
        "url": "https://www.personal.com.ar/pay/beneficios",
        "modo": "next_data_personal_pay",
    },
    {
        "entidad": "Mercado Pago",
        "url": "https://www.mercadopago.com.ar/beneficios",
        "modo": "portal_con_fallback_curada",
    },
    {
        "entidad": "Naranja X",
        "url": "https://www.naranjax.com/beneficios",
        "modo": "portal_con_fallback_curada",
    },
    {
        "entidad": "Ualá",
        "url": "https://www.uala.com.ar/promociones",
        "modo": "uala_nextjs_dedicado",
    },
)


def _extraer_tope_texto_generico(texto: str) -> Tuple[int, str]:
    s = " ".join(str(texto or "").split()).strip()
    if not s:
        return 0, "Por mes"
    low = s.lower()
    if any(frase in low for frase in ("sin tope", "sin límite", "sin limite")):
        return 0, "Sin tope"
    m = re.search(r"\$\s*([\d.]+)", s)
    tope = 0
    if m:
        num = m.group(1).replace(".", "")
        if num.isdigit():
            val = int(num)
            if not es_tope_anomalo(val)[0]:
                tope = val
    elif re.fullmatch(r"[\d.]+(?:,\d+)?", s):
        num = s.split(",", 1)[0].replace(".", "")
        if num.isdigit():
            val = int(num)
            if not es_tope_anomalo(val)[0]:
                tope = val
    if "seman" in low:
        freq = "Por semana"
    elif "transacci" in low or "compra" in low:
        freq = "Por transacción"
    elif "dia" in low or "día" in low:
        freq = "Por día"
    else:
        freq = "Por mes"
    return tope, freq


def _consultar_personal_pay_nextdata(
    url: str = "https://www.personal.com.ar/pay/beneficios",
    limit: int = 60,
    hoy_iso: str = "",
    timeout: float = 12.0,
) -> Tuple[List[dict], str]:
    """Extrae beneficios públicos estructurados de Personal Pay desde __NEXT_DATA__."""
    try:
        resp = requests.get(url, headers=HEADERS_HTTP, timeout=timeout, allow_redirects=True)
        if not resp.ok:
            return [], f"HTTP {resp.status_code} en portal público; fallback a promos_curadas.json"
        m = re.search(r'<script[^>]+id="__NEXT_DATA__"[^>]*>(.*?)</script>', resp.text, flags=re.S)
        if not m:
            return [], "sin bloque __NEXT_DATA__ en HTML; fallback a promos_curadas.json"
        nd = json.loads(m.group(1))
        benefits = (
            nd.get("props", {})
            .get("pageProps", {})
            .get("onDemandProps", {})
            .get("initialBenefits", {})
            .get("data", {})
            .get("benefits", [])
        )
        if not isinstance(benefits, list) or not benefits:
            return [], "catálogo initialBenefits vacío; fallback a promos_curadas.json"

        promos: List[dict] = []
        vistos: set = set()
        for b in benefits:
            if not isinstance(b, dict):
                continue
            comercio = limpiar_comercio(str(b.get("title") or "").strip())
            if not comercio:
                continue
            disc_txt = f"{b.get('discounts') or ''} {b.get('benefitValue') or ''}"
            m_pct = re.search(r"(\d{1,2})\s*%", disc_txt)
            if not m_pct:
                continue
            pct = int(m_pct.group(1))
            if pct <= 0 or pct > 80:
                continue

            due_raw = str(b.get("dueDate") or "").strip()
            fecha_fin = (
                validar_fecha_iso_estricta(due_raw[:10])
                if due_raw.endswith("T00:00:00.000Z") or due_raw.endswith("T00:00:00Z")
                else _parsear_fecha_ciudad_art(due_raw)
            )
            if hoy_iso and fecha_fin and fecha_fin < hoy_iso:
                continue

            heading_norm = normalizar_clave(str(b.get("heading") or ""))
            rubro = _MAPA_RUBROS_PERSONAL_PAY.get(heading_norm) or _inferir_rubro_modo(comercio)
            dias_raw = b.get("days") or b.get("subtitle") or ""
            dias_semana = normalizar_dias(dias_raw)
            limit_amount_raw = b.get("limitAmount")
            if isinstance(limit_amount_raw, (int, float)) and not isinstance(limit_amount_raw, bool):
                limit_amount_txt = f"${int(round(limit_amount_raw))}" if limit_amount_raw > 0 else ""
            else:
                la_str = " ".join(str(limit_amount_raw or "").split()).strip()
                if re.fullmatch(r"[\d.]+(?:,\d+)?", la_str):
                    num_la = la_str.split(",", 1)[0].replace(".", "")
                    limit_amount_txt = f"${num_la}" if num_la.isdigit() and int(num_la) > 0 else ""
                else:
                    limit_amount_txt = la_str

            tope, freq = _extraer_tope_texto_generico(
                f"{limit_amount_txt} {b.get('limitAmountSubtitle') or ''} {b.get('legal') or ''}"
            )
            niveles = [
                str(lv.get("name") or "").strip()
                for lv in (b.get("levels") or [])
                if isinstance(lv, dict) and lv.get("name")
            ]
            segmento = " / ".join(niveles[:2]) if niveles else "Cartera General"
            if normalizar_clave(segmento).startswith("todos"):
                segmento = "Cartera General"
            medios = [
                str(pm_it.get("name") or "").strip()
                for pm_it in (b.get("paymentMethods") or [])
                if isinstance(pm_it, dict) and pm_it.get("name")
            ]
            medio_pago = " / ".join(medios[:2]) if medios else "Tarjeta Visa Personal Pay / QR"
            legal_limpio = _limpiar_html_legales(b.get("legal"), max_chars=1200)
            desc = " ".join(str(b.get("description") or b.get("benefitValue") or "").split()).strip()
            if freq == "Sin tope" and "sin tope" not in desc.lower():
                desc = f"{desc} · Sin tope" if desc else "Sin tope"

            if freq == "Sin tope" or tope > 0:
                estado_auditoria = "Verificada" if fecha_fin else "Verificada_parcial"
            else:
                estado_auditoria = "Verificada_parcial" if fecha_fin else "Pendiente_verificacion"

            bid = b.get("id")
            clave_ext = f"personalpay:{bid}" if bid is not None else ""
            dedup = (comercio.lower(), pct, tope, dias_semana)
            if dedup in vistos:
                continue
            vistos.add(dedup)

            promos.append({
                "clave_externa": clave_ext,
                "entidad": "Personal Pay",
                "tipo_entidad": "Billetera",
                "segmento": segmento,
                "rubro": rubro,
                "comercio": comercio,
                "dias_semana": dias_semana,
                "porcentaje": pct,
                "tope_reintegro": tope,
                "frecuencia_tope": freq,
                "medio_pago": medio_pago,
                "cuotas_sin_interes": 0,
                "vigencia_detalle": normalizar_vigencia_detalle(desc[:240], fecha_fin),
                "fuente": "Portal Personal Pay",
                "fecha_fin": fecha_fin,
                "url_fuente": url,
                "exclusiones_criticas": (
                    legal_limpio[:280]
                    if legal_limpio
                    else "Verificar niveles, topes y vigencia en Personal Pay"
                ),
                "legales": legal_limpio,
                "estado_auditoria": estado_auditoria,
                "solo_actualizar_si_no_es_modo": False,
            })
            if len(promos) >= limit:
                break

        if not promos:
            return [], "sin beneficios vigentes parseables en __NEXT_DATA__; fallback a promos_curadas.json"
        return promos, f"OK (__NEXT_DATA__ · {len(promos)} promos vigentes)"
    except Exception as exc:
        return [], f"error aislado ({type(exc).__name__}); fallback a promos_curadas.json"


def _consultar_portal_fintech_con_fallback(
    entidad: str,
    url: str,
    timeout: float = 10.0,
) -> Tuple[List[dict], str]:
    """
    Sondeo seguro (sin bypass antibot/captcha/login) para fintechs con promos
    predominantemente in-app o protegidas; documenta motivo exacto para fallback curado.
    """
    try:
        resp = requests.get(url, headers=HEADERS_HTTP, timeout=timeout, allow_redirects=True)
        if resp.status_code in (403, 429):
            return [], f"HTTP {resp.status_code} (WAF/antibot); fallback a promos_curadas.json"
        if not resp.ok:
            return [], f"HTTP {resp.status_code} en portal público; fallback a promos_curadas.json"
        txt_low = resp.text.lower()
        if any(k in txt_low for k in ("captcha", "cf-browser-verification", "just a moment", "incapsula")):
            return [], "bloqueo antibot/captcha detectado; fallback a promos_curadas.json"
        return (
            [],
            "portal público sin catálogo JSON estático (promos in-app/client-side); fallback a promos_curadas.json",
        )
    except requests.Timeout:
        return [], f"timeout ({timeout:.0f}s); fallback a promos_curadas.json"
    except Exception as exc:
        return [], f"error de conexión ({type(exc).__name__}); fallback a promos_curadas.json"


def recolectar_promos_fintech(
    promos_curadas: Sequence[dict] = (),
    hoy_iso: str = "",
    mediodia: bool = False,
) -> Tuple[List[dict], List[str]]:
    """
    Recolecta promos de fintechs/billeteras (Personal Pay, Mercado Pago, Naranja X, Ualá)
    con aislamiento total y trazabilidad explícita de automáticas vs. curadas vigentes.
    """
    if os.getenv("ENABLE_FINTECH_CONECTORES", "1").strip().lower() in {"0", "false", "no"}:
        return [], ["Fintechs: deshabilitadas por ENABLE_FINTECH_CONECTORES=0"]

    curadas_vigentes_por_entidad: Dict[str, int] = {}
    for p in promos_curadas:
        ent_n = normalizar_clave(str(p.get("entidad") or ""))
        ff = validar_fecha_iso_estricta(p.get("fecha_fin"))
        if ent_n and ff and (not hoy_iso or ff >= hoy_iso):
            curadas_vigentes_por_entidad[ent_n] = curadas_vigentes_por_entidad.get(ent_n, 0) + 1

    promos_total: List[dict] = []
    logs_fintech: List[str] = []

    for cfg in FINTECH_CONECTORES_CONFIG:
        entidad = cfg["entidad"]
        ent_n = normalizar_clave(entidad)
        if mediodia and ent_n not in ENTIDADES_MEDIODIA:
            continue
        curadas_cnt = curadas_vigentes_por_entidad.get(ent_n, 0)
        try:
            if cfg["modo"] == "next_data_personal_pay":
                auto_promos, motivo = _consultar_personal_pay_nextdata(
                    url=cfg["url"],
                    hoy_iso=hoy_iso,
                )
            elif cfg["modo"] == "uala_nextjs_dedicado":
                resumen = (
                    f"{entidad} (Fintech): delegada al conector dedicado Ualá Next.js "
                    f"(sin doble fetch)"
                )
                logs_fintech.append(resumen)
                print(f"[INFO] {resumen}")
                continue
            else:
                auto_promos, motivo = _consultar_portal_fintech_con_fallback(
                    entidad=entidad,
                    url=cfg["url"],
                )
            promos_total.extend(auto_promos)
            resumen = (
                f"{entidad} (Fintech): automaticas={len(auto_promos)} | "
                f"curadas={curadas_cnt} | {motivo}"
            )
            logs_fintech.append(resumen)
            nivel = "INFO" if (auto_promos or curadas_cnt > 0) else "WARN"
            print(f"[{nivel}] {resumen}")
        except Exception as exc:
            resumen = (
                f"{entidad} (Fintech): automaticas=0 | curadas={curadas_cnt} | "
                f"error aislado ({type(exc).__name__}: {exc})"
            )
            logs_fintech.append(resumen)
            print(f"[WARN] {resumen}")

    return promos_total, logs_fintech


_DIAS_MODO_EN_ORDER: Tuple[Tuple[str, str], ...] = (
    ("monday", "Lunes"),
    ("tuesday", "Martes"),
    ("wednesday", "Miércoles"),
    ("thursday", "Jueves"),
    ("friday", "Viernes"),
    ("saturday", "Sábado"),
    ("sunday", "Domingo"),
)

_BANCOS_COBERTURA_DIRECTA_MODO = {
    "banco macro",
    "banco galicia",
    "banco santander",
    "bbva",
    "banco nacion",
    "banco ciudad",
    "banco patagonia",
    "banco supervielle",
    "icbc",
    "banco hipotecario",
    "banco credicoop",
    "banco comafi",
}

_PATRONES_BANCO_MODO_META: Tuple[Tuple[re.Pattern, str], ...] = (
    (re.compile(r"(?:^|[^a-z0-9])(macroselecta\d*|macrobusiness\d*|macropreferencial\d*|macroplatinum\d*|macro|selecta\d*)(?:$|[^a-z0-9])", re.I), "Banco Macro"),
    (re.compile(r"(?:^|[^a-z0-9])(tdbna|bna|banconacion|banco[-_\s]?nacion|semananacion)(?:$|[^a-z0-9])", re.I), "Banco Nación"),
    (re.compile(r"(?:^|[^a-z0-9])(galicia|eminent)(?:$|[^a-z0-9])", re.I), "Banco Galicia"),
    (re.compile(r"(?:^|[^a-z0-9])(santander)(?:$|[^a-z0-9])", re.I), "Banco Santander"),
    (re.compile(r"(?:^|[^a-z0-9])(bbva)(?:$|[^a-z0-9])", re.I), "BBVA"),
    (re.compile(r"(?:^|[^a-z0-9])(icbc|yoy)(?:$|[^a-z0-9])", re.I), "ICBC"),
    (re.compile(r"(?:^|[^a-z0-9])(bancociudad|banco[-_\s]?ciudad|buepp|ciudad)(?:$|[^a-z0-9])", re.I), "Banco Ciudad"),
    (re.compile(r"(?:^|[^a-z0-9])(supervielle|identite)(?:$|[^a-z0-9])", re.I), "Banco Supervielle"),
    (re.compile(r"(?:^|[^a-z0-9])(comafi)(?:$|[^a-z0-9])", re.I), "Banco Comafi"),
    (re.compile(r"(?:^|[^a-z0-9])(credicoop|cabal)(?:$|[^a-z0-9])", re.I), "Banco Credicoop"),
    (re.compile(r"(?:^|[^a-z0-9])(hipotecario)(?:$|[^a-z0-9])", re.I), "Banco Hipotecario"),
    (re.compile(r"(?:^|[^a-z0-9])(bancopatagonia|banco[-_\s]?patagonia)(?:$|[^a-z0-9])", re.I), "Banco Patagonia"),
    (re.compile(r"(?:^|[^a-z0-9])(bancoprovincia|banco[-_\s]?provincia|bapro|cuentadni)(?:$|[^a-z0-9])", re.I), "Banco Provincia"),
    (re.compile(r"(?:^|[^a-z0-9])(corrientes)(?:$|[^a-z0-9])", re.I), "Banco de Corrientes"),
    (re.compile(r"(?:^|[^a-z0-9])(bancor)(?:$|[^a-z0-9])", re.I), "Bancor"),
    (re.compile(r"(?:^|[^a-z0-9])(gp)(?:$|[^a-z0-9])", re.I), "Grupo Petersen"),
)


def _decodificar_dias_modo_en(days_raw: Any) -> str:
    """Convierte schedule.days_of_week de API MODO (inglés) a días normalizados en español."""
    if not days_raw:
        return ""
    if isinstance(days_raw, str):
        tokens = {t.strip().lower() for t in re.split(r"[,;/|\s]+", days_raw) if t.strip()}
    elif isinstance(days_raw, (list, tuple, set)):
        tokens = {str(t or "").strip().lower() for t in days_raw if str(t or "").strip()}
    else:
        return ""
    presentes = [es for en, es in _DIAS_MODO_EN_ORDER if en in tokens]
    if not presentes:
        return ""
    if len(presentes) == 7:
        return "Todos los días"
    return ", ".join(presentes)


def _detectar_banco_desde_modo_metadata(
    slug: str = "",
    short_desc: str = "",
    ben_name: str = "",
) -> str:
    """
    Detecta si un slot de API MODO pertenece a un banco específico a partir de
    publication.slug, publication.short_description y benefit.name.
    Devuelve '' si es una campaña genuinamente multi-banco de MODO.
    """
    fuentes = (
        normalizar_clave(slug),
        normalizar_clave(short_desc),
        normalizar_clave(ben_name),
    )
    for texto in fuentes:
        if not texto:
            continue
        for patron, banco in _PATRONES_BANCO_MODO_META:
            # Evitar falsos positivos de 'ciudad' en nombres genéricos que no vienen en slug/desc
            if banco == "Banco Ciudad" and texto == fuentes[2] and "ciudad" not in fuentes[0] and "ciudad" not in fuentes[1]:
                if "banco ciudad" not in texto and not texto.endswith(" ciudad"):
                    continue
            # Evitar falso positivo de 'gp' fuera de short_description tipo '2609-GP-...'
            if banco == "Grupo Petersen" and texto != fuentes[1]:
                continue
            if patron.search(texto):
                return banco
    return ""


def _sanear_campo_pipe_modo(valor: Any) -> str:
    return " ".join(str(valor or "").replace("|", " - ").split()).strip()


def _consultar_modo_api(
    limit_total: int = 1200,
    page_limit: int = 100,
    max_pages: int = 4,
) -> Tuple[bool, str, str]:
    api_url = "https://www.modo.com.ar/promos/api/rewards/v2/slots"
    headers = {
        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36",
        "Accept": "application/json",
    }
    try:
        lineas: List[str] = []
        vistos: set = set()
        paginas_leidas = 0
        limite_pags = max(1, int(max_pages or 1))
        lim_pag = max(1, min(int(page_limit or 100), 100))

        for page in range(1, limite_pags + 1):
            r = requests.get(
                api_url,
                params={
                    "ids": "web-modo-hub-carrousel_principal,web-modo-hub-supermercados,web-modo-hub-exclusivas-online,web-modo-hub-destacadas,web-modo-hub-promos-financiacion,web-modo-hub-mas-promos",
                    "limit": lim_pag,
                    "page": page,
                    "source": "web_modo",
                    "origin": "WEB_MODO",
                    "slot_info": "true",
                },
                headers=headers,
                timeout=20,
            )
            if not r.ok:
                if page == 1:
                    return False, f"API MODO HTTP {r.status_code}", ""
                break

            paginas_leidas = page
            slots = (r.json() or {}).get("slots") or []
            if not slots:
                break

            nuevos_en_pagina = 0
            hay_mas_en_algun_slot = False
            for slot in slots:
                slot_cards = slot.get("cards") or []
                pag_slot = slot.get("pagination") or {}
                if isinstance(pag_slot.get("total_pages"), int) and pag_slot["total_pages"] > page:
                    hay_mas_en_algun_slot = True
                elif not pag_slot and len(slot_cards) >= lim_pag:
                    hay_mas_en_algun_slot = True

                for item in slot_cards:
                    cid = str(item.get("card_id") or "").strip()
                    if cid and cid in vistos:
                        continue
                    if cid:
                        vistos.add(cid)
                    card = item.get("card") or {}
                    ben = item.get("benefit") or {}
                    pub = ben.get("publication") or {}
                    cond = ben.get("conditions") or {}
                    sched = cond.get("schedule") or {}

                    comercio = _sanear_campo_pipe_modo(card.get("validity_place") or ben.get("name") or "")
                    beneficio = _sanear_campo_pipe_modo(card.get("benefit") or "")
                    if not comercio or not beneficio:
                        continue

                    slug = _sanear_campo_pipe_modo(pub.get("slug") or "")
                    short_desc = _sanear_campo_pipe_modo(pub.get("short_description") or "")
                    ben_name = _sanear_campo_pipe_modo(ben.get("name") or "")

                    # Descartar en origen slots de bancos cubiertos por API directa o con escala Nivel 1..5
                    banco_slot = _detectar_banco_desde_modo_metadata(
                        slug=slug,
                        short_desc=short_desc,
                        ben_name=ben_name,
                    )
                    if banco_slot and normalizar_clave(banco_slot) in _BANCOS_COBERTURA_DIRECTA_MODO:
                        continue
                    if not banco_slot and _RE_NIVEL_SEGMENTO.search(f"{beneficio} {ben_name} {short_desc}"):
                        continue

                    partes_meta: List[str] = []
                    if cid:
                        partes_meta.append(f"card_id:{_sanear_campo_pipe_modo(cid)}")
                    if slug:
                        partes_meta.append(f"slug:{slug}")
                    if short_desc:
                        partes_meta.append(f"desc:{short_desc}")
                    if ben_name:
                        partes_meta.append(f"name:{ben_name}")
                    dias_es = _decodificar_dias_modo_en(sched.get("days_of_week"))
                    if dias_es:
                        partes_meta.append(f"dias:{dias_es}")
                    stop_raw = str(sched.get("stop_date") or "").strip()
                    fecha_fin = validar_fecha_iso_estricta(stop_raw[:10]) if len(stop_raw) >= 10 else ""
                    if fecha_fin:
                        partes_meta.append(f"hasta {fecha_fin}")

                    sufijo_meta = f" | {' | '.join(partes_meta)}" if partes_meta else ""
                    lineas.append(f"- {comercio}: {beneficio}{sufijo_meta}")
                    nuevos_en_pagina += 1
                    if len(lineas) >= limit_total:
                        break
                if len(lineas) >= limit_total:
                    break

            if len(lineas) >= limit_total or nuevos_en_pagina == 0 or not hay_mas_en_algun_slot:
                break

        texto = "\n".join(lineas)
        _registrar_metrica_api(
            fuente="API MODO",
            entidad="MODO",
            limit_usado=limit_total,
            recibidas=len(lineas),
            paginas_leidas=paginas_leidas,
            truncada=False,
            detalle=f"pags={paginas_leidas}",
        )
        return bool(texto), f"API MODO · {len(lineas)} promos", texto
    except Exception as exc:
        return False, f"API MODO error ({type(exc).__name__})", ""


_LOCALIDADES_COSTA_BNA = (
    ("mar del plata", "Mar del Plata"),
    ("mardelplata", "Mar del Plata"),
    ("miramar", "Miramar"),
    ("pinamar", "Pinamar"),
    ("carilo", "Cariló"),
    ("villa gesell", "Villa Gesell"),
    ("mar de ajo", "Mar de Ajó"),
    ("san bernardo", "San Bernardo"),
    ("santa teresita", "Santa Teresita"),
    ("san clemente", "San Clemente"),
    ("necochea", "Necochea"),
    ("monte hermoso", "Monte Hermoso"),
    ("partido de la costa", "Partido de la Costa"),
)

def _detectar_zona_costa_bna(titulo: str, slug: str, descripcion: str = "") -> str:
    texto = normalizar_clave(f"{titulo} {slug} {descripcion}")
    if not texto:
        return ""
    for kw, label in _LOCALIDADES_COSTA_BNA:
        if kw in texto:
            return f"Costa Atlántica · {label}"
    if "costa atlantica" in texto:
        return "Costa Atlántica"
    return ""

def _construir_nombre_bna(titulo: str, slug: str, url_slug: str) -> str:
    tit = " ".join(str(titulo or "").split()).strip()
    sl = " ".join(str(slug or "").replace("-", " ").split()).strip()
    u_sl = " ".join(str(url_slug or "").replace("-", " ").split()).strip()
    tit_norm = normalizar_clave(tit)
    if not tit or tit_norm in {"todos los dias", "lunes a domingos"}:
        return sl or u_sl
    if re.search(r"\s-\s*[A-Z]{2}$", tit) and u_sl and normalizar_clave(u_sl) not in tit_norm:
        ciudad = re.sub(r"\s*-\s*[A-Z]{2}$", "", tit).strip()
        evento = u_sl.title() if u_sl.islower() else u_sl
        return f"{evento} ({ciudad})"
    return tit

def _consultar_bna_api(limit_total: int = 25) -> Tuple[bool, str, str]:
    api_url = "https://backend.activx.production.digiventures.la/api/promotions/"
    headers = {
        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36",
        "Accept": "application/json",
    }
    dias_map = {"MO": "Lunes", "TU": "Martes", "WE": "Miércoles", "TH": "Jueves", "FR": "Viernes", "SA": "Sábado", "SU": "Domingo"}
    try:
        r = requests.get(
            api_url,
            params={"bank": "bna-semananacion", "checkValidity": "true", "limit": max(300, int(limit_total or 300))},
            headers=headers,
            timeout=30,
        )
        if not r.ok:
            return False, f"API BNA HTTP {r.status_code}", ""
        items = r.json() if isinstance(r.json(), list) else []
        lineas = []
        vigentes_encontradas = 0
        for it in items:
            inc = it.get("incentive") or {}
            disc = inc.get("discount") or {}
            if it.get("disabled") is True:
                continue
            ctas = it.get("ctas") or []
            if any("agotad" in str(c.get("label") or "").lower() for c in ctas if isinstance(c, dict)):
                continue
            hasta = (it.get("endDate") or "")[:10]
            hoy_iso_bna = datetime.now(TZ_AR).strftime("%Y-%m-%d")
            if validar_fecha_iso_estricta(hasta) and hasta < hoy_iso_bna:
                continue
            pct = disc.get("value") or 0
            inst_vals = [
                int(v)
                for v in ((inc.get("installment") or {}).get("value") or [])
                if isinstance(v, (int, float)) and v > 0
            ]
            cuotas = max(inst_vals) if inst_vals else 0
            if (not pct or pct <= 0) and cuotas <= 0:
                continue
            vigentes_encontradas += 1
            if len(lineas) >= limit_total:
                continue
            titulo = (it.get("promotionTitle") or "").strip()
            slug = (it.get("name") or "").replace("-", " ").strip()
            cats = ", ".join(c.get("label", "") for c in (it.get("categories") or []) if c.get("label"))
            tope = disc.get("cashbackLimit")
            tope_txt = f" | Tope ${tope}" if tope else ""
            raw_days = it.get("activeDays") or []
            dias = "Todos los días" if len(raw_days) == 7 else ", ".join(dias_map.get(d, d) for d in raw_days)
            hasta = (it.get("endDate") or "")[:10]
            nombre = titulo or slug
            zona_bna = _detectar_zona_costa_bna(titulo, slug, str(it.get("description") or ""))
            zona_txt = f" | zona:{zona_bna}" if zona_bna else ""
            nombre = _construir_nombre_bna(titulo, slug, str(it.get("url") or "").strip())
            if pct > 0 and cuotas > 0:
                ben_txt = f"{pct}% de descuento y hasta {cuotas} cuotas sin interés"
            elif pct > 0:
                ben_txt = f"{pct}% de descuento"
            else:
                ben_txt = f"Hasta {cuotas} cuotas sin interés"
            lineas.append(f"- {nombre} [{cats}]: {ben_txt}{tope_txt} | {dias} | hasta {hasta}{zona_txt} | Banco Nación")
        texto = "\n".join(lineas)
        _registrar_metrica_api(
            fuente="API BNA",
            entidad="Banco Nación",
            limit_usado=limit_total,
            recibidas=len(lineas),
            total_reportado=vigentes_encontradas,
            paginas_leidas=1,
            truncada=vigentes_encontradas > len(lineas),
            detalle=f"raw={len(items)},vigentes={vigentes_encontradas}",
        )
        return bool(texto), f"API BNA · {len(lineas)} promos", texto
    except Exception as exc:
        return False, f"API BNA error ({type(exc).__name__})", ""


def _consultar_galicia_api(
    url: str,
    max_pages: int = 15,
    page_size: int = 25,
    max_chars: int = 160000,
) -> Tuple[bool, str, str]:
    api_url = "https://loyalty.bff.bancogalicia.com.ar/api/portal/personalizacion/v1/promociones/catalogo"
    headers = {
        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36",
        "Origin": "https://beneficios.galicia.ar",
        "Referer": "https://beneficios.galicia.ar/",
        "Accept": "application/json",
        "Accept-Language": "es-AR,es;q=0.9",
    }
    try:
        lineas: List[str] = []
        vistos: set[tuple[str, str, str]] = set()
        for page in range(1, max(1, int(max_pages)) + 1):
            r = None
            max_intentos = 3 if page == 1 else 2
            for intento in range(max_intentos):
                r = requests.get(
                    api_url,
                    params={"criterioDeOrden": "Ahorro", "page": page, "pageSize": page_size},
                    headers=headers,
                    timeout=20,
                )
                if r.ok or r.status_code not in (403, 429) or intento == max_intentos - 1:
                    break
                time.sleep(1.5 * (intento + 1))
            if r is None or not r.ok:
                if page == 1:
                    code = r.status_code if r is not None else "sin_respuesta"
                    return False, f"API Galicia HTTP {code}", ""
                break
            items = r.json().get("data", {}).get("list", [])
            if not items:
                break
            for x in items:
                titulo = (x.get("titulo") or "").strip()
                promo = (x.get("promocion") or "").strip()
                if not titulo or not promo:
                    continue
                dias = (x.get("leyendaDiasAplicacion") or "").strip()
                clave = (titulo.lower(), promo.lower(), dias.lower())
                if clave in vistos:
                    continue
                vistos.add(clave)
                rubro = (x.get("subtitulo") or "").strip()
                hasta = (x.get("fechaHasta") or "")[:10]
                extra = " · Eminent" if x.get("eminent") else ""
                promo_id_raw = x.get("id")
                promo_id = (
                    str(promo_id_raw).strip()
                    if (
                        promo_id_raw is not None
                        and not isinstance(promo_id_raw, bool)
                        and str(promo_id_raw).strip().isdigit()
                    )
                    else ""
                )
                id_txt = f" | id:{promo_id}" if promo_id else ""
                lineas.append(f"- {titulo} ({rubro}): {promo}{extra} | {dias} | hasta {hasta}{id_txt}")
            if len(items) < page_size:
                break

        lineas_finales: List[str] = []
        total_chars = 0
        for ln in lineas:
            extra_len = len(ln) + (1 if lineas_finales else 0)
            if max_chars > 0 and total_chars + extra_len > max_chars:
                break
            lineas_finales.append(ln)
            total_chars += extra_len
        texto = "\n".join(lineas_finales)
        _registrar_metrica_api(
            fuente="API Galicia",
            entidad="Banco Galicia",
            limit_usado=max_pages * page_size,
            recibidas=len(lineas_finales),
            total_reportado=len(lineas),
            paginas_leidas=page,
            # Galicia expone >2.400 promos y consultamos intencionalmente el top orden 'Ahorro' (15 págs);
            # solo marcar truncamiento si max_chars recortó promos ya descargadas.
            truncada=len(lineas_finales) < len(lineas),
            detalle=f"top_ahorro_pags={page}/{max_pages}",
        )
        return bool(texto), f"API Galicia · {len(lineas_finales)} promos", texto
    except Exception as exc:
        return False, f"API Galicia error ({type(exc).__name__})", ""


def _limpiar_html_legales(raw_html: Any, max_chars: int = 1500) -> str:
    """Elimina tags/estilos HTML y decodifica entidades para dejar texto plano compacto."""
    s = str(raw_html or "")
    if not s.strip():
        return ""
    s = re.sub(r"<(style|script|noscript)[^>]*>.*?</\1>", " ", s, flags=re.S | re.I)
    s = re.sub(r"<[^>]+>", " ", s)
    s = html.unescape(s)
    s = " ".join(s.split()).strip()
    return s[:max_chars] if max_chars > 0 else s


def _consultar_ciudad_api(limit_total: int = 80) -> Tuple[bool, str, str]:
    """Consulta la API REST pública de Banco Ciudad (inicialización, búsqueda balanceada y detalle)."""
    base_url = "https://www.bancociudad.com.ar/beneficios_rest/beneficios"
    session = requests.Session()
    session.headers.update({
        "User-Agent": HEADERS_HTTP["User-Agent"],
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "es-AR,es;q=0.9",
        "Content-Type": "application/json",
        "Origin": "https://www.bancociudad.com.ar",
        "Referer": "https://www.bancociudad.com.ar/beneficios/",
    })

    try:
        try:
            session.get(
                "https://www.bancociudad.com.ar/beneficios/",
                headers={"Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"},
                timeout=12,
            )
        except requests.RequestException:
            pass

        r_init = None
        for intento in range(3):
            r_init = session.post(f"{base_url}/inicializacion", json={"data": {}, "header": {}}, timeout=15)
            if r_init.ok or r_init.status_code not in (403, 429) or intento == 2:
                break
            time.sleep(1.5 * (intento + 1))
        if r_init is None or not r_init.ok:
            code = r_init.status_code if r_init is not None else "sin_respuesta"
            return False, f"API Banco Ciudad inicializacion HTTP {code}", ""
        ret_init = (r_init.json() or {}).get("retorno")
        if not isinstance(ret_init, dict):
            return False, "API Banco Ciudad inicializacion inválida", ""

        rpc = ret_init.get("rubros_por_cliente") or []
        persona_rubros = []
        if isinstance(rpc, list):
            for entry in rpc:
                if isinstance(entry, dict) and str(entry.get("tipo_cliente") or "").upper() == "PERSONA":
                    persona_rubros = entry.get("rubros") or []
                    break
        elif isinstance(rpc, dict):
            persona_rubros = rpc.get("PERSONA") or rpc.get("persona") or []

        mapa_rubros: Dict[int, str] = {}
        for rub in persona_rubros:
            if isinstance(rub, dict) and rub.get("id") is not None:
                try:
                    mapa_rubros[int(rub["id"])] = str(rub.get("nombre") or "").strip()
                except (TypeError, ValueError):
                    continue

        ids_sin_vecinos = [rid for rid in mapa_rubros if rid != 1170]
        if not ids_sin_vecinos:
            return False, "API Banco Ciudad sin rubros PERSONA", ""

        r_busq = session.post(
            f"{base_url}/busqueda",
            json={
                "data": {
                    "rubros": ids_sin_vecinos,
                    "tamano_pagina": 300,
                    "numero_pagina": 1,
                    "destacado": False,
                    "ordenamiento": "popularidad",
                    "tipo_cliente": "persona",
                    "medios_de_pago": [0],
                    "categoria_shoppings": False,
                    "comercio": "",
                    "dias": "",
                    "distancia": 0,
                    "limite_descuento": 0,
                    "latitud": None,
                    "longitud": None,
                },
                "header": {},
            },
            timeout=15,
        )
        if not r_busq.ok:
            return False, f"API Banco Ciudad busqueda HTTP {r_busq.status_code}", ""
        ret_busq = (r_busq.json() or {}).get("retorno")
        bens = (ret_busq.get("beneficios") or []) if isinstance(ret_busq, dict) else []
        if not isinstance(bens, list) or not bens:
            return False, "API Banco Ciudad busqueda sin beneficios", ""

        filtrados: List[dict] = []
        ids_vistos = set()
        for b in bens:
            if not isinstance(b, dict):
                continue
            bid = b.get("id")
            if bid in ids_vistos:
                continue
            desc = float(b.get("descuento") or 0)
            cuotas = int(b.get("cuotas") or 0)
            dos_por_uno = str(b.get("promoDosPorUno") or "").strip().upper() == "S"
            if desc <= 0 and cuotas <= 0 and not dos_por_uno:
                continue
            ids_vistos.add(bid)
            filtrados.append(b)

        if not filtrados:
            return False, "API Banco Ciudad sin beneficios con descuento/cuotas", ""

        topes_rubro = {14: 8, 1171: 18}
        rubros_prioritarios = [10, 12, 1193, 1157, 1189, 40, 1196, 1188, 1180, 7, 1166, 1168, 6, 2, 4, 11, 1156, 1197, 1]
        por_rubro: Dict[int, List[dict]] = {}
        for b in filtrados:
            rid = int(b.get("rubroId") or 0)
            por_rubro.setdefault(rid, []).append(b)
        for lista in por_rubro.values():
            lista.sort(key=lambda x: int(x.get("visitas") or 0), reverse=True)

        orden_rubros = [rid for rid in rubros_prioritarios if rid in por_rubro]
        orden_rubros.extend(
            rid
            for rid in sorted(
                por_rubro.keys(),
                key=lambda r: int(por_rubro[r][0].get("visitas") or 0),
                reverse=True,
            )
            if rid not in orden_rubros
        )

        seleccionadas: List[dict] = []
        sel_ids = set()
        conteo_rubro: Dict[int, int] = {}

        # Ronda 1: asegurar representación de los top de cada rubro con beneficios
        for rid in orden_rubros:
            if len(seleccionadas) >= limit_total:
                break
            cupo_ronda = min(3, topes_rubro.get(rid, 3))
            for item in por_rubro[rid][:cupo_ronda]:
                if len(seleccionadas) >= limit_total:
                    break
                if conteo_rubro.get(rid, 0) >= topes_rubro.get(rid, limit_total):
                    break
                if item.get("id") in sel_ids:
                    continue
                sel_ids.add(item.get("id"))
                seleccionadas.append(item)
                conteo_rubro[rid] = conteo_rubro.get(rid, 0) + 1

        # Ronda 2: completar hasta limit_total por visitas desc respetando topes por rubro
        restantes = sorted(
            (b for b in filtrados if b.get("id") not in sel_ids),
            key=lambda x: int(x.get("visitas") or 0),
            reverse=True,
        )
        for item in restantes:
            if len(seleccionadas) >= limit_total:
                break
            rid = int(item.get("rubroId") or 0)
            if conteo_rubro.get(rid, 0) >= topes_rubro.get(rid, limit_total):
                continue
            sel_ids.add(item.get("id"))
            seleccionadas.append(item)
            conteo_rubro[rid] = conteo_rubro.get(rid, 0) + 1

        det_ok = 0
        payload_items: List[dict] = []
        for item in seleccionadas:
            bid = item.get("id")
            rid = int(item.get("rubroId") or 0)
            registro = {
                "id": bid,
                "rubroId": rid,
                "nombreRubro": mapa_rubros.get(rid, ""),
                "comercio_nombre": item.get("comercio_nombre") or "",
                "descuento": item.get("descuento"),
                "cuotas": item.get("cuotas"),
                "sin_tope": bool(item.get("sin_tope")),
                "promoDosPorUno": item.get("promoDosPorUno"),
                "dias": item.get("dias") or "",
                "medios_pago": [
                    str(mp.get("nombre") or "").strip()
                    for mp in (item.get("medios_pago") or [])
                    if isinstance(mp, dict) and mp.get("nombre")
                ],
                "resumen": str(item.get("resumen") or "").strip(),
                "visitas": int(item.get("visitas") or 0),
                "fechaDesde": "",
                "fechaHasta": "",
                "legales": "",
            }

            det_ben = None
            if bid is not None:
                for intento in range(2):
                    try:
                        r_det = session.post(
                            f"{base_url}/{bid}",
                            json={"data": {"latitud": None, "longitud": None}, "header": {}},
                            timeout=15,
                        )
                        if r_det.ok:
                            ret_det = (r_det.json() or {}).get("retorno") or {}
                            if isinstance(ret_det, dict) and isinstance(ret_det.get("beneficio"), dict):
                                det_ben = ret_det["beneficio"]
                                break
                    except Exception:
                        if intento == 0:
                            time.sleep(0.25)

            if det_ben:
                det_ok += 1
                registro["fechaDesde"] = str(det_ben.get("fechaDesde") or "").strip()
                registro["fechaHasta"] = str(det_ben.get("fechaHasta") or "").strip()
                if det_ben.get("nombreRubro"):
                    registro["nombreRubro"] = str(det_ben.get("nombreRubro") or "").strip()
                if det_ben.get("descuento") is not None:
                    registro["descuento"] = det_ben.get("descuento")
                if det_ben.get("cuotas") is not None:
                    registro["cuotas"] = det_ben.get("cuotas")
                if det_ben.get("sin_tope") is not None:
                    registro["sin_tope"] = bool(det_ben.get("sin_tope"))
                if det_ben.get("dias"):
                    registro["dias"] = str(det_ben.get("dias") or "").strip()
                if isinstance(det_ben.get("medios_pago"), list) and det_ben.get("medios_pago"):
                    registro["medios_pago"] = [
                        str(mp.get("nombre") or "").strip()
                        for mp in det_ben["medios_pago"]
                        if isinstance(mp, dict) and mp.get("nombre")
                    ]
                if det_ben.get("resumen"):
                    registro["resumen"] = str(det_ben.get("resumen") or "").strip()
                registro["legales"] = _limpiar_html_legales(det_ben.get("legales"), max_chars=1500)

            payload_items.append(registro)

        payload = {"beneficios": payload_items}
        return (
            True,
            f"API Banco Ciudad · {len(seleccionadas)}/{len(bens)} promos (det={det_ok})",
            json.dumps(payload, ensure_ascii=False),
        )
    except Exception as exc:
        return False, f"API Banco Ciudad error ({type(exc).__name__})", ""


_MAPA_RUBROS_SUPERVIELLE = {
    "supermercados": "Supermercados",
    "belleza": "Farmacias y Perfumerías",
    "farmacias": "Farmacias y Perfumerías",
    "bodegas": "Gastronomía",
    "gastronomia": "Gastronomía",
    "combustibles": "Combustibles",
    "combustible": "Combustibles",
    "turismo": "Turismo",
    "mascotas": "Mascotas",
    "educacion": "Educación",
    "transporte": "Transporte y Movilidad",
}

_DIAS_ORDEN_SUPERVIELLE = [
    ("lunes", "Lunes"),
    ("martes", "Martes"),
    ("miercoles", "Miércoles"),
    ("jueves", "Jueves"),
    ("viernes", "Viernes"),
    ("sabado", "Sábado"),
    ("domingo", "Domingo"),
]


def _parsear_fecha_supervielle(texto: str) -> str:
    """
    Extrae fecha de vigencia DD/MM/YYYY, DD/MM/YY, fecha en español con año explícito
    (ej. 'al 31 de marzo de 2027', 'el 23 y 24 de diciembre de 2026') o ISO y devuelve
    YYYY-MM-DD válido o '' sin inventar fechas ni años.
    """
    s = " ".join(str(texto or "").split()).strip()
    if not s:
        return ""
    m_dmy = re.search(
        r"(?:hasta\s+(?:el\s+)?|al\s+)(\d{1,2})[/-](\d{1,2})[/-](\d{2,4})\b",
        s,
        flags=re.IGNORECASE,
    )
    if m_dmy:
        dd, mm, yy = int(m_dmy.group(1)), int(m_dmy.group(2)), int(m_dmy.group(3))
        if yy < 100:
            yy += 2000
        try:
            return date(yy, mm, dd).isoformat()
        except ValueError:
            return ""

    for pat_es in (
        r"(?:hasta\s+(?:el\s+)?|al\s+)(\d{1,2})\s+de\s+([a-záéíóúñ]{3,12})\.?\s+de\s+(\d{4})\b",
        r"\by\s+(\d{1,2})\s+de\s+([a-záéíóúñ]{3,12})\.?\s+de\s+(\d{4})\b",
    ):
        m_es = re.search(pat_es, s, flags=re.IGNORECASE)
        if m_es:
            dd = int(m_es.group(1))
            mes_num = _MESES_ES_PATAGONIA.get(normalizar_clave(m_es.group(2)))
            yy = int(m_es.group(3))
            if mes_num:
                try:
                    return date(yy, mes_num, dd).isoformat()
                except ValueError:
                    pass

    return extraer_fecha_fin_desde_texto(s)


def _extraer_vigencias_flight_supervielle(
    html_text: str,
    hoy_valido: str = "",
) -> List[Dict[str, Any]]:
    """
    Extrae fechas de vigencia publicadas en las cards estructuradas del stream Next.js Flight
    embebido en https://www.supervielle.com.ar/personas/beneficios.
    No inventa fechas: solo conserva entradas con fecha_fin explícita y vigente.
    """
    if not html_text or "__next_f.push" not in html_text:
        return []
    raw_chunks = re.findall(r'self\.__next_f\.push\(\[1,"(.*?)"\]\)', html_text, flags=re.S)
    if not raw_chunks:
        return []
    partes: List[str] = []
    for rc in raw_chunks:
        try:
            partes.append(json.loads(f'"{rc}"'))
        except Exception:
            partes.append(rc)
    texto_flight = "\n".join(partes)

    patron = re.compile(
        r'"name"\s*:\s*"([^"]+)"'
        r'.{0,500}?"oferta"\s*:\s*"([^"]+)"'
        r'.{0,500}?"vigencia"\s*:\s*"([^"]+)"',
        flags=re.S,
    )
    entradas: List[Dict[str, Any]] = []
    for m in patron.finditer(texto_flight):
        nombre_raw = m.group(1).strip()
        oferta_raw = m.group(2).strip()
        vigencia_raw = m.group(3).strip()
        fecha_fin = _parsear_fecha_supervielle(vigencia_raw)
        if not fecha_fin:
            continue
        if hoy_valido and fecha_fin < hoy_valido:
            continue

        m_pct = re.search(r"(\d{1,2})\s*%", oferta_raw)
        pct = int(m_pct.group(1)) if m_pct else 0
        m_cuo = re.search(r"(\d{1,2})\s*cuotas?", oferta_raw, flags=re.I)
        cuotas = int(m_cuo.group(1)) if m_cuo else 0

        nombre_sin_modo = re.sub(r"\s+con\s+modo$", "", nombre_raw, flags=re.I).strip()
        nombre_norm = normalizar_clave(limpiar_comercio(nombre_sin_modo))
        if not nombre_norm:
            continue
        entradas.append({
            "nombre_norm": nombre_norm,
            "pct": pct,
            "cuotas": cuotas,
            "fecha_fin": fecha_fin,
        })
    return entradas


_ALIAS_FLIGHT_SUPERVIELLE: Dict[str, Tuple[str, ...]] = {
    "mercado libre": ("mercado libre", "tienda supervielle meli"),
    "restaurantes adheridos": ("restaurantes",),
}


def _buscar_fecha_flight_supervielle(
    entradas: Sequence[Dict[str, Any]],
    comercio: str,
    pct: int,
    cuotas: int,
) -> str:
    """
    Busca una fecha_fin publicada en el catálogo Flight de Supervielle exigiendo
    coincidencia exacta de (pct, cuotas) y nombre (exacto, alias o prefijo).
    Devuelve '' si no existe coincidencia verificable.
    """
    if not entradas:
        return ""
    com_norm = normalizar_clave(comercio)
    if not com_norm:
        return ""

    exactas = [
        e["fecha_fin"]
        for e in entradas
        if e["nombre_norm"] == com_norm and e["pct"] == pct and e["cuotas"] == cuotas
    ]
    if exactas:
        return max(exactas)

    aliases = _ALIAS_FLIGHT_SUPERVIELLE.get(com_norm, (com_norm,))
    aprox = [
        e["fecha_fin"]
        for e in entradas
        if e["pct"] == pct
        and e["cuotas"] == cuotas
        and any(
            e["nombre_norm"] == al or e["nombre_norm"].startswith(f"{al} ")
            for al in aliases
        )
    ]
    if aprox:
        return max(aprox)
    return ""


def _extraer_dias_supervielle(texto: str) -> str:
    """Normaliza días desde textos Supervielle (incluyendo plurales y rangos tipo 'de jueves a domingos')."""
    norm = normalizar_clave(texto)
    if not norm:
        return "Todos los días"
    if "todos los dias" in norm:
        return "Todos los días"

    claves_orden = [k for k, _ in _DIAS_ORDEN_SUPERVIELLE]
    mapa_nombres = dict(_DIAS_ORDEN_SUPERVIELLE)

    # Normalizar plurales sabados/domingos para matching
    norm_sing = re.sub(r"\bsabados\b", "sabado", norm)
    norm_sing = re.sub(r"\bdomingos\b", "domingo", norm_sing)

    encontrados = set()
    m_rango = re.search(
        r"\bde\s+(lunes|martes|miercoles|jueves|viernes|sabado|domingo)\s+a\s+"
        r"(lunes|martes|miercoles|jueves|viernes|sabado|domingo)\b",
        norm_sing,
    )
    if m_rango:
        i1 = claves_orden.index(m_rango.group(1))
        i2 = claves_orden.index(m_rango.group(2))
        idx = i1
        while True:
            encontrados.add(mapa_nombres[claves_orden[idx]])
            if idx == i2:
                break
            idx = (idx + 1) % 7

    for clave, nombre in _DIAS_ORDEN_SUPERVIELLE:
        if re.search(rf"\b{clave}\b", norm_sing):
            encontrados.add(nombre)

    if not encontrados or len(encontrados) == 7:
        return "Todos los días"
    return ", ".join(nombre for _, nombre in _DIAS_ORDEN_SUPERVIELLE if nombre in encontrados)


def _extraer_comercio_supervielle(alt_img: str, titulo: str) -> str:
    alt_limpio = " ".join(str(alt_img or "").split()).strip()
    if alt_limpio and alt_limpio.lower() not in {"logo", "imagen", "supervielle"}:
        return limpiar_comercio(re.sub(r"\s+con\s+modo$", "", alt_limpio, flags=re.I).strip())

    tit = " ".join(str(titulo or "").split()).strip()
    m_en = re.search(r"\ben\s+(.+?)\s*$", tit, flags=re.IGNORECASE)
    if m_en:
        cand = re.sub(r"\s+con\s+modo$", "", m_en.group(1).strip(" ."), flags=re.I).strip()
        if cand:
            return limpiar_comercio(cand)

    m_con = re.search(r"\bcon\s+([A-ZÁÉÍÓÚÑ][A-Za-zÁÉÍÓÚáéíóúñÑ0-9 .&'-]{1,45})\s*$", tit)
    if m_con:
        cand = re.sub(r"\s+con\s+modo$", "", m_con.group(1).strip(" ."), flags=re.I).strip()
        if cand and cand.lower() not in {"modo", "crédito", "credito", "débito", "debito"}:
            return limpiar_comercio(cand)

    sin_modo = re.sub(r"\s+con\s+modo$", "", tit, flags=re.I).strip(" .")
    if sin_modo and not re.search(r"\b(cuotas|ahorro|descuento|%)\b", sin_modo, flags=re.I):
        return limpiar_comercio(sin_modo)
    return ""


def _parsear_supervielle_html(
    html_text: str,
    url_fuente: str = "https://www.supervielle.com.ar/personas/beneficios",
    hoy_iso: str = "",
) -> List[dict]:
    """Parsea los <article> de Banco Supervielle con BeautifulSoup al esquema estándar de promos."""
    if not html_text or BeautifulSoup is None:
        return []

    hoy_valido = validar_fecha_iso_estricta(hoy_iso) or datetime.now(TZ_AR).strftime("%Y-%m-%d")
    vigencias_flight = _extraer_vigencias_flight_supervielle(html_text, hoy_valido=hoy_valido)
    soup = BeautifulSoup(html_text, "html.parser")
    articles = soup.find_all("article")

    promos: List[dict] = []
    vistos = set()
    claves_comercio_dia = set()

    for art in articles:
        img = art.find("img")
        alt_img = (img.get("alt") or "").strip() if img else ""
        p_tag = art.find("p")
        rubro_raw = p_tag.get_text(" ", strip=True) if p_tag else ""
        h_tag = art.find(["h3", "h2", "h4"])
        titulo = h_tag.get_text(" ", strip=True) if h_tag else ""

        lis_relevantes: List[str] = []
        for li in art.find_all("li"):
            li_txt = " ".join(li.get_text(" ", strip=True).split()).strip()
            if li_txt and len(li_txt) > 1:
                lis_relevantes.append(li_txt)

        partes_texto = [
            t for t in art.stripped_strings
            if t and len(t) > 1 and t.lower() not in {"ver más", "ver legales", "conocé la tienda", "sobre"}
        ]
        texto_card = " | ".join(partes_texto)
        if not texto_card:
            continue

        # Porcentaje y cuotas (evitar capturar CFTEA 0,00% en legales)
        texto_beneficio = " | ".join(x for x in (titulo, rubro_raw, " | ".join(lis_relevantes)) if x)
        m_pct = re.search(r"(\d{1,2})\s*%\s*(?:de\s+(?:ahorro|descuento|reintegro)|off)?", texto_beneficio, flags=re.I)
        if not m_pct:
            m_pct = re.search(r"(\d{1,2})\s*%\s*de\s+(?:ahorro|descuento|reintegro)", texto_card, flags=re.I)
        pct = int(m_pct.group(1)) if m_pct else 0
        if pct < 0 or pct > 80:
            pct = 0

        m_cuotas = re.search(r"(\d{1,2})\s*cuotas(?:\s+sin\s+inter[eé]s)?", texto_beneficio, flags=re.I)
        if not m_cuotas:
            m_cuotas = re.search(r"(\d{1,2})\s*cuotas\s+sin\s+inter[eé]s", texto_card, flags=re.I)
        cuotas = int(m_cuotas.group(1)) if m_cuotas else 0

        if pct <= 0 and cuotas <= 0:
            continue

        fecha_fin = _parsear_fecha_supervielle(" | ".join(lis_relevantes)) or _parsear_fecha_supervielle(texto_card)
        if fecha_fin and date.fromisoformat(fecha_fin) < date.fromisoformat(hoy_valido):
            continue

        comercio = _extraer_comercio_supervielle(alt_img, titulo)
        if not comercio or len(comercio) < 2:
            continue

        if not fecha_fin and vigencias_flight:
            fecha_fin = _buscar_fecha_flight_supervielle(vigencias_flight, comercio, pct, cuotas)

        texto_lower = texto_card.lower()
        if "sin tope" in texto_lower:
            tope_reintegro = 0
            frecuencia_tope = "Sin tope"
        else:
            tope_reintegro = 0
            frecuencia_tope = ""
            m_tope = re.search(
                r"tope(?:\s+de\s+reintegro)?\s*[:|]?\s*\$\s*([\d.]+)",
                texto_card,
                flags=re.IGNORECASE,
            )
            if m_tope:
                num_str = m_tope.group(1).replace(".", "")
                if num_str.isdigit():
                    tope_reintegro = int(num_str)
                    ventana = texto_card[m_tope.start() : min(len(texto_card), m_tope.end() + 35)].lower()
                    if "transacci" in ventana or "compra" in ventana:
                        frecuencia_tope = "Por transacción"
                    elif "semanal" in ventana or "semana" in ventana:
                        frecuencia_tope = "Por semana"
                    elif "diario" in ventana or "día" in ventana or "dia" in ventana:
                        frecuencia_tope = "Por día"
                    else:
                        frecuencia_tope = "Por mes"

        # Días: buscar línea 'Días: ...', si no usar título + texto de chips/párrafo
        m_dias_linea = re.search(r"D[ií]as\s*:\s*([^|]+)", texto_card, flags=re.I)
        fuente_dias = m_dias_linea.group(1) if m_dias_linea else f"{titulo} {rubro_raw} {' '.join(lis_relevantes)}"
        dias_semana = _extraer_dias_supervielle(fuente_dias)

        if "jubilad" in texto_lower:
            segmento = "Jubilados y Pensionados"
        elif "identit" in texto_lower:
            segmento = "Identité"
        elif "superfamilia" in texto_lower:
            segmento = "SuperFamilia"
        else:
            segmento = "Cartera General"

        # Medio de pago
        medios: List[str] = []
        if "modo" in texto_lower:
            medios.append("QR MODO")
        if "crédito y débito" in texto_lower or "credito y debito" in texto_lower:
            medios.append("Tarjeta de Crédito y Débito")
        elif "débito" in texto_lower or "debito" in texto_lower:
            medios.append("Tarjeta de Débito")
        elif "crédito" in texto_lower or "credito" in texto_lower:
            medios.append("Tarjeta de Crédito")
        medio_pago = " / ".join(medios) if medios else "Tarjeta / QR MODO"

        # Rubro normalizado
        rubro_clave = normalizar_clave(rubro_raw)
        if rubro_clave in _MAPA_RUBROS_SUPERVIELLE:
            rubro = _MAPA_RUBROS_SUPERVIELLE[rubro_clave]
        else:
            inferido = _inferir_rubro_modo(f"{comercio} {titulo} {rubro_raw}")
            rubro = inferido if inferido != "Otros" else normalizar_rubro(rubro_raw)

        # Evitar colisión en upsert entre promos distintas del mismo comercio (ej. 20% vs 3 cuotas o Jubilados)
        comercio_final = comercio
        clave_dedup = (normalizar_clave(comercio), pct, cuotas, dias_semana, segmento)
        if clave_dedup in vistos:
            continue
        vistos.add(clave_dedup)

        clave_cd = (normalizar_clave(comercio_final), dias_semana)
        if clave_cd in claves_comercio_dia:
            if segmento != "Cartera General":
                comercio_final = f"{comercio} ({segmento})"
            elif pct == 0 and cuotas > 0:
                comercio_final = f"{comercio} ({cuotas} cuotas)"
            elif pct > 0:
                comercio_final = f"{comercio} ({pct}%)"
        claves_comercio_dia.add((normalizar_clave(comercio_final), dias_semana))

        notas_extra = [
            li for li in lis_relevantes
            if "vigente hasta" not in li.lower() and "sin interés" not in li.lower()
        ]
        vigencia_raw = titulo or " · ".join(notas_extra[:3])
        vigencia_detalle = normalizar_vigencia_detalle(vigencia_raw[:240], fecha_fin)

        promos.append({
            "entidad": "Banco Supervielle",
            "tipo_entidad": "Banco",
            "segmento": segmento,
            "rubro": rubro,
            "comercio": comercio_final,
            "dias_semana": dias_semana,
            "porcentaje": pct,
            "tope_reintegro": tope_reintegro,
            "frecuencia_tope": frecuencia_tope,
            "medio_pago": medio_pago,
            "cuotas_sin_interes": cuotas,
            "vigencia_detalle": vigencia_detalle,
            "fuente": "Portal Supervielle",
            "fecha_fin": fecha_fin,
            "url_fuente": url_fuente,
            "exclusiones_criticas": "Verificar topes, tarjetas participantes y vigencia en el portal oficial",
            "solo_actualizar_si_no_es_modo": False,
        })

    return promos


def _parsear_supervielle_directo(
    url: str = "https://www.supervielle.com.ar/personas/beneficios",
    html_text: Optional[str] = None,
    hoy_iso: str = "",
) -> Tuple[bool, str, str]:
    """
    Descarga https://www.supervielle.com.ar/personas/beneficios (o usa html_text en tests),
    parsea los <article> con BeautifulSoup y devuelve (ok, estado, texto_resumen_json).
    """
    try:
        if html_text is None:
            resp = requests.get(url, headers=HEADERS_HTTP, timeout=HTTP_TIMEOUT_SECONDS)
            if not resp.ok:
                return False, f"Portal Supervielle HTTP {resp.status_code}", ""
            html_text = resp.text

        promos = _parsear_supervielle_html(html_text, url_fuente=url, hoy_iso=hoy_iso)
        if not promos:
            return False, "Portal Supervielle · 0 promos vigentes", ""

        payload = {"promos": promos}
        return (
            True,
            f"Portal Supervielle · {len(promos)} promos vigentes",
            json.dumps(payload, ensure_ascii=False),
        )
    except Exception as exc:
        return False, f"Portal Supervielle error ({type(exc).__name__})", ""


def _deserializar_supervielle_directo(
    entidad: str,
    tipo_entidad: str,
    url_fuente: str,
    texto_web: str,
    hoy_iso: str = "",
) -> List[dict]:
    """Convierte el JSON serializado por _parsear_supervielle_directo (o HTML crudo) a lista de promos."""
    if not texto_web or not str(texto_web).strip():
        return []
    hoy_valido = validar_fecha_iso_estricta(hoy_iso)
    try:
        data = json.loads(texto_web)
        items = data.get("promos", []) if isinstance(data, dict) else (data if isinstance(data, list) else [])
    except json.JSONDecodeError:
        items = _parsear_supervielle_html(texto_web, url_fuente=url_fuente, hoy_iso=hoy_iso)

    validas: List[dict] = []
    for p in items:
        if not isinstance(p, dict):
            continue
        ff = validar_fecha_iso_estricta(p.get("fecha_fin"))
        if hoy_valido and ff and date.fromisoformat(ff) < date.fromisoformat(hoy_valido):
            continue
        copia = dict(p)
        copia["entidad"] = entidad or copia.get("entidad") or "Banco Supervielle"
        copia["tipo_entidad"] = tipo_entidad or copia.get("tipo_entidad") or "Banco"
        copia["url_fuente"] = url_fuente or copia.get("url_fuente") or "https://www.supervielle.com.ar/personas/beneficios"
        validas.append(copia)
    return validas


def consultar_portal_oficial(feed: dict) -> Tuple[bool, str, str]:
    """Consulta un portal oficial, cuenta señales y extrae texto relevante para análisis."""
    url = feed["url"]
    try:
        if "galicia.ar" in url:
            return _consultar_galicia_api(url)
        if "macro.com.ar" in url:
            return _consultar_playdigital_api("6a089c91-a7d3-4199-a578-2132a3733f69", "Macro", limit=1000, max_pages=15)
        if "santander.com.ar" in url:
            return _consultar_playdigital_api("167504f6-caaf-4ead-b65b-6e6695ae6209", "Banco Santander", limit=500, max_pages=10)
        if "modo.com.ar" in url:
            return _consultar_modo_api(limit_total=1200, page_limit=100, max_pages=4)
        if "semananacion.com.ar" in url:
            return _consultar_bna_api(limit_total=300)
        if "bancociudad.com.ar" in url:
            return _consultar_ciudad_api(limit_total=80)
        if "supervielle.com.ar" in url:
            return _parsear_supervielle_directo(url)
        if "uala.com.ar" in url:
            return _consultar_uala_nextjs_feed()
        resp = requests.get(feed["url"], headers=HEADERS_HTTP, timeout=HTTP_TIMEOUT_SECONDS)
        if resp.status_code != 200:
            return False, f"HTTP {resp.status_code}", ""

        raw = resp.text
        bloques: List[str] = []
        if BeautifulSoup is not None:
            soup = BeautifulSoup(raw, "html.parser")
            for tag in soup(["script", "style", "nav", "footer", "header", "noscript"]):
                tag.decompose()
            for el in soup.find_all(["article", "section", "div", "li", "p"]):
                txt = re.sub(r"\s+", " ", el.get_text(" ", strip=True))
                if 45 <= len(txt) <= 450 and ("%" in txt or "tope" in txt.lower() or "reintegro" in txt.lower()):
                    if txt not in bloques:
                        bloques.append(txt)
        else:
            sin_tags = re.sub(r"<(script|style|noscript)[^>]*>.*?</\1>", " ", raw, flags=re.S | re.I)
            sin_tags = re.sub(r"<[^>]+>", "\n", sin_tags)
            for linea in sin_tags.splitlines():
                txt = re.sub(r"\s+", " ", linea).strip()
                if 45 <= len(txt) <= 450 and ("%" in txt or "tope" in txt.lower() or "reintegro" in txt.lower()):
                    if txt not in bloques:
                        bloques.append(txt)
        bloques_recortados = bloques[:28]
        texto_limpio = "\n".join(bloques_recortados)
        if not texto_limpio:
            return (
                False,
                f"HTTP {resp.status_code} · 0 bloques HTML parseables (portal sin rama API o SPA)",
                "",
            )
        promos_detectadas = len(
            re.findall(
                r"(?:reintegro|descuento|cuotas sin inter[eé]s|\b(?:15|20|25|30|35|40|50)%)",
                texto_limpio,
                flags=re.I,
            )
        )
        if promos_detectadas == 0:
            return (
                False,
                f"HTTP {resp.status_code} · 0 señales promocionales en HTML",
                "",
            )
        return (
            True,
            f"HTTP {resp.status_code} · {len(bloques_recortados)} bloques HTML ({promos_detectadas} señales)",
            texto_limpio,
        )
    except Exception as exc:
        return False, f"Sin acceso directo ({type(exc).__name__})", ""


_REGLAS_RUBRO_MODO: Tuple[Tuple[str, re.Pattern], ...] = (
    (
        "Jugueterías",
        re.compile(
            r"\b(?:jugueterias?|juguetes?|carrousel|city\s+kids|monococo|apioverde|"
            r"somos\s+los\s+juguetes|viumi|el\s+mundo\s+del\s+juguete|giro\s+didactico|"
            r"osito\s+azul|playmobil|lego)\b",
            flags=re.IGNORECASE,
        ),
    ),
    (
        "Cine",
        re.compile(
            r"\b(?:cines?|cinemark|hoyts|cinepolis|showcase|multiplex|"
            r"atlas\s+cines?|village\s+cines?|imax|sunstar|las\s+tipas)\b",
            flags=re.IGNORECASE,
        ),
    ),
    (
        "Librería",
        re.compile(
            r"\b(?:librerias?|libros?|yenny|el\s+ateneo|cuspide|kel\s+ediciones|"
            r"sbs\s+libreria|distal|boutique\s+del\s+libro|eterna\s+cadencia|"
            r"waldhuter|tematika|papeleria)\b",
            flags=re.IGNORECASE,
        ),
    ),
    (
        "Cines, Librerías y Ocio",
        re.compile(
            r"\b(?:ocio|entretenimiento|teatros?|espectaculos?|recital(?:es)?|"
            r"parques?\s+de\s+diversiones?|bowling|escape\s+room|ticketek|"
            r"plateanet|alternativa\s+teatral)\b",
            flags=re.IGNORECASE,
        ),
    ),
    (
        "Ferias y Mercados",
        re.compile(
            r"\b(?:ferias?\s+francas?|ferias?\s+de\s+la\s+ciudad|ferias?\s+y\s+mercados?|"
            r"mercados?\s+bonaerenses?|ferias?\s+itinerantes?|mercado\s+central)\b",
            flags=re.IGNORECASE,
        ),
    ),
    (
        "Comercios de Barrio",
        re.compile(
            r"\b(?:comercios?\s+de\s+barrio|comercios?\s+de\s+cercania|almacen(?:es)?|"
            r"verdulerias?|panaderias?|fiambrerias?|dieteticas?|kioscos?|"
            r"rotiserias?|autoservicios?\s+de\s+barrio)\b",
            flags=re.IGNORECASE,
        ),
    ),
    (
        "Carnicerías y Granjas",
        re.compile(
            r"\b(?:granjas?|carnicer\w*|poller\w*|frigorificos?|pescaderias?)\b",
            flags=re.IGNORECASE,
        ),
    ),
    (
        "Supermercados",
        re.compile(
            r"\b(?:jumbo|coto|makro|supermercados?\s+dia|dia\s*(?:%|market|maxi|online|express)|"
            r"carrefour|changom\w*|disco|vea|hiper\s+libertad|libertad|diarco|vital|toledo|"
            r"la\s+anonima|josimar|masgo|el\s+tunel|distribuidora\s+popular|vacalin|lacteos|"
            r"supermercados?|hipermercados?|super\s+mami|mayoristas?|yaguar|cooperativa\s+obrera)\b",
            flags=re.IGNORECASE,
        ),
    ),
    (
        "Farmacias y Perfumerías",
        re.compile(
            r"\b(?:farma\w*|openfarma|simplicity|pigmento|juleriaque|leloir|perfum\w*|"
            r"beauty|selma|dr\.?\s*ahorro|farmacity|maiten|get\s*the\s*look|getthelook)\b",
            flags=re.IGNORECASE,
        ),
    ),
    (
        "Combustibles",
        re.compile(
            r"\b(?:ypf|shell|axion|puma\s+energy|gulf|dapsa|refinor|combustibles?|nafta)\b",
            flags=re.IGNORECASE,
        ),
    ),
    (
        "Gastronomía",
        re.compile(
            r"\b(?:pedidosya|rappi|mcdonald\w*|burger|mostaza|starbucks|havanna|grido|"
            r"freddo|rapanui|lucciano'?s?|parrilla|helad\w*|gastronom\w*|restauran\w*|"
            r"cafes?|cafeterias?|paco\s+garcia)\b",
            flags=re.IGNORECASE,
        ),
    ),
    (
        "Electro y Tecnología",
        re.compile(
            r"\b(?:samsung|samshop|fravega|musimundo|cetrogar|megatone|naldo|on\s+city|"
            r"electrodomesticos?|electro|tecnolog\w*|motorola|philips)\b",
            flags=re.IGNORECASE,
        ),
    ),
    (
        "Deportes y Calzado",
        re.compile(
            r"\b(?:decathlon|dexter|moov|stock\s+center|sporting|nike|adidas|champion|"
            r"solo\s+deportes|grid|calzado|mizuno|showsport|under\s+armour)\b",
            flags=re.IGNORECASE,
        ),
    ),
    (
        "Hogar y Construcción",
        re.compile(
            r"\b(?:sodimac|easy|pinturer\w*|hogar|construc\w*|blaisten|prestige|"
            r"colchon\w*|arredo|bedtime)\b",
            flags=re.IGNORECASE,
        ),
    ),
    (
        "Indumentaria y Shoppings",
        re.compile(
            r"\b(?:shoppings?|indumentaria|47\s+street|tienda\s+nova|selu|"
            r"zara|lacoste|levi'?s|kevingston|bensimon|prune)\b",
            flags=re.IGNORECASE,
        ),
    ),
    (
        "Turismo",
        re.compile(
            r"\b(?:aerolineas|almundo|plataforma\s*10|despegar|viajes?|hotel(?:es)?|pasajes?|turismo)\b",
            flags=re.IGNORECASE,
        ),
    ),
    (
        "Mascotas",
        re.compile(
            r"\b(?:veterinarias?|pet\s*shops?|mascotas?|ikeipet|centro\s+pet|chulos|nutrican)\b",
            flags=re.IGNORECASE,
        ),
    ),
    (
        "Educación",
        re.compile(
            r"\b(?:colegio\s+publico|consejo\s+profesional|cpce|facultad|universidad\w*|educacion)\b",
            flags=re.IGNORECASE,
        ),
    ),
    (
        "Transporte y Movilidad",
        re.compile(
            r"\b(?:subte|colectivos?|movilidad|transporte|telepase|americars|autoshop|daytona|neumaticos?|gomerias?)\b",
            flags=re.IGNORECASE,
        ),
    ),
)


def _inferir_rubro_modo(comercio: str) -> str:
    c = normalizar_clave(comercio)
    if not c:
        return "Otros"
    if re.search(r"\bhipertehuelche\b", c):
        return "Hogar y Construcción"
    if c == "dia":
        return "Supermercados"
    for rubro, patron in _REGLAS_RUBRO_MODO:
        if patron.search(c):
            return rubro
    return "Otros"


def _parsear_playdigital_directo(
    entidad: str,
    tipo_entidad: str,
    url_fuente: str,
    texto_web: str,
    hoy_iso: str = "",
) -> List[dict]:
    promos: List[dict] = []
    vistos = set()
    for linea in (texto_web or "").splitlines():
        linea = linea.strip().lstrip("-").strip()
        if ":" not in linea:
            continue
        comercio, resto = [x.strip() for x in linea.split(":", 1)]
        partes = [p.strip() for p in resto.split("|")]
        beneficio = partes[0] if partes else ""

        pcts_ben = extraer_porcentajes_explicitos_vigencia(beneficio)
        if not pcts_ben:
            continue
        pct = int(round(pcts_ben[0]))
        if pct <= 0 or pct > 80:
            continue

        tope = 0
        dias_partes: List[str] = []
        fecha_fin = ""
        slug = ""
        short_desc = ""
        rubro_meta = ""
        tags_meta = ""
        notas_segmento: List[str] = [beneficio]
        for p in partes[1:]:
            p_low = p.lower()
            m_tope = re.search(r"Tope\s*\$\s*([\d.]+)", p, flags=re.I)
            if m_tope:
                if tope == 0:
                    num_str = m_tope.group(1).replace(".", "")
                    if num_str.isdigit():
                        tope_cand = int(num_str)
                        if not es_tope_anomalo(tope_cand)[0]:
                            tope = tope_cand
                continue
            fecha_pt = extraer_fecha_fin_desde_texto(p) or validar_fecha_iso_estricta(p)
            if fecha_pt:
                if not fecha_fin:
                    fecha_fin = fecha_pt
                continue
            if p_low.startswith("slug:"):
                slug = p.split(":", 1)[1].strip()
                continue
            if p_low.startswith("short_desc:") or p_low.startswith("short_description:"):
                short_desc = p.split(":", 1)[1].strip()
                continue
            if p_low.startswith("rubro:"):
                rubro_meta = normalizar_rubro(p.split(":", 1)[1].strip())
                continue
            if p_low.startswith("tags:"):
                tags_meta = p.split(":", 1)[1].strip()
                continue
            if p_low.startswith("banco "):
                continue
            tokens_dia = [t for t in re.split(r"[,;/|\s]+", p_low) if t]
            if any(t in DIAS_MAP for t in tokens_dia):
                dias_partes.append(p)
            else:
                notas_segmento.append(p)

        if not fecha_fin:
            fecha_fin = extraer_fecha_fin_desde_texto(beneficio)

        if hoy_iso and fecha_fin and fecha_fin < hoy_iso:
            continue

        dias_semana = (
            normalizar_dias(", ".join(dias_partes))
            if dias_partes
            else normalizar_dias(beneficio)
        )

        # Extraer pistas explícitas de paquete/nivel desde slug sin mezclar nombre del comercio
        pat_seg_meta = (
            r"(?:macroselecta|macrobusiness|macropreferencial|macroplatinum|selecta|preferencial|"
            r"(?<![a-z0-9])platinum(?![a-z0-9])|eminent|identite|singular|"
            r"(?<![a-z0-9])buho(?![a-z0-9])|(?<![a-z0-9])unico(?![a-z0-9])|"
            r"nivel\s*[1-5]|(?<![a-z0-9])exclusive(?![a-z0-9]))"
        )
        if slug:
            slug_tokens = " ".join(re.findall(
                pat_seg_meta,
                slug,
                flags=re.IGNORECASE,
            ))
            if slug_tokens:
                notas_segmento.append(slug_tokens)

        m_cuotas = re.search(r"(\d{1,2})\s*cuotas", " ".join(notas_segmento), flags=re.I)
        cuotas = int(m_cuotas.group(1)) if m_cuotas else 0
        segmento = _normalizar_segmento_entidad(entidad, " ".join(notas_segmento))

        # Inspeccionar también short_description (con fronteras seguras) sin pisar un segmento específico ya resuelto
        if short_desc:
            sd_tokens = " ".join(re.findall(pat_seg_meta, short_desc, flags=re.IGNORECASE))
            if sd_tokens:
                if segmento == "Cartera General":
                    segmento = _normalizar_segmento_entidad(entidad, " ".join(notas_segmento + [sd_tokens]))
                elif not _extraer_nivel_segmento(segmento):
                    nivel_sd = _extraer_nivel_segmento(sd_tokens)
                    if nivel_sd:
                        segmento = _normalizar_segmento_entidad(entidad, " ".join(notas_segmento + [nivel_sd]))

        comercio_limpio = limpiar_comercio(comercio)
        clave_externa = (
            f"playdigital:{normalizar_clave(entidad)}:{slug}"
            if slug
            else ""
        )
        clave = (
            ("ext", clave_externa)
            if clave_externa
            else (comercio_limpio.lower(), segmento.lower(), pct, tope)
        )
        if clave in vistos:
            continue
        vistos.add(clave)

        rubro_inferido = _inferir_rubro_modo(comercio_limpio)
        if rubro_inferido == "Otros" and rubro_meta and rubro_meta != "Otros":
            rubro_final = rubro_meta
        elif rubro_inferido == "Otros" and tags_meta:
            rubro_final = _inferir_rubro_playdigital_desde_card(search_tags=tags_meta) or "Otros"
        else:
            rubro_final = rubro_inferido
        if rubro_final in ("Cine", "Librería"):
            rubro_final = "Cines, Librerías y Ocio"

        promos.append({
            "entidad": entidad,
            "tipo_entidad": tipo_entidad,
            "segmento": segmento,
            "rubro": rubro_final,
            "comercio": comercio_limpio,
            "dias_semana": dias_semana,
            "porcentaje": pct,
            "tope_reintegro": tope,
            "frecuencia_tope": "Por mes",
            "medio_pago": "QR MODO / Tarjeta",
            "cuotas_sin_interes": cuotas,
            "vigencia_detalle": beneficio or "Vigente según portal oficial",
            "fuente": "API PlayDigital",
            "fecha_fin": fecha_fin,
            "url_fuente": resolver_url_fuente(entidad, url_fuente),
            "clave_externa": clave_externa,
            "exclusiones_criticas": "Verificar topes, tarjetas participantes y vigencia en el portal oficial",
            "solo_actualizar_si_no_es_modo": False,
        })
    return promos


def _parsear_galicia_directo(
    entidad: str,
    tipo_entidad: str,
    url_fuente: str,
    texto_web: str,
    hoy_iso: str = "",
) -> List[dict]:
    promos: List[dict] = []
    vistos = set()
    for linea in (texto_web or "").splitlines():
        linea = linea.strip().lstrip("-").strip()
        if ":" not in linea:
            continue
        izq, resto = [x.strip() for x in linea.split(":", 1)]
        m_izq = re.match(r"^(.*?)\s*\(([^)]*)\)\s*$", izq)
        comercio_raw = m_izq.group(1).strip() if m_izq else izq
        rubro_raw = m_izq.group(2).strip() if m_izq else ""

        partes = [pt.strip() for pt in resto.split("|")]
        beneficio = partes[0] if partes else ""
        dias_raw = partes[1] if len(partes) > 1 else ""

        m_pct = re.search(r"(\d{1,2})\s*%", beneficio)
        if not m_pct:
            continue
        pct = int(m_pct.group(1))
        if pct <= 0 or pct > 80:
            continue

        tope = 0
        m_tope = re.search(r"tope[^$\d]*\$?\s*([\d.]+)", beneficio, flags=re.I)
        if m_tope:
            try:
                tope_cand = int(m_tope.group(1).replace(".", ""))
                if not es_tope_anomalo(tope_cand)[0]:
                    tope = tope_cand
            except ValueError:
                tope = 0

        m_cuotas = re.search(r"(\d{1,2})\s*cuotas", beneficio, flags=re.I)
        cuotas = int(m_cuotas.group(1)) if m_cuotas else 0

        fecha_fin = extraer_fecha_fin_desde_texto(*partes[1:])
        if hoy_iso and fecha_fin and fecha_fin < hoy_iso:
            continue

        promo_id = ""
        for pt in partes[1:]:
            m_id = re.fullmatch(r"id\s*:\s*(\d+)", pt, flags=re.I)
            if m_id:
                promo_id = m_id.group(1)
                break
        url_promo = (
            f"https://beneficios.galicia.ar/detalle/{promo_id}"
            if promo_id
            else url_fuente
        )

        segmento = "Eminent" if "eminent" in beneficio.lower() else "Cartera General"
        comercio_limpio = limpiar_comercio(comercio_raw)
        rubro_norm = normalizar_rubro(rubro_raw)
        if rubro_norm == "Otros":
            rubro_norm = _inferir_rubro_modo(f"{comercio_limpio} {rubro_raw}")

        clave = (comercio_limpio.lower(), pct, segmento)
        if clave in vistos:
            continue
        vistos.add(clave)

        promos.append({
            "entidad": entidad,
            "tipo_entidad": tipo_entidad,
            "segmento": segmento,
            "rubro": rubro_norm,
            "comercio": comercio_limpio,
            "dias_semana": normalizar_dias(dias_raw),
            "porcentaje": pct,
            "tope_reintegro": tope,
            "frecuencia_tope": "Por mes",
            "medio_pago": "QR MODO / Tarjeta",
            "cuotas_sin_interes": cuotas,
            "vigencia_detalle": beneficio or "Vigente según portal oficial",
            "fuente": "API Galicia",
            "fecha_fin": fecha_fin,
            "url_fuente": url_promo,
            "exclusiones_criticas": "Verificar topes, tarjetas participantes y vigencia en el portal oficial",
            "solo_actualizar_si_no_es_modo": False,
        })
    return promos


def _parsear_bna_directo(
    entidad: str,
    tipo_entidad: str,
    url_fuente: str,
    texto_web: str,
    hoy_iso: str = "",
) -> List[dict]:
    promos: List[dict] = []
    vistos = set()
    for linea in (texto_web or "").splitlines():
        linea = linea.strip().lstrip("-").strip()
        if ":" not in linea:
            continue
        izq, resto = [x.strip() for x in linea.split(":", 1)]
        m_izq = re.match(r"^(.*?)\s*\[([^\]]*)\]\s*$", izq)
        comercio_raw = m_izq.group(1).strip() if m_izq else izq
        cats_raw = m_izq.group(2).strip() if m_izq else ""

        partes = [pt.strip() for pt in resto.split("|")]
        beneficio = partes[0] if partes else ""

        m_pct = re.search(r"(\d{1,2})\s*%", beneficio)
        pct = int(m_pct.group(1)) if m_pct else 0
        m_cuotas_benef = re.search(r"(\d{1,2})\s*cuotas", beneficio, flags=re.I)
        cuotas_benef = int(m_cuotas_benef.group(1)) if m_cuotas_benef else 0
        if (pct <= 0 and cuotas_benef <= 0) or pct > 80:
            continue

        tope = 0
        dias_raw = ""
        fecha_fin = ""
        zona_geografica = "Todo el país"
        for pt in partes[1:]:
            if pt.lower().startswith("zona:"):
                zona_geografica = pt.split(":", 1)[1].strip() or "Todo el país"
                continue
            m_tope = re.search(r"Tope\s*\$\s*([\d.]+)", pt, flags=re.I)
            fecha_pt = extraer_fecha_fin_desde_texto(pt)
            if m_tope:
                try:
                    tope_cand = int(m_tope.group(1).replace(".", ""))
                    if not es_tope_anomalo(tope_cand)[0]:
                        tope = tope_cand
                except ValueError:
                    tope = 0
            elif fecha_pt:
                fecha_fin = fecha_pt
            elif "banco nación" not in pt.lower() and not dias_raw and not re.search(r"\bhasta\b", pt, flags=re.I):
                dias_raw = pt

        if hoy_iso and fecha_fin and fecha_fin < hoy_iso:
            continue

        cuotas = cuotas_benef
        comercio_limpio = limpiar_comercio(comercio_raw)
        clave = (comercio_limpio.lower(), pct, cuotas, tope)
        if clave in vistos:
            continue
        vistos.add(clave)

        promos.append({
            "entidad": entidad,
            "tipo_entidad": tipo_entidad,
            "segmento": "Cartera General",
            "rubro": _inferir_rubro_modo(f"{comercio_limpio} {cats_raw}"),
            "zona_geografica": zona_geografica,
            "comercio": comercio_limpio,
            "dias_semana": normalizar_dias(dias_raw),
            "porcentaje": pct,
            "tope_reintegro": tope,
            "frecuencia_tope": "Por mes",
            "medio_pago": "MODO BNA+ / Tarjeta",
            "cuotas_sin_interes": cuotas,
            "vigencia_detalle": beneficio or "Vigente según portal oficial",
            "fuente": "API BNA",
            "fecha_fin": fecha_fin,
            "url_fuente": url_fuente,
            "exclusiones_criticas": "Verificar topes, tarjetas participantes y vigencia en el portal oficial",
            "solo_actualizar_si_no_es_modo": False,
        })
    return promos


def _parsear_modo_directo(
    entidad: str,
    tipo_entidad: str,
    url_fuente: str,
    texto_web: str,
    hoy_iso: str = "",
) -> List[dict]:
    promos: List[dict] = []
    vistos = set()
    for linea in (texto_web or "").splitlines():
        linea = linea.strip().lstrip("-").strip()
        if ":" not in linea:
            continue
        comercio, resto = [x.strip() for x in linea.split(":", 1)]
        partes = [p.strip() for p in resto.split("|")]
        beneficio = partes[0] if partes else ""

        card_id = ""
        slug = ""
        short_desc = ""
        ben_name = ""
        dias_meta = ""
        fecha_fin = ""
        for p in partes[1:]:
            p_low = p.lower()
            if p_low.startswith("card_id:"):
                card_id = p.split(":", 1)[1].strip()
            elif p_low.startswith("slug:"):
                slug = p.split(":", 1)[1].strip()
            elif p_low.startswith("desc:"):
                short_desc = p.split(":", 1)[1].strip()
            elif p_low.startswith("name:"):
                ben_name = p.split(":", 1)[1].strip()
            elif p_low.startswith("dias:"):
                dias_meta = p.split(":", 1)[1].strip()
            elif p_low.startswith("hasta "):
                fecha_pt = validar_fecha_iso_estricta(p[6:].strip()) or extraer_fecha_fin_desde_texto(p)
                if fecha_pt and not fecha_fin:
                    fecha_fin = fecha_pt

        pcts_ben = extraer_porcentajes_explicitos_vigencia(beneficio)
        if not pcts_ben:
            continue
        pct = int(round(pcts_ben[0]))
        if pct <= 0 or pct > 80:
            continue

        if not fecha_fin:
            fecha_fin = extraer_fecha_fin_desde_texto(beneficio)
        if hoy_iso and fecha_fin and fecha_fin < hoy_iso:
            continue

        banco_detectado = _detectar_banco_desde_modo_metadata(
            slug=slug,
            short_desc=short_desc,
            ben_name=ben_name,
        )
        if not banco_detectado and _RE_NIVEL_SEGMENTO.search(f"{beneficio} {ben_name} {short_desc}"):
            # Campañas con escala 'Nivel 1..5' pertenecen a bancos/fintechs específicas (ej. Macro Selecta), nunca a MODO multi-banco.
            continue
        if banco_detectado:
            banco_norm = normalizar_clave(banco_detectado)
            if banco_norm in _BANCOS_COBERTURA_DIRECTA_MODO:
                # Banco ya cubierto por API directa (PlayDigital/BNA/Galicia/Ciudad/Supervielle/Patagonia):
                # descartar para no inyectar duplicados con tope=0 ni atribuirlos a MODO.
                continue
            entidad_final = banco_detectado
            tipo_entidad_final = "Banco"
            segmento_final = _normalizar_segmento_entidad(
                banco_detectado,
                " ".join([beneficio, ben_name, short_desc, slug]),
            )
            clave_externa = (
                f"playdigital:{banco_norm}:{slug}"
                if slug
                else (f"modo_slot:{card_id}" if card_id else "")
            )
            medio_pago_final = "QR MODO / Tarjeta"
            url_final = resolver_url_fuente(banco_detectado, url_fuente)
        else:
            entidad_final = entidad
            tipo_entidad_final = tipo_entidad
            segmento_final = "Billetera Virtual"
            clave_externa = (
                f"modo_slot:{card_id}"
                if card_id
                else (f"modo_slug:{slug}" if slug else "")
            )
            medio_pago_final = "MODO"
            url_final = url_fuente

        dias_semana = normalizar_dias(dias_meta) if dias_meta else "Todos los días"
        m_cuotas = re.search(r"(\d{1,2})\s*cuotas", beneficio, flags=re.I)
        cuotas = int(m_cuotas.group(1)) if m_cuotas else 0
        comercio_limpio = limpiar_comercio(comercio)
        clave = (
            ("ext", clave_externa)
            if clave_externa
            else (normalizar_clave(entidad_final), comercio_limpio.lower(), segmento_final.lower(), pct, dias_semana)
        )
        if clave in vistos:
            continue
        vistos.add(clave)
        rubro_modo = _inferir_rubro_modo(comercio_limpio)
        if rubro_modo == "Otros":
            rubro_modo = _inferir_rubro_modo(f"{comercio_limpio} {beneficio}")
        promos.append({
            "entidad": entidad_final,
            "tipo_entidad": tipo_entidad_final,
            "segmento": segmento_final,
            "rubro": rubro_modo,
            "comercio": comercio_limpio,
            "dias_semana": dias_semana,
            "porcentaje": pct,
            "tope_reintegro": 0,
            "frecuencia_tope": "Por mes",
            "medio_pago": medio_pago_final,
            "cuotas_sin_interes": cuotas,
            "vigencia_detalle": beneficio or "Vigente según portal oficial",
            "fuente": "API MODO",
            "fecha_fin": fecha_fin,
            "url_fuente": url_final,
            "clave_externa": clave_externa,
            "exclusiones_criticas": "Verificar comercios adheridos, topes y vigencias en app MODO",
            "solo_actualizar_si_no_es_modo": False,
        })
    return promos


def _extraer_json_objeto(raw: str) -> Optional[dict]:
    """Extrae el primer objeto JSON dict válido desde texto libre o con bloques markdown."""
    texto = str(raw or "").strip()
    if not texto:
        return None
    texto = re.sub(r"```(?:json)?", "", texto, flags=re.IGNORECASE).strip()
    decoder = json.JSONDecoder()
    pos = 0
    while True:
        idx = texto.find("{", pos)
        if idx < 0:
            return None
        try:
            obj, _ = decoder.raw_decode(texto, idx)
            if isinstance(obj, dict):
                return obj
        except json.JSONDecodeError:
            pass
        pos = idx + 1


def _extraer_json_objeto_resiliente(raw: str) -> Optional[dict]:
    """
    Extrae un dict JSON desde respuesta LLM limpiando fences markdown (```json ... ```).
    Si la salida vino truncada antes del cierre '}', rescata todos los pares
    string->string completos previos al corte.
    """
    texto = str(raw or "").strip()
    if not texto:
        return None
    # Limpiar bloques markdown tipo ```json ... ``` o ``` ... ```
    texto_sin_fences = re.sub(r"^\s*```(?:json)?\s*", "", texto, flags=re.IGNORECASE)
    texto_sin_fences = re.sub(r"\s*```\s*$", "", texto_sin_fences).strip()

    obj = _extraer_json_objeto(texto_sin_fences)
    if obj is not None:
        return obj

    # Rescate ante respuesta truncada: buscar inicio '{' y extraer pares "clave": "valor" completos
    inicio = texto_sin_fences.find("{")
    if inicio < 0:
        return None
    fragmento = texto_sin_fences[inicio:]
    rescatado: Dict[str, str] = {}
    for m in re.finditer(r'"((?:\\.|[^"\\])+)"\s*:\s*"((?:\\.|[^"\\])*)"', fragmento):
        try:
            k = json.loads(f'"{m.group(1)}"')
            v = json.loads(f'"{m.group(2)}"')
            if isinstance(k, str) and isinstance(v, str):
                rescatado[k] = v
        except json.JSONDecodeError:
            continue
    return rescatado or None


def _reclasificar_otros_con_claude(
    promos: List[dict],
    batch_size: int = 25,
    max_comercios: int = 75,
) -> List[dict]:
    if not promos:
        return promos
    api_key = os.getenv("ANTHROPIC_API_KEY", "").strip()
    if not api_key:
        return promos

    pendientes = {}
    for pr in promos:
        if pr.get("rubro") == "Otros":
            com = str(pr.get("comercio") or "").strip()
            if com and com.lower() not in pendientes:
                pendientes[com.lower()] = com

    if not pendientes:
        return promos

    rubros_lista = ", ".join(sorted(RUBROS_VALIDOS))
    comercios_lista = list(pendientes.values())[:max(1, int(max_comercios))]
    tam_lote = max(1, int(batch_size))
    mapa_norm: Dict[str, str] = {}

    import urllib.request as _urllib_req

    model_name = (
        os.getenv("ANTHROPIC_MODEL", "claude-haiku-4-5-20251001").strip()
        or "claude-haiku-4-5-20251001"
    )

    for i in range(0, len(comercios_lista), tam_lote):
        lote = comercios_lista[i : i + tam_lote]
        prompt = (
            "Clasificá cada comercio argentino en UNO de estos rubros exactos: "
            f"[{rubros_lista}].\n"
            "Si no podés determinarlo con seguridad, devolvé \"Otros\".\n"
            "Respondé SOLO un objeto JSON válido con formato {\"comercio\": \"rubro\"} sin texto extra ni bloques markdown.\n\n"
            f"Comercios: {json.dumps(lote, ensure_ascii=False)}"
        )
        try:
            payload = {
                "model": model_name,
                "max_tokens": 2048,
                "temperature": 0.0,
                "messages": [{"role": "user", "content": prompt}],
            }
            req = _urllib_req.Request(
                "https://api.anthropic.com/v1/messages",
                data=json.dumps(payload).encode("utf-8"),
                headers={
                    "Content-Type": "application/json",
                    "x-api-key": api_key,
                    "anthropic-version": "2023-06-01",
                },
                method="POST",
            )
            with _urllib_req.urlopen(req, timeout=25) as r:
                data = json.loads(r.read().decode("utf-8"))
            bloques = data.get("content", [])
            raw = "".join(b.get("text", "") for b in bloques if b.get("type") == "text").strip()
            mapa_raw = _extraer_json_objeto_resiliente(raw)
            if mapa_raw is None:
                print(
                    "[WARN] No se pudo reclasificar 'Otros' con Claude: "
                    f"sin objeto JSON válido (lote {i // tam_lote + 1}, raw={repr(raw[:120])})"
                )
                continue
            for k, v in mapa_raw.items():
                if isinstance(k, str):
                    mapa_norm[str(k).strip().lower()] = normalizar_rubro(v)
        except Exception as exc:
            print(f"[WARN] No se pudo reclasificar 'Otros' con Claude (lote {i // tam_lote + 1}): {exc}")

    reclasificadas = 0
    for pr in promos:
        if pr.get("rubro") == "Otros":
            clave = str(pr.get("comercio") or "").strip().lower()
            nuevo = mapa_norm.get(clave, "Otros")
            if nuevo and nuevo != "Otros":
                pr["rubro"] = nuevo
                reclasificadas += 1
    if reclasificadas:
        print(f"[INFO] Claude reclasificó {reclasificadas} promos que estaban en 'Otros'.")
    return promos


_DIAS_CIUDAD_POS = (
    ("L", "Lunes"),
    ("M", "Martes"),
    ("M", "Miércoles"),
    ("J", "Jueves"),
    ("V", "Viernes"),
    ("S", "Sábado"),
    ("D", "Domingo"),
)

_MAPA_RUBROS_CIUDAD = {
    "supermercados": "Supermercados",
    "combustible": "Combustibles",
    "combustibles": "Combustibles",
    "farmacias": "Farmacias y Perfumerías",
    "perfumerias": "Farmacias y Perfumerías",
    "cuidado personal": "Farmacias y Perfumerías",
    "gastronomia": "Gastronomía",
    "comercios gastronomicos": "Gastronomía",
    "moda y accesorios": "Indumentaria y Shoppings",
    "electro": "Electro y Tecnología",
    "gaming": "Electro y Tecnología",
    "hogar y decoracion": "Hogar y Construcción",
    "entretenimiento": "Cines, Librerías y Ocio",
    "librerias y jugueterias": "Jugueterías",
    "bicicleterias": "Deportes y Calzado",
    "turismo": "Turismo",
    "mascotas": "Mascotas",
    "educacion": "Educación",
    "transporte": "Transporte y Movilidad",
    "transporte y movilidad": "Transporte y Movilidad",
}


def _decodificar_dias_ciudad(mascara: Any) -> str:
    """Decodifica la máscara fija de 7 posiciones LMMJVSD; devuelve '' si falta o es inválida."""
    s = str(mascara or "").strip().upper()
    if len(s) != 7:
        return ""
    activos: List[str] = []
    for idx, (letra_esperada, nombre_dia) in enumerate(_DIAS_CIUDAD_POS):
        ch = s[idx]
        if ch == letra_esperada:
            activos.append(nombre_dia)
        elif ch != "-":
            return ""
    if not activos:
        return ""
    if len(activos) == 7:
        return "Todos los días"
    return ", ".join(activos)


def _parsear_fecha_ciudad_art(valor: Any) -> str:
    """Convierte ISO UTC/offset de Banco Ciudad a fecha YYYY-MM-DD en ART (UTC-3), o '' si inválida."""
    s = str(valor or "").strip()
    if not s:
        return ""
    valida_simple = validar_fecha_iso_estricta(s)
    if valida_simple:
        return valida_simple
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        if dt.tzinfo is not None:
            dt = dt.astimezone(TZ_AR)
        return dt.strftime("%Y-%m-%d")
    except ValueError:
        return ""


def _extraer_tope_ciudad(legales: str, resumen: str = "") -> Tuple[int, str]:
    """Extrae monto de tope numérico y frecuencia de forma conservadora desde legales/resumen."""
    patron_tope = re.compile(
        r"tope(?:\s+m[aá]ximo)?(?:\s+de\s+(?:reintegro|devoluci[oó]n|descuento|ahorro))?"
        r"(?:[^.$\n]{0,60}?)\$\s*([\d.]+)",
        flags=re.IGNORECASE,
    )
    menciona_sin_tope = False
    for fuente_txt in (legales, resumen):
        txt = _limpiar_html_legales(fuente_txt, max_chars=0)
        if not txt:
            continue
        if _menciona_sin_tope(txt):
            menciona_sin_tope = True
        for m in patron_tope.finditer(txt):
            num_str = m.group(1).replace(".", "")
            if not num_str.isdigit():
                continue
            val = int(num_str)
            if es_tope_anomalo(val)[0]:
                continue
            ventana = txt[max(0, m.start() - 25) : min(len(txt), m.end() + 45)].lower()
            if "semanal" in ventana or "por semana" in ventana:
                freq = "Por semana"
            elif "por transacci" in ventana or "por compra" in ventana:
                freq = "Por transacción"
            elif "diario" in ventana or "por día" in ventana or "por dia" in ventana:
                freq = "Por día"
            else:
                freq = "Por mes"
            return val, freq
    if menciona_sin_tope:
        return 0, "Sin tope"
    return 0, ""


def _mapear_rubro_ciudad(nombre_rubro: str, comercio: str, resumen: str) -> str:
    clave = normalizar_clave(nombre_rubro)
    if clave in _MAPA_RUBROS_CIUDAD:
        return _MAPA_RUBROS_CIUDAD[clave]
    inferido = _inferir_rubro_modo(f"{comercio} {resumen}")
    if inferido != "Otros":
        return inferido
    return normalizar_rubro(nombre_rubro)


def _formatear_medios_pago_ciudad(medios_raw: Any) -> str:
    if isinstance(medios_raw, str):
        return medios_raw.strip() or "Tarjeta / Buepp / App Ciudad"
    nombres: List[str] = []
    if isinstance(medios_raw, list):
        for mp in medios_raw:
            nom = mp.get("nombre") if isinstance(mp, dict) else mp
            limpio = " ".join(str(nom or "").split()).strip()
            if not limpio:
                continue
            bonito = limpio.title() if limpio.isupper() else limpio
            if bonito not in nombres:
                nombres.append(bonito)
    return ", ".join(nombres) if nombres else "Tarjeta / Buepp / App Ciudad"


def _parsear_ciudad_directo(
    entidad: str,
    tipo_entidad: str,
    url_fuente: str,
    texto_web: str,
    hoy_iso: str = "",
) -> List[dict]:
    """Parsea el JSON estructurado devuelto por _consultar_ciudad_api al esquema estándar de promos."""
    if not texto_web or not str(texto_web).strip():
        return []
    try:
        parsed = json.loads(texto_web)
    except json.JSONDecodeError:
        return []

    if isinstance(parsed, dict):
        items = parsed.get("beneficios") or []
    elif isinstance(parsed, list):
        items = parsed
    else:
        return []

    hoy_valido = validar_fecha_iso_estricta(hoy_iso)
    url_oficial = "https://www.bancociudad.com.ar/beneficios/"
    if url_fuente and "bancociudad.com.ar" in url_fuente:
        url_oficial = url_fuente.strip()

    promos: List[dict] = []
    claves_comercio_dia = set()
    ids_vistos = set()

    for it in items:
        if not isinstance(it, dict):
            continue
        bid = it.get("id")
        if bid is not None:
            if bid in ids_vistos:
                continue
            ids_vistos.add(bid)

        raw_comercio = str(it.get("comercio_nombre") or it.get("comercio") or "").strip()
        raw_comercio = re.sub(r"\.\s*$", "", raw_comercio).strip()
        if not raw_comercio:
            continue
        comercio_limpio = limpiar_comercio(raw_comercio)

        try:
            pct = max(0, int(round(float(it.get("descuento") or 0))))
            cuotas = max(0, int(round(float(it.get("cuotas") or 0))))
        except (TypeError, ValueError):
            continue
        dos_por_uno = str(it.get("promoDosPorUno") or "").strip().upper() == "S"
        if pct <= 0 and cuotas <= 0 and not dos_por_uno:
            continue
        if pct > 100:
            continue

        fecha_inicio = _parsear_fecha_ciudad_art(it.get("fechaDesde"))
        fecha_fin = _parsear_fecha_ciudad_art(it.get("fechaHasta"))
        if hoy_valido and fecha_fin and date.fromisoformat(fecha_fin) < date.fromisoformat(hoy_valido):
            continue

        dias_semana = _decodificar_dias_ciudad(it.get("dias"))
        resumen = " ".join(str(it.get("resumen") or "").split()).strip()
        legales = _limpiar_html_legales(it.get("legales"), max_chars=1500)
        resumen_norm = normalizar_clave(resumen)

        if any(kw in resumen_norm for kw in ("haberes", "jubilados", "plan sueldo")):
            segmento = "Plan Sueldo / Jubilados"
        else:
            segmento = "Cartera General"

        # Evitar colisión en upsert cuando coexisten dos promos con nombre genérico (ej. Combustible 10% y 20%)
        clave_cd = (normalizar_clave(comercio_limpio), dias_semana)
        if clave_cd in claves_comercio_dia or (
            normalizar_clave(comercio_limpio) == "combustible" and segmento != "Cartera General"
        ):
            if segmento != "Cartera General":
                comercio_limpio = f"{comercio_limpio} (Haberes y Jubilados)"
            elif pct > 0:
                comercio_limpio = f"{comercio_limpio} ({pct}%)"
            elif cuotas > 0:
                comercio_limpio = f"{comercio_limpio} ({cuotas} cuotas)"
        claves_comercio_dia.add((normalizar_clave(comercio_limpio), dias_semana))

        sin_tope = bool(it.get("sin_tope"))
        if sin_tope:
            tope_reintegro = 0
            frecuencia_tope = "Sin tope"
        else:
            tope_reintegro, frecuencia_tope = _extraer_tope_ciudad(legales, resumen)

        nombre_rubro = str(it.get("nombreRubro") or "").strip()
        rubro = _mapear_rubro_ciudad(nombre_rubro, comercio_limpio, resumen)
        medio_pago = _formatear_medios_pago_ciudad(it.get("medios_pago"))
        vigencia_detalle = normalizar_vigencia_detalle(resumen[:280], fecha_fin)
        exclusiones = (
            legales[:280]
            if legales
            else "Verificar topes, tarjetas participantes y vigencia en el portal oficial"
        )

        promos.append({
            "entidad": entidad,
            "tipo_entidad": tipo_entidad,
            "segmento": segmento,
            "rubro": rubro,
            "comercio": comercio_limpio,
            "dias_semana": dias_semana,
            "porcentaje": pct,
            "tope_reintegro": tope_reintegro,
            "frecuencia_tope": frecuencia_tope,
            "medio_pago": medio_pago,
            "cuotas_sin_interes": cuotas,
            "vigencia_detalle": vigencia_detalle,
            "fuente": "API Banco Ciudad",
            "fecha_inicio": fecha_inicio,
            "fecha_fin": fecha_fin,
            "url_fuente": url_oficial,
            "exclusiones_criticas": exclusiones,
            "legales": legales,
            "solo_actualizar_si_no_es_modo": False,
            "promo_dos_por_uno": dos_por_uno,
        })
    return promos


def parsear_promos_con_gemini(
    entidad: str,
    tipo_entidad: str,
    url_fuente: str,
    texto_web: str,
    hoy_iso: str = "",
):
    if "modo.com.ar" in (url_fuente or ""):
        return _parsear_modo_directo(entidad, tipo_entidad, url_fuente, texto_web, hoy_iso=hoy_iso)
    if "macro.com.ar" in (url_fuente or "") or "santander.com.ar" in (url_fuente or ""):
        return _parsear_playdigital_directo(entidad, tipo_entidad, url_fuente, texto_web, hoy_iso=hoy_iso)
    if "galicia.ar" in (url_fuente or ""):
        return _parsear_galicia_directo(entidad, tipo_entidad, url_fuente, texto_web, hoy_iso)
    if "semananacion.com.ar" in (url_fuente or ""):
        return _parsear_bna_directo(entidad, tipo_entidad, url_fuente, texto_web, hoy_iso)
    if "bancociudad.com.ar" in (url_fuente or ""):
        return _parsear_ciudad_directo(entidad, tipo_entidad, url_fuente, texto_web, hoy_iso)
    if "supervielle.com.ar" in (url_fuente or ""):
        return _deserializar_supervielle_directo(entidad, tipo_entidad, url_fuente, texto_web, hoy_iso)
    if "uala.com.ar" in (url_fuente or "") or normalizar_clave(entidad) == "uala":
        return _deserializar_uala_nextjs_feed(texto_web)
    return _parsear_promos_con_gemini_lote(entidad, tipo_entidad, url_fuente, texto_web, hoy_iso)


def _rescatar_objetos_json_truncados(raw: str) -> List[dict]:
    """Extrae únicamente objetos JSON completos cerrados antes de un corte usando raw_decode."""
    if not raw:
        return []
    inicio = raw.find("[")
    if inicio < 0:
        return []
    decoder = json.JSONDecoder()
    objetos: List[dict] = []
    pos = inicio + 1
    n = len(raw)
    while pos < n:
        while pos < n and raw[pos] in " \t\r\n,":
            pos += 1
        if pos >= n or raw[pos] == "]":
            break
        try:
            obj, fin = decoder.raw_decode(raw, pos)
        except json.JSONDecodeError:
            break
        if isinstance(obj, dict):
            objetos.append(obj)
        pos = fin
    return objetos


def _llamar_claude_fallback(prompt: str, entidad: str):
    """Respaldo usando la API de Claude (sin librerías extra) cuando Gemini falla."""
    api_key = os.getenv("ANTHROPIC_API_KEY", "").strip()
    if not api_key:
        return None

    import urllib.request
    import urllib.error

    model_name = os.getenv("ANTHROPIC_MODEL", "claude-haiku-4-5-20251001").strip()
    max_tokens = 8192
    raw_max_tokens = os.getenv("ANTHROPIC_MAX_TOKENS", "").strip()
    if raw_max_tokens:
        try:
            parsed_max_tokens = int(raw_max_tokens)
            if parsed_max_tokens >= 1024:
                max_tokens = parsed_max_tokens
        except ValueError:
            pass

    prompt_claude = (
        f"{prompt.rstrip()}\n"
        "Formato obligatorio: devolvé el JSON minificado en una sola línea, "
        "sin indentación ni saltos de línea innecesarios."
    )
    url = "https://api.anthropic.com/v1/messages"
    payload = {
        "model": model_name,
        "max_tokens": max_tokens,
        "temperature": 0.1,
        "messages": [{"role": "user", "content": prompt_claude}],
    }
    headers = {
        "Content-Type": "application/json",
        "x-api-key": api_key,
        "anthropic-version": "2023-06-01",
    }

    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=90) as resp:
            body = json.loads(resp.read().decode("utf-8"))
            stop_reason = body.get("stop_reason")
            bloques = body.get("content", [])
            raw = "".join(b.get("text", "") for b in bloques if b.get("type") == "text")
            raw = raw.strip().replace("```json", "").replace("```", "").strip()
            if not raw:
                return None
            try:
                data = json.loads(raw)
            except json.JSONDecodeError as exc:
                print(
                    f"[WARN] Claude JSONDecodeError para {entidad}: {exc} | "
                    f"stop_reason={stop_reason} | len={len(raw)} | tail={repr(raw[-120:])}"
                )
                if stop_reason == "max_tokens":
                    rescatadas = _rescatar_objetos_json_truncados(raw)
                    if rescatadas:
                        print(
                            f"[WARN] Claude truncó respuesta (stop_reason=max_tokens) para {entidad}; "
                            f"rescatadas {len(rescatadas)} promos completas."
                        )
                        return rescatadas
                return None
            if stop_reason == "max_tokens":
                print(
                    f"[WARN] Claude alcanzó stop_reason=max_tokens para {entidad} "
                    f"(JSON válido, {len(data) if isinstance(data, list) else 0} items)."
                )
            return data if isinstance(data, list) else None
    except urllib.error.HTTPError as e:
        detalle = e.read().decode("utf-8", errors="ignore")
        print(f"[WARN] Claude HTTP {e.code} para {entidad}: {detalle[:200]}")
        return None
    except Exception as exc:
        print(f"[WARN] Claude falló para {entidad}: {exc}")
        return None


def _parsear_promos_con_gemini_lote(entidad: str, tipo_entidad: str, url_fuente: str, texto_web: str, hoy_iso: str) -> List[dict]:
    """Extrae promociones estructuradas usando Gemini si GEMINI_API_KEY está configurada."""
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key or not texto_web.strip():
        return []

    try:
        from google import genai
        from google.genai import types
    except ImportError:
        return []

    model_name = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip() or "gemini-3.5-flash-lite"
    rubros_prompt = ", ".join(sorted(RUBROS_VALIDOS))
    prompt = f"""Sos analista de beneficios bancarios en Argentina (fecha actual: {hoy_iso}).
Extraé únicamente promociones reales y vigentes encontradas explícitamente en el texto de {entidad}.
Devolvé EXCLUSIVAMENTE un JSON válido (lista de objetos, o [] si no hay promos con porcentaje). Si la promo aplica a un rubro o campaña (ej. Farmacias, Movilidad, Tienda BNA+), usalo como comercio; interpretá descuentos como -30% como porcentaje 30.
No inventes comercios, porcentajes ni topes que no figuren en el texto.

Campos de cada objeto:
- "segmento": string (ej. "Cartera General", "Selecta", "Jubilados y Pensionados", "Billetera Virtual")
- "rubro": string (uno de: {rubros_prompt})
- "comercio": string
- "dias_semana": string (ej. "Miércoles", "Lunes, Martes" o "Todos los días")
- "porcentaje": int (entre 1 y 100)
- "tope_reintegro": int (en pesos argentinos, 0 si no figura)
- "frecuencia_tope": string ("Por mes", "Por semana", "Por transacción" o "Por día")
- "medio_pago": string
- "cuotas_sin_interes": int (0 si no aplica)
- "vigencia_detalle": string (condiciones adicionales de vigencia; dejar "" si no hay condiciones extra, sin repetir fecha_fin)
- "fecha_fin": string en formato YYYY-MM-DD (o "" si no figura)

Texto extraído:
{texto_web[:4000]}"""

    import time
    data = None
    client = genai.Client(api_key=api_key)
    for intento in range(4):
        try:
            resp = client.models.generate_content(
                model=model_name,
                contents=prompt,
                config=types.GenerateContentConfig(
                    temperature=0.1,
                    max_output_tokens=8192,
                    response_mime_type="application/json",
                ),
            )
            raw = (resp.text or "").strip().replace("```json", "").replace("```", "").strip()
            if not raw:
                return []
            data = json.loads(raw)
            if not isinstance(data, list):
                return []
            break
        except Exception as exc:
            err_txt = str(exc)
            if intento < 3 and ("503" in err_txt or "429" in err_txt or "UNAVAILABLE" in err_txt):
                espera = 4 * (intento + 1)
                print(f"[INFO] Gemini ocupado para {entidad} (intento {intento+1}/4), reintentando en {espera}s...")
                time.sleep(espera)
                continue
            print(f"[WARN] Gemini no pudo parsear {entidad}: {exc}")
            if os.getenv("ANTHROPIC_API_KEY", "").strip():
                print(f"[INFO] Activando fallback a Claude para {entidad}...")
                data = _llamar_claude_fallback(prompt, entidad)
            break
    if not data:
        return []

    validas: List[dict] = []
    for item in data:
        if not isinstance(item, dict):
            continue
        comercio = limpiar_comercio(str(item.get("comercio") or ""))
        try:
            porcentaje = abs(int(round(float(item.get("porcentaje") or 0))))
            tope = max(0, int(round(float(item.get("tope_reintegro") or 0))))
            cuotas = max(0, int(round(float(item.get("cuotas_sin_interes") or 0))))
        except (TypeError, ValueError):
            continue

        if not comercio or len(comercio) < 2 or porcentaje <= 0 or porcentaje > 80:
            continue

        fecha_fin = (
            validar_fecha_iso_estricta(item.get("fecha_fin"))
            or extraer_fecha_fin_desde_texto(item.get("vigencia_detalle"))
        )
        hoy_valido = validar_fecha_iso_estricta(hoy_iso)
        if hoy_valido and fecha_fin and date.fromisoformat(fecha_fin) < date.fromisoformat(hoy_valido):
            continue

        validas.append({
            "entidad": entidad,
            "tipo_entidad": tipo_entidad,
            "segmento": str(item.get("segmento") or "Cartera General").strip() or "Cartera General",
            "rubro": normalizar_rubro(str(item.get("rubro") or "Otros")),
            "comercio": comercio,
            "porcentaje": porcentaje,
            "tope_reintegro": tope,
            "frecuencia_tope": str(item.get("frecuencia_tope") or "Por mes").strip() or "Por mes",
            "dias_semana": normalizar_dias(item.get("dias_semana")),
            "medio_pago": str(item.get("medio_pago") or "QR MODO / Tarjeta").strip() or "QR MODO / Tarjeta",
            "cuotas_sin_interes": cuotas,
            "vigencia_detalle": normalizar_vigencia_detalle(item.get("vigencia_detalle"), fecha_fin),
            "fuente": "Actualización Automática Gemini",
            "fecha_fin": fecha_fin,
            "url_fuente": resolver_url_fuente(entidad, item.get("url_fuente"), url_fuente),
            "exclusiones_criticas": "Verificar topes, tarjetas participantes y vigencia en el portal oficial",
            "solo_actualizar_si_no_es_modo": False,
        })
    return validas


# ---------------------------------------------------------------------------
# Sincronización y mantenimiento directo en Turso
# ---------------------------------------------------------------------------

def _ejecutar_en_lotes(
    pipeline_url: str,
    auth_token: str,
    stmts: Sequence[Tuple[str, Sequence[Any]]],
) -> None:
    if not stmts:
        return
    for inicio in range(0, len(stmts), BATCH_SIZE):
        lote = list(stmts[inicio : inicio + BATCH_SIZE])
        transaccion: List[Tuple[str, Sequence[Any]]] = [("BEGIN", ())] + lote + [("COMMIT", ())]
        turso_execute_pipeline(pipeline_url, auth_token, transaccion)


def _es_fila_curada(row: dict) -> bool:
    return str(row.get("clave_externa") or "").strip().lower().startswith("curada:")


def _es_fila_en_revision(row: dict) -> bool:
    estado = normalizar_clave(str(row.get("estado_auditoria") or ""))
    return int(row.get("en_revision") or 0) == 1 or estado == "en revision"


def _elegir_rubro_en_update(
    rubro_existente: str,
    rubro_nuevo: str,
    comercio: str,
) -> str:
    """
    Decide el rubro a persistir en UPDATE de una fila existente:
    - Completa 'Otros' cuando llega un rubro específico.
    - Corrige filas históricas mal etiquetadas como 'Supermercados' (ej. MODO Samsung
      o Shoppings adheridos) cuando el comercio corresponde inequívocamente a otro rubro.
    """
    ex = str(rubro_existente or "").strip() or "Otros"
    nv = str(rubro_nuevo or "").strip() or "Otros"
    if ex == "Otros" and nv != "Otros":
        return nv
    if ex.lower() == "supermercados" and nv not in ("Otros", "Supermercados"):
        rubro_inf = _inferir_rubro_modo(comercio)
        if rubro_inf not in ("Otros", "Supermercados"):
            return nv
        saneada, _ = sanear_promo_antes_de_turso({"comercio": comercio, "rubro": "Supermercados"})
        if str(saneada.get("rubro") or "") not in ("", "Otros", "Supermercados"):
            return nv
    return ex


def _es_fila_compatible_en_match(
    row: dict,
    clave_ext: str,
    seg_in_norm: str,
    validar_segmento: bool,
    es_solo_cuotas: Optional[bool] = None,
) -> bool:
    """
    Valida si una fila existente es compatible por clave_externa, segmento y tipo de
    beneficio (descuento vs solo cuotas sin interés) para un match sin colisionar entre
    niveles/paquetes o fichas distintas ni bloquear altas nuevas por en_revision=1.
    """
    row_clave_ext = str(row.get("clave_externa") or "").strip()
    if clave_ext and row_clave_ext and clave_ext != row_clave_ext:
        return False
    if clave_ext and _es_fila_en_revision(row) and row_clave_ext != clave_ext:
        return False
    if es_solo_cuotas is not None and not clave_ext:
        if _es_promo_solo_cuotas_sin_interes(row) != bool(es_solo_cuotas):
            return False
    if validar_segmento:
        es_gen_in = seg_in_norm in _SEGMENTOS_GENERALES_NORM
        seg_row_norm = normalizar_clave(row.get("segmento") or "")
        es_gen_row = seg_row_norm in _SEGMENTOS_GENERALES_NORM
        if es_gen_in != es_gen_row:
            return False
        if not es_gen_in and seg_in_norm != seg_row_norm:
            return False
    return True


def _buscar_promo_existente(
    existentes: List[dict],
    entidad: str,
    comercio: str,
    clave_externa: str = "",
    segmento: str = "",
    es_solo_cuotas: Optional[bool] = None,
) -> Optional[dict]:
    clave_ext = str(clave_externa or "").strip()
    es_entrante_curada = clave_ext.lower().startswith("curada:")
    if clave_ext:
        for row in existentes:
            if int(row.get("activa") or 0) != 1:
                continue
            if str(row.get("estado_auditoria") or "Verificada") == "Vencida":
                continue
            if str(row.get("clave_externa") or "").strip() == clave_ext:
                return row

    ent_n = normalizar_clave(entidad)
    com_completo = normalizar_clave(comercio)
    com_base = normalizar_clave(comercio.split("/")[0])
    if not com_completo and not com_base:
        return None

    validar_segmento = bool(str(segmento or "").strip())
    seg_in_norm = normalizar_clave(segmento)

    for row in existentes:
        if int(row.get("activa") or 0) != 1:
            continue
        if str(row.get("estado_auditoria") or "Verificada") == "Vencida":
            continue
        if not es_entrante_curada and _es_fila_curada(row):
            continue
        if not _es_fila_compatible_en_match(row, clave_ext, seg_in_norm, validar_segmento, es_solo_cuotas=es_solo_cuotas):
            continue
        row_ent = normalizar_clave(row.get("entidad", ""))
        row_com = normalizar_clave(row.get("comercio", ""))
        if ent_n in row_ent and com_completo == row_com:
            return row

    for row in existentes:
        if int(row.get("activa") or 0) != 1:
            continue
        if str(row.get("estado_auditoria") or "Verificada") == "Vencida":
            continue
        if not es_entrante_curada and _es_fila_curada(row):
            continue
        if not _es_fila_compatible_en_match(row, clave_ext, seg_in_norm, validar_segmento, es_solo_cuotas=es_solo_cuotas):
            continue
        row_ent = normalizar_clave(row.get("entidad", ""))
        row_com = normalizar_clave(row.get("comercio", ""))
        if ent_n in row_ent and com_base == row_com:
            return row

    for row in existentes:
        if int(row.get("activa") or 0) != 1:
            continue
        if str(row.get("estado_auditoria") or "Verificada") == "Vencida":
            continue
        if not es_entrante_curada and _es_fila_curada(row):
            continue
        if not _es_fila_compatible_en_match(row, clave_ext, seg_in_norm, validar_segmento, es_solo_cuotas=es_solo_cuotas):
            continue
        row_ent = normalizar_clave(row.get("entidad", ""))
        row_com = normalizar_clave(row.get("comercio", ""))
        if clave_ext and "/" in str(row.get("comercio") or ""):
            if _extraer_comercios_agrupados(str(row.get("comercio") or ""))[0]:
                continue
        if ent_n in row_ent and com_base in row_com:
            return row
    return None


def limpiar_cache_render(cache_clear_url: str) -> bool:
    """Dispara POST /cache/clear en Render (con reintentos por posible cold start)."""
    intentos = 3
    for intento in range(1, intentos + 1):
        try:
            resp = requests.post(cache_clear_url, timeout=45.0)
            if 200 <= resp.status_code < 300:
                print(f"[OK] Caché de Render limpiado: POST {cache_clear_url} -> HTTP {resp.status_code} ({resp.text.strip()})")
                return True
            print(f"[WARN] Intento {intento}/{intentos} en {cache_clear_url}: HTTP {resp.status_code} ({resp.text[:200]})")
        except requests.RequestException as exc:
            print(f"[WARN] Intento {intento}/{intentos} fallido al limpiar caché en Render: {exc}")

        if intento < intentos:
            time.sleep(5)

    print("[WARN] No se pudo limpiar el caché de Render tras los reintentos (expirará por TTL de 10 min).")
    return False


# ---------------------------------------------------------------------------
# Validaciones de integridad y notificaciones por Telegram
# ---------------------------------------------------------------------------

def asegurar_columnas_promociones_turso(pipeline_url: str, auth_token: str) -> None:
    """Agrega de forma segura columnas de reportes y trazabilidad en promociones si no existen."""
    cols = turso_query(pipeline_url, auth_token, "PRAGMA table_info(promociones)")
    existentes = {str(c.get("name") or "").lower() for c in cols}
    for col_name, ddl in (
        ("reportes", "ALTER TABLE promociones ADD COLUMN reportes INTEGER DEFAULT 0"),
        ("en_revision", "ALTER TABLE promociones ADD COLUMN en_revision INTEGER DEFAULT 0"),
        ("ultima_verificacion", "ALTER TABLE promociones ADD COLUMN ultima_verificacion TEXT DEFAULT ''"),
        ("url_fuente", "ALTER TABLE promociones ADD COLUMN url_fuente TEXT DEFAULT ''"),
        ("clave_externa", "ALTER TABLE promociones ADD COLUMN clave_externa TEXT DEFAULT ''"),
        ("url_fuente_es_generica", "ALTER TABLE promociones ADD COLUMN url_fuente_es_generica INTEGER DEFAULT 0"),
        ("url_comercio_oficial", "ALTER TABLE promociones ADD COLUMN url_comercio_oficial TEXT DEFAULT ''"),
        ("exclusiones_tags", "ALTER TABLE promociones ADD COLUMN exclusiones_tags TEXT DEFAULT ''"),
        ("exclusiones_habituales_super", "ALTER TABLE promociones ADD COLUMN exclusiones_habituales_super INTEGER DEFAULT 0"),
        ("exclusiones_habituales_texto", "ALTER TABLE promociones ADD COLUMN exclusiones_habituales_texto TEXT DEFAULT ''"),
    ):
        if col_name not in existentes:
            try:
                turso_execute_pipeline(pipeline_url, auth_token, [(ddl, ())])
            except RuntimeError as exc:
                if "duplicate column name" not in str(exc).lower():
                    raise


def asegurar_columnas_reportes_turso(pipeline_url: str, auth_token: str) -> None:
    """Alias retrocompatible que asegura columnas de reportes y trazabilidad en promociones."""
    asegurar_columnas_promociones_turso(pipeline_url, auth_token)


def consultar_conteos_vigentes_turso(
    pipeline_url: str,
    auth_token: str,
) -> Tuple[Dict[str, int], Dict[str, int], int]:
    """Consulta en Turso cuántas promociones vigentes tiene cada entidad y cada fuente."""
    resultados = turso_execute_pipeline(
        pipeline_url,
        auth_token,
        [
            (
                "SELECT entidad, COUNT(*) AS total "
                "FROM promociones "
                "WHERE activa = 1 AND COALESCE(estado_auditoria, 'Verificada') != 'Vencida' "
                "GROUP BY entidad",
                (),
            ),
            (
                "SELECT fuente, COUNT(*) AS total "
                "FROM promociones "
                "WHERE activa = 1 AND COALESCE(estado_auditoria, 'Verificada') != 'Vencida' "
                "GROUP BY fuente",
                (),
            ),
            (
                "SELECT COUNT(*) AS total "
                "FROM promociones "
                "WHERE activa = 1 AND COALESCE(estado_auditoria, 'Verificada') != 'Vencida'",
                (),
            ),
        ],
    )

    por_entidad: Dict[str, int] = {}
    for row in (resultados[0] if len(resultados) > 0 else []):
        clave = normalizar_clave(str(row.get("entidad") or ""))
        if clave:
            por_entidad[clave] = por_entidad.get(clave, 0) + int(row.get("total") or 0)

    por_fuente: Dict[str, int] = {}
    for row in (resultados[1] if len(resultados) > 1 else []):
        clave = normalizar_clave(str(row.get("fuente") or ""))
        if clave:
            por_fuente[clave] = por_fuente.get(clave, 0) + int(row.get("total") or 0)

    total_vigentes = int(resultados[2][0]["total"]) if len(resultados) > 2 and resultados[2] else sum(por_entidad.values())
    return por_entidad, por_fuente, total_vigentes


def validar_integridad_fuente(
    nombre_fuente: str,
    cantidad_nueva: int,
    cantidad_actual_turso: int,
    error_scraping: str = "",
) -> Tuple[bool, Optional[str]]:
    """
    Valida que el scraping de una fuente no devuelva 0 registros ni caiga más de un 50%
    respecto a las promociones vigentes guardadas en Turso para esa fuente/entidad.
    """
    if error_scraping:
        return (
            False,
            f"{nombre_fuente}: error en scraping ({error_scraping}) — "
            f"fuente omitida (se conservan {cantidad_actual_turso} vigentes en Turso)",
        )

    if cantidad_nueva <= 0:
        return (
            False,
            f"{nombre_fuente}: devolvió 0 registros "
            f"(Turso tiene {cantidad_actual_turso} vigentes) — fuente omitida (se conservan vigentes)",
        )

    if cantidad_actual_turso > 0:
        caida_ratio = (cantidad_actual_turso - cantidad_nueva) / cantidad_actual_turso
        if caida_ratio > UMBRAL_CAIDA_MAXIMA:
            caida_pct = caida_ratio * 100.0
            return (
                False,
                f"{nombre_fuente}: caída anormal del {caida_pct:.1f}% "
                f"({cantidad_nueva} vs {cantidad_actual_turso} vigentes en Turso) — fuente omitida",
            )

    return True, None


def enviar_notificacion_telegram(mensaje: str) -> bool:
    """Envía un mensaje por la API de Telegram si TELEGRAM_BOT_TOKEN y TELEGRAM_CHAT_ID están configurados."""
    bot_token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not bot_token or not chat_id:
        print("[INFO] Telegram no configurado (faltan TELEGRAM_BOT_TOKEN o TELEGRAM_CHAT_ID); se omite notificación.")
        return False

    url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    texto_seguro = mensaje[:4000]
    try:
        resp = requests.post(
            url,
            json={"chat_id": chat_id, "text": texto_seguro},
            timeout=HTTP_TIMEOUT_SECONDS,
        )
        if 200 <= resp.status_code < 300:
            print("[OK] Notificación enviada por Telegram.")
            return True
        print(f"[WARN] Telegram respondió HTTP {resp.status_code}: {resp.text[:200]}")
        return False
    except requests.RequestException as exc:
        print(f"[WARN] No se pudo enviar notificación por Telegram: {exc}")
        return False


PROMOS_CURADAS_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)),
    "promos_curadas.json",
)

ENTIDADES_COBERTURA_ESTACIONAL = (
    "Banco Macro",
    "Banco Santander",
    "Banco Galicia",
    "Banco Ciudad",
    "Banco Nación",
    "Banco Supervielle",
    "MODO",
    "Cuenta DNI",
)

CALENDARIO_ESTACIONAL = {
    "Vuelta a Clases": {
        "mes_inicio": 2,
        "dia_inicio": 10,
        "mes_fin": 3,
        "dia_fin": 10,
        "rubros": ["Librería", "Indumentaria y Calzado", "Electro y Tecnología"],
    },
    "Navidad": {
        "mes": 12,
        "dia_inicio": 10,
        "dia_fin": 24,
        "rubros": ["Jugueterías", "Indumentaria y Calzado", "Electro y Tecnología"],
    },
    "Día de la Madre": {
        "mes": 10,
        "dia_inicio": 1,
        "dia_fin": 20,
        "rubros": ["Indumentaria y Calzado", "Farmacias y Perfumerías", "Gastronomía"],
    },
    "Día del Niño": {
        "mes": 8,
        "dia_inicio": 1,
        "dia_fin": 20,
        "rubros": ["Jugueterías", "Indumentaria y Calzado", "Cines, Librerías y Ocio"],
    },
    "Día del Padre": {
        "mes": 6,
        "dia_inicio": 1,
        "dia_fin": 20,
        "rubros": ["Indumentaria y Calzado", "Electro y Tecnología", "Gastronomía"],
    },
}

_RUBROS_EQUIVALENTES_ESTACIONAL = {
    "Indumentaria y Calzado": (
        "Indumentaria y Calzado",
        "Indumentaria y Shoppings",
        "Deportes y Calzado",
        "Indumentaria",
        "Shoppings",
        "Calzado",
    ),
    "Jugueterías": (
        "Jugueterías",
        "Jugueteria",
        "Jugueterias",
    ),
    "Librería": (
        "Librería",
        "Librerias",
        "Cines, Librerías y Ocio",
        "Educación",
    ),
    "Electro y Tecnología": (
        "Electro y Tecnología",
        "Electrodomésticos",
        "Tecnología",
    ),
    "Farmacias y Perfumerías": (
        "Farmacias y Perfumerías",
        "Farmacias",
        "Perfumerías",
    ),
    "Cines, Librerías y Ocio": (
        "Cines, Librerías y Ocio",
        "Cine",
        "Librería",
    ),
}


def _fecha_en_ventana_estacional(hoy: datetime, cfg: dict) -> bool:
    m_ini = int(cfg.get("mes_inicio", cfg.get("mes", 0)))
    m_fin = int(cfg.get("mes_fin", cfg.get("mes", 0)))
    d_ini = int(cfg.get("dia_inicio", 1))
    d_fin = int(cfg.get("dia_fin", 31))
    if not m_ini or not m_fin:
        return False
    return (m_ini, d_ini) <= (hoy.month, hoy.day) <= (m_fin, d_fin)


def _cargar_promos_curadas(ruta: Optional[str] = None) -> List[dict]:
    ruta_efectiva = PROMOS_CURADAS_PATH if ruta is None else ruta
    if not ruta_efectiva or not os.path.isfile(ruta_efectiva):
        return []
    try:
        with open(ruta_efectiva, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if isinstance(data, list):
            return [item for item in data if isinstance(item, dict)]
        if isinstance(data, dict) and isinstance(data.get("promos"), list):
            return [item for item in data["promos"] if isinstance(item, dict)]
        print(f"[WARN] Formato inesperado en {ruta_efectiva}; se omite sincronización de promos curadas.")
        return []
    except Exception as exc:
        print(f"[WARN] No se pudo leer {ruta_efectiva}: {exc}")
        return []


ESTADOS_AUDITORIA_VALIDOS = {
    "Verificada",
    "Verificada_parcial",
    "Pendiente_verificacion",
    "En revisión",
    "Vencida",
}


def validar_promo_curada(
    raw: dict,
    claves_vistas: set,
    hoy_iso: str = "",
) -> Tuple[bool, str]:
    """
    Valida el esquema estricto de una entrada de promos_curadas.json:
    clave_externa única, entidad, comercio, rubro válido en RUBROS_VALIDOS,
    fecha_fin (o marca explícita de vigencia), fuente y estado_auditoria.
    """
    if not isinstance(raw, dict):
        return False, "registro no es dict"
    clave_ext = str(raw.get("clave_externa") or "").strip()
    if not clave_ext:
        return False, "falta clave_externa"
    if clave_ext in claves_vistas:
        return False, f"clave_externa duplicada ({clave_ext})"
    if "YYYY-MM-DD" in clave_ext:
        return False, f"clave_externa con placeholder ({clave_ext})"

    entidad = " ".join(str(raw.get("entidad") or "").split()).strip()
    comercio = " ".join(str(raw.get("comercio") or "").split()).strip()
    if not entidad or not comercio:
        return False, f"{clave_ext}: falta entidad o comercio"
    if "COMPLETAR" in comercio.upper() or "COMPLETAR" in str(raw.get("vigencia_detalle") or "").upper():
        return False, f"{clave_ext}: contiene placeholder COMPLETAR"

    rubro_raw = " ".join(str(raw.get("rubro") or "").split()).strip()
    rubro_norm = normalizar_rubro(rubro_raw)
    if not rubro_raw or (rubro_norm == "Otros" and normalizar_clave(rubro_raw) != "otros"):
        return False, f"{clave_ext}: rubro inválido ({rubro_raw!r})"

    fecha_fin = validar_fecha_iso_estricta(raw.get("fecha_fin"))
    vigencia_explicita = bool(raw.get("vigencia_indefinida")) or bool(str(raw.get("vigencia_tipo") or "").strip())
    if not fecha_fin and not vigencia_explicita:
        return False, f"{clave_ext}: falta fecha_fin válida o marca explícita de vigencia"
    if hoy_iso and fecha_fin and fecha_fin < hoy_iso:
        return False, f"{clave_ext}: vencida ({fecha_fin} < {hoy_iso})"

    fuente = str(raw.get("fuente") or "").strip()
    if not fuente:
        return False, f"{clave_ext}: falta fuente"

    estado = str(raw.get("estado_auditoria") or "").strip()
    if estado not in ESTADOS_AUDITORIA_VALIDOS:
        return False, f"{clave_ext}: estado_auditoria inválido ({estado!r})"

    return True, ""


def _puntaje_calidad_promo(pm: dict) -> Tuple[int, int, int, int, int, int]:
    """Puntúa calidad/completitud de una promo candidata para deduplicación inteligente."""
    clave_ext = str(pm.get("clave_externa") or "").strip().lower()
    es_curada = 1 if clave_ext.startswith("curada:") else 0
    fuente = str(pm.get("fuente") or "").strip()
    es_api_oficial = 1 if fuente.startswith(("API ", "Portal ")) and fuente != "API Pública MODO" else 0
    tiene_fecha = 1 if validar_fecha_iso_estricta(pm.get("fecha_fin")) else 0
    tiene_tope = 1 if int(round(float(pm.get("tope_reintegro") or 0))) > 0 else 0
    url_especifica = 0 if pm.get("url_fuente_es_generica") else 1
    len_vig = len(str(pm.get("vigencia_detalle") or "").strip())
    return (es_curada, es_api_oficial, tiene_fecha, tiene_tope, url_especifica, len_vig)


def deduplicar_candidatas_inteligente(candidatas: Sequence[dict]) -> List[dict]:
    """
    Deduplica candidatas por entidad + comercio normalizado + segmento + ventana de vigencia
    (días + fecha_fin) conservando siempre la versión con mayor calidad/completitud.
    """
    mejor_por_clave: Dict[Tuple[str, str, str, str, str], dict] = {}
    orden: List[Tuple[str, str, str, str, str]] = []

    for pm in candidatas:
        if not isinstance(pm, dict):
            continue
        clave_ext = str(pm.get("clave_externa") or "").strip()
        ent_n = normalizar_clave(str(pm.get("entidad") or ""))
        com_n = normalizar_clave(str(pm.get("comercio") or ""))
        if not ent_n or not com_n:
            continue
        seg_n = normalizar_clave(str(pm.get("segmento") or "Cartera General"))
        dias_n = normalizar_clave(str(pm.get("dias_semana") or "Todos los días"))
        fecha_n = validar_fecha_iso_estricta(pm.get("fecha_fin")) or ""
        clave_dedup = (
            ("ext", clave_ext, "", "", "")
            if clave_ext
            else (ent_n, com_n, seg_n, dias_n, fecha_n)
        )
        prev = mejor_por_clave.get(clave_dedup)
        if prev is None:
            mejor_por_clave[clave_dedup] = pm
            orden.append(clave_dedup)
        elif _puntaje_calidad_promo(pm) > _puntaje_calidad_promo(prev):
            mejor_por_clave[clave_dedup] = pm

    return [mejor_por_clave[k] for k in orden]


def evaluar_veracidad_promo(pm: dict, hoy_iso: str = "") -> Tuple[str, List[str]]:
    """
    Chequeo de integridad/veracidad previo a publicar en Turso ('cero humo').
    Marca como 'Pendiente_verificacion' promos con % fuera de rango, topes imposibles,
    fecha_fin vencida o sin fuente trazable (salvo filas curada:% validadas).
    """
    clave_ext = str(pm.get("clave_externa") or "").strip().lower()
    if clave_ext.startswith("curada:"):
        return str(pm.get("estado_auditoria") or "Verificada"), []

    motivos: List[str] = []
    rubro_l = normalizar_clave(str(pm.get("rubro") or ""))
    es_cine_2x1 = "cine" in rubro_l or any(
        k in str(pm.get("vigencia_detalle") or "").lower() for k in _PALABRAS_CINE_2X1
    )

    try:
        pct = float(pm.get("porcentaje") or 0)
    except (TypeError, ValueError):
        pct = -1.0
    try:
        cuotas = int(pm.get("cuotas_sin_interes") or 0)
    except (TypeError, ValueError):
        cuotas = -1
    try:
        tope = float(pm.get("tope_reintegro") or 0)
    except (TypeError, ValueError):
        tope = -1.0

    es_solo_cuotas = _es_promo_solo_cuotas_sin_interes(pm)
    max_pct_permitido = 100.0 if es_cine_2x1 else 80.0
    if pct < 0 or pct > max_pct_permitido:
        motivos.append(f"pct_fuera_de_rango:{pct}")
    if pct == 0 and cuotas <= 0 and not es_solo_cuotas:
        motivos.append("sin_porcentaje_ni_cuotas")
    tope_anom, motivo_tope_anom = es_tope_anomalo(tope)
    if tope_anom:
        if motivo_tope_anom.startswith("tope_parece_anio:"):
            motivos.append(f"tope_anomalo:{motivo_tope_anom}")
        else:
            motivos.append(f"tope_imposible:{tope}")

    pct_vig_ok, motivo_pct_vig, _ = validar_porcentaje_vs_vigencia_detalle(pm)
    if not pct_vig_ok and motivo_pct_vig:
        motivos.append(motivo_pct_vig)

    fecha_raw = str(pm.get("fecha_fin") or "").strip()
    fecha_iso = validar_fecha_iso_estricta(fecha_raw)
    if fecha_raw and not fecha_iso:
        motivos.append(f"fecha_fin_invalida:{fecha_raw}")
    elif hoy_iso and fecha_iso and fecha_iso < hoy_iso:
        motivos.append(f"fecha_fin_vencida:{fecha_iso}")

    fuente = str(pm.get("fuente") or "").strip()
    url_fuente = str(pm.get("url_fuente") or "").strip()
    if not fuente or not url_fuente.startswith(("http://", "https://")):
        motivos.append("sin_fuente_trazable")

    if motivos:
        return "Pendiente_verificacion", motivos
    estado_prev = str(pm.get("estado_auditoria") or "").strip()
    freq_norm = str(pm.get("frecuencia_tope") or "").strip().lower()
    sin_tope_explicito = tope == 0 and (
        freq_norm == "sin tope" or _menciona_sin_tope(pm.get("vigencia_detalle"))
    )
    if estado_prev == "Verificada_parcial" and fecha_iso and (sin_tope_explicito or es_solo_cuotas):
        return "Verificada", []
    if estado_prev in {"Verificada_parcial", "Pendiente_verificacion"}:
        return estado_prev, []
    return "Verificada", []


def _construir_stmts_promos_curadas(
    promos_curadas: Sequence[dict],
    existentes: Sequence[dict],
    hoy_iso: str,
    ahora_str: str,
    ids_actualizados: set,
) -> Tuple[List[Tuple[str, Sequence[Any]]], int, int]:
    """
    Construye sentencias UPSERT por clave_externa para promos curadas vigentes
    y validadas (esquema estricto), garantizando activa = 1 y estado_auditoria protegido.
    """
    existentes_por_clave: Dict[str, dict] = {}
    for row in existentes:
        clave = str(row.get("clave_externa") or "").strip()
        if clave and clave not in existentes_por_clave:
            existentes_por_clave[clave] = row

    stmts: List[Tuple[str, Sequence[Any]]] = []
    curadas_upd = 0
    curadas_ins = 0
    claves_vistas: set = set()

    for raw in promos_curadas:
        valida, motivo_err = validar_promo_curada(raw, claves_vistas=claves_vistas, hoy_iso=hoy_iso)
        if not valida:
            if "vencida" not in motivo_err:
                print(f"[WARN] Promo curada omitida por esquema inválido: {motivo_err}")
            continue
        clave_ext = str(raw.get("clave_externa") or "").strip()
        fecha_fin = validar_fecha_iso_estricta(raw.get("fecha_fin"))
        entidad = " ".join(str(raw.get("entidad") or "").split()).strip()
        comercio = " ".join(str(raw.get("comercio") or "").split()).strip()

        claves_vistas.add(clave_ext)
        tipo_entidad = str(raw.get("tipo_entidad") or "").strip() or inferir_tipo_entidad(entidad)
        segmento = str(raw.get("segmento") or "General").strip() or "General"
        rubro = normalizar_rubro(str(raw.get("rubro") or "Otros"))
        dias_semana = str(raw.get("dias_semana") or "Todos").strip() or "Todos"
        porcentaje = int(round(float(raw.get("porcentaje") or 0)))
        tope_reintegro = max(0, int(round(float(raw.get("tope_reintegro") or 0))))
        frecuencia_tope = str(raw.get("frecuencia_tope") or "Por mes").strip() or "Por mes"
        medio_pago = str(raw.get("medio_pago") or "QR MODO / Tarjeta").strip() or "QR MODO / Tarjeta"
        cuotas_sin_interes = max(0, int(round(float(raw.get("cuotas_sin_interes") or 0))))
        vigencia_detalle = " ".join(str(raw.get("vigencia_detalle") or "").split()).strip()
        fuente = str(raw.get("fuente") or "curada").strip() or "curada"
        estado_auditoria_curada = str(raw.get("estado_auditoria") or "Verificada").strip() or "Verificada"
        exclusiones_criticas = (
            str(raw.get("exclusiones_criticas") or "").strip()
            or "Verificar topes, tarjetas participantes y vigencia en el portal oficial"
        )
        url_fuente = resolver_url_fuente(entidad, raw.get("url_fuente"))
        url_es_generica = es_url_fuente_generica(url_fuente, entidad)
        url_comercio = (
            str(raw.get("url_comercio_oficial") or "").strip()
            or (resolver_dominio_oficial_comercio(comercio) if url_es_generica else "")
        )
        excl_tags, excl_hab_super, excl_hab_texto = resolver_exclusiones_promo(
            raw,
            rubro_override=rubro,
        )
        estado_acum = normalizar_estado_acumulable(raw.get("estado_acumulable"), entidad=entidad)
        detalle_acum = (
            " ".join(str(raw.get("detalle_acumulable") or "").split()).strip()
            or (
                "Acumula con promociones bancarias vigentes pagando con QR MODO"
                if entidad.upper() == "MODO"
                else DETALLE_ACUMULABLE_DEFAULT
            )
        )

        existente = existentes_por_clave.get(clave_ext)
        if existente is not None:
            pid = existente["id"]
            if _es_fila_en_revision(existente):
                ids_actualizados.add(pid)
                continue
            ids_actualizados.add(pid)
            stmts.append((
                """
                UPDATE promociones
                SET entidad = ?,
                    tipo_entidad = ?,
                    segmento = ?,
                    rubro = ?,
                    comercio = ?,
                    dias_semana = ?,
                    porcentaje = ?,
                    tope_reintegro = ?,
                    frecuencia_tope = ?,
                    medio_pago = ?,
                    cuotas_sin_interes = ?,
                    vigencia_detalle = ?,
                    fuente = ?,
                    fecha_fin = ?,
                    ultima_actualizacion = ?,
                    ultima_verificacion = ?,
                    url_fuente = ?,
                    clave_externa = ?,
                    url_fuente_es_generica = ?,
                    url_comercio_oficial = ?,
                    exclusiones_tags = ?,
                    exclusiones_habituales_super = ?,
                    exclusiones_habituales_texto = ?,
                    estado_auditoria = 'Verificada',
                    activa = 1
                WHERE id = ? AND COALESCE(en_revision, 0) = 0
                """,
                (
                    entidad,
                    tipo_entidad,
                    segmento,
                    rubro,
                    comercio,
                    dias_semana,
                    porcentaje,
                    tope_reintegro,
                    frecuencia_tope,
                    medio_pago,
                    cuotas_sin_interes,
                    vigencia_detalle,
                    fuente,
                    fecha_fin,
                    hoy_iso,
                    ahora_str,
                    url_fuente,
                    clave_ext,
                    1 if url_es_generica else 0,
                    url_comercio,
                    serializar_exclusiones_tags(excl_tags),
                    1 if excl_hab_super else 0,
                    excl_hab_texto,
                    pid,
                ),
            ))
            curadas_upd += 1
        else:
            stmts.append((
                """
                INSERT INTO promociones (
                    entidad, tipo_entidad, segmento, rubro, comercio, dias_semana,
                    porcentaje, tope_reintegro, frecuencia_tope, medio_pago,
                    cuotas_sin_interes, vigencia_detalle, fuente, activa,
                    ultima_actualizacion, ultima_verificacion, zona_geografica, estado_acumulable,
                    detalle_acumulable, canal_valido, rail_pago, exclusiones_criticas,
                    demora_acreditacion, url_fuente, fecha_fin, estado_auditoria, reportes_count,
                    clave_externa, url_fuente_es_generica, url_comercio_oficial,
                    exclusiones_tags, exclusiones_habituales_super, exclusiones_habituales_texto
                ) VALUES (
                    ?, ?, ?, ?, ?, ?,
                    ?, ?, ?, ?,
                    ?, ?, ?, 1,
                    ?, ?, 'Todo el país', ?,
                    ?, 'Presencial y tienda online oficial', ?, ?,
                    'En resumen o en cuenta según condiciones', ?, ?, 'Verificada', 0,
                    ?, ?, ?,
                    ?, ?, ?
                )
                """,
                (
                    entidad,
                    tipo_entidad,
                    segmento,
                    rubro,
                    comercio,
                    dias_semana,
                    porcentaje,
                    tope_reintegro,
                    frecuencia_tope,
                    medio_pago,
                    cuotas_sin_interes,
                    vigencia_detalle,
                    fuente,
                    hoy_iso,
                    ahora_str,
                    estado_acum,
                    detalle_acum,
                    medio_pago,
                    exclusiones_criticas,
                    url_fuente,
                    fecha_fin,
                    clave_ext,
                    1 if url_es_generica else 0,
                    url_comercio,
                    serializar_exclusiones_tags(excl_tags),
                    1 if excl_hab_super else 0,
                    excl_hab_texto,
                ),
            ))
            curadas_ins += 1

    return stmts, curadas_upd, curadas_ins


def verificar_cobertura_estacional(
    pipeline_url: str,
    auth_token: str,
    hoy: datetime,
    hoy_iso: str,
) -> List[str]:
    """
    Si hoy cae en una ventana de CALENDARIO_ESTACIONAL, consulta Turso y alerta
    (por log y Telegram si está configurado) cuando alguna entidad principal tiene
    0 promos activas y vigentes en un rubro crítico.
    """
    ventanas_activas = [
        (evento, cfg)
        for evento, cfg in CALENDARIO_ESTACIONAL.items()
        if _fecha_en_ventana_estacional(hoy, cfg)
    ]
    if not ventanas_activas:
        return []

    filas = turso_query(
        pipeline_url,
        auth_token,
        "SELECT entidad, rubro, COUNT(*) AS total "
        "FROM promociones "
        "WHERE activa = 1 "
        "AND COALESCE(estado_auditoria, 'Verificada') != 'Vencida' "
        "AND (COALESCE(fecha_fin, '') = '' OR fecha_fin >= ?) "
        "GROUP BY entidad, rubro",
        (hoy_iso,),
    )
    conteo: Dict[Tuple[str, str], int] = {}
    for row in filas:
        ent_n = normalizar_clave(str(row.get("entidad") or ""))
        rub_n = normalizar_clave(str(row.get("rubro") or ""))
        if ent_n and rub_n:
            conteo[(ent_n, rub_n)] = conteo.get((ent_n, rub_n), 0) + int(row.get("total") or 0)

    faltantes: List[str] = []
    lineas_alerta: List[str] = []

    for evento, cfg in ventanas_activas:
        lineas_evento: List[str] = []
        for rubro_critico in cfg["rubros"]:
            equivalentes = _RUBROS_EQUIVALENTES_ESTACIONAL.get(rubro_critico, (rubro_critico,))
            rubros_norm = list(dict.fromkeys(normalizar_clave(r) for r in equivalentes if normalizar_clave(r)))
            sin_cobertura = []
            for entidad in ENTIDADES_COBERTURA_ESTACIONAL:
                ent_n = normalizar_clave(entidad)
                total = sum(conteo.get((ent_n, rn), 0) for rn in rubros_norm)
                if total == 0:
                    sin_cobertura.append(entidad)
                    faltantes.append(f"{evento} · {rubro_critico} · {entidad}")
            if sin_cobertura:
                lineas_evento.append(f"  • {rubro_critico}: 0 promos en {', '.join(sin_cobertura)}")
        if lineas_evento:
            lineas_alerta.append(f"📅 {evento} ({hoy_iso}):")
            lineas_alerta.extend(lineas_evento)

    if lineas_alerta:
        mensaje = "⚠️ Cobertura estacional con huecos en Turso:\n" + "\n".join(lineas_alerta)
        print(f"[WARN] {mensaje}")
        enviar_notificacion_telegram(mensaje)
    else:
        nombres = ", ".join(ev for ev, _ in ventanas_activas)
        print(f"[OK] Cobertura estacional completa para {nombres} ({hoy_iso}).")

    return faltantes


UMBRAL_CAIDA_SALUD_ENTIDAD = 0.50  # Alerta si una entidad cae >= 50% respecto a la corrida anterior
UMBRAL_MINIMO_PROMOS_POR_ENTIDAD: Dict[str, int] = {
    "Banco Macro": 5,
    "Banco Santander": 5,
    "Banco Galicia": 5,
    "Banco Ciudad": 5,
    "Banco Nación": 5,
    "Banco Supervielle": 3,
    "MODO": 5,
    "Cuenta DNI": 3,
}
ENTIDADES_SALUD_TIER1: Tuple[str, ...] = tuple(UMBRAL_MINIMO_PROMOS_POR_ENTIDAD.keys())


def asegurar_tabla_salud_historial_turso(pipeline_url: str, auth_token: str) -> None:
    """Crea de forma idempotente la tabla de historial de conteos de salud por entidad."""
    turso_execute_pipeline(
        pipeline_url,
        auth_token,
        [
            (
                """
                CREATE TABLE IF NOT EXISTS salud_entidades_historial (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    fecha_hora TEXT NOT NULL,
                    entidad TEXT NOT NULL,
                    promos_activas INTEGER NOT NULL
                )
                """,
                (),
            )
        ],
    )


def consultar_promedio_historico_entidades(
    pipeline_url: str,
    auth_token: str,
    ultimas_corridas: int = 7,
) -> Dict[str, float]:
    """Devuelve promedio móvil de promos activas por entidad (últimas N corridas)."""
    try:
        rows = turso_query(
            pipeline_url,
            auth_token,
            "SELECT entidad, promos_activas FROM salud_entidades_historial ORDER BY id DESC LIMIT ?",
            (max(1, ultimas_corridas) * len(ENTIDADES_SALUD_TIER1),),
        )
    except Exception:
        return {}
    muestras: Dict[str, List[int]] = {}
    for r in rows:
        clave = normalizar_clave(str(r.get("entidad") or ""))
        if not clave:
            continue
        lista = muestras.setdefault(clave, [])
        if len(lista) < ultimas_corridas:
            lista.append(int(r.get("promos_activas") or 0))
    return {k: (sum(v) / len(v)) for k, v in muestras.items() if v}


def registrar_historial_salud_entidades(
    pipeline_url: str,
    auth_token: str,
    ahora_str: str,
    conteos_despues: Dict[str, int],
) -> None:
    """Registra en Turso el snapshot post-corrida de cada entidad Tier 1."""
    asegurar_tabla_salud_historial_turso(pipeline_url, auth_token)
    despues_norm = {
        normalizar_clave(str(k)): int(v or 0)
        for k, v in (conteos_despues or {}).items()
        if normalizar_clave(str(k))
    }
    stmts: List[Tuple[str, Sequence[Any]]] = [("BEGIN", ())]
    for ent in ENTIDADES_SALUD_TIER1:
        clave = normalizar_clave(ent)
        stmts.append((
            "INSERT INTO salud_entidades_historial (fecha_hora, entidad, promos_activas) VALUES (?, ?, ?)",
            (ahora_str, ent, int(despues_norm.get(clave, 0))),
        ))
    stmts.append(("COMMIT", ()))
    turso_execute_pipeline(pipeline_url, auth_token, stmts)


def monitorear_salud_por_fuente(
    conteos_antes: Dict[str, int],
    conteos_despues: Dict[str, int],
    umbrales_minimos: Optional[Dict[str, int]] = None,
    umbral_caida: float = UMBRAL_CAIDA_SALUD_ENTIDAD,
    promedios_historicos: Optional[Dict[str, float]] = None,
    entidades_sin_novedades: Optional[set] = None,
) -> List[str]:
    """
    Monitor de Salud por Fuente (solo entidades Tier 1 con conector activo):
    Compara la cantidad de promos activas post-corrida contra la corrida anterior,
    el promedio histórico móvil y el umbral mínimo configurable para cada entidad
    en ENTIDADES_SALUD_TIER1, además de detectar fuentes silenciosas.
    Registra [WARN] y devuelve la lista de alertas para sumar a Telegram.
    """
    umbrales = UMBRAL_MINIMO_PROMOS_POR_ENTIDAD if umbrales_minimos is None else umbrales_minimos
    tier1_por_clave: Dict[str, str] = {
        normalizar_clave(ent): ent for ent in ENTIDADES_SALUD_TIER1 if normalizar_clave(ent)
    }

    antes_norm: Dict[str, int] = {}
    for k, v in (conteos_antes or {}).items():
        ck = normalizar_clave(str(k))
        if ck:
            antes_norm[ck] = antes_norm.get(ck, 0) + int(v or 0)

    despues_norm: Dict[str, int] = {}
    for k, v in (conteos_despues or {}).items():
        ck = normalizar_clave(str(k))
        if ck:
            despues_norm[ck] = despues_norm.get(ck, 0) + int(v or 0)

    hist_norm: Dict[str, float] = {}
    for k, v in (promedios_historicos or {}).items():
        ck = normalizar_clave(str(k))
        if ck:
            hist_norm[ck] = float(v or 0.0)

    silenciosas_norm = {
        normalizar_clave(str(e)) for e in (entidades_sin_novedades or set()) if normalizar_clave(str(e))
    }

    umbrales_norm: Dict[str, int] = {}
    for ent, minimo in umbrales.items():
        clave = normalizar_clave(ent)
        if clave in tier1_por_clave:
            umbrales_norm[clave] = max(0, int(minimo))

    claves_evaluar: List[str] = [
        clave for clave in tier1_por_clave if clave in umbrales_norm
    ]

    alertas: List[str] = []
    for clave in claves_evaluar:
        nombre = tier1_por_clave[clave]
        antes = int(antes_norm.get(clave, 0))
        despues = int(despues_norm.get(clave, 0))
        minimo = int(umbrales_norm.get(clave, 0))
        prom_hist = float(hist_norm.get(clave, 0.0))

        alerta: Optional[str] = None
        if despues == 0 and (antes > 0 or minimo > 0):
            alerta = f"{nombre}: 0 promos activas (antes: {antes}, mínimo: {minimo})"
        elif antes >= 2 and despues < antes and ((antes - despues) / antes) >= umbral_caida:
            caida_pct = ((antes - despues) / antes) * 100.0
            alerta = f"{nombre}: caída brusca del {caida_pct:.0f}% ({antes} -> {despues} activas)"
        elif prom_hist >= 2.0 and despues < prom_hist and ((prom_hist - despues) / prom_hist) >= umbral_caida:
            caida_hist = ((prom_hist - despues) / prom_hist) * 100.0
            alerta = (
                f"{nombre}: caída del {caida_hist:.0f}% vs promedio histórico "
                f"({prom_hist:.1f} -> {despues} activas)"
            )
        elif minimo > 0 and despues < minimo:
            alerta = f"{nombre}: por debajo del mínimo ({despues} < {minimo} activas; antes: {antes})"
        elif clave in silenciosas_norm:
            alerta = (
                f"{nombre}: fuente silenciosa en esta corrida "
                f"(0 novedades frescas; activas en Turso: {despues})"
            )

        if alerta:
            print(f"[WARN] Monitor de salud · {alerta}")
            alertas.append(alerta)

    if not alertas:
        print(
            f"[OK] Monitor de salud por fuente (Tier 1): sin anomalías "
            f"({len(claves_evaluar)} entidades monitoreadas)."
        )
    return alertas


def _es_texto_combustible(texto: str) -> bool:
    return bool(PATRON_COMBUSTIBLES_MEDIODIA.search(normalizar_clave(texto)))


def _es_feed_mediodia(feed: dict) -> bool:
    """Devuelve True si el feed corresponde a billeteras objetivo o combustibles/estaciones de servicio."""
    entidad = normalizar_clave(str(feed.get("entidad") or ""))
    if entidad in ENTIDADES_MEDIODIA:
        return True
    rubro = normalizar_clave(str(feed.get("rubro") or ""))
    if rubro == "combustibles":
        return True
    texto_feed = " ".join(
        str(feed.get(k) or "") for k in ("entidad", "nombre", "url", "rubro")
    )
    return _es_texto_combustible(texto_feed)


def _es_promo_mediodia(promo: dict) -> bool:
    """Devuelve True si una promo corresponde a billeteras objetivo o combustibles/estaciones de servicio."""
    entidad = normalizar_clave(str(promo.get("entidad") or ""))
    if entidad in ENTIDADES_MEDIODIA:
        return True
    rubro = normalizar_clave(str(promo.get("rubro") or ""))
    if rubro == "combustibles":
        return True
    comercio = str(promo.get("comercio") or "")
    return _es_texto_combustible(comercio)


def _formatear_mensaje_telegram(
    ahora_str: str,
    total_activas: Optional[int],
    fuentes_protegidas: Sequence[str],
    estado_cache: str,
    actualizadas: int = 0,
    insertadas: int = 0,
    error_critico: Optional[str] = None,
    mediodia: bool = False,
    alertas_salud: Sequence[str] = (),
) -> str:
    prefijo = "[Corrida Mediodía] " if mediodia else ""
    if error_critico:
        titulo = f"🚨 {prefijo}ERROR CRÍTICO - Actualización Promos Turso"
    elif fuentes_protegidas or alertas_salud or estado_cache.startswith("Falló"):
        titulo = f"⚠️ {prefijo}Actualización Promos Turso (con advertencias)"
    else:
        titulo = f"✅ {prefijo}Actualización Promos Turso completada"

    total_str = str(total_activas) if total_activas is not None else "No disponible"
    lineas = [
        titulo,
        f"🕒 Fecha: {ahora_str} ART",
    ]
    if mediodia:
        lineas.append("🎯 Alcance: Billeteras virtuales (MODO, Mercado Pago, Cuenta DNI) y Combustibles")
    lineas.append(f"📊 Promos activas en Turso: {total_str}")
    if not error_critico:
        lineas.append(f"🔄 Cambios aplicados: {actualizadas} actualizadas · {insertadas} nuevas")
    lineas.append(f"🧹 Caché Render: {estado_cache}")

    if error_critico:
        lineas.append(f"❌ Excepción crítica: {error_critico}")

    if fuentes_protegidas:
        lineas.append("")
        lineas.append(f"🛡️ Fuentes protegidas / advertencias ({len(fuentes_protegidas)}):")
        for adv in fuentes_protegidas:
            lineas.append(f"• {adv}")
    else:
        lineas.append("🛡️ Fuentes protegidas: Ninguna (integridad OK)")

    if alertas_salud:
        lineas.append("")
        lineas.append(f"🩺 Monitor de salud por fuente ({len(alertas_salud)}):")
        for al in alertas_salud:
            lineas.append(f"• {al}")

    return "\n".join(lineas)


def ejecutar_actualizacion_turso(
    turso_url: str,
    turso_token: str,
    cache_clear_url: str = RENDER_CACHE_CLEAR_URL_DEFAULT,
    mediodia: bool = False,
) -> dict:
    pipeline_url = _turso_pipeline_url(turso_url)
    hoy = datetime.now(TZ_AR)
    hoy_iso = hoy.strftime("%Y-%m-%d")
    ahora_str = hoy.strftime("%d/%m/%Y %H:%M")

    modo_label = "[Corrida Mediodía] " if mediodia else ""
    print(f"[{ahora_str} ART] {modo_label}Iniciando actualización en Turso ({pipeline_url})...")

    feeds_activos = [f for f in FEEDS_OFICIALES if _es_feed_mediodia(f)] if mediodia else list(FEEDS_OFICIALES)
    if mediodia:
        nombres_feeds = ", ".join(f["nombre"] for f in feeds_activos) or "ninguno"
        print(f"[INFO] Modo --mediodia activo · Feeds seleccionados ({len(feeds_activos)}/{len(FEEDS_OFICIALES)}): {nombres_feeds}")

    total_vigentes_conocido: Optional[int] = None
    fuentes_protegidas: List[str] = []
    estado_cache = "No ejecutado"
    resetear_metricas_api()

    try:
        # 1. Asegurar tablas de auditoría/log en Turso
        turso_execute_pipeline(
            pipeline_url,
            turso_token,
            [
                (
                    """
                    CREATE TABLE IF NOT EXISTS metadata_actualizacion (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        fecha_hora TEXT NOT NULL,
                        fuentes_ok INTEGER NOT NULL,
                        fuentes_total INTEGER NOT NULL,
                        detalle_log TEXT
                    )
                    """,
                    (),
                ),
                (
                    """
                    CREATE TABLE IF NOT EXISTS log_actualizaciones (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        fecha_hora TEXT,
                        origen TEXT,
                        fuentes_ok INTEGER,
                        promos_activas INTEGER,
                        promos_dadas_baja INTEGER,
                        detalle TEXT
                    )
                    """,
                    (),
                ),
            ],
        )

        # 1b. Asegurar columnas de reportes comunitarios y trazabilidad en promociones
        asegurar_columnas_promociones_turso(pipeline_url, turso_token)

        # 2. Consultar conteos vigentes actuales por entidad/fuente y cargar promociones de Turso
        conteos_por_entidad, conteos_por_fuente, total_vigentes_previo = consultar_conteos_vigentes_turso(
            pipeline_url,
            turso_token,
        )
        total_vigentes_conocido = total_vigentes_previo
        print(
            f"Promociones vigentes actuales en Turso: {total_vigentes_previo} "
            f"({len(conteos_por_entidad)} entidades, {len(conteos_por_fuente)} fuentes)"
        )

        existentes = turso_query(
            pipeline_url,
            turso_token,
            "SELECT id, entidad, segmento, rubro, comercio, porcentaje, tope_reintegro, dias_semana, fecha_fin, "
            "vigencia_detalle, frecuencia_tope, cuotas_sin_interes, fuente, alerta_vencimiento, estado_auditoria, "
            "COALESCE(en_revision, 0) AS en_revision, activa, "
            "url_fuente, ultima_verificacion, clave_externa, url_fuente_es_generica, url_comercio_oficial, "
            "exclusiones_criticas, exclusiones_tags, exclusiones_habituales_super, exclusiones_habituales_texto "
            "FROM promociones",
        )
        print(f"Promociones cargadas desde Turso: {len(existentes)}")

        # 3. Recolectar novedades desde MODO y portales oficiales con validación de integridad
        candidatas: List[dict] = []
        logs: List[str] = []
        portales_verificados: Dict[str, str] = {}
        entidades_fallidas: set = set()

        # 3a. Fuente MODO (Flight stream — aplica en corrida completa y en --mediodia)
        error_modo = ""
        promos_modo: List[dict] = []
        fuente_modo = ""
        try:
            promos_modo, fuente_modo = obtener_promos_modo()
        except Exception as exc:
            error_modo = f"{type(exc).__name__}: {exc}"

        promos_modo_vigentes = [
            p for p in promos_modo
            if not p.get("fecha_fin") or p.get("fecha_fin", "") >= hoy_iso
        ]
        prev_modo = (
            conteos_por_fuente.get(normalizar_clave("API Pública MODO"), 0)
            or conteos_por_entidad.get(normalizar_clave("MODO"), 0)
        )
        modo_valido, adv_modo = validar_integridad_fuente(
            nombre_fuente="MODO Sync (API Pública MODO)",
            cantidad_nueva=len(promos_modo_vigentes),
            cantidad_actual_turso=prev_modo,
            error_scraping=error_modo,
        )
        if modo_valido:
            promos_modo_filtradas, omitidas_modo_legacy = _filtrar_promos_modo_legacy_paso_3a(
                promos_modo_vigentes
            )
            if omitidas_modo_legacy:
                print(
                    f"[INFO] Paso 3a (API Pública MODO): omitidas {omitidas_modo_legacy} "
                    "candidatas legacy de entidad='MODO' sin clave_externa (cubiertas por paso 3b modo_slot:*)."
                )
            if mediodia:
                promos_modo_aplicables = [p for p in promos_modo_filtradas if _es_promo_mediodia(p)]
                candidatas.extend(promos_modo_aplicables)
                logs.append(
                    f"MODO Sync ({fuente_modo or 'sin respuesta'}): "
                    f"{len(promos_modo_aplicables)}/{len(promos_modo_filtradas)} seleccionadas (mediodía, omitidas_legacy={omitidas_modo_legacy})"
                )
            else:
                candidatas.extend(promos_modo_filtradas)
                logs.append(
                    f"MODO Sync ({fuente_modo or 'sin respuesta'}): "
                    f"{len(promos_modo_filtradas)} detectadas (omitidas_legacy={omitidas_modo_legacy})"
                )
        else:
            entidades_fallidas.add(normalizar_clave("MODO"))
            assert adv_modo is not None
            fuentes_protegidas.append(adv_modo)
            print(f"[WARN] {adv_modo}")
            logs.append(f"MODO Sync ({fuente_modo or 'sin respuesta'}): PROTEGIDA ({adv_modo})")

        # 3b. Portales oficiales (+ Gemini si hay API key)
        ok_count = 0
        gemini_extraidas = 0
        promos_uala_sync: List[dict] = []

        for feed in feeds_activos:
            ent_clave_feed = normalizar_clave(feed["entidad"])
            prev_entidad = conteos_por_entidad.get(ent_clave_feed, 0)
            if ent_clave_feed == "uala":
                # Conector dedicado Ualá Next.js: un único fetch, sin pasar por Gemini genérico
                error_uala = ""
                promos_uala_feed: List[dict] = []
                try:
                    promos_uala_feed = _cargar_promos_uala_externas()
                except Exception as exc:
                    error_uala = f"{type(exc).__name__}: {exc}"
                if not promos_uala_feed and not error_uala:
                    error_uala = "guarda de mínimos o sin promos en __NEXT_DATA__"

                fuente_valida, adv_feed = validar_integridad_fuente(
                    nombre_fuente=feed["nombre"],
                    cantidad_nueva=len(promos_uala_feed),
                    cantidad_actual_turso=prev_entidad,
                    error_scraping=error_uala,
                )
                if fuente_valida and promos_uala_feed:
                    ok_count += 1
                    portales_verificados[ent_clave_feed] = feed["url"]
                    entidades_fallidas.discard(ent_clave_feed)
                    promos_uala_sync = promos_uala_feed
                    msg = f"Next.js · {len(promos_uala_feed)} promos (sync dedicado)"
                else:
                    if ent_clave_feed not in portales_verificados:
                        entidades_fallidas.add(ent_clave_feed)
                    if adv_feed:
                        fuentes_protegidas.append(adv_feed)
                        print(f"[WARN] {adv_feed}")
                    msg = f"Next.js · OMITIDA ({adv_feed or error_uala})"
                logs.append(f"{feed['nombre']}: {msg}")
                continue
            try:
                ok, msg, texto_limpio = consultar_portal_oficial(feed)
            except Exception as exc:
                ok, msg, texto_limpio = False, f"{type(exc).__name__}: {exc}", ""

            if ok:
                error_gemini = ""
                extraidas: List[dict] = []
                try:
                    extraidas = parsear_promos_con_gemini(
                        entidad=feed["entidad"],
                        tipo_entidad=feed["tipo_entidad"],
                        url_fuente=feed["url"],
                        texto_web=texto_limpio,
                        hoy_iso=hoy_iso,
                    )
                    extraidas = _reclasificar_otros_con_claude(extraidas)
                    time.sleep(6)  # pausa anti-rate-limit Gemini
                except Exception as exc:
                    error_gemini = f"{type(exc).__name__}: {exc}"

                fuente_valida, adv_feed = validar_integridad_fuente(
                    nombre_fuente=feed["nombre"],
                    cantidad_nueva=len(extraidas),
                    cantidad_actual_turso=prev_entidad,
                    error_scraping=error_gemini,
                )
                if fuente_valida:
                    ok_count += 1
                    portales_verificados[ent_clave_feed] = feed["url"]
                    entidades_fallidas.discard(ent_clave_feed)
                    if ent_clave_feed == "cuenta dni":
                        portales_verificados[normalizar_clave("Banco Provincia")] = feed["url"]
                        entidades_fallidas.discard(normalizar_clave("Banco Provincia"))
                    extraidas_aplicables = (
                        [p for p in extraidas if _es_promo_mediodia(p)] if mediodia else extraidas
                    )
                    gemini_extraidas += len(extraidas_aplicables)
                    candidatas.extend(extraidas_aplicables)
                    msg = f"{msg} · Gemini: {len(extraidas_aplicables)} promos"
                else:
                    if ent_clave_feed not in portales_verificados:
                        entidades_fallidas.add(ent_clave_feed)
                    if ent_clave_feed == "cuenta dni" and normalizar_clave("Banco Provincia") not in portales_verificados:
                        entidades_fallidas.add(normalizar_clave("Banco Provincia"))
                    assert adv_feed is not None
                    fuentes_protegidas.append(adv_feed)
                    print(f"[WARN] {adv_feed}")
                    msg = f"{msg} · OMITIDA ({adv_feed})"
            else:
                if ent_clave_feed not in portales_verificados:
                    entidades_fallidas.add(ent_clave_feed)
                if ent_clave_feed == "cuenta dni" and normalizar_clave("Banco Provincia") not in portales_verificados:
                    entidades_fallidas.add(normalizar_clave("Banco Provincia"))
                _, adv_feed = validar_integridad_fuente(
                    nombre_fuente=feed["nombre"],
                    cantidad_nueva=0,
                    cantidad_actual_turso=prev_entidad,
                    error_scraping=msg,
                )
                if adv_feed:
                    fuentes_protegidas.append(adv_feed)
                    print(f"[WARN] {adv_feed}")
                msg = f"{msg} · OMITIDA"
            logs.append(f"{feed['nombre']}: {msg}")

        # 3c. Expansión Bancos Ola 1 (Play Digital Slots aislados con flag ENABLE_OLA1_BANCOS)
        if not mediodia:
            try:
                promos_ola1, logs_ola1 = recolectar_promos_bancos_ola1(hoy_iso=hoy_iso)
                alertas_ola1 = _evaluar_alertas_ola1(promos_ola1, logs_ola1)
                for alerta_ola1 in alertas_ola1:
                    fuentes_protegidas.append(alerta_ola1)
                    print(f"[WARN] {alerta_ola1}")
                if promos_ola1:
                    promos_ola1 = _reclasificar_otros_con_claude(promos_ola1)
                    candidatas.extend(promos_ola1)
                logs.extend(logs_ola1)
            except Exception as exc:
                msg_ola1_err = f"Ola 1 Bancos omitida por error aislado: {exc}"
                fuentes_protegidas.append(msg_ola1_err)
                print(f"[WARN] {msg_ola1_err}")

        # 3d. Expansión Fintech y Billeteras (automáticas + trazabilidad de fallback a promos_curadas.json)
        promos_curadas = _cargar_promos_curadas()
        try:
            promos_fintech, logs_fintech = recolectar_promos_fintech(
                promos_curadas=promos_curadas,
                hoy_iso=hoy_iso,
                mediodia=mediodia,
            )
            if promos_fintech:
                promos_fintech = _reclasificar_otros_con_claude(promos_fintech)
                candidatas.extend(promos_fintech)
            logs.extend(logs_fintech)
        except Exception as exc:
            print(f"[WARN] Fintechs omitidas por error aislado: {exc}")

        # 4. Desdoblar promos agrupadas, deduplicar inteligentemente y armar upsert con chequeo de veracidad
        candidatas_pre_desdoble = len(candidatas)
        candidatas = desdoblar_promos_agrupadas(candidatas)
        if len(candidatas) != candidatas_pre_desdoble:
            print(
                f"[INFO] Desdoble de promos agrupadas: {candidatas_pre_desdoble} -> {len(candidatas)} candidatas"
            )
        candidatas_pre_dedup = len(candidatas)
        candidatas = deduplicar_candidatas_inteligente(candidatas)
        if len(candidatas) != candidatas_pre_dedup:
            print(
                f"[INFO] Deduplicación inteligente: {candidatas_pre_dedup} -> {len(candidatas)} candidatas únicas"
            )

        write_stmts: List[Tuple[str, Sequence[Any]]] = []
        actualizadas = 0
        insertadas = 0
        validadas = 0
        ids_actualizados = set()
        claves_insertadas = set()

        for pm_raw in candidatas:
            if _es_promo_uala_generica_gemini(pm_raw):
                print(
                    f"[GUARDRAIL] Fila genérica Gemini sin clave_externa omitida para Ualá: "
                    f"{pm_raw.get('comercio')}"
                )
                continue
            pm = preparar_promo_para_guardado(pm_raw, hoy_iso=hoy_iso)
            if not pm:
                continue
            if _es_promo_uala_generica_gemini(pm):
                print(
                    f"[GUARDRAIL] Fila genérica Gemini sin clave_externa omitida para Ualá: "
                    f"{pm.get('comercio')}"
                )
                continue

            existente = _buscar_promo_existente(
                existentes,
                pm["entidad"],
                pm["comercio"],
                clave_externa=pm["clave_externa"],
                segmento=pm["segmento"],
                es_solo_cuotas=_es_promo_solo_cuotas_sin_interes(pm),
            )
            if existente:
                pid = existente["id"]
                if pid in ids_actualizados:
                    continue
                if _es_fila_en_revision(existente):
                    ids_actualizados.add(pid)
                    print(
                        f"[INFO] UPDATE omitido por en_revision=1 en "
                        f"id={pid} {pm['entidad']} · {pm['comercio']}"
                    )
                    continue
                if pm["clave_externa"] and not str(existente.get("clave_externa") or "").strip():
                    existente["clave_externa"] = pm["clave_externa"]
                fecha_fin_existente = validar_fecha_iso_estricta(existente.get("fecha_fin"))
                fecha_fin_update = validar_fecha_iso_estricta(pm["fecha_fin"]) or fecha_fin_existente
                freq_tope_nueva = str(pm.get("frecuencia_tope") or "").strip()
                vigencia_detalle_update = elegir_vigencia_detalle_merge(
                    existente.get("vigencia_detalle"),
                    pm["vigencia_detalle"],
                    fecha_fin_update,
                    porcentaje_nuevo=pm["porcentaje"],
                    tope_nuevo=pm["tope_reintegro"],
                )
                pct_upd_ok, motivo_pct_upd, _ = validar_porcentaje_vs_vigencia_detalle(
                    {
                        **pm,
                        "vigencia_detalle": vigencia_detalle_update,
                    }
                )
                if not pct_upd_ok:
                    print(
                        f"[GUARDRAIL] UPDATE omitido ({motivo_pct_upd}) en "
                        f"id={pid} {pm['entidad']} · {pm['comercio']}"
                    )
                    continue
                ids_actualizados.add(pid)
                preferir_url_existente = (
                    pm["solo_actualizar_si_no_es_modo"]
                    and pm["entidad"].upper() != "MODO"
                )
                if preferir_url_existente:
                    url_fuente_actualizada = resolver_url_fuente(
                        pm["entidad"],
                        existente.get("url_fuente"),
                        pm["url_fuente"],
                    )
                else:
                    url_fuente_actualizada = resolver_url_fuente(
                        pm["entidad"],
                        pm["url_fuente"],
                        existente.get("url_fuente"),
                    )
                url_es_generica_update = es_url_fuente_generica(url_fuente_actualizada, pm["entidad"])
                url_comercio_update = (
                    pm["url_comercio_oficial"]
                    or (resolver_dominio_oficial_comercio(pm["comercio"]) if url_es_generica_update else "")
                )
                tope_existente_int = int(round(float(existente.get("tope_reintegro") or 0)))
                tope_existente_anomalo, motivo_tope_ex = es_tope_anomalo(tope_existente_int)
                if not tope_existente_anomalo:
                    fuente_existente = str(existente.get("fuente") or "").strip()
                    fuente_entrante = str(pm.get("fuente") or "").strip()
                    excesivo_ex, motivo_exc = es_tope_excesivo_sin_respaldo(
                        tope_existente_int,
                        fuente_existente or fuente_entrante,
                    )
                    if excesivo_ex and not _es_fuente_tope_estructurado_confiable(fuente_entrante):
                        tope_existente_anomalo = True
                        motivo_tope_ex = motivo_exc
                if tope_existente_anomalo:
                    print(
                        f"[GUARDRAIL] Tope existente anómalo anulado ({motivo_tope_ex}) en "
                        f"id={pid} {pm['entidad']} · {pm['comercio']}: {tope_existente_int} -> 0"
                    )
                tope_existente_efectivo = 0 if tope_existente_anomalo else tope_existente_int
                if (
                    pm["tope_reintegro"] == 0
                    and tope_existente_efectivo == 0
                    and _menciona_sin_tope(vigencia_detalle_update)
                ):
                    freq_tope_nueva = "Sin tope"
                if freq_tope_nueva.lower() == "sin tope" and "sin tope" not in vigencia_detalle_update.lower():
                    vigencia_detalle_update = (
                        f"{vigencia_detalle_update} · Sin tope"
                        if vigencia_detalle_update
                        else "Sin tope"
                    )
                rubro_existente = str(existente.get("rubro") or "").strip() or "Otros"
                rubro_final_update = _elegir_rubro_en_update(
                    rubro_existente,
                    pm["rubro"],
                    pm["comercio"],
                )
                tags_existentes = normalizar_exclusiones_tags(existente.get("exclusiones_tags"))
                excl_criticas_para_tags = _elegir_exclusiones_criticas_para_update(
                    existente.get("exclusiones_criticas"),
                    pm.get("exclusiones_criticas"),
                )
                tags_update, excl_hab_super_update, excl_hab_texto_update = resolver_exclusiones_promo(
                    {
                        "rubro": rubro_final_update,
                        "exclusiones_tags": _deduplicar_y_ordenar_tags_exclusiones(
                            tags_existentes + list(pm.get("exclusiones_tags") or [])
                        ),
                        "exclusiones_criticas": excl_criticas_para_tags,
                        "vigencia_detalle": vigencia_detalle_update,
                    },
                    rubro_override=rubro_final_update,
                )
                estado_auditoria_update, motivos_veracidad = evaluar_veracidad_promo(
                    {
                        **pm,
                        "rubro": rubro_final_update,
                        "fecha_fin": fecha_fin_update,
                        "frecuencia_tope": freq_tope_nueva,
                        "url_fuente": url_fuente_actualizada,
                        "vigencia_detalle": vigencia_detalle_update,
                    },
                    hoy_iso=hoy_iso,
                )
                if motivos_veracidad:
                    print(
                        f"[WARN] Veracidad UPDATE {pm['entidad']} · {pm['comercio']}: "
                        f"{','.join(motivos_veracidad)} -> {estado_auditoria_update}"
                    )
                write_stmts.append((
                    """
                    UPDATE promociones
                    SET porcentaje = ?,
                        tope_reintegro = CASE
                            WHEN LOWER(TRIM(?)) = 'sin tope' THEN 0
                            WHEN ? > 0 THEN ?
                            WHEN ? = 1 THEN 0
                            ELSE tope_reintegro
                        END,
                        frecuencia_tope = CASE
                            WHEN LOWER(TRIM(?)) = 'sin tope' THEN 'Sin tope'
                            WHEN ? > 0 AND TRIM(?) != '' AND (
                                LOWER(TRIM(?)) != 'por mes'
                                OR LOWER(TRIM(COALESCE(NULLIF(TRIM(frecuencia_tope), ''), 'Por mes')))
                                   IN ('por mes', 'sin tope', 'consultar', 'consultar en app', 'por banco / campaña')
                            ) THEN ?
                            WHEN COALESCE(NULLIF(TRIM(frecuencia_tope), ''), 'Por mes') = 'Por mes' AND TRIM(?) != '' THEN ?
                            ELSE frecuencia_tope
                        END,
                        dias_semana = CASE WHEN ? != 'Todos los días' THEN ? ELSE dias_semana END,
                        segmento = CASE
                            WHEN LOWER(TRIM(COALESCE(segmento, ''))) IN ('', 'general', 'cartera general')
                                 AND LOWER(TRIM(?)) NOT IN ('', 'general', 'cartera general')
                            THEN ?
                            ELSE segmento
                        END,
                        rubro = CASE WHEN COALESCE(NULLIF(TRIM(rubro), ''), 'Otros') = 'Otros' AND ? != 'Otros' THEN ? ELSE rubro END,
                        zona_geografica = CASE
                            WHEN COALESCE(NULLIF(TRIM(zona_geografica), ''), 'Todo el país') = 'Todo el país'
                                 AND ? != 'Todo el país'
                            THEN ?
                            ELSE zona_geografica
                        END,
                        vigencia_detalle = ?,
                        fecha_fin = ?,
                        ultima_actualizacion = ?,
                        ultima_verificacion = ?,
                        url_fuente = ?,
                        fuente = CASE
                            WHEN ? != '' AND (
                                COALESCE(fuente, '') = ''
                                OR fuente LIKE 'Actualización Automática Gemini%'
                                OR ? LIKE 'API %'
                                OR ? = 'MODO'
                            ) THEN ?
                            ELSE fuente
                        END,
                        clave_externa = CASE WHEN ? != '' THEN ? ELSE clave_externa END,
                        url_fuente_es_generica = ?,
                        url_comercio_oficial = CASE WHEN ? != '' THEN ? ELSE url_comercio_oficial END,
                        exclusiones_tags = ?,
                        exclusiones_habituales_super = ?,
                        exclusiones_habituales_texto = ?,
                        estado_auditoria = ?,
                        activa = 1
                    WHERE id = ? AND COALESCE(en_revision, 0) = 0
                    """,
                    (
                        pm["porcentaje"],
                        freq_tope_nueva,
                        pm["tope_reintegro"],
                        pm["tope_reintegro"],
                        1 if tope_existente_anomalo else 0,
                        freq_tope_nueva,
                        pm["tope_reintegro"],
                        freq_tope_nueva,
                        freq_tope_nueva,
                        freq_tope_nueva,
                        freq_tope_nueva,
                        freq_tope_nueva,
                        pm["dias_semana"],
                        pm["dias_semana"],
                        pm["segmento"],
                        pm["segmento"],
                        rubro_final_update,
                        rubro_final_update,
                        pm["zona_geografica"],
                        pm["zona_geografica"],
                        vigencia_detalle_update,
                        fecha_fin_update,
                        hoy_iso,
                        ahora_str,
                        url_fuente_actualizada,
                        pm.get("fuente", ""),
                        pm.get("fuente", ""),
                        pm.get("fuente", ""),
                        pm.get("fuente", ""),
                        pm["clave_externa"],
                        pm["clave_externa"],
                        1 if url_es_generica_update else 0,
                        url_comercio_update,
                        url_comercio_update,
                        serializar_exclusiones_tags(tags_update),
                        1 if excl_hab_super_update else 0,
                        excl_hab_texto_update,
                        estado_auditoria_update,
                        pid,
                    ),
                ))
                if rubro_final_update != rubro_existente and rubro_existente != "Otros":
                    write_stmts.append((
                        "UPDATE promociones SET rubro = ? WHERE id = ? AND COALESCE(en_revision, 0) = 0",
                        (rubro_final_update, pid),
                    ))
                actualizadas += 1
            else:
                if pm["solo_actualizar_si_no_es_modo"] and (
                    pm["entidad"].upper() != "MODO"
                    or not str(pm.get("clave_externa") or "").strip()
                ):
                    continue

                clave_ins = (
                    ("ext", pm["clave_externa"])
                    if pm["clave_externa"]
                    else (
                        normalizar_clave(pm["entidad"]),
                        normalizar_clave(pm["comercio"]),
                        normalizar_clave(pm["segmento"]),
                        pm["dias_semana"],
                    )
                )
                if clave_ins in claves_insertadas:
                    continue
                claves_insertadas.add(clave_ins)

                es_modo = pm["entidad"].upper() == "MODO"
                estado_acum = pm["estado_acumulable"]
                detalle_acum = pm["detalle_acumulable"]
                rail_pago = (
                    "QR MODO desde app bancaria o app MODO (no usar QR Mercado Pago)"
                    if es_modo
                    else pm["medio_pago"]
                )
                url_fuente_nueva = resolver_url_fuente(pm["entidad"], pm["url_fuente"])
                url_es_generica_nueva = es_url_fuente_generica(url_fuente_nueva, pm["entidad"])
                url_comercio_nueva = (
                    pm["url_comercio_oficial"]
                    or (resolver_dominio_oficial_comercio(pm["comercio"]) if url_es_generica_nueva else "")
                )
                vigencia_detalle_nueva = pm["vigencia_detalle"]
                estado_auditoria_nueva, motivos_veracidad_ins = evaluar_veracidad_promo(
                    {
                        **pm,
                        "url_fuente": url_fuente_nueva,
                        "vigencia_detalle": vigencia_detalle_nueva,
                    },
                    hoy_iso=hoy_iso,
                )
                if motivos_veracidad_ins:
                    print(
                        f"[WARN] Veracidad INSERT {pm['entidad']} · {pm['comercio']}: "
                        f"{','.join(motivos_veracidad_ins)} -> {estado_auditoria_nueva}"
                    )

                write_stmts.append((
                    """
                    INSERT INTO promociones (
                        entidad, tipo_entidad, segmento, rubro, comercio, dias_semana,
                        porcentaje, tope_reintegro, frecuencia_tope, medio_pago,
                        cuotas_sin_interes, vigencia_detalle, fuente, activa,
                        ultima_actualizacion, ultima_verificacion, zona_geografica, estado_acumulable,
                        detalle_acumulable, canal_valido, rail_pago, exclusiones_criticas,
                        demora_acreditacion, url_fuente, fecha_fin, estado_auditoria, reportes_count,
                        clave_externa, url_fuente_es_generica, url_comercio_oficial,
                        exclusiones_tags, exclusiones_habituales_super, exclusiones_habituales_texto
                    ) VALUES (
                        ?, ?, ?, ?, ?, ?,
                        ?, ?, ?, ?,
                        ?, ?, ?, 1,
                        ?, ?, ?, ?,
                        ?, 'Presencial y tienda online oficial', ?, ?,
                        'En resumen o en cuenta según condiciones', ?, ?, ?, 0,
                        ?, ?, ?,
                        ?, ?, ?
                    )
                    """,
                    (
                        pm["entidad"],
                        pm["tipo_entidad"],
                        pm["segmento"],
                        pm["rubro"],
                        pm["comercio"],
                        pm["dias_semana"],
                        pm["porcentaje"],
                        pm["tope_reintegro"],
                        pm["frecuencia_tope"],
                        pm["medio_pago"],
                        pm["cuotas_sin_interes"],
                        vigencia_detalle_nueva,
                        pm["fuente"],
                        hoy_iso,
                        ahora_str,
                        pm["zona_geografica"],
                        estado_acum,
                        detalle_acum,
                        rail_pago,
                        pm["exclusiones_criticas"],
                        url_fuente_nueva,
                        pm["fecha_fin"],
                        estado_auditoria_nueva,
                        pm["clave_externa"],
                        1 if url_es_generica_nueva else 0,
                        url_comercio_nueva,
                        serializar_exclusiones_tags(pm["exclusiones_tags"]),
                        1 if pm["exclusiones_habituales_super"] else 0,
                        pm["exclusiones_habituales_texto"],
                    ),
                ))
                insertadas += 1

        # 4b. Sincronizar promos curadas vigentes desde promos_curadas.json (upsert por clave_externa)
        curadas_stmts, curadas_upd, curadas_ins = _construir_stmts_promos_curadas(
            promos_curadas=promos_curadas,
            existentes=existentes,
            hoy_iso=hoy_iso,
            ahora_str=ahora_str,
            ids_actualizados=ids_actualizados,
        )
        if curadas_stmts:
            write_stmts.extend(curadas_stmts)
            print(
                f"[INFO] Promos curadas sincronizadas ({hoy_iso}): "
                f"actualizadas={curadas_upd} | nuevas={curadas_ins}"
            )

        # 5. Caducidad automática, auditoría comunitaria, validación de trazabilidad y alertas de vencimiento
        write_stmts.append((
            "UPDATE promociones SET estado_auditoria = 'Vencida', activa = 0 "
            "WHERE fecha_fin != '' AND fecha_fin < ? "
            "AND (COALESCE(estado_auditoria, 'Verificada') != 'Vencida' OR COALESCE(activa, 0) != 0)",
            (hoy_iso,),
        ))
        write_stmts.append((
            "UPDATE promociones SET activa = 0 "
            "WHERE COALESCE(estado_auditoria, 'Verificada') = 'Vencida' "
            "AND COALESCE(activa, 0) != 0",
            (),
        ))
        write_stmts.append((
            "UPDATE promociones SET estado_auditoria = 'En revisión', en_revision = 1 "
            "WHERE (COALESCE(reportes, 0) >= 2 OR COALESCE(reportes_count, 0) >= 2) "
            "AND COALESCE(estado_auditoria, 'Verificada') != 'Vencida'",
            (),
        ))

        # 5b. Normalizar frecuencia 'Sin tope' y estado_auditoria
        # - Si tope_reintegro == 0 y vigencia_detalle menciona "sin tope", normalizar frecuencia_tope = 'Sin tope'
        write_stmts.append((
            "UPDATE promociones SET frecuencia_tope = 'Sin tope' "
            "WHERE activa = 1 "
            "AND COALESCE(en_revision, 0) = 0 "
            "AND COALESCE(tope_reintegro, 0) = 0 "
            "AND LOWER(COALESCE(frecuencia_tope, '')) != 'sin tope' "
            "AND ("
            "  LOWER(COALESCE(vigencia_detalle, '')) LIKE '%sin tope%' "
            "  OR LOWER(COALESCE(vigencia_detalle, '')) LIKE '%sin límite%' "
            "  OR LOWER(COALESCE(vigencia_detalle, '')) LIKE '%sin limite%'"
            ")",
            (),
        ))
        # - Promover a 'Verificada' filas en 'Verificada_parcial' con fecha_fin vigente que sean
        #   explícitamente 'Sin tope' o de solo cuotas sin interés (porcentaje == 0)
        write_stmts.append((
            "UPDATE promociones SET estado_auditoria = 'Verificada' "
            "WHERE activa = 1 "
            "AND COALESCE(en_revision, 0) = 0 "
            "AND COALESCE(clave_externa, '') NOT LIKE 'curada:%' "
            "AND COALESCE(estado_auditoria, 'Verificada') = 'Verificada_parcial' "
            "AND COALESCE(fecha_fin, '') != '' "
            "AND fecha_fin >= ? "
            "AND ("
            "  (COALESCE(tope_reintegro, 0) = 0 AND LOWER(COALESCE(frecuencia_tope, '')) = 'sin tope') "
            "  OR ("
            "    COALESCE(porcentaje, 0) = 0 "
            "    AND (COALESCE(cuotas_sin_interes, 0) > 0 OR LOWER(COALESCE(vigencia_detalle, '')) LIKE '%cuota%')"
            "  )"
            ")",
            (hoy_iso,),
        ))
        # - Evitar que el UPSERT pise con 'Verificada' promos incompletas (exceptuando 'Sin tope' y solo cuotas)
        write_stmts.append((
            "UPDATE promociones SET estado_auditoria = 'Pendiente_verificacion' "
            "WHERE activa = 1 "
            "AND COALESCE(en_revision, 0) = 0 "
            "AND COALESCE(clave_externa, '') NOT LIKE 'curada:%' "
            "AND COALESCE(estado_auditoria, 'Verificada') NOT IN ('Vencida', 'En revisión') "
            "AND COALESCE(fecha_fin, '') = '' "
            "AND COALESCE(tope_reintegro, 0) = 0 "
            "AND LOWER(COALESCE(frecuencia_tope, '')) != 'sin tope' "
            "AND NOT ("
            "  COALESCE(porcentaje, 0) = 0 "
            "  AND (COALESCE(cuotas_sin_interes, 0) > 0 OR LOWER(COALESCE(vigencia_detalle, '')) LIKE '%cuota%')"
            ")",
            (),
        ))
        write_stmts.append((
            "UPDATE promociones SET estado_auditoria = 'Verificada_parcial' "
            "WHERE activa = 1 "
            "AND COALESCE(en_revision, 0) = 0 "
            "AND COALESCE(clave_externa, '') NOT LIKE 'curada:%' "
            "AND COALESCE(estado_auditoria, 'Verificada') NOT IN ('Vencida', 'En revisión', 'Pendiente_verificacion') "
            "AND COALESCE(url_fuente_es_generica, 0) = 1 "
            "AND ("
            "  COALESCE(fecha_fin, '') = '' "
            "  OR ("
            "    COALESCE(tope_reintegro, 0) = 0 "
            "    AND LOWER(COALESCE(frecuencia_tope, '')) != 'sin tope' "
            "    AND NOT ("
            "      COALESCE(porcentaje, 0) = 0 "
            "      AND (COALESCE(cuotas_sin_interes, 0) > 0 OR LOWER(COALESCE(vigencia_detalle, '')) LIKE '%cuota%')"
            "    )"
            "  )"
            ")",
            (),
        ))

        alertas_actualizadas = 0
        for row in existentes:
            pid = row["id"]
            if _es_fila_en_revision(row):
                continue
            nueva_alerta = calcular_alerta_vencimiento(
                hoy,
                str(row.get("vigencia_detalle") or ""),
                str(row.get("frecuencia_tope") or ""),
            )
            alerta_cambio = nueva_alerta != str(row.get("alerta_vencimiento") or "")

            if pid in ids_actualizados:
                if alerta_cambio:
                    write_stmts.append((
                        "UPDATE promociones SET alerta_vencimiento = ? WHERE id = ?",
                        (nueva_alerta, pid),
                    ))
                    alertas_actualizadas += 1
                continue

            # 5c. Corregir filas existentes mal etiquetadas como 'Supermercados'
            # (p. ej. MODO Samsung / Shoppings adheridos que no rotaron en el top-50 del día)
            clave_ext_row = str(row.get("clave_externa") or "").strip().lower()
            rubro_row = str(row.get("rubro") or "").strip()
            if (
                int(row.get("activa") or 0) == 1
                and not clave_ext_row.startswith("curada:")
                and rubro_row.lower() == "supermercados"
            ):
                saneada_row, _ = sanear_promo_antes_de_turso({
                    "comercio": row.get("comercio"),
                    "rubro": rubro_row,
                    "porcentaje": row.get("porcentaje"),
                    "tope_reintegro": row.get("tope_reintegro"),
                    "vigencia_detalle": row.get("vigencia_detalle"),
                })
                rubro_corregido = str(saneada_row.get("rubro") or "").strip()
                if rubro_corregido and rubro_corregido.lower() != "supermercados":
                    tags_row = normalizar_exclusiones_tags(row.get("exclusiones_tags"))
                    tags_fix, hab_super_fix, hab_txt_fix = resolver_exclusiones_promo(
                        {
                            "rubro": rubro_corregido,
                            "exclusiones_tags": tags_row,
                            "exclusiones_criticas": row.get("exclusiones_criticas"),
                            "vigencia_detalle": row.get("vigencia_detalle"),
                        },
                        rubro_override=rubro_corregido,
                    )
                    write_stmts.append((
                        "UPDATE promociones SET rubro = ?, exclusiones_tags = ?, "
                        "exclusiones_habituales_super = ?, exclusiones_habituales_texto = ? "
                        "WHERE id = ?",
                        (
                            rubro_corregido,
                            serializar_exclusiones_tags(tags_fix),
                            1 if hab_super_fix else 0,
                            hab_txt_fix,
                            pid,
                        ),
                    ))

            fecha_fin_row = str(row.get("fecha_fin") or "").strip()
            esta_vencida = (
                str(row.get("estado_auditoria") or "Verificada") == "Vencida"
                or (bool(fecha_fin_row) and fecha_fin_row < hoy_iso)
            )
            es_activa_vigente = (int(row.get("activa") or 0) == 1) and not esta_vencida
            ent_clave_row = normalizar_clave(str(row.get("entidad") or ""))
            en_alcance = (not mediodia) or _es_promo_mediodia(row)
            portal_verificado = ent_clave_row in portales_verificados
            portal_fallido = ent_clave_row in entidades_fallidas
            debe_validar = es_activa_vigente and en_alcance and (portal_verificado or not portal_fallido)

            url_actual = str(row.get("url_fuente") or "").strip()
            url_resuelta = resolver_url_fuente(
                str(row.get("entidad") or ""),
                url_actual,
                portales_verificados.get(ent_clave_row),
            )

            if debe_validar:
                if alerta_cambio:
                    write_stmts.append((
                        "UPDATE promociones SET ultima_verificacion = ?, url_fuente = ?, alerta_vencimiento = ? WHERE id = ?",
                        (ahora_str, url_resuelta, nueva_alerta, pid),
                    ))
                    alertas_actualizadas += 1
                else:
                    write_stmts.append((
                        "UPDATE promociones SET ultima_verificacion = ?, url_fuente = ? WHERE id = ?",
                        (ahora_str, url_resuelta, pid),
                    ))
                validadas += 1
            else:
                falta_url = es_activa_vigente and not url_actual.startswith(("http://", "https://"))
                if falta_url and alerta_cambio:
                    write_stmts.append((
                        "UPDATE promociones SET url_fuente = ?, alerta_vencimiento = ? WHERE id = ?",
                        (url_resuelta, nueva_alerta, pid),
                    ))
                    alertas_actualizadas += 1
                elif falta_url:
                    write_stmts.append((
                        "UPDATE promociones SET url_fuente = ? WHERE id = ?",
                        (url_resuelta, pid),
                    ))
                elif alerta_cambio:
                    write_stmts.append((
                        "UPDATE promociones SET alerta_vencimiento = ? WHERE id = ?",
                        (nueva_alerta, pid),
                    ))
                    alertas_actualizadas += 1

        _ejecutar_en_lotes(pipeline_url, turso_token, write_stmts)

        # 5d. Sync dedicado Ualá Next.js ANTES de conteos finales, cobertura, /cache/clear y Telegram
        if promos_uala_sync:
            try:
                uala_ins, uala_upd = _sync_uala_en_turso(
                    pipeline_url, turso_token, promos_uala_sync
                )
                insertadas += uala_ins
                actualizadas += uala_upd
                resumen_uala = (
                    f"Ualá: {len(promos_uala_sync)} candidatas "
                    f"({uala_ins} nuevas, {uala_upd} actualizadas)"
                )
                print(f"[UALA] {resumen_uala}")
                logs.append(resumen_uala)
            except Exception as exc:
                resumen_uala = f"Ualá: ERROR ({exc})"
                print(f"[UALA][WARN] {exc}")
                logs.append(resumen_uala)

        # 6. Conteos finales y registro de auditoría en Turso
        conteos = turso_execute_pipeline(
            pipeline_url,
            turso_token,
            [
                ("SELECT COUNT(*) AS total FROM promociones WHERE activa = 1 AND COALESCE(estado_auditoria, 'Verificada') != 'Vencida'", ()),
                ("SELECT COUNT(*) AS total FROM promociones WHERE COALESCE(estado_auditoria, 'Verificada') = 'Vencida'", ()),
            ],
        )
        total_vigentes = conteos[0][0]["total"] if conteos and conteos[0] else 0
        total_vencidas = conteos[1][0]["total"] if len(conteos) > 1 and conteos[1] else 0
        total_vigentes_conocido = total_vigentes

        detalle_log = " | ".join(logs)
        origen_log = "GitHub Actions (Turso · Mediodía)" if mediodia else "GitHub Actions (Turso)"
        turso_execute_pipeline(
            pipeline_url,
            turso_token,
            [
                ("BEGIN", ()),
                (
                    "INSERT INTO metadata_actualizacion (fecha_hora, fuentes_ok, fuentes_total, detalle_log) "
                    "VALUES (?, ?, ?, ?)",
                    (ahora_str, ok_count, len(feeds_activos), detalle_log),
                ),
                (
                    "INSERT INTO log_actualizaciones (fecha_hora, origen, fuentes_ok, promos_activas, promos_dadas_baja, detalle) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (ahora_str, origen_log, ok_count, total_vigentes, total_vencidas, detalle_log),
                ),
                ("COMMIT", ()),
            ],
        )

        print(
            f"[OK] {modo_label}Turso actualizado ({ahora_str} ART) · "
            f"Actualizadas: {actualizadas} | Nuevas: {insertadas} | Validadas: {validadas} | "
            f"Alertas: {alertas_actualizadas} | Gemini: {gemini_extraidas} | Vigentes: {total_vigentes} | "
            f"Portales OK: {ok_count}/{len(feeds_activos)} | Fuentes protegidas: {len(fuentes_protegidas)}"
        )

        # 6b. Check de cobertura estacional en fechas comerciales argentinas
        try:
            verificar_cobertura_estacional(
                pipeline_url=pipeline_url,
                auth_token=turso_token,
                hoy=hoy,
                hoy_iso=hoy_iso,
            )
        except Exception as exc:
            print(f"[WARN] No se pudo completar el check de cobertura estacional: {exc}")

        # 6c. Monitor de salud por fuente (Tier 1: comparación vs corrida anterior, historial móvil y fuentes silenciosas)
        alertas_salud: List[str] = []
        try:
            conteos_por_entidad_post, _, _ = consultar_conteos_vigentes_turso(
                pipeline_url,
                turso_token,
            )
            promedios_hist = consultar_promedio_historico_entidades(pipeline_url, turso_token)
            alertas_salud = monitorear_salud_por_fuente(
                conteos_antes=conteos_por_entidad,
                conteos_despues=conteos_por_entidad_post,
                promedios_historicos=promedios_hist,
                entidades_sin_novedades=entidades_fallidas if not mediodia else set(),
            )
            registrar_historial_salud_entidades(
                pipeline_url=pipeline_url,
                auth_token=turso_token,
                ahora_str=ahora_str,
                conteos_despues=conteos_por_entidad_post,
            )
        except Exception as exc:
            print(f"[WARN] No se pudo completar el monitor de salud por fuente: {exc}")

        # 6d. Controles diarios de robustez (truncamientos API, saltos Nivel N, cobertura paquetes, fuga MODO)
        diag_cobertura_niveles: Dict[str, Any] = {}
        try:
            from cobertura_niveles import (
                cargar_config_cobertura,
                cargar_snapshot_cobertura,
                formatear_alertas_cobertura,
                guardar_snapshot_cobertura,
                verificar_cobertura_y_niveles,
            )

            activas_post = turso_query(
                pipeline_url,
                turso_token,
                "SELECT id, entidad, segmento, comercio, dias_semana, porcentaje, vigencia_detalle, "
                "fuente, estado_auditoria, COALESCE(en_revision, 0) AS en_revision, "
                "COALESCE(activa, 0) AS activa, COALESCE(clave_externa, '') AS clave_externa "
                "FROM promociones WHERE COALESCE(activa, 0) = 1",
            )
            diag_cobertura_niveles = verificar_cobertura_y_niveles(
                promos_activas=activas_post,
                config=cargar_config_cobertura(),
                api_metrics=obtener_metricas_api(),
                snapshot_anterior=cargar_snapshot_cobertura(),
                evaluar_cobertura_global=not mediodia,
            )
            alertas_cob = formatear_alertas_cobertura(diag_cobertura_niveles)
            if diag_cobertura_niveles.get("saltos_conocidos"):
                nota_base = (
                    " (baseline inicial sin snapshot previo)"
                    if diag_cobertura_niveles.get("saltos_baseline_inicial")
                    else ""
                )
                print(
                    f"[INFO][COBERTURA] saltos_conocidos={diag_cobertura_niveles['saltos_conocidos']}{nota_base}"
                )
            if alertas_cob:
                alertas_salud.extend(alertas_cob)
                for al_c in alertas_cob:
                    print(f"[ALERTA][COBERTURA] {al_c}")
            if not mediodia and len(activas_post) >= 50:
                guardar_snapshot_cobertura(activas_post, fecha_iso=hoy_iso)
        except Exception as exc:
            print(f"[WARN] No se pudo completar el check de cobertura y niveles: {exc}")

        # 7. Limpiar caché en memoria de Render al instante
        cache_ok = False
        if cache_clear_url:
            cache_ok = limpiar_cache_render(cache_clear_url)
            estado_cache = "OK (caché refrescado)" if cache_ok else "Falló (expirará por TTL)"
        else:
            estado_cache = "Omitido (URL no configurada)"

        # 8. Enviar resumen por Telegram
        mensaje_telegram = _formatear_mensaje_telegram(
            ahora_str=ahora_str,
            total_activas=total_vigentes,
            fuentes_protegidas=fuentes_protegidas,
            estado_cache=estado_cache,
            actualizadas=actualizadas,
            insertadas=insertadas,
            mediodia=mediodia,
            alertas_salud=alertas_salud,
        )
        telegram_ok = enviar_notificacion_telegram(mensaje_telegram)

        return {
            "fecha_hora": ahora_str,
            "mediodia": mediodia,
            "actualizadas": actualizadas,
            "insertadas": insertadas,
            "validadas": validadas,
            "alertas_actualizadas": alertas_actualizadas,
            "gemini_extraidas": gemini_extraidas,
            "total_vigentes": total_vigentes,
            "fuentes_ok": ok_count,
            "fuentes_total": len(feeds_activos),
            "fuentes_protegidas": fuentes_protegidas,
            "alertas_salud": alertas_salud,
            "cache_cleared": cache_ok,
            "telegram_enviado": telegram_ok,
        }
    except Exception as exc:
        error_msg = f"{type(exc).__name__}: {exc}"
        print(f"[ERROR] {modo_label}Excepción crítica durante actualización en Turso: {error_msg}", file=sys.stderr)
        mensaje_error = _formatear_mensaje_telegram(
            ahora_str=ahora_str,
            total_activas=total_vigentes_conocido,
            fuentes_protegidas=fuentes_protegidas,
            estado_cache=estado_cache,
            error_critico=error_msg,
            mediodia=mediodia,
        )
        enviar_notificacion_telegram(mensaje_error)
        raise


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Actualiza promociones bancarias y de billeteras en Turso."
    )
    parser.add_argument(
        "--mediodia",
        action="store_true",
        help=(
            "Filtra la corrida para procesar únicamente fuentes y entidades vinculadas a "
            "billeteras virtuales (MODO, Mercado Pago, Cuenta DNI) y combustibles/estaciones de servicio."
        ),
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Ejecuta scraping y parseo en solo lectura sin conectar ni escribir en Turso.",
    )
    parser.add_argument(
        "--fuente",
        default="",
        help="Filtro opcional por entidad/nombre para --dry-run (ej: supervielle, patagonia).",
    )
    return parser.parse_args(argv)


_UALA_NEXTJS_PREFIX = "__UALA_NEXTJS_JSON__:"


def _es_promo_uala_generica_gemini(promo: dict) -> bool:
    """Bloquea filas genéricas de Gemini sin clave_externa para Ualá (fuente oficial: Ualá Next.js)."""
    if normalizar_clave(str(promo.get("entidad") or "")) != "uala":
        return False
    clave_ext = str(promo.get("clave_externa") or "").strip()
    if clave_ext:
        return False
    fuente_norm = normalizar_clave(str(promo.get("fuente") or ""))
    return not fuente_norm or fuente_norm.startswith("actualizacion automatica gemini")


def _cargar_promos_uala_externas() -> list[dict]:
    """Carga promociones de Ualá desde sync_uala_next.py con guarda de mínimos."""
    try:
        from sync_uala_next import fetch_uala_promos
        promos = fetch_uala_promos()
        if len(promos) < 3:
            print(f"[UALA][AVISO] Guarda de mínimos: solo {len(promos)} promos, se omite.")
            return []
        print(f"[UALA] Extraídas {len(promos)} promos vía Next.js.")
        return promos
    except Exception as exc:
        print(f"[UALA][ERROR] No se pudo cargar Ualá: {exc}")
        return []


def _consultar_uala_nextjs_feed() -> Tuple[bool, str, str]:
    """Adaptador de Ualá Next.js para consultar_portal_oficial (--dry-run y feed directo)."""
    promos = _cargar_promos_uala_externas()
    if not promos:
        return False, "Next.js · 0 promos (guarda de mínimos o error)", ""
    payload = _UALA_NEXTJS_PREFIX + json.dumps(promos, ensure_ascii=False)
    return True, f"Next.js · {len(promos)} promos", payload


def _deserializar_uala_nextjs_feed(texto_web: str) -> List[dict]:
    """Deserializa promos de Ualá Next.js y bloquea cualquier fallback HTML hacia Gemini."""
    raw = str(texto_web or "")
    if raw.startswith(_UALA_NEXTJS_PREFIX):
        try:
            data = json.loads(raw[len(_UALA_NEXTJS_PREFIX):])
            if isinstance(data, list):
                return data
        except Exception as exc:
            print(f"[UALA][WARN] No se pudo deserializar payload Next.js: {exc}")
            return []
    print("[GUARDRAIL] Ualá omitida en parser Gemini genérico (fuente oficial es Ualá Next.js).")
    return []


SQL_UPDATE_UALA = """
UPDATE promociones
SET
    entidad = ?, tipo_entidad = ?, segmento = ?, rubro = ?, comercio = ?,
    dias_semana = COALESCE(NULLIF(NULLIF(TRIM(?), ''), 'Consultar'), dias_semana),
    porcentaje = ?,
    tope_reintegro = CASE
        WHEN ? > 0 THEN ?
        WHEN LOWER(TRIM(COALESCE(?, ''))) = 'sin tope' THEN 0
        WHEN COALESCE(tope_reintegro, 0) > 0 AND COALESCE(tope_reintegro, 0) < 100 THEN 0
        ELSE tope_reintegro
    END,
    frecuencia_tope = CASE
        WHEN LOWER(TRIM(COALESCE(?, ''))) = 'sin tope' THEN 'Sin tope'
        WHEN TRIM(COALESCE(frecuencia_tope, '')) IN ('', 'Consultar')
             AND TRIM(COALESCE(?, '')) NOT IN ('', 'Consultar')
        THEN ?
        ELSE frecuencia_tope
    END,
    medio_pago = ?, cuotas_sin_interes = ?,
    vigencia_detalle = CASE
        WHEN TRIM(COALESCE(vigencia_detalle, '')) IN ('', 'Vigente')
             AND TRIM(COALESCE(?, '')) NOT IN ('', 'Vigente')
        THEN ?
        ELSE vigencia_detalle
    END,
    fuente = ?, activa = ?, ultima_actualizacion = ?, programa_loyalty = ?, url_fuente = ?,
    estado_auditoria = ?, ultima_verificacion = ?,
    fecha_fin = COALESCE(NULLIF(?, ''), fecha_fin)
WHERE clave_externa = ? AND COALESCE(en_revision, 0) = 0
RETURNING id
"""

SQL_INSERT_UALA_IF_MISSING = """
INSERT INTO promociones (
    entidad, tipo_entidad, segmento, rubro, comercio, dias_semana,
    porcentaje, tope_reintegro, frecuencia_tope, medio_pago,
    cuotas_sin_interes, vigencia_detalle, fuente, activa,
    ultima_actualizacion, programa_loyalty, url_fuente,
    estado_auditoria, ultima_verificacion, fecha_fin,
    exclusiones_criticas, clave_externa
)
SELECT ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
WHERE NOT EXISTS (
    SELECT 1 FROM promociones WHERE clave_externa = ?
)
RETURNING id
"""


def _contar_filas_afectadas_turso(resultado_stmt: Any) -> int:
    """Interpreta la respuesta por sentencia de Turso (filas de RETURNING id o affected_row_count)."""
    if isinstance(resultado_stmt, list):
        return len(resultado_stmt)
    if isinstance(resultado_stmt, dict):
        return int(resultado_stmt.get("affected_row_count") or 0)
    if isinstance(resultado_stmt, int):
        return max(resultado_stmt, 0)
    return 0


SQL_MARCAR_UALA_VENCIDA = """
UPDATE promociones
SET activa = 0,
    estado_auditoria = 'Vencida',
    fecha_fin = COALESCE(NULLIF(?, ''), fecha_fin),
    ultima_actualizacion = ?
WHERE clave_externa = ? AND COALESCE(en_revision, 0) = 0
RETURNING id
"""

_MESES_ES_LARGO = {
    "enero": 1, "febrero": 2, "marzo": 3, "abril": 4, "mayo": 5, "junio": 6,
    "julio": 7, "agosto": 8, "septiembre": 9, "setiembre": 9, "octubre": 10,
    "noviembre": 11, "diciembre": 12,
}


def _extraer_fecha_es_larga(texto: Any) -> str:
    """Extrae fecha en español tipo '31 de julio 2027' o '31 de diciembre de 2026' -> YYYY-MM-DD."""
    s = str(texto or "").strip().lower()
    if not s:
        return ""
    fechas: List[str] = []
    for m in re.finditer(r"\b(\d{1,2})\s+de\s+([a-záéíóú]+)\s+(?:(?:de|del)\s+)?(\d{4})\b", s):
        dia = int(m.group(1))
        mes_txt = m.group(2)
        anio = int(m.group(3))
        mes = _MESES_ES_LARGO.get(mes_txt)
        if not mes:
            continue
        iso = validar_fecha_iso_estricta(f"{anio:04d}-{mes:02d}-{dia:02d}")
        if iso:
            fechas.append(iso)
    return max(fechas) if fechas else ""


def _resolver_fecha_fin_uala(item: dict, vigencia: str) -> str:
    """
    Resuelve `fecha_fin` para Ualá priorizando una fecha explícita más reciente en `vigencia`
    (ej. 'Hasta el 31 de julio 2027') si `item['fecha_fin']` vino vacía o quedó vencida/anterior.
    """
    f_item = validar_fecha_iso_estricta(item.get("fecha_fin"))
    f_vig = _extraer_fecha_es_larga(vigencia) or extraer_fecha_fin_desde_texto(vigencia)
    if f_vig and (not f_item or f_vig > f_item):
        return f_vig
    return f_item or f_vig


def _sync_uala_en_turso(
    pipeline_url: str,
    token: str,
    promos_uala: list[dict],
    *,
    hoy_iso: Optional[str] = None,
) -> tuple[int, int]:
    if not promos_uala:
        return (0, 0)
    hoy_ref = validar_fecha_iso_estricta(hoy_iso) or datetime.now(TZ_AR).strftime("%Y-%m-%d")
    stmts = []
    stmt_kinds: List[str] = []
    for item in promos_uala:
        saneada, _ = sanear_promo_antes_de_turso(item)
        pct_ok, motivo_pct, _ = validar_porcentaje_vs_vigencia_detalle(saneada)
        if not pct_ok:
            print(
                f"[GUARDRAIL] Ualá upsert omitido ({motivo_pct}) en "
                f"{item.get('comercio')}"
            )
            continue
        clave = item["clave_externa"]
        pct = int(saneada.get("porcentaje", item.get("porcentaje") or 0))
        tope = int(saneada.get("tope_reintegro", item.get("tope_reintegro") or 0))
        frecuencia = str(saneada.get("frecuencia_tope", item.get("frecuencia_tope") or "Consultar")).strip() or "Consultar"
        vigencia = saneada.get("vigencia_detalle", item.get("vigencia_detalle") or "Vigente")
        rubro = normalizar_rubro(str(saneada.get("rubro") or item.get("rubro") or "Otros"))
        fecha_fin = _resolver_fecha_fin_uala(item, vigencia)
        ultima_act = item["ultima_actualizacion"]

        if fecha_fin and fecha_fin < hoy_ref:
            # Promo vencida: NO insertar como activa ni reactivar; si existe (en_revision=0), marcarla vencida.
            stmts.append((SQL_MARCAR_UALA_VENCIDA, (fecha_fin, ultima_act, clave)))
            stmt_kinds.append("expire")
            continue

        entidad = item.get("entidad", "Ualá")
        tipo_entidad = item.get("tipo_entidad", "Billetera")
        segmento = item.get("segmento", "Cartera General")
        comercio = item["comercio"]
        dias_semana = item.get("dias_semana", "Consultar")
        medio_pago = item.get("medio_pago", "Ualá")
        cuotas = int(item.get("cuotas_sin_interes") or 0)
        fuente = item.get("fuente", "Ualá __NEXT_DATA__")
        activa = int(item.get("activa", 1))
        loyalty = item.get("programa_loyalty", "Descuento Directo")
        url_fuente = item.get("url_fuente", "https://www.uala.com.ar/")
        estado_aud = item.get("estado_auditoria", "Verificada")
        ultima_ver = item.get("ultima_verificacion", ultima_act)

        update_args = (
            entidad,
            tipo_entidad,
            segmento,
            rubro,
            comercio,
            dias_semana,
            pct,
            tope,
            tope,
            frecuencia,
            frecuencia,
            frecuencia,
            frecuencia,
            medio_pago,
            cuotas,
            vigencia,
            vigencia,
            fuente,
            activa,
            ultima_act,
            loyalty,
            url_fuente,
            estado_aud,
            ultima_ver,
            fecha_fin,
            clave,
        )
        insert_args = (
            entidad,
            tipo_entidad,
            segmento,
            rubro,
            comercio,
            dias_semana,
            pct,
            tope,
            frecuencia,
            medio_pago,
            cuotas,
            vigencia,
            fuente,
            activa,
            ultima_act,
            loyalty,
            url_fuente,
            estado_aud,
            ultima_ver,
            fecha_fin,
            item.get("exclusiones_criticas", ""),
            clave,
            clave,
        )
        stmts.append((SQL_UPDATE_UALA, update_args))
        stmt_kinds.append("update")
        stmts.append((SQL_INSERT_UALA_IF_MISSING, insert_args))
        stmt_kinds.append("insert")
    if not stmts:
        return (0, 0)
    resultados = turso_execute_pipeline(pipeline_url, token, stmts)
    insertadas = 0
    actualizadas = 0
    if isinstance(resultados, list):
        for res_item, kind in zip(resultados, stmt_kinds):
            afectadas = _contar_filas_afectadas_turso(res_item)
            if kind == "insert":
                insertadas += afectadas
            else:
                actualizadas += afectadas
    return (insertadas, actualizadas)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)
    if args.dry_run:
        hoy_iso = datetime.now(TZ_AR).strftime("%Y-%m-%d")
        filtro = normalizar_clave(args.fuente)
        feeds = [
            f for f in FEEDS_OFICIALES
            if not filtro or filtro in normalizar_clave(f"{f['entidad']} {f['nombre']} {f['url']}")
        ]
        bancos_ola1 = _filtrar_bancos_ola1(filtro)
        if not feeds and not bancos_ola1:
            print(f"[WARN] Ninguna fuente coincide con --fuente={args.fuente!r}.")
            return 1
        for feed in feeds:
            ok, estado, texto = consultar_portal_oficial(feed)
            promos = (
                desdoblar_promos_agrupadas(
                    parsear_promos_con_gemini(
                        entidad=feed["entidad"],
                        tipo_entidad=feed["tipo_entidad"],
                        url_fuente=feed["url"],
                        texto_web=texto,
                        hoy_iso=hoy_iso,
                    )
                )
                if ok
                else []
            )
            print(f"[DRY-RUN] {feed['entidad']}: ok={ok} | {estado} | parseadas={len(promos)}")
            for p in promos[:5]:
                print(
                    f"  - {p['comercio']} [{p['rubro']}] | {p['porcentaje']}% / "
                    f"{p['cuotas_sin_interes']}c | tope={p['tope_reintegro']} ({p['frecuencia_tope'] or '-'}) | "
                    f"{p['dias_semana']} | hasta {p['fecha_fin'] or '-'}"
                )
        if bancos_ola1:
            promos_ola1, logs_ola1 = recolectar_promos_bancos_ola1(
                hoy_iso=hoy_iso,
                filtro_entidad=filtro,
            )
            promos_ola1 = desdoblar_promos_agrupadas(promos_ola1)
            for log_line in logs_ola1:
                print(f"[DRY-RUN][OLA1] {log_line}")
            for cfg in bancos_ola1:
                ent_cfg = cfg["entidad"]
                promos_ent = [
                    p for p in promos_ola1
                    if normalizar_clave(str(p.get("entidad") or "")) == normalizar_clave(ent_cfg)
                ]
                print(f"[DRY-RUN] {ent_cfg} (Ola 1): ok={len(promos_ent) > 0} | parseadas={len(promos_ent)}")
                for p in promos_ent[:5]:
                    print(
                        f"  - {p['comercio']} [{p['rubro']}] | {p['porcentaje']}% / "
                        f"{p['cuotas_sin_interes']}c | tope={p['tope_reintegro']} ({p['frecuencia_tope'] or '-'}) | "
                        f"{p['dias_semana']} | hasta {p['fecha_fin'] or '-'}"
                    )
        return 0

    turso_url = os.getenv("TURSO_DATABASE_URL", "").strip()
    turso_token = os.getenv("TURSO_AUTH_TOKEN", "").strip()
    cache_clear_url = os.getenv("RENDER_CACHE_CLEAR_URL", RENDER_CACHE_CLEAR_URL_DEFAULT).strip()

    if not turso_url or not turso_token:
        msg = (
            "Faltan variables de entorno requeridas: TURSO_DATABASE_URL y TURSO_AUTH_TOKEN.\n"
            "Configuralas como secrets en GitHub Actions o exportalas localmente."
        )
        print(msg)
        ahora_str = datetime.now(TZ_AR).strftime("%d/%m/%Y %H:%M")
        enviar_notificacion_telegram(
            _formatear_mensaje_telegram(
                ahora_str=ahora_str,
                total_activas=None,
                fuentes_protegidas=[],
                estado_cache="No ejecutado",
                error_critico="Faltan variables de entorno TURSO_DATABASE_URL / TURSO_AUTH_TOKEN",
                mediodia=args.mediodia,
            )
        )
        return 1

    ejecutar_actualizacion_turso(
        turso_url=turso_url,
        turso_token=turso_token,
        cache_clear_url=cache_clear_url,
        mediodia=args.mediodia,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
