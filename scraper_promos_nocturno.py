import sqlite3
import urllib.request
import json
import re
import calendar
from datetime import datetime

DB_PATH = "promos_bancarias.db"

FEEDS_OFICIALES = [
    ("MODO Catálogo Web", "https://www.modo.com.ar/promos"),
    ("Banco Macro Beneficios", "https://www.macro.com.ar/beneficios"),
    ("Banco Galicia Beneficios", "https://www.galicia.ar/personas/beneficios"),
    ("Banco Santander Sorpresa", "https://www.santander.com.ar/banco/online/personas/beneficios"),
    ("Cuenta DNI / Banco Provincia", "https://www.bancoprovincia.com.ar/cuentadni/contenidos/cdniBeneficios"),
    ("Banco Ciudad Beneficios", "https://www.bancociudad.com.ar/beneficios/"),
    ("Banco Nación Beneficios", "https://www.bna.com.ar/Personas/Beneficios"),
]

def leer_feed_oficial(nombre, url):
    try:
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/131.0 Safari/537.36",
                "Accept": "text/html,application/json;q=0.9,*/*;q=0.8",
            }
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            status = resp.getcode()
            raw = resp.read().decode("utf-8", errors="ignore")

            # Extraer datos estructurados JSON-LD / Next.js si existen en el HTML
            json_blocks = re.findall(r'<script[^>]*type="application/ld\+json"[^>]*>(.*?)</script>', raw, flags=re.S)
            promos_detectadas = len(re.findall(r'(?:reintegro|descuento|cuotas sin inter[eé]s|\b(?:15|20|25|30|35|40|50)%)', raw, flags=re.I))
            fechas_vigencia = re.findall(r'hasta el (\d{1,2}/\d{1,2}(?:/\d{2,4})?)', raw, flags=re.I)

            resumen_fecha = f" · Vigencia detectada hasta {fechas_vigencia[0]}" if fechas_vigencia else ""
            return True, f"HTTP {status} · {promos_detectadas} reglas activas{resumen_fecha}", fechas_vigencia
    except Exception as e:
        return False, f"Sin acceso directo ({type(e).__name__})", []

def calcular_alerta_vencimiento(hoy, vig_detalle, freq_tope):
    ultimo_dia_mes = calendar.monthrange(hoy.year, hoy.month)[1]
    dias_restantes_mes = ultimo_dia_mes - hoy.day
    txt = f"{vig_detalle} {freq_tope}".lower()

    # Buscar fecha explícita tipo dd/mm en la letra chica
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

    cols = [r[1] for r in cur.execute("PRAGMA table_info(promociones)").fetchall()]
    if "alerta_vencimiento" not in cols:
        cur.execute("ALTER TABLE promociones ADD COLUMN alerta_vencimiento TEXT DEFAULT ''")

    hoy = datetime.now()
    ahora_str = hoy.strftime("%d/%m/%Y %H:%M")
    ok_count = 0
    logs = []

    for nombre, url in FEEDS_OFICIALES:
        ok, msg, _ = leer_feed_oficial(nombre, url)
        if ok:
            ok_count += 1
        logs.append(f"{nombre}: {msg}")

    filas = cur.execute("SELECT id, vigencia_detalle, frecuencia_tope FROM promociones").fetchall()
    alertas_activas = 0
    for pid, vig, freq in filas:
        alerta = calcular_alerta_vencimiento(hoy, vig or "", freq or "")
        if alerta:
            alertas_activas += 1
        cur.execute("UPDATE promociones SET alerta_vencimiento = ? WHERE id = ?", (alerta, pid))

    cur.execute(
        "INSERT INTO metadata_actualizacion (fecha_hora, fuentes_ok, fuentes_total, detalle_log) VALUES (?, ?, ?, ?)",
        (ahora_str, ok_count, len(FEEDS_OFICIALES), " | ".join(logs))
    )

    conn.commit()
    conn.close()
    print(f"✅ Scraper nocturno completado ({ahora_str}) · Fuentes OK: {ok_count}/{len(FEEDS_OFICIALES)} · Alertas vencimiento: {alertas_activas}")

if __name__ == "__main__":
    ejecutar_actualizacion()
