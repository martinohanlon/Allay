#!/usr/bin/env bash
# Measure local models (spike/model_smoke.py). No names: the chat models in scripts/models.txt. --embed also times the embedder.
# Usage: scripts/check-models.sh [--embed] [model ...]
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/_common.sh"
find_python; ollama_check; cd "$ROOT"
EMBED=0; MODELS=()
for a in "$@"; do if [ "$a" = "--embed" ]; then EMBED=1; else MODELS+=("$a"); fi; done
if [ "${#MODELS[@]}" = 0 ]; then while read -r m; do MODELS+=("$m"); done < <(model_list | grep -v embed); fi
if [ "$EMBED" = 1 ]; then "$PY" spike/model_smoke.py --embed $(model_list | grep embed); fi
exec "$PY" spike/model_smoke.py "${MODELS[@]}"
