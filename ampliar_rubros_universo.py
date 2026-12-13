import sqlite3
from datetime import datetime

DB_PATH = "promos_bancarias.db"
conn = sqlite3.connect(DB_PATH)
c = conn.cursor()

ahora = datetime.now().strftime("%Y-%m-%d %H:%M")

# Limpiamos cargas previas de este módulo por si se re-ejecuta
c.execute("DELETE FROM promociones WHERE fuente = 'Universo Ampliado'")

nuevas_promos = [
    # --- ELECTRO Y TECNOLOGÍA ---
    ("Banco Macro", "Banco", "Selecta / Selecta Black", "Electro y Tecnología", "Frávega / Cetrogar / Megatone / Tienda Macro", "Jueves, Viernes, Sábado", 20, 40000, "Por mes", "Crédito Macro + MODO", 12, "20% reintegro + hasta 12 cuotas sin interés en productos seleccionados", "Universo Ampliado", "Descuento Directo"),
    ("Banco Macro", "Banco", "Cartera General", "Electro y Tecnología", "Frávega / On City / Naldo / Casa del Audio", "Viernes, Sábado", 15, 25000, "Por mes", "Crédito Visa / Mastercard Macro", 9, "Hasta 9 cuotas sin interés + reintegro pagando con MODO", "Universo Ampliado", "Descuento Directo"),
    ("Banco Galicia", "Banco", "Éminent", "Electro y Tecnología", "Frávega / Cetrogar / Samsung / Motorola", "Jueves, Viernes", 25, 45000, "Por mes", "Crédito Éminent + MODO", 12, "25% ahorro con tope ampliado + 12 cuotas sin interés", "Universo Ampliado", "Descuento Directo"),
    ("Banco Santander", "Banco", "Select / Cartera General", "Electro y Tecnología", "Frávega / Start_ / Musimundo", "Miércoles, Jueves", 20, 30000, "Por mes", "Crédito Santander + MODO", 12, "12 cuotas sin interés en electro y tecnología seleccionada", "Universo Ampliado", "Descuento Directo"),
    ("BBVA", "Banco", "Premium / Cartera General", "Electro y Tecnología", "Frávega / Cetrogar / On City", "Viernes, Sábado", 20, 35000, "Por mes", "Crédito BBVA + MODO", 12, "Reintegro en resumen + financiación sin interés", "Universo Ampliado", "Descuento Directo"),
    ("Banco Nación", "Banco", "Cartera General", "Electro y Tecnología", "Tienda BNA+ / Cetrogar / Naldo / Frávega", "Lunes, Martes, Miércoles, Jueves, Viernes", 15, 30000, "Por mes", "MODO BNA+ Crédito", 18, "Hasta 18 cuotas sin interés en Tienda BNA+ y comercios adheridos", "Universo Ampliado", "Descuento Directo"),
    ("Banco Provincia", "Banco", "Cartera General", "Electro y Tecnología", "Provincia Compras / Frávega / Cetrogar", "Jueves, Viernes, Sábado", 15, 25000, "Por mes", "Crédito Banco Provincia", 12, "Hasta 12 cuotas sin interés en electrodomésticos y tecnología", "Universo Ampliado", "Descuento Directo"),
    ("ICBC", "Banco", "Exclusive Banking / General", "Electro y Tecnología", "ICBC Mall / Frávega / Samsung", "Viernes", 25, 35000, "Por mes", "Crédito ICBC + MODO", 12, "25% ahorro y 12 cuotas sin interés en tiendas adheridas", "Universo Ampliado", "Descuento Directo"),
    ("Naranja X", "Fintech", "Cartera General", "Electro y Tecnología", "Frávega / Cetrogar / On City / Naldo", "Lunes, Martes, Miércoles, Jueves, Viernes, Sábado", 15, 20000, "Por mes", "Tarjeta Naranja X Crédito", 12, "Plan Z y hasta 12 cuotas sin interés en cadenas de electro", "Universo Ampliado", "Descuento Directo"),
    ("Mercado Pago", "Fintech", "Billetera Virtual", "Electro y Tecnología", "Mercado Libre (Electro y Celulares seleccionados)", "Lunes, Martes, Miércoles, Jueves, Viernes, Sábado, Domingo", 15, 25000, "Por mes", "Cuotas sin tarjeta / Dinero en cuenta", 9, "Cuotas sin interés y cupones bancarios acumulables en ML", "Universo Ampliado", "Descuento Directo"),

    # --- HOGAR, CONSTRUCCIÓN Y DECO ---
    ("Banco Macro", "Banco", "Selecta / Cartera General", "Hogar y Construcción", "Easy / Sodimac / Blaisten / Pinturerías Prestigio", "Miércoles, Jueves", 25, 35000, "Por mes", "Crédito Macro + MODO", 6, "25% ahorro + 6 cuotas sin interés en materiales, pintura y deco", "Universo Ampliado", "Descuento Directo"),
    ("Banco Galicia", "Banco", "Cartera General / Éminent", "Hogar y Construcción", "Easy / Sodimac / Arredo / Simmons", "Martes, Miércoles", 25, 30000, "Por mes", "Crédito Galicia + MODO", 6, "Válido en tiendas físicas y online con MODO", "Universo Ampliado", "Descuento Directo"),
    ("Banco Santander", "Banco", "Cartera General / Select", "Hogar y Construcción", "Easy / Sodimac / Rex Pinturerías", "Jueves", 25, 30000, "Por mes", "Crédito Santander + MODO", 6, "25% reintegro + 6 cuotas sin interés", "Universo Ampliado", "Descuento Directo"),
    ("BBVA", "Banco", "Cartera General / Premium", "Hogar y Construcción", "Easy / Sodimac / Pinturerías del Centro", "Miércoles", 25, 30000, "Por mes", "Crédito BBVA + MODO", 6, "Ahorro en hogar, jardín y remodelación", "Universo Ampliado", "Descuento Directo"),
    ("Banco Ciudad", "Banco", "Cartera General", "Hogar y Construcción", "Easy / Sodimac / Blaisten", "Jueves, Viernes", 20, 25000, "Por mes", "Crédito Ciudad + MODO", 6, "20% reintegro pagando con QR MODO", "Universo Ampliado", "Descuento Directo"),
    ("MODO", "Fintech", "Billetera Virtual", "Hogar y Construcción", "Easy / Sodimac / Morph / Arredo", "Viernes, Sábado", 20, 20000, "Por semana", "QR MODO desde app bancaria", 6, "Acumulable con promociones bancarias vigentes", "Universo Ampliado", "Descuento Directo"),

    # --- DEPORTES Y CALZADO ---
    ("Banco Macro", "Banco", "Selecta / Selecta Black", "Deportes y Calzado", "Dexter / Stock Center / Moov / Sporting / Adidas / Nike", "Viernes, Sábado", 30, 35000, "Por mes", "Crédito Macro + MODO", 6, "30% ahorro + 6 cuotas sin interés en indumentaria y calzado deportivo", "Universo Ampliado", "Descuento Directo"),
    ("Banco Macro", "Banco", "Cartera General", "Deportes y Calzado", "Dexter / Stock Center / Open Sports / Solo Deportes", "Viernes, Sábado", 20, 22000, "Por mes", "Crédito / Débito Macro + MODO", 6, "20% reintegro + 6 cuotas sin interés", "Universo Ampliado", "Descuento Directo"),
    ("Banco Galicia", "Banco", "Éminent", "Deportes y Calzado", "Dexter / Stock Center / Moov / Puma / Topper", "Jueves, Viernes", 30, 35000, "Por mes", "Crédito Éminent + MODO", 6, "30% ahorro sin tope en marcas seleccionadas o tope $35.000", "Universo Ampliado", "Descuento Directo"),
    ("Banco Santander", "Banco", "Select / Cartera General", "Deportes y Calzado", "Dexter / Stock Center / Grid / Sporting", "Miércoles, Viernes", 25, 28000, "Por mes", "Crédito Santander + MODO", 6, "25% ahorro + 6 cuotas sin interés", "Universo Ampliado", "Descuento Directo"),
    ("BBVA", "Banco", "Premium / Cartera General", "Deportes y Calzado", "Dexter / Stock Center / Moov / Open Sports", "Viernes, Sábado", 25, 25000, "Por mes", "Crédito BBVA + MODO", 6, "25% reintegro en locales adheridos y web", "Universo Ampliado", "Descuento Directo"),
    ("Banco Nación", "Banco", "Cartera General", "Deportes y Calzado", "Dexter / Stock Center / Solo Deportes / Sporting", "Miércoles, Jueves", 25, 25000, "Por mes", "MODO BNA+ Crédito", 6, "25% descuento + 6 cuotas sin interés en todo el país", "Universo Ampliado", "Descuento Directo"),
    ("Banco Provincia", "Banco", "Cartera General", "Deportes y Calzado", "Dexter / Stock Center / Open Sports / Casa de Deportes", "Viernes, Sábado", 25, 20000, "Por mes", "Crédito Banco Provincia", 4, "25% ahorro + 4 cuotas sin interés", "Universo Ampliado", "Descuento Directo"),
    ("Ualá", "Fintech", "Cartera General", "Deportes y Calzado", "Dexter / Stock Center / Moov / Solo Deportes", "Jueves, Viernes", 20, 15000, "Por mes", "Tarjeta Ualá Crédito / Prepaga", 3, "20% reintegro en tiendas deportivas adheridas", "Universo Ampliado", "Descuento Directo"),

    # --- INDUMENTARIA, MODA Y SHOPPINGS ---
    ("Banco Macro", "Banco", "Selecta / Selecta Black", "Indumentaria y Shoppings", "Alto Palermo / Abasto / DOT / Unicenter / Zara / Cheeky / Bowen / Prüne", "Miércoles, Jueves", 30, 40000, "Por mes", "Crédito Macro + MODO", 6, "Especial Shoppings y Moda: 30% ahorro + 6 cuotas sin interés", "Universo Ampliado", "Descuento Directo"),
    ("Banco Galicia", "Banco", "Éminent / Cartera General", "Indumentaria y Shoppings", "Alto Palermo / Abasto / Alcorta / Unicenter / Mimo & Co / Bensimon", "Miércoles", 30, 35000, "Por mes", "Crédito Galicia + MODO", 6, "Miércoles de Moda y Shoppings adheridos", "Universo Ampliado", "Descuento Directo"),
    ("Banco Santander", "Banco", "Select / Cartera General", "Indumentaria y Shoppings", "Unicenter / Palmas del Pilar / Alto Rosario / Cheeky / Portsaid", "Miércoles", 30, 35000, "Por mes", "Crédito Santander + MODO", 6, "Super Miércoles Mujer / Moda en shoppings y marcas", "Universo Ampliado", "Descuento Directo"),
    ("BBVA", "Banco", "Premium / Cartera General", "Indumentaria y Shoppings", "DOT / Alto Palermo / Key Biscayne / Grisino / Lazaro", "Viernes, Sábado", 25, 30000, "Por mes", "Crédito BBVA + MODO", 6, "25% reintegro + 6 cuotas sin interés en marcas de moda", "Universo Ampliado", "Descuento Directo"),
    ("ICBC", "Banco", "Exclusive Banking / General", "Indumentaria y Shoppings", "Unicenter / Alto Palermo / Patio Bullrich / Marcas de Moda", "Viernes, Sábado", 30, 35000, "Por mes", "Crédito ICBC + MODO", 6, "30% ahorro en locales adheridos de shoppings", "Universo Ampliado", "Descuento Directo"),
    ("Banco Ciudad", "Banco", "Cartera General", "Indumentaria y Shoppings", "Abasto / Alto Palermo / Galerías Pacífico / Locales CABA", "Jueves, Viernes", 25, 20000, "Por mes", "Crédito Ciudad + MODO", 6, "25% ahorro en indumentaria y accesorios", "Universo Ampliado", "Descuento Directo"),
    ("MODO", "Fintech", "Billetera Virtual", "Indumentaria y Shoppings", "Shoppings IRSA y Cencosud (Locales adheridos)", "Viernes, Sábado, Domingo", 20, 18000, "Por semana", "QR MODO desde app bancaria", 0, "Reintegro instantáneo acumulable con promos bancarias", "Universo Ampliado", "Descuento Directo"),

    # --- ENTRETENIMIENTO, CINES Y LIBRERÍAS ---
    ("Banco Macro", "Banco", "Cartera General / Selecta", "Cines, Librerías y Ocio", "Hoyts / Cinemark / Cinépolis / Yenny / El Ateneo", "Lunes, Martes, Miércoles, Jueves, Viernes, Sábado, Domingo", 50, 15000, "Por mes", "Crédito / Débito Macro + MODO", 3, "2x1 en entradas de cine todos los días + 25% en librerías Yenny/El Ateneo", "Universo Ampliado", "Descuento Directo"),
    ("Banco Galicia", "Banco", "Cartera General / Éminent", "Cines, Librerías y Ocio", "Hoyts / Cinemark / Showcase / Cúspide Libros", "Lunes, Martes, Miércoles, Jueves, Viernes, Sábado, Domingo", 50, 15000, "Por mes", "Crédito / Débito Galicia", 3, "2x1 en cines todos los días + 25% en librerías y jugueterías", "Universo Ampliado", "Descuento Directo"),
    ("Banco Santander", "Banco", "Cartera General / Select", "Cines, Librerías y Ocio", "Cinépolis / Hoyts / Yenny / El Ateneo / El Mundo del Juguete", "Jueves, Viernes, Sábado, Domingo", 50, 14000, "Por mes", "Crédito Santander + SuperClub+", 3, "2x1 en entradas de cine + ahorro en libros y juguetes", "Universo Ampliado", "Descuento Directo"),
    ("BBVA", "Banco", "Cartera General / Premium", "Cines, Librerías y Ocio", "Showcase / Hoyts / Cúspide / Giro Didáctico", "Lunes, Martes, Miércoles, Jueves, Viernes", 50, 14000, "Por mes", "Crédito BBVA", 3, "2x1 en cines + 20% y 3 cuotas sin interés en librerías", "Universo Ampliado", "Descuento Directo"),
    ("Personal Pay", "Fintech", "Nivel 3 / Nivel 4", "Cines, Librerías y Ocio", "Hoyts / Cinemark / Showcase / Librerías adheridas", "Lunes, Martes, Miércoles, Jueves", 50, 12000, "Por mes", "Tarjeta Prepaga Personal Pay", 0, "2x1 en entradas de cine y reintegro en entretenimiento", "Universo Ampliado", "Niveles Personal Pay"),
]

c.executemany("""
    INSERT INTO promociones
    (entidad, tipo_entidad, segmento, rubro, comercio, dias_semana, porcentaje, tope_reintegro, frecuencia_tope, medio_pago, cuotas_sin_interes, vigencia_detalle, fuente, programa_loyalty, activa, ultima_actualizacion)
    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
""", [p + (ahora,) for p in nuevas_promos])

conn.commit()
total = c.execute("SELECT COUNT(*) FROM promociones WHERE activa = 1").fetchone()[0]
conn.close()
print(f"✅ Se incorporaron {len(nuevas_promos)} promociones de Electro, Hogar, Deportes, Indumentaria y Ocio. Total activas: {total}")
