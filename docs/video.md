# Allay Short

A vertical video (1080 x 1920, under 2 minutes) for Neo4j: **https://www.youtube.com/shorts/uKCZT8w23BA**

The longer demo video is at https://youtu.be/sV5UaZ04HIU. This file records how the Short is put together.

## Structure

The frame is split: the screen on top, the presenter talking to camera below. It runs in six beats.

| # | Screen panel (top) | Spoken |
|---|---|---|
| 1 | Minecraft chat: `/allay what am I missing for an iron pickaxe?` typed. Overlay: **Minecraft + Relate + 100% local**. | "I made Allay, a Minecraft agent that runs entirely on your machine, using a Relate graph database, Ollama, Python, and a bit of Java." |
| 2 | The reply in chat, then the inventory (3 iron ingots, held item visible), then `/allay where do I find diamonds?` and its reply. | "Ask Allay in chat and it answers from the game's own data. It also knows what you are holding, so it can work out what you're missing. There's no cloud and no API keys needed." |
| 3 | `/allay-explain`: the written book opens and pages turn to a graph path. | "Don't trust the answer? Use allay-explain. The book shows where every fact came from: the recipe, the wiki page, your inventory, and the path through the graph." |
| 4 | Terminal: `scripts\build-graph`, the file `data\world.rl`, the Cypher query, the drawn iron pickaxe route, then the three-graphs image. | "The data lives in one Relate file. I build it from the server's own jar files: recipes, mining, spawns, biomes, and it also holds the player's live state and the wiki. This query draws the whole route, from a pickaxe down to the blocks you need to mine." |
| 5 | The eval graphic: model alone 8/36, model + graph 36/36, with the GPU times. | "Does the graph help? I asked the same small local model 36 questions. On its own it got 8 right. With the graph, all 36. And it answers questions in under two seconds." |
| 6 | The end card with the repository link, then `/allay how do I get started?` typed and the answer. | "Want to try it? It's open source and on GitHub. And if you're new to Minecraft, you can ask Allay how to get started." |

The numbers are the eval table in the [README](../README.md): 36 game-data questions, the same 4B local model alone and with the graph, and the median time per answer on the RTX A4000 laptop GPU (0.5 s alone, 1.6 s with the graph).

## The query in beat 4

```cypher
MATCH p = (:Item {name:'Iron Pickaxe'})<-[:CREATES]-(:Recipe)-[:REQUIRES]->(:ItemClass {name:'Iron Tool Materials'})
          -[:INCLUDES]->(:Item {name:'Iron Ingot'})<-[:CREATES]-(:Recipe)-[:REQUIRES]->(:Item {name:'Raw Iron'})
          <-[:CREATES]-(:Mine)-[:TARGETS]->(:Block)
RETURN p
```

It is run with `scripts\view-graph.ps1` as one line in double quotes, with the agent and the server stopped (the store is open in one process at a time):

```powershell
scripts\view-graph.ps1 "MATCH p = (:Item {name:'Iron Pickaxe'})<-[:CREATES]-(:Recipe)-[:REQUIRES]->(:ItemClass {name:'Iron Tool Materials'})-[:INCLUDES]->(:Item {name:'Iron Ingot'})<-[:CREATES]-(:Recipe)-[:REQUIRES]->(:Item {name:'Raw Iron'})<-[:CREATES]-(:Mine)-[:TARGETS]->(:Block) RETURN p"
```

## Graphics

| File | Used in |
|---|---|
| `docs/screenshots/iron-pickaxe-graph.png` / `.svg` | 4 |
| `docs/screenshots/allay-three-graphs.png` | 4 |
| `docs/screenshots/eval-table-vertical.png` (1080 x 1100) | 5 |
| `docs/screenshots/find-out-more-vertical.png` (1080 x 1100) | 6 |
| `docs/screenshots/minecraft-explain-1/2/3.png` | 3, as stills |

`eval-table.png` and `find-out-more.png` are the horizontal versions used in the README and the Devpost entry.

## How it was made (DaVinci Resolve)

- **Timeline:** 1080 x 1920. V1 holds the talking head, V2 the screen panel on top of it, V3 the text overlay; A1 is the head's audio.
- **Screen panel:** the top 1100 px. Minecraft is recorded in a 720 x 734 window with the GUI scale at its maximum and scaled 150% in the edit; the stills are 1080 x 1100.
- **Talking head:** the bottom 820 px, from a portrait 1080 x 1920 clip. Cropping: top 380, bottom 720 (together 1100, leaving 820), Position Y -720, Retain Image Position off.
- **Position Y** is measured from the centre of the frame, positive up. The Minecraft clip is at +715 (set by eye).
- **Safe area:** nothing important in the bottom 250 px or the right edge, where the Shorts controls sit.
- **Punch-in:** two Zoom keyframes (about 1.0 to 1.1) on the head at "8 right... all 36".
- **Export:** MP4, H.264, 1080 x 1920.
