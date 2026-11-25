<#
.SYNOPSIS
  Build the domain graph from the Paper jar into a Relate store (data\world.rl).

.DESCRIPTION
  Recipes, gathering actions (mine, kill, shear and their drops), mobs, biomes, spawns, structures, dimensions and
  ore placement, plus the full-text name index. Takes about a second. An existing store is replaced.
  Relate lets one process open the store, so stop the agent and `relate serve` first.
  Extra arguments go to `python -m graph.build`: --out PATH, --jar PATH, --dry-run.

.EXAMPLE
  scripts\build-graph.ps1
  scripts\build-graph.ps1 --dry-run
#>
. (Join-Path $PSScriptRoot "_common.ps1")
$py = Get-VenvPython
$ErrorActionPreference = "Continue"   # Python's stderr is shown as it is; the exit code decides
Push-Location $Root
try {
    & $py -m graph.build @args
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
} finally {
    Pop-Location
}
