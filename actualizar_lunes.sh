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

# shellcheck disable=SC1091
source "${SCRIPT_DIR}/scripts/_net_helpers.sh"

exec > >(tee -a "$LOG_FILE") 2>&1
echo "=== Inicio actualizar_lunes: $(date -Is) ==="

cargar_env_seguro ".env"

PYTHON_BIN="${SCRIPT_DIR}/.venv/bin/python"
if [ ! -x "$PYTHON_BIN" ]; then
  echo "ERROR: no se encontró intérprete ejecutable en ${PYTHON_BIN}" >&2
  exit 1
fi

RC=0
"$PYTHON_BIN" "${SCRIPT_DIR}/actualizar_promos_turso.py" "$@" || RC=$?

if [ "$RC" -eq 0 ]; then
  echo "=== Enriqueciendo topes nuevos de Banco Galicia y MODO (best-effort) ==="
  ENRICH_RC=0
  "$PYTHON_BIN" "${SCRIPT_DIR}/scripts/enrich_galicia_modo_topes.py" --apply --workers 3 || ENRICH_RC=$?
  if [ "$ENRICH_RC" -ne 0 ]; then
    echo "[WARN] enrich_galicia_modo_topes.py devolvió exit=${ENRICH_RC} (best-effort; no aborta actualizar_lunes)."
  fi

  echo "=== Sanitizando invariantes en Turso ==="
  SAN_RC=0
  "$PYTHON_BIN" "${SCRIPT_DIR}/scripts/sanitizar_invariantes.py" --apply || SAN_RC=$?
  if [ "$SAN_RC" -ne 0 ]; then
    echo "[WARN] sanitizar_invariantes.py devolvió exit=${SAN_RC}."
  fi
fi

find logs -name "actualizar_lunes_*.log" -mtime +14 -delete 2>/dev/null || true
echo "=== Fin actualizar_lunes: $(date -Is) (exit=${RC}) ==="
exit "$RC"
