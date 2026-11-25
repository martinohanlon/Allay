#!/usr/bin/env bash
# Talk to the agent in the terminal, without a Minecraft server. Arguments go to scripts/chat.py:
#   scripts/chat-with-agent.sh                       interactive (/trace, /model NAME, /quit)
#   scripts/chat-with-agent.sh --trace "where do I find ancient debris?"
# Uses data/world.rl and the local model through Ollama; settings come from ALLAY_* environment variables (agent/config.py).
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/_common.sh"
find_python; ollama_check; cd "$ROOT"
exec "$PY" scripts/chat.py "$@"
