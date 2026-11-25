#!/usr/bin/env bash
# Check that Relate does what the design needs on this machine (spike/relate_checks.py).
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/_common.sh"
find_python; cd "$ROOT"
exec "$PY" spike/relate_checks.py
