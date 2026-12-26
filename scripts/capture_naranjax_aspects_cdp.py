#!/usr/bin/env python3
"""Captura el payload `aspects` de Naranja X vía POST directo a la API pública."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Tuple

ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_ASPECTS_URL = "https://public-promotions.apinaranja.com/promotions-site-bff/api/rules/aspects"
DEFAULT_OUTPUT_PATH = ROOT_DIR / "data" / "naranjax_hub_candidatas.json"
DEFAULT_SYNC_SCRIPT = ROOT_DIR / "scripts" / "sync_naranjax_hub_turso.py"

ACCEPTED_HTTP_STATUSES = (200, 201)
MIN_ASPECTS_DEFAULT = 3
MIN_BINDERS_DEFAULT = 20
DEFAULT_TIMEOUT_SECONDS = 25.0

DEFAULT_PAYLOAD = {
    "aspectCodes": [
        "para-tarjetear-la-compra-del-super",
        "cuotas-y-descuentos-en-viajes",
        "cuotas-en-tecno-y-electro",
        "cuotas-y-descuentos-en-hogar-y-jardin",
        "cuotas-y-descuentos-en-indumentaria-deportiva",
    ],
    "geoposition": {
        "latitude": "-34.61315",
        "longitude": "-58.37723",
        "zoom": "30km",
    },
    "searchMode": "relative",
}

DEFAULT_HEADERS = {
    "Accept": "application/json, text/plain, */*",
    "Content-Type": "application/json",
    "Origin": "https://www.naranjax.com",
    "Referer": "https://www.naranjax.com/",
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
}


def resumir_payload_aspects(data: Any) -> Dict[str, Any]:
    if not isinstance(data, list):
        return {"es_lista": False, "aspectos_validos": 0, "binders_totales": 0, "detalle_aspectos": []}
    detalle: List[Tuple[str, int]] = []
    binders_totales = 0
    for item in data:
        if not isinstance(item, dict):
            continue
        aspect = item.get("aspect") or {}
        code = str(aspect.get("code") or item.get("code") or "sin-code")
        binders = item.get("binders") or []
        n = len(binders) if isinstance(binders, list) else 0
        if n > 0:
            detalle.append((code, n))
            binders_totales += n
    return {
        "es_lista": True,
        "aspectos_validos": len(detalle),
        "binders_totales": binders_totales,
        "detalle_aspectos": detalle,
    }


def validar_payload_aspects(data: Any, min_aspects: int, min_binders: int) -> Tuple[bool, str, Dict[str, Any]]:
    resumen = resumir_payload_aspects(data)
    if not resumen["es_lista"]:
        return False, "la respuesta no es una lista JSON", resumen
    if resumen["aspectos_validos"] < min_aspects:
        return False, f"aspectos válidos {resumen['aspectos_validos']} < {min_aspects}", resumen
    if resumen["binders_totales"] < min_binders:
        return False, f"binders totales {resumen['binders_totales']} < {min_binders}", resumen
    return True, "ok", resumen


def capturar_aspects_via_http(
    url: str = DEFAULT_ASPECTS_URL,
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
    min_aspects: int = MIN_ASPECTS_DEFAULT,
    min_binders: int = MIN_BINDERS_DEFAULT,
) -> Tuple[Any, int, Dict[str, Any]]:
    req = urllib.request.Request(
        url,
        data=json.dumps(DEFAULT_PAYLOAD).encode("utf-8"),
        headers=DEFAULT_HEADERS,
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout_seconds) as resp:
            status = getattr(resp, "status", 0)
            body = resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"HTTP {exc.code} en {url}: {exc.reason}") from exc
    except Exception as exc:
        raise RuntimeError(f"Error consultando {url}: {exc}") from exc

    if status not in ACCEPTED_HTTP_STATUSES:
        raise RuntimeError(f"HTTP inesperado {status} en {url} (esperados: {ACCEPTED_HTTP_STATUSES})")

    try:
        payload = json.loads(body)
    except Exception as exc:
        raise RuntimeError(f"JSON inválido en {url}: {exc}") from exc

    ok, motivo, resumen = validar_payload_aspects(payload, min_aspects=min_aspects, min_binders=min_binders)
    if not ok:
        raise RuntimeError(f"Payload descartado ({motivo}) en {url}")
    return payload, status, resumen


def escribir_json_atomico(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    with open(tmp_path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp_path, path)


def main() -> int:
    parser = argparse.ArgumentParser(description="Captura aspects de Naranja X vía HTTP POST directo.")
    parser.add_argument("--url", default=DEFAULT_ASPECTS_URL, help="Endpoint POST de aspects")
    parser.add_argument("--output", default=str(DEFAULT_OUTPUT_PATH), help="Ruta JSON de salida")
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT_SECONDS)
    parser.add_argument("--min-aspects", type=int, default=MIN_ASPECTS_DEFAULT)
    parser.add_argument("--min-binders", type=int, default=MIN_BINDERS_DEFAULT)
    parser.add_argument("--dry-run", action="store_true", help="Valida sin sobrescribir el JSON")
    parser.add_argument("--sync", action="store_true", help="Ejecuta sync_naranjax_hub_turso.py tras capturar")
    parser.add_argument("--apply", action="store_true", help="Pasa --apply al script de sync")
    args = parser.parse_args()

    try:
        data, status, resumen = capturar_aspects_via_http(
            url=args.url,
            timeout_seconds=args.timeout,
            min_aspects=args.min_aspects,
            min_binders=args.min_binders,
        )
    except Exception as exc:
        print(f"[ERROR] Captura Naranja X abortada (snapshot intacto): {exc}", file=sys.stderr)
        return 1

    print(f"[OK] Endpoint `aspects` capturado (HTTP {status}): {args.url}")
    print(f"Resumen: {resumen['aspectos_validos']} aspectos válidos | {resumen['binders_totales']} binders totales")
    for code, n in resumen["detalle_aspectos"]:
        print(f"  - {code}: {n} binders")

    out_path = Path(args.output)
    if args.dry_run:
        print(f"[DRY-RUN] Validación OK. No se sobrescribió {out_path}.")
        return 0

    escribir_json_atomico(out_path, data)
    print(f"[OK] Snapshot guardado en {out_path}")

    if args.sync:
        cmd = [sys.executable, str(DEFAULT_SYNC_SCRIPT)]
        if args.apply:
            cmd.append("--apply")
        print(f"[SYNC] Ejecutando: {' '.join(cmd)}")
        return subprocess.call(cmd)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
