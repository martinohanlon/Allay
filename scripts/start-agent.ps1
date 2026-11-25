<#
.SYNOPSIS
  Start the agent service the Minecraft plugin talks to (POST /ask on localhost:8765).

.DESCRIPTION
  Opens data\world.rl, so stop `relate serve` and any chat session first (Relate lets one process open the store).
  The plugin and the service share a secret: it is read from the ALLAY_SECRET environment variable, else from the file
  .agent-secret in the project folder, which is created with a random value the first time. scripts\build-plugin writes the same
  value into the plugin's config. Other settings: ALLAY_PORT, ALLAY_HOST, ALLAY_MODEL, ALLAY_STORE (agent\config.py).

.EXAMPLE
  scripts\start-agent.ps1
#>
. (Join-Path $PSScriptRoot "_common.ps1")
$py = Get-VenvPython
if (-not (Find-Ollama)) { throw "Ollama not found. Install it (winget install Ollama.Ollama)." }
try { Invoke-RestMethod "$OllamaUrl/api/version" | Out-Null }
catch { throw "Ollama is not running at $OllamaUrl. Start it (the Ollama app, or: ollama serve)." }
$env:ALLAY_SECRET = Get-AgentSecret
$ErrorActionPreference = "Continue"
Push-Location $Root
try {
    & $py -m agent.service
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
} finally {
    Pop-Location
}
