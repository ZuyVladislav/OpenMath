#!/usr/bin/env bash
set -euo pipefail

# Universal zero-Python launcher for OpenMath on Linux (.deb and .AppImage).
# Resolves bundled standalone openmath-backend relative to AppDir or /opt/openmath.

if [ -n "${APPDIR:-}" ] && [ -x "${APPDIR}/usr/lib/openmath/openmath-backend/openmath-backend" ]; then
  BACKEND_BIN="${APPDIR}/usr/lib/openmath/openmath-backend/openmath-backend"
elif [ -x "/opt/openmath/openmath-backend/openmath-backend" ]; then
  BACKEND_BIN="/opt/openmath/openmath-backend/openmath-backend"
else
  SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
  if [ -x "${SCRIPT_DIR}/usr/lib/openmath/openmath-backend/openmath-backend" ]; then
    BACKEND_BIN="${SCRIPT_DIR}/usr/lib/openmath/openmath-backend/openmath-backend"
  elif [ -x "${SCRIPT_DIR}/openmath-backend/openmath-backend" ]; then
    BACKEND_BIN="${SCRIPT_DIR}/openmath-backend/openmath-backend"
  else
    echo "Error: standalone openmath-backend binary not found." >&2
    exit 1
  fi
fi

# Direct pass-through for CLI and server subcommands
case "${1:-}" in
  -V|--version|-h|--help|serve|eval|inspect-mcdx|export|batch|cad)
    exec "${BACKEND_BIN}" "$@"
    ;;
esac

# Desktop mode: optional initial .mcdx / .omath.json file argument
OPEN_BROWSER=1
HOST="${OPENMATH_HOST:-127.0.0.1}"
PORT="${OPENMATH_PORT:-8765}"
INITIAL_FILE=""

while [ $# -gt 0 ]; do
  case "$1" in
    --no-browser|--headless)
      OPEN_BROWSER=0
      shift
      ;;
    --host)
      HOST="$2"
      shift 2
      ;;
    --port)
      PORT="$2"
      shift 2
      ;;
    --open)
      INITIAL_FILE="$2"
      shift 2
      ;;
    *)
      if [ -z "${INITIAL_FILE}" ] && [ -f "$1" ]; then
        INITIAL_FILE="$1"
      fi
      shift
      ;;
  esac
done

if [ -n "${INITIAL_FILE}" ]; then
  export OPENMATH_INITIAL_FILE="$(cd "$(dirname "${INITIAL_FILE}")" && pwd)/$(basename "${INITIAL_FILE}")"
fi

# Find a free TCP port starting at PORT without relying on Python
port_in_use() {
  local p="$1"
  if command -v ss >/dev/null 2>&1; then
    ss -H -ltn "sport = :${p}" 2>/dev/null | grep -q .
    return $?
  fi
  (exec 3<>"/dev/tcp/${HOST}/${p}") >/dev/null 2>&1
}

ATTEMPTS=0
while port_in_use "${PORT}" && [ "${ATTEMPTS}" -lt 25 ]; do
  PORT=$((PORT + 1))
  ATTEMPTS=$((ATTEMPTS + 1))
done

"${BACKEND_BIN}" serve --host "${HOST}" --port "${PORT}" &
SERVER_PID=$!

cleanup() {
  if kill -0 "${SERVER_PID}" >/dev/null 2>&1; then
    kill "${SERVER_PID}" >/dev/null 2>&1 || true
    wait "${SERVER_PID}" 2>/dev/null || true
  fi
}
trap cleanup INT TERM EXIT

# Wait for backend readiness
URL="http://${HOST}:${PORT}"
READY=0
for _ in $(seq 1 40); do
  if ! kill -0 "${SERVER_PID}" >/dev/null 2>&1; then
    echo "Error: OpenMath backend exited unexpectedly." >&2
    exit 1
  fi
  if command -v curl >/dev/null 2>&1; then
    if curl -fsS "${URL}/api/health" >/dev/null 2>&1; then
      READY=1
      break
    fi
  elif (exec 3<>"/dev/tcp/${HOST}/${PORT}") >/dev/null 2>&1; then
    READY=1
    break
  fi
  sleep 0.25
done

if [ "${READY}" -eq 1 ] && [ "${OPEN_BROWSER}" -eq 1 ]; then
  if [ -n "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ] && command -v xdg-open >/dev/null 2>&1; then
    xdg-open "${URL}" >/dev/null 2>&1 &
  else
    echo "OpenMath server is running at ${URL}"
  fi
fi

wait "${SERVER_PID}"
