#!/usr/bin/env bash
# Start PeptideScope on this machine: web app, plus Neo4j (Docker) and the local LLM (llama.cpp)
# when .env uses them (KG_BACKEND=neo4j, LLM_PROVIDER=local).
# Windows: double-click "Start PeptideScope.bat". The browser opens when the app is ready.
set -euo pipefail
cd "$(dirname "$0")"
export UV_PROJECT_ENVIRONMENT="$HOME/.venvs/peptide-rag"
MODELS="${MODELS:-$HOME/peptide_models}"
LLAMA="$MODELS/llama.cpp/llama-b11155"
GGUF="${GGUF:-$MODELS/llm/Qwen3-4B-Q4_K_M.gguf}"
NEO4J_DOCKER="${NEO4J_DOCKER:-../knowledge_graph_global/neo4j_docker}"

[ -f .env ] || { cp .env.example .env; echo "Created .env from .env.example - review it."; }
set -a; . ./.env; set +a
export NO_PROXY="localhost,127.0.0.1,::1${NO_PROXY:+,$NO_PROXY}" no_proxy="localhost,127.0.0.1,::1${no_proxy:+,$no_proxy}"

# 1. Knowledge graph (KG_BACKEND=sqlite needs no server)
if [ "${KG_BACKEND:-neo4j}" = "neo4j" ] && [ -x "$NEO4J_DOCKER/neo4j.sh" ]; then bash "$NEO4J_DOCKER/neo4j.sh" start >/dev/null && echo "Neo4j: running"; fi

# 2. Local LLM (only when LLM_PROVIDER=local)
if [ "${LLM_PROVIDER:-local}" = "local" ]; then
  if ! curl -s --noproxy '*' -o /dev/null http://localhost:8080/health; then
    echo "Starting llama.cpp server with $(basename "$GGUF") ..."
    LD_LIBRARY_PATH="$LLAMA" nohup "$LLAMA/llama-server" -m "$GGUF" --alias qwen3-4b \
      --host 127.0.0.1 --port 8080 -c "${LLAMA_CTX:-8192}" -np 1 -fa on -ctk q8_0 -ctv q8_0 \
      -t "${LLAMA_THREADS:-8}" -tb "${LLAMA_THREADS:-8}" --jinja \
      > "$MODELS/llama-server.log" 2>&1 &
    for _ in $(seq 60); do curl -s --noproxy '*' http://localhost:8080/health | grep -q ok && break; sleep 2; done
  fi
  echo "LLM: llama.cpp on :8080 (log: $MODELS/llama-server.log)"
fi

# 3. First admin account
if [ "${AUTH_ENABLED:-true}" = "true" ] && [ ! -s data/users.json ]; then
  ~/.local/bin/uv run python scripts/manage_users.py add admin --name "Admin" --admin
fi

# 4. Web app
URL="http://localhost:${PORT:-8000}"
open_browser() { [ -n "${OPEN_BROWSER:-}" ] && cmd.exe /c start "" "$URL" >/dev/null 2>&1 || true; }
if curl -s --noproxy '*' -o /dev/null "http://127.0.0.1:${PORT:-8000}/"; then
  echo "PeptideScope is already running at $URL"
  open_browser
  exit 0
fi
( for _ in $(seq 120); do curl -s --noproxy '*' -o /dev/null "http://127.0.0.1:${PORT:-8000}/" && break; sleep 2; done
  open_browser ) &
echo "Web app: $URL (the encoder and FAISS index take about 30 s to load)"
exec ~/.local/bin/uv run uvicorn app.main:app --host "${HOST:-0.0.0.0}" --port "${PORT:-8000}"
