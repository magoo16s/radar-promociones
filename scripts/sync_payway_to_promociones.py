import json
import os
import re
import sys
import unicodedata
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Callable, Optional
import requests

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

TZ_AR = timezone(timedelta(hours=-3))


def _get_turso_config():
    url = os.environ["TURSO_DATABASE_URL"].strip().rstrip("/")
    if url.startswith("libsql://"):
        url = "https://" + url[len("libsql://"):]
    token = os.environ["TURSO_AUTH_TOKEN"]
    endpoint = f"{url}/v2/pipeline"
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    return endpoint, headers


def run_sql(sql, args=None):
    endpoint, headers = _get_turso_config()
    stmt = {"sql": sql}
    if args is not None:
        stmt["args"] = args
    r = requests.post(
        endpoint,
        headers=headers,
        json={"requests": [{"type": "execute", "stmt": stmt}, {"type": "close"}]},
        timeout=25,
    )
    r.raise_for_status()
    res = r.json()["results"][0]
    if res.get("type") == "error":
        raise RuntimeError(res["error"])
    return res["response"]["result"]


def val(cell):
    return None if cell.get("type") == "null" else cell.get("value")


def _to_int(v):
    if v is None or v == "":
        return 0
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return 0


def norm_txt(s):
    txt = unicodedata.normalize("NFD", str(s or ""))
    txt = "".join(c for c in txt if unicodedata.category(c) != "Mn")
    return re.sub(r"\s+", " ", txt).strip().lower()


ENTIDAD_ALIAS = {
    "santander": "Banco Santander",
    "santander rio": "Banco Santander",
    "banco santander": "Banco Santander",
    "banco santander rio": "Banco Santander",
    "galicia": "Banco Galicia",
    "banco galicia": "Banco Galicia",
    "banco de galicia": "Banco Galicia",
    "macro": "Banco Macro",
    "banco macro": "Banco Macro",
    "nacion": "Banco Nación",
    "bna": "Banco Nación",
    "banco nacion": "Banco Nación",
    "banco de la nacion": "Banco Nación",
    "banco de la nacion argentina": "Banco Nación",
    "bbva": "BBVA",
    "bbva frances": "BBVA",
    "banco bbva": "BBVA",
    "banco frances": "BBVA",
    "icbc": "ICBC",
    "banco icbc": "ICBC",
    "ciudad": "Banco Ciudad",
    "banco ciudad": "Banco Ciudad",
    "provincia": "Banco Provincia",
    "banco provincia": "Banco Provincia",
    "bapro": "Banco Provincia",
    "patagonia": "Banco Patagonia",
    "banco patagonia": "Banco Patagonia",
    "supervielle": "Banco Supervielle",
    "banco supervielle": "Banco Supervielle",
    "hipotecario": "Banco Hipotecario",
    "banco hipotecario": "Banco Hipotecario",
    "credicoop": "Banco Credicoop",
    "banco credicoop": "Banco Credicoop",
    "comafi": "Banco Comafi",
    "banco comafi": "Banco Comafi",
    "hsbc": "HSBC",
    "banco hsbc": "HSBC",
    "modo": "MODO",
    "mercado pago": "Mercado Pago",
    "mercadopago": "Mercado Pago",
    "naranja": "Naranja X",
    "naranja x": "Naranja X",
    "uala": "Ualá",
    "personal pay": "Personal Pay",
    "cuenta dni": "Cuenta DNI",
    "brubank": "Brubank",
}

BILLETERAS = {"MODO", "Mercado Pago", "Naranja X", "Ualá", "Personal Pay", "Cuenta DNI", "Brubank"}

ENTIDADES_INVALIDAS = {
    "", "banco", "payway", "banco / fintech", "banco/fintech",
    "fintech", "generica", "generico", "otros", "otro", "sin especificar", "ninguno", "n/a",
}

RUIDO_SUCURSAL_CAJERO = (
    "cajero", "cajeros", "banelco", "red link", "bancos / cajeros",
    "planta baja", "sucursal", "sucursales", "horario de atencion",
    "atencion al cliente", "tel:", "telefono",
)

COMERCIOS_EXCLUIDOS = {"", "comercio", "dot baires shopping"}

_MESES_ES = {
    "enero": 1, "febrero": 2, "marzo": 3, "abril": 4, "mayo": 5, "junio": 6,
    "julio": 7, "agosto": 8, "septiembre": 9, "setiembre": 9, "octubre": 10,
    "noviembre": 11, "diciembre": 12,
}

SQL_UPDATE_PAYWAY = """
UPDATE promociones SET
    entidad = ?, tipo_entidad = ?, segmento = ?, rubro = ?, comercio = ?,
    porcentaje = ?, cuotas_sin_interes = ?, frecuencia_tope = ?, medio_pago = ?, vigencia_detalle = ?,
    fuente = 'Watchlist Payway', activa = 1, ultima_actualizacion = datetime('now'),
    zona_geografica = ?, canal_valido = 'Online', rail_pago = ?,
    url_comercio_oficial = ?, estado_auditoria = 'Verificada',
    fecha_fin = CASE
        WHEN TRIM(COALESCE(?, '')) != '' THEN ?
        WHEN TRIM(COALESCE(fecha_fin, '')) != '' AND fecha_fin < ? THEN ''
        ELSE fecha_fin
    END
WHERE clave_externa = ? AND COALESCE(en_revision, 0) = 0
"""

SQL_INSERT_PAYWAY = """
INSERT INTO promociones (
    entidad, tipo_entidad, segmento, rubro, comercio, dias_semana,
    porcentaje, tope_reintegro, frecuencia_tope, medio_pago,
    cuotas_sin_interes, vigencia_detalle, fuente, activa,
    ultima_actualizacion, zona_geografica, canal_valido, rail_pago,
    url_comercio_oficial, clave_externa, estado_auditoria, fecha_fin
) VALUES (
    ?, ?, ?, ?, ?, 'Todos los días',
    ?, 0, ?, ?,
    ?, ?, 'Watchlist Payway', 1,
    datetime('now'), ?, 'Online', ?,
    ?, ?, 'Verificada', ?
)
"""


def _validar_iso(iso_str: str) -> str:
    s = str(iso_str or "").strip()
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
        return ""
    try:
        datetime.strptime(s, "%Y-%m-%d")
        return s
    except ValueError:
        return ""


def extraer_fecha_fin_payway(vigencia_texto: Optional[str]) -> str:
    """Extrae fecha ISO (YYYY-MM-DD) si `vigencia_texto` declara explícitamente una fecha de fin."""
    txt = str(vigencia_texto or "").strip()
    if not txt:
        return ""
    fechas = []
    for m in re.finditer(r"\b(\d{4}-\d{2}-\d{2})\b", txt):
        iso = _validar_iso(m.group(1))
        if iso:
            fechas.append(iso)
    for m in re.finditer(r"\b(\d{1,2})/(\d{1,2})/(\d{4})\b", txt):
        d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        iso = _validar_iso(f"{y:04d}-{mo:02d}-{d:02d}")
        if iso:
            fechas.append(iso)
    for m in re.finditer(r"\b(\d{1,2})\s+de\s+([a-záéíóú]+)\s+(?:(?:de|del)\s+)?(\d{4})\b", txt.lower()):
        d, mo_txt, y = int(m.group(1)), m.group(2), int(m.group(3))
        mo = _MESES_ES.get(mo_txt)
        if mo:
            iso = _validar_iso(f"{y:04d}-{mo:02d}-{d:02d}")
            if iso:
                fechas.append(iso)
    return max(fechas) if fechas else ""


def map_zona(zonas_json):
    try:
        zs = json.loads(zonas_json or '["NACIONAL"]')
    except Exception:
        zs = ["NACIONAL"]
    if not zs or "NACIONAL" in zs:
        return "Todo el país"
    mapa = {
        "CABA": "CABA",
        "GBA": "GBA",
        "SANTA_FE": "Santa Fe",
        "CORDOBA": "Córdoba",
        "BUENOS_AIRES_INTERIOR": "Buenos Aires Interior",
    }
    return ", ".join(mapa.get(z, z) for z in zs)


def map_entidad(banco):
    b = (banco or "").strip()
    bn = norm_txt(b)
    if bn in ENTIDADES_INVALIDAS or "payway" in bn or "fintech" in bn:
        return None, None
    if "eminent" in bn:
        return "Banco Galicia", "Éminent"
    if bn in ENTIDAD_ALIAS:
        return ENTIDAD_ALIAS[bn], "General"
    return b, "General"


def resolver_frecuencia_tope(tope_texto):
    t = (tope_texto or "").strip()
    tn = norm_txt(t)
    if not tn:
        return ""
    if "sin tope" in tn or "sin limite" in tn:
        return "Sin tope"
    return t[:120]


def es_promo_valida(id_ext, comercio, entidad, pct, cuotas, vig, resumen, hoy_iso=""):
    if not (id_ext and str(id_ext).strip()):
        return False
    if not entidad:
        return False
    if norm_txt(comercio) in COMERCIOS_EXCLUIDOS:
        return False
    if not ((pct > 0 or cuotas > 0) and 0 <= pct <= 100 and 0 <= cuotas <= 48):
        return False
    texto = norm_txt(f"{comercio} {vig} {resumen}")
    if any(tok in texto for tok in RUIDO_SUCURSAL_CAJERO):
        return False
    fecha_exp = extraer_fecha_fin_payway(vig)
    if hoy_iso and fecha_exp and fecha_exp < hoy_iso:
        return False
    return True


def ejecutar_sync_payway(
    sql_runner: Callable = run_sql,
    *,
    hoy_iso: Optional[str] = None,
) -> dict:
    hoy_ref = _validar_iso(hoy_iso or "") or datetime.now(TZ_AR).strftime("%Y-%m-%d")

    rows = sql_runner("""
        SELECT id_externo, comercio, banco, segmento, canal_pago, porcentaje_off,
               cuotas_sin_interes, tope_texto, acumulable, vigencia_texto, rubro,
               zonas_json, url, resumen_corto
        FROM promos_payway
    """)["rows"]

    print(f"Leídas de promos_payway: {len(rows)}")

    existing_rows = sql_runner("SELECT clave_externa FROM promociones WHERE clave_externa LIKE 'payway:%'")["rows"]
    existing = {val(r[0]) for r in existing_rows if val(r[0])}

    oficiales_rows = sql_runner("""
        SELECT entidad, comercio, porcentaje, cuotas_sin_interes
        FROM promociones
        WHERE COALESCE(activa, 0) = 1
          AND COALESCE(clave_externa, '') NOT LIKE 'payway:%'
    """)["rows"]
    oficiales_exactas = set()
    oficiales_por_par = {}
    for r in oficiales_rows:
        ent_n = norm_txt(val(r[0]))
        com_n = norm_txt(val(r[1]))
        o_pct = _to_int(val(r[2]))
        o_cuotas = _to_int(val(r[3]))
        oficiales_exactas.add((ent_n, com_n, o_pct, o_cuotas))
        oficiales_por_par.setdefault((ent_n, com_n), []).append((o_pct, o_cuotas))

    insertados = 0
    actualizados = 0
    descartados = 0
    duplicados_omitidos = 0
    desactivados = 0
    firmas_vistas = set()
    claves_validas = set()

    for r in rows:
        id_ext = (val(r[0]) or "").strip() if val(r[0]) is not None else ""
        comercio = (val(r[1]) or "").strip()
        banco_raw = (val(r[2]) or "").strip()
        seg_raw = (val(r[3]) or "").strip()
        canal = val(r[4]) or "Payway"
        pct = _to_int(val(r[5]))
        cuotas = _to_int(val(r[6]))
        tope_texto = val(r[7]) or ""
        vig_raw = val(r[9]) or ""
        vig = vig_raw or "Vigencia según comercio"
        rubro = val(r[10]) or "Indumentaria"
        zona = map_zona(val(r[11]))
        url_com = val(r[12]) or ""
        resumen = val(r[13]) or ""

        entidad, seg_inferido = map_entidad(banco_raw)
        if not es_promo_valida(id_ext, comercio, entidad, pct, cuotas, vig_raw, resumen, hoy_iso=hoy_ref):
            descartados += 1
            continue

        ent_n = norm_txt(entidad)
        com_n = norm_txt(comercio)
        firma_oficial = (ent_n, com_n, pct, cuotas)
        cubierta_por_oficial = (
            firma_oficial in oficiales_exactas
            or any(o_pct >= pct and o_cuotas >= cuotas for o_pct, o_cuotas in oficiales_por_par.get((ent_n, com_n), ()))
        )
        firma_lote = (ent_n, com_n, pct, cuotas, norm_txt(canal))
        if cubierta_por_oficial or firma_lote in firmas_vistas:
            duplicados_omitidos += 1
            continue
        firmas_vistas.add(firma_lote)

        segmento = (
            seg_inferido
            if (seg_inferido != "General" and (not seg_raw or norm_txt(seg_raw) == "general"))
            else (seg_raw or seg_inferido)
        )
        tipo_entidad = "Billetera" if entidad in BILLETERAS else "Banco"
        clave = f"payway:{id_ext}"
        claves_validas.add(clave)
        medio_pago = f"Tarjeta ({canal})" if tipo_entidad == "Banco" else canal
        vig_detalle = f"{resumen} · {vig}" if resumen else vig
        frecuencia_tope = resolver_frecuencia_tope(tope_texto)
        fecha_fin_payway = extraer_fecha_fin_payway(vig_raw)

        if clave in existing:
            sql_runner(
                SQL_UPDATE_PAYWAY,
                [
                    {"type": "text", "value": entidad},
                    {"type": "text", "value": tipo_entidad},
                    {"type": "text", "value": segmento},
                    {"type": "text", "value": rubro},
                    {"type": "text", "value": comercio},
                    {"type": "integer", "value": str(pct)},
                    {"type": "integer", "value": str(cuotas)},
                    {"type": "text", "value": frecuencia_tope},
                    {"type": "text", "value": medio_pago},
                    {"type": "text", "value": vig_detalle},
                    {"type": "text", "value": zona},
                    {"type": "text", "value": canal},
                    {"type": "text", "value": url_com},
                    {"type": "text", "value": fecha_fin_payway},
                    {"type": "text", "value": fecha_fin_payway},
                    {"type": "text", "value": hoy_ref},
                    {"type": "text", "value": clave},
                ],
            )
            actualizados += 1
        else:
            sql_runner(
                SQL_INSERT_PAYWAY,
                [
                    {"type": "text", "value": entidad},
                    {"type": "text", "value": tipo_entidad},
                    {"type": "text", "value": segmento},
                    {"type": "text", "value": rubro},
                    {"type": "text", "value": comercio},
                    {"type": "integer", "value": str(pct)},
                    {"type": "text", "value": frecuencia_tope},
                    {"type": "text", "value": medio_pago},
                    {"type": "integer", "value": str(cuotas)},
                    {"type": "text", "value": vig_detalle},
                    {"type": "text", "value": zona},
                    {"type": "text", "value": canal},
                    {"type": "text", "value": url_com},
                    {"type": "text", "value": clave},
                    {"type": "text", "value": fecha_fin_payway},
                ],
            )
            existing.add(clave)
            insertados += 1

    for clave_obsoleta in sorted(existing - claves_validas):
        sql_runner(
            """
            UPDATE promociones
            SET activa = 0, estado_auditoria = 'Depurada', ultima_actualizacion = datetime('now')
            WHERE clave_externa = ? AND COALESCE(activa, 0) = 1 AND COALESCE(en_revision, 0) = 0
            """,
            [{"type": "text", "value": clave_obsoleta}],
        )
        desactivados += 1

    print(
        f"Sync OK -> insertadas: {insertados}, actualizadas: {actualizados}, "
        f"descartadas: {descartados}, duplicadas: {duplicados_omitidos}, desactivadas: {desactivados}"
    )
    return {
        "insertadas": insertados,
        "actualizadas": actualizados,
        "descartadas": descartados,
        "duplicadas": duplicados_omitidos,
        "desactivadas": desactivados,
    }


def main():
    ejecutar_sync_payway()


if __name__ == "__main__":
    main()
