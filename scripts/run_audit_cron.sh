#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.."
mkdir -p logs

LOG_FILE="logs/audit_cron.log"

# Activar entorno virtual del repositorio
# shellcheck disable=SC1091
source .venv/bin/activate

# Ejecutar en dry-run (--limit 25) registrando en logs/audit_cron.log y disparando notify_on_fail.sh si falla
exec ./notify_on_fail.sh "audit_and_curate_promos" "$LOG_FILE" \
  .venv/bin/python scripts/audit_and_curate_promos.py --dry-run --limit 25
