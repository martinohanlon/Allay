#!/usr/bin/env bash
# Download Paper and extract the game data the graph is built from. See get-server.ps1 for the details.
# Usage: scripts/get-server.sh [--version 26.2] [--force]      Needs Java 25+ (scripts/install-java.sh).
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/_common.sh"
API="https://fill.papermc.io/v3/projects/paper"
VERSION=""; FORCE=0
while [ $# -gt 0 ]; do
    case "$1" in --version) VERSION="$2"; shift 2;; --force) FORCE=1; shift;; *) echo "Unknown argument: $1" >&2; exit 2;; esac
done
[ -n "$VERSION" ] || VERSION="$(tr -d '[:space:]' < "$ROOT/scripts/paper-version.txt")"
SERVER="$ROOT/server"; DATA_JAR="$SERVER/versions/$VERSION/paper-$VERSION.jar"
if [ -f "$DATA_JAR" ] && [ "$FORCE" = 0 ]; then echo "Already there: $DATA_JAR (use --force to download again)"; exit 0; fi
need java "Java not found on PATH. Run scripts/install-java.sh (Paper $VERSION needs Java 25+)."
need curl "curl is required."
PYBIN="$(command -v python3 || command -v python || true)"; [ -n "$PYBIN" ] || { echo "python3 is required to read the Paper API." >&2; exit 1; }
mkdir -p "$SERVER"

BUILD="$(curl -fsS "$API/versions/$VERSION/builds/latest")"
field() { "$PYBIN" -c 'import json,sys; d=json.load(sys.stdin)["downloads"]["server:default"]; print(d[sys.argv[1]] if sys.argv[1] != "sha256" else d["checksums"]["sha256"])' "$1" <<< "$BUILD"; }
NAME="$(field name)"; URL="$(field url)"; SHA="$(field sha256)"
JAR="$SERVER/$NAME"
[ -f "$JAR" ] || { echo "Downloading $NAME ..."; curl -fsSL "$URL" -o "$JAR"; }
GOT="$( (sha256sum "$JAR" 2>/dev/null || shasum -a 256 "$JAR") | cut -d' ' -f1)"
[ "$GOT" = "$SHA" ] || { rm -f "$JAR"; echo "Checksum mismatch for $NAME; deleted it." >&2; exit 1; }

echo "Extracting game data (downloads Mojang's server jar, a minute or so) ..."
( cd "$SERVER" && java -Dpaperclip.patchonly=true -jar "$JAR" )
[ -f "$DATA_JAR" ] || { echo "Expected $DATA_JAR after patching, but it was not created." >&2; exit 1; }
echo "Ready: $DATA_JAR. Next: scripts/build-graph.sh"
