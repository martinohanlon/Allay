#!/usr/bin/env bash
# Compare local models on the eval questions, with the graph (the agent) and without it. See run-evals.ps1 for the details.
# Usage: scripts/run-evals.sh [--models M1 M2] [--arms graph,bare] [--repeats N] [--only recipe,where] [--list] [--report FILE]
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/_common.sh"
find_python; cd "$ROOT"
case " $* " in *" --list "*|*" --report "*) ;; *) ollama_check;; esac
exec "$PY" -m evals.run_evals "$@"
