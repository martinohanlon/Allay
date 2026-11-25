#!/usr/bin/env bash
# Start the agent service the Minecraft plugin talks to (POST /ask on localhost:8765).
# Opens data/world.rl: stop `relate serve` and any chat session first.
# The plugin and the service share a secret: ALLAY_SECRET, else the file .agent-secret (created with a random value the first time).
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/_common.sh"
find_python; ollama_check; cd "$ROOT"
ALLAY_SECRET="$(agent_secret)"; export ALLAY_SECRET
exec "$PY" -m agent.service
