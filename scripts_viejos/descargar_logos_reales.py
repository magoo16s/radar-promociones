import os, requests

DOMINIOS_ENTIDADES = {
    "Banco Macro": "macro.com.ar",
    "Banco Galicia": "galicia.ar",
    "Banco Santander": "santander.com.ar",
    "BBVA": "bbva.com.ar",
    "Banco Nación": "bna.com.ar",
    "Banco Ciudad": "bancociudad.com.ar",
    "Banco Provincia": "bancoprovincia.com.ar",
    "ICBC": "icbc.com.ar",
    "Banco Patagonia": "bancopatagonia.com.ar",
    "Banco Hipotecario": "hipotecario.com.ar",
    "Banco Supervielle": "supervielle.com.ar",
    "Banco Credicoop": "bancocredicoop.coop",
    "Banco Comafi": "comafi.com.ar",
    "Mercado Pago": "mercadopago.com.ar",
    "Cuenta DNI": "bancoprovincia.com.ar",
    "MODO": "modo.com.ar",
    "Personal Pay": "personalpay.com.ar",
    "Naranja X": "naranjax.com",
    "Ualá": "uala.com.ar",
    "Brubank": "brubank.com",
}

def slugify(nombre: str) -> str:
    return nombre.lower().replace(" ", "_").replace("ó", "o").replace("á", "a").replace("é", "e").replace("í", "i").replace("ú", "u")

HEADERS = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64)"}
ok = 0

for entidad, dominio in DOMINIOS_ENTIDADES.items():
    archivo = f"logos/{slugify(entidad)}.png"
    urls_fuente = [
        f"https://www.google.com/s2/favicons?domain={dominio}&sz=128",
        f"https://icons.duckduckgo.com/ip3/{dominio}.ico",
    ]
    descargado = False
    for u in urls_fuente:
        try:
            r = requests.get(u, headers=HEADERS, timeout=10)
            if r.status_code == 200 and len(r.content) > 400:
                with open(archivo, "wb") as f:
                    f.write(r.content)
                descargado = True
                ok += 1
                print(f"✅ {entidad} ({dominio}) -> {archivo}")
                break
        except Exception:
            pass
    if not descargado:
        print(f"⚠️ No se pudo bajar {entidad}")

print(f"\nTotal logos oficiales descargados: {ok}/{len(DOMINIOS_ENTIDADES)}")
