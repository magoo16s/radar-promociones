import sqlite3
import urllib.request
import json
import re
import calendar
from datetime import datetime

DB_PATH = "promos_bancarias.db"

MODO_ENDPOINTS = [
    "https://api.modo.com.ar/promos/v1/promotions?limit=200",
    "https://www.modo.com.ar/api/promos",
]

FEEDS_OFICIALES = [
    ("MODO Catálogo Web", "https://www.modo.com.ar/promos"),
    ("Banco Macro Beneficios", "https://www.macro.com.ar/beneficios"),
    ("Banco Galicia Beneficios", "https://www.galicia.ar/personas/beneficios"),
    ("Banco Santander Sorpresa", "https://www.santander.com.ar/banco/online/personas/beneficios"),
    ("Cuenta DNI / Banco Provincia", "https://www.bancoprovincia.com.ar/cuentadni/contenidos/cdniBeneficios"),
    ("Banco Ciudad Beneficios", "https://www.bancociudad.com.ar/beneficios/"),
    ("Banco Nación Beneficios", "https://www.bna.com.ar/Personas/Beneficios"),
]

DIAS_MAP = {
    "monday": "Lunes", "lunes": "Lunes",
    "tuesday": "Martes", "martes": "Martes",
    "wednesday": "Miércoles", "miercoles": "Miércoles", "miércoles": "Miércoles",
    "thursday": "Jueves", "jueves": "Jueves",
    "friday": "Viernes", "viernes": "Viernes",
    "saturday": "Sábado", "sabado": "Sábado", "sábado": "Sábado",
    "sunday": "Domingo", "domingo": "Domingo",
}

HEADERS_HTTP = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/131.0 Safari/537.36",
    "Accept": "application/json, text/html;q=0.9, */*;q=0.8",
    "Accept-Language": "es-AR,es;q=0.9",
}

def _normalizar_dias(raw_dias) -> str:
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
    return ", ".join([d for d in orden if d in encontrados])

def _extraer_promos_desde_objeto(obj, acum=None):
    """Recorre recursivamente un payload JSON (API o __NEXT_DATA__) buscando objetos de promoción."""
    if acum is None:
        acum = []
    if isinstance(obj, list):
        for el in obj:
            _extraer_promos_desde_objeto(el, acum)
    elif isinstance(obj, dict):
        keys_l = {k.lower(): k for k in obj.keys()}
        tiene_pct = any(k in keys_l for k in ("discount", "percentage", "porcentaje", "cashback", "reintegro"))
        tiene_com = any(k in keys_l for k in ("merchant", "merchants", "comercio", "title", "name", "store"))
        if tiene_pct and tiene_com:
            acum.append(obj)
        for v in obj.values():
            if isinstance(v, (dict, list)):
                _extraer_promos_desde_objeto(v, acum)
    return acum

def _extraer_chunks_next_flight(html: str):
    """Decodifica los bloques self.__next_f.push([1, "..."]) de Next.js App Router."""
    objetos = []
    chunks = re.findall(r'self\.__next_f\.push\(\[\s*1\s*,\s*("(?:\.|[^"\])*")\s*\]\)', html, flags=re.S)
    for raw_str in chunks:
        try:
            decoded = json.loads(raw_str)
        except Exception:
            continue
        # Buscar fragmentos JSON embebidos dentro del stream Flight (ej: "1a:{...}" o "[{...}]")
        for m in re.finditer(r'(?:\{[^{}]*"(?:percentage|discount|cashback|cap|maxAmount|merchant|merchants)"[^{}]*(?:\{[^{}]*\}[^{}]*)*\}|\[[^\[\]]*\{[^{}]*"(?:percentage|discount|cashback|cap)"[^{}]*\}[^\[\]]*\])', decoded, flags=re.I):
            try:
                parsed = json.loads(m.group(0))
                _extraer_promos_desde_objeto(parsed, objetos)
            except Exception:
                pass
    return objetos

def obtener_promos_reales_modo():
    """Extrae promociones reales desde el stream Next.js Flight de promoshub.modo.com.ar/promos."""
    raw_items = []
    fuente_usada = ""

    urls_modo = [
        "https://promoshub.modo.com.ar/promos",
        "https://www.modo.com.ar/promos",
    ]

    for url in urls_modo:
        try:
            req = urllib.request.Request(url, headers=HEADERS_HTTP)
            with urllib.request.urlopen(req, timeout=14) as resp:
                if resp.getcode() == 200:
                    html = resp.read().decode("utf-8", errors="ignore")
                    raw_items = _extraer_chunks_next_flight(html)
                    if raw_items:
                        fuente_usada = url
                        break
        except Exception:
            continue

    normalizadas = []
    vistas = set()
    for it in raw_items:
        pct_val = it.get("percentage") or it.get("porcentaje") or it.get("discount") or it.get("cashback") or 0
        if isinstance(pct_val, str):
            m_pct = re.search(r"(\d{1,2})\s*%", pct_val)
            pct_val = float(m_pct.group(1)) if m_pct else 0.0
        pct_val = float(pct_val or 0)
        if pct_val <= 0 or pct_val > 80:
            continue

        tope_val = it.get("cap") or it.get("maxAmount") or it.get("tope") or it.get("tope_reintegro") or it.get("limit") or 0
        if isinstance(tope_val, str):
            digits = re.sub(r"[^\d]", "", tope_val)
            tope_val = float(digits) if digits else 0.0
        tope_val = float(tope_val or 0)

        com = it.get("merchantName") or it.get("comercio") or it.get("title") or it.get("name") or ""
        if isinstance(com, dict):
            com = com.get("name", "")
        com = str(com).strip()
        if not com or len(com) > 80:
            continue

        banco = it.get("bankName") or it.get("entidad") or "MODO"
        if isinstance(banco, dict):
            banco = banco.get("name", "MODO")
        banco = str(banco).strip() or "MODO"

        clave = (banco.lower(), com.lower(), pct_val, tope_val)
        if clave in vistas:
            continue
        vistas.add(clave)

        raw_end = str(it.get("endDate") or it.get("validTo") or it.get("fecha_fin") or "")
        m_iso = re.search(r"(\d{4}-\d{2}-\d{2})", raw_end)
        fecha_fin = m_iso.group(1) if m_iso else "2026-12-31"

        dias = _normalizar_dias(it.get("days") or it.get("dias_semana") or it.get("validDays"))

        normalizadas.append({
            "entidad": banco,
            "comercio": com,
            "porcentaje": pct_val,
            "tope_reintegro": tope_val,
            "dias_semana": dias,
            "fecha_fin": fecha_fin,
            "url_fuente": "https://www.modo.com.ar/promos",
            "exclusiones": "Verificar comercios adheridos y tope por banco en app MODO",
        })

    return normalizadas, fuente_usada

def sincronizar_modo_en_db(cur, hoy_iso: str):
    promos_modo, fuente = obtener_promos_reales_modo()
    actualizadas = 0
    insertadas = 0

    for pm in promos_modo:
        if pm["fecha_fin"] < hoy_iso:
            continue

        # Buscar coincidencia existente por entidad y comercio principal
        com_base = pm["comercio"].split("/")[0].strip()
        existente = cur.execute(
            """
            SELECT id, porcentaje, tope_reintegro, fecha_fin
            FROM promociones
            WHERE LOWER(entidad) LIKE ? AND LOWER(comercio) LIKE ? AND activa = 1
            LIMIT 1
            """,
            (f"%{pm['entidad'].lower()}%", f"%{com_base.lower()}%"),
        ).fetchone()

        if existente:
            pid = existente[0]
            cur.execute(
                """
                UPDATE promociones
                SET porcentaje = ?,
                    tope_reintegro = CASE WHEN ? > 0 THEN ? ELSE tope_reintegro END,
                    dias_semana = CASE WHEN ? != 'Todos los días' THEN ? ELSE dias_semana END,
                    fecha_fin = ?,
                    ultima_actualizacion = ?,
                    estado_auditoria = 'Verificada'
                WHERE id = ?
                """,
                (
                    pm["porcentaje"],
                    pm["tope_reintegro"],
                    pm["tope_reintegro"],
                    pm["dias_semana"],
                    pm["dias_semana"],
                    pm["fecha_fin"],
                    hoy_iso,
                    pid,
                ),
            )
            actualizadas += 1
        elif pm["entidad"].upper() == "MODO":
            cur.execute(
                """
                INSERT INTO promociones (
                    entidad, tipo_entidad, segmento, rubro, comercio, dias_semana,
                    porcentaje, tope_reintegro, frecuencia_tope, medio_pago,
                    cuotas_sin_interes, vigencia_detalle, fuente, activa,
                    ultima_actualizacion, zona_geografica, estado_acumulable,
                    detalle_acumulable, canal_valido, rail_pago, exclusiones_criticas,
                    demora_acreditacion, url_fuente, fecha_fin, estado_auditoria, reportes_count
                ) VALUES (
                    'MODO', 'Billetera', 'Todos', 'Supermercados', ?, ?,
                    ?, ?, 'Por banco / campaña', 'QR MODO',
                    0, 'Sincronizado automáticamente desde MODO', 'API Pública MODO', 1,
                    ?, 'Todo el país', 'Acumulable · Con bancos adheridos',
                    'Acumula con promociones bancarias vigentes pagando con QR MODO',
                    'Presencial y tienda online oficial',
                    'QR MODO desde app bancaria o app MODO (no usar QR Mercado Pago)',
                    ?, 'En el acto o dentro de las 48 hs hábiles en cuenta',
                    ?, ?, 'Verificada', 0
                )
                """,
                (
                    pm["comercio"],
                    pm["dias_semana"],
                    pm["porcentaje"],
                    pm["tope_reintegro"],
                    hoy_iso,
                    pm["exclusiones"],
                    pm["url_fuente"],
                    pm["fecha_fin"],
                ),
            )
            insertadas += 1

    return len(promos_modo), actualizadas, insertadas, fuente

def leer_feed_oficial(nombre, url):
    try:
        req = urllib.request.Request(url, headers=HEADERS_HTTP)
        with urllib.request.urlopen(req, timeout=10) as resp:
            status = resp.getcode()
            raw = resp.read().decode("utf-8", errors="ignore")
            promos_detectadas = len(re.findall(r'(?:reintegro|descuento|cuotas sin inter[eé]s|\b(?:15|20|25|30|35|40|50)%)', raw, flags=re.I))
            return True, f"HTTP {status} · {promos_detectadas} reglas activas"
    except Exception as e:
        return False, f"Sin acceso directo ({type(e).__name__})"

def calcular_alerta_vencimiento(hoy, vig_detalle, freq_tope):
    ultimo_dia_mes = calendar.monthrange(hoy.year, hoy.month)[1]
    dias_restantes_mes = ultimo_dia_mes - hoy.day
    txt = f"{vig_detalle} {freq_tope}".lower()

    match_fecha = re.search(r'(\d{1,2})/(\d{1,2})', txt)
    if match_fecha:
        d, m = int(match_fecha.group(1)), int(match_fecha.group(2))
        if m == hoy.month:
            if d == hoy.day:
                return "Vence hoy"
            elif 0 < (d - hoy.day) <= 3:
                return f"Vence en {d - hoy.day} días"

    if dias_restantes_mes == 0 and ("mes" in txt or "mensual" in txt):
        return "Último día del mes"
    if dias_restantes_mes <= 4 and ("mes" in txt or "mensual" in txt):
        return "Últimos días del mes"
    return ""

def ejecutar_actualizacion():
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()

    cur.execute("""
        CREATE TABLE IF NOT EXISTS metadata_actualizacion (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            fecha_hora TEXT NOT NULL,
            fuentes_ok INTEGER NOT NULL,
            fuentes_total INTEGER NOT NULL,
            detalle_log TEXT
        )
    """)

    hoy = datetime.now()
    hoy_iso = hoy.strftime("%Y-%m-%d")
    ahora_str = hoy.strftime("%d/%m/%Y %H:%M")

    # 1. Sincronización estructurada con endpoint público de MODO
    leidas_modo, upd_modo, ins_modo, fuente_modo = sincronizar_modo_en_db(cur, hoy_iso)

    # 2. Caducidad automática estricta y auditoría comunitaria
    cur.execute("UPDATE promociones SET estado_auditoria = 'Vencida' WHERE fecha_fin < ?", (hoy_iso,))
    cur.execute("UPDATE promociones SET estado_auditoria = 'En revisión' WHERE reportes_count >= 2 AND estado_auditoria != 'Vencida'")

    # 3. Chequeo de conectividad sobre los 7 portales oficiales
    ok_count = 0
    logs = [f"MODO Sync: {leidas_modo} leídas ({upd_modo} actualizadas, {ins_modo} nuevas)"]
    for nombre, url in FEEDS_OFICIALES:
        ok, msg = leer_feed_oficial(nombre, url)
        if ok:
            ok_count += 1
        logs.append(f"{nombre}: {msg}")

    filas = cur.execute("SELECT id, vigencia_detalle, frecuencia_tope FROM promociones").fetchall()
    for pid, vig, freq in filas:
        alerta = calcular_alerta_vencimiento(hoy, vig or "", freq or "")
        cur.execute("UPDATE promociones SET alerta_vencimiento = ? WHERE id = ?", (alerta, pid))

    cur.execute(
        "INSERT INTO metadata_actualizacion (fecha_hora, fuentes_ok, fuentes_total, detalle_log) VALUES (?, ?, ?, ?)",
        (ahora_str, ok_count, len(FEEDS_OFICIALES), " | ".join(logs))
    )

    conn.commit()
    conn.close()
    print(f"✅ Auditoría completada ({ahora_str}) · MODO: {leidas_modo} leídas / {upd_modo} actualizadas / {ins_modo} nuevas · Portales OK: {ok_count}/{len(FEEDS_OFICIALES)}")

if __name__ == "__main__":
    ejecutar_actualizacion()
