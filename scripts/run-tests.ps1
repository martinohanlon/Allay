<#
.SYNOPSIS
  Run the tests (pytest). The graph tests build a throwaway store from the Paper jar and are skipped if the jar is missing.

.DESCRIPTION
  Extra arguments go to pytest, for example -k furnace or -x.
  The tests never touch data\world.rl and never call the models.

.EXAMPLE
  scripts\run-tests.ps1
  scripts\run-tests.ps1 -k furnace
#>
. (Join-Path $PSScriptRoot "_common.ps1")
$py = Get-VenvPython
$ErrorActionPreference = "Continue"   # Python's stderr is shown as it is; the exit code decides
Push-Location $Root
try {
    & $py -m pytest -q @args
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
} finally {
    Pop-Location
}
