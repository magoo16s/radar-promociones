from pathlib import Path

pwa_path = Path("mobile_pwa/index.html")
assert pwa_path.exists(), "No se encontró mobile_pwa/index.html"

html = pwa_path.read_text(encoding="utf-8")

viejo_bancos = 'const BANCOS = ["Banco Macro", "Banco Galicia", "BBVA", "Banco Santander", "Cuenta DNI", "Banco Provincia", "Banco Nación", "Banco Ciudad", "ICBC", "MODO", "Mercado Pago"];'
nuevo_bancos = '''const BANCOS_PRIORITARIOS = [
      "Banco Macro", "MODO", "Mercado Pago", "Banco Galicia", "BBVA",
      "Banco Santander", "Cuenta DNI", "Banco Provincia", "Banco Nación",
      "Banco Ciudad", "ICBC", "Personal Pay", "Ualá", "Naranja X",
      "Banco Patagonia", "Banco Supervielle", "Banco Comafi",
      "Banco Hipotecario", "Banco Credicoop", "Brubank"
    ];
    let BANCOS = [...BANCOS_PRIORITARIOS];'''

assert viejo_bancos in html, "No se encontró la constante BANCOS en mobile_pwa/index.html"
html = html.replace(viejo_bancos, nuevo_bancos, 1)

viejo_cargar = '''      promosCache = data.items || [];'''
nuevo_cargar = '''      promosCache = data.items || [];
      const entidadesEnDb = [...new Set(promosCache.map(p => (p.entidad || "").trim()).filter(Boolean))];
      BANCOS = [
        ...BANCOS_PRIORITARIOS.filter(b => entidadesEnDb.includes(b) || BANCOS_PRIORITARIOS.indexOf(b) < 11),
        ...entidadesEnDb.filter(e => !BANCOS_PRIORITARIOS.includes(e)).sort((a, b) => a.localeCompare(b, "es"))
      ];
      renderChips();'''

assert viejo_cargar in html, "No se encontró promosCache = data.items || [] en mobile_pwa/index.html"
html = html.replace(viejo_cargar, nuevo_cargar, 1)

# Asegurar que los chips no se achiquen en el scroll horizontal en iOS/Android
if ".chip {" in html and "flex: 0 0 auto;" not in html:
    html = html.replace(
        ".chip {",
        ".chip {\n      flex: 0 0 auto;\n      white-space: nowrap;",
        1
    )

pwa_path.write_text(html, encoding="utf-8")
print("✅ Chips dinámicos y scroll horizontal reforzado en mobile_pwa/index.html")
