# Allay: design

How Allay is built and why. A Minecraft helper that runs entirely on one machine: the graph database is embedded in the agent, the language model and the embedding
model are local. Built for the [Relate by Neo4j hackathon](https://neo4j.com/blog/graph-database/announcing-the-relate-by-neo4j-hackathon-2026-build-ai-agents-on-an-embedded-graph-database/)
(theme "Context, Connected"). The README is the user guide; [AGENTS.md](../AGENTS.md) is the working memory for contributors.

## 1. What it does and does not do

1. Answers players' questions in Minecraft chat (`/allay <question>`) from a graph of the game's own data, and knows what the asking player holds and where they are.
2. Runs with **no network and no cloud**: Relate (embedded graph), a local chat model and a local embedding model, all on the server machine.
3. Shows where an answer came from: `/allay-explain` opens a book with the sources and the graph path behind each one.
4. Sets up from the README: one install script for a new server or an existing one.

It does not act in the world (the agent is read-only), does not train or fine-tune a model, and does not reproduce all of [MineCorp](https://github.com/martinohanlon/minecorp)
(processes, trades, enchantments, memory library); the tool design, result budgets and benchmark method come from it.

## 2. Constraints from Relate that shape the design

Relate is pinned at 1.4.0 (sources in section 11); `scripts/check-relate` checks each of these on the local machine.

- **Embedded, one process per store.** A file store (`.rl`) allows one process to open it. So the **agent process owns the graph**; the builders run while the agent is stopped.
- **Thread-affine connections.** A `Connection` belongs to the thread that opened it; other threads get `WrongThread`. The service runs every query on **one DB worker thread** with a queue.
- **Vectors are supplied by the client.** The database does not embed. Search is **exact** (no ANN), dimensions 1 to 4096, cosine or euclidean. At this size (703 wiki chunks; a 20,000 x 768 test took about 47 ms) exact search is fine.
- **Index syntax:** `CREATE VECTOR INDEX ... FOR (n:Label) ON (n.prop) WITH [n.filterProp] OPTIONS {...}` and `MATCH (n) SEARCH n IN (VECTOR INDEX name FOR $q [WHERE ...] LIMIT k) SCORE AS s`. The `WHERE` may use only the `WITH` properties. `LIMIT` is required.
- **Full-text** is BM25 through `SEARCH n IN (FULLTEXT INDEX ...)`; `LIMIT` required, no `WHERE`.
- **Hybrid search (`COMBINE`) is preview-gated.** Vector and BM25 results are fused in Python (reciprocal rank fusion).
- **Cypher:** `CYPHER 25` only; no APOC or GDS; quantified paths and `SHORTEST` work; transactions are single-level.
- **Python:** `pip install relate-db`, `import relate`, `relate.connect(path)`. Synchronous API. The `relate` command-line tool (for `relate serve`) is a separate install.

## 3. Hardware and speed

Memory is not the limit; **speed is**. Measured through Ollama with the default model:

| Machine | Generation | Median per answer (graph) | Wiki answer |
|---|---|---|---|
| Intel Core Ultra 7 355 (8 cores), 32 GB, CPU only | 12.3 tok/s | 10 to 12 s | 30 to 55 s |
| Intel i9-11950H, 32 GB, NVIDIA RTX A4000 laptop (8 GB), models fully on the GPU | not measured | 1.6 s | 2 to 5 s |

On a CPU every extra token costs about a tenth of a second, which is the main design pressure: **few tool calls, short prompts, short answers.** The agent is built for the CPU case
(section 5), and the plugin tells the player it is thinking.

## 4. Architecture

```
Minecraft client
   | /allay <question>, /allay-explain
Paper server + thin plugin (Java)
   |  POST /ask {playerUuid, question, state}   (localhost, shared secret)
   |  POST /explain {playerUuid}
Agent service (one Python process, FastAPI)
   |-- agent loop: hand-written tool calling against Ollama
   |-- embedder: Ollama embeddings (the question, for wiki search)
   |-- DB worker thread --> Relate (file store, owned by this process)
Ollama (local): chat model + embedding model
```

- **Plain HTTP between plugin and service**: the plugin stays thin and the service can be tested without Minecraft (`scripts/chat-with-agent` stands in for the plugin).
- **No framework**: a small hand-written tool loop gives full control over prompts and tool descriptions, which a small local model needs.
- **Ollama** for both models: one install, one pull command, an OpenAI-compatible API, runs on Windows.
- **The agent owns the graph**, because the store is single-process. The plugin never touches it.

### The graphs in the one Relate store

1. **Domain graph (static, rebuildable).** Items, item classes, recipes (`Recipe`, `REQUIRES`, `CREATES`, stations), blocks, mobs, biomes, structures, mine/kill/shear actions with drops, spawns and ore placement.
   Built by `scripts/build-graph` from the server's own jar, so it matches the server's version: 1,585 recipes, 1,166 gathering actions, 66 biomes, 90 mobs, 13,084 relationships, about 1 s and 4 MB.
2. **Live-state graph (dynamic).** `(Player)-[:HOLDS {count}]->(Item)`, `(Player)-[:IN_BIOME]->(Biome)`, and the player's dimension, position, health, food and held item as properties. It is **written from a snapshot the plugin
   sends with every question**, replacing the previous one. The command already runs on the server's main thread, so the plugin reads the inventory (main, armor and off hand, stacks merged by item id) with no round trip;
   the state is as fresh as the question; the model cannot skip it; and the player comes from the request, so one player cannot read another's state. It does not see chests, nearby blocks or other players.
3. **Wiki graph (static, rebuildable from a cache).** `(WikiPage)-[:HAS_SECTION]->(WikiSection)-[:HAS_CHUNK]->(WikiChunk {text, path, pageTitle, url, embedding})`, ten tutorial pages, 703 chunks, with a vector index and a BM25 index.

`build-graph` replaces the whole store, so the wiki and the live state go with it; `build-wiki` restores the wiki in seconds from its cache and the next question writes the live state again.

### The headline query

"What am I missing to make an iron pickaxe?" follows `Player-[:HOLDS]->Item` against the recipe route and subtracts. The model does not do arithmetic: the tool returns `fromYourInventory`, the still-to-gather
list, the steps still to do and a one-line `summary`. The inventory and category membership (is this held item a plank?) are read from the graph by Cypher, and the subtraction is a ledger in the route builder
(`Route.build`), not one query: crafting multiplies quantities along the route (3 ingots for the pickaxe, 8 for a furnace), and each held item may be used once. The claim is "inventory joined to the recipe graph,
deterministic, no model arithmetic", not "one Cypher statement".

## 5. Agent tools and loop

Few, purpose-built, read-only tools, each with a result size budget: whole entries are dropped from the end of a list and `omitted` says so, so the JSON is never cut in the middle. Small models choose better from fewer tools.

| Tool | Purpose |
|---|---|
| `find(query)` | Name lookup: full-text with typo tolerance over items, mobs, blocks, biomes and structures. |
| `get_recipes(name)` | How an item is crafted, smelted and so on, with stations. |
| `what_do_i_need(name)` | Route from raw materials for the **asking player**: what they hold is subtracted (`fromYourInventory`), the rest is `gather` and `steps`. |
| `where_to_find(name)` | Blocks to mine (with heights), mobs to kill, biomes, structures. |
| `my_state()` | The player's inventory, held item, biome, position, health and food. No arguments: the loop injects the player from the request (`_player`) and strips any private argument the model sends. |
| `search_wiki(query)` | Hybrid wiki search (section 6). Offered only when the store holds a wiki. |

The loop (`agent/loop.py`) allows at most 4 model calls per question and the last may not use tools. Choices made for a small model on a CPU: a short system prompt (answer in at most 6 short lines, plain text, use only
what tools returned, say so when nothing was found), short tool descriptions, small results (2,500 characters; 3,800 for a route), `think:false`, a cap on generated tokens, ready-made text lines (`do`, `summary`) because the
4B model repeats what it is handed, and one **nudge** when a game question is answered without a tool.

**Sources** (`agent/sources.py`, `agent/graphs.py`) come from each tool's own output in `Agent._run_tool`, never from the model, and a failure to build one never costs an answer. Each carries the graph path the tool walked,
and the tests run every pattern as a `MATCH` against the real graph, so each one shown exists. The history behind `/allay-explain` (five exchanges per player, in memory) is `agent/history.py`; `agent/book.py` paginates it
(pages of at most 700 characters, a contents page with page jumps).

## 6. Wiki search

- Ten Minecraft Wiki tutorial pages (`graph/wiki_pages.txt`), fetched through the MediaWiki API on the user's machine at build time into `data/wiki-cache/`, **never committed or shipped** (CC BY-NC-SA 3.0).
  703 chunks of about 220 tokens, each keeping page title, section path and URL. The fetch uses a generic User-Agent that names no person or project.
- Embeddings: `nomic-embed-text` through Ollama with its `search_document:` and `search_query:` task prefixes, 768 dimensions, cached in sqlite so a rebuild costs seconds. The first embedding of 703 chunks took 253 s on the CPU laptop.
- Search: the vector index and the BM25 index each return their best 12 chunks; the rankings are fused with reciprocal rank fusion (k = 60); the top 3 are returned within a 2,200-character budget.
- **Relevance was measured.** `nomic-embed-text` cosine scores are compressed: the top score was 0.817 to 0.922 (median 0.90) for 18 questions the pages cover and 0.754 to 0.902 for 12 they do not, so the score cannot tell
  "covered" from "not covered" (only the clearly unrelated: "capital of France" 0.754, "pizza topping" 0.780). The vector floor is therefore 0.79 and a passage under 0.83 is marked `weak`. A second check stops the small
  model inventing an answer from a loosely related passage ("how do I tame a wolf?" returned a shelter passage): a passage must contain at least a third of the question's key words (stemmed). That share was 0.50 to 1.00 for
  all 18 covered questions and 0.00 for "tame a wolf", "capital of France" and "pizza topping". Questions the pages mention in passing (a mob farm, a beacon) still get passages; the model has to judge those.
  Measure again if the pages or the embedding model change.
- The tool says the wiki is community-written and that the game data is authoritative for recipes, drops, spawns and heights; the prompt keeps it away from those questions.
- **Routing lives in the loop.** The 4B model chose badly between six tools: it answered a wiki question with `where_to_find`, refused Minecraft questions as off-topic, and claimed the wiki had nothing without looking.
  A prompt rule alone went 3/6, 2/6 and 4/6 on the six wiki questions across rewordings. What made it reliable was the loop: when the model gives up or refuses and the wiki is *confident* (`agent.wiki.confident`: at least
  two passages with cosine at least 0.83 and at least two thirds of the question's key words; the questions the wiki answers had 3 to 12 such passages, the ones it must not answer 0 or 1), the loop runs `search_wiki`
  itself and shows the result as a tool exchange. A question that names an item, mob or block and has had no tool is not steered to the wiki, so "what do I need to mine obsidian?" stays a data question. Words that name a game
  thing for this decision are exact data names only (typo tolerance once matched "Minecraft" to "minecart"), and "mining" is on the everyday-words list. The evals `recipe-count-iron_pickaxe`, `recipe-count-chest`,
  `tool-obsidian`, `limit-action` and `limit-offtopic` guard it.
- A wiki answer is slower than a data answer on a CPU (about 500 more prompt tokens and about 2 s to embed the question).

## 7. Models

Chosen by measurement (`spike/`, six easy questions x 3 runs, 5 tools, 4096 context, temperature 0):

| Model | Right tool + argument | Generation | Question to final answer |
|---|---|---|---|
| `qwen3:4b-instruct-2507-q4_K_M` (default) | 18/18 | 12.3 tok/s | 10 s |
| `qwen3:8b` (optional; `think: false`) | 18/18 | 6.8 tok/s | 15 s |
| `qwen3:4b` (the default tag) | 18/18 | 13.4 tok/s | 94 s: a thinking-only build that ignores `think: false`; not used |

Embeddings: `nomic-embed-text` (768 dimensions). Switching the embedding model means re-embedding the wiki chunks (minutes). These figures show speed and basic tool choice, not answer quality; answer quality is the eval.

### The eval

`evals/` asks 36 game-data questions in 9 types (recipes, ore heights, drops, spawns, tools, routes, misspelt names, things the agent cannot do, things that do not exist), plus 2 recipe-count guards and 6 wiki questions when a
wiki is loaded, of the same model twice: as the agent with the graph, and alone with no tools. Gold answers are computed by Cypher from the graph and scored deterministically; for each run it records right answers, correct tool
choice, time per answer and tool calls. The README has the results and their caveats (tuned on this set, golds from the graph the agent reads, one run, temperature 0, one model).

## 8. Plugin

Java, Maven, `paper-api`, ported from MineCorp's Paper plugin (the README says so). `/allay <question>` posts to the service asynchronously with a shared secret and prints the reply; it sends **a snapshot of the player with
every question** (inventory, held item, dimension, biome, position, health and food). `/allay-explain` asks the service for the book (`POST /explain`) and draws it as a written book (`ExplainBook`, `BookRender`).
A "thinking" message covers slow answers, and the request gives up after `timeout-seconds` (default 120). `AgentLauncher` can start the agent when the plugin enables, only if `/health` does not already answer, with the secret from the plugin's own config, and stops what it
started when the server stops. Server flavour: Paper 26.2 or newer.

## 9. Install

`scripts/install` (code in `installer/`) detects the server type and version, pulls only the missing models, finds the game-data jar in the server's own folder so the graph matches that version, builds the graph and the wiki,
installs the plugin jar and writes its config with a random shared secret and the `agent-start` block. It works for a new Paper server or `--server PATH` for an existing one, and `--check` changes nothing. The README
lists the options and what has and has not been tried.

## 10. Repository layout

```
allay/
  README.md             user guide: install, scripts, models, eval, the graph, the agent
  AGENTS.md             working memory for AI agents and new contributors
  docs/                 this file, the Devpost draft with the demo script, screenshots
  pyproject.toml        dependencies (relate-db pinned)
  graph/                jar parsers (recipes, gathering, world), the store builder, the wiki builder, .env reader
  agent/                tools, loop, live state, service, wiki search, history, book, sources, Ollama client, prompt, settings
  installer/            the install and start logic behind scripts/install
  evals/                the questions (golds computed from the graph) and the model comparison runner
  plugin/               Paper plugin (Maven)
  scripts/              everything you run, PowerShell and bash
  spike/                feasibility checks and results (Relate, local models)
  tests/                pytest
```

## 11. Sources

- [Hackathon announcement](https://neo4j.com/blog/graph-database/announcing-the-relate-by-neo4j-hackathon-2026-build-ai-agents-on-an-embedded-graph-database/)
- [Relate repo](https://github.com/relatedb/relate), [limitations](https://github.com/relatedb/relate/blob/main/docs/limitations.md)
- [Relate vector search guide](https://relatedb.ai/docs/guides/cypher/vector-search.md), [search reference](https://relatedb.ai/docs/reference/cypher/search.md), [Python reference](https://relatedb.ai/docs/reference/api/python.md), [embed in Python](https://relatedb.ai/docs/guides/embed/python.md)
