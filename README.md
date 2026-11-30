# Allay

*Ask Allay.* A Minecraft helper named for the little blue mob that fetches things for you. Type `/allay what am I missing for an
iron pickaxe?` and it looks at what you are holding, works out the recipe route from the game's own data, and tells you what is left.

<p align="center"><img src="docs/screenshots/minecraft-get-started-response.png" width="800" alt="In Minecraft chat, /allay how do I get started? is answered in a few lines from the wiki's Beginner's guide, which the reply names"></p>

**Demo video: https://youtu.be/sV5UaZ04HIU**

Allay runs **entirely on one machine**: the graph database is embedded in the agent
([Relate by Neo4j](https://relatedb.ai)), the language model and the embedding model are local
([Ollama](https://ollama.com)). No cloud, no API keys. It is meant to sit on the same machine as a Minecraft server.

Built for the [Relate by Neo4j hackathon](https://neo4j.com/blog/graph-database/announcing-the-relate-by-neo4j-hackathon-2026-build-ai-agents-on-an-embedded-graph-database/)
(theme "Context, Connected"). This project incorporates the ideas of [MineCorp](https://github.com/martinohanlon/minecorp)
(graph model, read-only purpose-built tools, result budgets, benchmark method), and ports its jar parsers from Neo4j to Relate.

> **Status.** Working end to end: the graph builder, the agent (six read-only tools and a tool-calling loop on a local model), the
> live-state graph, the HTTP service, the Paper plugin (which can start the agent itself), a one-command installer for a new or an
> existing server, wiki search over ten Minecraft Wiki tutorials, `/allay-explain`, a terminal chat, and an eval set that compares models
> with and without the graph. Everything has been tried in a real Minecraft client, including wiki answers, `/allay-explain` and the plugin
> starting the agent. [docs/design.md](docs/design.md) describes how it is built.

## TL;DR

- **Ask in Minecraft chat, get an answer from the game's own data.** `/allay <question>` is answered from a graph built from the server's own
  jar: recipes, mining and drops, spawns, biomes, ore heights.
- **It knows what you are holding.** The plugin sends a snapshot of the asking player with every question, it is written to the graph, and
  "what am I missing for an iron pickaxe?" subtracts your inventory from the recipe route.
- **The graph is stored in [Relate](https://relatedb.ai).** One embedded file (`data/world.rl`) holds the game data, the live player state and
  ten Minecraft Wiki tutorials (vector and keyword search together), so how-to questions ("why shouldn't I dig straight down?") are answered
  too, with the wiki page named.
- **Model + graph is far better than the model alone.** The same small local 4B model got 8 of 36 questions right on its own and 36 of 36 with
  the graph (see the results table below for the caveats).
- **Show your working.** `/allay-explain` opens a book with your last five questions, the answers and the sources behind each (the recipe or
  route, the wiki page, your own inventory), with the graph path each one walked.
- **Everything runs offline on one machine.** Relate in-process, a small local chat model and a local embedding model through Ollama.
  No cloud, no API keys.

## Install

You need [Ollama](https://ollama.com/download) (the installer offers to install it on Windows), Python 3.10+, and a Minecraft Java client.
Everything else is fetched for you: the models, the game data, the plugin.

**A new server** (Allay sets up Paper for you):

```powershell
git clone https://github.com/martinohanlon/Allay.git; cd Allay
copy .env.example .env             # optional: choose models, ports, folders (every line has a default)
scripts\install.ps1                # models, game data, graph, wiki, plugin; asks before installing Ollama or Java
scripts\start.ps1 -AcceptEula      # the agent and the server together; read https://aka.ms/MinecraftEULA first
```

Join `localhost` and type `/allay where do I find diamonds?`. (`start` runs the agent and then the server; because the plugin also starts
the agent (see "How the plugin starts the agent" below), `scripts\start-server.ps1` on its own works too.)

**A server you already have** (Paper 26.2 or newer; your world and settings are not touched):

```powershell
scripts\install.ps1 --server D:\games\survival    # adds the plugin and its config to that server, builds the graph from its jar
# restart your server (not /reload), then in the game: /allay what am I missing for an iron pickaxe?
```

That is all. The plugin **starts the agent itself** when the server starts and stops it when the server stops, so there is no second
program to run. (If an agent is already running, for example one you started by hand, the plugin uses it and leaves it alone.)

On Linux or macOS use `scripts/install.sh` and `scripts/start.sh` with the same arguments (`--accept-eula`, `--server PATH`).

What `install` does, in order (each step is skipped if already done, so it is safe to run again; `--check` reports without changing anything):

1. **Looks at the server.** For `--server`: finds the type and Minecraft version, and stops early with a reason if Allay cannot run there
   (a vanilla, Fabric or Forge server has no plugins; Folia is not supported; the plugin needs Minecraft 26.2 or newer).
2. **Ollama and models.** Starts Ollama if it is installed but not running; pulls only what is missing: the chat model (`ALLAY_MODEL`) and,
   unless `--no-wiki`, the embedding model (`ALLAY_EMBED_MODEL`, 275 MB). The default chat model is about 2.5 GB.
3. **Game data.** Finds the jar that holds the recipes, loot tables and world generation in your server folder (Paper's merged jar, or the
   inside of a vanilla `server.jar`), so the graph matches *your* version. Only if there is none does it download Paper's data for that version.
4. **Graph and wiki.** Builds `data/world.rl` (a second) and adds the wiki tutorials. **The wiki is on by default**: it is what answers
   how-to and "why" questions, and costs a 275 MB model and about four minutes the first time (cached after). `--no-wiki` leaves it out.
5. **Plugin.** Copies the plugin jar into `plugins/` (replacing an older Allay jar) and writes `plugins/Allay/config.yml`: the agent's
   address, a random shared secret, and the `agent-start` block (this machine's Python and the Allay folder) that lets the plugin start the
   agent. A config you have edited is kept, and the installer says if it no longer matches; one from an earlier install gets the
   `agent-start` block added.

Where the plugin jar comes from, in order: `--plugin-jar PATH`; a jar already in `dist/` or `plugin/target/`; the latest GitHub release
(`martinohanlon/Allay`, checked against its `.sha256` file); built from source if a JDK 25 and Maven are present. Each release carries the
plugin jar and its checksum, so a normal install needs no JDK or Maven. **No release is published yet**: until the first one is, the jar
comes from your own build (`scripts\build-plugin`) or `--plugin-jar`.

Other options: `--no-wiki`, `--skip-models`, `--yes` (answer yes to everything, including installing Ollama and Java), `--no-autostart`
(you run `scripts\start-agent` yourself), `--agent-url URL` (the agent on another machine: the traffic is plain HTTP, so keep it on a
network you trust; use `--no-autostart` too), `--force-config`, `--force` (ignore the version check).

**How the plugin starts the agent.** `plugins/Allay/config.yml` has an `agent-start` block (`enabled`, `command`, `working-dir`). When the
server starts, the plugin checks whether an agent already answers; if not it runs the command in the Allay folder (so the agent reads
your `.env` and `data/` there), gives it the shared secret from the plugin's config, writes its output to `plugins/Allay/agent.log`, and
logs "The agent is ready" once it answers (loading the model can take a minute). When the server stops, it stops the agent it started.
If it cannot start it, the server log says why and `/allay` answers "not available" until you start the agent by hand. The agent's port
comes from `.env` (`ALLAY_PORT`) and the plugin's `agent-url` must match it; the installer writes both from the same setting.

## Quick start (development)

Needs Python 3.10+, Java 25+ (for Paper), and [Ollama](https://ollama.com/download) (`winget install Ollama.Ollama` on Windows).
Developed on Windows 11; the bash scripts are for Linux and macOS (see [Platforms](#platforms)).

```powershell
git clone https://github.com/martinohanlon/Allay.git; cd Allay
copy .env.example .env    # optional: choose models, data folder, secret, port (every line has a default)
scripts\setup.ps1          # Python environment, dependencies, and pull the local models (several GB)
scripts\install-java.ps1   # only if you do not have Java 25+ (open a new terminal afterwards)
scripts\get-server.ps1     # download Paper and extract the game data (recipes, loot, world generation)
scripts\build-graph.ps1    # build the graph into data\world.rl (about a second)
scripts\build-wiki.ps1     # optional: add ten wiki tutorials for how-to questions (about four minutes the first time; needs Ollama)
scripts\run-tests.ps1      # check the graph, the tools and the loop (no model needed)
scripts\view-graph.ps1     # draw part of it in your browser
scripts\chat-with-agent.ps1 "where do I find diamonds?"   # ask the agent (needs Ollama running)
```

To play it in Minecraft (three terminals; `server/` is git-ignored):

```powershell
scripts\build-plugin.ps1                # builds the plugin, runs its tests, installs it and its config (needs Maven and a JDK)
scripts\start-agent.ps1                 # the agent service on 127.0.0.1:8765 (stop relate serve first: one process owns the store)
scripts\start-server.ps1 -AcceptEula    # Paper with the plugin; read https://aka.ms/MinecraftEULA before passing -AcceptEula
```

Join `localhost` with a Java 26.2 client, put something in your inventory and ask `/allay what am I missing for an iron pickaxe?`.
Without Minecraft, `scripts\chat-with-agent.ps1 --state examples\player-iron.json "what am I missing to make an iron pickaxe?"`
plays a player from a JSON file (see [Live state](#live-state)).

On Linux or macOS use the `.sh` version of each script (`scripts/setup.sh`, and so on).

## Scripts

Every script has a PowerShell version (`.ps1`) and a bash version (`.sh`) with the same name and arguments, except where the
table says otherwise. Run them from anywhere; they find the project folder themselves. Scripts that use Python need `setup` first.

| Script | What it does |
|---|---|
| `install` | The whole install, for a new server or one you already have (`--server PATH`): models, game data, graph, wiki, plugin with its config. See [Install](#install). `--check` reports and changes nothing; `--no-wiki`, `--skip-models`, `--yes`, `--plugin-jar`, `--agent-url`, `--no-autostart`, `--force-config`, `--force`. Runs `setup -SkipModels` first. |
| `start` | For the new-server install: starts the agent in the background (log in `data/agent.log`), waits for it, then runs the server in this window; stopping the server stops the agent. `-AcceptEula` / `--accept-eula` once, after reading the EULA; `-Memory` / `--memory`. |
| `setup` | Creates `.venv`, installs the project with its `dev` and `viz` extras, checks Ollama and pulls the models in `scripts/models.txt`. `-SkipModels` (`--skip-models`) skips Ollama entirely. Safe to run again. |
| `install-java` | Installs Eclipse Temurin JDK 25 (winget on Windows; brew or apt elsewhere). Only needed if `java -version` is older than 25. Open a new terminal afterwards. |
| `get-server` | Downloads the pinned Paper build (`scripts/paper-version.txt`), checks its SHA-256, and runs it once in patch-only mode to create `server/versions/<version>/paper-<version>.jar`, the jar that holds the game data. It does not start a server and does not touch the Minecraft EULA. `-Version` / `--version` picks another Minecraft version; `-Force` / `--force` downloads again. Skips when the data jar already exists. |
| `build-graph` | Builds the domain graph from that jar into a Relate store, `data/world.rl` (replaced each time). Extra arguments go to `python -m graph.build`: `--dry-run` (parse and report only), `--out PATH`, `--jar PATH`. |
| `build-wiki` | Adds the Minecraft Wiki pages listed in `graph/wiki_pages.txt` (ten tutorials) to the store, so the agent gets a `search_wiki` tool. Fetches them once (10 requests, cached in `data/wiki-cache`), splits them into sections and chunks, embeds each chunk with the local `nomic-embed-text` model (cached too: about four minutes the first time on a laptop CPU, seconds after) and writes them with a vector index and a full-text index. Run it **after** `build-graph`, which replaces the whole store. Needs Ollama running and the store free. `--dry-run` fetches and chunks only; `--refresh` fetches the pages again. The wiki text is never committed or shipped (see [Licence](#licence)). |
| `view-graph` | Runs a Cypher query on the store and opens the result as an interactive graph in your browser (`data/view.html`). The query must return nodes, relationships or paths. With no query it draws how an iron pickaxe is made. Extra arguments: `--store`, `--out`, `--no-open`. |
| `show-trace` | Prints the decision traces readably: the question, what the agent knew about the player, each tool call with its time, the token counts and the answer. No arguments: the last question. `--results` adds the text each tool returned (what the model actually read, the usual answer to "why did it say that?"); `--last N`, `--list` (one line per question), `--id ABC` (a request id prefix), `--file PATH`. |
| `start-agent` | Starts the agent service the plugin talks to: `POST /ask` on `127.0.0.1:8765` (`GET /health`). Needs Ollama running and the store free. Creates a random shared secret in `.agent-secret` (git-ignored) the first time, unless `ALLAY_SECRET` is set. |
| `build-plugin` | Builds the Paper plugin with Maven (running its JUnit tests; `-SkipTests` / `--skip-tests` skips them), copies the jar to `server/plugins`, and writes the plugin's `config.yml` once with the same secret as `start-agent` (delete it to regenerate). Needs a JDK 25 and Maven 3.9 (`install-java` covers the JDK; Maven you install yourself). |
| `start-server` | Starts the Paper server in `server/` with the plugin. Fetches the pinned launcher through `get-server` if there is none. Never accepts the Minecraft EULA for you: pass `-AcceptEula` (`--accept-eula`) once, after reading it. `-Memory` / `--memory` sets the heap (default 2G, leaving room for the model). |
| `run-tests` | Runs pytest (the plugin's JUnit tests run in `build-plugin`). Arguments pass through (`-k furnace`, `-x`). The graph, tool and loop tests build a throwaway store and use a scripted fake model; they never touch `data/world.rl` and never call a real model. Skipped when the Paper jar is missing. |
| `chat-with-agent` | Talks to the agent in the terminal, a stand-in for the plugin. A question as the argument answers once; no argument starts an interactive chat (`/trace`, `/model NAME`, `/quit`). `--trace` shows each tool call with its time and the model's token counts; `--model` and `--store` override the settings; `--state FILE` plays a player from a JSON snapshot (re-read before every question, as the plugin sends one with every question). Flags answers that would look wrong in Minecraft chat (over 6 lines, a line over 100 characters, markdown). |
| `run-evals` | Compares local models on 36 questions (44 with a wiki loaded), with the graph (the agent) and without it (the model alone). Arguments: `--models M1 M2`, `--arms graph,bare`, `--repeats N`, `--only recipe,where` (types or ids), `--list` (questions and golds, no model calls), `--report FILE` (print a saved run). Saves each run to `data/evals/`. Several minutes per model per arm on a CPU. |
| `check-relate` | Checks that Relate does what the design needs on this machine: vector index and search, full-text, file-store reopen, thread rules, transactions, Cypher features, and a 20,000 x 768 vector scale test. Prints PASS or FAIL per check. (`spike/relate_checks.py`) |
| `check-models` | Measures local models: tokens per second, tool-choice reliability (6 questions x 3 runs) and a question-to-answer round trip. No names: the chat models in `scripts/models.txt`. `-Embed` (`--embed`) also times the embedding model. Several minutes per model on a CPU. (`spike/model_smoke.py`) |

Other files in `scripts/`:

| File | Purpose |
|---|---|
| `models.txt` | The local models `setup` pulls and `check-models` measures, one per line. |
| `paper-version.txt` | The Minecraft / Paper version everything is built from (26.2). |
| `view_graph.py`, `chat.py` | The programs behind `view-graph` and `chat-with-agent`. |
| `_common.ps1`, `_common.sh` | Shared helpers, sourced by the other scripts. |

### Platforms

The `.ps1` scripts were run on Windows 11 with Windows PowerShell 5.1. The `.sh` scripts are syntax-checked
(`bash -n`) but **have not been run on Linux or macOS**. The Python side (Relate, the parsers, the tests) is the same everywhere
Relate's Python wheel is available; it works on Windows 11 with Python 3.13.

## Local models

Measured on an Intel Core Ultra 7 355 (8 cores), 32 GB RAM, **CPU only** (no discrete GPU), through Ollama:

| Model | Right tool + argument | Generation | Question to final answer |
|---|---|---|---|
| `qwen3:4b-instruct-2507-q4_K_M` (default) | 18/18 | 12.3 tok/s | 10 s |
| `qwen3:8b` (optional: `ollama pull qwen3:8b`, then `ALLAY_MODEL=qwen3:8b`; not pulled by setup or install) | 18/18 | 6.8 tok/s | 15 s |

The plain `qwen3:4b` tag is a thinking-only build: it spent hundreds to thousands of tokens reasoning, took 94 s for the same
round trip, and is not used. Embeddings: `nomic-embed-text`, 768 dimensions. These are six easy questions, so they show speed
and basic tool-choice reliability, not answer quality. Details and method: [spike/README.md](spike/README.md).

### Does the graph help? The eval

`scripts\run-evals.ps1` asks 36 questions in 9 types (recipes, ore heights, drops, spawns, tools, routes, misspelt names, things the
agent cannot do, things that do not exist) of the same model twice: once as the agent with the graph, once alone with no tools. The right
answers are computed from the graph and scored deterministically, so the only cost is time. Default model, one run each:

<p align="center"><img src="docs/screenshots/eval-table.png" width="640" alt="Model alone: 8 of 36 right, median 0.5 s. Model plus graph: 36 of 36 right, median 1.6 s. Times on an RTX A4000 laptop GPU"></p>

| | Right | Median time per answer, CPU | Median time per answer, GPU |
|---|---|---|---|
| Model alone | 8 / 36 | 2 s | 0.5 s |
| Model + graph | 36 / 36 | 10 s | 1.6 s |

CPU: Intel Core Ultra 7, 32 GB. GPU: NVIDIA RTX A4000 laptop (8 GB), same model, run once. On the GPU the game-data questions
scored the same (36 / 36 with the graph).

The model alone gets nothing right on recipes beyond one, on ore heights, on drops, or on routes (it does well only on "refuse" and "does not
exist" questions); with the graph it gets recipes, ore heights, drops, tools and routes right. That gap is the point of the project.
The number comes with caveats:

- **The golds come from the graph the agent reads.** This measures faithful retrieval of this server's data, not whether the data is
  right, and a model alone can only match it by remembering the game from training.
- **The agent was tuned on this set.** I fixed the failures the first runs showed (a layout the model misread, a bare "iron" that matched
  dozens of things, a model that skipped the tools), so the 36/36 is the result after tuning, not a fresh test. The first run, before any
  fix, was 28/36 (30/36, then 35/36 after the first rounds). There is no held-out set.
- **One run, temperature 0, one model.** No confidence interval; the 8B model is not compared.
- **Wiki and guard questions (added later).** With the wiki loaded the set is 44 questions: the 36 above, 2 recipe-count questions that
  look like advice but are game data (they must not go to the wiki) and 6 wiki questions. The latest full run of the agent on it was
  **44 / 44** (CPU laptop: median 12 s; a wiki answer takes 30 to 55 s). Read that with care: the wiki questions and the routing rules were developed
  against these same six, and the run before the last fix was 43/44 and an earlier one 42/44, so expect misses on new wiki questions.
  The model-alone arm was not re-run on the 8 new questions.
- About 10 s per answer on this CPU, with a cold first answer of about 20 s while the model loads.
- **On a GPU** the full 44-question run scored 42 / 44 (median 1.6 s; wiki answers 2 to 5 s instead of 30 to 55 s). The two misses were wiki-routing
  questions (`wiki-portal-obsidian`, `wiki-none-wolf`); with one run each, treat 42 vs 44 as noise until repeated (`--repeats`).

## How it uses Relate

**Mode: a single file, opened in-process.** The whole store is one file, `data/world.rl` (about 4 MB of game data, about 33 MB with the wiki
passages). The agent opens it with `relate.connect(path)`: there is no database server, and nothing else to install or keep running.
The store is not committed (`.gitignore` excludes it and the wiki text is not for redistribution): `scripts/install` builds it from your
server's own jar in about a second and the wiki from its cache.

**Why a single file.** It sits beside the Minecraft server, is trivial to copy, back up or delete, and is rebuilt from the server's jar in a
second, so it is disposable. Opening it in-process is what lets a helper start with the game and work with no network.

**What is in the one store**: three graphs, joined by the nodes they share.

| Graph | Built | What it is |
|---|---|---|
| Domain | `scripts/build-graph`, from the jar | items, recipes, stations, mine/kill/shear actions with drops, mobs, biomes, spawns, structures, ore placement (about 6,300 nodes) |
| Live state | by the service, on each question | `(Player)-[:HOLDS {count}]->(Item)` and `(Player)-[:IN_BIOME]->(Biome)`, written from the snapshot the plugin sends, so an inventory is joined to the same `Item` nodes the recipes use |
| Wiki | `scripts/build-wiki` | `(WikiPage)-[:HAS_SECTION]->(WikiSection)-[:HAS_CHUNK]->(WikiChunk)`, 703 passages with an embedding each |

**Relate features used.** Cypher for every read and write; uniqueness constraints on node ids; a full-text index (`names`) for finding things
by name with prefix and typo tolerance; a vector index (`wiki_chunk_embedding`, cosine, 768 dimensions) and a full-text BM25 index
(`wiki_text`) on the wiki passages, queried with `SEARCH` and fused in Python (Relate's own hybrid `COMBINE` is a preview feature).

**What to know.** Relate lets one process open a store file, so the agent opens it on a single worker thread and everything else, including
`build-graph`, needs the agent stopped. Rebuilding replaces the file, which also clears the live state (the next question writes it
again). Everything else in the store can be rebuilt from the jar and the cached wiki pages.

## The graph

`python -m graph.build` (or `build-graph`) reads the Paper jar and writes one Relate store. About a second, about 4 MB:

| Part | What is in it |
|---|---|
| Recipes | 1,585 recipes with items, item classes (Minecraft tags, such as "Planks"), stations, and a flag for recipes that need no crafting table |
| Gathering | 1,166 actions: mine a block, kill or shear a mob, with the drops, the conditions on them, and the tool needed |
| World | 66 biomes, 90 mobs and 795 spawn links, 34 structures, 3 dimensions, 40 ore placements with real block heights |
| Search | A full-text name index over items, mobs, blocks, biomes and structures (prefix `pickax*` and fuzzy `pickaxe~` terms) |

The parsers in `graph/` are ported from MineCorp, which documents the model in more detail
([ontology](https://github.com/martinohanlon/minecorp/blob/main/docs/ontology.md)). Two things to know when querying:

- An ingredient can be a **class**: a furnace needs 8 of "Stone Crafting Materials", which includes Cobblestone.
- 19 recipes create nothing: the armor trims and the repair recipe.

The route to an iron pickaxe, drawn by `scripts\view-graph.ps1` (green items, violet recipes, light-blue mine actions, pink blocks). The pickaxe recipe
asks for the class "Iron Tool Materials"; the graph says an iron ingot is in it, two recipes make an ingot from raw iron, and mining two kinds of
ore gives raw iron. Click the picture for the scalable version.

<p align="center"><a href="docs/screenshots/iron-pickaxe-graph.svg"><img src="docs/screenshots/iron-pickaxe-graph.png" width="800" alt="Graph of the iron pickaxe route: Iron Pickaxe is created by a recipe that requires the class Iron Tool Materials, which includes Iron Ingot; Iron Ingot is created by smelting and blasting recipes that require Raw Iron; Raw Iron is created by Mine Iron Ore and Mine Deepslate Iron Ore, which target the ore blocks"></a></p>

```cypher
MATCH p = (:Item {name:'Iron Pickaxe'})<-[:CREATES]-(:Recipe)-[:REQUIRES]->(:ItemClass {name:'Iron Tool Materials'})
          -[:INCLUDES]->(:Item {name:'Iron Ingot'})<-[:CREATES]-(:Recipe)-[:REQUIRES]->(:Item {name:'Raw Iron'})
          <-[:CREATES]-(:Mine)-[:TARGETS]->(:Block)
RETURN p
```

### The wiki (optional)

`scripts\build-wiki` adds a second graph beside the game data, from ten Minecraft Wiki tutorials (the list is `graph/wiki_pages.txt`: the
Beginner's guide, Tips and tricks, Mining, Mining/Diamonds, Smelting, Shelters, Hunger management, Gathering food, Nether portals,
Trading). About 700 chunks of about 220 tokens:

```
(:WikiPage)-[:HAS_SECTION]->(:WikiSection)-[:HAS_CHUNK]->(:WikiChunk {text, path, pageTitle, url, embedding})
(:WikiSection)-[:SUBSECTION_OF]->(:WikiSection)
VECTOR INDEX wiki_chunk_embedding (cosine, 768 dimensions)   FULLTEXT INDEX wiki_text (BM25, chunk text and section path)
```

`search_wiki` asks both indexes for their best chunks and fuses the two rankings with reciprocal rank fusion in Python (Relate's own
hybrid `COMBINE` is a preview feature), so a chunk both searches find ranks highest. Two checks keep the small model from
answering from nothing: a passage must be close enough to the question (cosine at least 0.79; below 0.83 it is marked `weak`), and it
must contain at least a third of the question's key words. Both numbers were set from measurements, not guessed. `nomic-embed-text`
scores are compressed: the best score was 0.82 to 0.92 for 18 questions the pages cover and 0.75 to 0.90 for 12 they do not, so the
score alone cannot say "the wiki has nothing". The word check is what stops "how do I tame a wolf?" being answered from a loosely related
shelter passage (before it, the 4B model made up an answer).

The wiki is community-written and the game data is authoritative for recipes, drops, spawns and heights, so the tool says so and the
prompt keeps `search_wiki` away from those questions.

A 4B model is unreliable at choosing between six tools, so the loop helps (`agent/loop.py`). If the model answers without a tool, or says it
could not find something, and the wiki is *confident* about the question (at least two passages that are not weak and hold two thirds of
its key words; measured, much stricter than the tool's own filters), the loop runs `search_wiki` itself and shows the model the result.
It does not do this for a question that names an item, mob or block and has had no tool yet (that gets the general reminder, which names
both kinds of tool), so a data question like "what do I need to mine obsidian?" is not steered to the wiki. A truly off-topic question
finds no confident passages and keeps its refusal. The trace marks a loop-made lookup (`usage.wikiLookup`).

### Viewing the graph

1. **In the browser**: `scripts\view-graph.ps1 "MATCH p = (b:Biome {name:'Desert'})-[:SPAWNS]->(:Mob) RETURN p"`.
2. **In Neo4j Browser**: `relate serve --database data\world.rl --read-only --bolt 7687 --http 7474`, open
   <https://browser.neo4j.io>, choose `neo4j://`, enter `127.0.0.1:7687`, user `relate`, and the password from
   `data/world.rl.auth-token`.
3. **In the terminal**: `relate --database data\world.rl --read-only --mode table "MATCH (m:Mob) RETURN m.name LIMIT 10"`
   (the Relate CLI is a separate install: <https://relatedb.ai/docs/get-started/install/>).

Relate lets **one process** open a store file for writing, so stop the agent (and `relate serve`) before rebuilding the graph.

## The agent

A hand-written tool-calling loop (no framework) on a local model through Ollama, over the graph. Each question gets at most 4 model
calls; the last one may not use tools, so the model must answer. Every question writes a decision trace (question, tool calls with
arguments and timings, token counts) to `data/traces.jsonl`, plus the text each tool returned to the model and, for a question
from a player, who asked and what the agent knew about them (their inventory as `{item: count}`, biome, position). Read it with
`show-trace`. The player's uuid and inventory are in this local file: it is git-ignored, but do not share it unread.

| Tool | Answers |
|---|---|
| `get_recipes` | How to craft or smelt one item: station, ingredients, layout. A category name ("planks") shows its simplest member; a generic name ("pickaxe") shows each kind. |
| `what_do_i_need` | The whole route from raw materials: ordered steps, what to gather, and where to get each (mine, kill, shear, with the tool needed). "Bed" picks the simplest colour and says so. |
| `where_to_find` | What mines or drops an item, ore heights and biomes, where a mob spawns and what it drops, what a biome or structure has. Biome lists are compressed ("every Overworld biome except Deep Dark, Mushroom Fields"). |
| `my_state` | The asking player's inventory, held item, dimension, biome, position, health and food. No arguments: the player comes from the request, not from the model. |
| `search_wiki` | Passages from the wiki tutorials for how-to, tips, why and what-is questions, each with its page, section and address. Offered to the model only when a wiki is loaded. Never for recipes, drops, spawns or heights: the game data is authoritative for those. |
| `find` | Name search across items, blocks, mobs, biomes and structures, with prefix, typo and plural handling. |

`what_do_i_need` is player-aware when the request carries a player: what they hold is subtracted (`fromYourInventory`), and `gather`
and `steps` are only what is still missing, with a one-line `summary` the small model can repeat.

Design points that come from running on a CPU (about 60 prompt tokens and 10 generated tokens per second): tool results are small
(2,500 characters, or 3,800 for a route) and drop whole entries from the end rather than cutting JSON; the system prompt and tool
descriptions are short; thinking is off. The tools are ported from [MineCorp](https://github.com/martinohanlon/minecorp)'s; the
Cypher runs on Relate with the changes noted in each file's header.

Settings are environment variables, all optional. Put them in a **`.env`** file: `copy .env.example .env` (git-ignored), then change what you
need; [.env.example](.env.example) lists every setting with its default and what it does. The agent, the build scripts and the helper
scripts all read that file; a variable set in your terminal wins over it, so `$env:ALLAY_MODEL = "qwen3:8b"` works for one run. Restart
`start-agent` after a change; `scripts/setup` also pulls whichever models the file names. (Code: `graph/envfile.py`, `agent/config.py`.)

| Variable | Default | Meaning |
|---|---|---|
| `ALLAY_DATA_DIR` | `data` | The folder for everything generated: the store, traces, eval results and the wiki cache. |
| `ALLAY_WIKI_CACHE` | `<data>/wiki-cache` | The downloaded wiki pages and their embeddings. |
| `ALLAY_JAR` | `server/versions/26.2/paper-26.2.jar` | The Paper jar `build-graph` reads. |
| `ALLAY_TIMEOUT`, `ALLAY_MAX_TOKENS`, `ALLAY_NUDGE` | `300`, `350`, `1` | Seconds per model call; the longest model reply; `0` turns off the loop's reminders and wiki lookup. |
| `ALLAY_MODEL` | `qwen3:4b-instruct-2507-q4_K_M` | The chat model (`qwen3:8b` is slower and stronger). |
| `ALLAY_STORE` | `<data>/world.rl` | The Relate store. |
| `ALLAY_OLLAMA_URL` | `http://localhost:11434` | Where Ollama is. |
| `ALLAY_EMBED_MODEL` | `nomic-embed-text` | The embedding model `search_wiki` uses for the question (it must be the one `build-wiki` used). |
| `ALLAY_NUM_CTX` | `4096` | The model's context window. |
| `ALLAY_MAX_TURNS` | `4` | Model calls per question. |
| `ALLAY_TRACE` | `<data>/traces.jsonl` | Where decision traces go; `off` turns them off. |
| `ALLAY_TRACE_RESULTS` | `1` | `0` leaves the text of each tool result out of the trace (a smaller file). |
| `ALLAY_SECRET` | (from `.agent-secret`) | The secret the service requires in the `X-Agent-Secret` header; the service will not start without one. Unset, `start-agent` makes a random one and `build-plugin` writes it into the plugin's config; set it in `.env` to choose your own (then run `build-plugin` again). |
| `ALLAY_HOST`, `ALLAY_PORT` | `127.0.0.1`, `8765` | Where the service listens. Keep it on this machine. |

### Live state

The plugin sends the asking player's state **with each question**, not as a stream of events and not through a tool that calls back
into Minecraft ([why](docs/design.md#the-graphs-in-the-one-relate-store)). The command runs on the server's main thread, so the plugin
reads the inventory (main, armor, off hand), held item, dimension, biome, position, health and food there and posts them in
`POST /ask`. The service writes them to the graph, replacing the player's last snapshot:

```
(:Player {uuid, name, dimension, x, y, z, health, food, holding, updatedAt})-[:HOLDS {count}]->(:Item)
(:Player)-[:IN_BIOME]->(:Biome)
```

The player is the one in the request. A private argument the model might send (`_player`) is dropped, and a snapshot cannot claim
another player's uuid, so one player cannot read another's state (tests cover both). A graph rebuild wipes live state; the next
question writes it again. What it cannot see: chests, nearby blocks and other players.

`POST /ask` takes `{playerUuid, question, state}` and returns `{requestId, answer, status, sources}`; the secret goes in `X-Agent-Secret`.

### Where an answer came from: `/allay-explain`

`/allay-explain` (permission `allay.explain`, everyone by default) opens a written book with the player's last five
questions, each answer, and its **sources**: a "game data" source for a recipe, route or place the tools looked up, a "wiki" source (a
link to the page and section) for a tutorial passage, and a "your state" source when your own inventory was used. Under each source is
the **graph path** the tool walked, for example `(Item {Iron Pickaxe})<-[CREATES]-(Recipe)-[REQUIRES]->(Item {Iron Ingot})`; a test runs
every pattern as a query, so each one shown is a path that exists in the graph. Sources are built by code from what each tool returned,
never by the model, so a source is something Allay really read. A wiki passage the search marked as weak is not listed, because the model
may not have used it. The history is kept by the service in memory (five exchanges per player, lost when the agent restarts); the plugin only
asks for the book (`POST /explain {playerUuid}`) and draws it. Ported from MineCorp's `/agent-explain`.

<p align="center">
<img src="docs/screenshots/minecraft-explain-1.png" width="48%" alt="The Allay notes book: contents page listing the last three questions">
<img src="docs/screenshots/minecraft-explain-3.png" width="48%" alt="The sources page for a wiki answer: a link to the Beginner's guide and the graph path from WikiPage through WikiSection to WikiChunk">
</p>

## Repository layout

```
allay/
AGENTS.md           working memory for AI agents and new contributors: how it works, status, gotchas, open items
docs/design.md      the design: architecture, Relate constraints, tools, wiki search, models
docs/               also the Devpost draft with the demo script, and screenshots
installer/          the logic behind scripts/install (server detection, models, plugin jar and config)
graph/              jar parsers (recipes, gathering, world), the Relate builder, and the wiki builder (`wiki.py`, `wiki_pages.txt`)
agent/              the tools, the tool-calling loop, the live-state graph (`live.py`), the HTTP service (`service.py`), the Ollama client, the prompt, settings
plugin/             the Paper plugin (Java, Maven): `/allay <question>` and `/allay-explain` plus the player snapshot; ported from MineCorp's
examples/           a player snapshot to try the live-state path without Minecraft
evals/              the eval questions (golds computed from the graph) and the model comparison runner
scripts/            everything you run (see Scripts)
spike/              feasibility checks and their results (Relate, local models)
tests/              pytest: the graph, the tools and the loop against known facts about the game
server/, data/      generated, git-ignored: the Paper download, the built store, traces and eval runs
```

## Design and status

- [docs/design.md](docs/design.md): the Relate constraints that shape the design, the architecture, the tool set, wiki search and its measured
  thresholds, the models.
- Tests: 239 pytest and 63 JUnit (`run-tests`, `build-plugin`).
- Not covered by the evals: the live-state questions (the eval harness cannot attach a player; those paths are checked by hand and in unit tests).
- Not tried: a machine with no Ollama or Java, an install from a downloaded release (none is published yet), Purpur or Spigot, and Linux or macOS.

## Licence

MIT, see [LICENSE](LICENSE). Ported code keeps its attribution in the file header; the Minecraft data is read from the server
jar you download yourself and is not redistributed.

Wiki text is not part of this repository. `build-wiki` fetches it from [minecraft.wiki](https://minecraft.wiki) onto your machine
(`data/wiki-cache/` and your store, both git-ignored). That text is [CC BY-NC-SA 3.0](https://creativecommons.org/licenses/by-nc-sa/3.0/):
it needs attribution (each chunk keeps its page title, section and address, and the tool returns them so answers can name the page),
it may not be used commercially, and anything built from it carries the same licence. Do not commit or share a store that contains it.
