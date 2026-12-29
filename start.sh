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

# Cloudflare WARP userspace tunnel (SOCKS5 on 127.0.0.1:1086) used for YouTube
# when the host's datacenter IP is blocked by YouTube. Skipped if YT_PROXY is set.
if [ -z "$YT_PROXY" ] && [ "$DISABLE_WARP" != "1" ]; then
  mkdir -p /tmp/warp-cache
  warp_ok=0
  : >/tmp/warp.log
  for mode in "default" "scan"; do
    if [ "$mode" = "scan" ]; then
      warp-plus --bind 127.0.0.1:1086 --cache-dir /tmp/warp-cache --scan --rtt 1s >>/tmp/warp.log 2>&1 &
    else
      warp-plus --bind 127.0.0.1:1086 --cache-dir /tmp/warp-cache >>/tmp/warp.log 2>&1 &
    fi
    WARP_PID=$!
    tries=12
    if [ "$mode" = "scan" ]; then tries=22; fi
    i=0
    while [ "$i" -lt "$tries" ]; do
      if curl -fsS --max-time 3 --socks5-hostname 127.0.0.1:1086 https://www.cloudflare.com/cdn-cgi/trace 2>/dev/null | grep -q '^warp=on'; then
        warp_ok=1
        break
      fi
      sleep 1
      i=$((i + 1))
    done
    if [ "$warp_ok" = "1" ]; then
      echo "WARP: tunnel ready ($mode)"
      break
    fi
    kill "$WARP_PID" 2>/dev/null || true
    wait "$WARP_PID" 2>/dev/null || true
  done
  if [ "$warp_ok" != "1" ]; then
    echo "WARP: not available (YouTube will use the direct connection)"
    tail -n 6 /tmp/warp.log 2>/dev/null || true
  fi
fi

exec uvicorn app:app --host 0.0.0.0 --port ${PORT:-8000}
