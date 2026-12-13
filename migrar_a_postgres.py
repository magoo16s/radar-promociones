import os
import sqlite3

def migrar(postgres_url: str):
    try:
        import psycopg2
    except ImportError:
        print("Instalá el driver primero con: pip install psycopg2-binary")
        return

    sq = sqlite3.connect("promos_bancarias.db")
    sq.row_factory = sqlite3.Row
    filas = sq.execute("SELECT * FROM promociones").fetchall()
    sq.close()

    pg = psycopg2.connect(postgres_url)
    cur = pg.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS promociones (
            id INTEGER PRIMARY KEY,
            entidad TEXT,
            tipo_entidad TEXT,
            segmento TEXT,
            rubro TEXT,
            comercio TEXT,
            dias_semana TEXT,
            porcentaje REAL,
            tope_reintegro REAL,
            frecuencia_tope TEXT,
            medio_pago TEXT,
            cuotas_sin_interes INTEGER,
            vigencia_detalle TEXT,
            fuente TEXT,
            activa INTEGER,
            zona_geografica TEXT,
            estado_acumulable TEXT,
            detalle_acumulable TEXT,
            canal_valido TEXT,
            rail_pago TEXT,
            exclusiones_criticas TEXT,
            demora_acreditacion TEXT,
            url_fuente TEXT,
            fecha_fin TEXT,
            estado_auditoria TEXT,
            reportes_count INTEGER
        )
    """)

    for r in filas:
        d = dict(r)
        cur.execute("""
            INSERT INTO promociones (
                id, entidad, tipo_entidad, segmento, rubro, comercio, dias_semana,
                porcentaje, tope_reintegro, frecuencia_tope, medio_pago, cuotas_sin_interes,
                vigencia_detalle, fuente, activa, zona_geografica, estado_acumulable,
                detalle_acumulable, canal_valido, rail_pago, exclusiones_criticas,
                demora_acreditacion, url_fuente, fecha_fin, estado_auditoria, reportes_count
            ) VALUES (
                %(id)s, %(entidad)s, %(tipo_entidad)s, %(segmento)s, %(rubro)s, %(comercio)s, %(dias_semana)s,
                %(porcentaje)s, %(tope_reintegro)s, %(frecuencia_tope)s, %(medio_pago)s, %(cuotas_sin_interes)s,
                %(vigencia_detalle)s, %(fuente)s, %(activa)s, %(zona_geografica)s, %(estado_acumulable)s,
                %(detalle_acumulable)s, %(canal_valido)s, %(rail_pago)s, %(exclusiones_criticas)s,
                %(demora_acreditacion)s, %(url_fuente)s, %(fecha_fin)s, %(estado_auditoria)s, %(reportes_count)s
            )
            ON CONFLICT (id) DO UPDATE SET
                porcentaje = EXCLUDED.porcentaje,
                tope_reintegro = EXCLUDED.tope_reintegro,
                dias_semana = EXCLUDED.dias_semana,
                estado_auditoria = EXCLUDED.estado_auditoria,
                reportes_count = EXCLUDED.reportes_count
        """, d)

    pg.commit()
    pg.close()
    print(f"✅ {len(filas)} promociones sincronizadas con PostgreSQL.")

if __name__ == "__main__":
    url = os.getenv("DATABASE_URL")
    if not url:
        print("Definí DATABASE_URL='postgresql://usuario:clave@host:5432/db' y ejecutá nuevamente.")
    else:
        migrar(url)
