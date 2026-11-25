<#
.SYNOPSIS
  Set up a clean machine: Python environment, dependencies, and the local models.

.DESCRIPTION
  1. creates .venv (Python 3.10+) and installs the project with its dev and viz extras
  2. checks that Ollama is installed (it does not install it: winget install Ollama.Ollama)
  3. pulls the models listed in scripts\models.txt, plus ALLAY_MODEL and ALLAY_EMBED_MODEL from .env when set

.PARAMETER SkipModels
  Do not touch Ollama (no check, no pull).
#>
[CmdletBinding()]
param([switch]$SkipModels)

. (Join-Path $PSScriptRoot "_common.ps1")
Push-Location $Root
try {
    # --- python environment ----------------------------------------------------
    $py = Join-Path $Root ".venv\Scripts\python.exe"
    if (-not (Test-Path $py)) {
        if (-not (Get-Command python -ErrorAction SilentlyContinue)) { throw "Python 3.10+ not found on PATH." }
        Write-Host "Creating .venv ..."
        python -m venv .venv
    }
    $ver = & $py -c "import sys; print('%d.%d' % sys.version_info[:2])"
    if ([version]$ver -lt [version]"3.10") { throw "Python 3.10+ needed, .venv has $ver. Delete .venv and retry." }
    Write-Host "Installing dependencies (Python $ver) ..."
    # Windows PowerShell 5.1 turns anything a native command writes to stderr (pip warnings) into an error: check the exit code instead.
    $ErrorActionPreference = "Continue"
    & $py -m pip install --quiet --upgrade pip 2>$null
    $pipOut = & $py -m pip install --quiet -e ".[dev,viz]" 2>&1      # warnings are not shown; the output is, if it fails
    $pipExit = $LASTEXITCODE
    $ErrorActionPreference = "Stop"
    if ($pipExit -ne 0) { $pipOut | ForEach-Object { Write-Host $_ }; throw "pip install failed (exit $pipExit)." }
    $relateVersion = ((& $py -m pip show relate-db | Select-String "^Version:").ToString() -split ":")[1].Trim()
    Write-Host "  relate-db $relateVersion"

    # --- models ----------------------------------------------------------------
    if ($SkipModels) { Write-Host "Skipping models."; return }
    $ollama = Find-Ollama
    if (-not $ollama) {
        throw "Ollama not found. Install it (winget install Ollama.Ollama), then rerun, or pass -SkipModels."
    }
    Write-Host "Ollama: $(& $ollama --version)"
    $ErrorActionPreference = "Continue"      # ollama writes its progress bar to stderr
    # the models in models.txt, plus the ones .env chooses (ALLAY_MODEL, ALLAY_EMBED_MODEL) when they are not listed there
    $wanted = @(Read-ModelList) + @($env:ALLAY_MODEL, $env:ALLAY_EMBED_MODEL | Where-Object { $_ }) | Select-Object -Unique
    foreach ($model in $wanted) {
        Write-Host "Pulling $model ..."
        & $ollama pull $model
        if ($LASTEXITCODE -ne 0) { throw "ollama pull $model failed (exit $LASTEXITCODE)." }
    }
    $ErrorActionPreference = "Stop"
    Write-Host "Done. Next: scripts\get-server.ps1, then scripts\build-graph.ps1"
} finally {
    Pop-Location
}
