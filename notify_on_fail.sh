#!/usr/bin/env bash
set -uo pipefail

JOB_NAME="${1:?Falta nombre del job}"
LOG_FILE="${2:?Falta ruta de log}"
shift 2

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ENV_FILE="${SCRIPT_DIR}/.env"
if [[ -f "${SCRIPT_DIR}/scripts/_net_helpers.sh" ]]; then
  # shellcheck disable=SC1091
  source "${SCRIPT_DIR}/scripts/_net_helpers.sh"
  cargar_env_seguro "$ENV_FILE"
elif [[ -f "$ENV_FILE" ]]; then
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

  TG_MAX_ATTEMPTS="${TG_NOTIFY_MAX_ATTEMPTS:-3}"
  TG_DELAY_SEC="${TG_NOTIFY_DELAY_SECONDS:-5}"
  tg_intento=1
  tg_ok=0
  tg_rc=0
  while [ "$tg_intento" -le "$TG_MAX_ATTEMPTS" ]; do
    curl -s --max-time 10 -X POST "https://api.telegram.org/bot${TG_TOKEN}/sendMessage" \
      -d "chat_id=${TG_CHAT_ID}" \
      --data-urlencode "text=${MSG}" >/dev/null 2>&1
    tg_rc=$?
    if [ "$tg_rc" -eq 0 ]; then
      tg_ok=1
      break
    fi
    # Reintentar ante fallos de DNS/red/timeout (curl 6, 7, 28, etc.) sin loguear el token
    if [ "$tg_intento" -lt "$TG_MAX_ATTEMPTS" ]; then
      sleep "$TG_DELAY_SEC"
    fi
    tg_intento=$((tg_intento + 1))
  done

  if [ "$tg_ok" -ne 1 ]; then
    echo "=== $(date -Is) WARN: notify_on_fail no pudo enviar alerta Telegram tras ${TG_MAX_ATTEMPTS} intentos (curl exit=${tg_rc}) ===" >> "$LOG_FILE"
  fi
fi

exit "$RC"
