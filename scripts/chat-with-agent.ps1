<#
.SYNOPSIS
  Talk to the agent in the terminal, without a Minecraft server (a stand-in for the plugin).

.DESCRIPTION
  Uses the graph in data\world.rl and the local model through Ollama (default qwen3:4b-instruct-2507-q4_K_M).
  With a question it answers once and exits; without one it starts an interactive chat (/trace, /model NAME, /quit).
  -Trace shows each tool call with its time and the model's token counts. Also flags answers that would look wrong in
  Minecraft chat (more than 6 lines, a line over 100 characters, markdown).
  Settings come from ALLAY_* environment variables (see agent\config.py): ALLAY_MODEL, ALLAY_STORE, ALLAY_NUM_CTX, ALLAY_MAX_TURNS, ALLAY_TRACE.
  Relate lets one process open the store, so stop `relate serve` and any other agent first.
  Extra arguments go to scripts\chat.py: --model NAME, --store PATH, --trace.

.EXAMPLE
  scripts\chat-with-agent.ps1
  scripts\chat-with-agent.ps1 --trace "where do I find ancient debris?"
  scripts\chat-with-agent.ps1 --model qwen3:8b
#>
. (Join-Path $PSScriptRoot "_common.ps1")
$py = Get-VenvPython
if (-not (Find-Ollama)) { throw "Ollama not found. Install it (winget install Ollama.Ollama)." }
try { Invoke-RestMethod "$OllamaUrl/api/version" | Out-Null }
catch { throw "Ollama is not running at $OllamaUrl. Start it (the Ollama app, or: ollama serve)." }
$ErrorActionPreference = "Continue"   # Python's stderr is shown as it is; the exit code decides
Push-Location $Root
try {
    & $py (Join-Path $PSScriptRoot "chat.py") @args
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
} finally {
    Pop-Location
}
