#!/usr/bin/env bash
# Draw a Cypher result (nodes, relationships or paths) as an interactive page in the browser. See view-graph.ps1.
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/_common.sh"
find_python; cd "$ROOT"
exec "$PY" scripts/view_graph.py "$@"
