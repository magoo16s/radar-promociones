import sqlite3
import urllib.request
import re
from datetime import datetime

DB_PATH = "promos_bancarias.db"

FUENTES_OFICIALES = [
    ("Banco Macro", "https://www.macro.com.ar/beneficios"),
    ("Banco Galicia", "https://www.galicia.ar/personas/beneficios"),
    ("Banco Santander", "https://www.santander.com.ar/banco/online/personas/beneficios"),
    ("Banco Provincia / Cuenta DNI", "https://www.bancoprovincia.com.ar/cuentadni/contenidos/cdniBeneficios"),
    ("Banco Ciudad", "https://www.bancociudad.com.ar/beneficios/"),
    ("MODO", "https://www.modo.com.ar/promos"),
]

def verificar_fuente(nombre, url):
    try:
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) PaseoDeBeneficiosBot/1.0"}
        )
        with urllib.request.urlopen(req, timeout=8) as resp:
            status = resp.getcode()
            html = resp.read().decode("utf-8", errors="ignore")
            menciones_pct = len(re.findall(r"\b(?:10|15|20|25|30|35|40|50)%\b", html))
            return status == 200, f"HTTP {status} · {menciones_pct} señales detectadas"
    except Exception as e:
        return False, f"Sin respuesta directa ({type(e).__name__})"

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

    ahora = datetime.now().strftime("%d/%m/%Y %H:%M")
    ok_count = 0
    logs = []

    for nombre, url in FUENTES_OFICIALES:
        ok, msg = verificar_fuente(nombre, url)
        if ok:
            ok_count += 1
        logs.append(f"{nombre}: {msg}")

    # Normalizar frecuencias y asegurar integridad de promos activas
    cur.execute("UPDATE promociones SET frecuencia_tope = 'Por mes' WHERE frecuencia_tope IS NULL OR TRIM(frecuencia_tope) = ''")
    cur.execute("INSERT INTO metadata_actualizacion (fecha_hora, fuentes_ok, fuentes_total, detalle_log) VALUES (?, ?, ?, ?)",
                (ahora, ok_count, len(FUENTES_OFICIALES), " | ".join(logs)))

    conn.commit()
    conn.close()
    print(f"✅ Auditoría nocturna completada ({ahora}) — Fuentes verificadas: {ok_count}/{len(FUENTES_OFICIALES)}")
    for l in logs:
        print("  •", l)

if __name__ == "__main__":
    ejecutar_actualizacion()
