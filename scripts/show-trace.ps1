<#
.SYNOPSIS
  Show the agent's decision traces (data\traces.jsonl) in a readable form: the question, what the agent knew about the player,
  each tool call with its time, and the answer.

.DESCRIPTION
  With no arguments: the last question. Arguments go to scripts\show_trace.py:
    --results   also the text each tool returned to the model (what it actually read; recorded unless ALLAY_TRACE_RESULTS=0)
    --last N    the last N questions
    --list      one line per question
    --id ABC    one request (the start of its id is enough)
    --file PATH another trace file (default ALLAY_TRACE, else data\traces.jsonl)

.EXAMPLE
  scripts\show-trace.ps1 --results
#>
. (Join-Path $PSScriptRoot "_common.ps1")
$py = Get-VenvPython
$ErrorActionPreference = "Continue"
Push-Location $Root
try {
    & $py (Join-Path $PSScriptRoot "show_trace.py") @args
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
} finally {
    Pop-Location
}
