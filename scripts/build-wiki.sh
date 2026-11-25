#!/usr/bin/env bash
# Add the Minecraft Wiki pages in graph/wiki_pages.txt to the graph so the agent can answer how-to and tips questions (search_wiki).
#   scripts/build-wiki.sh             fetch (once, cached in data/wiki-cache), chunk, embed with nomic-embed-text, write into data/world.rl
#   scripts/build-wiki.sh --dry-run   fetch and chunk only
# The first run embeds about 700 chunks (roughly four minutes on a laptop CPU; cached afterwards). Run it AFTER build-graph, which
# replaces the whole store. Stop start-agent and relate serve first. The text is CC BY-NC-SA 3.0 and is never committed or shipped.
# Extra arguments go to `python -m graph.wiki`: --refresh, --pages FILE, --store PATH.
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/_common.sh"
find_python; cd "$ROOT"
case " $* " in *" --dry-run "*) ;; *) ollama_check ;; esac
exec "$PY" -m graph.wiki "$@"
