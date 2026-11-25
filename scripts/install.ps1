<#
.SYNOPSIS
  Install Allay: the model, the game-data graph, the wiki tutorials and the plugin. A new server, or one you already have.

.DESCRIPTION
  scripts\install.ps1                          a new server: Allay sets up Paper in .\server for you
  scripts\install.ps1 --server D:\mc\survival  an existing Paper server: Allay adds itself; your world and settings are not touched
  scripts\install.ps1 --check                  look and report; change nothing

  Creates the Python environment, makes sure Ollama is there (offers to install it), downloads the models it is missing, builds the graph
  from the server's own jar (so it matches your Minecraft version), adds the wiki tutorials, and installs the plugin with its config.
  Safe to run again: finished steps are skipped. Arguments go to `python -m installer`; see `scripts\install.ps1 --help`:
  --no-wiki, --skip-models, --yes, --plugin-jar PATH, --agent-url URL, --force-config, --force, --check.

.EXAMPLE
  scripts\install.ps1 --server C:\games\my-paper-server
#>
. (Join-Path $PSScriptRoot "_common.ps1")
if ($args -contains "--help" -or $args -contains "-h") { Get-Help $MyInvocation.MyCommand.Path -Full; return }
& (Join-Path $PSScriptRoot "setup.ps1") -SkipModels        # .venv and dependencies; the installer pulls only the models it needs
$py = Get-VenvPython
$ErrorActionPreference = "Continue"   # Python's stderr is shown as it is; the exit code decides
Push-Location $Root
try {
    & $py -m installer @args
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
} finally {
    Pop-Location
}
