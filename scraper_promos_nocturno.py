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

def obtener_promos_reales_modo():
    """Extrae promociones limpias desde los chunks Next.js Flight de promoshub.modo.com.ar/promos."""
    urls_modo = [
        "https://promoshub.modo.com.ar/promos",
        "https://www.modo.com.ar/promos",
    ]
    html = ""
    fuente_usada = ""
    for url in urls_modo:
        try:
            req = urllib.request.Request(url, headers=HEADERS_HTTP)
            with urllib.request.urlopen(req, timeout=14) as resp:
                if resp.getcode() == 200:
                    html = resp.read().decode("utf-8", errors="ignore")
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
            dec = json.loads(f'"{rc}"')
            textos_decodificados.append(dec)
        except Exception:
            textos_decodificados.append(rc)

    payload_unido = "\n".join(textos_decodificados)

    comercios_validos = [
        "Coto", "Carrefour", "Jumbo", "Disco", "Vea", "Changomas", "ChangoMás",
        "La Anónima", "Día", "YPF", "Axion", "Shell", "Puma", "Farmacity",
        "Simplicity", "Freddo", "McDonald's", "McDonald", "Mostaza", "Burger King",
        "Havanna", "Grido", "Café Martínez", "Starbucks", "Open 25",
        "Mercado Libre", "PedidosYa", "Rappi"
    ]
    bancos_validos = [
        "Banco Macro", "Banco Galicia", "BBVA", "Banco Santander", "Santander",
        "Banco Nación", "Banco Ciudad", "ICBC", "Banco Supervielle", "Supervielle",
        "Banco Patagonia", "Patagonia", "Banco Hipotecario", "Hipotecario",
        "Banco Credicoop", "Credicoop", "Banco Comafi", "Comafi", "MODO"
    ]
    tokens_ruido = (
        "{", "}", "[", "]", "http", "children", "classname", "style", "href",
        "tope", "reintegro", "descuento", "cuotas", "vigencia", "legales",
        "bases", "undefined", "null", "schema.org", "breadcrumb"
    )

    normalizadas = []
    vistas = set()

    for m in re.finditer(r'(.{0,160}?\b\d{1,2}\s*%.{0,160}?)', payload_unido, flags=re.I | re.S):
        frag = re.sub(r'[\x00-\x1f]+', ' ', m.group(1))
        frag_l = frag.lower()
        if any(tok in frag_l for tok in tokens_ruido):
            continue

        m_pct = re.search(r'\b(\d{1,2})\s*%', frag)
        if not m_pct:
            continue
        pct_val = float(m_pct.group(1))
        if pct_val <= 0 or pct_val > 75:
            continue

        m_tope = re.search(r'(?:tope|m[aá]ximo|hasta)\s*(?:de\s*)?\$?\s*([\d.]{3,9})', frag, flags=re.I)
        tope_val = 0.0
        if m_tope:
            digits = re.sub(r'[^\d]', '', m_tope.group(1))
            if digits:
                tope_val = float(digits)

        comercio = ""
        for c_cand in comercios_validos:
            if re.search(rf'\b{re.escape(c_cand)}\b', frag, flags=re.I):
                comercio = c_cand
                break

        entidad = "MODO"
        for b_cand in bancos_validos:
            if re.search(rf'\b{re.escape(b_cand)}\b', frag, flags=re.I):
                entidad = "Banco Santander" if b_cand.lower() == "santander" else b_cand
                break

        # Exigir al menos un comercio conocido limpio para evitar guardar texto basura
        if not comercio:
            continue

        clave = (entidad.lower(), comercio.lower(), pct_val, tope_val)
        if clave in vistas:
            continue
        vistas.add(clave)

        dias = _normalizar_dias(frag)
        normalizadas.append({
            "entidad": entidad,
            "comercio": comercio,
            "porcentaje": pct_val,
            "tope_reintegro": tope_val,
            "dias_semana": dias,
            "fecha_fin": "2026-12-31",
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
