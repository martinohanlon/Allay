# Conference proposal: Small Model, Big Context

Call for papers text for presenting Allay as a lightning talk. Draft v1, 2026-12-01, for the owner to iterate on. The audience and product-naming rows are proposals to confirm.

| | |
|---|---|
| **Slot** | 15 minutes (lightning talk) |
| **Audience** | developers and technical leaders who want useful agents without a cloud budget; no Minecraft knowledge needed |
| **Format** | short talk with a live demo |
| **Product naming** | say "embedded graph database" in the abstract, not Relate or Neo4j (the product comes out in the talk) |

## Title

**Small Model, Big Context: A Local AI Agent on an Embedded Graph**

Alternatives (depending on theme): "No Cloud, No Problem: An Offline AI Agent on an Embedded Graph" and "Fetching Answers Offline: Giving a Small Model a Memory".

## Medium version

What if a Minecraft server could have an AI helper with no cloud and no running costs? Many of the servers in my community are run by people who don't want a bill they can't predict, so I built Allay, a helper that runs entirely on the server's own machine: a 4-billion-parameter model, a local embedding model and an embedded graph database in a single file.

Players ask in chat ("what am I missing for an iron pickaxe?") and Allay answers from the game's own data and what they are holding, and shows where each answer came from.

I show it working, live, and what happened when I compared it with the same small model on its own. You get the real numbers from my own tests, what worked, and what you can copy.

You will learn:

- Why a small model plus a graph can be enough.
- How to give an agent live context (what this user holds now), not only stored knowledge.
- How to make a small model reliable by moving the key decisions into code.
- How to show your sources and keep the agent read-only.
- How an embedded graph keeps deployment to one file and one install script.

Take away a pattern for useful agents that run offline, at zero running cost.

## Short version

Can a small local model be a useful agent with no cloud? I build one for Minecraft: a 4B model and an embedded graph file that answer from the game's own data, what each player is holding and wiki tutorials, and show their sources. A live demo, honest numbers, and a pattern for offline agents.

## Takeaways (for the "what will attendees learn" box)

- When a small local model plus a graph is enough for an agent.
- How to give an agent live, per-user context alongside stored knowledge.
- What small models get wrong (tool choice, refusals, relevance) and how to fix it in code rather than prompts.
- How to show an answer's sources and graph path, and keep an agent read-only.
- A deployment shape that needs no server: an embedded graph in one file, a local model, one install script.

## Table of contents (topics in the talk)

| # | Topic | In a line |
|---|---|---|
| 1 | Why a helper with no cloud | An AI helper that runs on your own machine, with no bill that grows. |
| 2 | Allay in action (live demo) | Ask in game chat and watch it answer, with the sources. |
| 3 | One file, three kinds of knowledge | Game data, the player and the wiki in one embedded graph file. |
| 4 | Context that changes: what the player holds right now | Answers that depend on who is asking and what they carry. |
| 5 | A small model with a few good tools | A 4B model made reliable by moving key decisions into code. |
| 6 | Showing the sources | A book of where each answer came from, down to the graph path. |
| 7 | Putting it to the test | The same model alone and with the graph, measured on real questions. |
| 8 | Take it home | One install script, and a pattern for your own domain. |

### What each topic covers

**1. Why a helper with no cloud.** The idea behind Allay: a Minecraft server owner who wants an AI helper without a bill that grows with use. What "local" means here: a 4-billion-parameter model and an embedding model running on the server's own machine, and an embedded graph database in one file, with nothing to host and no key to manage.

**2. Allay in action (live demo).** A player asks in chat what is missing for an iron pickaxe and gets an answer that depends on what they are carrying. Then a how-to question answered from community guides, and the book that shows how each answer was put together.

**3. One file, three kinds of knowledge.** How a single embedded graph database file holds everything Allay needs: the game's own data (recipes, drops, spawns, ore heights), read straight from the server's jar so it always matches the version being played; the player's current state; and wiki tutorials, searched by meaning and by keyword together. Why one file makes it easy to copy, back up and rebuild.

**4. Context that changes: what the player holds right now.** How an agent can know about this user at this moment. The server sends a snapshot of the player with every question, the answer is worked out against it, and the player always comes from the request, never from the model, so nobody can ask about someone else's inventory.

**5. A small model with a few good tools.** The agent loop: a small model chooses among a handful of read-only tools and may only state what a tool returned. How to make that reliable on modest hardware by moving the important decisions into code, keeping results short, and measuring when the wiki is relevant instead of guessing.

**6. Showing the sources.** A book that opens in the game with the last answers, their sources and the graph path each fact followed. The sources are built from what each tool returned, and the paths are checked by tests, so what is shown is real. Why this builds trust, and how to add it to your own agent.

**7. Putting it to the test.** How I measured it: 36 questions with answers computed from the graph, asked of the same small model alone and with the graph. The real results and timings on a CPU-only laptop and on one with a GPU, and what I would measure next.

**8. Take it home.** One install script for a new server or one you already run, with the plugin starting the agent for you. And the pattern for your own domain: anywhere there is a catalogue of facts, live context about the user, and a need to show where answers come from.

## Shape of the talk

1. **Hook (about 2 min).** Community servers with no cloud budget. The same small model on its own gets a recipe wrong; ask it with the graph.
2. **Live demo (about 3 min).** `/allay what am I missing for an iron pickaxe?` with items in the inventory, then `/allay-explain` and the book of sources.
3. **How it works (about 4 min).** Three graphs in one file (game data, the player, the wiki), the snapshot sent with each question, read-only tools.
4. **What went wrong (about 3 min).** The model chose the wrong tool; the similarity score could not tell covered from uncovered questions. The honest numbers: 8 of 36 against 36 of 36, about 10 seconds a question on a CPU laptop and about 2 seconds on a GPU.
5. **Take it home (about 3 min).** One install script, runs offline, and the pattern for your own domain. Questions.

## Where the content comes from in this repo

- The overall story, the demo questions and the numbers: [README.md](../README.md) ("Does the graph help? The eval", with its caveats) and [docs/hackathon-submission.md](hackathon-submission.md).
- The three graphs in one file and why a single file: the README's "How it uses Relate" and [design.md](design.md) section 4 ("The graphs in the one Relate store").
- Live state sent with each question: the README's "Live state" and [design.md](design.md) section 4.
- "What went wrong" stories: the routing in [design.md](design.md) section 6 ("Routing lives in the loop") and the relevance measurement in the same section ("Relevance was measured").
- The in-game book of sources and graph paths: the README's "Where an answer came from".
- Slides and images: [docs/screenshots/](screenshots/) has the eval table, the three graphs, the iron-pickaxe graph and the book in the game.
- Keep the "indicative" wording: the answers are checked against the same graph the agent reads, and the agent was tuned on these questions, so the numbers show faithful retrieval, not that the data is right.
