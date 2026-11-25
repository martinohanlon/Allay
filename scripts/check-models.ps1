<#
.SYNOPSIS
  Measure local models: speed and tool-calling reliability (spike\model_smoke.py).

.DESCRIPTION
  For each model: tokens per second, 6 questions x 3 runs of tool choice, and one question-to-answer round trip.
  With no names it checks the chat models in scripts\models.txt (every entry except the embedding model).
  -Embed also times the embedding model. CPU inference is slow: allow several minutes per model.

.PARAMETER Models
  Model names to check, for example qwen3:8b.

.EXAMPLE
  scripts\check-models.ps1
  scripts\check-models.ps1 qwen3:8b -Embed
#>
[CmdletBinding()]
param(
    [Parameter(ValueFromRemainingArguments = $true)][string[]]$Models,
    [switch]$Embed
)
. (Join-Path $PSScriptRoot "_common.ps1")
$py = Get-VenvPython
if (-not (Find-Ollama)) { throw "Ollama not found. Install it (winget install Ollama.Ollama)." }
try { Invoke-RestMethod "$OllamaUrl/api/version" | Out-Null }
catch { throw "Ollama is not running at $OllamaUrl. Start it (the Ollama app, or: ollama serve)." }

$all = @(Read-ModelList)
$embedModels = @($all | Where-Object { $_ -match "embed" })
if (-not $Models) { $Models = @($all | Where-Object { $_ -notmatch "embed" }) }
$ErrorActionPreference = "Continue"   # Python's stderr is shown as it is; the exit code decides
Push-Location $Root
try {
    $smoke = Join-Path $Root "spike\model_smoke.py"
    if ($Embed) { & $py $smoke --embed @embedModels }
    & $py $smoke @Models
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
} finally {
    Pop-Location
}
