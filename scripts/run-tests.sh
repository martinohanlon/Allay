#!/usr/bin/env bash
# Run the tests (pytest). Arguments go to pytest, for example: scripts/run-tests.sh -k furnace
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/_common.sh"
find_python; cd "$ROOT"
exec "$PY" -m pytest -q "$@"
