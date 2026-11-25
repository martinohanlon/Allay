#!/usr/bin/env bash
# Show the agent's decision traces (data/traces.jsonl): the question, what the agent knew about the player, each tool call, the answer.
#   scripts/show-trace.sh              the last question
#   scripts/show-trace.sh --results    also the text each tool returned to the model
#   scripts/show-trace.sh --last 5 | --list | --id ABC | --file PATH
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/_common.sh"
find_python; cd "$ROOT"
exec "$PY" scripts/show_trace.py "$@"
