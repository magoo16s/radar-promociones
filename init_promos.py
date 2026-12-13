import sqlite3

DB_PATH = "promos_bancarias.db"
conn = sqlite3.connect(DB_PATH)
c = conn.cursor()

c.execute("DROP TABLE IF EXISTS promociones")
c.execute("""
    CREATE TABLE promociones (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        entidad TEXT NOT NULL,
        tipo_entidad TEXT NOT NULL,
        segmento TEXT NOT NULL,
        rubro TEXT NOT NULL,
        comercio TEXT NOT NULL,
        dias_semana TEXT NOT NULL,
        porcentaje INTEGER NOT NULL,
        tope_reintegro INTEGER NOT NULL,
        frecuencia_tope TEXT NOT NULL,
        medio_pago TEXT NOT NULL,
        cuotas_sin_interes INTEGER DEFAULT 0,
        vigencia_detalle TEXT NOT NULL,
        fuente TEXT DEFAULT 'Base Inicial',
        activa INTEGER DEFAULT 1
    )
""")

promos_completas = [
    # BANCO MACRO
    ("Banco Macro", "Banco", "Cartera General", "Supermercados", "Carrefour / Coto / Jumbo / Disco", "Miércoles", 20, 12000, "Por mes", "QR MODO / Crédito Visa", 0, "Miércoles en supermercados adheridos", "Base Inicial"),
    ("Banco Macro", "Banco", "Selecta", "Supermercados", "Carrefour / Coto / Jumbo / Disco", "Miércoles", 30, 20000, "Por mes", "QR MODO / Crédito Visa Signature", 0, "Miércoles exclusivo Selecta", "Base Inicial"),
    ("Banco Macro", "Banco", "Selecta Black", "Supermercados", "Jumbo / Disco / Vea / Coto", "Miércoles, Viernes", 30, 30000, "Por mes", "QR MODO / Macro Premia Black", 3, "Miércoles y viernes Selecta Black", "Base Inicial"),
    ("Banco Macro", "Banco", "Cartera General", "Combustibles", "YPF / Axion / Shell", "Miércoles", 15, 8000, "Por mes", "QR MODO con Crédito", 0, "Miércoles desde App Macro / MODO", "Base Inicial"),
    ("Banco Macro", "Banco", "Selecta", "Combustibles", "YPF / Axion / Shell", "Miércoles", 25, 15000, "Por mes", "QR MODO con Visa Signature", 0, "Miércoles con MODO", "Base Inicial"),
    ("Banco Macro", "Banco", "Selecta Black", "Combustibles", "YPF / Shell / Axion", "Miércoles, Domingo", 30, 20000, "Por mes", "QR MODO / Contactless NFC", 0, "Miércoles y domingos Selecta Black", "Base Inicial"),
    ("Banco Macro", "Banco", "Selecta Black", "Gastronomía", "Restaurantes y Cafeterías adheridas", "Viernes, Sábado, Domingo", 30, 25000, "Por semana", "Tarjeta Crédito Black / MODO", 0, "Fines de semana en gastronomía", "Base Inicial"),

    # BANCO GALICIA
    ("Banco Galicia", "Banco", "Cartera General", "Supermercados", "Coto / Carrefour / Changomâs", "Jueves", 20, 12000, "Por mes", "QR MODO desde App Galicia", 0, "Jueves en supermercados", "Base Inicial"),
    ("Banco Galicia", "Banco", "Éminent", "Supermercados", "Jumbo / Disco / Coto / Carrefour", "Jueves", 30, 25000, "Por mes", "QR MODO Éminent", 3, "Jueves exclusivo clientes Éminent", "Base Inicial"),
    ("Banco Galicia", "Banco", "Cartera General", "Combustibles", "Shell / YPF / Axion", "Lunes", 15, 7500, "Por mes", "QR MODO", 0, "Lunes cargando combustible", "Base Inicial"),
    ("Banco Galicia", "Banco", "Éminent", "Combustibles", "Shell / Axion / Puma", "Lunes, Domingo", 25, 18000, "Por mes", "QR MODO Éminent", 0, "Lunes y domingos exclusivo Éminent", "Base Inicial"),
    ("Banco Galicia", "Banco", "Éminent", "Gastronomía", "Restaurantes seleccionados y Delivery", "Viernes, Sábado, Domingo", 30, 22000, "Por semana", "Crédito Black / MODO", 0, "Fines de semana Éminent", "Base Inicial"),

    # BANCO CIUDAD
    ("Banco Ciudad", "Banco", "Cartera General", "Supermercados", "Coto / Jumbo / Disco / Vea / Carrefour", "Lunes", 25, 15000, "Por mes", "QR MODO / App Buepp", 0, "Lunes en supermercados CABA y GBA", "Base Inicial"),
    ("Banco Ciudad", "Banco", "Plan Sueldo / Black", "Supermercados", "Jumbo / Disco / Coto / Carrefour", "Lunes, Jueves", 30, 25000, "Por mes", "QR MODO / Crédito Black", 3, "Lunes y jueves Plan Sueldo y Black", "Base Inicial"),
    ("Banco Ciudad", "Banco", "Cartera General", "Combustibles", "YPF / Shell / Axion", "Domingo", 20, 10000, "Por mes", "QR MODO / Buepp", 0, "Domingos en estaciones adheridas", "Base Inicial"),
    ("Banco Ciudad", "Banco", "Cartera General", "Comercios de Barrio", "Ferias de la Ciudad y Comercios adheridos", "Sábado, Domingo", 30, 12000, "Por semana", "Buepp / QR MODO", 0, "Fines de semana en ferias porteñas", "Base Inicial"),

    # BANCO SANTANDER
    ("Banco Santander", "Banco", "Cartera General", "Supermercados", "Carrefour / Coto / Día", "Viernes", 20, 12000, "Por mes", "QR MODO / Crédito Visa", 0, "Viernes en supermercados", "Base Inicial"),
    ("Banco Santander", "Banco", "Select / Black", "Supermercados", "Jumbo / Disco / Carrefour / Coto", "Viernes", 30, 25000, "Por mes", "Crédito Black / QR MODO", 0, "Viernes exclusivo Santander Select", "Base Inicial"),
    ("Banco Santander", "Banco", "Select / Black", "Combustibles", "Shell (App Shell Box + MODO)", "Jueves, Domingo", 25, 15000, "Por mes", "MODO / Shell Box", 0, "Jueves y domingos en Shell", "Base Inicial"),

    # BBVA
    ("BBVA", "Banco", "Cartera General", "Supermercados", "Coto / Carrefour / Día", "Sábado", 20, 12000, "Por mes", "QR MODO BBVA", 0, "Sábados en supermercados", "Base Inicial"),
    ("BBVA", "Banco", "Premium / Black", "Supermercados", "Jumbo / Disco / Coto", "Sábado", 30, 24000, "Por mes", "QR MODO / Crédito Black", 0, "Sábados exclusivo BBVA Premium", "Base Inicial"),
    ("BBVA", "Banco", "Premium / Black", "Combustibles", "Axion Energy (App ON)", "Viernes, Sábado, Domingo", 30, 18000, "Por mes", "QR MODO + App ON", 0, "Fines de semana en Axion", "Base Inicial"),

    # ICBC
    ("ICBC", "Banco", "Cartera General", "Supermercados", "Jumbo / Disco / Vea / Coto", "Viernes", 25, 15000, "Por mes", "QR MODO ICBC", 0, "Viernes en supermercados", "Base Inicial"),
    ("ICBC", "Banco", "Exclusive Banking", "Supermercados", "Jumbo / Disco / Vea / Coto", "Viernes", 35, 30000, "Por mes", "QR MODO / Crédito Black", 3, "Viernes exclusivo Exclusive Banking", "Base Inicial"),
    ("ICBC", "Banco", "Exclusive Banking", "Combustibles", "YPF / Shell / Axion", "Martes, Domingo", 25, 16000, "Por mes", "QR MODO ICBC", 0, "Martes y domingos Exclusive", "Base Inicial"),

    # BANCO NACIÓN
    ("Banco Nación", "Banco", "Cartera General", "Supermercados", "Carrefour / Coto / Changomâs / Día", "Miércoles", 30, 15000, "Por semana", "QR MODO BNA+", 0, "Miércoles con BNA+ MODO", "Base Inicial"),
    ("Banco Nación", "Banco", "Cartera General", "Combustibles", "YPF / Shell / Axion / Puma", "Viernes, Sábado, Domingo", 25, 20000, "Por mes", "QR MODO BNA+ Crédito", 0, "Fines de semana en estaciones adheridas", "Base Inicial"),
    ("Banco Nación", "Banco", "Cartera General", "Comercios de Barrio", "Almacenes, Carnicerías y Verdulerías", "Sábado, Domingo", 35, 12000, "Por semana", "QR MODO BNA+", 0, "Fines de semana en comercios de cercanía", "Base Inicial"),

    # BANCO PROVINCIA (Tarjetas)
    ("Banco Provincia", "Banco", "Cartera General", "Supermercados", "Coto / Carrefour / Toledo / Cooperativa Obrera", "Martes, Miércoles", 20, 12000, "Por mes", "Crédito Visa / Mastercard", 4, "Martes y miércoles en supermercados PBA", "Base Inicial"),
    ("Banco Provincia", "Banco", "Black / Signature", "Gastronomía", "Restaurantes adheridos en PBA y CABA", "Viernes, Sábado", 30, 20000, "Por mes", "Crédito Black / Signature", 0, "Viernes y sábados con tarjetas Black", "Base Inicial"),

    # BANCO PATAGONIA / HIPOTECARIO / SUPERVIELLE / CREDICOOP / COMAFI
    ("Banco Patagonia", "Banco", "Patagonia Singular", "Supermercados", "Carrefour / Jumbo / Disco / Coto", "Jueves", 30, 22000, "Por mes", "QR MODO / Crédito Black", 0, "Jueves exclusivo Patagonia Singular", "Base Inicial"),
    ("Banco Patagonia", "Banco", "Cartera General", "Combustibles", "Axion / YPF / Shell", "Jueves", 20, 10000, "Por mes", "QR MODO Patagonia", 0, "Jueves en estaciones adheridas", "Base Inicial"),
    ("Banco Hipotecario", "Banco", "Búho One / Black", "Supermercados", "Jumbo / Disco / Vea / Coto", "Martes", 30, 25000, "Por mes", "QR MODO / Crédito Black", 0, "Martes exclusivo Búho One", "Base Inicial"),
    ("Banco Hipotecario", "Banco", "Cartera General", "Combustibles", "YPF / Shell / Axion", "Martes", 20, 10000, "Por mes", "QR MODO Hipotecario", 0, "Martes en combustibles", "Base Inicial"),
    ("Banco Supervielle", "Banco", "Identité / Black", "Supermercados", "Jumbo / Disco / Vea / Carrefour", "Martes", 30, 25000, "Por mes", "QR MODO Supervielle", 0, "Martes exclusivo Identité", "Base Inicial"),
    ("Banco Credicoop", "Banco", "Cartera General", "Supermercados", "Carrefour / Coto / Día / Cooperativa Obrera", "Viernes", 30, 18000, "Por semana", "QR MODO / Cabal", 0, "Viernes con MODO Credicoop", "Base Inicial"),
    ("Banco Comafi", "Banco", "Comafi Único", "Gastronomía", "Restaurantes y Cafeterías seleccionadas", "Viernes, Sábado, Domingo", 30, 20000, "Por semana", "Crédito Black / MODO", 0, "Fines de semana Comafi Único", "Base Inicial"),

    # BILLETERAS FINTECH (Mercado Pago, MODO, Cuenta DNI, Personal Pay, Naranja X, Ualá, Brubank)
    ("Mercado Pago", "Fintech", "Billetera Virtual", "Supermercados", "Día / Carrefour Express / Changomâs", "Lunes, Domingo", 15, 6000, "Por semana", "Dinero en Cuenta / QR MP", 0, "Lunes y domingos con saldo en cuenta", "Base Inicial"),
    ("Mercado Pago", "Fintech", "Billetera Virtual", "Combustibles", "YPF (App YPF + Mercado Pago)", "Lunes", 15, 5000, "Por semana", "QR Mercado Pago", 0, "Lunes cargando Infinia", "Base Inicial"),
    ("Cuenta DNI", "Fintech", "Billetera Virtual", "Carnicerías y Granjas", "Carnicerías, Granjas y Pescaderías adheridas", "Sábado", 35, 6000, "Por semana", "QR Cuenta DNI", 0, "Sábados en comercios de barrio", "Base Inicial"),
    ("Cuenta DNI", "Fintech", "Billetera Virtual", "Ferias y Mercados", "Ferias Francas y Mercados Bonaerenses", "Lunes, Martes, Miércoles, Jueves, Viernes, Sábado, Domingo", 40, 5000, "Por semana", "QR Cuenta DNI", 0, "Todos los días en ferias adheridas", "Base Inicial"),
    ("MODO", "Fintech", "Billetera Virtual", "Supermercados", "Reintegro extra acumulable en cadenas adheridas", "Viernes, Sábado, Domingo", 10, 8000, "Por mes", "QR MODO (Acumulable con banco)", 0, "Fines de semana pagando con MODO", "Base Inicial"),
    ("Personal Pay", "Fintech", "Nivel 3 / Nivel 4", "Supermercados", "Changomâs / Día / Makro", "Miércoles, Jueves", 25, 10000, "Por semana", "Tarjeta Prepaga / QR Personal Pay", 0, "Miércoles y jueves según nivel", "Base Inicial"),
    ("Personal Pay", "Fintech", "Nivel 3 / Nivel 4", "Combustibles", "Shell / YPF / Axion", "Lunes, Domingo", 20, 6000, "Por semana", "Tarjeta Prepaga Personal Pay", 0, "Lunes y domingos en combustibles", "Base Inicial"),
    ("Naranja X", "Fintech", "Plan Z / Crédito", "Supermercados", "Carrefour / Changomâs / Vea", "Martes", 25, 12000, "Por mes", "Tarjeta Naranja X / QR", 3, "Martes en supermercados", "Base Inicial"),
    ("Ualá", "Fintech", "Ualá+", "Supermercados", "Carrefour / Día / Changomâs", "Jueves", 20, 8000, "Por semana", "Tarjeta Crédito / Prepaga Ualá", 0, "Jueves con Ualá", "Base Inicial"),
    ("Brubank", "Fintech", "BruPlus", "Supermercados", "Carrefour / Coto / Día", "Lunes", 20, 10000, "Por mes", "Débito / Crédito Brubank", 0, "Lunes exclusivo BruPlus", "Base Inicial"),
]

c.executemany("""
    INSERT INTO promociones
    (entidad, tipo_entidad, segmento, rubro, comercio, dias_semana, porcentaje, tope_reintegro, frecuencia_tope, medio_pago, cuotas_sin_interes, vigencia_detalle, fuente)
    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
""", promos_completas)

conn.commit()
conn.close()
print(f"✅ Base actualizada con {len(promos_completas)} promociones de 18 bancos y fintechs.")
