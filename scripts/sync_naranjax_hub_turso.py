#!/usr/bin/env python3
"""
Sincroniza promociones de Naranja X (snapshot local del endpoint `aspects`) hacia Turso.

Modo seguro:
  - Dry-run por defecto (no escribe en Turso sin `--apply`).
  - Nunca ejecuta DELETE ni modifica archivos de entrada.
  - En UPDATE protege overrides manuales (`tope_reintegro`, `frecuencia_tope`,
    `dias_semana`, `vigencia_detalle`) y filas con `en_revision = 1`.

Uso:
  - Dry-run:
      .venv/bin/python scripts/sync_naranjax_hub_turso.py
  - Aplicar en Turso:
      .venv/bin/python scripts/sync_naranjax_hub_turso.py --apply
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.request
from datetime import date, datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import actualizar_promos_turso as apt  # noqa: E402

CANDIDATAS_PATH = ROOT_DIR / "data" / "naranjax_hub_candidatas.json"
DEFAULT_URL_FUENTE = "https://www.naranjax.com/beneficios"

CANAL_MAP: Dict[str, str] = {
    "online": "Solo online",
    "presencial": "Solo presencial en local",
    "ambos": "Presencial y tienda online oficial",
}

RUBRO_MAP_NORM: Dict[str, str] = {
    "supermercados": "Supermercados",
    "supermercado": "Supermercados",
    "super": "Supermercados",
    "alimentos y bebidas": "Supermercados",
    "alimentos": "Supermercados",
    "mayoristas": "Supermercados",
    "gastronomia": "Gastronomía",
    "restaurantes": "Gastronomía",
    "comida": "Gastronomía",
    "heladerias": "Gastronomía",
    "cafeterias": "Gastronomía",
    "delivery": "Gastronomía",
    "indumentaria": "Indumentaria y Shoppings",
    "indumentaria y calzado": "Indumentaria y Shoppings",
    "indumentaria y accesorios": "Indumentaria y Shoppings",
    "moda": "Indumentaria y Shoppings",
    "moda y accesorios": "Indumentaria y Shoppings",
    "shoppings": "Indumentaria y Shoppings",
    "deportes": "Deportes y Calzado",
    "deportes y calzado": "Deportes y Calzado",
    "calzado": "Deportes y Calzado",
    "farmacias": "Farmacias y Perfumerías",
    "farmacia": "Farmacias y Perfumerías",
    "farmacias y perfumerias": "Farmacias y Perfumerías",
    "perfumeria": "Farmacias y Perfumerías",
    "perfumerias": "Farmacias y Perfumerías",
    "belleza": "Farmacias y Perfumerías",
    "belleza y cuidado personal": "Farmacias y Perfumerías",
    "salud y belleza": "Farmacias y Perfumerías",
    "salud": "Salud",
    "opticas": "Salud",
    "hogar": "Hogar y Construcción",
    "hogar y deco": "Hogar y Construcción",
    "hogar y decoracion": "Hogar y Construcción",
    "hogar y construccion": "Hogar y Construcción",
    "construccion": "Hogar y Construcción",
    "electro": "Electro y Tecnología",
    "tecnologia": "Electro y Tecnología",
    "electro y tecnologia": "Electro y Tecnología",
    "electrodomesticos": "Electro y Tecnología",
    "turismo": "Turismo",
    "viajes": "Turismo",
    "viajes y turismo": "Turismo",
    "hoteles": "Turismo",
    "aerolineas": "Turismo",
    "pasajes": "Turismo",
    "transporte": "Transporte y Movilidad",
    "movilidad": "Transporte y Movilidad",
    "transporte y movilidad": "Transporte y Movilidad",
    "combustibles": "Combustibles",
    "combustible": "Combustibles",
    "estaciones de servicio": "Combustibles",
    "entretenimiento": "Cines, Librerías y Ocio",
    "cines": "Cines, Librerías y Ocio",
    "espectaculos": "Cines, Librerías y Ocio",
    "ocio": "Cines, Librerías y Ocio",
    "librerias": "Cines, Librerías y Ocio",
    "libreria": "Cines, Librerías y Ocio",
    "educacion": "Educación",
    "cursos": "Educación",
    "mascotas": "Mascotas",
    "veterinarias": "Mascotas",
    "jugueterias": "Jugueterías",
    "juguetes": "Jugueterías",
    "ninos": "Jugueterías",
    "bebes y ninos": "Jugueterías",
    "carnicerias": "Carnicerías y Granjas",
    "comercios de barrio": "Comercios de Barrio",
}

_ORDEN_DIAS = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"]
_DIAS_RANGO_MAP = {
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
            rows = []
            for r in res.get("rows", []):
                rows.append({cols[i]: apt._turso_decode_value(r[i]) for i in range(len(cols))})
            results.append({"cols": cols, "rows": rows})
    return results


def _extraer_texto_tag(tag: Any) -> str:
    if isinstance(tag, str):
        return " ".join(tag.split()).strip()
    if not isinstance(tag, dict):
        return ""
    partes: List[str] = []
    for key in ("text", "label", "value", "title", "description", "name"):
        val = tag.get(key)
        if isinstance(val, str) and val.strip():
            limpio = " ".join(val.split()).strip()
            if limpio not in partes:
                partes.append(limpio)
    return " ".join(partes).strip()


def _tags_por_tipo(binder: dict, tipo: str) -> List[str]:
    target = tipo.strip().lower()
    salida: List[str] = []
    for tag in binder.get("tags") or []:
        if not isinstance(tag, dict):
            continue
        t = str(tag.get("type") or "").strip().lower()
        if t == target:
            txt = _extraer_texto_tag(tag)
            if txt:
                salida.append(txt)
    return salida


def _parsear_fecha_nx(valor: Any) -> str:
    """Convierte DD/MM/YYYY o YYYY-MM-DD (incluso con timestamp ISO) a YYYY-MM-DD estricto."""
    txt = str(valor or "").strip()
    if not txt:
        return ""
    m_iso = re.match(r"^(\d{4}-\d{2}-\d{2})(?:[T\s].*)?$", txt)
    if m_iso:
        return apt.validar_fecha_iso_estricta(m_iso.group(1))
    m_dmy = re.match(r"^(\d{1,2})/(\d{1,2})/(\d{4})$", txt)
    if m_dmy:
        dd, mm, yyyy = int(m_dmy.group(1)), int(m_dmy.group(2)), int(m_dmy.group(3))
        try:
            return date(yyyy, mm, dd).isoformat()
        except ValueError:
            return ""
    return ""


def _normalizar_dias_nx(raw_text: str) -> str:
    """Normaliza expresiones como 'Todos los días', 'Los martes', 'Lunes y martes', 'De lunes a viernes'."""
    s = " ".join(str(raw_text or "").split()).strip()
    if not s:
        return ""
    clave = apt.normalizar_clave(s)
    if any(k in clave for k in ("todos los dias", "todo los dias", "diario", "lunes a domingo")):
        return "Todos los días"

    encontrados: set[int] = set()
    if "fines de semana" in clave or "fin de semana" in clave:
        encontrados.update({5, 6})

    # Rangos tipo "lunes a viernes" / "de martes a jueves"
    for m in re.finditer(
        r"\b(lunes|lun|martes|mar|miercoles|mie|jueves|jue|viernes|vie|sabados?|sab|domingos?|dom)"
        r"\s+a\s+"
        r"(lunes|lun|martes|mar|miercoles|mie|jueves|jue|viernes|vie|sabados?|sab|domingos?|dom)\b",
        clave,
    ):
        ini = _DIAS_RANGO_MAP[m.group(1)]
        fin = _DIAS_RANGO_MAP[m.group(2)]
        idx = ini
        while True:
            encontrados.add(idx)
            if idx == fin:
                break
            idx = (idx + 1) % 7

    for tok in re.split(r"[,;/|\s]+", clave):
        if tok in _DIAS_RANGO_MAP:
            encontrados.add(_DIAS_RANGO_MAP[tok])

    if not encontrados:
        return ""
    if len(encontrados) == 7:
        return "Todos los días"
    return ", ".join(_ORDEN_DIAS[i] for i in sorted(encontrados))


def _parsear_rubro_nx(binder: dict, comercio: str) -> str:
    candidatos: List[str] = []
    cat = binder.get("category")
    if isinstance(cat, dict):
        for k in ("name", "title", "label"):
            v = cat.get(k)
            if isinstance(v, str) and v.strip():
                candidatos.append(v.strip())
        for sub_k in ("subCategory", "subcategory", "subCategories", "subcategories"):
            sub = cat.get(sub_k)
            if isinstance(sub, dict):
                v = sub.get("name") or sub.get("title")
                if isinstance(v, str) and v.strip():
                    candidatos.append(v.strip())
            elif isinstance(sub, list):
                for item in sub:
                    if isinstance(item, dict) and isinstance(item.get("name"), str) and item["name"].strip():
                        candidatos.append(item["name"].strip())
                    elif isinstance(item, str) and item.strip():
                        candidatos.append(item.strip())
            elif isinstance(sub, str) and sub.strip():
                candidatos.append(sub.strip())
    elif isinstance(cat, str) and cat.strip():
        candidatos.append(cat.strip())

    for sub_k in ("subCategory", "subcategory"):
        sub = binder.get(sub_k)
        if isinstance(sub, dict) and isinstance(sub.get("name"), str) and sub["name"].strip():
            candidatos.append(sub["name"].strip())
        elif isinstance(sub, str) and sub.strip():
            candidatos.append(sub.strip())

    for raw in candidatos:
        clave = apt.normalizar_clave(raw)
        if clave in RUBRO_MAP_NORM:
            return RUBRO_MAP_NORM[clave]
        norm_apt = apt.normalizar_rubro(raw)
        if norm_apt != "Otros":
            return norm_apt

    base = candidatos[0] if candidatos else ""
    inferido = apt.inferir_rubro_por_comercio(comercio, base)
    if inferido and inferido != "Otros":
        return inferido
    return "Otros"


def _parsear_beneficio_titulo(title: str, plans: Sequence[dict]) -> Tuple[int, int]:
    """Extrae (porcentaje, cuotas_sin_interes) desde binder['title'] (y plans activos como fallback)."""
    txt = " ".join(str(title or "").split()).strip()
    porcentaje = 0
    cuotas = 0

    pcts = [
        int(m.group(1))
        for m in re.finditer(r"(\d{1,2})\s*%", txt)
        if 1 <= int(m.group(1)) <= 80
    ]
    if pcts:
        porcentaje = max(pcts)

    # Cuotas sin/cero interés explícitas en título
    cuotas_hits: List[int] = []
    for m in re.finditer(
        r"(\d{1,2})\s*cuotas?\s*(?:sin\s*inter[eé]s|cero\s*inter[eé]s|s/\s*inter[eé]s|sin\s*recargo|fijas\s*sin\s*inter[eé]s)",
        txt,
        flags=re.IGNORECASE,
    ):
        c = int(m.group(1))
        if 1 <= c <= 36:
            cuotas_hits.append(c)

    if not cuotas_hits and re.search(r"(?:sin|cero|s/)\s*inter[eé]s", txt, flags=re.IGNORECASE):
        for m in re.finditer(r"(\d{1,2})\s*cuotas?", txt, flags=re.IGNORECASE):
            c = int(m.group(1))
            if 1 <= c <= 36:
                cuotas_hits.append(c)

    if cuotas_hits:
        cuotas = max(cuotas_hits)

    # Fallback no inventado: solo si el título no trajo ni % ni cuotas, revisar campos estructurados en plans
    if porcentaje == 0 and cuotas == 0:
        for pl in plans:
            if not isinstance(pl, dict):
                continue
            for k in ("discountPercentage", "discount", "percentage"):
                val = pl.get(k)
                if isinstance(val, (int, float)) and not isinstance(val, bool) and 1 <= int(val) <= 80:
                    porcentaje = max(porcentaje, int(round(val)))
            for k in ("installments", "quotas", "cuotas"):
                val = pl.get(k)
                if isinstance(val, (int, float)) and not isinstance(val, bool) and 1 <= int(val) <= 36:
                    # Solo tomar cuotas si el plan indica tasa 0 / sin interés
                    interest = pl.get("interest", pl.get("tna", pl.get("cft")))
                    if interest in (0, 0.0, "0", "0%", "0,00%", False, None):
                        cuotas = max(cuotas, int(round(val)))

    return porcentaje, cuotas


def _parsear_tope_refund(refund_tags: Sequence[str]) -> Tuple[int, str]:
    """
    Extrae (tope_reintegro, frecuencia_tope) desde tags con type == 'refund'.
    Convención Turso:
      - 'Sin tope' -> (0, 'Sin tope')
      - '$ 9.500, por persona, por semana' -> (9500, 'Por semana')
      - '$ 15.000, por transacción' -> (15000, 'Por transacción')
      - Sin tag refund -> (0, 'Consultar en app')
    """
    joined = " | ".join(t for t in refund_tags if t).strip()
    if not joined:
        return 0, "Consultar en app"

    low = apt.normalizar_clave(joined)
    if any(frase in low for frase in ("sin tope", "sin limite")):
        return 0, "Sin tope"

    tope = 0
    m = re.search(r"\$\s*([\d.]+)(?:,\d{1,2})?", joined)
    if m:
        num = m.group(1).replace(".", "")
        if num.isdigit():
            val = int(num)
            if not apt.es_tope_anomalo(val)[0]:
                tope = val

    if "por semana" in low or "semanal" in low:
        freq = "Por semana"
    elif any(k in low for k in ("por transaccion", "por compra", "por operacion", "por consumo", "por ticket")):
        freq = "Por transacción"
    elif "por dia" in low or "diario" in low:
        freq = "Por día"
    elif "por mes" in low or "mensual" in low:
        freq = "Por mes"
    elif any(k in low for k in ("por vigencia", "por campana", "por promocion", "por cuenta", "por persona")):
        freq = "Por banco / campaña"
    else:
        freq = "Por mes" if tope > 0 else "Consultar en app"

    return tope, freq


def _extraer_fechas_planes(binder: dict, hoy_iso: str) -> Tuple[str, str, List[dict], bool]:
    """
    Devuelve (fecha_inicio, fecha_fin, active_plans, todos_vencidos).
    Prioriza plans con status == 'CURRENT'; si no hay status, filtra por vigencia al día `hoy_iso`.
    """
    plans_raw = binder.get("plans") or []
    plans = [p for p in plans_raw if isinstance(p, dict)]
    if not plans:
        return "", "", [], False

    def _fechas_de_plan(pl: dict) -> List[Tuple[str, str]]:
        pares: List[Tuple[str, str]] = []
        days_obj = pl.get("days")
        if isinstance(days_obj, dict):
            f_ini = _parsear_fecha_nx(days_obj.get("dateFrom"))
            f_fin = _parsear_fecha_nx(days_obj.get("dateTo"))
            if f_ini or f_fin:
                pares.append((f_ini, f_fin))
        elif isinstance(days_obj, list):
            for d_item in days_obj:
                if isinstance(d_item, dict):
                    f_ini = _parsear_fecha_nx(d_item.get("dateFrom"))
                    f_fin = _parsear_fecha_nx(d_item.get("dateTo"))
                    if f_ini or f_fin:
                        pares.append((f_ini, f_fin))
        if not pares:
            f_ini = _parsear_fecha_nx(pl.get("dateFrom"))
            f_fin = _parsear_fecha_nx(pl.get("dateTo"))
            if f_ini or f_fin:
                pares.append((f_ini, f_fin))
        return pares

    current_plans = [p for p in plans if str(p.get("status") or "").strip().upper() == "CURRENT"]
    candidatos = current_plans if current_plans else plans

    activos: List[dict] = []
    fechas_ini: List[str] = []
    fechas_fin: List[str] = []
    tuvo_fechas = False

    for pl in candidatos:
        pares = _fechas_de_plan(pl)
        if not pares:
            activos.append(pl)
            continue
        tuvo_fechas = True
        plan_vigente = False
        for f_ini, f_fin in pares:
            if hoy_iso and f_fin and f_fin < hoy_iso:
                continue
            plan_vigente = True
            if f_ini:
                fechas_ini.append(f_ini)
            if f_fin:
                fechas_fin.append(f_fin)
        if plan_vigente:
            activos.append(pl)

    if tuvo_fechas and not activos:
        return "", "", [], True

    fecha_inicio = min(fechas_ini) if fechas_ini else ""
    fecha_fin = max(fechas_fin) if fechas_fin else ""
    return fecha_inicio, fecha_fin, activos, False


def _inferir_canal(binder: dict, comercio: str, active_plans: Sequence[dict]) -> Tuple[str, str]:
    """
    Infere (canal_slug, canal_valido) con convención del repo:
      - 'online'     -> 'Solo online'
      - 'presencial' -> 'Solo presencial en local'
      - 'ambos'      -> 'Presencial y tienda online oficial'
    """
    slug = str(binder.get("slug") or "").strip().lower()
    comercio_low = apt.normalizar_clave(comercio)
    title_low = apt.normalizar_clave(str(binder.get("title") or ""))

    if "online" in comercio_low or "online" in slug:
        return "online", CANAL_MAP["online"]

    # Revisar tags / campos de canal en binder y plans activos sin inventar
    textos_canal: List[str] = []
    for key in ("channel", "channels", "modality", "redemptionChannel", "storeType"):
        val = binder.get(key)
        if isinstance(val, str) and val.strip():
            textos_canal.append(val.strip())
        elif isinstance(val, list):
            textos_canal.extend(str(v).strip() for v in val if v)

    for tag in binder.get("tags") or []:
        if isinstance(tag, dict):
            t_type = str(tag.get("type") or "").strip().lower()
            if t_type in ("channel", "modality", "store", "online", "in_store", "instore"):
                txt = _extraer_texto_tag(tag)
                if txt:
                    textos_canal.append(txt)

    for pl in active_plans:
        if not isinstance(pl, dict):
            continue
        for key in ("channel", "channels", "modality", "redemptionChannel"):
            val = pl.get(key)
            if isinstance(val, str) and val.strip():
                textos_canal.append(val.strip())
            elif isinstance(val, list):
                textos_canal.extend(str(v).strip() for v in val if v)

    ctx = apt.normalizar_clave(" ".join(textos_canal + [title_low]))
    has_online = any(k in ctx for k in ("online", "ecommerce", "e-commerce", "tienda web", "solo web"))
    has_presencial = any(
        k in ctx
        for k in ("presencial", "in-store", "instore", "physical", "sucursal", "locales adheridos", "en local")
    )

    if has_online and not has_presencial:
        return "online", CANAL_MAP["online"]
    if has_presencial and not has_online:
        return "presencial", CANAL_MAP["presencial"]
    return "ambos", CANAL_MAP["ambos"]


def _formatear_pesos(monto: int) -> str:
    return f"${monto:,}".replace(",", ".")


def _construir_vigencia_detalle(
    title: str,
    tope_reintegro: int,
    frecuencia_tope: str,
    fecha_fin: str,
) -> str:
    partes: List[str] = []
    title_clean = " ".join(str(title or "").split()).strip()
    if title_clean:
        partes.append(title_clean)

    low_title = apt.normalizar_clave(title_clean)
    if tope_reintegro > 0:
        if f"tope" not in low_title:
            freq_txt = f" {frecuencia_tope.lower()}" if frecuencia_tope and frecuencia_tope.lower() != "consultar en app" else ""
            partes.append(f"Tope {_formatear_pesos(tope_reintegro)}{freq_txt}")
    elif frecuencia_tope == "Sin tope":
        if "sin tope" not in low_title and "sin limite" not in low_title:
            partes.append("Sin tope")

    if fecha_fin:
        partes.append(f"Hasta {fecha_fin}")

    return " · ".join(partes) if partes else "Consultar vigencia en app"


def iterar_bloques_aspectos(raw_payload: Any) -> List[Tuple[str, List[dict]]]:
    """Acepta lista de bloques {aspect, binders} o wrappers dict {aspects/data/items}."""
    bloques_raw: List[Any]
    if isinstance(raw_payload, list):
        bloques_raw = raw_payload
    elif isinstance(raw_payload, dict):
        if isinstance(raw_payload.get("binders"), list):
            bloques_raw = [raw_payload]
        else:
            encontrado: Optional[List[Any]] = None
            for k in ("aspects", "data", "items", "results"):
                if isinstance(raw_payload.get(k), list):
                    encontrado = raw_payload[k]
                    break
            bloques_raw = encontrado if encontrado is not None else []
    else:
        bloques_raw = []

    bloques: List[Tuple[str, List[dict]]] = []
    for idx, bloque in enumerate(bloques_raw):
        if not isinstance(bloque, dict):
            continue
        aspect_obj = bloque.get("aspect")
        if isinstance(aspect_obj, dict):
            aspect_name = str(
                aspect_obj.get("name") or aspect_obj.get("title") or aspect_obj.get("slug") or aspect_obj.get("id") or f"aspect_{idx}"
            ).strip()
        elif isinstance(aspect_obj, str) and aspect_obj.strip():
            aspect_name = aspect_obj.strip()
        else:
            aspect_name = str(bloque.get("name") or bloque.get("slug") or f"aspect_{idx}").strip()

        binders = [b for b in (bloque.get("binders") or []) if isinstance(b, dict)]
        bloques.append((aspect_name, binders))
    return bloques


def parsear_snapshot_naranjax(
    raw_payload: Any,
    hoy_iso: str = "",
) -> Tuple[List[dict], Dict[str, Any]]:
    """
    Parsea `data/naranjax_hub_candidatas.json` y devuelve:
      - lista de promos normalizadas y deduplicadas por `clave_externa`
      - stats y lista de duplicados/conflictos detectados
    """
    ref_hoy = apt.validar_fecha_iso_estricta(hoy_iso) or datetime.now(apt.TZ_AR).strftime("%Y-%m-%d")
    bloques = iterar_bloques_aspectos(raw_payload)

    stats: Dict[str, Any] = {
        "aspectos": len(bloques),
        "binders_totales": 0,
        "validos": 0,
        "descartados_sin_comercio_o_id": 0,
        "descartados_vencidos": 0,
        "descartados_sin_beneficio": 0,
        "descartados_guardrail": 0,
        "duplicados_clave_externa": [],
        "conflictos_misma_firma": [],
    }

    candidatas: List[dict] = []
    vistos_clave: Dict[str, dict] = {}
    por_firma: Dict[Tuple[Any, ...], List[dict]] = {}

    for aspect_name, binders in bloques:
        for binder in binders:
            stats["binders_totales"] += 1
            binder_id = str(binder.get("id") or "").strip()
            comercio = " ".join(str(binder.get("commerceName") or "").split()).strip()
            if not comercio and isinstance(binder.get("commerce"), dict):
                comercio = " ".join(str(binder["commerce"].get("name") or "").split()).strip()

            if not binder_id or not comercio:
                stats["descartados_sin_comercio_o_id"] += 1
                continue

            fecha_inicio, fecha_fin, active_plans, todos_vencidos = _extraer_fechas_planes(binder, ref_hoy)
            if todos_vencidos:
                stats["descartados_vencidos"] += 1
                continue

            title = " ".join(str(binder.get("title") or "").split()).strip()
            porcentaje, cuotas = _parsear_beneficio_titulo(title, active_plans)
            if porcentaje == 0 and cuotas == 0:
                stats["descartados_sin_beneficio"] += 1
                continue

            rubro = _parsear_rubro_nx(binder, comercio)
            refund_tags = _tags_por_tipo(binder, "refund")
            tope_reintegro, frecuencia_tope = _parsear_tope_refund(refund_tags)

            days_tags = _tags_por_tipo(binder, "days")
            dias_semana = _normalizar_dias_nx(" ".join(days_tags)) if days_tags else ""
            if not dias_semana:
                # Fallback desde plans si traen nombres de días
                plan_days_txt: List[str] = []
                for pl in active_plans:
                    d_obj = pl.get("days")
                    if isinstance(d_obj, dict):
                        for dk in ("weekDays", "weekdays", "days", "label", "text"):
                            dv = d_obj.get(dk)
                            if isinstance(dv, list):
                                plan_days_txt.extend(str(x) for x in dv if x)
                            elif isinstance(dv, str) and dv.strip():
                                plan_days_txt.append(dv.strip())
                dias_semana = _normalizar_dias_nx(" ".join(plan_days_txt)) or "Consultar"

            canal_slug, canal_valido = _inferir_canal(binder, comercio, active_plans)
            clave_externa = f"naranjax::{binder_id}::{canal_slug}"

            vigencia_detalle = _construir_vigencia_detalle(
                title=title,
                tope_reintegro=tope_reintegro,
                frecuencia_tope=frecuencia_tope,
                fecha_fin=fecha_fin,
            )

            tiene_tope_o_sin_tope = tope_reintegro > 0 or frecuencia_tope == "Sin tope"
            solo_cuotas = porcentaje == 0 and cuotas > 0
            if (tiene_tope_o_sin_tope or solo_cuotas) and fecha_fin:
                estado_auditoria = "Verificada"
            elif tiene_tope_o_sin_tope or solo_cuotas or fecha_fin:
                estado_auditoria = "Verificada_parcial"
            else:
                estado_auditoria = "Pendiente_verificacion"

            raw_url = str(binder.get("url") or "").strip()
            url_fuente = raw_url if raw_url.startswith(("http://", "https://")) else DEFAULT_URL_FUENTE

            promo = {
                "entidad": "Naranja X",
                "tipo_entidad": "Billetera",
                "segmento": "Cartera General",
                "rubro": rubro,
                "comercio": comercio,
                "dias_semana": dias_semana,
                "porcentaje": porcentaje,
                "tope_reintegro": tope_reintegro,
                "frecuencia_tope": frecuencia_tope,
                "medio_pago": "Tarjeta Naranja X / App Naranja X",
                "cuotas_sin_interes": cuotas,
                "vigencia_detalle": vigencia_detalle,
                "fuente": "naranjax_aspects",
                "canal_slug": canal_slug,
                "canal_valido": canal_valido,
                "rail_pago": "Tarjeta Naranja X o pago desde la app oficial Naranja X",
                "url_fuente": url_fuente,
                "fecha_inicio": fecha_inicio,
                "fecha_fin": fecha_fin,
                "estado_auditoria": estado_auditoria,
                "clave_externa": clave_externa,
                "aspect": aspect_name,
                "binder_id": binder_id,
                "titulo_original": title,
            }

            pct_ok, motivo_pct, _ = apt.validar_porcentaje_vs_vigencia_detalle(promo)
            es_tope_anom, motivo_tope = apt.es_tope_anomalo(tope_reintegro)
            if (not pct_ok) or es_tope_anom:
                stats["descartados_guardrail"] += 1
                continue

            if clave_externa in vistos_clave:
                stats["duplicados_clave_externa"].append(
                    {
                        "clave_externa": clave_externa,
                        "comercio": comercio,
                        "aspect_previo": vistos_clave[clave_externa]["aspect"],
                        "aspect_duplicado": aspect_name,
                    }
                )
                continue

            vistos_clave[clave_externa] = promo
            candidatas.append(promo)

            firma = (
                apt.normalizar_clave(comercio),
                apt.normalizar_clave(dias_semana),
                porcentaje,
                cuotas,
                apt.normalizar_clave(canal_valido),
            )
            por_firma.setdefault(firma, []).append(promo)

    for firma, grupo in por_firma.items():
        if len(grupo) > 1:
            stats["conflictos_misma_firma"].append(
                {
                    "comercio": grupo[0]["comercio"],
                    "firma": " | ".join(str(x) for x in firma),
                    "claves_externas": [g["clave_externa"] for g in grupo],
                }
            )

    stats["validos"] = len(candidatas)
    return candidatas, stats


_RE_HASTA_ISO = re.compile(r"(\bHasta\s+)(\d{4}-\d{2}-\d{2})\b", flags=re.IGNORECASE)


def resolver_vigencia_detalle_update(
    vig_existente: Any,
    vig_nueva: Any,
    fecha_fin_nueva: Any,
) -> Tuple[str, bool]:
    """
    Resuelve `vigencia_detalle` para UPDATE preservando textos curados:
      - Si la existente está vacía -> usa `vig_nueva` (cambiada=True si no es vacía).
      - Si contiene `Hasta YYYY-MM-DD` distinta de `fecha_fin_nueva` (ISO válida) ->
        actualiza solo esa fecha preservando el resto del texto (cambiada=True).
      - En cualquier otro caso -> conserva `vig_existente` sin cambios (cambiada=False).
    """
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
) -> Tuple[List[dict], List[Tuple[int, dict]], List[Tuple[str, int, int]]]:
    """Clasifica candidatas en (to_insert, to_update, protected) usando clave_externa y fallback con canal_valido."""
    by_clave: Dict[str, dict] = {}
    by_key: Dict[Tuple[str, int, int, str], List[dict]] = {}

    for row in existing_rows:
        ce = (row.get("clave_externa") or "").strip()
        if ce:
            by_clave[ce] = row
        key = (
            _norm(row.get("comercio") or ""),
            int(round(float(row.get("porcentaje") or 0))),
            int(round(float(row.get("cuotas_sin_interes") or 0))),
            _norm(row.get("canal_valido") or ""),
        )
        by_key.setdefault(key, []).append(row)

    to_insert: List[dict] = []
    to_update: List[Tuple[int, dict]] = []
    protected: List[Tuple[str, int, int]] = []
    ids_planificados: set[int] = set()

    for item in candidatas:
        clave = item["clave_externa"]
        match = by_clave.get(clave) if clave else None
        if not match:
            fb_key = (
                _norm(item["comercio"]),
                int(item["porcentaje"]),
                int(item["cuotas_sin_interes"]),
                _norm(item["canal_valido"]),
            )
            matches = by_key.get(fb_key, [])
            match = matches[0] if matches else None

        if not match:
            to_insert.append(item)
            continue

        if int(match.get("en_revision") or 0) == 1:
            protected.append((item["comercio"], int(item["porcentaje"]), int(item["cuotas_sin_interes"])))
            continue

        pid = int(match["id"])
        if pid not in ids_planificados:
            ids_planificados.add(pid)
            item_con_ctx = dict(item)
            if "vigencia_detalle" in match:
                item_con_ctx["_vigencia_existente"] = match.get("vigencia_detalle") or ""
            to_update.append((pid, item_con_ctx))

    return to_insert, to_update, protected


def construir_sentencias_turso(
    to_insert: Sequence[dict],
    to_update: Sequence[Tuple[int, dict]],
    now_str: str,
) -> List[dict]:
    """Construye los statements parametrizados de INSERT y UPDATE (sin DELETE y con guardas en_revision=0)."""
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
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, 'Todo el país', ?, ?, ?, ?, ?, 0, ?)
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
        fecha_fin_nueva = apt.validar_fecha_iso_estricta(item.get("fecha_fin")) or ""
        tiene_ctx_vig = "_vigencia_existente" in item
        vig_existente_ctx = str(item.get("_vigencia_existente") or "").strip() if tiene_ctx_vig else ""
        vig_resuelta, vig_debe_actualizar = (
            resolver_vigencia_detalle_update(
                vig_existente_ctx,
                item["vigencia_detalle"],
                fecha_fin_nueva,
            )
            if tiene_ctx_vig
            else (item["vigencia_detalle"], False)
        )
        stmts.append(
            {
                "sql": """
                    UPDATE promociones
                    SET tipo_entidad = 'Billetera',
                        rubro = COALESCE(NULLIF(rubro, ''), ?),
                        porcentaje = ?,
                        cuotas_sin_interes = ?,
                        tope_reintegro = CASE
                            WHEN COALESCE(tope_reintegro, 0) > 0 THEN tope_reintegro
                            ELSE ?
                        END,
                        frecuencia_tope = CASE
                            WHEN TRIM(COALESCE(frecuencia_tope, '')) NOT IN ('', 'Consultar', 'Consultar en app') THEN frecuencia_tope
                            ELSE ?
                        END,
                        dias_semana = CASE
                            WHEN TRIM(COALESCE(dias_semana, '')) IN ('', 'Consultar') THEN COALESCE(NULLIF(?, ''), dias_semana)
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
                        canal_valido = COALESCE(NULLIF(canal_valido, ''), ?),
                        fecha_fin = COALESCE(NULLIF(?, ''), fecha_fin),
                        url_fuente = COALESCE(NULLIF(url_fuente, ''), ?),
                        estado_auditoria = CASE
                            WHEN COALESCE(estado_auditoria, '') IN ('', 'Pendiente_verificacion', 'Vencida') THEN ?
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
                        item["rubro"],
                        item["porcentaje"],
                        item["cuotas_sin_interes"],
                        item["tope_reintegro"],
                        item["frecuencia_tope"],
                        item["dias_semana"],
                        item["vigencia_detalle"],
                        1 if vig_debe_actualizar else 0,
                        vig_existente_ctx,
                        vig_resuelta,
                        fecha_fin_nueva,
                        fecha_fin_nueva,
                        fecha_fin_nueva,
                        item["canal_valido"],
                        item["fecha_fin"],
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
        description="Sync de candidatas de Naranja X (endpoint aspects) hacia Turso en modo seguro."
    )
    parser.add_argument(
        "--input",
        default=str(CANDIDATAS_PATH),
        help=f"Ruta al snapshot JSON de Naranja X (default: {CANDIDATAS_PATH}).",
    )
    parser.add_argument(
        "--env-file",
        default="",
        help="Ruta opcional a archivo .env con TURSO_DATABASE_URL y TURSO_AUTH_TOKEN.",
    )
    parser.add_argument(
        "--hoy",
        default="",
        help="Fecha de referencia YYYY-MM-DD para filtrar vigencias (default: hoy ART).",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Ejecuta INSERT/UPDATE en Turso (por defecto dry-run sin escribir).",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=0,
        help="Limita cantidad de candidatas normalizadas a procesar.",
    )
    parser.add_argument(
        "--sample",
        type=int,
        default=5,
        help="Cantidad de filas normalizadas de ejemplo a imprimir en dry-run (default: 5).",
    )
    return parser.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)
    input_path = Path(args.input).expanduser()
    if not input_path.is_file():
        raise FileNotFoundError(f"No existe el snapshot de Naranja X: {input_path}")

    hoy_iso = args.hoy.strip() or datetime.now(apt.TZ_AR).strftime("%Y-%m-%d")
    if not apt.validar_fecha_iso_estricta(hoy_iso):
        raise ValueError(f"--hoy inválido (esperado YYYY-MM-DD): {hoy_iso!r}")

    raw_payload = json.loads(input_path.read_text(encoding="utf-8"))
    candidatas, stats = parsear_snapshot_naranjax(raw_payload, hoy_iso=hoy_iso)
    if args.limit > 0:
        candidatas = candidatas[: args.limit]

    env_path = Path(args.env_file).expanduser() if args.env_file.strip() else None
    raw_url, token = _obtener_credenciales_turso(env_path=env_path)
    turso_disponible = bool(raw_url and token)

    if args.apply and not turso_disponible:
        raise RuntimeError("Faltan TURSO_DATABASE_URL / TURSO_AUTH_TOKEN para ejecutar --apply.")

    existing_rows: List[dict] = []
    if turso_disponible:
        existing_res = _turso_exec(
            [
                {
                    "sql": """
                        SELECT id, comercio, porcentaje, cuotas_sin_interes, canal_valido,
                               clave_externa, activa, COALESCE(en_revision, 0) AS en_revision,
                               tipo_entidad, fuente, vigencia_detalle, fecha_fin, estado_auditoria
                        FROM promociones
                        WHERE lower(entidad) LIKE '%naranja x%'
                    """,
                    "args": [],
                }
            ],
            env_path=env_path,
        )
        existing_rows = existing_res[0]["rows"] if existing_res else []

    to_insert, to_update, protected = planificar_sync(candidatas, existing_rows)

    print(f"Snapshot: {input_path}")
    print(f"Modo: {'APPLY' if args.apply else 'DRY-RUN'} (fecha ref: {hoy_iso})")
    print(
        f"Parseo: {stats['aspectos']} aspectos | {stats['binders_totales']} binders totales -> "
        f"{stats['validos']} candidatas válidas"
    )
    print(
        f"Descartes: sin_id/comercio={stats['descartados_sin_comercio_o_id']} | "
        f"vencidos={stats['descartados_vencidos']} | "
        f"sin_beneficio={stats['descartados_sin_beneficio']} | "
        f"guardrail={stats['descartados_guardrail']}"
    )
    print(
        f"Duplicados clave_externa omitidos: {len(stats['duplicados_clave_externa'])} | "
        f"Conflictos misma firma: {len(stats['conflictos_misma_firma'])}"
    )

    if turso_disponible:
        print(f"Existentes Naranja X en Turso: {len(existing_rows)}")
        print(f"  - A insertar: {len(to_insert)}")
        print(f"  - A actualizar (en_revision=0): {len(to_update)}")
        print(f"  - Protegidas (en_revision=1): {len(protected)}")
    else:
        print("Turso: omitido en dry-run (sin TURSO_DATABASE_URL / TURSO_AUTH_TOKEN en entorno o .env)")

    if not args.apply:
        n_sample = max(0, int(args.sample))
        if n_sample and candidatas:
            print(f"\nMuestra normalizada ({min(n_sample, len(candidatas))} de {len(candidatas)}):")
            for x in candidatas[:n_sample]:
                tope_txt = (
                    f"${x['tope_reintegro']:,}".replace(",", ".") + f" ({x['frecuencia_tope']})"
                    if x["tope_reintegro"] > 0
                    else x["frecuencia_tope"]
                )
                print(
                    f"  - {x['comercio']} [{x['rubro']}] | {x['porcentaje']}% | {x['cuotas_sin_interes']}c | "
                    f"tope={tope_txt} | dias={x['dias_semana']} | vig={x['fecha_inicio'] or '-'}..{x['fecha_fin'] or '-'} | "
                    f"canal={x['canal_valido']} | clave={x['clave_externa']}"
                )
        if stats["duplicados_clave_externa"]:
            print("\nDuplicados clave_externa detectados entre aspectos (deduplicados):")
            for d in stats["duplicados_clave_externa"][:10]:
                print(
                    f"  ! {d['clave_externa']} ({d['comercio']}): "
                    f"{d['aspect_previo']} vs {d['aspect_duplicado']}"
                )
        if stats["conflictos_misma_firma"]:
            print("\nConflictos misma firma semántica:")
            for c in stats["conflictos_misma_firma"][:10]:
                print(f"  ! {c['comercio']} [{c['firma']}] -> {c['claves_externas']}")
        return 0

    now_str = datetime.now(apt.TZ_AR).strftime("%d/%m/%Y %H:%M")
    stmts = construir_sentencias_turso(to_insert, to_update, now_str=now_str)
    for i in range(0, len(stmts), 50):
        _turso_exec(stmts[i : i + 50], env_path=env_path)

    print(f"Listo: {len(to_insert)} inserts + {len(to_update)} updates ejecutados en Turso.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
