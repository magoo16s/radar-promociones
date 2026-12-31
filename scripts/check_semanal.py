#!/usr/bin/env python3
"""
Chequeo semanal 100% solo lectura (stdlib pura) para Radar Promociones.

Verifica:
  1. Render GET /health (status, latencia, JSON).
  2. Render GET /promos (cantidad de promos visibles > 1000 y >= 15 entidades).
  3. Render GET /combos (cantidad total de combos y latencia).
  4. Brave CDP local (127.0.0.1:9222/json/list, salvo --no-cdp): pestañas page,
     presencia de exactamente 1 pestaña de Mercado Pago y detección de login vencido.
  5. Logs locales recientes de Santander y Mercado Pago (nombre, fecha y última línea).

No modifica Turso, no invalida cachés ni desactiva verificación TLS.
Exit code: 0 si todo está sano, 1 si hay puntos a revisar.
"""

from __future__ import annotations

import argparse
import gzip
import json
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

DEFAULT_BASE_URL = "https://radar-promociones.onrender.com"
DEFAULT_CDP_URL = "http://127.0.0.1:9222"
DEFAULT_LOGS_DIR = "logs"
FALLBACK_MP_LOG = Path("/tmp/run_mp_sync.log")

MIN_PROMOS_VISIBLES = 1000
MIN_ENTIDADES_DISTINTAS = 15

TIMEOUT_HEALTH_SECONDS = 20.0
TIMEOUT_API_SECONDS = 45.0
TIMEOUT_CDP_SECONDS = 5.0

TZ_ART = timezone(timedelta(hours=-3))

_LOGIN_URL_SIGNALS: Tuple[str, ...] = (
    "/login",
    "/auth",
    "identification",
    "ingresar",
    "iniciar-sesion",
    "signin",
)
_LOGIN_TITLE_SIGNALS: Tuple[str, ...] = (
    "iniciar sesión",
    "iniciar sesion",
    "ingresar",
    "identifícate",
    "identificate",
    "login",
)


def _http_get_json(url: str, *, timeout: float) -> Tuple[int, float, Any]:
    """Ejecuta GET con TLS estándar y soporte gzip transparente, devolviendo (status, ms, data)."""
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "RadarCheckSemanal/1.0",
            "Accept": "application/json",
            "Accept-Encoding": "gzip",
        },
        method="GET",
    )
    t0 = time.monotonic()
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        status = int(getattr(resp, "status", 200) or 200)
        raw = resp.read()
        encoding = str(resp.headers.get("Content-Encoding") or "").lower()
    elapsed_ms = round((time.monotonic() - t0) * 1000.0, 1)
    if "gzip" in encoding or raw[:2] == b"\x1f\x8b":
        raw = gzip.decompress(raw)
    data = json.loads(raw.decode("utf-8"))
    return status, elapsed_ms, data


def chequear_health(base_url: str) -> Tuple[str, Optional[str]]:
    url = f"{base_url.rstrip('/')}/health"
    try:
        status, ms, data = _http_get_json(url, timeout=TIMEOUT_HEALTH_SECONDS)
    except Exception as exc:
        msg = f"Render /health falló ({type(exc).__name__}: {exc})"
        return f"[ERR] /health -> {type(exc).__name__}: {exc}", msg

    ok_json = isinstance(data, dict) and str(data.get("status") or "").lower() == "ok"
    linea = f"[{'OK' if (status == 200 and ok_json) else 'WARN'}] /health -> HTTP {status} ({ms:.0f} ms) | {json.dumps(data, ensure_ascii=False)}"
    if status != 200 or not ok_json:
        return linea, f"Render /health respondió HTTP {status} con payload inesperado: {data}"
    return linea, None


def chequear_promos(base_url: str) -> Tuple[str, Optional[str]]:
    url = f"{base_url.rstrip('/')}/promos"
    try:
        status, ms, data = _http_get_json(url, timeout=TIMEOUT_API_SECONDS)
    except Exception as exc:
        msg = f"Render /promos falló ({type(exc).__name__}: {exc})"
        return f"[ERR] /promos -> {type(exc).__name__}: {exc}", msg

    if isinstance(data, dict):
        items = data.get("items") if isinstance(data.get("items"), list) else []
        total = int(data.get("total") if data.get("total") is not None else len(items))
    elif isinstance(data, list):
        items = data
        total = len(items)
    else:
        items = []
        total = 0

    entidades = {
        str(it.get("entidad") or "").strip()
        for it in items
        if isinstance(it, dict) and str(it.get("entidad") or "").strip()
    }
    n_ent = len(entidades)
    ok = (status == 200) and (total > MIN_PROMOS_VISIBLES) and (n_ent >= MIN_ENTIDADES_DISTINTAS)
    linea = f"[{'OK' if ok else 'WARN'}] /promos -> HTTP {status} ({ms:.0f} ms) | promos={total} | entidades={n_ent}"
    if not ok:
        return (
            linea,
            f"Render /promos por debajo del umbral sano (HTTP {status}, promos={total} <= {MIN_PROMOS_VISIBLES} o entidades={n_ent} < {MIN_ENTIDADES_DISTINTAS})",
        )
    return linea, None


def chequear_combos(base_url: str) -> Tuple[str, Optional[str]]:
    url = f"{base_url.rstrip('/')}/combos"
    try:
        status, ms, data = _http_get_json(url, timeout=TIMEOUT_API_SECONDS)
    except Exception as exc:
        msg = f"Render /combos falló ({type(exc).__name__}: {exc})"
        return f"[ERR] /combos -> {type(exc).__name__}: {exc}", msg

    if isinstance(data, dict):
        if data.get("total") is not None:
            total = int(data["total"])
        elif isinstance(data.get("combos"), list):
            total = len(data["combos"])
        elif isinstance(data.get("items"), list):
            total = len(data["items"])
        else:
            total = 0
    elif isinstance(data, list):
        total = len(data)
    else:
        total = 0

    ok = (status == 200) and (total > 0)
    linea = f"[{'OK' if ok else 'WARN'}] /combos -> HTTP {status} ({ms:.0f} ms) | combos={total}"
    if not ok:
        return linea, f"Render /combos devolvió HTTP {status} con combos={total}"
    return linea, None


def _es_pestana_login_mp(tab: dict) -> bool:
    url_l = str(tab.get("url") or "").strip().lower()
    title_l = str(tab.get("title") or "").strip().lower()
    return any(sig in url_l for sig in _LOGIN_URL_SIGNALS) or any(
        sig in title_l for sig in _LOGIN_TITLE_SIGNALS
    )


def chequear_brave_cdp(cdp_url: str) -> Tuple[str, Optional[str]]:
    url = f"{cdp_url.rstrip('/')}/json/list"
    try:
        status, ms, data = _http_get_json(url, timeout=TIMEOUT_CDP_SECONDS)
    except Exception as exc:
        msg = f"Brave CDP inaccesible en {cdp_url} ({type(exc).__name__}: {exc})"
        return f"[WARN] Brave CDP -> inaccesible ({type(exc).__name__}: {exc})", msg

    if status != 200 or not isinstance(data, list):
        msg = f"Brave CDP respondió HTTP {status} con formato inesperado"
        return f"[WARN] Brave CDP -> HTTP {status} inesperado", msg

    pages = [
        t
        for t in data
        if isinstance(t, dict)
        and str(t.get("type") or "").lower() == "page"
        and not str(t.get("url") or "").strip().lower().startswith("devtools://")
    ]
    mp_tabs = [
        t for t in pages if "mercadopago.com" in str(t.get("url") or "").lower()
    ]
    mp_login = [t for t in mp_tabs if _es_pestana_login_mp(t)]

    if mp_login:
        detalle = str(mp_login[0].get("url") or mp_login[0].get("title") or "")[:90]
        linea = (
            f"[WARN] Brave CDP ({ms:.0f} ms) -> pages={len(pages)} | mp_tabs={len(mp_tabs)} "
            f"| LOGIN VENCIDO ({detalle})"
        )
        return linea, f"Brave CDP muestra pestaña de Mercado Pago en pantalla de login ({detalle})"

    if len(mp_tabs) != 1:
        linea = f"[WARN] Brave CDP ({ms:.0f} ms) -> pages={len(pages)} | mp_tabs={len(mp_tabs)} (esperado: 1)"
        return linea, f"Brave CDP tiene {len(mp_tabs)} pestaña(s) de Mercado Pago (se espera exactamente 1)"

    titulo_mp = str(mp_tabs[0].get("title") or "").strip()[:60]
    linea = f"[OK] Brave CDP ({ms:.0f} ms) -> pages={len(pages)} | mp_tabs=1 ({titulo_mp or 'Mercado Pago'})"
    return linea, None


def _leer_ultima_linea_no_vacia(ruta: Path) -> str:
    try:
        lineas = ruta.read_text(encoding="utf-8", errors="replace").splitlines()
    except Exception as exc:
        return f"<error leyendo log: {exc}>"
    for ln in reversed(lineas):
        limpia = ln.strip()
        if limpia:
            return limpia[:160]
    return "<archivo vacío>"


def _encontrar_log_mas_reciente(
    logs_dir: Path,
    patrones: Sequence[str],
    *,
    fallback: Optional[Path] = None,
) -> Optional[Path]:
    candidatos: List[Path] = []
    if logs_dir.is_dir():
        for pat in patrones:
            candidatos.extend(p for p in logs_dir.glob(pat) if p.is_file())
    if candidatos:
        candidatos.sort(key=lambda p: (p.stat().st_mtime, p.name), reverse=True)
        return candidatos[0]
    if fallback is not None and fallback.is_file():
        return fallback
    return None


def resumir_logs_locales(
    logs_dir: Path,
    *,
    fallback_mp_log: Path = FALLBACK_MP_LOG,
) -> List[str]:
    salidas: List[str] = []
    especificaciones = [
        ("Santander", ("santander_sync_*.log",), None),
        ("Mercado Pago", ("*mp*.log",), fallback_mp_log),
    ]
    for etiqueta, patrones, fb in especificaciones:
        ruta = _encontrar_log_mas_reciente(logs_dir, patrones, fallback=fb)
        if ruta is None:
            salidas.append(f"[INFO] Log {etiqueta}: no encontrado en {logs_dir}")
            continue
        mtime_str = datetime.fromtimestamp(ruta.stat().st_mtime, tz=TZ_ART).strftime("%Y-%m-%d %H:%M ART")
        ultima = _leer_ultima_linea_no_vacia(ruta)
        salidas.append(f"[INFO] Log {etiqueta}: {ruta.name} ({mtime_str}) | {ultima}")
    return salidas


def ejecutar_chequeo(
    *,
    base_url: str = DEFAULT_BASE_URL,
    cdp_url: str = DEFAULT_CDP_URL,
    no_cdp: bool = False,
    logs_dir: Path = Path(DEFAULT_LOGS_DIR),
    fallback_mp_log: Path = FALLBACK_MP_LOG,
) -> Tuple[int, List[str], List[str]]:
    """Ejecuta todos los chequeos de solo lectura y devuelve (exit_code, lineas, problemas)."""
    lineas: List[str] = []
    problemas: List[str] = []

    for fn in (chequear_health, chequear_promos, chequear_combos):
        ln, err = fn(base_url)
        lineas.append(ln)
        if err:
            problemas.append(err)

    if no_cdp:
        lineas.append("[INFO] Brave CDP -> omitido (--no-cdp)")
    else:
        ln_cdp, err_cdp = chequear_brave_cdp(cdp_url)
        lineas.append(ln_cdp)
        if err_cdp:
            problemas.append(err_cdp)

    lineas.extend(resumir_logs_locales(logs_dir, fallback_mp_log=fallback_mp_log))

    if not problemas:
        lineas.append("[OK] Todo sano, cerrá la terminal.")
        return 0, lineas, problemas

    lineas.append(f"[REVISAR] Se detectaron {len(problemas)} punto(s):")
    for p in problemas:
        lineas.append(f"  - {p}")
    return 1, lineas, problemas


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Chequeo semanal 100% solo lectura de Radar Promociones."
    )
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL, help="URL base de la API en Render.")
    parser.add_argument("--cdp-url", default=DEFAULT_CDP_URL, help="URL de Brave CDP local.")
    parser.add_argument("--no-cdp", action="store_true", help="Omitir chequeo de Brave CDP local.")
    parser.add_argument("--logs-dir", default=DEFAULT_LOGS_DIR, help="Directorio de logs locales.")
    return parser.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)
    rc, lineas, _ = ejecutar_chequeo(
        base_url=args.base_url,
        cdp_url=args.cdp_url,
        no_cdp=bool(args.no_cdp),
        logs_dir=Path(args.logs_dir),
    )
    for ln in lineas:
        print(ln, flush=True)
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
