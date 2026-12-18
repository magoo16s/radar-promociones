import sqlite3

conn = sqlite3.connect("promos_bancarias.db")
cur = conn.cursor()

# Normalizar la fila #177 ('ChangoMás') y corregir tope_reintegro=2027 -> 0
cur.execute("""
    UPDATE promociones
    SET comercio = 'ChangoMás',
        tope_reintegro = 0
    WHERE id = 177
""")

# Desactivar la fila duplicada #123 ('Changomas') para no perder trazabilidad
cur.execute("""
    UPDATE promociones
    SET activa = 0
    WHERE id = 123
""")

conn.commit()
print("Filas #177 actualizada y #123 desactivada correctamente.")
conn.close()
