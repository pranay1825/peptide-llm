#!/usr/bin/env bash
# Stop the PeptideScope web app, the local LLM server and the dev tunnel (Neo4j keeps running; use knowledge_graph_global/neo4j_docker/2_stop.bat).
for name in uvicorn llama-server devtunnel; do
  pids=$(pgrep -x "$name" || true)
  if [ -n "$pids" ]; then kill $pids && echo "Stopped $name ($pids)"; else echo "$name was not running"; fi
done
