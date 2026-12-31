#!/usr/bin/env python3
"""
Bot bidireccional de Telegram (daemon long-polling) para Radar Promociones.

Seguridad:
  - Rechaza cualquier mensaje cuyo `chat.id` no coincida exactamente con `TELEGRAM_CHAT_ID`.
  - Reutiliza el cliente Turso existente y los guardrails de `actualizar_promos_turso.py`.

Comandos soportados:
  - /estado
  - /topes
  - /aprobar <id> <tope> [frecuencia]
  - /idea <texto>

Uso:
  .venv/bin/python scripts/telegram_commander.py
"""

from __future__ import annotations

import argparse
import json
import os
import signal
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import requests

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import actualizar_promos_turso as apt  # noqa: E402
from scripts import audit_and_curate_promos as auditor  # noqa: E402

HEALTH_URL = "https://radar-promociones.onrender.com/health"
DEFAULT_LOGS_DIR = ROOT_DIR / "logs"
DEFAULT_IDEAS_PATH = ROOT_DIR / "IDEAS.md"
DEFAULT_AUDIT_JSON = ROOT_DIR / "logs" / "audit_last.json"

DEFAULT_TMP_LOGS: Tuple[Path, ...] = (
    Path("/tmp/run_mp_sync.log"),
    Path("/tmp/run_santander_sync.log"),
    Path("/tmp/actualizar_lunes.log"),
)

POLL_TIMEOUT_SECONDS = 30
HTTP_TIMEOUT_SECONDS = 15

_STOP_REQUESTED = False


def _handle_stop_signal(signum: int, _frame: Any) -> None:
    global _STOP_REQUESTED
    _STOP_REQUESTED = True
    print(f"[INFO] Señal {signum} recibida; cerrando telegram_commander...", flush=True)


def es_chat_autorizado(chat_id: Any, allowed_chat_id: str) -> bool:
    if not allowed_chat_id:
        return False
    return str(chat_id).strip() == str(allowed_chat_id).strip()


def _ultimas_lineas_log(path: Path, n: int = 3) -> str:
    if not path.is_file():
        return "(no existe)"
    try:
        lineas = [
            ln.strip()
            for ln in path.read_text(encoding="utf-8", errors="replace").splitlines()
            if ln.strip()
        ]
    except Exception as exc:
        return f"(error leyendo: {exc})"
    if not lineas:
        return "(vacío)"
    return "\n  ".join(ln[:140] for ln in lineas[-n:])


def _resolver_log_mp(logs_dir: Path) -> Path:
    directo = logs_dir / "mp_sync.log"
    if directo.is_file():
        return directo
    candidatos = sorted(
        (p for p in logs_dir.glob("mp_sync_*.log") if p.is_file()),
        key=lambda p: (p.stat().st_mtime, p.name),
        reverse=True,
    )
    return candidatos[0] if candidatos else directo


def cmd_estado(
    *,
    health_url: str = HEALTH_URL,
    logs_dir: Path = DEFAULT_LOGS_DIR,
    tmp_logs: Sequence[Path] = DEFAULT_TMP_LOGS,
) -> str:
    # 1. /health en Render
    t0 = time.monotonic()
    try:
        r = requests.get(health_url, timeout=HTTP_TIMEOUT_SECONDS)
        ms = round((time.monotonic() - t0) * 1000.0)
        body_txt = r.text.strip()[:120]
        health_line = f"HTTP {r.status_code} ({ms} ms) · {body_txt}"
    except Exception as exc:
        health_line = f"ERROR ({type(exc).__name__}: {exc})"

    # 2. Conteos en Turso (reutilizando criterio unificado + pre-filtro en memoria)
    try:
        pendientes_rows, stats = auditor.consultar_promos_sin_tope(limit=None)
        con_pista = sum(1 for r in pendientes_rows if auditor.tiene_evidencia_potencial_tope(r)[0])
        sin_pista = len(pendientes_rows) - con_pista
        turso_lines = [
            f"• Activas: {stats['total_activas']}",
            f"• En revisión (en_revision=1): {stats['total_en_revision']}",
            f"• Sin tope NULL: {stats['total_sin_tope_null']}",
            f"• Tope=0 sin confirmar: {stats['total_tope_cero_sin_confirmar']} ([texto]={con_pista} · [sin pista]={sin_pista})",
            f"• Excluidas (tope=0): 'Sin tope'={stats['total_explicito_sin_tope']} · solo cuotas={stats['total_solo_cuotas']}",
        ]
    except Exception as exc:
        turso_lines = [f"• Error Turso: {type(exc).__name__}: {exc}"]

    # 3. Logs recientes en logs/ y /tmp
    mp_log = _resolver_log_mp(logs_dir)
    audit_log = logs_dir / "audit_cron.log"
    secciones_logs = [
        f"📝 {mp_log.name}:\n  {_ultimas_lineas_log(mp_log, n=2)}",
        f"📝 {audit_log.name}:\n  {_ultimas_lineas_log(audit_log, n=2)}",
    ]
    for tmp_path in tmp_logs:
        if tmp_path.is_file():
            secciones_logs.append(
                f"📝 {tmp_path}:\n  {_ultimas_lineas_log(tmp_path, n=2)}"
            )

    return "\n".join(
        [
            "📊 Estado Radar Promociones",
            f"• Render /health: {health_line}",
            *turso_lines,
            "",
            *secciones_logs,
        ]
    )


def _cargar_sugerencias_audit(audit_json_path: Path) -> Dict[int, Dict[str, Any]]:
    if not audit_json_path.is_file():
        return {}
    try:
        data = json.loads(audit_json_path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    out: Dict[int, Dict[str, Any]] = {}
    for item in data.get("sugerencias") or []:
        if isinstance(item, dict) and item.get("id") is not None:
            out[int(item["id"])] = item
    return out


def cmd_topes(*, audit_json_path: Path = DEFAULT_AUDIT_JSON) -> str:
    try:
        rows, stats = auditor.consultar_promos_sin_tope(limit=10)
    except Exception as exc:
        return f"❌ Error consultando Turso: {type(exc).__name__}: {exc}"

    sugerencias = _cargar_sugerencias_audit(audit_json_path)
    if not rows:
        return (
            "✅ No hay promos activas visibles pendientes de tope "
            f"(excluidas: 'Sin tope'={stats['total_explicito_sin_tope']}, "
            f"solo cuotas={stats['total_solo_cuotas']})."
        )

    lineas = [
        f"🧾 Últimas {len(rows)} promos activas pendientes de tope "
        f"(total={stats['total_pendientes']}: NULL={stats['total_sin_tope_null']}, "
        f"tope=0={stats['total_tope_cero_sin_confirmar']} · "
        f"solo cuotas excluidas={stats['total_solo_cuotas']}):"
    ]
    for r in rows:
        pid = int(r["id"])
        ent = str(r.get("entidad") or "").strip()
        com = str(r.get("comercio") or "").strip()[:45]
        pct = r.get("porcentaje") or 0
        tope_tag = "NULL" if r.get("tope_reintegro") is None else "0"
        tiene_pista, _ = auditor.tiene_evidencia_potencial_tope(r)
        pista_tag = "[texto]" if tiene_pista else "[sin pista]"
        linea = f"• #{pid} | {ent} · {com} ({pct}% · tope={tope_tag}) {pista_tag}"
        sug = sugerencias.get(pid)
        if sug and sug.get("tope_reintegro") is not None:
            monto_fmt = f"${int(sug['tope_reintegro']):,}".replace(",", ".")
            freq = f" {sug['frecuencia_tope']}" if sug.get("frecuencia_tope") else ""
            linea += f"\n   ↳ Sugerencia: {monto_fmt}{freq} -> /aprobar {pid} {int(sug['tope_reintegro'])}"
            if sug.get("frecuencia_tope"):
                linea += f" {sug['frecuencia_tope']}"
        lineas.append(linea)

    return "\n".join(lineas)


def cmd_aprobar(args_texto: str) -> str:
    partes = args_texto.strip().split()
    if len(partes) < 2:
        return "Uso: /aprobar <id> <tope> [frecuencia]\nEjemplo: /aprobar 1971 10000 Por semana"

    try:
        pid = int(partes[0])
        if pid <= 0:
            raise ValueError
    except ValueError:
        return f"❌ ID inválido: {partes[0]!r} (debe ser un entero positivo)."

    raw_tope = partes[1].replace("$", "").replace(".", "").replace(",", "")
    try:
        nuevo_tope = int(raw_tope)
        if nuevo_tope < 0:
            raise ValueError
    except ValueError:
        return f"❌ Tope inválido: {partes[1]!r} (debe ser un entero en pesos >= 0)."

    if nuevo_tope > 0:
        anom, motivo = apt.es_tope_anomalo(nuevo_tope)
        if anom:
            return f"❌ Tope rechazado por guardrail ({motivo}): {nuevo_tope}"

    frecuencia_raw = " ".join(partes[2:]).strip() if len(partes) > 2 else ""
    nueva_frec = auditor._normalizar_frecuencia(frecuencia_raw) or (frecuencia_raw if frecuencia_raw else None)

    try:
        res_sel = auditor.turso_exec(
            [
                {
                    "sql": """
                        SELECT id, entidad, comercio, tope_reintegro, frecuencia_tope,
                               COALESCE(en_revision, 0) AS en_revision, activa
                        FROM promociones
                        WHERE id = ?
                    """,
                    "args": [apt._turso_encode_arg(pid)],
                }
            ]
        )
    except Exception as exc:
        return f"❌ Error consultando promo #{pid} en Turso: {type(exc).__name__}: {exc}"

    rows = res_sel[0]["rows"] if res_sel and res_sel[0]["rows"] else []
    if not rows:
        return f"❌ No existe ninguna promo con ID #{pid} en Turso."

    actual = rows[0]
    tope_antes = actual.get("tope_reintegro")
    frec_antes = actual.get("frecuencia_tope")
    en_rev_antes = int(actual.get("en_revision") or 0)

    # Protección estricta: nunca sobrescribir filas que ya tienen tope_reintegro > 0 curado
    if tope_antes is not None:
        try:
            tope_antes_val = float(tope_antes)
        except (TypeError, ValueError):
            tope_antes_val = 0.0
        if tope_antes_val > 0:
            monto_actual_fmt = f"${int(round(tope_antes_val)):,}".replace(",", ".")
            return (
                f"⛔ Promo #{pid} ({actual.get('entidad')} · {actual.get('comercio')}) "
                f"ya tiene tope curado: {monto_actual_fmt} (frec={frec_antes!r}). "
                "No se sobrescribió para proteger datos curados."
            )

    frec_despues = nueva_frec if nueva_frec is not None else frec_antes
    now_str = datetime.now(auditor.TZ_ART).strftime("%d/%m/%Y %H:%M")

    if nueva_frec is not None:
        stmt_upd = {
            "sql": """
                UPDATE promociones
                SET tope_reintegro = ?,
                    frecuencia_tope = ?,
                    en_revision = 0,
                    ultima_actualizacion = ?
                WHERE id = ?
                  AND (tope_reintegro IS NULL OR tope_reintegro = 0)
            """,
            "args": [
                apt._turso_encode_arg(nuevo_tope),
                apt._turso_encode_arg(nueva_frec),
                apt._turso_encode_arg(now_str),
                apt._turso_encode_arg(pid),
            ],
        }
    else:
        stmt_upd = {
            "sql": """
                UPDATE promociones
                SET tope_reintegro = ?,
                    en_revision = 0,
                    ultima_actualizacion = ?
                WHERE id = ?
                  AND (tope_reintegro IS NULL OR tope_reintegro = 0)
            """,
            "args": [
                apt._turso_encode_arg(nuevo_tope),
                apt._turso_encode_arg(now_str),
                apt._turso_encode_arg(pid),
            ],
        }

    try:
        auditor.turso_exec([stmt_upd])
    except Exception as exc:
        return f"❌ Error actualizando promo #{pid} en Turso: {type(exc).__name__}: {exc}"

    refresh_line = ""
    if os.getenv("RENDER_REFRESH_URL", "").strip():
        ok_ref, detalle_ref = auditor.disparar_refresh_render()
        icono = "🔄" if ok_ref else "⏳"
        refresh_line = f"\n• Caché Render: {icono} {detalle_ref} (contemplar TTL/cold start)."

    return (
        f"✅ Promo #{pid} actualizada ({actual.get('entidad')} · {actual.get('comercio')})\n"
        f"• ANTES: tope={tope_antes}, frec={frec_antes!r}, en_revision={en_rev_antes}\n"
        f"• DESPUÉS: tope={nuevo_tope}, frec={frec_despues!r}, en_revision=0"
        f"{refresh_line}"
    )


def _estructurar_idea_con_ia(texto_idea: str) -> Tuple[Optional[Dict[str, str]], str]:
    schema_idea: Dict[str, Any] = {
        "type": "object",
        "properties": {
            "titulo": {"type": "string"},
            "problema": {"type": "string"},
            "mvp_tecnico": {"type": "string"},
            "impacto_db_api_app": {"type": "string"},
        },
        "required": ["titulo", "problema", "mvp_tecnico", "impacto_db_api_app"],
    }
    prompt = (
        "Sos arquitecto de producto e ingeniero full-stack de Radar Promociones "
        "(Turso SQLite + FastAPI en Render + app Expo React Native).\n"
        "Estructurá la siguiente idea en español rioplatense técnico, conciso y accionable.\n"
        "Devolvé EXCLUSIVAMENTE un JSON con las claves exactas:\n"
        "- titulo: título breve (<= 80 chars)\n"
        "- problema: qué dolor resuelve (1-2 frases)\n"
        "- mvp_tecnico: alcance mínimo verificable para implementar primero (2-3 frases)\n"
        "- impacto_db_api_app: impacto concreto en DB (Turso), API (FastAPI) y App (Expo)\n\n"
        f"IDEA DEL USUARIO:\n{texto_idea}"
    )
    raw, proveedor = auditor.llamar_ia_con_fallback(
        prompt,
        json_schema=schema_idea,
        max_tokens_claude=700,
    )
    if raw:
        limpio = raw.strip().replace("```json", "").replace("```", "").strip()
        try:
            data = json.loads(limpio)
            if isinstance(data, dict) and data.get("titulo"):
                return {
                    "titulo": str(data.get("titulo") or "").strip(),
                    "problema": str(data.get("problema") or "").strip(),
                    "mvp_tecnico": str(data.get("mvp_tecnico") or "").strip(),
                    "impacto_db_api_app": str(data.get("impacto_db_api_app") or "").strip(),
                }, proveedor
        except json.JSONDecodeError:
            pass
    return None, proveedor


def cmd_idea(texto_idea: str, *, ideas_path: Path = DEFAULT_IDEAS_PATH) -> str:
    limpio = texto_idea.strip()
    if not limpio:
        return "Uso: /idea <descripción de la idea>"

    if not auditor.ia_disponible():
        return (
            "⚠️ No hay API keys de IA configuradas para estructurar la idea.\n"
            "Agregá en ~/agente-promos/.env al menos una de estas variables:\n"
            "• GEMINI_API_KEY=<tu_clave_gemini>\n"
            "• ANTHROPIC_API_KEY=<tu_clave_anthropic>\n"
            "Luego reiniciá el servicio: sudo systemctl restart radar-telegram-bot.service"
        )

    est, proveedor = _estructurar_idea_con_ia(limpio)
    if est is None:
        return (
            "⚠️ Falló la llamada a Gemini y al fallback de Claude al estructurar la idea. "
            "Probá de nuevo en unos segundos o revisá las cuotas de las API keys."
        )

    fecha_str = datetime.now(auditor.TZ_ART).strftime("%Y-%m-%d %H:%M ART")
    bloque = (
        f"\n## [{fecha_str}] {est['titulo']}\n\n"
        f"- **Idea original:** {limpio}\n"
        f"- **Problema:** {est['problema']}\n"
        f"- **MVP técnico:** {est['mvp_tecnico']}\n"
        f"- **Impacto en DB/API/App:** {est['impacto_db_api_app']}\n"
        f"- **Procesado por:** `{proveedor}`\n"
    )
    if not ideas_path.exists():
        ideas_path.write_text("# Radar Promociones — Backlog de Ideas\n" + bloque, encoding="utf-8")
    else:
        with ideas_path.open("a", encoding="utf-8") as fh:
            fh.write(bloque)

    return (
        f"💡 Idea guardada en {ideas_path.name} ({proveedor})\n"
        f"• Título: {est['titulo']}\n"
        f"• Problema: {est['problema']}\n"
        f"• MVP: {est['mvp_tecnico']}\n"
        f"• Impacto: {est['impacto_db_api_app']}"
    )


def despachar_comando(
    texto: str,
    *,
    health_url: str = HEALTH_URL,
    logs_dir: Path = DEFAULT_LOGS_DIR,
    tmp_logs: Sequence[Path] = DEFAULT_TMP_LOGS,
    audit_json_path: Path = DEFAULT_AUDIT_JSON,
    ideas_path: Path = DEFAULT_IDEAS_PATH,
) -> Optional[str]:
    limpio = (texto or "").strip()
    if not limpio.startswith("/"):
        return None

    partes = limpio.split(None, 1)
    cmd = partes[0].split("@", 1)[0].lower()
    resto = partes[1] if len(partes) > 1 else ""

    if cmd == "/estado":
        return cmd_estado(health_url=health_url, logs_dir=logs_dir, tmp_logs=tmp_logs)
    if cmd == "/topes":
        return cmd_topes(audit_json_path=audit_json_path)
    if cmd == "/aprobar":
        return cmd_aprobar(resto)
    if cmd == "/idea":
        return cmd_idea(resto, ideas_path=ideas_path)
    if cmd in ("/start", "/help", "/ayuda"):
        return (
            "🤖 Comandos disponibles:\n"
            "• /estado — salud Render, conteos Turso y últimos logs (logs/ y /tmp)\n"
            "• /topes — últimas 10 promos activas pendientes de tope + sugerencias\n"
            "• /aprobar <id> <tope> [frecuencia] — aprobar tope (NULL o 0) manteniendo en_revision=0\n"
            "• /idea <texto> — estructurar idea con IA y guardarla en IDEAS.md"
        )
    return "Comando no reconocido. Usá /estado, /topes, /aprobar <id> <tope> [frecuencia] o /idea <texto>."


def _enviar_mensaje_tg(session: requests.Session, token: str, chat_id: str, texto: str) -> None:
    try:
        session.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            json={
                "chat_id": chat_id,
                "text": texto[:3900],
                "disable_web_page_preview": True,
            },
            timeout=HTTP_TIMEOUT_SECONDS,
        )
    except Exception as exc:
        print(f"[WARN] Error enviando respuesta Telegram: {exc}", flush=True)


def procesar_update(
    update: Dict[str, Any],
    *,
    allowed_chat_id: str,
    token: str,
    session: requests.Session,
    health_url: str = HEALTH_URL,
    logs_dir: Path = DEFAULT_LOGS_DIR,
    tmp_logs: Sequence[Path] = DEFAULT_TMP_LOGS,
    audit_json_path: Path = DEFAULT_AUDIT_JSON,
    ideas_path: Path = DEFAULT_IDEAS_PATH,
) -> bool:
    msg = update.get("message") or update.get("edited_message")
    if not isinstance(msg, dict):
        return False
    chat = msg.get("chat") or {}
    chat_id = chat.get("id")
    if not es_chat_autorizado(chat_id, allowed_chat_id):
        print(f"[WARN] Mensaje rechazado de chat.id no autorizado: {chat_id!r}", flush=True)
        return False

    texto = str(msg.get("text") or "").strip()
    if not texto:
        return False

    respuesta = despachar_comando(
        texto,
        health_url=health_url,
        logs_dir=logs_dir,
        tmp_logs=tmp_logs,
        audit_json_path=audit_json_path,
        ideas_path=ideas_path,
    )
    if respuesta:
        _enviar_mensaje_tg(session, token, str(allowed_chat_id), respuesta)
        return True
    return False


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Daemon long-polling bidireccional de Telegram para Radar Promociones.")
    parser.add_argument("--poll-timeout", type=int, default=POLL_TIMEOUT_SECONDS, help="Timeout de long-polling en segundos.")
    parser.add_argument("--once", action="store_true", help="Procesa un solo ciclo de getUpdates y termina.")
    return parser.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)
    auditor.load_dotenv(ROOT_DIR / ".env")

    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    allowed_chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not token or not allowed_chat_id:
        print("[ERROR] Faltan TELEGRAM_BOT_TOKEN o TELEGRAM_CHAT_ID en .env / entorno.", flush=True)
        return 1

    signal.signal(signal.SIGINT, _handle_stop_signal)
    signal.signal(signal.SIGTERM, _handle_stop_signal)

    session = requests.Session()
    offset: Optional[int] = None
    print(f"[INFO] telegram_commander iniciado (chat autorizado={allowed_chat_id}).", flush=True)

    while not _STOP_REQUESTED:
        params: Dict[str, Any] = {
            "timeout": max(1, int(args.poll_timeout)),
            "allowed_updates": json.dumps(["message"]),
        }
        if offset is not None:
            params["offset"] = offset
        try:
            resp = session.get(
                f"https://api.telegram.org/bot{token}/getUpdates",
                params=params,
                timeout=max(10, int(args.poll_timeout) + 10),
            )
            resp.raise_for_status()
            payload = resp.json()
            if not payload.get("ok"):
                print(f"[WARN] Telegram getUpdates no ok: {payload}", flush=True)
                time.sleep(3)
                continue
            for upd in payload.get("result") or []:
                uid = int(upd.get("update_id") or 0)
                offset = uid + 1
                procesar_update(
                    upd,
                    allowed_chat_id=allowed_chat_id,
                    token=token,
                    session=session,
                )
        except requests.RequestException as exc:
            print(f"[WARN] Error de red en getUpdates: {exc}", flush=True)
            if not args.once:
                time.sleep(5)
        except Exception as exc:
            print(f"[WARN] Error inesperado en loop: {type(exc).__name__}: {exc}", flush=True)
            if not args.once:
                time.sleep(5)

        if args.once:
            break

    session.close()
    print("[INFO] telegram_commander detenido.", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
