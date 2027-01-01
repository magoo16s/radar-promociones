#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.."
mkdir -p logs
LOG_FILE="logs/mp_sync_$(date +%Y-%m-%d).log"

# shellcheck disable=SC1091
source "scripts/_net_helpers.sh"

exec > >(tee -a "$LOG_FILE") 2>&1
echo "=== Inicio MP Sync: $(date '+%Y-%m-%d %H:%M:%S') ==="

cargar_env_seguro ".env"

notify_tg() {
  local msg="$1"
  if [[ -z "${TELEGRAM_BOT_TOKEN:-}" || -z "${TELEGRAM_CHAT_ID:-}" ]]; then
    return 0
  fi
  local max_intentos="${TG_NOTIFY_MAX_ATTEMPTS:-3}"
  local delay_sec="${TG_NOTIFY_DELAY_SECONDS:-5}"
  local intento=1
  while [[ "$intento" -le "$max_intentos" ]]; do
    if curl -s --max-time 10 -X POST "https://api.telegram.org/bot${TELEGRAM_BOT_TOKEN}/sendMessage" \
      -d chat_id="${TELEGRAM_CHAT_ID}" \
      --data-urlencode "text=${msg}" >/dev/null 2>&1; then
      return 0
    fi
    if [[ "$intento" -lt "$max_intentos" ]]; then
      sleep "$delay_sec"
    fi
    intento=$((intento + 1))
  done
  echo "[WARN] No se pudo enviar notificación a Telegram tras ${max_intentos} intentos." >&2
  return 0
}

TURSO_HOST="$(extraer_host_url "${TURSO_DATABASE_URL:-}")"
if ! esperar_conectividad_dns "www.mercadopago.com.ar" "$TURSO_HOST"; then
  notify_tg "⚠️ MP Sync falló por corte de DNS/red antes de iniciar. Revisar $LOG_FILE"
  exit 1
fi

if ! curl -sf http://localhost:9222/json/list | grep -qi "mercadopago"; then
  echo "ERROR: No hay pestaña de mercadopago.com abierta en Brave CDP (9222)."
  notify_tg "⚠️ MP Sync falló: no hay pestaña de Mercado Pago en Brave CDP (9222)."
  exit 1
fi

echo "[1/3] Extrayendo beneficios de Mercado Pago via CDP..."
if ! .venv/bin/python scripts/extract_mp_hub_cdp.py; then
  notify_tg "⚠️ MP Sync falló en extract_mp_hub_cdp.py. Revisar $LOG_FILE"
  exit 1
fi

echo "[2/3] Sincronizando con Turso..."
if ! PYTHONPATH=. .venv/bin/python scripts/sync_mp_hub_turso.py --apply; then
  notify_tg "⚠️ MP Sync falló en sync_mp_hub_turso.py. Revisar $LOG_FILE"
  exit 1
fi

echo "[3/3] Sanitizando invariantes en Turso..."
if ! .venv/bin/python scripts/sanitizar_invariantes.py --apply; then
  notify_tg "⚠️ MP Sync falló en sanitizar_invariantes.py. Revisar $LOG_FILE"
  exit 1
fi

find logs -name "mp_sync_*.log" -mtime +14 -delete 2>/dev/null || true
echo "=== Fin MP Sync OK: $(date '+%Y-%m-%d %H:%M:%S') ==="
