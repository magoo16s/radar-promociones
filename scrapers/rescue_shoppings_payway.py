import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
import requests
from bs4 import BeautifulSoup

DETECTADAS_PATH = Path("data/payway_detectadas.json")

BANCOS_KEYS = {
    "galicia": "Banco Galicia",
    "eminent": "Banco Galicia (Éminent)",
    "éminent": "Banco Galicia (Éminent)",
    "macro": "Banco Macro",
    "santander": "Banco Santander",
    "bbva": "BBVA",
    "nacion": "Banco Nación",
    "nación": "Banco Nación",
    "icbc": "ICBC",
    "ciudad": "Banco Ciudad",
    "provincia": "Banco Provincia",
    "modo": "MODO",
    "payway": "Payway",
}

PROMO_KEYS = list(BANCOS_KEYS.keys()) + [
    "cuotas sin interes", "cuotas sin interés", "% off", "off ", "beneficios", "descuentos"
]

RUIDO_SUCURSAL_CAJERO = (
    "cajero", "cajeros", "cajero automatico", "cajeros automaticos",
    "red banelco", "red link", "bancos / cajeros", "planta baja",
    "sucursal", "tel:", "telefono", "website", "horario de atencion",
    "atencion al cliente",
)
SENALES_PROMO = (
    "%", "off", "cuotas", "sin interes", "reintegro", "ahorro",
    "2x1", "3x2", "tope", "devolucion", "beneficio", "descuento",
)

def _es_ruido_sucursal_o_cajero(texto: str) -> bool:
    low = " ".join((texto or "").lower().split())
    if not low:
        return True
    tiene_ruido = any(k in low for k in RUIDO_SUCURSAL_CAJERO)
    tiene_promo = any(k in low for k in SENALES_PROMO)
    return tiene_ruido and not tiene_promo

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    )
}

TARGETS = [
    {"nombre": "Alto Palermo", "bases": ["https://www.altopalermo.com.ar"], "paths": ["/", "/beneficios", "/descuentos", "/novedades"], "rubro": "Shopping", "zona": ["CABA"]},
    {"nombre": "Abasto Shopping", "bases": ["https://www.abasto-shopping.com.ar"], "paths": ["/", "/beneficios", "/descuentos", "/novedades"], "rubro": "Shopping", "zona": ["CABA"]},
    {"nombre": "Dot Baires Shopping", "bases": ["https://www.dotbairesshopping.com", "https://www.dotbairesshopping.com.ar"], "paths": ["/", "/beneficios", "/descuentos", "/novedades"], "rubro": "Shopping", "zona": ["CABA"]},
    {"nombre": "Alcorta Shopping", "bases": ["https://www.alcortashopping.com", "https://www.alcortashopping.com.ar"], "paths": ["/", "/beneficios", "/descuentos", "/novedades"], "rubro": "Shopping", "zona": ["CABA"]},
    {"nombre": "Patio Bullrich", "bases": ["https://www.patiobullrich.com", "https://www.patiobullrich.com.ar", "https://www.shoppingbullrich.com.ar"], "paths": ["/", "/beneficios", "/promociones", "/novedades"], "rubro": "Shopping", "zona": ["CABA"]},
    {"nombre": "Alto Rosario", "bases": ["https://www.alto-rosario.com.ar", "https://www.altorosario.com.ar"], "paths": ["/", "/beneficios", "/descuentos", "/novedades"], "rubro": "Shopping", "zona": ["SANTA_FE"]},
    {"nombre": "Córdoba Shopping", "bases": ["https://www.cordobashopping.com.ar"], "paths": ["/", "/beneficios", "/descuentos", "/novedades"], "rubro": "Shopping", "zona": ["CORDOBA"]},
]

def probar_target(t: dict) -> dict | None:
    for base in t["bases"]:
        for path in t["paths"]:
            url = base.rstrip("/") + path
            try:
                resp = requests.get(url, headers=HEADERS, timeout=12, allow_redirects=True)
                if resp.status_code >= 400:
                    continue
                soup = BeautifulSoup(resp.text, "html.parser")
                for tag in soup(["script", "style", "noscript", "svg", "nav", "footer"]):
                    tag.decompose()

                candidatos = []
                bancos = set()
                for el in soup.find_all(["header", "div", "p", "span", "a", "h1", "h2", "h3"], limit=500):
                    txt = " ".join(el.get_text(" ", strip=True).split())
                    if 15 <= len(txt) <= 280:
                        low = txt.lower()
                        if any(k in low for k in PROMO_KEYS):
                            if not _es_ruido_sucursal_o_cajero(txt):
                                candidatos.append(txt)
                            for bk, bname in BANCOS_KEYS.items():
                                if bk in low:
                                    bancos.add(bname)

                # Deduplicar
                vistos = set()
                limpios = []
                for c in candidatos:
                    if c not in vistos:
                        vistos.add(c)
                        limpios.append(c)

                if limpios:
                    return {
                        "nombre": t["nombre"],
                        "url": resp.url,
                        "rubro": t["rubro"],
                        "zona": t["zona"],
                        "bancos_detectados": sorted(bancos),
                        "textos": limpios[:10],
                    }
            except Exception:
                continue
    return None

def main():
    existentes = []
    if DETECTADAS_PATH.exists():
        existentes = json.loads(DETECTADAS_PATH.read_text(encoding="utf-8"))

    by_name = {item["nombre"]: item for item in existentes}
    recuperados = []

    with ThreadPoolExecutor(max_workers=5) as ex:
        futures = [ex.submit(probar_target, t) for t in TARGETS]
        for fut in as_completed(futures):
            res = fut.result()
            if res:
                by_name[res["nombre"]] = res
                recuperados.append(res)

    DETECTADAS_PATH.write_text(
        json.dumps(list(by_name.values()), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    print(f"Recuperados con rutas alternativas: {len(recuperados)} / {len(TARGETS)}")
    for r in recuperados:
        bancos = ", ".join(r["bancos_detectados"]) or "Genérica"
        print(f"  + {r['nombre']} ({r['url']}) -> {bancos}")

    faltantes = [t["nombre"] for t in TARGETS if t["nombre"] not in {r["nombre"] for r in recuperados}]
    if faltantes:
        print("Siguen sin responder / sin texto HTML:", ", ".join(faltantes))

if __name__ == "__main__":
    main()
