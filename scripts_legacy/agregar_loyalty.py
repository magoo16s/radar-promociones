import sqlite3

DB_PATH = "promos_bancarias.db"
conn = sqlite3.connect(DB_PATH)
c = conn.cursor()

cols = [r[1] for r in c.execute("PRAGMA table_info(promociones)").fetchall()]
if "programa_loyalty" not in cols:
    c.execute("ALTER TABLE promociones ADD COLUMN programa_loyalty TEXT DEFAULT 'Descuento Directo'")

c.execute("DELETE FROM promociones WHERE programa_loyalty != 'Descuento Directo'")

promos_loyalty = [
    # BANCO MACRO - MACRO PREMIA / LOYALTY
    ("Banco Macro", "Banco", "Selecta / Loyalty Nivel Alto", "Supermercados", "Carrefour / Coto / Jumbo (Canje Macro Premia)", "Miércoles, Viernes", 35, 25000, "Por mes", "Canje Puntos Macro Premia + MODO", 0, "Acumulable con promo miércoles. Requiere saldos vista / inversiones o consumos Selecta", "Base Loyalty", "Macro Premia / Loyalty"),
    ("Banco Macro", "Banco", "Cartera General / Loyalty", "Combustibles", "YPF / Axion (Voucher combustible Macro Premia)", "Lunes, Miércoles", 25, 12000, "Por mes", "Canje Puntos Macro Premia", 0, "Canje con 25% menos de puntos según nivel de fidelidad", "Base Loyalty", "Macro Premia / Loyalty"),
    ("Banco Macro", "Banco", "Selecta Black / Loyalty VIP", "Gastronomía", "Restaurantes y Delivery (Multiplicador 3x Puntos)", "Viernes, Sábado, Domingo", 30, 30000, "Por mes", "Crédito Black / MODO + Puntos", 0, "30% ahorro en canje de puntos + suma 3x puntos por inversiones/saldos", "Base Loyalty", "Macro Premia / Loyalty"),

    # BANCO GALICIA - QUIERO!
    ("Banco Galicia", "Banco", "Éminent / Quiero! Top", "Supermercados", "Coto / Carrefour / Jumbo (Canje Quiero!)", "Jueves", 35, 28000, "Por mes", "Canje Puntos Quiero! + MODO", 0, "35% ahorro en canje de vouchers acumulable con jueves Éminent", "Base Loyalty", "Quiero! Galicia"),
    ("Banco Galicia", "Banco", "Cartera General / Quiero!", "Combustibles", "Shell / YPF (Ahorro con puntos Quiero!)", "Lunes, Viernes", 25, 10000, "Por mes", "Canje Puntos Quiero!", 0, "Requiere acreditación de haberes o saldo promedio en cuenta", "Base Loyalty", "Quiero! Galicia"),

    # BANCO SANTANDER - SUPERCLUB+
    ("Banco Santander", "Banco", "Select / SuperClub+ Nivel 3", "Supermercados", "Carrefour / Jumbo / Disco (SuperClub+)", "Viernes", 35, 25000, "Por mes", "Canje Puntos SuperClub+ / MODO", 0, "Nivel 3 por inversiones, seguros o consumos mensuales", "Base Loyalty", "SuperClub+ Santander"),
    ("Banco Santander", "Banco", "Cartera General / SuperClub+", "Farmacias y Perfumerías", "Farmacity / Simplicity (Voucher SuperClub+)", "Martes, Jueves", 30, 10000, "Por mes", "Canje Puntos SuperClub+", 0, "Disponible desde Nivel 1 sumando consumos con débito/crédito", "Base Loyalty", "SuperClub+ Santander"),

    # BBVA - PUNTOS BBVA
    ("BBVA", "Banco", "Premium / Puntos BBVA", "Supermercados", "Coto / Carrefour (Consumos con Puntos BBVA)", "Sábado", 30, 22000, "Por mes", "Canje Puntos BBVA en resumen", 0, "Reintegro directo en resumen canjeando puntos acumulados", "Base Loyalty", "Puntos BBVA"),

    # BANCO NACIÓN - CLUB NACIÓN / BNA+
    ("Banco Nación", "Banco", "Cartera General / Club Nación", "Gastronomía", "Cafeterías y Restaurantes adheridos", "Lunes, Martes, Miércoles, Jueves", 25, 10000, "Por semana", "QR MODO BNA+ / Credencial Club Nación", 0, "Descuento extra para usuarios activos de BNA+ e inversiones", "Base Loyalty", "Club Nación"),

    # FINTECH CON NIVELES POR SALDO / INVERSIÓN (Personal Pay, Ualá+, Mercado Pago)
    ("Personal Pay", "Fintech", "Nivel 4 (Saldos / Inversiones Top)", "Supermercados", "Changomâs / Día / Makro / Carrefour", "Miércoles, Jueves", 30, 15000, "Por semana", "Tarjeta Prepaga / QR Personal Pay", 0, "Nivel 4 desbloqueado por consumos o saldo invertido en FCI", "Base Loyalty", "Niveles Personal Pay"),
    ("Personal Pay", "Fintech", "Nivel 4 (Saldos / Inversiones Top)", "Combustibles", "Shell / YPF / Axion", "Lunes, Domingo", 25, 10000, "Por semana", "Tarjeta Prepaga Personal Pay", 0, "Tope ampliado para Nivel 3 y Nivel 4", "Base Loyalty", "Niveles Personal Pay"),
    ("Ualá", "Fintech", "Ualá+ Nivel Alto", "Farmacias y Perfumerías", "Farmacity / Farmaplus (Canje Ualá+)", "Martes, Viernes", 25, 10000, "Por mes", "Canje Puntos Ualá+ / Tarjeta Ualá", 0, "Puntos sumados por inversiones en FCI, dólar MEP y consumos", "Base Loyalty", "Ualá+"),
]

c.executemany("""
    INSERT INTO promociones
    (entidad, tipo_entidad, segmento, rubro, comercio, dias_semana, porcentaje, tope_reintegro, frecuencia_tope, medio_pago, cuotas_sin_interes, vigencia_detalle, fuente, programa_loyalty)
    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
""", promos_loyalty)

conn.commit()
conn.close()
print(f"✅ Se agregaron {len(promos_loyalty)} beneficios de programas Loyalty y niveles de fidelidad.")
