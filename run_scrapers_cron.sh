#!/usr/bin/env bash
set -euo pipefail

# Evita corridas superpuestas si el cron anterior sigue activo
LOCKFILE="/tmp/radar-promos-cron.lock"
exec 9>"$LOCKFILE"
if ! flock -n 9; then
  echo "$(date -Is) SKIP: ya hay una corrida en curso"
  exit 0
fi

# Entorno mínimo necesario para Wayland/GUI desde cron en Zorin OS
export XDG_RUNTIME_DIR="/run/user/$(id -u)"
if [ -S "${XDG_RUNTIME_DIR}/wayland-0" ]; then
  export WAYLAND_DISPLAY="wayland-0"
fi
export DISPLAY="${DISPLAY:-:0}"

cd /home/magoo16s/agente-promos

# 1. Asegura instancia única de brave-mp-cdp en 127.0.0.1:9222
/home/magoo16s/agente-promos/start_brave_cdp.sh

# 2. Ejemplo: corré tus scrapers usando el .venv del proyecto
# /home/magoo16s/agente-promos/.venv/bin/python scripts/tu_scraper.py
