import hashlib, json, os, re, sys, urllib.request
from datetime import datetime, timezone
import requests
from bs4 import BeautifulSoup

URL = "https://www.uala.com.ar/promociones"

def _get(obj, *keys):
    for container in (obj, obj.get("fields") if isinstance(obj, dict) else None):
        if not isinstance(container, dict):
            continue
        for k in keys:
            v = container.get(k)
            if isinstance(v, str) and v.strip():
                return v.strip()
    return ""


MESES_ES = {
    "enero": 1, "febrero": 2, "marzo": 3, "abril": 4, "mayo": 5, "junio": 6,
    "julio": 7, "agosto": 8, "septiembre": 9, "setiembre": 9, "octubre": 10,
    "noviembre": 11, "diciembre": 12,
}

def _parse_fecha_es(text):
    if not text:
        return ""
    m = re.search(r"(\d{1,2})\s+de\s+([a-záéíóú]+)\s+(?:(?:de|del)\s+)?(\d{4})", text.lower())
    if not m:
        return ""
    dia, mes_txt, anio = int(m.group(1)), m.group(2), int(m.group(3))
    mes = MESES_ES.get(mes_txt)
    if not mes:
        return ""
    return f"{anio:04d}-{mes:02d}-{dia:02d}"

def _parse_int(text, default=0):
    if not text:
        return default
    m = re.search(r"(\d[\d\.]*)", text.replace(",", "."))
    if not m:
        return default
    try:
        return int(float(m.group(1).replace(".", "")))
    except ValueError:
        return default

def fetch_uala_promos():
    r = requests.get(
        URL,
        headers={
            "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
            "Accept-Language": "es-AR,es;q=0.9",
        },
        timeout=25,
    )
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "html.parser")
    tag = soup.find("script", id="__NEXT_DATA__")
    if not tag or not tag.string:
        raise RuntimeError("No se encontró __NEXT_DATA__ en Ualá")

    data = json.loads(tag.string)
    comps = data.get("props", {}).get("pageProps", {}).get("page", {}).get("components", [])
    raw_promos = next(
        (c["promociones"] for c in comps if isinstance(c, dict) and isinstance(c.get("promociones"), list)),
        [],
    )

    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    items = []

    for p in raw_promos:
        if not isinstance(p, dict):
            continue
        brand = _get(p, "brand", "promotionName")
        title = _get(p, "previewTitle", "mobileLabel", "PromotionSeoTitle") or brand
        if brand.lower().startswith("sorteo") or "sorteo" in title.lower():
            continue

        extra_txt = _get(p, "PromotionExtra", "mobileExtra")
        detail_txt = " | ".join(
            filter(None, [_get(p, "previewDescription"), _get(p, "mobileDetail"), extra_txt])
        )
        fields = p.get("fields") if isinstance(p.get("fields"), dict) else p
        specs_list = fields.get("PromotionSpecs") or []
        specs = specs_list[0].get("fields", {}) if specs_list and isinstance(specs_list[0], dict) else {}
        cats_list = fields.get("PromotionCategory") or []
        cat_name = cats_list[0].get("fields", {}).get("Category", "") if cats_list and isinstance(cats_list[0], dict) else ""

        vigencia = _get(p, "mobileDate", "PromotionSpecs") or "Vigente"
        clave = "uala_" + hashlib.sha1(f"{brand}|{title}|{vigencia}".encode()).hexdigest()[:16]

        vig_spec = (specs.get("PromotionDate") or "").strip()
        fecha_fin = _parse_fecha_es(vig_spec)
        if vig_spec:
            vigencia_out = vig_spec
        else:
            vigencia_out = vigencia

        rubro_raw = cat_name.strip() or _get(p, "PromotionCategory") or "General"
        rubro = "Combustibles" if rubro_raw.lower() in ("combustible", "combustibles") else rubro_raw
        url_promo = _get(p, "urlDeLaPromocion") or URL
        if url_promo and not url_promo.startswith("http"):
            if url_promo.startswith("/"):
                url_promo = "https://www.uala.com.ar" + url_promo
            else:
                url_promo = "https://www.uala.com.ar/promociones/" + url_promo

        titular_spec = (specs.get("titularDescuento") or "").strip()
        pct_match = re.search(r"(\d{1,3})\s*%", f"{titular_spec} {title} {detail_txt}")
        pct = int(pct_match.group(1)) if pct_match else 0

        cashback_txt = (specs.get("PromotionCashback") or "").strip()
        tope_int = _parse_int(cashback_txt, default=0) if ("$" in cashback_txt or "ars" in cashback_txt.lower()) else 0
        frecuencia_tope = cashback_txt if cashback_txt and cashback_txt.lower() not in ("no aplica", "-") else "Consultar"

        dias_list = specs.get("PromotionDays") or []
        dias_semana = ", ".join(d for d in dias_list if isinstance(d, str) and d.strip()) or "Consultar"

        pagos_list = specs.get("promotionPayment") or []
        medio_pago = ", ".join(x for x in pagos_list if isinstance(x, str) and x.strip()) or "Ualá"

        is_mas = bool(fields.get("isUalaMas"))
        promo_type = _get(p, "promotionType").lower()
        loyalty = "Reintegro" if ("reintegro" in f"{titular_spec} {title} {detail_txt}".lower() or "cashback" in promo_type) else "Descuento Directo"
        items.append({
            "clave_externa": clave,
            "entidad": "Ualá",
            "tipo_entidad": "Billetera",
            "segmento": "Ualá+" if is_mas else "Cartera General",
            "rubro": rubro,
            "comercio": brand or title,
            "dias_semana": dias_semana,
            "porcentaje": pct,
            "tope_reintegro": tope_int,
            "frecuencia_tope": frecuencia_tope,
            "medio_pago": medio_pago,
            "cuotas_sin_interes": 0,
            "vigencia_detalle": f"{title} — {vigencia_out}" if title and title != brand else vigencia_out,
            "fecha_fin": fecha_fin,
            "fuente": "Ualá Next.js",
            "activa": 1,
            "ultima_actualizacion": now_iso,
            "programa_loyalty": loyalty,
            "url_fuente": url_promo,
            "estado_auditoria": "Verificada",
            "ultima_verificacion": now_iso,
            "exclusiones_criticas": detail_txt[:300],
        })
    return items

def turso_pipeline(statements):
    url = os.environ["TURSO_DATABASE_URL"].replace("libsql://", "https://") + "/v2/pipeline"
    token = os.environ["TURSO_AUTH_TOKEN"]
    payload = {"requests": [{"type": "execute", "stmt": s} for s in statements] + [{"type": "close"}]}
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode(),
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        body = json.loads(resp.read().decode())
    for i, res in enumerate(body.get("results", [])):
        if res.get("type") == "error":
            raise RuntimeError(f"Turso error en stmt[{i}]: {res}")
    return body

def main():
    apply = "--apply" in sys.argv
    promos = fetch_uala_promos()
    print(f"Extraídas {len(promos)} promos de Ualá (sin sorteos)")
    for x in promos:
        print(f" - {x['comercio']} | {x['porcentaje']}% | {x['rubro']} | tope={x['tope_reintegro']} | {x['vigencia_detalle']}")

    if not apply:
        print("Dry-run OK. Corré con --apply para impactar en Turso.")
        return

    if len(promos) < 3:
        raise RuntimeError(f"Guarda de mínimos: solo {len(promos)} promos.")

    stmts = []
    for x in promos:
        # Intenta actualizar si ya existe por clave_externa; si no, inserta
        stmts.append({
            "sql": """
                UPDATE promociones SET
                    entidad = ?, tipo_entidad = ?, segmento = ?, rubro = ?, comercio = ?,
                    dias_semana = ?, porcentaje = ?, tope_reintegro = ?, frecuencia_tope = ?,
                    medio_pago = ?, vigencia_detalle = ?, fuente = ?, activa = ?,
                    ultima_actualizacion = ?, programa_loyalty = ?, url_fuente = ?,
                    estado_auditoria = ?, ultima_verificacion = ?, exclusiones_criticas = ?,
                    fecha_fin = COALESCE(NULLIF(?, ''), fecha_fin)
                WHERE clave_externa = ? AND COALESCE(en_revision, 0) = 0
            """,
            "args": [
                {"type": "text", "value": x["entidad"]},
                {"type": "text", "value": x["tipo_entidad"]},
                {"type": "text", "value": x["segmento"]},
                {"type": "text", "value": x["rubro"]},
                {"type": "text", "value": x["comercio"]},
                {"type": "text", "value": x["dias_semana"]},
                {"type": "integer", "value": str(x["porcentaje"])},
                {"type": "integer", "value": str(x["tope_reintegro"])},
                {"type": "text", "value": x["frecuencia_tope"]},
                {"type": "text", "value": x["medio_pago"]},
                {"type": "text", "value": x["vigencia_detalle"]},
                {"type": "text", "value": x["fuente"]},
                {"type": "integer", "value": str(x["activa"])},
                {"type": "text", "value": x["ultima_actualizacion"]},
                {"type": "text", "value": x["programa_loyalty"]},
                {"type": "text", "value": x["url_fuente"]},
                {"type": "text", "value": x["estado_auditoria"]},
                {"type": "text", "value": x["ultima_verificacion"]},
                {"type": "text", "value": x["exclusiones_criticas"]},
                {"type": "text", "value": x.get("fecha_fin") or ""},
                {"type": "text", "value": x["clave_externa"]},
            ],
        })
        stmts.append({
            "sql": """
                INSERT INTO promociones (
                    entidad, tipo_entidad, segmento, rubro, comercio, dias_semana,
                    porcentaje, tope_reintegro, frecuencia_tope, medio_pago,
                    cuotas_sin_interes, vigencia_detalle, fuente, activa,
                    ultima_actualizacion, programa_loyalty, url_fuente,
                    estado_auditoria, ultima_verificacion, clave_externa,
                    exclusiones_criticas, fecha_fin
                )
                SELECT ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
                WHERE NOT EXISTS (SELECT 1 FROM promociones WHERE clave_externa = ?)
            """,
            "args": [
                {"type": "text", "value": x["entidad"]},
                {"type": "text", "value": x["tipo_entidad"]},
                {"type": "text", "value": x["segmento"]},
                {"type": "text", "value": x["rubro"]},
                {"type": "text", "value": x["comercio"]},
                {"type": "text", "value": x["dias_semana"]},
                {"type": "integer", "value": str(x["porcentaje"])},
                {"type": "integer", "value": str(x["tope_reintegro"])},
                {"type": "text", "value": x["frecuencia_tope"]},
                {"type": "text", "value": x["medio_pago"]},
                {"type": "integer", "value": str(x["cuotas_sin_interes"])},
                {"type": "text", "value": x["vigencia_detalle"]},
                {"type": "text", "value": x["fuente"]},
                {"type": "integer", "value": str(x["activa"])},
                {"type": "text", "value": x["ultima_actualizacion"]},
                {"type": "text", "value": x["programa_loyalty"]},
                {"type": "text", "value": x["url_fuente"]},
                {"type": "text", "value": x["estado_auditoria"]},
                {"type": "text", "value": x["ultima_verificacion"]},
                {"type": "text", "value": x["clave_externa"]},
                {"type": "text", "value": x["exclusiones_criticas"]},
                {"type": "text", "value": x.get("fecha_fin") or ""},
                {"type": "text", "value": x["clave_externa"]},
            ],
        })

    turso_pipeline(stmts)
    print(f"[OK] Sync de {len(promos)} promos de Ualá en Turso.")

    cache_url = os.environ.get("RENDER_CACHE_CLEAR_URL")
    if cache_url:
        req = urllib.request.Request(cache_url, method="POST")
        with urllib.request.urlopen(req, timeout=20) as resp:
            print("[OK] Caché Render refrescada:", resp.status)

if __name__ == "__main__":
    main()
