#!/usr/bin/env bash
# Build the plugin with Maven, copy the jar into server/plugins, and write the plugin's config (with the shared secret) if it is not there yet.
#   scripts/build-plugin.sh              build, run the JUnit tests, install
#   scripts/build-plugin.sh --skip-tests
# Needs a JDK 25 and Maven 3.9. The secret is ALLAY_SECRET or the file .agent-secret (created if missing). Restart the server to load a new jar.
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/_common.sh"
need mvn "Maven (mvn) not found on PATH."
need javac "A JDK 25 (javac) is required on PATH. Run scripts/install-java.sh."
skip=""; [ "${1:-}" = "--skip-tests" ] && skip="-DskipTests"

(cd "$ROOT/plugin" && mvn -B -q $skip package)

plugins="$ROOT/server/plugins"; mkdir -p "$plugins"
for jar in "$ROOT"/plugin/target/Allay-*.jar; do
    cp -f "$jar" "$plugins/"; echo "Copied $(basename "$jar") to $plugins"
done

config="$plugins/Allay/config.yml"
if [ ! -f "$config" ]; then
    mkdir -p "$plugins/Allay"
    printf 'agent-url: "http://127.0.0.1:%s"\nshared-secret: "%s"\ntimeout-seconds: 120\n' "${ALLAY_PORT:-8765}" "$(agent_secret)" > "$config"
    echo "Created $config"
else
    echo "Kept existing $config (delete it to regenerate from the agent's secret)"
fi
