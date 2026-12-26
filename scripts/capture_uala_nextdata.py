#!/usr/bin/env python3
"""Captura promociones de Ualá desde __NEXT_DATA__ (Contentful) sin CDP ni Playwright."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Tuple

ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_URL = "https://www.uala.com.ar/promociones"
DEFAULT_OUTPUT_PATH = ROOT_DIR / "data" / "uala_nextdata_candidatas.json"

MIN_PROMOS_DEFAULT = 5
DEFAULT_TIMEOUT_SECONDS = 25.0

DEFAULT_HEADERS = {
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "es-AR,es;q=0.9,en;q=0.8",
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
}

NEXT_DATA_RE = re.compile(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', re.S)


def extraer_promociones_nextdata(html: str) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    match = NEXT_DATA_RE.search(html)
    if not match:
        raise RuntimeError("No se encontró <script id=\"__NEXT_DATA__\"> en el HTML")

    try:
        next_data = json.loads(match.group(1))
    except Exception as exc:
        raise RuntimeError(f"__NEXT_DATA__ con JSON inválido: {exc}") from exc

    page = next_data.get("props", {}).get("pageProps", {}).get("page") or {}
    components = page.get("components") or []
    if not isinstance(components, list):
        raise RuntimeError("page.components no es una lista")

    container = next(
        (
            c
            for c in components
            if isinstance(c, dict)
            and c.get("componentName") == "Container"
            and isinstance(c.get("promociones"), list)
        ),
        None,
    )
    if container is None:
        raise RuntimeError("No se encontró el componente Container con 'promociones'")

    raw_promos = container["promociones"]
    items: List[Dict[str, Any]] = []

    for entry in raw_promos:
        if not isinstance(entry, dict):
            continue
        sys_meta = entry.get("sys") or {}
        fields = entry.get("fields") or {}
        specs_list = fields.get("PromotionSpecs") or []
        specs = (
            specs_list[0].get("fields", {})
            if specs_list and isinstance(specs_list[0], dict)
            else {}
        )
        cats_list = fields.get("PromotionCategory") or []
        category = (
            cats_list[0].get("fields", {}).get("Category")
            if cats_list and isinstance(cats_list[0], dict)
            else None
        )
        disp_list = specs.get("PromotionDisponibilidad") or []
        location = (
            disp_list[0].get("fields", {}).get("Location")
            if disp_list and isinstance(disp_list[0], dict)
            else None
        )

        items.append(
            {
                "entry_id": sys_meta.get("id", ""),
                "updated_at": sys_meta.get("updatedAt", ""),
                "promotion_name": fields.get("promotionName", ""),
                "brand": fields.get("brand", ""),
                "slug": fields.get("urlDeLaPromocion", ""),
                "category": category,
                "location": location,
                "preview_title": fields.get("previewTitle", ""),
                "preview_description": fields.get("previewDescription", ""),
                "seo_description": fields.get("promotionSeoDescription", ""),
                "titular_descuento": specs.get("titularDescuento", ""),
                "spec_descripcion": specs.get("previewDescripcion", ""),
                "cashback": specs.get("PromotionCashback", ""),
                "cash_date": specs.get("PromotionCashDate", ""),
                "vigencia_texto": specs.get("PromotionDate", ""),
                "dias": specs.get("PromotionDays") or [],
                "canales": specs.get("PromotionPlace") or [],
                "medios_pago": specs.get("promotionPayment") or [],
                "legales": specs.get("promotionLegal", ""),
            }
        )

    resumen = {
        "container_id": container.get("id", ""),
        "container_updated_at": container.get("updatedAt", ""),
        "total_raw": len(raw_promos),
        "total_validas": len(items),
    }
    return items, resumen


def capturar_uala_via_http(
    url: str = DEFAULT_URL,
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
    min_promos: int = MIN_PROMOS_DEFAULT,
) -> Tuple[List[Dict[str, Any]], int, Dict[str, Any]]:
    req = urllib.request.Request(url, headers=DEFAULT_HEADERS, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout_seconds) as resp:
            status = getattr(resp, "status", 0)
            html = resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"HTTP {exc.code} en {url}: {exc.reason}") from exc
    except Exception as exc:
        raise RuntimeError(f"Error consultando {url}: {exc}") from exc

    if status != 200:
        raise RuntimeError(f"HTTP inesperado {status} en {url}")

    items, resumen = extraer_promociones_nextdata(html)
    if resumen["total_validas"] < min_promos:
        raise RuntimeError(
            f"Payload descartado: {resumen['total_validas']} promos < umbral {min_promos}"
        )
    return items, status, resumen


def escribir_json_atomico(path: Path, payload: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    with open(tmp_path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp_path, path)


def main() -> int:
    parser = argparse.ArgumentParser(description="Captura promos de Ualá desde __NEXT_DATA__.")
    parser.add_argument("--url", default=DEFAULT_URL)
    parser.add_argument("--output", default=str(DEFAULT_OUTPUT_PATH))
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT_SECONDS)
    parser.add_argument("--min-promos", type=int, default=MIN_PROMOS_DEFAULT)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    try:
        items, status, resumen = capturar_uala_via_http(
            url=args.url,
            timeout_seconds=args.timeout,
            min_promos=args.min_promos,
        )
    except Exception as exc:
        print(f"[ERROR] Captura Ualá abortada: {exc}", file=sys.stderr)
        return 1

    print(f"[OK] Ualá __NEXT_DATA__ capturado (HTTP {status}): {resumen['total_validas']} promos")
    for it in items:
        print(
            f"  - {it['entry_id']} | {it['brand']} | {it['titular_descuento'].strip()} "
            f"| tope={it['cashback'] or '-'} | vig={it['vigencia_texto'] or '-'}"
        )

    out_path = Path(args.output)
    if args.dry_run:
        print(f"[DRY-RUN] No se escribió {out_path}")
        return 0

    escribir_json_atomico(
        out_path,
        {
            "source_url": args.url,
            "meta": resumen,
            "promociones": items,
        },
    )
    print(f"[OK] Snapshot guardado en {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
