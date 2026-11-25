<#
.SYNOPSIS
  Compare local models on the eval questions, with the graph (the agent) and without it (the model alone).

.DESCRIPTION
  36 questions in 8 types (recipes, ore heights, drops, spawns, tools, routes, misspelt names, things the agent cannot do).
  The right answers are computed from the graph and the scoring is deterministic, so a run costs only time: on a CPU expect
  roughly 10 to 20 seconds per question per arm. Results are saved to data\evals\ as they come, so an interrupted run keeps them.
  Needs Ollama and the graph (scripts\build-graph.ps1), and the store must not be open elsewhere.

  Arguments go to `python -m evals.run_evals`:
    --models M1 M2     models to compare (default: the chat model in agent\config.py)
    --arms graph,bare  graph = the agent with tools; bare = the same model with no tools (default: both)
    --repeats N        runs per question (default 1)
    --only TYPES|IDS   for example recipe,where or recipe-furnace
    --list             show the questions and their golds without calling a model
    --report FILE      print a saved run again

.EXAMPLE
  scripts\run-evals.ps1 --list
  scripts\run-evals.ps1 --only recipe,drops
  scripts\run-evals.ps1 --models qwen3:4b-instruct-2507-q4_K_M qwen3:8b --repeats 2
#>
. (Join-Path $PSScriptRoot "_common.ps1")
$py = Get-VenvPython
if ($args -notcontains "--list" -and $args -notcontains "--report") {
    if (-not (Find-Ollama)) { throw "Ollama not found. Install it (winget install Ollama.Ollama)." }
    try { Invoke-RestMethod "$OllamaUrl/api/version" | Out-Null }
    catch { throw "Ollama is not running at $OllamaUrl. Start it (the Ollama app, or: ollama serve)." }
}
$ErrorActionPreference = "Continue"   # Python's stderr is shown as it is; the exit code decides
Push-Location $Root
try {
    & $py -m evals.run_evals @args
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
} finally {
    Pop-Location
}
