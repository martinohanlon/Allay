# Project Overview

Please respect our Community Guidelines (https://info.devpost.com/guidelines).

## General info

### Project name

Allay

### Elevator Pitch

Allay is a local Minecraft agent that fetches answers for you: what to craft, where to find it, how to survive. It knows what's in your inventory, runs on your own machine, and costs nothing.

## Project details

### Project Story

#### About this project

**Inspiration.** Minecraft has a huge amount of hard facts (recipes, drops, spawn rules, ore heights) and a huge wiki of guides and strategy. It's complicated! 

Allay is named for the little blue mob that fetches things for you. The Allay agent goes further and answers your questions for you, ask Allay for help and it will use your inventory, the game's own data, and the Minecraft wiki to help.  

Minecraft servers are often run by community members with little funds and no access to cloud services, Allay runs locally at zero cost.

**What it does.** In Minecraft chat you type `/allay what am I missing for an iron pickaxe?`. Allay knows what you are holding and where you are, works out the recipe route from the game's data, subtracts what you already have, and replies in a few lines. 

Allay will answer how-to and "why" questions ("why shouldn't I dig straight down?") from Minecraft Wiki tutorials, and `/allay-explain` opens a book showing how Allay answered the question, with the **graph path** for each fact, for example `(Item {Iron Pickaxe})<-[CREATES]-(Recipe)-[REQUIRES]->(Item {Iron Ingot})`.

**It runs entirely on one machine.** No cloud and no API keys, and it needs no network once it is installed (installing downloads the models, the game data and the wiki pages once). The graph is embedded in the agent process with Relate, and the chat model and the embedding model run locally in Ollama.

**How I built it.**

```
MINECRAFT SERVER (Paper)
+---------------------------+
| Allay plugin (Java)       |
|  /allay <question>        |
|  /allay-explain (book)    |
+-------------+-------------+
              |  question + what you hold
              |  answer + sources (HTTP, localhost)
              v
+---------------------------------------------+  SAME MACHINE,
| Allay agent service (Python)                |  NO CLOUD
|  a small local model picks read-only tools: |
|  recipes, route, where to find, my state,   |
|  wiki search, name lookup                   |
+--------+-------------------+----------------+
         | Cypher            | prompts, embeddings
         v                   v
+------------------------+  +-----------------+
| Relate: ONE FILE       |  | Ollama (local)  |
|  domain  <- server jar |  |  Qwen3 4B chat  |
|  players <- plugin     |  |  nomic-embed    |
|  wiki    <- wiki pages |  |                 |
+------------------------+  +-----------------+
```

- **One embedded graph, three kinds of knowledge.** 
  - I build the *domain graph* straight from the Minecraft server's own jar, so it matches the server's version: about 1,600 items and recipes, 1,100 blocks, 90 mobs, 66 biomes, mining and drop actions, spawn rules and ore placement. 
  - The *live-state graph* holds each player's inventory, biome and position, written when they ask. 
  - The *wiki graph* holds 703 tutorial passages with their page and section. About 7,000 nodes and 14,600 relationships in one 33 MB file.
- **Read-only, purpose-built tools** (not a free-form query tool): recipes, "what do I need", where to find something, my state, wiki search, name lookup. The player comes from the request, never from the model, so a player cannot ask about someone else's inventory.
- **Hybrid wiki search** in the same store: a vector index (nomic-embed-text, 768 dimensions) and a full-text BM25 index, fused with reciprocal rank fusion, with a relevance check measured on real questions so an unrelated question gets "I could not find that", not an invented answer.
- **A thin Minecraft Paper server plugin** that sends the question and a snapshot of the player to a small local service. 
- **Sources built by code.** The explain book's sources come from what each tool actually returned and every graph path shown is run as a query in the tests, so each one is a path that exists.

**Does the graph help?** I asked the same 4B-parameter local model 36 questions (recipes, ore heights, drops, spawns, tools, routes,
misspelt names, things it cannot do, things that do not exist) twice: alone, and as the agent with the graph. Alone it got **8 of 36**; with the graph it got **36 of 36**. 

**Challenges.**
- *Performance on CPU only machines.* A small model on a CPU generates about 10 tokens a second meaning every extra token costs a second, so I kept tool results small, dropped whole entries rather than cutting JSON, and kept answers short.
- *Choosing between tools.* The 4B model often answered a wiki question with a game-data tool, or refused a Minecraft question as off-topic. Prompt wording alone was unreliable (3, 2 and 4 of 6 across rewordings); moving the decision into the agent loop made it reliable.
- *Relevance.* Embedding scores for this model are compressed: questions the wiki covers and ones it does not overlap, so I measured them on real questions and combined the score with a keyword-coverage check.
- *Licence.* The wiki text is CC BY-NC-SA, so it is fetched on the user's machine at build time and never committed or shipped.

**What I learned.** That a small model + a Relate graph is a powerful architecture for local implementations. 

The most useful parts were the graph (facts the model cannot remember or doesn't know), the live state (context it cannot know), and a rule that the agent may only state what a tool returned.

**What's next.** A held-out question set (the honest answer to the tuning caveat), a memory graph so Allay remembers a player's earlier
questions, more wiki pages, and a first release with a prebuilt plugin jar.

**Built on earlier work.** The tool design, result budgets and benchmark method come from my earlier project [MineCorp](https://github.com/martinohanlon/minecorp), which used Neo4j and a cloud model. Allay is a new repository: the jar parsers, queries and tools were rewritten for Relate and a local model, and the README says what was ported.

#### Built with

Python, [Relate](https://relatedb.ai) (embedded graph with Cypher, vector index and full-text index), Ollama, Qwen3 4B Instruct (chat), nomic-embed-text (embeddings), FastAPI and Uvicorn, Java 25, the Paper API, Maven, the Paper server jar (game data), the Minecraft Wiki (tutorial text, fetched locally).

#### "Try it out" links

- Code and setup: https://github.com/martinohanlon/allay
- On a new machine (Windows PowerShell; `.sh` versions for Linux and macOS): `git clone https://github.com/martinohanlon/allay.git`, then
  `scripts\install.ps1`, then `scripts\start.ps1 -AcceptEula`. Needs Python 3.10+ and Ollama.

### Project Media

Image gallery
JPG, PNG or GIF format, 5 MB max file size. For best results, use a 3:2 ratio. Up to 15 images.

Suggested images (to take):
1. `/allay what am I missing for an iron pickaxe?` and the reply in Minecraft chat, with the inventory visible.
2. The `/allay-explain` book open on a sources page showing a graph path.
3. The graph drawn by `scripts\view-graph.ps1` (how an iron pickaxe is made).
4. The eval table: model alone 8 / 36, model with the graph 36 / 36.

(The architecture diagram is in the story text, so it is not repeated here.)

* Video demo link 
https://youtu.be/sV5UaZ04HIU

## Additional info

Unless noted, additional info is for judges and hackathon organizers and will not appear on your public project page.

### Public GitHub repo URL

https://github.com/martinohanlon/allay

### Which Relate mode does your project use?

As a single file.

### Path to the persistent store in your repo

`data/world.rl` (about 33 MB with the wiki). It is built from the Minecraft server's own jar by `scripts/build-graph` (about a second) and `scripts/build-wiki`, which `scripts/install` runs for you. It is not committed (the wiki text is CC BY-NC-SA and is not for redistribution), so judges get it by running the install, and the demo video shows it being built and queried.

### Why did you choose this mode?

A single file is easy to copy, back up and rebuild beside the Minecraft server, and Relate opens it in-process with no database server to run, which suits a helper that has to start with the game and work offline.

---

## Demo video script (about 90 seconds)

Owner's working script, not a Devpost field (delete before submitting).

1. Network off (visible). Ask "how do I get started?" Answer in chat, from the wiki's beginner tutorials, naming the page.
2. Ask "how do I make a crafting table?" The recipe, from the game's own data in the graph.
3. In the game, put 3 iron ingots in the inventory (`/give <you> iron_ingot 3`). Ask "what do I need for an iron pickaxe?" The agent says what you hold, what is missing.
4. Run `/allay-explain`: the book shows the graph path behind each fact.
5. With the server stopped, show the store being built and queried (`build-graph`, `data\world.rl`, `view-graph`). The query draws the whole iron pickaxe route, from the recipe down to the ore you mine:

   ```cypher
   MATCH p = (:Item {name:'Iron Pickaxe'})<-[:CREATES]-(:Recipe)-[:REQUIRES]->(:ItemClass {name:'Iron Tool Materials'})
             -[:INCLUDES]->(:Item {name:'Iron Ingot'})<-[:CREATES]-(:Recipe)-[:REQUIRES]->(:Item {name:'Raw Iron'})
             <-[:CREATES]-(:Mine)-[:TARGETS]->(:Block)
   RETURN p
   ```

   Run it with `scripts\view-graph.ps1 "<the query on one line>"`. Say that "Iron Tool Materials" is a class: the recipe asks for the class, and the graph says an iron ingot is in it.
6. Show the model table: a 4B local model with the graph against the same model without.

---

## Notes for the owner (delete before submitting)

1. **The store is not in the repo, on purpose.** You will show it in the demo: make sure the video shows `scripts\build-graph` (about a second), the file `data\world.rl`, and a query on it (`scripts\view-graph.ps1` draws one).
2. **Done in the README:** a "How it uses Relate" section (single file, why, what is in it) and a refreshed status box.
3. **Tried in the game:** everything, including wiki answers, `/allay-explain` and the plugin starting the agent. The README status box says so.
4. **Check the claims against your own run**: the 8 / 36 versus 36 / 36 table and its caveats, the 1.6 s GPU figure, and 42 to 44 of 44 on the wiki set are from single runs, as the README says.
5. **No release exists**, so the install builds the plugin from source (JDK 25 and Maven) or uses `--plugin-jar`. A GitHub release with the jar and a `.sha256` file would remove that step for judges.
6. Video, screenshots and the Devpost field limits (the elevator pitch is 55 characters) still need doing.
