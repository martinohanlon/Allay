#!/usr/bin/env bash
# Install Allay: the model, the game-data graph, the wiki tutorials and the plugin. A new server, or one you already have.
#   scripts/install.sh                          a new server: Allay sets up Paper in ./server for you
#   scripts/install.sh --server /srv/survival   an existing Paper server: Allay adds itself; your world and settings are not touched
#   scripts/install.sh --check                  look and report; change nothing
# Other options (see --help): --no-wiki, --skip-models, --yes, --plugin-jar PATH, --agent-url URL, --force-config, --force.
# Creates the Python environment, makes sure Ollama is there, pulls the models it is missing, builds the graph from the server's own jar,
# adds the wiki tutorials and installs the plugin with its config. Safe to run again.
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/_common.sh"
case " $* " in *" --help "*|*" -h "*) sed -n '2,8p' "${BASH_SOURCE[0]}"; exit 0 ;; esac
"$ROOT/scripts/setup.sh" --skip-models
find_python; cd "$ROOT"
exec "$PY" -m installer "$@"
