from pathlib import Path

pwa_path = Path("mobile_pwa/index.html")
assert pwa_path.exists(), "No se encontró mobile_pwa/index.html"

html = pwa_path.read_text(encoding="utf-8")

inicio_marker = "const BANCOS_PRIORITARIOS = ["
fin_marker = "let BANCOS = [...BANCOS_PRIORITARIOS];"

idx_ini = html.find(inicio_marker)
idx_fin = html.find(fin_marker, idx_ini)
assert idx_ini != -1 and idx_fin != -1, "No se encontró el bloque BANCOS_PRIORITARIOS"

nuevo_bloque_bancos = '''const BANCOS_PRIORITARIOS = [
      "Banco Macro", "MODO", "Mercado Pago", "Banco Galicia", "BBVA",
      "Banco Santander", "Cuenta DNI", "Banco Provincia", "Banco Nación",
      "Banco Ciudad", "ICBC", "Personal Pay", "Ualá", "Naranja X",
      "BIND", "Banco de Córdoba", "Banco de Santa Fe", "Banco de Entre Ríos",
      "Banco de La Pampa", "Banco del Chubut", "Banco de Corrientes",
      "Banco de Santa Cruz", "Banco del Neuquén", "Banco de San Juan",
      "Banco de Santiago del Estero", "Banco Patagonia", "Banco Supervielle",
      "Banco Comafi", "Banco Hipotecario", "Banco Credicoop", "Brubank",
      "Reba", "Wilobank", "BNA+"
    ];
    let BANCOS = [...BANCOS_PRIORITARIOS];'''

html = html[:idx_ini] + nuevo_bloque_bancos + html[idx_fin + len(fin_marker):]

viejo_merge = '''      BANCOS = [
        ...BANCOS_PRIORITARIOS.filter(b => entidadesEnDb.includes(b) || BANCOS_PRIORITARIOS.indexOf(b) < 11),
        ...entidadesEnDb.filter(e => !BANCOS_PRIORITARIOS.includes(e)).sort((a, b) => a.localeCompare(b, "es"))
      ];'''

nuevo_merge = '''      BANCOS = [
        ...BANCOS_PRIORITARIOS,
        ...entidadesEnDb.filter(e => !BANCOS_PRIORITARIOS.includes(e)).sort((a, b) => a.localeCompare(b, "es"))
      ];'''

if viejo_merge in html:
    html = html.replace(viejo_merge, nuevo_merge, 1)

pwa_path.write_text(html, encoding="utf-8")
print("✅ Agregados BIND, bancos provinciales y billeteras al selector de chips.")
