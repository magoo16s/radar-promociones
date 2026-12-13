from datetime import datetime
import json, re, sqlite3, requests, anthropic
from bs4 import BeautifulSoup

DB_PATH = "promos_bancarias.db"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Accept-Language": "es-AR,es;q=0.9"
}
client = anthropic.Anthropic()

FUENTES_WEB = [
    {"entidad": "MODO", "tipo": "Fintech", "url": "https://www.modo.com.ar/promos"},
    {"entidad": "Banco Ciudad", "tipo": "Banco", "url": "https://www.bancociudad.com.ar/beneficios/"},
    {"entidad": "Cuenta DNI", "tipo": "Fintech", "url": "https://www.bancoprovincia.com.ar/cuentadni/contenidos/cdniBeneficios"},
    {"entidad": "Banco Nación", "tipo": "Banco", "url": "https://www.bna.com.ar/Personas/DescuentosYPromociones"},
    {"entidad": "Banco Macro", "tipo": "Banco", "url": "https://www.macro.com.ar/beneficios"},
    {"entidad": "Banco Galicia", "tipo": "Banco", "url": "https://www.galicia.ar/personas/beneficios"},
]

def asegurar_esquema_vigencia(conn):
    c = conn.cursor()
    cols = [r[1] for r in c.execute("PRAGMA table_info(promociones)").fetchall()]
    if "ultima_actualizacion" not in cols:
        c.execute("ALTER TABLE promociones ADD COLUMN ultima_actualizacion TEXT DEFAULT ''")
    if "fecha_baja" not in cols:
        c.execute("ALTER TABLE promociones ADD COLUMN fecha_baja TEXT DEFAULT ''")
    c.execute("""
        CREATE TABLE IF NOT EXISTS log_actualizaciones (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            fecha_hora TEXT,
            origen TEXT,
            fuentes_ok INTEGER,
            promos_activas INTEGER,
            promos_dadas_baja INTEGER,
            detalle TEXT
        )
    """)
    conn.commit()

def extraer_texto_limpio(url: str) -> str:
    try:
        r = requests.get(url, headers=HEADERS, timeout=14)
        if r.status_code != 200:
            return ""
        soup = BeautifulSoup(r.text, "html.parser")
        for tag in soup(["script", "style", "nav", "footer", "header", "noscript"]):
            tag.decompose()
        bloques = []
        for el in soup.find_all(["article", "section", "div", "li", "p"]):
            txt = re.sub(r"\s+", " ", el.get_text(" ", strip=True))
            if 45 <= len(txt) <= 450 and ("%" in txt or "tope" in txt.lower() or "reintegro" in txt.lower()):
                if txt not in bloques:
                    bloques.append(txt)
        return "\n".join(bloques[:28])
    except Exception:
        return ""

def parsear_lote_con_claude(entidad: str, tipo_entidad: str, texto_web: str) -> list[dict]:
    if not texto_web.strip():
        return []
    prompt = f"""Sos analista de beneficios bancarios en Argentina. Extraé las promociones vigentes del texto de {entidad} y devolvé ÚNICAMENTE un JSON válido (lista de objetos, sin markdown).
Si diferencia segmentos (Cartera General, Selecta, Selecta Black, Éminent, Jubilados y Pensionados, Discapacidad / CUD), creá un objeto por segmento.
Campos exactos:
- "entidad": "{entidad}"
- "tipo_entidad": "{tipo_entidad}"
- "segmento": string ("Cartera General", "Selecta", "Selecta Black", "Éminent", "Jubilados y Pensionados", "Discapacidad / CUD", "Billetera Virtual", etc.)
- "rubro": string ("Supermercados", "Combustibles", "Gastronomía", "Farmacias y Perfumerías", "Electro y Tecnología", "Hogar y Construcción", "Deportes y Calzado", "Indumentaria y Shoppings", "Cines, Librerías y Ocio", "Comercios de Barrio", "Otros")
- "comercio": string
- "dias_semana": string (Lunes, Martes, Miércoles, Jueves, Viernes, Sábado, Domingo separados por coma)
- "porcentaje": int
- "tope_reintegro": int (en pesos, 0 si no figura)
- "frecuencia_tope": string ("Por mes", "Por semana" o "Por transacción")
- "medio_pago": string
- "cuotas_sin_interes": int
- "vigencia_detalle": string

Texto extraído:
{texto_web[:5500]}"""

    try:
        resp = client.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=1500,
            messages=[{"role": "user", "content": prompt}]
        )
        raw = resp.content[0].text.strip().replace("```json", "").replace("```", "").strip()
        data = json.loads(raw)
        return data if isinstance(data, list) else [data]
    except Exception:
        return []

def ejecutar_scraper_completo(origen: str = "Manual") -> dict:
    conn = sqlite3.connect(DB_PATH)
    asegurar_esquema_vigencia(conn)
    c = conn.cursor()

    ahora_str = datetime.now().strftime("%Y-%m-%d %H:%M")
    resumen = {"fuentes_ok": 0, "nuevas": 0, "bajas": 0, "detalle": []}

    for f in FUENTES_WEB:
        txt = extraer_texto_limpio(f["url"])
        if not txt:
            # Si el sitio no respondió o usa JS dinámico, NO tocamos sus promos actuales para no dejar el portal vacío
            resumen["detalle"].append(f"⚠️ {f['entidad']}: sin respuesta directa (se conservan vigentes)")
            continue

        items = parsear_lote_con_claude(f["entidad"], f["tipo"], txt)
        validos = [it for it in items if it.get("porcentaje") and it.get("comercio")]
        if not validos:
            resumen["detalle"].append(f"⚠️ {f['entidad']}: sin promos parseables en esta lectura")
            continue

        resumen["fuentes_ok"] += 1

        # ROTACIÓN LIMPIA: damos de baja las promos anteriores traídas por scraper para esa entidad
        c.execute(
            "UPDATE promociones SET activa = 0, fecha_baja = ? WHERE entidad = ? AND fuente = 'Scraper Web' AND activa = 1",
            (ahora_str, f["entidad"])
        )
        bajas_ent = c.rowcount
        resumen["bajas"] += bajas_ent

        insertadas = 0
        for it in validos:
            c.execute("""
                INSERT INTO promociones
                (entidad, tipo_entidad, segmento, rubro, comercio, dias_semana, porcentaje, tope_reintegro, frecuencia_tope, medio_pago, cuotas_sin_interes, vigencia_detalle, fuente, activa, ultima_actualizacion)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'Scraper Web', 1, ?)
            """, (
                it["entidad"], it["tipo_entidad"], it["segmento"], it["rubro"], it["comercio"],
                it["dias_semana"], int(it["porcentaje"]), int(it.get("tope_reintegro", 0)),
                it.get("frecuencia_tope", "Por mes"), it.get("medio_pago", "QR MODO / Tarjeta"),
                int(it.get("cuotas_sin_interes", 0)), it.get("vigencia_detalle", "Vigente"), ahora_str
            ))
            insertadas += 1
            resumen["nuevas"] += 1

        resumen["detalle"].append(f"✅ {f['entidad']}: {insertadas} activas ({bajas_ent} anteriores archivadas)")

    c.execute(
        "INSERT INTO log_actualizaciones (fecha_hora, origen, fuentes_ok, promos_activas, promos_dadas_baja, detalle) VALUES (?, ?, ?, ?, ?, ?)",
        (ahora_str, origen, resumen["fuentes_ok"], resumen["nuevas"], resumen["bajas"], " | ".join(resumen["detalle"]))
    )
    conn.commit()
    conn.close()
    return resumen

if __name__ == "__main__":
    r = ejecutar_scraper_completo(origen="Tarea Programada Lunes")
    print(r)
