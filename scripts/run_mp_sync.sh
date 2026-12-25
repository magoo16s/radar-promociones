#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.."
mkdir -p logs
LOG_FILE="logs/mp_sync_$(date +%Y-%m-%d).log"

exec > >(tee -a "$LOG_FILE") 2>&1
echo "=== Inicio MP Sync: $(date '+%Y-%m-%d %H:%M:%S') ==="

set -a && source .env && set +a

notify_tg() {
  local msg="$1"
  if [[ -n "${TELEGRAM_BOT_TOKEN:-}" && -n "${TELEGRAM_CHAT_ID:-}" ]]; then
    curl -sS -X POST "https://api.telegram.org/bot${TELEGRAM_BOT_TOKEN}/sendMessage" \
      -d chat_id="${TELEGRAM_CHAT_ID}" \
      -d text="$msg" >/dev/null || true
  fi
}

if ! curl -sf http://localhost:9222/json/list | grep -qi "mercadopago"; then
  echo "ERROR: No hay pestaña de mercadopago.com abierta en Brave CDP (9222)."
  notify_tg "⚠️ MP Sync falló: no hay pestaña de Mercado Pago en Brave CDP (9222)."
  exit 1
fi

echo "[1/2] Extrayendo beneficios de Mercado Pago via CDP..."
if ! .venv/bin/python scripts/extract_mp_hub_cdp.py; then
  notify_tg "⚠️ MP Sync falló en extract_mp_hub_cdp.py. Revisar $LOG_FILE"
  exit 1
fi

echo "[2/2] Sincronizando con Turso..."
if ! PYTHONPATH=. .venv/bin/python scripts/sync_mp_hub_turso.py --apply; then
  notify_tg "⚠️ MP Sync falló en sync_mp_hub_turso.py. Revisar $LOG_FILE"
  exit 1
fi

find logs -name "mp_sync_*.log" -mtime +14 -delete 2>/dev/null || true
echo "=== Fin MP Sync OK: $(date '+%Y-%m-%d %H:%M:%S') ==="
