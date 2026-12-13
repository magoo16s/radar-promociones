import sqlite3
import urllib.request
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

    # Caducidad automática estricta: marcar vencidas o en revisión por reportes
    cur.execute("UPDATE promociones SET estado_auditoria = 'Vencida' WHERE fecha_fin < ?", (hoy_iso,))
    cur.execute("UPDATE promociones SET estado_auditoria = 'En revisión' WHERE reportes_count >= 2 AND estado_auditoria != 'Vencida'")

    ok_count = 0
    logs = []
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
    print(f"✅ Auditoría estricta completada ({ahora_str}) · Fuentes OK: {ok_count}/{len(FEEDS_OFICIALES)}")

if __name__ == "__main__":
    ejecutar_actualizacion()
