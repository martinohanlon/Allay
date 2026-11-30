# Allay: design

Status: **v0.1 draft, nothing built.** For the owner to review. Decisions are recorded in section 12 once agreed.

A Minecraft helper that runs entirely on one machine: the graph database is embedded in the agent, the language model and the embedding model are local. Built for the [Relate by Neo4j hackathon](https://neo4j.com/blog/graph-database/announcing-the-relate-by-neo4j-hackathon-2026-build-ai-agents-on-an-embedded-graph-database/) (theme "Context, Connected"; submissions close **Fri 11 Dec 2026, 6 PM Pacific**).

## 1. Goals and non-goals

Goals
1. Answer players' questions in Minecraft chat (`/allay <question>`) using a graph of the game's own data, plus what is happening on the server right now.
2. Run with **no network and no cloud**: Relate (embedded graph), a local chat model and a local embedding model, all on the server machine.
3. Be easy to set up from the README (a hackathon deliverable): one repo, one Python environment, one model pull, one build command.
4. Show connected context: one Cypher query that joins static game knowledge (recipes, drops, spawns) with live state (a player's inventory, position, recent events).

Non-goals
- Parity with MineCorp (processes, trades, enchantments, benchmark, plugin book, memory library). Port only what the demo needs.
- Actions in the world. The agent is read-only.
- Training or fine-tuning a model.

## 2. Hackathon fit

| Requirement / criterion | How the design answers it |
|---|---|
| Public GitHub repo with a README that shows how to set it up | New repo `allay`; `scripts/setup` and `scripts/build-graph`; README written for a clean machine. |
| 1 to 2 minute demo video | Script in section 11: one question answered offline, then the live-state question. |
| Project description (Devpost) | Section 1 and 11 become the write-up. |
| "Work submitted must be new" | New repo. Anything ported from MineCorp is rewritten for Relate and stated in the README. |
| Creativity, usefulness | A helper that knows what *you* hold and what is around *you*. |
| Effective use of connected context | Live-state graph joined to the domain graph (section 5). |
| Use of AI and agentic capabilities | Tool-calling loop on a local model, hybrid retrieval, memory written to the graph. |

## 3. Constraints that shape the design

From the Relate docs (version 1.2.x; sources in section 13):

- **Embedded, one process per store.** A directory store belongs to one process; a file store (`.rl`) allows one writing open at a time. So the **agent process owns the graph**; loaders run before it starts, or inside it.
- **Thread-affine connections.** A `Connection` belongs to the thread that opened it; other threads get `WrongThread`. The service uses **one DB worker thread** with a queue (or one connection per thread on a directory store; to be decided in the spike).
- **Vectors are supplied by the client.** The database does not embed. Search is **exact** (no ANN), dimensions 1 to 4096, cosine or euclidean. At our sizes (tens of thousands of chunks at most) exact search is fine.
- **Index syntax:** `CREATE VECTOR INDEX ... FOR (n:Label) ON (n.prop) WITH [n.filterProp] OPTIONS {...}` and `MATCH (n) SEARCH n IN (VECTOR INDEX name FOR $q [WHERE ...] LIMIT k) SCORE AS s`. The `WHERE` may use only the `WITH` properties. `LIMIT` is required.
- **Full-text** is BM25 through `SEARCH n IN (FULLTEXT INDEX ...)`; `LIMIT` required, no `WHERE`.
- **Hybrid search (`COMBINE`) is preview-gated.** We fuse vector and BM25 results in Python (reciprocal rank fusion).
- **Cypher:** `CYPHER 25` only; no APOC or GDS; quantified paths and `SHORTEST` work; transactions are single-level.
- **Python:** `pip install relate-db`, `import relate`, `relate.connect(":memory:")` or a path. Synchronous API.

Checked on this machine (2026-11-24): the wheel installs on Windows with Python 3.13 and `CREATE`/`MATCH` run (relate 1.2.0). Not yet checked: vector index, full-text index, transactions, file-store reopen, thread behaviour. Those are the spike (section 10).

## 4. Hardware budget

Target: a laptop like the owner's: **Intel Core Ultra 7 355 (8 cores), 32 GB RAM, integrated Intel graphics only. No discrete GPU.** Inference runs on the CPU.

| Consumer | Rough memory |
|---|---|
| Paper server (small world, 1 to 3 players) | 2 to 4 GB |
| Chat model, 4-bit | 3 to 15 GB depending on the model |
| Embedding model | 0.5 to 1 GB |
| Relate graph (game data and wiki chunks) | well under 1 GB (to be measured) |
| OS and the rest | 6 to 8 GB |

Memory is not the limit; **speed is.** On CPU, a dense 8B model typically gives single-digit tokens per second, so a 100-token answer plus several tool calls could take half a minute or more. This is the main design pressure: **few tool calls, short prompts, short answers**, and a **"thinking..." message** from the plugin so the player is not left waiting. Real figures come from the spike, not from this document.

## 5. Architecture

```
Minecraft client
   | /allay <question>
Paper server + thin plugin (Java)
   |  POST /ask {question, snapshot of the player}   (localhost, shared secret)
Agent service (one Python process)
   |-- API (FastAPI): /ask
   |-- agent loop: hand-written tool calling against Ollama (OpenAI-compatible endpoint)
   |-- embedder: Ollama embeddings
   |-- DB worker thread --> Relate (file store, owned by this process)
Ollama (local): chat model + embedding model
```

Why this shape
- **Plain HTTP between plugin and service**, as in MineCorp: the plugin stays thin and the service can be tested without Minecraft.
- **No framework**: a hand-written tool loop is about 150 lines, and small local models need control over prompts and tool descriptions.
- **Ollama** for both models: one install, one pull command, an OpenAI-compatible API, runs on Windows. (An alternative is `llama.cpp` directly; revisit only if Ollama's tool-call parsing misbehaves.)
- **The agent owns the graph**, because the store is single-process. The plugin never touches it; it sends events over HTTP.

### Graphs inside the one Relate store

1. **Domain graph (static, rebuildable).** Items, recipes (`Recipe`, `REQUIRES`, `CREATES`, `USES_STATION`), blocks, mobs, biomes, drops, spawns, ore placement. Source: the Paper jar's data (as MineCorp does), loaded by a script.
2. **Lexical graph (static).** A short list of wiki pages, split into `Section` and `Chunk` nodes with an embedding vector and BM25 index; `MENTIONS` links to items and mobs. Small list (about 10 pages), chosen for the questions the demo asks.
3. **Live state graph (dynamic).** `(Player)-[:HOLDS {count}]->(Item)`, `(Player)-[:IN_BIOME]->(Biome)`, and the player's dimension, position, health, food and held item as properties. **Written from a snapshot the plugin sends with every question** (decision 2026-11-25, below), replacing the previous one. Events (`BROKE`, `KILLED`, `CRAFTED`) are an optional extra for later, not needed for the headline query.
4. **Memory graph (agent).** `Conversation`, `Message`, `Trace` (question, tools called, sources), linked to `Player`. Written by our own small code, not a library: the memory libraries MineCorp uses assume Neo4j server and an async driver.

Everything in 1 and 2 can be rebuilt from source; 3 and 4 cannot, and that is acceptable for a demo.

### The headline query

"What am I missing to make an iron pickaxe?" follows `Player-[:HOLDS]->Item` against the recipe route and subtracts. The model does not do arithmetic: the tool returns `fromYourInventory`, the still-to-gather list, the steps still to do and a one-line `summary`. This is what the video shows.

As built, the inventory and category membership (is this held item a plank?) are read from the graph by Cypher, and the subtraction is a ledger in the route builder (`Route.build`), not one query: crafting multiplies quantities along the route (3 pickaxe ingots, 8 for a furnace), and each held item may be used once. The honest claim is "inventory joined to the recipe graph, deterministic, no model arithmetic", not "one Cypher statement".

## 6. Agent tools

Few, purpose-built, read-only, each with a result size budget (lesson from MineCorp: whole entries are dropped from the end of a list and `omitted` says so, so the JSON is never cut in the middle). Small models choose better from fewer tools.

| Tool | Purpose |
|---|---|
| `find(query, kind?)` | Name lookup: full-text with typo tolerance over items, mobs, blocks, biomes. |
| `get_recipes(name)` | How an item is crafted, smelted and so on, with stations. |
| `what_do_i_need(name)` | Route from raw materials, for the **asking player**: what they hold is subtracted (`fromYourInventory`), the rest is `gather` and `steps`. |
| `where_to_find(name)` | Blocks to mine (heights), mobs to kill, biomes. |
| `search_wiki(query)` | Hybrid: vector + BM25, fused in Python, with a score floor. |
| `my_state()` | The player's inventory, held item, biome, position, health and food. No arguments: the loop injects the player from the request (`_player`) and strips any private argument the model sends. |
| `recall(query?)` | Earlier questions in this player's conversations (phase 3). |

Prompt rules stay short: answer in at most 6 short lines, plain text, use only what tools returned, say so when nothing was found.

## 7. Models

Search-result roundups were used for these candidates; **none is verified for this machine.** The spike measures speed and tool-calling reliability; the choice is made from measurements.

Chat model candidates (all run in Ollama on CPU):

| Candidate | Why | Risk |
|---|---|---|
| **Qwen3 4B** | Small, fast on CPU, tool use, Apache-2.0. Baseline. | Weakest reasoning. |
| **Qwen3 8B** | Most recommended 8 GB-class model with tool use. | Slower on CPU. |
| **gpt-oss-20b** | Mixture-of-experts with few active parameters, so it may run faster on CPU than its size suggests; function calling. About 14 GB. | Memory next to the server; reported parser quirks. |
| **Granite 4.2 8B / Ministral 3 8B** | Apache-2.0, tool calling advertised. | Less community evidence. |

Embedding model candidates:

| Candidate | Dimensions / context | Notes |
|---|---|---|
| **nomic-embed-text** (default) | 768, 8K context | Small, widely used. Reportedly lowercases input on Ollama; harmless here. |
| **qwen3-embedding:0.6b** | up to 1024 | Better quality for its size by one source; about 1.5 GB. |

Switching embedder means re-embedding the wiki chunks (minutes at this size), so it is cheap to change early.

### Model evaluation (part of the spike)

A small eval set (about 30 questions) with **gold answers computed by Cypher**, ported from MineCorp's benchmark idea (`agent/bench` there): recipes, "where", spawns and drops, route questions. For each candidate model record: right answers, correct tool choice, tokens per second, time per answer, tool calls per answer. Output: a table in the README and a chart for the video ("a 4B model on a laptop CPU answers X of 30 correctly with the graph; Y without it"). Same four-arm idea as MineCorp (small with and without the graph), but only two arms are needed here.

## 8. Plugin

Reuse the approach of MineCorp's Paper plugin: Java, Maven, `paper-api`, `/allay <question>` posts to the service asynchronously with a shared secret and prints the reply. Additions:
- **A snapshot with every question** (phase 2, decision 2026-11-25): when the command runs the plugin is already on the server's main thread, so it reads the player's inventory (main, armor and off hand, stacks merged by item id), held item, dimension, biome, position, health and food and sends them in `POST /ask`. No events, no debouncing, no callback to the plugin.
- A "thinking" message and a timeout message, because answers can be slow.
- Event forwarding (`/event`) is deferred: it would add history ("what did I mine today?") but nothing the headline query needs.

Server flavour: Paper, as in MineCorp. Writing the plugin from scratch in the new repo is small; port from MineCorp is allowed (state it in the README).

## 9. Repository layout (proposal)

```
allay/
  README.md             setup from a clean machine, demo script
  docs/design.md        this file
  pyproject.toml        relate-db, fastapi, httpx, pytest (versions pinned)
  graph/                schema.cypher, load_jar.py, load_wiki.py, state.py, queries
  agent/                loop.py, tools.py, budget.py, ollama.py, memory.py, api.py
  evals/                questions.yaml, gold from Cypher, run_evals.py, report.py
  plugin/               Paper plugin (Maven)
  scripts/              setup, build-graph, start-agent, run-evals (PowerShell + bash)
  tests/
```

## 10. Plan (today is 2026-11-24; 17 days)

| When | Phase | Output |
|---|---|---|
| 24 to 26 Nov | **0. Spike** | Relate checks (vector, full-text, file store reopen, threads, transactions); Ollama installed; models pulled; speed and tool-call smoke test on 3 candidates; go/no-go on model size. |
| 27 Nov to 1 Dec | **1. Existing build, on Relate** | Jar loader (recipes, mobs, blocks, biomes, ore), name search, 5 tools, agent loop on a local model, chat stub in the terminal, eval set and first model table. |
| 2 to 7 Dec | **2. Live state** | Plugin with `/allay` and `/event`; live graph; `my_state` and `what_do_i_need` for the asking player; wiki chunks with hybrid search. Demo works in a real client. |
| 8 to 10 Dec | **3. Polish and submit** | Memory graph and `recall` if time allows; README tested on a clean setup; 1 to 2 minute video; Devpost text. Submit a day early (deadline 6 PM Pacific on 11 Dec, which is 2 AM on 12 Dec UK time). |

Cut line if time runs short: drop `recall`, memory writes, then the wiki. Keep: recipes, world, live state, the eval table.

## 11. Demo script (about 90 seconds)

1. Network off (visible). Ask "how do I make a furnace?" Answer in chat, from the graph.
2. Ask "where do I find diamonds?" Heights and biomes.
3. In the game, put 3 iron ingots in the inventory. Ask "what do I need for an iron pickaxe?" The agent says what you hold, what is missing.
4. Show the one Cypher query that joined inventory to recipe (the `/trace` view).
5. Show the model table: a 4B local model with the graph against the same model without.

## 12. Decisions and open questions

Agreed (owner, 2026-11-24)
- Hardware: assume a laptop like the owner's (32 GB, no discrete GPU).
- Scope: live state is the differentiator; **start by porting the existing MineCorp build to Relate and local models, then iterate** (phases 1 then 2).
- New repo, developed on Windows. **Named Allay on 2026-11-25** (first called what-to-mine; after the Minecraft mob that fetches items for the player): the command is `/allay` (the old `/agent` alias was dropped on 2026-11-25); the plugin is `Allay`, permission `allay.ask`. The `ALLAY_*` environment variables (from the working title) and the Python package names (`agent`, `graph`) are unchanged.
- **Licence: MIT.** The README links directly to [MineCorp](https://github.com/martinohanlon/minecorp) and says this project incorporates its ideas (tool design, result budgets, benchmark method, plugin approach).
- **Server: same as MineCorp**, Paper 26.2 (`scripts/paper-version.txt` there), Java 25. Copy the pin and the download-and-verify script approach.
- **Ship a prebuilt `.rl` graph file if possible**, depending on its size and on build time. Rule: build the graph in the spike's loader, measure both; if the file is under about 25 MB and the build takes more than a couple of minutes, ship it (GitHub warns at 50 MB per file; use a release asset above that). The build script stays the source of truth and the file is a convenience. The wiki embeddings depend on the embedding model, so the shipped file is built with the default model and the README says so. Live state and memory are never shipped.

Decided 2026-11-25: **live state is a snapshot sent with each question (option C)**, not a tool that calls the plugin at runtime and not an event stream. Why: the player is known to the plugin at command time, on the main thread, so there is no round trip and no dependence on the plugin being reachable mid-answer; the state is as fresh as the question (the answer takes seconds, an inventory does not change meaningfully in that time); the model cannot skip it (it is already in the graph, and `what_do_i_need` uses it without being asked); and the player comes from the request, so one player cannot read another's state. Costs: chests and nearby blocks are not in the snapshot (a read-only pull endpoint can be added later if the demo needs "is there iron near me?"), and a graph rebuild wipes the live state (the next question rewrites it).

Built 2026-11-25: **wiki search** (`graph/wiki.py`, `agent/wiki.py`, `scripts/build-wiki`).
- Ten Minecraft Wiki tutorial pages (`graph/wiki_pages.txt`), fetched by the MediaWiki API on the user's machine at build time into `data/wiki-cache/`, never committed or shipped (CC BY-NC-SA 3.0).
  703 chunks of about 220 tokens (about 100 thousand tokens), each keeping page title, section path and URL. The HTML parser and sentence chunker are ported from MineCorp, simplified (no link tracking, so no MENTIONS job; tokens estimated from words).
- Embeddings: `nomic-embed-text` through Ollama with its `search_document:` and `search_query:` task prefixes, 768 dimensions, cached in sqlite so a rebuild costs seconds. The first embedding of 703 chunks took 253 s on the owner's CPU.
- Search: the vector index and the full-text (BM25) index each return their best 12 chunks; the rankings are fused in Python with reciprocal rank fusion (k = 60); the top 3 are returned within a 2,200-character budget. Relate's hybrid `COMBINE` is preview-only, so it is not used.
- **Relevance was measured, not guessed.** `nomic-embed-text` cosine scores are compressed: the top score was 0.817 to 0.922 (median 0.90) for 18 questions the pages cover and 0.754 to 0.902 for 12 they do not, so the score cannot tell "covered" from "not covered" (only the clearly unrelated: "capital of France" 0.754, "pizza topping" 0.780). The vector floor is therefore 0.79 and a passage under 0.83 is marked `weak`. A first real run of "how do I tame a wolf?" (not in the pages) returned a loosely related shelter passage and the 4B model invented an answer around it, so a second check was added: a passage must contain at least a third of the question's key words (stemmed). That share was 0.50 to 1.00 for all 18 covered questions and 0.00 for "tame a wolf", "capital of France" and "pizza topping". Questions the pages mention in passing (a mob farm, a beacon) still get passages; the model has to judge those.
- `search_wiki` is only offered to the model when the store holds wiki chunks, so a store built without `build-wiki` behaves exactly as before. The tool says the wiki is community-written and that the game data is authoritative for recipes, drops, spawns and heights; the prompt keeps it away from those questions.
- `build-graph` replaces the whole store, so `build-wiki` runs after it (cheap once cached). The fetch uses a generic User-Agent that names no person or project.
- **Routing.** The 4B model chose badly between six tools: it answered a wiki question with `where_to_find` (coal ore), refused Minecraft questions as off-topic, and ignored a reminder to call `search_wiki` (claiming the wiki had nothing without looking). A prompt rule alone went 3/6, 2/6, 4/6 on the six wiki questions across rewordings; prompt examples (not from the eval set) helped; what made it reliable was moving the decision into the loop: when the model gives up or refuses and the wiki is *confident* (`agent.wiki.confident`: at least two passages with cosine at least 0.83 and at least two thirds of the question's key words; the questions the wiki answers had 3 to 12 such passages, the ones it must not answer 0 or 1), the loop runs `search_wiki` itself and shows the result as a tool exchange. Two regressions came on the way and are pinned by tests and evals: a wiki-first reminder pushed "what do I need to mine obsidian?" (game data) to the wiki; and a looser gate on the loop's lookup made "Teleport me to my base." get wiki passages and answer from memory instead of refusing. Words that name a game thing for this decision are exact data names only (typo tolerance had matched "Minecraft" to "minecart"), and "mining" is on the everyday-words list.
- **Result:** the full graph-arm run on the 44-question set went 42/44, 43/44, then 44/44 across these changes; one run each at temperature 0 on questions the routing was tuned against (see the README caveats).
- A wiki answer is slower than a data answer: about 28 s warm against about 10 s, because 2,000 characters of passages are about 500 more prompt tokens at roughly 60 tokens per second, and the question embedding adds about 2 s. The first one after start-up took 67 s with both models cold.

Open
1. **Which chat model** (decided by the spike, section 7).
2. **One connection or one per thread** for Relate (decided by the spike).
3. ~~Size and build time of the graph~~ **Measured 2026-11-24:** the domain graph (1,585 recipes, 1,166 gathering actions, 66 biomes, 90 mobs, 13,084 relationships) builds in **about 1 second** into a **4 MB** `.rl` file. By the rule above it is **not shipped** for now. Revisit when the wiki embeddings are added: that is the slow part (embedding on a CPU), so the prebuilt file may be worth shipping then.

## 13. Sources

- [Hackathon announcement](https://neo4j.com/blog/graph-database/announcing-the-relate-by-neo4j-hackathon-2026-build-ai-agents-on-an-embedded-graph-database/)
- [Relate repo](https://github.com/relatedb/relate), [limitations](https://github.com/relatedb/relate/blob/main/docs/limitations.md)
- [Relate vector search guide](https://relatedb.ai/docs/guides/cypher/vector-search.md), [search reference](https://relatedb.ai/docs/reference/cypher/search.md), [Python reference](https://relatedb.ai/docs/reference/api/python.md), [embed in Python](https://relatedb.ai/docs/guides/embed/python.md)
- Local model roundups (unverified, used for candidates only): [vdf.ai](https://vdf.ai/blog/best-local-llm-by-vram/), [theaitechpulse](https://www.theaitechpulse.com/best-ollama-models-by-vram-2026), [localaimaster](https://localaimaster.com/blog/best-ollama-models-tool-calling), [morphllm embeddings](https://www.morphllm.com/ollama-embedding-models)
