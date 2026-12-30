#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.."
mkdir -p logs
LOG_FILE="logs/santander_sync_$(date +%Y-%m-%d).log"

exec > >(tee -a "$LOG_FILE") 2>&1
echo "=== Inicio Santander Sync: $(date '+%Y-%m-%d %H:%M:%S') ==="

if [[ -f .env ]]; then
  set -a
  # shellcheck disable=SC1091
  source .env
  set +a
fi

DRY_RUN=0
EXTRA_ARGS=()
for arg in "$@"; do
  if [[ "$arg" == "--dry-run" ]]; then
    DRY_RUN=1
  else
    EXTRA_ARGS+=("$arg")
  fi
done

if [[ "$DRY_RUN" -eq 1 ]]; then
  echo "[1/1] Ejecutando sync_santander_turso.py en modo DRY-RUN (--scope core)..."
  .venv/bin/python -u scripts/sync_santander_turso.py "${EXTRA_ARGS[@]}"
  echo "DRY-RUN completado (se omite POST /cache/clear)."
else
  echo "[1/2] Sincronizando Banco Santander (BFF JSON) hacia Turso (--apply)..."
  .venv/bin/python -u scripts/sync_santander_turso.py --apply "${EXTRA_ARGS[@]}"

  echo "[2/2] Invalidando caché de Render (POST /cache/clear)..."
  BASE_URL="${RADAR_BASE_URL:-https://radar-promociones.onrender.com}"
  CLEAR_URL="${BASE_URL%/}/cache/clear"
  TOKEN="${ADMIN_SECRET:-${CACHE_REFRESH_TOKEN:-}}"
  if [[ -z "$TOKEN" ]]; then
    echo "ERROR: Falta ADMIN_SECRET (o CACHE_REFRESH_TOKEN) para invalidar caché en Render."
    exit 1
  fi

  HTTP_CODE="000"
  RESP_TMP="$(mktemp)"
  trap 'rm -f "$RESP_TMP"' EXIT

  for intento in 1 2 3; do
    HTTP_CODE=$(curl -sS -o "$RESP_TMP" -w "%{http_code}" \
      --max-time 45 -X POST "$CLEAR_URL" \
      -H "X-Admin-Secret: ${TOKEN}" \
      -H "Authorization: Bearer ${TOKEN}" || echo "000")
    echo "POST /cache/clear intento ${intento} -> HTTP ${HTTP_CODE}"
    if [[ "$HTTP_CODE" -ge 200 && "$HTTP_CODE" -lt 300 ]]; then
      break
    fi
    if [[ "$intento" -lt 3 ]]; then
      sleep 8
    fi
  done

  if [[ "$HTTP_CODE" -lt 200 || "$HTTP_CODE" -ge 300 ]]; then
    echo "ERROR: Falló POST /cache/clear en Render (HTTP ${HTTP_CODE})."
    cat "$RESP_TMP" || true
    exit 1
  fi
fi

find logs -name "santander_sync_*.log" -mtime +14 -delete 2>/dev/null || true
echo "=== Fin Santander Sync OK: $(date '+%Y-%m-%d %H:%M:%S') ==="
