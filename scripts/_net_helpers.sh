#!/usr/bin/env bash
# Helpers reutilizables para scripts de cron (carga segura de .env y pre-check DNS/TCP).
# No imprime ni loguea valores de secretos ni URLs completas con tokens.

cargar_env_seguro() {
  local env_file="${1:-.env}"
  [[ -f "$env_file" ]] || return 0

  local line key val
  while IFS= read -r line || [[ -n "$line" ]]; do
    # Quitar CR de archivos CRLF y espacios iniciales/finales
    line="${line%$'\r'}"
    [[ "$line" =~ ^[[:space:]]*$ ]] && continue
    [[ "$line" =~ ^[[:space:]]*# ]] && continue
    [[ "$line" == *"="* ]] || continue

    key="${line%%=*}"
    val="${line#*=}"

    # Trim espacios en key y val
    key="${key#"${key%%[![:space:]]*}"}"
    key="${key%"${key##*[![:space:]]}"}"
    val="${val#"${val%%[![:space:]]*}"}"
    val="${val%"${val##*[![:space:]]}"}"

    # Validar nombre de variable POSIX para no ejecutar expresiones arbitrarias
    if [[ ! "$key" =~ ^[A-Za-z_][A-Za-z0-9_]*$ ]]; then
      continue
    fi

    # Remover comillas simples o dobles envolventes exactas
    if [[ "${#val}" -ge 2 ]]; then
      if [[ "${val:0:1}" == '"' && "${val: -1}" == '"' ]]; then
        val="${val:1:${#val}-2}"
      elif [[ "${val:0:1}" == "'" && "${val: -1}" == "'" ]]; then
        val="${val:1:${#val}-2}"
      fi
    fi

    export "${key}=${val}"
  done < "$env_file"
}

extraer_host_url() {
  local raw="${1:-}"
  [[ -n "$raw" ]] || return 0
  local rest="${raw#*://}"
  rest="${rest%%/*}"
  rest="${rest%%\?*}"
  rest="${rest##*@}"
  rest="${rest%%:*}"
  printf '%s' "$rest"
}

_probar_host_dns_tcp() {
  local host="$1"
  local port="${2:-443}"
  local timeout="${NET_CHECK_TIMEOUT_SECONDS:-5}"
  local py_bin="${NET_CHECK_PYTHON:-.venv/bin/python}"

  if [[ -n "${NET_CHECK_CMD:-}" ]]; then
    "$NET_CHECK_CMD" "$host" "$port" "$timeout"
    return $?
  fi

  if [[ ! -x "$py_bin" ]]; then
    py_bin="python3"
  fi

  "$py_bin" - "$host" "$port" "$timeout" <<'PY'
import socket, sys

host = sys.argv[1]
port = int(sys.argv[2])
timeout = float(sys.argv[3])
try:
    with socket.create_connection((host, port), timeout=timeout):
        sys.exit(0)
except OSError:
    sys.exit(1)
PY
}

esperar_conectividad_dns() {
  local max_attempts="${NET_CHECK_MAX_ATTEMPTS:-6}"
  local delay_sec="${NET_CHECK_DELAY_SECONDS:-30}"
  local hosts=()
  local h

  for h in "$@"; do
    [[ -n "$h" ]] && hosts+=("$h")
  done
  if [[ "${#hosts[@]}" -eq 0 ]]; then
    return 0
  fi

  local intento=1
  local fallido=""
  while [[ "$intento" -le "$max_attempts" ]]; do
    fallido=""
    for h in "${hosts[@]}"; do
      if ! _probar_host_dns_tcp "$h" 443; then
        fallido="$h"
        break
      fi
    done

    if [[ -z "$fallido" ]]; then
      echo "[NET] Conectividad DNS/HTTPS OK (${hosts[*]}) en intento ${intento}/${max_attempts}."
      return 0
    fi

    if [[ "$intento" -lt "$max_attempts" ]]; then
      echo "[NET] Intento ${intento}/${max_attempts} sin DNS/red hacia ${fallido}; reintentando en ${delay_sec}s..."
      sleep "$delay_sec"
    fi
    intento=$((intento + 1))
  done

  echo "ERROR [NET]: sin resolución DNS o conectividad HTTPS hacia ${fallido} tras ${max_attempts} intentos." >&2
  return 1
}
