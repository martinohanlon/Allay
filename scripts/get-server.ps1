<#
.SYNOPSIS
  Download Paper and extract the game data the graph is built from.

.DESCRIPTION
  Downloads the Paper launcher for the pinned Minecraft version (scripts\paper-version.txt), verifies its SHA-256,
  then runs it once in patch-only mode. That makes server\versions\<version>\paper-<version>.jar, the jar that holds
  the recipes, loot tables and world generation data. The server itself is not started and the Minecraft EULA is not
  touched. Needs Java 25+ on PATH (scripts\install-java.ps1 installs Temurin).

.PARAMETER Version
  Minecraft version. Default: the pin in scripts\paper-version.txt.

.PARAMETER Force
  Download and patch again even if the data jar exists.
#>
[CmdletBinding()]
param(
    [string]$Version,
    [switch]$Force
)

. (Join-Path $PSScriptRoot "_common.ps1")
$api = "https://fill.papermc.io/v3/projects/paper"
$serverDir = Join-Path $Root "server"
New-Item -ItemType Directory -Force $serverDir | Out-Null

if (-not $Version) { $Version = (Get-Content (Join-Path $PSScriptRoot "paper-version.txt")).Trim() }
$dataJar = Join-Path $serverDir "versions\$Version\paper-$Version.jar"
if ((Test-Path $dataJar) -and -not $Force) {
    Write-Host "Already there: $dataJar (use -Force to download again)"
    return
}
if (-not (Get-Command java -ErrorAction SilentlyContinue)) {
    throw "Java not found on PATH. Run scripts\install-java.ps1 (Paper $Version needs Java 25+)."
}

# --- resolve, download, verify -------------------------------------------------
$build = Invoke-RestMethod "$api/versions/$Version/builds/latest"
if ($build.channel -ne "STABLE") { Write-Warning "Latest Paper build for $Version is $($build.channel), not STABLE." }
$dl = $build.downloads."server:default"
$jar = Join-Path $serverDir $dl.name
if (-not (Test-Path $jar)) {
    Write-Host "Downloading $($dl.name) ..."
    Invoke-WebRequest $dl.url -OutFile $jar
}
$hash = (Get-FileHash $jar -Algorithm SHA256).Hash.ToLower()
if ($hash -ne $dl.checksums.sha256) {
    Remove-Item $jar
    throw "Checksum mismatch for $($dl.name); deleted it."
}

# --- patch only: builds versions\<v>\paper-<v>.jar, does not start the server -----
$minJava = (Invoke-RestMethod "$api/versions/$Version").version.java.version.minimum
$javaOut = (cmd /c "java -version 2>&1" | Select-Object -First 1).ToString()
if ($javaOut -match '"(\d+)') {
    if ([int]$Matches[1] -lt $minJava) { throw "Paper $Version needs Java $minJava+, found: $javaOut" }
}
Write-Host "Extracting game data (downloads Mojang's server jar, a minute or so) ..."
Push-Location $serverDir
try {
    $ErrorActionPreference = "Continue"      # stderr output from java is not an error in itself
    java "-Dpaperclip.patchonly=true" -jar $jar
    $javaExit = $LASTEXITCODE
    $ErrorActionPreference = "Stop"
    if ($javaExit -ne 0) { throw "Paper patch step failed (exit $javaExit)." }
} finally {
    Pop-Location
}
if (-not (Test-Path $dataJar)) { throw "Expected $dataJar after patching, but it was not created." }
Write-Host "Ready: $dataJar ($([math]::Round((Get-Item $dataJar).Length / 1MB)) MB). Next: scripts\build-graph.ps1"
