import sqlite3

DB_PATH = "promos_bancarias.db"
conn = sqlite3.connect(DB_PATH)
c = conn.cursor()

# Limpiamos si ya existía una corrida previa de estos segmentos para no duplicar
c.execute("DELETE FROM promociones WHERE segmento IN ('Jubilados y Pensionados', 'Discapacidad / CUD')")

promos_inclusion = [
    # BANCO NACIÓN (BNA+ Jubilados y Pensionados)
    ("Banco Nación", "Banco", "Jubilados y Pensionados", "Supermercados", "Carrefour / Coto / Changomâs / Disco / Jumbo", "Lunes", 30, 15000, "Por semana", "QR MODO BNA+ (Cobrando haberes en BNA)", 0, "Exclusivo jubilados y pensionados que cobran en BNA", "Inclusión Social"),
    ("Banco Nación", "Banco", "Jubilados y Pensionados", "Farmacias y Perfumerías", "Farmacias adheridas en todo el país", "Lunes, Martes", 30, 10000, "Por mes", "QR MODO BNA+ / Débito", 3, "Descuento especial en medicamentos y perfumería", "Inclusión Social"),
    ("Banco Nación", "Banco", "Discapacidad / CUD", "Farmacias y Perfumerías", "Farmacias y Ortopedias adheridas", "Lunes, Martes, Miércoles, Jueves, Viernes", 30, 12000, "Por mes", "QR MODO BNA+ / Tarjeta Débito", 3, "Beneficio inclusión financiera titulares CUD / Pensiones no contributivas", "Inclusión Social"),

    # BANCO PROVINCIA & CUENTA DNI (+60 años y Pensionados)
    ("Cuenta DNI", "Fintech", "Jubilados y Pensionados", "Comercios de Barrio", "Almacenes, Dietéticas, Panaderías y Verdulerías (Mayores 60 años)", "Lunes, Martes, Miércoles, Jueves, Viernes", 30, 7000, "Por mes", "QR Cuenta DNI", 0, "Exclusivo personas mayores de 60 años con Cuenta DNI", "Inclusión Social"),
    ("Banco Provincia", "Banco", "Jubilados y Pensionados", "Supermercados", "Coto / Carrefour / Toledo / Cooperativa Obrera", "Martes", 25, 12000, "Por mes", "Tarjeta Débito Banco Provincia", 0, "Exclusivo jubilados y pensionados IPS / ANSES cobrando en BAPRO", "Inclusión Social"),
    ("Banco Provincia", "Banco", "Discapacidad / CUD", "Farmacias y Perfumerías", "Farmacias adheridas PBA y CABA", "Miércoles, Jueves", 30, 10000, "Por mes", "Débito Banco Provincia / Cuenta DNI", 0, "Pensiones no contributivas y titulares CUD", "Inclusión Social"),

    # BANCO MACRO (Jubilados y Pensionados)
    ("Banco Macro", "Banco", "Jubilados y Pensionados", "Supermercados", "Carrefour / Coto / Jumbo / Disco / Changomâs", "Martes", 30, 15000, "Por mes", "Tarjeta Débito Macro / QR MODO", 0, "Exclusivo jubilados y pensionados con haberes en Macro", "Inclusión Social"),
    ("Banco Macro", "Banco", "Jubilados y Pensionados", "Farmacias y Perfumerías", "Farmacity / Simplicity / Farmacias adheridas", "Martes, Jueves", 30, 10000, "Por mes", "Tarjeta Débito Macro / QR MODO", 3, "Reintegro en farmacias para beneficiarios ANSES Macro", "Inclusión Social"),

    # BANCO GALICIA (Jubilados y Pensionados)
    ("Banco Galicia", "Banco", "Jubilados y Pensionados", "Supermercados", "Coto / Carrefour / Changomâs / Día", "Martes", 25, 14000, "Por mes", "Tarjeta Débito Galicia / QR MODO", 0, "Exclusivo jubilados y pensionados que cobran en Galicia", "Inclusión Social"),
    ("Banco Galicia", "Banco", "Jubilados y Pensionados", "Farmacias y Perfumerías", "Farmacity / Openfarma / Farmaplus", "Martes, Viernes", 25, 10000, "Por mes", "Tarjeta Débito Galicia / QR MODO", 0, "Ahorro en farmacias para jubilados Galicia", "Inclusión Social"),

    # BANCO CIUDAD (Jubilados y Pensionados)
    ("Banco Ciudad", "Banco", "Jubilados y Pensionados", "Supermercados", "Coto / Jumbo / Disco / Vea / Carrefour", "Lunes", 30, 15000, "Por mes", "Tarjeta Débito Ciudad / Buepp", 0, "Acumulable con promo lunes general para jubilados Ciudad", "Inclusión Social"),
    ("Banco Ciudad", "Banco", "Jubilados y Pensionados", "Farmacias y Perfumerías", "Farmacias adheridas CABA y GBA", "Lunes, Miércoles", 30, 10000, "Por mes", "Tarjeta Débito Ciudad / QR MODO", 0, "Beneficio especial adultos mayores y pensionados", "Inclusión Social"),
    ("Banco Ciudad", "Banco", "Discapacidad / CUD", "Supermercados", "Coto / Carrefour / Día", "Lunes, Jueves", 30, 15000, "Por mes", "Tarjeta Débito Ciudad / Buepp", 0, "Beneficio inclusión para titulares de pensiones y CUD", "Inclusión Social"),

    # BANCO SUPERVIELLE (Líder en pago de haberes ANSES)
    ("Banco Supervielle", "Banco", "Jubilados y Pensionados", "Supermercados", "Jumbo / Disco / Vea / Carrefour / Coto", "Martes", 30, 15000, "Por mes", "QR MODO Supervielle / Débito", 0, "Exclusivo jubilados y pensionados Supervielle", "Inclusión Social"),
    ("Banco Supervielle", "Banco", "Jubilados y Pensionados", "Farmacias y Perfumerías", "Farmacias adheridas en todo el país", "Martes, Jueves", 50, 12000, "Por mes", "QR MODO Supervielle / Débito", 0, "50% de ahorro en farmacias para jubilados Supervielle", "Inclusión Social"),

    # BANCO PATAGONIA & BANCO COMAFI
    ("Banco Patagonia", "Banco", "Jubilados y Pensionados", "Supermercados", "Carrefour / Jumbo / Disco / Coto", "Jueves", 25, 12000, "Por mes", "Tarjeta Débito Patagonia / QR MODO", 0, "Exclusivo jubilados y pensionados Patagonia", "Inclusión Social"),
    ("Banco Patagonia", "Banco", "Jubilados y Pensionados", "Farmacias y Perfumerías", "Farmacias adheridas", "Martes", 30, 8000, "Por mes", "Tarjeta Débito Patagonia", 0, "Descuento en farmacias para haberes ANSES", "Inclusión Social"),
    ("Banco Comafi", "Banco", "Jubilados y Pensionados", "Supermercados", "Coto / Carrefour / Changomâs", "Lunes", 25, 12000, "Por mes", "Tarjeta Débito Comafi / QR MODO", 0, "Exclusivo jubilados y pensionados Comafi", "Inclusión Social"),
]

c.executemany("""
    INSERT INTO promociones
    (entidad, tipo_entidad, segmento, rubro, comercio, dias_semana, porcentaje, tope_reintegro, frecuencia_tope, medio_pago, cuotas_sin_interes, vigencia_detalle, fuente)
    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
""", promos_inclusion)

conn.commit()
conn.close()
print(f"✅ Se cargaron {len(promos_inclusion)} beneficios exclusivos para Jubilados, Pensionados y Discapacidad / CUD.")
