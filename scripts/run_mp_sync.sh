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

echo "[1/5] Extrayendo beneficios de Mercado Pago via CDP..."
if ! .venv/bin/python scripts/extract_mp_hub_cdp.py; then
  notify_tg "⚠️ MP Sync falló en extract_mp_hub_cdp.py. Revisar $LOG_FILE"
  exit 1
fi

echo "[2/5] Sincronizando Mercado Pago con Turso..."
if ! PYTHONPATH=. .venv/bin/python scripts/sync_mp_hub_turso.py --apply; then
  notify_tg "⚠️ MP Sync falló en sync_mp_hub_turso.py. Revisar $LOG_FILE"
  exit 1
fi

echo "[3/5] Capturando y sincronizando Naranja X (aspects)..."
if .venv/bin/python scripts/capture_naranjax_aspects_cdp.py && \
   .venv/bin/python scripts/sync_naranjax_hub_turso.py --apply; then
  echo "[OK] Naranja X actualizado."
else
  echo "[WARN] Naranja X falló; se continúa con sanitizador y refresh." >&2
  notify_tg "⚠️ Naranja X Sync falló dentro de run_mp_sync.sh. Revisar $LOG_FILE"
fi

echo "[4/5] Sanitizando invariantes en Turso..."
if ! .venv/bin/python scripts/sanitizar_invariantes.py --apply; then
  notify_tg "⚠️ MP Sync falló en sanitizar_invariantes.py. Revisar $LOG_FILE"
  exit 1
fi

echo "[5/5] Refrescando caché en Render..."
if [[ -n "${RENDER_REFRESH_URL:-}" ]]; then
  if HTTP_CODE=$(curl -s -o /dev/null -w "%{http_code}" --max-time 30 -X POST "$RENDER_REFRESH_URL"); then
    echo "Refresh Render HTTP ${HTTP_CODE}"
  else
    echo "[WARN] Error al invocar RENDER_REFRESH_URL." >&2
  fi
else
  echo "[WARN] RENDER_REFRESH_URL no definida; se omite refresh." >&2
fi

find logs -name "mp_sync_*.log" -mtime +14 -delete 2>/dev/null || true
echo "=== Fin MP Sync OK: $(date '+%Y-%m-%d %H:%M:%S') ==="
