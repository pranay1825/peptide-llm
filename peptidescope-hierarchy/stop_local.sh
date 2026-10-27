#!/usr/bin/env bash
# Stop this copy's web app only: the one on PORT from .env (8001). The main app (8000), the local LLM server
# and the dev tunnel keep running.
cd "$(dirname "$0")"
PORT=$(grep -E '^PORT=' .env 2>/dev/null | tail -1 | cut -d= -f2 | tr -d '\r '); PORT=${PORT:-8001}
pids=$(ss -ltnp 2>/dev/null | grep ":$PORT " | grep -o 'pid=[0-9]*' | cut -d= -f2 | sort -u)
if [ -n "$pids" ]; then kill $pids && echo "Stopped the web app on port $PORT ($pids)"; else echo "Nothing was running on port $PORT"; fi
