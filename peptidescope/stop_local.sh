#!/usr/bin/env bash
# Stop the PeptideScope web app and the local LLM server (Neo4j keeps running; use neo4j_docker/2_stop.bat).
for name in uvicorn llama-server; do
  pids=$(pgrep -x "$name" || true)
  if [ -n "$pids" ]; then kill $pids && echo "Stopped $name ($pids)"; else echo "$name was not running"; fi
done
