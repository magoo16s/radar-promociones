#!/usr/bin/env bash
set -uo pipefail

JOB_NAME="${1:?Falta nombre del job}"
LOG_FILE="${2:?Falta ruta de log}"
shift 2

# Cargar variables del proyecto si existen (ajustá los nombres si en tu .env difieren)
ENV_FILE="/home/magoo16s/agente-promos/.env"
if [ -f "$ENV_FILE" ]; then
  set -a
  # shellcheck disable=SC1090
  source "$ENV_FILE"
  set +a
fi

TG_TOKEN="${TELEGRAM_BOT_TOKEN:-}"
TG_CHAT_ID="${TELEGRAM_CHAT_ID:-}"

# Ejecutar el comando y capturar salida en el log
echo "=== $(date -Is) START: ${JOB_NAME} ===" >> "$LOG_FILE"
"$@" >> "$LOG_FILE" 2>&1
RC=$?
echo "=== $(date -Is) END: ${JOB_NAME} (exit=${RC}) ===" >> "$LOG_FILE"

if [ "$RC" -ne 0 ] && [ -n "$TG_TOKEN" ] && [ -n "$TG_CHAT_ID" ]; then
  TAIL_OUT="$(tail -n 15 "$LOG_FILE" | sed 's/[<>&]//g')"
  MSG="❌ Falló cron: ${JOB_NAME} (exit ${RC})
Host: $(hostname)
Log: ${LOG_FILE}

${TAIL_OUT}"

  curl -sS --max-time 10 -X POST "https://api.telegram.org/bot${TG_TOKEN}/sendMessage" \
    -d "chat_id=${TG_CHAT_ID}" \
    --data-urlencode "text=${MSG}" > /dev/null || true
fi

exit "$RC"
