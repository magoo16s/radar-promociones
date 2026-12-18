import sqlite3

conn = sqlite3.connect("promos_bancarias.db")
cur = conn.cursor()

# Asegura columnas opcionales si existieran o inserta con columnas estándar
cols_info = [r[1] for r in cur.execute("PRAGMA table_info(promociones)").fetchall()]

promos_nuevas = [
    ("BIND", "Comercios Adheridos / QR", "Supermercados", 20, 10000, "Por mes", "Miércoles", "QR / Transferencia / Débito BIND", "Verificar comercios adheridos y vigencia en app BIND", "Base Provincial / BIND", 1),
    ("BIND", "Gastronomía y Cafeterías", "Gastronomía", 25, 8000, "Por mes", "Viernes, Sábado", "QR / Tarjeta BIND", "Verificar topes por cuenta y locales adheridos", "Base Provincial / BIND", 1),
    ("Banco de Córdoba", "Supermercados Adheridos / Cordobesa", "Supermercados", 25, 15000, "Por mes", "Miércoles", "Tarjeta Cordobesa / QR MODO", "Excluye carnes, leches infantiles, electro y rubros no adheridos", "Base Provincial / BIND", 1),
    ("Banco de Córdoba", "YPF / Estaciones Adheridas", "Combustibles", 15, 10000, "Por mes", "Lunes", "Tarjeta Cordobesa / QR MODO", "Solo combustibles líquidos seleccionados; excluye GNC y tiendas", "Base Provincial / BIND", 1),
    ("Banco de Santa Fe", "Supermercados Adheridos", "Supermercados", 25, 15000, "Por mes", "Miércoles", "QR MODO / Débito Santa Fe", "Excluye carnes, leches infantiles y electro", "Base Provincial / BIND", 1),
    ("Banco de Entre Ríos", "Supermercados Adheridos", "Supermercados", 25, 15000, "Por mes", "Miércoles", "QR MODO / Débito Entre Ríos", "Excluye carnes, leches infantiles y electro", "Base Provincial / BIND", 1),
    ("Banco de La Pampa", "Supermercados y Comercios", "Supermercados", 25, 15000, "Por mes", "Miércoles", "QR MODO / Tarjeta Pampa", "Verificar comercios adheridos y topes vigentes", "Base Provincial / BIND", 1),
    ("Banco del Chubut", "Supermercados Adheridos", "Supermercados", 20, 12000, "Por mes", "Miércoles", "QR MODO / Débito Chubut", "Excluye carnes, leches infantiles y electro", "Base Provincial / BIND", 1),
    ("Banco de Corrientes", "Supermercados y Comercios", "Supermercados", 25, 15000, "Por mes", "Miércoles", "QR MODO / Tarjeta Corrientes", "Verificar comercios adheridos y topes vigentes", "Base Provincial / BIND", 1),
    ("Banco de Santa Cruz", "Supermercados Adheridos", "Supermercados", 20, 12000, "Por mes", "Miércoles", "QR MODO / Débito Santa Cruz", "Verificar comercios adheridos y topes vigentes", "Base Provincial / BIND", 1),
    ("Banco del Neuquén", "Supermercados y Comercios", "Supermercados", 25, 15000, "Por mes", "Miércoles", "QR MODO / Tarjeta BPN", "Verificar comercios adheridos y topes vigentes", "Base Provincial / BIND", 1),
    ("Banco de San Juan", "Supermercados Adheridos", "Supermercados", 20, 12000, "Por mes", "Miércoles", "QR MODO / Débito San Juan", "Verificar comercios adheridos y topes vigentes", "Base Provincial / BIND", 1),
    ("Banco de Santiago del Estero", "Supermercados Adheridos", "Supermercados", 25, 15000, "Por mes", "Miércoles", "QR MODO / Tarjeta BSE", "Verificar comercios adheridos y topes vigentes", "Base Provincial / BIND", 1),
]

insertadas = 0
for p in promos_nuevas:
    existe = cur.execute(
        "SELECT id FROM promociones WHERE entidad = ? AND comercio = ? AND rubro = ?",
        (p[0], p[1], p[2]),
    ).fetchone()
    if not existe:
        cur.execute(
            """
            INSERT INTO promociones (
                entidad, comercio, rubro, porcentaje, tope_reintegro, frecuencia_tope,
                dias_semana, medio_pago, exclusiones_criticas, fuente, activa
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            p,
        )
        insertadas += 1

conn.commit()
print(f"Promos nuevas insertadas: {insertadas}")
conn.close()
