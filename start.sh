#!/bin/sh
set -e

bgutil-pot server --host 0.0.0.0 --port 4416 >/tmp/bgutil-pot.log 2>&1 &

ready=0
for i in $(seq 1 30); do
  if curl -fsS http://127.0.0.1:4416/ping >/dev/null 2>&1; then
    ready=1
    break
  fi
  sleep 1
done

if [ "$ready" != "1" ]; then
  echo "POT server failed to start" >&2
  cat /tmp/bgutil-pot.log >&2 || true
fi

exec uvicorn app:app --host 0.0.0.0 --port ${PORT:-8000}
