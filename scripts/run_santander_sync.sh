#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.."
mkdir -p logs
LOG_FILE="logs/santander_sync_$(date +%Y-%m-%d).log"

# shellcheck disable=SC1091
source "scripts/_net_helpers.sh"

exec > >(tee -a "$LOG_FILE") 2>&1
echo "=== Inicio Santander Sync: $(date '+%Y-%m-%d %H:%M:%S') ==="

cargar_env_seguro ".env"

DRY_RUN=0
ONLY_REFRESH=0
EXTRA_ARGS=()
for arg in "$@"; do
  if [[ "$arg" == "--dry-run" ]]; then
    DRY_RUN=1
  elif [[ "$arg" == "--only-refresh" ]]; then
    ONLY_REFRESH=1
  else
    EXTRA_ARGS+=("$arg")
  fi
done

refrescar_cache_render() {
  local max_intentos="${RENDER_REFRESH_MAX_ATTEMPTS:-3}"
  local delay_sec="${RENDER_REFRESH_DELAY_SECONDS:-8}"
  local intento=1

  if [[ -n "${RENDER_REFRESH_URL:-}" ]]; then
    while [[ "$intento" -le "$max_intentos" ]]; do
      if .venv/bin/python - <<'PY'
import sys
from scripts.audit_and_curate_promos import disparar_refresh_render

ok, detalle = disparar_refresh_render(timeout=45.0)
print(detalle, flush=True)
sys.exit(0 if ok else 1)
PY
      then
        return 0
      fi
      echo "[WARN] Refresh caché Render intento ${intento}/${max_intentos} falló."
      if [[ "$intento" -lt "$max_intentos" ]]; then
        sleep "$delay_sec"
      fi
      intento=$((intento + 1))
    done
    echo "ERROR: Falló la invalidación de caché en Render tras ${max_intentos} intentos (RENDER_REFRESH_URL)." >&2
    return 1
  fi

  # Fallback únicamente si RENDER_REFRESH_URL no está definida
  local base_url="${RADAR_BASE_URL:-https://radar-promociones.onrender.com}"
  local clear_url="${base_url%/}/cache/clear"
  local token="${ADMIN_SECRET:-${CACHE_REFRESH_TOKEN:-}}"
  if [[ -z "$token" ]]; then
    echo "ERROR: Falta RENDER_REFRESH_URL (y tampoco hay ADMIN_SECRET ni CACHE_REFRESH_TOKEN) para invalidar caché en Render." >&2
    return 1
  fi

  local http_code="000"
  local resp_tmp
  resp_tmp="$(mktemp)"
  # shellcheck disable=SC2064
  trap "rm -f '$resp_tmp'" RETURN

  while [[ "$intento" -le "$max_intentos" ]]; do
    http_code=$(curl -s -o "$resp_tmp" -w "%{http_code}" \
      --max-time 45 -X POST "$clear_url" \
      -H "X-Admin-Secret: ${token}" \
      -H "Authorization: Bearer ${token}" 2>/dev/null || echo "000")
    echo "POST /cache/clear intento ${intento}/${max_intentos} -> HTTP ${http_code}"
    if [[ "$http_code" -ge 200 && "$http_code" -lt 300 ]]; then
      return 0
    fi
    if [[ "$intento" -lt "$max_intentos" ]]; then
      sleep "$delay_sec"
    fi
    intento=$((intento + 1))
  done

  echo "ERROR: Falló POST /cache/clear en Render (HTTP ${http_code})." >&2
  return 1
}

TURSO_HOST="$(extraer_host_url "${TURSO_DATABASE_URL:-}")"
RENDER_HOST="$(extraer_host_url "${RENDER_REFRESH_URL:-${RADAR_BASE_URL:-https://radar-promociones.onrender.com}}")"

if [[ "$ONLY_REFRESH" -eq 1 ]]; then
  echo "[1/1] Invalidando caché de Render (--only-refresh)..."
  esperar_conectividad_dns "${RENDER_HOST:-radar-promociones.onrender.com}"
  refrescar_cache_render
elif [[ "$DRY_RUN" -eq 1 ]]; then
  esperar_conectividad_dns "www.santander.com.ar" "$TURSO_HOST"
  echo "[1/1] Ejecutando sync_santander_turso.py en modo DRY-RUN (--scope core)..."
  .venv/bin/python -u scripts/sync_santander_turso.py "${EXTRA_ARGS[@]}"
  echo "DRY-RUN completado (se omite invalidación de caché Render)."
else
  esperar_conectividad_dns "www.santander.com.ar" "$TURSO_HOST"
  echo "[1/3] Sincronizando Banco Santander (BFF JSON) hacia Turso (--apply)..."
  .venv/bin/python -u scripts/sync_santander_turso.py --apply "${EXTRA_ARGS[@]}"

  echo "[2/3] Sanitizando invariantes en Turso..."
  .venv/bin/python -u scripts/sanitizar_invariantes.py --apply

  echo "[3/3] Invalidando caché de Render..."
  refrescar_cache_render
fi

find logs -name "santander_sync_*.log" -mtime +14 -delete 2>/dev/null || true
echo "=== Fin Santander Sync OK: $(date '+%Y-%m-%d %H:%M:%S') ==="
