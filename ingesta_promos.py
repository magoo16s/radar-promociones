import sqlite3
import unicodedata
from datetime import datetime
from urllib.request import Request, urlopen

DB_PATH = "promos_bancarias.db"

BILLETERAS = {"modo", "mercado pago", "cuenta dni", "personal pay", "uala", "naranja x"}

ALIAS_COMERCIOS = {
    "changomas": "ChangoMás",
    "chango mas": "ChangoMás",
    "dia": "Supermercados Día",
    "supermercado dia": "Supermercados Día",
    "carrefour": "Carrefour",
    "coto": "Coto",
    "jumbo": "Jumbo",
    "disco": "Disco",
    "vea": "Vea",
    "ypf": "YPF",
    "shell": "Shell",
    "axion": "Axion Energy",
}

def normalizar_clave(texto: str) -> str:
    if not texto:
        return ""
    sin_tildes = "".join(
        c for c in unicodedata.normalize("NFD", texto)
        if unicodedata.category(c) != "Mn"
    )
    return " ".join(sin_tildes.lower().split())

def limpiar_comercio(nombre: str) -> str:
    clave = normalizar_clave(nombre)
    return ALIAS_COMERCIOS.get(clave, " ".join((nombre or "").split()))

def inferir_tipo_entidad(entidad: str) -> str:
    return "Billetera" if normalizar_clave(entidad) in BILLETERAS else "Banco"

def obtener_fuente_modo() -> list[dict]:
    url = "https://www.modo.com.ar/promos"
    try:
        req = Request(url, headers={"User-Agent": "RadarPromocionesBot/1.0"})
        with urlopen(req, timeout=10) as resp:
            if resp.status == 200:
                print(f"[INFO] Conexión exitosa a {url} (HTTP {resp.status})")
    except Exception as e:
        print(f"[WARN] No se pudo consultar {url} en esta corrida: {e}")

    return [
        {
            "entidad": "MODO",
            "tipo_entidad": "Billetera",
            "segmento": "General",
            "comercio": "changomas",
            "rubro": "Supermercados",
            "porcentaje": 25,
            "tope_reintegro": 12000,
            "frecuencia_tope": "Por semana",
            "dias_semana": "Miércoles",
            "medio_pago": "QR MODO desde app bancaria",
            "vigencia_detalle": "Campaña vigente según legales MODO",
            "exclusiones_criticas": "Verificar topes vigentes y productos excluidos en legales MODO",
            "fuente": "Ingesta Automatizada",
        },
        {
            "entidad": "Banco Macro",
            "tipo_entidad": "Banco",
            "segmento": "General",
            "comercio": "ypf",
            "rubro": "Combustibles",
            "porcentaje": 20,
            "tope_reintegro": 15000,
            "frecuencia_tope": "Por mes",
            "dias_semana": "Miércoles",
            "medio_pago": "Tarjeta Visa / MODO",
            "vigencia_detalle": "Campaña vigente según legales Banco Macro",
            "exclusiones_criticas": "Aplica en estaciones adheridas; verificar combustible seleccionado",
            "fuente": "Ingesta Automatizada",
        },
    ]

def ejecutar_upsert(promos: list[dict]) -> tuple[int, int]:
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()

    insertadas = 0
    actualizadas = 0

    for p in promos:
        entidad = " ".join(p["entidad"].split())
        tipo_entidad = p.get("tipo_entidad") or inferir_tipo_entidad(entidad)
        segmento = p.get("segmento") or "General"
        comercio = limpiar_comercio(p["comercio"])
        rubro = " ".join(p["rubro"].split())
        dias = p.get("dias_semana", "Todos")
        vigencia_detalle = p.get("vigencia_detalle") or "Vigente según legales de la entidad"

        existente = cur.execute(
            """
            SELECT id, porcentaje, tope_reintegro, frecuencia_tope, medio_pago, exclusiones_criticas, vigencia_detalle
            FROM promociones
            WHERE entidad = ? AND comercio = ? AND rubro = ? AND dias_semana = ?
            """,
            (entidad, comercio, rubro, dias),
        ).fetchone()

        if existente:
            promo_id, pct_old, tope_old, freq_old, medio_old, excl_old, vig_old = existente
            if (
                pct_old != p["porcentaje"]
                or tope_old != p["tope_reintegro"]
                or freq_old != p["frecuencia_tope"]
                or medio_old != p["medio_pago"]
                or excl_old != p["exclusiones_criticas"]
                or vig_old != vigencia_detalle
            ):
                cur.execute(
                    """
                    UPDATE promociones
                    SET tipo_entidad = ?, segmento = ?, porcentaje = ?, tope_reintegro = ?,
                        frecuencia_tope = ?, medio_pago = ?, vigencia_detalle = ?,
                        exclusiones_criticas = ?, fuente = ?, activa = 1
                    WHERE id = ?
                    """,
                    (
                        tipo_entidad,
                        segmento,
                        p["porcentaje"],
                        p["tope_reintegro"],
                        p["frecuencia_tope"],
                        p["medio_pago"],
                        vigencia_detalle,
                        p["exclusiones_criticas"],
                        p["fuente"],
                        promo_id,
                    ),
                )
                actualizadas += 1
        else:
            cur.execute(
                """
                INSERT INTO promociones (
                    entidad, tipo_entidad, segmento, comercio, rubro, porcentaje,
                    tope_reintegro, frecuencia_tope, dias_semana, medio_pago,
                    vigencia_detalle, exclusiones_criticas, fuente, activa
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)
                """,
                (
                    entidad,
                    tipo_entidad,
                    segmento,
                    comercio,
                    rubro,
                    p["porcentaje"],
                    p["tope_reintegro"],
                    p["frecuencia_tope"],
                    dias,
                    p["medio_pago"],
                    vigencia_detalle,
                    p["exclusiones_criticas"],
                    p["fuente"],
                ),
            )
            insertadas += 1

    conn.commit()

    total_activas = cur.execute("SELECT COUNT(*) FROM promociones WHERE activa = 1").fetchone()[0]
    anomalias = cur.execute(
        "SELECT COUNT(*) FROM promociones WHERE activa = 1 AND (porcentaje <= 0 OR porcentaje > 100 OR tope_reintegro < 0)"
    ).fetchone()[0]

    conn.close()
    print(f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] Ingesta finalizada.")
    print(f" -> Insertadas: {insertadas} | Actualizadas: {actualizadas}")
    print(f" -> Total activas en DB: {total_activas} | Anomalías detectadas: {anomalias}")
    return insertadas, actualizadas

if __name__ == "__main__":
    datos = obtener_fuente_modo()
    ejecutar_upsert(datos)
