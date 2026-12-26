#!/usr/bin/env python3
"""
Capturador local vía Brave CDP para el endpoint público `aspects` de Naranja X.

Espejo de la arquitectura Brave CDP de `scripts/extract_mp_hub_cdp.py`:
  - Se conecta a la instancia local de Brave CDP (`http://localhost:9222` por defecto)
    sin login ni cookies personales.
  - Abre una pestaña temporal dedicada, escucha respuestas HTTP (`page.on("response")`),
    navega a `https://www.naranjax.com/beneficios` e intercepta la respuesta JSON HTTP 200
    del endpoint `aspects` (ignorando el 400 informativo de `cdn-cgi/challenge-platform`).
  - Valida estructura y umbrales mínimos (`>= 3` aspectos y `>= 20` binders totales)
    antes de escribir de forma atómica (`.tmp` + `os.replace`) en
    `data/naranjax_hub_candidatas.json`.
  - Cierra únicamente la pestaña temporal que abrió (sin matar el proceso de Brave).
  - Opcionalmente ejecuta `scripts/sync_naranjax_hub_turso.py` con `--sync`
    (en dry-run por defecto, o con `--apply` si se pasa explícitamente `--sync --apply`).

Uso:
  - Prueba sin escribir archivo (dry-run de captura):
      .venv/bin/python scripts/capture_naranjax_aspects_cdp.py --dry-run
  - Capturar y refrescar snapshot atómicamente:
      .venv/bin/python scripts/capture_naranjax_aspects_cdp.py
  - Capturar y correr sync a Turso en dry-run:
      .venv/bin/python scripts/capture_naranjax_aspects_cdp.py --sync
  - Capturar y aplicar sync en Turso:
      .venv/bin/python scripts/capture_naranjax_aspects_cdp.py --sync --apply
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple
from urllib.parse import urlparse

from playwright.sync_api import sync_playwright

ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_CDP_URL = os.environ.get("BRAVE_CDP_URL", "http://localhost:9222")
DEFAULT_BENEFICIOS_URL = "https://www.naranjax.com/beneficios"
DEFAULT_OUTPUT_PATH = ROOT_DIR / "data" / "naranjax_hub_candidatas.json"
DEFAULT_SYNC_SCRIPT = ROOT_DIR / "scripts" / "sync_naranjax_hub_turso.py"

MIN_ASPECTS_DEFAULT = 3
MIN_BINDERS_DEFAULT = 20
DEFAULT_TIMEOUT_SECONDS = 35.0

_IGNORED_URL_FRAGMENTS = (
    "cdn-cgi/challenge-platform",
    "cdn-cgi/",
)
_STATIC_EXTS = (".js", ".css", ".png", ".jpg", ".jpeg", ".svg", ".webp", ".ico", ".woff", ".woff2")


def es_url_aspects_candidata(url: str) -> bool:
    """Devuelve True si la URL corresponde potencialmente al endpoint JSON `aspects`."""
    raw = str(url or "").strip()
    if not raw:
        return False
    low = raw.lower()
    if any(frag in low for frag in _IGNORED_URL_FRAGMENTS):
        return False
    parsed = urlparse(low)
    path = parsed.path or ""
    if any(path.endswith(ext) for ext in _STATIC_EXTS):
        return False
    return "aspects" in path or "aspects" in (parsed.query or "")


def resumir_payload_aspects(data: Any) -> Dict[str, Any]:
    """Calcula métricas estructurales del payload `aspects` (aspectos válidos y binders totales)."""
    if not isinstance(data, list):
        return {
            "es_lista": False,
            "aspectos_validos": 0,
            "binders_totales": 0,
            "detalle_aspectos": [],
        }

    detalle: List[Tuple[str, int]] = []
    binders_totales = 0
    for idx, bloque in enumerate(data):
        if not isinstance(bloque, dict):
            continue
        if "aspect" not in bloque or "binders" not in bloque:
            continue
        binders = bloque.get("binders")
        if not isinstance(binders, list):
            continue
        aspect_obj = bloque.get("aspect")
        if isinstance(aspect_obj, dict):
            nombre = str(
                aspect_obj.get("name")
                or aspect_obj.get("title")
                or aspect_obj.get("slug")
                or aspect_obj.get("id")
                or f"aspect_{idx}"
            ).strip()
        elif isinstance(aspect_obj, str) and aspect_obj.strip():
            nombre = aspect_obj.strip()
        else:
            nombre = f"aspect_{idx}"
        cnt = len([b for b in binders if isinstance(b, dict)])
        detalle.append((nombre, cnt))
        binders_totales += cnt

    return {
        "es_lista": True,
        "aspectos_validos": len(detalle),
        "binders_totales": binders_totales,
        "detalle_aspectos": detalle,
    }


def validar_payload_aspects(
    data: Any,
    min_aspects: int = MIN_ASPECTS_DEFAULT,
    min_binders: int = MIN_BINDERS_DEFAULT,
) -> Tuple[bool, str, Dict[str, Any]]:
    """
    Valida que el payload sea una lista no vacía con bloques `{aspect, binders}`
    y que cumpla los umbrales mínimos anti-rotura.
    """
    resumen = resumir_payload_aspects(data)
    if not resumen["es_lista"]:
        return False, f"payload no es list (tipo={type(data).__name__})", resumen
    if resumen["aspectos_validos"] < int(min_aspects):
        return (
            False,
            f"aspectos insuficientes ({resumen['aspectos_validos']} < {min_aspects})",
            resumen,
        )
    if resumen["binders_totales"] < int(min_binders):
        return (
            False,
            f"binders insuficientes ({resumen['binders_totales']} < {min_binders})",
            resumen,
        )
    return True, "OK", resumen


def escribir_json_atomico(output_path: Path, data: Any) -> None:
    """Escribe JSON UTF-8 a un archivo `.tmp` hermano y reemplaza atómicamente con `os.replace`."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = output_path.with_name(f"{output_path.name}.tmp")
    contenido = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    try:
        with open(tmp_path, "w", encoding="utf-8") as fh:
            fh.write(contenido)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, output_path)
    except Exception:
        try:
            if tmp_path.exists():
                tmp_path.unlink()
        except OSError:
            pass
        raise


def capturar_aspects_via_cdp(
    cdp_url: str = DEFAULT_CDP_URL,
    beneficios_url: str = DEFAULT_BENEFICIOS_URL,
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
    min_aspects: int = MIN_ASPECTS_DEFAULT,
    min_binders: int = MIN_BINDERS_DEFAULT,
) -> Tuple[List[dict], str, Dict[str, Any]]:
    """
    Conecta a Brave CDP, abre una pestaña temporal, intercepta la respuesta JSON
    HTTP 200 del endpoint `aspects`, valida umbrales y cierra únicamente esa pestaña.
    """
    captura: Dict[str, Any] = {
        "data": None,
        "url": "",
        "resumen": None,
        "score": (-1, -1),
        "errores_candidatas": [],
        "cloudflare_400_ignorados": 0,
    }

    def _on_response(response: Any) -> None:
        resp_url = ""
        try:
            resp_url = str(response.url or "")
        except Exception:
            return

        if "cdn-cgi/challenge-platform" in resp_url.lower():
            try:
                if int(response.status) == 400:
                    captura["cloudflare_400_ignorados"] += 1
            except Exception:
                pass
            return

        if not es_url_aspects_candidata(resp_url):
            return

        try:
            status = int(response.status)
        except Exception:
            return
        if status != 200:
            captura["errores_candidatas"].append(f"HTTP {status} en {resp_url}")
            return

        try:
            payload = response.json()
        except Exception as exc:
            captura["errores_candidatas"].append(f"JSON inválido ({type(exc).__name__}) en {resp_url}")
            return

        ok, motivo, resumen = validar_payload_aspects(
            payload,
            min_aspects=min_aspects,
            min_binders=min_binders,
        )
        if not ok:
            captura["errores_candidatas"].append(f"descartada ({motivo}) en {resp_url}")
            return

        score = (resumen["binders_totales"], resumen["aspectos_validos"])
        if score > captura["score"]:
            captura["data"] = payload
            captura["url"] = resp_url
            captura["resumen"] = resumen
            captura["score"] = score

    with sync_playwright() as p:
        try:
            browser = p.chromium.connect_over_cdp(cdp_url)
        except Exception as exc:
            raise RuntimeError(
                f"No se pudo conectar a Brave CDP en {cdp_url}. "
                f"Verificá que brave-origin-stable esté corriendo con --remote-debugging-port=9222. "
                f"Detalle: {exc}"
            ) from exc

        created_context = False
        if browser.contexts:
            context = browser.contexts[0]
        else:
            context = browser.new_context()
            created_context = True

        page = context.new_page()
        try:
            page.on("response", _on_response)
            timeout_ms = max(5000, int(timeout_seconds * 1000))
            try:
                page.goto(beneficios_url, wait_until="domcontentloaded", timeout=timeout_ms)
            except Exception as exc:
                # Si la respuesta `aspects` ya llegó antes del timeout de DOM, seguimos.
                if captura["data"] is None:
                    raise RuntimeError(
                        f"Error navegando a {beneficios_url} vía Brave CDP: {exc}"
                    ) from exc

            deadline = time.monotonic() + timeout_seconds
            scrolled = False
            while time.monotonic() < deadline:
                if captura["data"] is not None:
                    # Breve ventana por si arriba una respuesta aún más completa.
                    page.wait_for_timeout(1000)
                    break
                if (not scrolled) and (deadline - time.monotonic() < timeout_seconds * 0.55):
                    scrolled = True
                    try:
                        page.evaluate("window.scrollBy(0, 600)")
                    except Exception:
                        pass
                page.wait_for_timeout(250)
        finally:
            try:
                page.close()
            except Exception:
                pass
            if created_context:
                try:
                    context.close()
                except Exception:
                    pass

    if captura["data"] is None or captura["resumen"] is None:
        detalle_err = "; ".join(captura["errores_candidatas"][:5]) or "sin respuestas `aspects` HTTP 200"
        raise RuntimeError(
            f"No se capturó un payload válido del endpoint `aspects` en {beneficios_url} "
            f"(umbrales: >= {min_aspects} aspectos, >= {min_binders} binders). "
            f"Detalle: {detalle_err}"
        )

    return captura["data"], captura["url"], captura["resumen"]


def ejecutar_sync_naranjax(
    output_path: Path,
    apply_turso: bool = False,
    sync_script: Path = DEFAULT_SYNC_SCRIPT,
) -> int:
    """Invoca `scripts/sync_naranjax_hub_turso.py` en dry-run o con `--apply` si se indicó."""
    if not sync_script.is_file():
        raise FileNotFoundError(f"No existe el script de sync: {sync_script}")

    cmd = [sys.executable, str(sync_script), "--input", str(output_path)]
    if apply_turso:
        cmd.append("--apply")

    env = os.environ.copy()
    py_path = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = f"{ROOT_DIR}:{py_path}" if py_path else str(ROOT_DIR)

    print(f"\n[SYNC] Ejecutando: {' '.join(cmd)}")
    proc = subprocess.run(cmd, cwd=str(ROOT_DIR), env=env, check=False)
    return int(proc.returncode)


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Captura el endpoint público `aspects` de Naranja X vía Brave CDP."
    )
    parser.add_argument(
        "--cdp-url",
        default=DEFAULT_CDP_URL,
        help=f"URL de Brave CDP (default: {DEFAULT_CDP_URL}).",
    )
    parser.add_argument(
        "--url",
        default=DEFAULT_BENEFICIOS_URL,
        help=f"URL pública de beneficios de Naranja X (default: {DEFAULT_BENEFICIOS_URL}).",
    )
    parser.add_argument(
        "--output",
        default=str(DEFAULT_OUTPUT_PATH),
        help=f"Ruta destino del snapshot JSON (default: {DEFAULT_OUTPUT_PATH}).",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=DEFAULT_TIMEOUT_SECONDS,
        help=f"Timeout en segundos esperando el endpoint `aspects` (default: {DEFAULT_TIMEOUT_SECONDS:.0f}).",
    )
    parser.add_argument(
        "--min-aspects",
        type=int,
        default=MIN_ASPECTS_DEFAULT,
        help=f"Cantidad mínima de aspectos válidos requerida (default: {MIN_ASPECTS_DEFAULT}).",
    )
    parser.add_argument(
        "--min-binders",
        type=int,
        default=MIN_BINDERS_DEFAULT,
        help=f"Cantidad mínima de binders totales requerida (default: {MIN_BINDERS_DEFAULT}).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Captura y valida el endpoint `aspects` sin sobrescribir el JSON destino.",
    )
    parser.add_argument(
        "--sync",
        action="store_true",
        help="Si la captura es válida, ejecuta scripts/sync_naranjax_hub_turso.py (en dry-run salvo que también se pase --apply).",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Requiere --sync: propaga --apply a scripts/sync_naranjax_hub_turso.py para escribir en Turso.",
    )
    return parser.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)
    if args.apply and not args.sync:
        print("[ERROR] --apply solo puede usarse junto con --sync.", file=sys.stderr)
        return 2
    if args.apply and args.dry_run:
        print("[ERROR] No se puede combinar --dry-run con --apply.", file=sys.stderr)
        return 2

    output_path = Path(args.output).expanduser()

    try:
        data, matched_url, resumen = capturar_aspects_via_cdp(
            cdp_url=args.cdp_url,
            beneficios_url=args.url,
            timeout_seconds=args.timeout,
            min_aspects=args.min_aspects,
            min_binders=args.min_binders,
        )
    except Exception as exc:
        print(f"[ERROR] Captura Naranja X abortada (snapshot intacto): {exc}", file=sys.stderr)
        return 1

    print(f"[OK] Endpoint `aspects` capturado: {matched_url}")
    print(
        f"Resumen: {resumen['aspectos_validos']} aspectos válidos | "
        f"{resumen['binders_totales']} binders totales"
    )
    for nombre, cnt in resumen["detalle_aspectos"]:
        print(f"  - {nombre}: {cnt} binders")

    if args.dry_run:
        print(f"[DRY-RUN] Validación OK. No se sobrescribió {output_path}.")
        if args.sync:
            print("[DRY-RUN] --sync omitido porque no se actualizó el snapshot en disco.")
        return 0

    escribir_json_atomico(output_path, data)
    print(f"[OK] Snapshot escrito atómicamente en {output_path}")

    if args.sync:
        return ejecutar_sync_naranjax(output_path=output_path, apply_turso=args.apply)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
