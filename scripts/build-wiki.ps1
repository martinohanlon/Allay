<#
.SYNOPSIS
  Add the Minecraft Wiki pages in graph\wiki_pages.txt to the graph, so the agent can answer how-to and tips questions (search_wiki).

.DESCRIPTION
  Fetches the pages from minecraft.wiki (10 pages, 10 requests, once: they are cached in data\wiki-cache), splits them into sections and
  chunks, embeds each chunk with the local nomic-embed-text model through Ollama (cached too, so rebuilding costs nothing), and writes
  them into data\world.rl with a vector index and a full-text index. Replaces any earlier wiki in the store.
  The first run embeds about 700 chunks: roughly four minutes on a laptop CPU. Needs Ollama running with the embedding model
  (scripts\check-models.ps1 -Embed, or `ollama pull nomic-embed-text`) and the store free (stop start-agent and relate serve).
  Run it AFTER build-graph: build-graph replaces the whole store, wiki included.
  The wiki text is CC BY-NC-SA 3.0. It stays on your machine (data\ is git-ignored); it is never committed or shipped.
  Extra arguments go to `python -m graph.wiki`: --dry-run (fetch and chunk only), --refresh (fetch the pages again), --pages FILE, --store PATH.

.EXAMPLE
  scripts\build-wiki.ps1
  scripts\build-wiki.ps1 --dry-run
#>
. (Join-Path $PSScriptRoot "_common.ps1")
$py = Get-VenvPython
if ($args -notcontains "--dry-run") {
    if (-not (Find-Ollama)) { throw "Ollama not found. Install it (winget install Ollama.Ollama)." }
    try { Invoke-RestMethod "$OllamaUrl/api/version" | Out-Null }
    catch { throw "Ollama is not running at $OllamaUrl. Start it (the Ollama app, or: ollama serve)." }
}
$ErrorActionPreference = "Continue"
Push-Location $Root
try {
    & $py -m graph.wiki @args
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
} finally {
    Pop-Location
}
