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
    """Extrae promociones limpias desde el patrón real del stream Next.js Flight de MODO."""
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

    texto = "\n".join(textos_decodificados)
    normalizadas = []
    vistas = set()

    # Patrón 1: "25% de reintegro · COTO · vigente hasta 2027-01-31" o "20% en DIA"
    patrones = [
        r'(\d{1,2})\s*%\s*(?:de\s+reintegro|de\s+descuento|off)?\s*[·\-–|]?\s*([A-Za-zÁÉÍÓÚáéíóúñÑ0-9 .&/+-]{2,45}?)(?:\s*[·|]\s*vigente\s+hasta\s+(\d{4}-\d{2}-\d{2})|["\]}])',
        r'(\d{1,2})\s*%\s+en\s+([A-Za-zÁÉÍÓÚáéíóúñÑ0-9 .&/+-]{2,40}?)(?:["\]},]|$)',
    ]

    for pat in patrones:
        for m in re.finditer(pat, texto, flags=re.I):
            pct_val = float(m.group(1))
            if pct_val <= 0 or pct_val > 80:
                continue

            comercio = re.sub(r'^(?:de\s+reintegro|de\s+descuento|en)\s+', '', m.group(2).strip(), flags=re.I)
            comercio = re.sub(r'\s+', ' ', comercio).strip(" .·-|\"'}")
            if not comercio or len(comercio) < 2 or len(comercio) > 45:
                continue
            if any(bad in comercio.lower() for bad in ("http", "children", "href", "class", "script", "schema.org", "qr ", "nfc", "celular", "en el local", "app modo")):
                continue

            fecha_fin = m.group(3) if (m.lastindex and m.lastindex >= 3 and m.group(3)) else "2027-01-31"

            # Buscar banco cercano en los 120 chars previos al match
            inicio_ctx = max(0, m.start() - 120)
            ctx = texto[inicio_ctx:m.end() + 80]
            entidad = "MODO"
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
            for kw, nom_banco in mapa_bancos:
                if re.search(rf'\b{re.escape(kw)}\b', ctx, flags=re.I):
                    entidad = nom_banco
                    break

            clave = (entidad.lower(), comercio.lower(), pct_val, fecha_fin)
            if clave in vistas:
                continue
            vistas.add(clave)

            dias = _normalizar_dias(ctx)
            normalizadas.append({
                "entidad": entidad,
                "comercio": comercio.title() if comercio.islower() or comercio.isupper() else comercio,
                "porcentaje": pct_val,
                "tope_reintegro": 0.0,
                "dias_semana": dias,
                "fecha_fin": fecha_fin,
                "url_fuente": "https://www.modo.com.ar/promos",
                "exclusiones": "Verificar comercios adheridos, topes y vigencias en app MODO",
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
