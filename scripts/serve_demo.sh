#!/bin/sh
# Start the API on the container's own loopback and the web server on $PORT. If either stops, the container stops,
# so the host restarts it with a clean demo.
set -eu
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT/backend"
python -m uvicorn daftar.api.app:app --host 127.0.0.1 --port 8000 --no-access-log &
API=$!
cd "$ROOT/web"
HOSTNAME=0.0.0.0 PORT="${PORT:-3000}" node server.js &
WEB=$!
trap 'kill $API $WEB 2>/dev/null' INT TERM
while kill -0 $API 2>/dev/null && kill -0 $WEB 2>/dev/null; do sleep 5; done
kill $API $WEB 2>/dev/null || true
exit 1
