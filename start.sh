#!/bin/sh
set -e

# Bind helper services to localhost only: Render's port scanner must see only $PORT.
bgutil-pot server --host 127.0.0.1 --port 4416 >/tmp/bgutil-pot.log 2>&1 &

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

# Local SOCKS5 proxy (127.0.0.1:1086) used for YouTube when the host's datacenter
# IP is blocked by YouTube. Skipped if YT_PROXY is set. Currently backed by Tor.
if [ -z "$YT_PROXY" ] && [ "$DISABLE_LOCAL_PROXY" != "1" ] && [ "$DISABLE_WARP" != "1" ]; then
  mkdir -p /tmp/tor-data
  tor --SocksPort 127.0.0.1:1086 --ControlPort 127.0.0.1:9051 --CookieAuthentication 0 --DataDirectory /tmp/tor-data --Log "notice stdout" >/tmp/tor.log 2>&1 &
  TOR_PID=$!
  tor_ok=0
  i=0
  while [ "$i" -lt 40 ]; do
    if curl -fsS --max-time 4 --socks5-hostname 127.0.0.1:1086 https://check.torproject.org/api/ip 2>/dev/null | grep -q '"IsTor":true'; then
      tor_ok=1
      break
    fi
    sleep 1
    i=$((i + 1))
  done
  if [ "$tor_ok" = "1" ]; then
    echo "TOR: tunnel ready"
  else
    echo "TOR: not available (YouTube will use the direct connection)"
    kill "$TOR_PID" 2>/dev/null || true
    tail -n 6 /tmp/tor.log 2>/dev/null || true
  fi
fi

exec uvicorn app:app --host 0.0.0.0 --port ${PORT:-8000}
