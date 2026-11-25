#!/usr/bin/env bash
# Start the Paper server (server/) with the Allay plugin installed by scripts/build-plugin.
#   scripts/start-server.sh --accept-eula        first run: writes eula=true (read https://aka.ms/MinecraftEULA first)
#   scripts/start-server.sh --memory 4G
# Downloads the pinned Paper launcher with a SHA-256 check if server/ has none (scripts/get-server). Start scripts/start-agent first.
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/_common.sh"
need java "Java not found on PATH. Run scripts/install-java.sh."
memory="2G"; accept=0
while [ $# -gt 0 ]; do
    case "$1" in
        --memory) memory="$2"; shift ;;
        --accept-eula) accept=1 ;;
        *) echo "Unknown option: $1" >&2; exit 2 ;;
    esac
    shift
done
server="$ROOT/server"; mkdir -p "$server"
launcher="$(ls "$server"/paper-*.jar 2>/dev/null | head -n1 || true)"
if [ -z "$launcher" ]; then
    "$ROOT/scripts/get-server.sh" --force
    launcher="$(ls "$server"/paper-*.jar 2>/dev/null | head -n1 || true)"
    [ -n "$launcher" ] || { echo "No Paper launcher jar in $server after get-server." >&2; exit 1; }
fi
if [ $accept = 1 ]; then echo "eula=true" > "$server/eula.txt"
elif ! grep -q "eula=true" "$server/eula.txt" 2>/dev/null; then
    echo "Minecraft EULA not accepted. Read https://aka.ms/MinecraftEULA then run again with --accept-eula." >&2; exit 1
fi
ls "$server"/plugins/Allay-*.jar >/dev/null 2>&1 || echo "WARNING: the plugin is not installed: run scripts/build-plugin.sh first." >&2
echo "Starting $(basename "$launcher") with $memory ..."
cd "$server"
exec java "-Xms$memory" "-Xmx$memory" -jar "$(basename "$launcher")" --nogui
