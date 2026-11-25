#!/usr/bin/env bash
# Build the domain graph from the Paper jar into a Relate store (data/world.rl). Arguments go to `python -m graph.build`.
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/_common.sh"
find_python; cd "$ROOT"
exec "$PY" -m graph.build "$@"
