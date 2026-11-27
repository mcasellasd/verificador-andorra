#!/usr/bin/env bash
set -euo pipefail

BACKEND_PORT="${BACKEND_INTERNAL_PORT:-8000}"
export BACKEND_INTERNAL_URL="http://127.0.0.1:${BACKEND_PORT}"
export HOSTNAME="0.0.0.0"
export PORT="${PORT:-3000}"

echo "[verificador] Starting FastAPI backend on 127.0.0.1:${BACKEND_PORT}..."
uvicorn app.main:app --app-dir /app/backend --host 127.0.0.1 --port "${BACKEND_PORT}" &
UVICORN_PID=$!

cleanup() {
  echo "[verificador] Shutting down..."
  kill "${UVICORN_PID}" 2>/dev/null || true
}
trap cleanup EXIT INT TERM

# Wait briefly until uvicorn is listening before exposing Next.js
for _ in $(seq 1 30); do
  if python3 -c "import socket; s=socket.create_connection(('127.0.0.1', ${BACKEND_PORT}), 0.5); s.close()" 2>/dev/null; then
    break
  fi
  sleep 0.5
done

echo "[verificador] Starting Next.js frontend on 0.0.0.0:${PORT}..."
node /app/frontend/server.js &
NEXT_PID=$!

wait -n "${UVICORN_PID}" "${NEXT_PID}"
EXIT_CODE=$?
kill "${UVICORN_PID}" "${NEXT_PID}" 2>/dev/null || true
exit "${EXIT_CODE}"
