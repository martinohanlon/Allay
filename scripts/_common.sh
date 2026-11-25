# Sourced by the other .sh scripts (not run on its own). Sets ROOT (the project folder); find_python sets PY.
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

# .env (copy .env.example): KEY=value lines become environment variables. One already set wins. The Python side reads the same file.
load_dotenv() {
    local file="${ALLAY_ENV_FILE:-$ROOT/.env}" line key value
    [ -z "${ALLAY_NO_ENV_FILE:-}" ] && [ -f "$file" ] || return 0
    while IFS= read -r line || [ -n "$line" ]; do
        line="${line%$'\r'}"; line="${line#"${line%%[![:space:]]*}"}"
        case "$line" in ''|'#'*) continue ;; esac
        line="${line#export }"
        case "$line" in *=*) ;; *) continue ;; esac
        key="${line%%=*}"; value="${line#*=}"; key="${key%"${key##*[![:space:]]}"}"
        value="${value#"${value%%[![:space:]]*}"}"
        case "$value" in
            \"*\"*) value="${value#\"}"; value="${value%%\"*}" ;;      # quoted: up to the closing quote
            \'*\'*) value="${value#\'}"; value="${value%%\'*}" ;;
            *) value="${value%% \#*}"; value="${value%"${value##*[![:space:]]}"}" ;;
        esac
        [ -n "$key" ] && [ -z "${!key:-}" ] && export "$key=$value"
    done < "$file"
    return 0
}
load_dotenv
OLLAMA_URL="${ALLAY_OLLAMA_URL:-http://localhost:11434}"; OLLAMA_URL="${OLLAMA_URL%/}"

find_python() {
    if [ -x "$ROOT/.venv/Scripts/python.exe" ]; then PY="$ROOT/.venv/Scripts/python.exe"   # Windows (Git Bash)
    elif [ -x "$ROOT/.venv/bin/python" ]; then PY="$ROOT/.venv/bin/python"                  # Linux, macOS
    else echo "No .venv yet. Run scripts/setup.sh first." >&2; exit 1
    fi
}

need() {   # need <command> <message>: stop with the message when the command is missing
    command -v "$1" >/dev/null 2>&1 || { echo "$2" >&2; exit 1; }
}

model_list() {   # the models in scripts/models.txt, comments and blank lines removed
    grep -v '^[[:space:]]*#' "$ROOT/scripts/models.txt" | sed '/^[[:space:]]*$/d'
}

ollama_check() {   # fail early with a clear message when Ollama is missing or not running
    need ollama "Ollama not found. Install it from https://ollama.com/download"
    curl -fs "$OLLAMA_URL/api/version" >/dev/null || { echo "Ollama is not running at $OLLAMA_URL (start it: ollama serve)." >&2; exit 1; }
}

agent_secret() {   # print the secret the plugin and the agent service share: ALLAY_SECRET, else .agent-secret (created with a random value the first time)
    if [ -n "${ALLAY_SECRET:-}" ]; then printf '%s' "$ALLAY_SECRET"; return; fi
    if [ ! -f "$ROOT/.agent-secret" ]; then
        head -c 24 /dev/urandom | od -An -tx1 | tr -d ' \n' > "$ROOT/.agent-secret"
        echo "Created $ROOT/.agent-secret (the secret the plugin and the agent share)." >&2
    fi
    tr -d '\r\n ' < "$ROOT/.agent-secret"
}
