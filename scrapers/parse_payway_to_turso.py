import argparse
import hashlib
import json
import os
import re
from pathlib import Path
import requests

INPUT_PATH = Path("data/payway_detectadas.json")
OUTPUT_PATH = Path("data/payway_promos_normalizadas.json")

BANCOS_RE = re.compile(
    r"\b(galicia|eminent|éminent|macro|santander|bbva|nacion|nación|icbc|ciudad|provincia|modo|payway)\b",
    re.I,
)

PROMPT_TEMPLATE = """Sos un normalizador de promociones bancarias de Argentina.
Recibí una lista de comercios con textos detectados en su web.
Extraé ÚNICAMENTE promociones que mencionen un banco, segmento bancario (ej. Éminent), billetera (MODO) o beneficio financiero claro (ej. cuotas sin interés / % OFF bancario). Ignorá precios unitarios de productos o menús de navegación.

Devolvé SOLO un JSON válido (sin markdown ni texto extra) con una lista de objetos con estas claves:
- id_externo: string corto único
- comercio: string
- banco: string
- segmento: string ("General", "Éminent", "Selecta", etc.)
- canal_pago: "Payway"
- porcentaje_off: number | null
- cuotas_sin_interes: number | null
- tope_texto: string | null
- acumulable: boolean | null
- vigencia_texto: string | null
- rubro: string
- zonas: list[string]
- url: string
- resumen_corto: string (máx 80 chars, estilo tarjeta limpia)

Datos:
{payload}
"""

def llamar_gemini(prompt: str) -> str | None:
    api_key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
    if not api_key:
        return None
    model = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
    resp = requests.post(
        url,
        json={"contents": [{"parts": [{"text": prompt}]}]},
        timeout=35,
    )
    if resp.status_code != 200:
        return None
    data = resp.json()
    try:
        return data["candidates"][0]["content"]["parts"][0]["text"]
    except (KeyError, IndexError):
        return None

def llamar_claude(prompt: str) -> str | None:
    api_key = os.getenv("ANTHROPIC_API_KEY")
    if not api_key:
        return None
    model = os.getenv("CLAUDE_MODEL", "claude-3-5-haiku-latest")
    resp = requests.post(
        "https://api.anthropic.com/v1/messages",
        headers={
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        },
        json={
            "model": model,
            "max_tokens": 2000,
            "messages": [{"role": "user", "content": prompt}],
        },
        timeout=35,
    )
    if resp.status_code != 200:
        return None
    data = resp.json()
    try:
        return data["content"][0]["text"]
    except (KeyError, IndexError):
        return None

def limpiar_json(raw: str) -> list[dict]:
    txt = raw.strip()
    txt = re.sub(r"^```(?:json)?\s*", "", txt)
    txt = re.sub(r"\s*```$", "", txt)
    parsed = json.loads(txt)
    return parsed if isinstance(parsed, list) else []

def fallback_heuristico(candidatos: list[dict]) -> list[dict]:
    salida = []
    for item in candidatos:
        texto_full = " | ".join(item.get("textos", []))
        bancos = item.get("bancos_detectados") or ["Banco / FinTech"]
        m_off = re.search(r"(\d{1,2})\s*%\s*off", texto_full, re.I)
        m_cuotas = re.search(r"(\d{1,2})\s*cuotas?\s*sin\s*inter[eé]s", texto_full, re.I)
        off = int(m_off.group(1)) if m_off else None
        cuotas = int(m_cuotas.group(1)) if m_cuotas else None
        for b in bancos:
            raw_id = f"payway|{item['nombre']}|{b}|{off}|{cuotas}"
            id_ext = hashlib.sha1(raw_id.encode("utf-8")).hexdigest()[:16]
            partes = []
            if off:
                partes.append(f"{off}% OFF")
            if cuotas:
                partes.append(f"{cuotas} CSI")
            resumen = " + ".join(partes) if partes else "Promo Payway"
            salida.append({
                "id_externo": id_ext,
                "comercio": item["nombre"],
                "banco": b,
                "segmento": "Éminent" if "Éminent" in b else "General",
                "canal_pago": "Payway",
                "porcentaje_off": off,
                "cuotas_sin_interes": cuotas,
                "tope_texto": None,
                "acumulable": None,
                "vigencia_texto": None,
                "rubro": item.get("rubro", "Indumentaria"),
                "zonas": item.get("zona", ["NACIONAL"]),
                "url": item.get("url", ""),
                "resumen_corto": f"{b}: {resumen}"[:80],
            })
    return salida

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    if not INPUT_PATH.exists():
        raise SystemExit(f"No existe {INPUT_PATH}. Corré primero watchlist_payway.py")

    raw_items = json.loads(INPUT_PATH.read_text(encoding="utf-8"))
    candidatos = []
    for it in raw_items:
        joined = " ".join(it.get("textos", []))
        if it.get("bancos_detectados") or BANCOS_RE.search(joined):
            candidatos.append(it)

    print(f"Candidatos con entidad/promo detectada: {len(candidatos)} / {len(raw_items)}")
    if not candidatos:
        OUTPUT_PATH.write_text("[]", encoding="utf-8")
        return

    prompt = PROMPT_TEMPLATE.format(payload=json.dumps(candidatos, ensure_ascii=False))
    normalizadas = []

    if not args.dry_run:
        resp_text = llamar_gemini(prompt)
        provider = "gemini"
        if not resp_text:
            resp_text = llamar_claude(prompt)
            provider = "claude"
        if resp_text:
            try:
                normalizadas = limpiar_json(resp_text)
                print(f"Normalizadas con {provider}: {len(normalizadas)}")
            except Exception as e:
                print(f"Error parseando JSON de {provider} ({e}), usando fallback heurístico.")

    if not normalizadas:
        normalizadas = fallback_heuristico(candidatos)
        print(f"Normalizadas con fallback heurístico: {len(normalizadas)}")

    OUTPUT_PATH.write_text(
        json.dumps(normalizadas, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"Guardado en: {OUTPUT_PATH}")
    for p in normalizadas:
        print(f"  - [{p['canal_pago']}] {p['comercio']} | {p['banco']} ({p['segmento']}) -> {p['resumen_corto']}")

if __name__ == "__main__":
    main()
