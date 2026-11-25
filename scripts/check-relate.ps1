<#
.SYNOPSIS
  Check that Relate does what the design needs on this machine (spike\relate_checks.py).

.DESCRIPTION
  Vector index and search, full-text, file store reopen, thread rules, transactions, Cypher features, and a 20,000 x 768
  vector scale test. Prints PASS or FAIL per check. Uses in-memory and temp stores only.
#>
. (Join-Path $PSScriptRoot "_common.ps1")
$py = Get-VenvPython
$ErrorActionPreference = "Continue"   # Python's stderr is shown as it is; the exit code decides
Push-Location $Root
try {
    & $py (Join-Path $Root "spike\relate_checks.py")
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
} finally {
    Pop-Location
}
