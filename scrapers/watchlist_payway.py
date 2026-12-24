import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
import requests
from bs4 import BeautifulSoup

WATCHLIST_PATH = Path("data/watchlist_tiendas.json")
OUTPUT_PATH = Path("data/payway_detectadas.json")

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
    "cuotas sin interes", "cuotas sin interés", "% off", "off "
]

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    )
}

def revisar_tienda(tienda: dict) -> dict | None:
    url = tienda["url"]
    try:
        resp = requests.get(url, headers=HEADERS, timeout=15)
        if resp.status_code >= 400:
            return {"nombre": tienda["nombre"], "url": url, "error": f"HTTP {resp.status_code}"}
        soup = BeautifulSoup(resp.text, "html.parser")
        for tag in soup(["script", "style", "noscript", "svg"]):
            tag.decompose()

        candidatos = []
        bancos_detectados = set()

        for el in soup.find_all(["header", "div", "p", "span", "a", "h2", "h3"], limit=500):
            texto = " ".join(el.get_text(" ", strip=True).split())
            if 15 <= len(texto) <= 280:
                low = texto.lower()
                if any(k in low for k in PROMO_KEYS):
                    candidatos.append(texto)
                    for bk, bname in BANCOS_KEYS.items():
                        if bk in low:
                            bancos_detectados.add(bname)

        vistos = set()
        limpios = []
        for c in candidatos:
            if c not in vistos:
                vistos.add(c)
                limpios.append(c)

        if not limpios:
            return None

        return {
            "nombre": tienda["nombre"],
            "url": url,
            "rubro": tienda["rubro"],
            "zona": tienda["zona"],
            "bancos_detectados": sorted(bancos_detectados),
            "textos": limpios[:10],
        }
    except Exception as e:
        return {"nombre": tienda["nombre"], "url": url, "error": str(e)}

def main():
    tiendas = json.loads(WATCHLIST_PATH.read_text(encoding="utf-8"))
    resultados = []
    errores = []

    print(f"Escaneando {len(tiendas)} tiendas y shoppings...")
    with ThreadPoolExecutor(max_workers=6) as ex:
        futures = [ex.submit(revisar_tienda, t) for t in tiendas]
        for fut in as_completed(futures):
            res = fut.result()
            if not res:
                continue
            if "error" in res:
                errores.append(res)
            else:
                resultados.append(res)

    OUTPUT_PATH.write_text(
        json.dumps(resultados, ensure_ascii=False, indent=2),
        encoding="utf-8"
    )

    print(f"\nOK: {len(resultados)} con promos detectadas | Errores: {len(errores)}")
    print(f"Guardado en: {OUTPUT_PATH}\n")
    for r in resultados:
        bancos = ", ".join(r["bancos_detectados"]) or "Genérica"
        print(f"• {r['nombre']} [{r['rubro']} | {','.join(r['zona'])}] -> {bancos}")
        print(f"  {r['textos'][0]}")

    if errores:
        print("\n--- URLs a revisar (bloqueo/404/timeout) ---")
        for e in errores:
            print(f"  x {e['nombre']}: {e['error']}")

if __name__ == "__main__":
    main()
