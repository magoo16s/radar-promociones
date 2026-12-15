import sqlite3

conn = sqlite3.connect("promos_bancarias.db")
conn.row_factory = sqlite3.Row
cur = conn.cursor()

ids = [123, 177, 1, 2, 4, 5, 13, 58, 31, 63, 29, 52, 23, 24, 44, 76]
placeholders = ",".join("?" for _ in ids)

rows = cur.execute(f"""
    SELECT id, entidad, comercio, rubro, porcentaje, tope_reintegro, frecuencia_tope,
           dias_semana, medio_pago, exclusiones_criticas, fuente, activa
    FROM promociones
    WHERE id IN ({placeholders})
    ORDER BY entidad, comercio, id
""", ids).fetchall()

for r in rows:
    print(dict(r))

conn.close()
