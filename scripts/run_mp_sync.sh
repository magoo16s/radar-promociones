#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.."

if ! curl -sf http://localhost:9222/json/list | grep -qi "mercadopago"; then
  echo "ERROR: No hay ninguna pestaña de mercadopago.com abierta en Brave CDP (localhost:9222)."
  exit 1
fi

set -a && source .env && set +a

echo "[1/2] Extrayendo beneficios de Mercado Pago via CDP..."
.venv/bin/python scripts/extract_mp_hub_cdp.py

echo "[2/2] Sincronizando con Turso..."
PYTHONPATH=. .venv/bin/python scripts/sync_mp_hub_turso.py --apply

echo "Listo."
