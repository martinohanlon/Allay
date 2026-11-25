<#
.SYNOPSIS
  Build the plugin with Maven, copy the jar into server\plugins, and write the plugin's config (with the shared secret) if it is not there yet.

.DESCRIPTION
  Needs a JDK 25 (scripts\install-java.ps1) and Maven (the MineCorp project has an install-maven script; any Maven 3.9 works).
  The config is written once from the agent's secret (ALLAY_SECRET or the file .agent-secret, created if missing), so the plugin and
  scripts\start-agent agree. Delete server\plugins\Allay\config.yml to regenerate it. Restart the server to load a new jar; avoid /reload.
  Add -SkipTests to build without running the JUnit tests.
#>
[CmdletBinding()]
param([switch]$SkipTests)

. (Join-Path $PSScriptRoot "_common.ps1")
if (-not (Find-Maven)) { throw "Maven (mvn) not found. Install Apache Maven 3.9 and put it on PATH." }
if (-not (Get-Command javac -ErrorAction SilentlyContinue)) { throw "A JDK 25 (javac) is required on PATH. Run scripts\install-java.ps1." }

$ErrorActionPreference = "Continue"      # Maven writes progress to stderr; the exit code decides
Push-Location (Join-Path $Root "plugin")
try {
    $goal = if ($SkipTests) { @("-DskipTests") } else { @() }
    mvn -B -q @goal package
    if ($LASTEXITCODE -ne 0) { throw "Maven build failed." }
} finally { Pop-Location }
$ErrorActionPreference = "Stop"

$plugins = Join-Path $Root "server\plugins"
New-Item -ItemType Directory -Force $plugins | Out-Null
Get-ChildItem (Join-Path $Root "plugin\target") -Filter "Allay-*.jar" | ForEach-Object {
    Copy-Item $_.FullName $plugins -Force
    Write-Host "Copied $($_.Name) to $plugins"
}

$configDir = Join-Path $plugins "Allay"
$config = Join-Path $configDir "config.yml"
if (-not (Test-Path $config)) {
    $port = if ($env:ALLAY_PORT) { $env:ALLAY_PORT } else { "8765" }
    New-Item -ItemType Directory -Force $configDir | Out-Null
    $text = "agent-url: `"http://127.0.0.1:$port`"`nshared-secret: `"$(Get-AgentSecret)`"`ntimeout-seconds: 120`n"
    [System.IO.File]::WriteAllText($config, $text, (New-Object System.Text.UTF8Encoding($false)))
    Write-Host "Created $config"
} else {
    Write-Host "Kept existing $config (delete it to regenerate from the agent's secret)"
}
