#!/usr/bin/env bash
# Start Allay and the Paper server it installed, together. Stopping the server stops the agent.
#   scripts/start.sh --accept-eula        first run: writes eula=true (read https://aka.ms/MinecraftEULA first)
#   scripts/start.sh --memory 4G
# For the new-server install (scripts/install.sh with no --server). The agent runs in the background (log: data/agent.log). With an existing
# server, start the agent with scripts/start-agent.sh and start your server the way you always do.
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/_common.sh"
find_python; cd "$ROOT"
[ -e "$ROOT/data/world.rl" ] || [ -n "${ALLAY_STORE:-}" ] || { echo "No graph yet. Run scripts/install.sh first." >&2; exit 1; }
curl -fs "$OLLAMA_URL/api/version" >/dev/null || { echo "Ollama is not running at $OLLAMA_URL (start it: ollama serve)." >&2; exit 1; }
ALLAY_SECRET="$(agent_secret)"; export ALLAY_SECRET
port="${ALLAY_PORT:-8765}"; data="${ALLAY_DATA_DIR:-$ROOT/data}"; mkdir -p "$data"
echo "Starting the agent (log: $data/agent.log) ..."
"$PY" -m agent.service > "$data/agent.log" 2>&1 &
agent=$!
trap 'echo "Stopping the agent ..."; kill "$agent" 2>/dev/null || true' EXIT
up=0
for _ in $(seq 1 90); do
    kill -0 "$agent" 2>/dev/null || { echo "The agent stopped at start-up:" >&2; tail -n 15 "$data/agent.log" >&2; exit 1; }
    if curl -fs "http://127.0.0.1:$port/health" >/dev/null; then up=1; break; fi
    sleep 1
done
[ "$up" = 1 ] || { echo "The agent did not answer on port $port within 90 seconds. See $data/agent.log" >&2; exit 1; }
echo "The agent is up. Starting the server ..."
"$ROOT/scripts/start-server.sh" "$@"
