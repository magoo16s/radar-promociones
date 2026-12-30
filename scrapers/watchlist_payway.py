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

def clasificar_error_http(status_code: int) -> tuple[str, str]:
    """Clasifica errores HTTP sin ocultar bloqueos WAF o 404."""
    if status_code in (403, 429):
        return "HTTP_WAF_403", f"HTTP {status_code} (WAF/antibot)"
    if status_code == 404:
        return "HTTP_404", "HTTP 404 (ruta inexistente)"
    if status_code >= 500:
        return "HTTP_5XX", f"HTTP {status_code} (error servidor)"
    return f"HTTP_{status_code}", f"HTTP {status_code}"


def clasificar_excepcion_request(exc: Exception) -> tuple[str, str]:
    """Clasifica excepciones de requests (TLS/DNS/timeout/conexión) preservando verificación SSL."""
    msg = str(exc)
    low = msg.lower()
    if isinstance(exc, requests.exceptions.SSLError) or "ssl" in low or "certificate" in low:
        return "SSL_ERROR", f"SSL/TLS error ({type(exc).__name__})"
    if isinstance(exc, requests.exceptions.Timeout) or "timed out" in low:
        return "TIMEOUT", f"Timeout ({type(exc).__name__})"
    if any(k in low for k in ("nameresolutionerror", "name or service not known", "failed to resolve", "nodename nor servname")):
        return "DNS_ERROR", "DNS no resuelto (dominio caído/inexistente)"
    if isinstance(exc, requests.exceptions.ConnectionError):
        return "CONNECTION_ERROR", f"Error de conexión ({type(exc).__name__})"
    return "REQUEST_ERROR", f"{type(exc).__name__}: {msg[:120]}"


def revisar_tienda(tienda: dict) -> dict | None:
    url = tienda["url"]
    try:
        resp = requests.get(url, headers=HEADERS, timeout=15)
        if resp.status_code >= 400:
            error_tipo, error_msg = clasificar_error_http(resp.status_code)
            return {
                "nombre": tienda["nombre"],
                "url": url,
                "error_tipo": error_tipo,
                "error": error_msg,
            }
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
        error_tipo, error_msg = clasificar_excepcion_request(e)
        return {
            "nombre": tienda["nombre"],
            "url": url,
            "error_tipo": error_tipo,
            "error": error_msg,
        }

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
        print("\n--- URLs a revisar (bloqueo/404/DNS/SSL/timeout) ---")
        for e in sorted(errores, key=lambda x: (x.get("error_tipo", ""), x["nombre"])):
            print(f"  x [{e.get('error_tipo', 'ERROR')}] {e['nombre']} ({e['url']}): {e['error']}")

if __name__ == "__main__":
    main()
