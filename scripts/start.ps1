<#
.SYNOPSIS
  Start Allay and the Paper server it installed, together. Stopping the server stops the agent.

.DESCRIPTION
  For the new-server install (scripts\install.ps1 with no --server). Starts the agent service in the background (its log is
  data\agent.log), waits until it answers, then runs the server in this window (scripts\start-server). Never accepts the Minecraft EULA for
  you: read https://aka.ms/MinecraftEULA, then pass -AcceptEula once. With an existing server, start the agent with scripts\start-agent
  and start your server the way you always do.

.PARAMETER Memory
  Heap size for the server (default 2G; the model needs memory too).

.EXAMPLE
  scripts\start.ps1 -AcceptEula
#>
[CmdletBinding()]
param([string]$Memory = "2G", [switch]$AcceptEula)

. (Join-Path $PSScriptRoot "_common.ps1")
$py = Get-VenvPython
if (-not (Test-Path (Join-Path $Root "data\world.rl")) -and -not $env:ALLAY_STORE) { throw "No graph yet. Run scripts\install.ps1 first." }
try { Invoke-RestMethod "$OllamaUrl/api/version" | Out-Null }
catch { throw "Ollama is not running at $OllamaUrl. Start it (the Ollama app, or: ollama serve)." }
$env:ALLAY_SECRET = Get-AgentSecret
$port = if ($env:ALLAY_PORT) { $env:ALLAY_PORT } else { "8765" }
$dataDir = if ($env:ALLAY_DATA_DIR) { $env:ALLAY_DATA_DIR } else { Join-Path $Root "data" }
New-Item -ItemType Directory -Force $dataDir | Out-Null
$log = Join-Path $dataDir "agent.log"; $err = Join-Path $dataDir "agent.err.log"

Write-Host "Starting the agent (log: $log) ..."
$agent = Start-Process $py -ArgumentList "-m", "agent.service" -WorkingDirectory $Root -WindowStyle Hidden -PassThru `
    -RedirectStandardOutput $log -RedirectStandardError $err
try {
    $up = $false
    for ($i = 0; $i -lt 90 -and -not $up; $i++) {
        if ($agent.HasExited) { throw "The agent stopped at start-up:`n$((Get-Content $err -Tail 15 -ErrorAction SilentlyContinue) -join "`n")" }
        try { Invoke-RestMethod "http://127.0.0.1:$port/health" | Out-Null; $up = $true } catch { Start-Sleep -Seconds 1 }
    }
    if (-not $up) { throw "The agent did not answer on port $port within 90 seconds. See $err" }
    Write-Host "The agent is up. Starting the server ..."
    $serverArgs = @{ Memory = $Memory }
    if ($AcceptEula) { $serverArgs.AcceptEula = $true }
    & (Join-Path $PSScriptRoot "start-server.ps1") @serverArgs
} finally {
    if ($agent -and -not $agent.HasExited) {
        Write-Host "Stopping the agent ..."
        taskkill /PID $agent.Id /T /F | Out-Null      # the venv's python.exe starts the real one as a child: stop both
    }
}
