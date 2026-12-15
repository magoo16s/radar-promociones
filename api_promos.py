import base64
import os
import sqlite3
import re
import threading
import time
import unicodedata
from datetime import datetime
from typing import Any, Optional, List, Sequence, Tuple
import requests
from fastapi import FastAPI, HTTPException, Query
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

DB_PATH = "promos_bancarias.db"

app = FastAPI(
    title="Paseo de Beneficios API",
    description="API REST para consulta de promociones bancarias, simulador de ahorro real y reportes comunitarios (Web, Android e iOS).",
    version="1.0.0",
)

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
        "zara", "abasto", "unicenter", "palermo", "dot", "alcorta", "remera",
    },
    "Deportes y Calzado": {
        "deporte", "deportes", "zapatillas", "calzado", "gimnasio", "nike",
        "adidas", "dexter", "sportline",
    },
    "Cines, Librerías y Ocio": {
        "cine", "cines", "pelicula", "entradas", "libro", "libros", "libreria",
        "librerias", "teatro", "ocio", "hoyts", "cinemark", "yenny",
    },
    "Electro y Tecnología": {
        "electro", "electrodomesticos", "tecnologia", "celular", "celulares",
        "notebook", "tele", "televisor", "heladera", "lavarropas", "fravega",
        "megatone", "cetrogar", "musimundo",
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
}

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


def detectar_dia_en_pregunta(pregunta_norm: str) -> Optional[str]:
    if re.search(r"\b(que dias?|cual dia|cuando conviene|cuando hay|toda la semana|todos los dias)\b", pregunta_norm):
        return ""
    for clave, nombre in DIAS_MAP.items():
        if re.search(rf"\b{clave}\b", pregunta_norm):
            return nombre
    if re.search(r"\bhoy\b", pregunta_norm):
        return DIAS_SEMANA_ES[datetime.now().weekday()]
    if re.search(r"\bmanana\b", pregunta_norm):
        return DIAS_SEMANA_ES[(datetime.now().weekday() + 1) % 7]
    return None


def detectar_monto_en_pregunta(pregunta: str) -> Optional[float]:
    texto = normalizar_texto(pregunta)
    m_mil = re.search(r"(?:\$\s*)?(\d+(?:[.,]\d+)?)\s*(mil|lucas?)\b", texto)
    if m_mil:
        num = float(m_mil.group(1).replace(",", "."))
        return round(num * 1000.0, 2)

    m_pesos = re.search(r"\$\s*(\d{1,3}(?:\.\d{3})+|\d{3,})", pregunta)
    if not m_pesos:
        m_pesos = re.search(r"\b(\d{1,3}(?:\.\d{3})+|\d{4,})\s*(?:pesos|ars)\b", texto)
    if m_pesos:
        limpio = m_pesos.group(1).replace(".", "")
        try:
            val = float(limpio)
            if val > 0:
                return val
        except ValueError:
            return None
    return None


def consultar_promos_para_asistente(
    pregunta: str,
    bancos: Optional[List[str]] = None,
    dia: Optional[str] = None,
    monto: Optional[float] = None,
    max_items: int = 30,
):
    pregunta_norm = normalizar_texto(pregunta)
    dia_hoy = DIAS_SEMANA_ES[datetime.now().weekday()]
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

    dia_ref_norm = normalizar_texto(dia_referencia)
    filtradas = []
    for r in rows:
        item = dict(r)
        if bancos_norm and normalizar_texto(item.get("entidad", "")) not in bancos_norm:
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
            and re.search(rf"\b{re.escape(dia_ref_norm)}\b", normalizar_texto(item.get("dias_semana", "")))
        )
        filtradas.append(item)

    tokens = [
        t for t in re.findall(r"[a-z0-9]+", pregunta_norm)
        if len(t) >= 3 and t not in STOPWORDS_ES and t not in DIAS_MAP and not t.isdigit()
    ]
    rubros_objetivo = set()
    for rubro_nombre, sin_set in SINONIMOS_RUBRO.items():
        if any(tok in sin_set for tok in tokens):
            rubros_objetivo.add(normalizar_texto(rubro_nombre))

    puntuadas = []
    for item in filtradas:
        score = 0
        comercio_n = normalizar_texto(item.get("comercio", ""))
        rubro_n = normalizar_texto(item.get("rubro", ""))
        entidad_n = normalizar_texto(item.get("entidad", ""))
        extras_n = normalizar_texto(
            " ".join([
                str(item.get("medio_pago") or ""),
                str(item.get("rail_pago") or ""),
                str(item.get("segmento") or ""),
                str(item.get("vigencia_detalle") or ""),
                str(item.get("programa_loyalty") or ""),
            ])
        )

        if rubro_n in rubros_objetivo:
            score += 4
        for tok in tokens:
            if tok in comercio_n:
                score += 5
            elif tok in entidad_n:
                score += 4
            elif tok in rubro_n:
                score += 3
            elif tok in extras_n:
                score += 2
        puntuadas.append((score, item))

    con_match = [par for par in puntuadas if par[0] > 0]
    seleccion = con_match if con_match else puntuadas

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
    cupo_hoy = min(8, max_items // 3)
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

    return items_finales, {
        "bancos": bancos_limpios,
        "dia": dia_referencia,
        "dia_hoy": dia_hoy,
        "monto": monto_efectivo,
        "total_disponibles": len(filtradas),
    }


def armar_contexto_promos(items: List[dict], filtros: dict) -> str:
    bancos_txt = ", ".join(filtros["bancos"]) if filtros["bancos"] else "Todos los bancos y billeteras"
    dia_ref = filtros["dia"] or DIAS_SEMANA_ES[datetime.now().weekday()]
    dia_hoy = filtros.get("dia_hoy") or dia_ref
    monto = filtros["monto"]
    monto_txt = (
        fmt_pesos_ar(monto)
        if monto and monto > 0
        else "No especificado (no asumir ni inventar un monto de compra)"
    )

    encabezado = (
        f"CONTEXTO DEL USUARIO:\n"
        f"- Bancos/billeteras filtrados: {bancos_txt}\n"
        f"- Día actual/seleccionado de referencia: {dia_ref} (hoy calendario: {dia_hoy})\n"
        f"- Alcance de promos consultadas: Toda la semana completa (no filtrado solo al día de referencia)\n"
        f"- Monto de compra de referencia: {monto_txt}\n"
        f"- Total de promos vigentes de toda la semana para esos bancos: {filtros['total_disponibles']} "
        f"(mostrando {len(items)} más relevantes)\n\n"
    )

    if not items:
        return (
            encabezado
            + "PROMOCIONES DISPONIBLES:\n"
            + "(Ninguna promoción activa en la base coincide con los bancos indicados.)"
        )

    lineas = ["PROMOCIONES DISPONIBLES DE TODA LA SEMANA (única fuente válida):"]
    for p in items:
        seg = p.get("segmento") or ""
        ent_label = f"{p['entidad']} ({seg})" if seg and seg != "Cartera General" else p["entidad"]
        porcentaje = float(p.get("porcentaje") or 0)
        tope = float(p.get("tope_reintegro") or 0)
        tope_txt = f"{fmt_pesos_ar(tope)} ({p.get('frecuencia_tope') or 'según bases'})" if tope > 0 else "Sin tope fijo"
        pago = p.get("rail_pago") or p.get("medio_pago") or "Según condiciones"
        marca_dia = f"Vigente {dia_ref}" if p.get("aplica_dia_referencia") else "Otro día de la semana"
        partes = [
            f"[{marca_dia}] {ent_label}",
            f"Rubro: {p['rubro']}",
            f"Comercio: {p['comercio']}",
            f"{p['porcentaje']}% OFF",
            f"Tope: {tope_txt}",
            f"Días: {p['dias_semana']}",
            f"Pago: {pago}",
        ]
        if tope > 0 and porcentaje > 0:
            gasto_max_tope = round(tope / (porcentaje / 100.0), 2)
            partes.append(f"Gasto máx. para aprovechar el tope: {fmt_pesos_ar(gasto_max_tope)}")
        programa = (p.get("programa_loyalty") or "").strip()
        if programa and programa != "Descuento Directo":
            partes.append(f"Programa: {programa}")
        if p.get("cuotas_sin_interes") and int(p["cuotas_sin_interes"]) > 0:
            partes.append(f"Cuotas: {int(p['cuotas_sin_interes'])} s/i")
        if p.get("estado_acumulable"):
            partes.append(f"Acumulabilidad: {p['estado_acumulable']}")
        if p.get("exclusiones_criticas"):
            partes.append(f"Exclusiones: {p['exclusiones_criticas']}")
        if monto and monto > 0:
            bruto = monto * (porcentaje / 100.0)
            if tope > 0 and bruto >= tope:
                nota_tope = "alcanza el tope"
            elif tope > 0:
                nota_tope = "no alcanza el tope"
            else:
                nota_tope = "sin tope fijo"
            partes.append(
                f"Cálculo para {fmt_pesos_ar(monto)}: ahorrás {fmt_pesos_ar(p['ahorro_simulado'])}, "
                f"pagás {fmt_pesos_ar(p['neto_simulado'])} ({nota_tope})"
            )
        lineas.append("- " + " | ".join(partes))

    return encabezado + "\n".join(lineas)


SYSTEM_PROMPT_ASISTENTE = (
    "Sos el asistente virtual de Radar de Promociones, una aplicación argentina de descuentos bancarios y billeteras.\n"
    "Respondé siempre en español rioplatense claro, cercano y profesional (usá voseo: podés, pagás, ahorrás, tenés).\n\n"
    "Reglas obligatorias:\n"
    "1. Usá EXCLUSIVAMENTE las promociones listadas en PROMOCIONES DISPONIBLES DE TODA LA SEMANA. "
    "Jamás inventes bancos, comercios, porcentajes, topes, programas, cuotas ni días que no estén explícitamente en esa lista.\n"
    "2. Siempre recomendá qué día de la semana conviene comprar o cargar para maximizar el ahorro, evaluando todas las promos de la semana.\n"
    "3. Compará explícitamente el día actual/seleccionado de referencia contra el mejor día de la semana: "
    "si hoy (o el día de referencia) NO es el mejor día porque otro día tiene una promo superior (por porcentaje, tope, programa loyalty o ahorro neto), "
    "decilo directo desde el principio. Si el usuario indicó un monto, mostrá la comparación concreta de ahorro en pesos (ej. cuánto ahorrás hoy —o si hoy no hay promo— vs. cuánto ahorrás esperando al mejor día y la diferencia). "
    "Si NO indicó un monto, compará por porcentaje de descuento, tope de reintegro y gasto máximo para aprovechar el tope.\n"
    "4. Si el día de referencia ya es el mejor día de la semana, confirmalo y destacá por qué conviene aprovecharlo.\n"
    "5. Si no hay promociones que coincidan con lo pedido, decilo con total honestidad y sugerí agregar más bancos en 'Mis Bancos'.\n"
    "6. Manejo del monto de compra:\n"
    "   - Si el usuario NO especifica un monto (ni en el campo de monto ni en el texto de su pregunta), mostrá todas las promociones relevantes indicando el porcentaje de descuento, el tope de reintegro y el gasto máximo para aprovechar el tope (si tiene tope fijo). JAMÁS inventes ni asumas un monto de compra (como $25.000 u otro importe de ejemplo).\n"
    "   - Solo calculá el ahorro exacto en pesos y el neto a pagar si el usuario indica un monto explícitamente: ahorro = min(monto * porcentaje / 100, tope) cuando hay tope > 0; neto = monto - ahorro. Mostrá los importes en pesos argentinos (ej. $7.500) e indicá solo si realmente alcanza el tope.\n"
    "7. Mencioná de forma breve el día de vigencia, cómo pagar (por ejemplo QR MODO o tarjeta) y exclusiones críticas si corresponden.\n"
    "8. No uses emojis. Mantené respuestas concisas, claras y fáciles de leer tanto en celular como en escritorio."
)


def llamar_proveedor_ia(system_prompt: str, user_prompt: str) -> tuple[str, str]:
    provider = os.getenv("AI_PROVIDER", "gemini").strip().lower() or "gemini"

    if provider == "gemini":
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
        try:
            client = genai.Client(api_key=api_key)
            resp = client.models.generate_content(
                model=model_name,
                contents=user_prompt,
                config=types.GenerateContentConfig(
                    system_instruction=system_prompt,
                    temperature=0.2,
                    max_output_tokens=700,
                ),
            )
            texto = (resp.text or "").strip()
            if not texto:
                raise RuntimeError("Respuesta vacía del modelo Gemini.")
            return texto, "gemini"
        except HTTPException:
            raise
        except Exception as exc:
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
            client = anthropic.Anthropic(api_key=api_key)
            resp = client.messages.create(
                model=model_name,
                max_tokens=700,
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

SQL_PROMOS_VIGENTES = (
    "SELECT * FROM promociones "
    "WHERE activa = 1 AND COALESCE(estado_auditoria, 'Verificada') != 'Vencida'"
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
_cache_lock = threading.Lock()
_promos_cache = {
    "data": None,
    "expires_at": 0.0,
}
_schema_lock = threading.Lock()
_schema_asegurado_por_backend: set = set()


def asegurar_columnas_reportes() -> None:
    """
    Asegura de forma segura (idempotente) que la tabla promociones tenga las columnas
    reportes (INTEGER DEFAULT 0), en_revision (INTEGER DEFAULT 0),
    ultima_verificacion (TEXT DEFAULT '') y url_fuente (TEXT DEFAULT ''),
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

            for sql, params in alter_stmts:
                try:
                    turso_execute_pipeline([(sql, params)])
                except RuntimeError as exc:
                    if "duplicate column name" not in str(exc).lower():
                        raise
        else:
            conn = get_db()
            try:
                cur = conn.cursor()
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
                conn.commit()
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


def _coincide_dia_promo(dias_semana: str, dia_buscado: str) -> int:
    """Devuelve 2 si coincide el día exacto, 1 si es 'Todos los días', 0 si no coincide."""
    dia_norm = normalizar_texto(dia_buscado)
    if not dia_norm or dia_norm in {"todos", "todos los dias"}:
        return 2
    dias_norm = normalizar_texto(dias_semana)
    if re.search(rf"\b{re.escape(dia_norm)}\b", dias_norm):
        return 2
    if "todos los dias" in dias_norm:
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
    ahora = datetime.now().strftime("%d/%m/%Y %H:%M")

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


def get_promos_vigentes() -> List[dict]:
    """Devuelve las promociones activas y no vencidas desde caché en memoria (TTL 10 min)."""
    with _cache_lock:
        ahora = time.monotonic()
        if _promos_cache["data"] is not None and ahora < _promos_cache["expires_at"]:
            return _promos_cache["data"]

        if usar_turso():
            try:
                asegurar_columnas_reportes()
                data = turso_query(SQL_PROMOS_VIGENTES)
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
                rows = cur.execute(SQL_PROMOS_VIGENTES).fetchall()
                data = [dict(r) for r in rows]
            finally:
                conn.close()

        _promos_cache["data"] = data
        _promos_cache["expires_at"] = time.monotonic() + CACHE_TTL_SECONDS
        return data


def clear_promos_cache() -> None:
    """Invalida el caché en memoria de promociones."""
    with _cache_lock:
        _promos_cache["data"] = None
        _promos_cache["expires_at"] = 0.0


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
    return {"status": "ok", "cache_cleared": True}

@app.get("/promos")
def listar_promociones(
    entidades: Optional[str] = Query(None, description="Entidades separadas por coma, ej: Banco Macro,BBVA"),
    rubro: Optional[str] = Query(None, description="Rubro exacto, ej: Supermercados, Gastronomía"),
    dia: Optional[str] = Query(None, description="Día puntual, ej: Miércoles, Domingo"),
    zona: Optional[str] = Query(None, description="Zona geográfica, ej: AMBA"),
    solo_verificadas: bool = Query(False, description="Excluir promociones en revisión"),
    monto_simulador: float = Query(0.0, ge=0, description="Monto de compra para calcular reintegro real en pesos"),
):
    rows = get_promos_vigentes()

    ent_list = [e.strip().lower() for e in entidades.split(",") if e.strip()] if entidades else []
    resultados = []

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
        if solo_verificadas and (en_revision or item.get("estado_auditoria") != "Verificada"):
            continue
        if ent_list and item["entidad"].lower() not in ent_list:
            continue
        if rubro and rubro.lower() != "todos" and item["rubro"].lower() != rubro.lower():
            continue
        if dia and dia.lower() != "todos los días":
            if not re.search(rf"\b{re.escape(dia)}\b", str(item.get("dias_semana", "")), flags=re.I):
                continue
        if zona and zona.lower() != "todo el país":
            z_item = str(item.get("zona_geografica", "Todo el país")).lower()
            if z_item != "todo el país" and zona.lower() not in z_item:
                continue

        ahorro, neto = calcular_ahorro(
            float(item.get("porcentaje") or 0),
            float(item.get("tope_reintegro") or 0),
            monto_simulador,
        )
        item["ahorro_simulado"] = ahorro
        item["neto_simulado"] = neto
        resultados.append(item)

    if monto_simulador > 0:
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

@app.get("/combos")
def listar_combos(dia: Optional[str] = Query(None, description="Día de la semana, ej: Domingo")):
    rows = get_promos_vigentes()

    validas = []
    for r in rows:
        item = dict(r)
        estado_auditoria = "Verificada" if item.get("estado_auditoria") is None else item.get("estado_auditoria")
        en_revision = int(item.get("en_revision") or 0) == 1
        if en_revision or estado_auditoria != "Verificada" or float(item.get("porcentaje") or 0) <= 0:
            continue
        if str(item.get("estado_acumulable", "")).startswith("No acumulable"):
            continue
        if dia and not re.search(rf"\b{re.escape(dia)}\b", str(item.get("dias_semana", "")), flags=re.I):
            continue
        validas.append(item)

    billeteras = {"MODO", "Mercado Pago", "Personal Pay", "Ualá", "Naranja X", "Cuenta DNI", "Buepp"}
    combos = []
    vistas = set()
    for i in range(len(validas)):
        for j in range(i + 1, len(validas)):
            a, b = validas[i], validas[j]
            if a["entidad"] == b["entidad"] or a["rubro"] != b["rubro"]:
                continue
            if (a["entidad"] in billeteras) == (b["entidad"] in billeteras):
                continue
            coms_a = {c.strip().lower() for c in str(a["comercio"]).split("/") if c.strip()}
            coms_b = {c.strip().lower() for c in str(b["comercio"]).split("/") if c.strip()}
            comun = coms_a.intersection(coms_b)
            if not comun:
                continue
            com_nombre = sorted(comun)[0].title()
            clave = tuple(sorted([a["entidad"], b["entidad"]]) + [com_nombre])
            if clave in vistas:
                continue
            vistas.add(clave)
            combos.append({
                "comercio": com_nombre,
                "rubro": a["rubro"],
                "entidad_1": a["entidad"],
                "porcentaje_1": int(a["porcentaje"]),
                "entidad_2": b["entidad"],
                "porcentaje_2": int(b["porcentaje"]),
                "porcentaje_combinado": int(a["porcentaje"]) + int(b["porcentaje"]),
                "paso_1": a.get("rail_pago") or a["medio_pago"],
                "paso_2": b.get("rail_pago") or b["medio_pago"],
            })

    return {"total": len(combos), "items": combos[:10]}


@app.post("/asistente")
def consultar_asistente(payload: AsistenteIn):
    pregunta = payload.pregunta.strip()
    if not pregunta:
        raise HTTPException(status_code=400, detail="La pregunta no puede estar vacía.")

    items, filtros = consultar_promos_para_asistente(
        pregunta=pregunta,
        bancos=payload.bancos,
        dia=payload.dia,
        monto=payload.monto,
    )
    contexto = armar_contexto_promos(items, filtros)
    user_prompt = f"{contexto}\n\nPREGUNTA DEL USUARIO:\n{pregunta}"

    respuesta, provider = llamar_proveedor_ia(SYSTEM_PROMPT_ASISTENTE, user_prompt)
    return {
        "respuesta": respuesta,
        "provider": provider,
        "promos_consultadas": len(items),
        "filtros_aplicados": {
            "bancos": filtros["bancos"],
            "dia": filtros["dia"],
            "monto": filtros["monto"],
        },
    }


@app.get("/app")
def servir_pwa():
    return FileResponse("mobile_pwa/index.html")

@app.get("/", include_in_schema=False)
def serve_root():
    return FileResponse("mobile_pwa/index.html")

@app.get("/manifest.json", include_in_schema=False)
def serve_manifest():
    return FileResponse("mobile_pwa/manifest.json", media_type="application/manifest+json")

@app.get("/service-worker.js", include_in_schema=False)
def serve_sw():
    return FileResponse("mobile_pwa/service-worker.js", media_type="application/javascript")

@app.get("/icon.svg", include_in_schema=False)
def serve_icon():
    return FileResponse("mobile_pwa/icon.svg", media_type="image/svg+xml")

app.mount("/pwa", StaticFiles(directory="mobile_pwa"), name="pwa")

