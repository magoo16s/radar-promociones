# 1. Actualizar iconos de rubros en app_promos.py
with open("app_promos.py", "r") as f:
    code = f.read()

old_iconos = '''        iconos_rubro = {
            "Supermercados": "🛒", "Combustibles": "⛽", "Gastronomía": "🍽️",
            "Farmacias y Perfumerías": "💊", "Indumentaria y Shoppings": "👕",
            "Comercios de Barrio": "🏪", "Otros": "✨"
        }'''

new_iconos = '''        iconos_rubro = {
            "Supermercados": "🛒",
            "Combustibles": "⛽",
            "Gastronomía": "🍽️",
            "Farmacias y Perfumerías": "💊",
            "Electro y Tecnología": "📺",
            "Hogar y Construcción": "🏠",
            "Deportes y Calzado": "👟",
            "Indumentaria y Shoppings": "👗",
            "Cines, Librerías y Ocio": "🎬",
            "Comercios de Barrio": "🏪",
            "Otros": "✨"
        }'''

code = code.replace(old_iconos, new_iconos)

old_rubros_ia = '"Supermercados", "Combustibles", "Gastronomía", "Farmacias y Perfumerías", "Indumentaria y Shoppings", "Comercios de Barrio", "Otros"'
new_rubros_ia = '"Supermercados", "Combustibles", "Gastronomía", "Farmacias y Perfumerías", "Electro y Tecnología", "Hogar y Construcción", "Deportes y Calzado", "Indumentaria y Shoppings", "Cines, Librerías y Ocio", "Comercios de Barrio", "Otros"'
code = code.replace(old_rubros_ia, new_rubros_ia)

with open("app_promos.py", "w") as f:
    f.write(code)

# 2. Actualizar rubros en scraper_promos.py para futuras sincronizaciones automáticas
with open("scraper_promos.py", "r") as f:
    sc = f.read()

sc = sc.replace(
    '"Supermercados", "Combustibles", "Gastronomía", "Farmacias y Perfumerías", "Indumentaria y Shoppings", "Comercios de Barrio", "Otros"',
    new_rubros_ia
)

with open("scraper_promos.py", "w") as f:
    f.write(sc)

print("✅ Taxonomía de rubros actualizada en interfaz, extractor IA y scraper.")
