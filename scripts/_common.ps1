# Shared helpers, dot-sourced by the other scripts: . (Join-Path $PSScriptRoot "_common.ps1")
$ErrorActionPreference = "Stop"
$Root = Split-Path $PSScriptRoot -Parent

# .env (copy .env.example): KEY=value lines become environment variables for this script and what it starts. One already set wins.
# The Python side reads the same file (graph\envfile.py), so both agree.
function Import-DotEnv {
    $file = if ($env:ALLAY_ENV_FILE) { $env:ALLAY_ENV_FILE } else { Join-Path $Root ".env" }
    if ($env:ALLAY_NO_ENV_FILE -or -not (Test-Path $file)) { return }
    foreach ($line in Get-Content $file) {
        $line = $line.Trim()
        if (-not $line -or $line.StartsWith("#")) { continue }
        if ($line.StartsWith("export ")) { $line = $line.Substring(7).TrimStart() }
        $i = $line.IndexOf("=")
        if ($i -lt 1) { continue }
        $key = $line.Substring(0, $i).Trim()
        $value = $line.Substring($i + 1).Trim()
        if ($value.Length -ge 2 -and ($value[0] -eq '"' -or $value[0] -eq "'") -and $value.IndexOf($value[0], 1) -gt 0) { $value = $value.Substring(1, $value.IndexOf($value[0], 1) - 1) }   # quoted: up to the closing quote
        else { $value = ($value -split " #", 2)[0].TrimEnd() }
        if (-not [Environment]::GetEnvironmentVariable($key)) { [Environment]::SetEnvironmentVariable($key, $value, "Process") }
    }
}
Import-DotEnv
$OllamaUrl = if ($env:ALLAY_OLLAMA_URL) { $env:ALLAY_OLLAMA_URL.TrimEnd("/") } else { "http://localhost:11434" }

function Get-VenvPython {
    $py = Join-Path $Root ".venv\Scripts\python.exe"
    if (-not (Test-Path $py)) { throw "No .venv yet. Run scripts\setup.ps1 first." }
    return $py
}

function Find-Ollama {
    # Ollama's installer adds itself to PATH, but a terminal opened before the install does not see it.
    $cmd = Get-Command ollama -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    $local = Join-Path $env:LOCALAPPDATA "Programs\Ollama\ollama.exe"
    if (Test-Path $local) { return $local }
    return $null
}

function Read-ModelList {
    # scripts\models.txt: one model per line, '#' starts a comment. Returns @{ Chat = ...; Embed = ... } style list.
    Get-Content (Join-Path $PSScriptRoot "models.txt") | ForEach-Object { $_.Trim() } | Where-Object { $_ -and -not $_.StartsWith("#") }
}

function Get-AgentSecret {
    # The secret the plugin and the agent service share: ALLAY_SECRET, else the file .agent-secret (created with a random value the first time).
    if ($env:ALLAY_SECRET) { return $env:ALLAY_SECRET }
    $file = Join-Path $Root ".agent-secret"
    if (-not (Test-Path $file)) {
        $bytes = New-Object byte[] 24
        [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
        [System.IO.File]::WriteAllText($file, (($bytes | ForEach-Object { $_.ToString("x2") }) -join ""))
        Write-Host "Created $file (the secret the plugin and the agent share)."
    }
    return (Get-Content $file -Raw).Trim()
}

function Find-Maven {
    # Put Maven on PATH for this session if scripts\..\install-maven put it somewhere a terminal opened earlier does not see.
    if (Get-Command mvn -ErrorAction SilentlyContinue) { return $true }
    $found = Get-ChildItem (Join-Path $env:LOCALAPPDATA "Programs") -Directory -Filter "apache-maven-*" -ErrorAction SilentlyContinue | Select-Object -Last 1
    if ($found) { $env:PATH = (Join-Path $found.FullName "bin") + ";" + $env:PATH; return $true }
    return $false
}
