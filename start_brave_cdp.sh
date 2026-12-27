#!/usr/bin/env bash
set -euo pipefail

HOST="127.0.0.1"
PORT="9222"
USER_DATA_DIR="/home/magoo16s/.config/brave-mp-cdp"
LOG_FILE="/tmp/brave-mp-cdp.log"
START_URL="https://www.mercadopago.com.ar/dt/benefits/v1/hub?page=hub&touchpoint=dt-benefits-frontend&touchpointDetail=unknown"
BRAVE_BIN="/usr/bin/brave-origin-stable"

# 1. Si ya responde CDP en 127.0.0.1:9222, no duplicar
if curl -sf --max-time 2 "http://${HOST}:${PORT}/json/version" > /dev/null 2>&1; then
  echo "OK: CDP ya esta activo en http://${HOST}:${PORT}"
  exit 0
fi

# 2. Si hay otro Brave con el flag de puerto 9222 o el mismo perfil, cerrarlo
if pgrep -f "brave.*(--remote-debugging-port=${PORT}|brave-mp-cdp)" > /dev/null 2>&1; then
  echo "Cerrando instancia previa de Brave CDP..."
  pkill -f "brave.*(--remote-debugging-port=${PORT}|brave-mp-cdp)" || true
  sleep 2
fi

# 3. Lanzar brave-mp-cdp fijo en IPv4
nohup "${BRAVE_BIN}" \
  --user-data-dir="${USER_DATA_DIR}" \
  --remote-debugging-address="${HOST}" \
  --remote-debugging-port="${PORT}" \
  --remote-allow-origins=* \
  --no-first-run \
  --no-default-browser-check \
  --restore-last-session=false \
  "${START_URL}" \
  > "${LOG_FILE}" 2>&1 &

# 4. Esperar a que responda CDP (hasta ~10s)
for i in $(seq 1 10); do
  if curl -sf --max-time 1 "http://${HOST}:${PORT}/json/version" > /dev/null 2>&1; then
    echo "OK: brave-mp-cdp iniciado en http://${HOST}:${PORT} (log: ${LOG_FILE})"
    exit 0
  fi
  sleep 1
done

echo "ERROR: brave-mp-cdp no respondio en http://${HOST}:${PORT}. Revisa ${LOG_FILE}" >&2
exit 1
