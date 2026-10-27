#!/usr/bin/env bash
# Stop the PeptideScope web app (the one on PORT from .env, 8000), the local LLM server and the dev tunnel
# (Neo4j keeps running; use knowledge_graph_global/neo4j_docker/2_stop.bat). Copies of the app on other ports
# (peptide-rag-app-hierarchy on 8001) keep running.
cd "$(dirname "$0")"
PORT=$(grep -E '^PORT=' .env 2>/dev/null | tail -1 | cut -d= -f2 | tr -d '\r '); PORT=${PORT:-8000}
pids=$(ss -ltnp 2>/dev/null | grep ":$PORT " | grep -o 'pid=[0-9]*' | cut -d= -f2 | sort -u)
if [ -n "$pids" ]; then kill $pids && echo "Stopped the web app on port $PORT ($pids)"; else echo "The web app was not running on port $PORT"; fi
for name in llama-server devtunnel; do
  pids=$(pgrep -x "$name" || true)
  if [ -n "$pids" ]; then kill $pids && echo "Stopped $name ($pids)"; else echo "$name was not running"; fi
done
