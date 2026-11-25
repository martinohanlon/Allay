<#
.SYNOPSIS
  Start the Paper server (server\) with the Allay plugin installed by scripts\build-plugin.

.DESCRIPTION
  Downloads the pinned Paper launcher (scripts\paper-version.txt) with a SHA-256 check if server\ has none (via scripts\get-server),
  then runs it. Needs Java 25+. The Minecraft EULA is never accepted for you: read https://aka.ms/MinecraftEULA, then pass -AcceptEula once.
  Start scripts\start-agent in another terminal first or the plugin will say the agent is not available.

.PARAMETER Memory
  Heap size for the server. The agent and the model need memory too: 2G is plenty for a small world on a 32 GB laptop.

.EXAMPLE
  scripts\start-server.ps1 -AcceptEula
#>
[CmdletBinding()]
param(
    [string]$Memory = "2G",
    [switch]$AcceptEula
)

. (Join-Path $PSScriptRoot "_common.ps1")
if (-not (Get-Command java -ErrorAction SilentlyContinue)) { throw "Java not found on PATH. Run scripts\install-java.ps1." }
$serverDir = Join-Path $Root "server"
$launcher = Get-ChildItem $serverDir -Filter "paper-*.jar" -File -ErrorAction SilentlyContinue | Select-Object -First 1
if (-not $launcher) {
    & (Join-Path $PSScriptRoot "get-server.ps1") -Force
    $launcher = Get-ChildItem $serverDir -Filter "paper-*.jar" -File | Select-Object -First 1
    if (-not $launcher) { throw "No Paper launcher jar in $serverDir after get-server." }
}
$eula = Join-Path $serverDir "eula.txt"
if ($AcceptEula) { Set-Content $eula "eula=true" }
elseif (-not (Test-Path $eula) -or -not (Select-String -Path $eula -Pattern "eula=true" -Quiet)) {
    throw "Minecraft EULA not accepted. Read https://aka.ms/MinecraftEULA then run again with -AcceptEula."
}
if (-not (Test-Path (Join-Path $serverDir "plugins\Allay-*.jar"))) { Write-Warning "The plugin is not installed: run scripts\build-plugin.ps1 first." }
Write-Host "Starting $($launcher.Name) with $Memory ..."
$ErrorActionPreference = "Continue"
Push-Location $serverDir
try { java "-Xms$Memory" "-Xmx$Memory" -jar $launcher.Name --nogui } finally { Pop-Location }
