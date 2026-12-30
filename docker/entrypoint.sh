#!/usr/bin/env bash
set -euo pipefail

cd /app

if [ -z "${SECRET_KEY:-}" ]; then
  echo "SECRET_KEY must be set (openssl rand -hex 32)" >&2
  exit 1
fi

# Create an empty database up front; otherwise the API would seed demo accounts
# with publicly known passwords.
database=$(python -c '
from backend.operations import _sqlite_path, prepare_database_directory
prepare_database_directory()
print(_sqlite_path())
')
if [ ! -e "$database" ]; then
  trap 'rm -f "$database" "$database-wal" "$database-shm"' EXIT
  alembic upgrade head
  NODE_NAME="${NODE_NAME:-hub}" python -m backend.operations init-node
  trap - EXIT
fi

uvicorn backend.main:app --host 127.0.0.1 --port 8000 \
  --proxy-headers --forwarded-allow-ips=127.0.0.1 &
HOST=127.0.0.1 PORT=3000 node frontend/build &
nginx -e stderr -c /app/docker/nginx.conf &

trap 'kill $(jobs -p) 2>/dev/null || true; wait; exit 0' TERM INT

# Stop the container as soon as any of the services exits.
status=0
wait -n || status=$?
kill $(jobs -p) 2>/dev/null || true
wait || true
exit "$status"
