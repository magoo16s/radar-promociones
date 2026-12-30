#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

mkdir -p logs
LOG_FILE="logs/actualizar_lunes_$(date +%Y-%m-%d).log"

# Evita corridas superpuestas si una ejecución previa sigue activa
LOCKFILE="/tmp/radar-promos-lunes.lock"
exec 9>"$LOCKFILE"
if ! flock -n 9; then
  echo "=== $(date -Is) SKIP: ya hay una corrida de actualizar_lunes en curso ===" | tee -a "$LOG_FILE"
  exit 0
fi

exec > >(tee -a "$LOG_FILE") 2>&1
echo "=== Inicio actualizar_lunes: $(date -Is) ==="

if [ -f ".env" ]; then
  set -a
  # shellcheck disable=SC1091
  source ".env"
  set +a
fi

PYTHON_BIN="${SCRIPT_DIR}/.venv/bin/python"
if [ ! -x "$PYTHON_BIN" ]; then
  echo "ERROR: no se encontró intérprete ejecutable en ${PYTHON_BIN}" >&2
  exit 1
fi

RC=0
"$PYTHON_BIN" "${SCRIPT_DIR}/actualizar_promos_turso.py" "$@" || RC=$?

find logs -name "actualizar_lunes_*.log" -mtime +14 -delete 2>/dev/null || true
echo "=== Fin actualizar_lunes: $(date -Is) (exit=${RC}) ==="
exit "$RC"
