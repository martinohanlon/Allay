#!/usr/bin/env bash
# Set up a clean machine: Python environment, dependencies, and the local models. See setup.ps1 for the details.
# Usage: scripts/setup.sh [--skip-models]
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/_common.sh"
cd "$ROOT"

if [ ! -x .venv/bin/python ] && [ ! -x .venv/Scripts/python.exe ]; then
    PYBIN="$(command -v python3 || command -v python || true)"
    [ -n "$PYBIN" ] || { echo "Python 3.10+ not found on PATH." >&2; exit 1; }
    echo "Creating .venv ..."
    "$PYBIN" -m venv .venv
fi
find_python
"$PY" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' || { echo "Python 3.10+ needed. Delete .venv and retry." >&2; exit 1; }
echo "Installing dependencies ..."
"$PY" -m pip install --quiet --upgrade pip
"$PY" -m pip install --quiet -e ".[dev,viz]"

if [ "${1:-}" = "--skip-models" ]; then echo "Skipping models."; exit 0; fi
need ollama "Ollama not found. Install it from https://ollama.com/download, then rerun, or pass --skip-models."
echo "Ollama: $(ollama --version)"
# the models in models.txt, plus the ones .env chooses (ALLAY_MODEL, ALLAY_EMBED_MODEL), each once
{ model_list; printf '%s\n' "${ALLAY_MODEL:-}" "${ALLAY_EMBED_MODEL:-}"; } | sed '/^$/d' | awk '!seen[$0]++' | while read -r model; do
    echo "Pulling $model ..."
    ollama pull "$model"
done
echo "Done. Next: scripts/get-server.sh, then scripts/build-graph.sh"
