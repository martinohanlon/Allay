<#
.SYNOPSIS
  Draw a Cypher result from the Relate graph as an interactive page in the browser.

.DESCRIPTION
  The query must RETURN nodes, relationships or paths. With no query it draws how an iron pickaxe is made.
  Writes data\view.html. Extra arguments go to scripts\view_graph.py: --store PATH, --out PATH, --no-open.
  Relate lets one process open the store, so stop the agent and `relate serve` first.

.EXAMPLE
  scripts\view-graph.ps1
  scripts\view-graph.ps1 "MATCH p = (b:Biome {name:'Desert'})-[:SPAWNS]->(:Mob) RETURN p"
#>
. (Join-Path $PSScriptRoot "_common.ps1")
$py = Get-VenvPython
$ErrorActionPreference = "Continue"   # Python's stderr is shown as it is; the exit code decides
Push-Location $Root
try {
    & $py (Join-Path $PSScriptRoot "view_graph.py") @args
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
} finally {
    Pop-Location
}
