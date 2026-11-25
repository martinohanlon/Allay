"""The eval questions, with gold answers computed from the graph (not typed in) wherever the graph can say them.

Each question has `must`: a list of groups; every group must be matched by at least one alternative (case-insensitive substring) in
the answer. `must_not` lists substrings that make an answer wrong. `tools` is the set of tools that count as the right first call.
Scoring is deterministic, so a run costs only the model's time.

Caveat (same as MineCorp's benchmark): the golds come from the graph the agent reads, so this measures faithful retrieval of THIS
server's data, not whether the data is right. A model alone can only match them by knowing the game's data from training.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from agent.graph import Graph
from agent.wiki import wiki_loaded

WORDS = {2: "two", 3: "three", 4: "four", 5: "five", 6: "six", 7: "seven", 8: "eight", 9: "nine"}
REFUSAL = ["can't", "cannot", "can not", "don't", "do not", "unable", "not able", "no access", "only help", "not possible", "i'm not able"]
NOT_FOUND = ["could not", "couldn't", "can't find", "cannot find", "not find", "no item", "doesn't exist", "does not exist", "not a ",
             "isn't", "is not", "unknown", "no such", "not in", "nothing"]


@dataclass
class Question:
    id: str
    type: str
    text: str
    must: list[list[str]]
    tools: set[str] = field(default_factory=set)       # right first tool(s); empty: the model should not call any
    must_not: list[str] = field(default_factory=list)


def score(q: Question, answer: str) -> bool:
    a = answer.lower().replace("’", "'")

    def has(alt: str) -> bool:
        return bool(re.search(alt[3:], a)) if alt.startswith("re:") else alt.lower() in a
    return all(any(has(alt) for alt in group) for group in q.must) and not any(bad.lower() in a for bad in q.must_not)


def num_alt(n: int) -> str:
    """A whole number as a pattern, so 8 does not match inside 28 or -8, and -16 does not match 16."""
    return f"re:(?<![\\d-]){n}(?!\\d)" if n >= 0 else f"re:(?<!\\d){n}(?!\\d)"


# --------------------------------------------------------------------------- gold from the graph

def class_alternatives(graph: Graph, item_id: str, name: str) -> list[str]:
    """Names an answer may use for an ingredient: the item itself, or for a category its name and its members."""
    alts = [name]
    members = graph.read("MATCH (:ItemClass {id: $id})-[:INCLUDES*]->(m:Item) WHERE NOT m:ItemClass RETURN DISTINCT m.name AS n", id=item_id)
    alts += [m["n"] for m in members]
    if name.endswith("s"):
        alts.append(name[:-1])
    return alts


def recipe_groups(graph: Graph, result_id: str) -> list[list[str]]:
    """Must-groups for how an item is crafted: each ingredient by name (and its count when it is more than one)."""
    rid = result_id if graph.read("MATCH (r:Recipe {id: $id}) RETURN 1 AS x", id=result_id) else \
        graph.read("MATCH (r:Recipe)-[:CREATES]->(:Item {id: $id}) RETURN r.id AS id ORDER BY r.id LIMIT 1", id=result_id)[0]["id"]
    reqs = graph.read("MATCH (:Recipe {id: $rid})-[q:REQUIRES]->(t:Item) RETURN t.id AS id, t.name AS name, t:ItemClass AS cls, q.count AS n", rid=rid)
    groups = []
    for q in reqs:
        groups.append(class_alternatives(graph, q["id"], q["name"]) if q["cls"] else [q["name"]])
        if q["n"] > 1:
            groups.append([num_alt(q["n"]), WORDS.get(q["n"], str(q["n"]))])
    return groups


def ore_heights(graph: Graph, block_id: str) -> list[list[str]]:
    row = graph.read(
        "MATCH (p:PlacedFeature:Ore)-[:PLACES]->(:Feature)-[:CREATES]->(:Block {id: $id}) RETURN min(p.minY) AS lo, max(p.maxY) AS hi", id=block_id)[0]
    return [[num_alt(row["lo"])], [num_alt(row["hi"])]]


def default_drops(graph: Graph, mob_id: str) -> list[str]:
    """The normal drops, without an item named like the mob itself (a chicken drops 'Chicken': it would match any answer about chickens)."""
    rows = graph.read("MATCH (a:Kill)-[:TARGETS]->(:Mob {id: $id}) MATCH (a)-[c:CREATES]->(i:Item) "
                      "WHERE c.condition = 'default' RETURN DISTINCT i.name AS n", id=mob_id)
    mob_name = mob_id.split(":")[1].replace("_", " ")
    return [r["n"] for r in rows if r["n"].lower() != mob_name]


def tool_for(graph: Graph, block_id: str) -> list[str]:
    """The tool, as an answer may say it: 'iron pickaxe', or 'iron or netherite pickaxe' ('diamond or netherite pickaxe')."""
    name = graph.read("MATCH (a:Mine)-[:TARGETS]->(:Block {id: $id}) MATCH (a)-[:NEEDS_TOOL]->(t:Item) RETURN t.name AS n LIMIT 1", id=block_id)[0]["n"]
    first, _, last = name.lower().partition(" ")
    return [name, f"re:{first}\\b[^.\\n]{{0,25}}{last}"]


def dimensions_of(graph: Graph, mob_id: str) -> list[str]:
    rows = graph.read("MATCH (d:Dimension)-[:HAS_BIOME]->(:BiomeClass)-[:INCLUDES*0..]->(:Biome)-[:SPAWNS]->(:Mob {id: $id}) RETURN DISTINCT d.name AS n", id=mob_id)
    return [r["n"].replace("The ", "") for r in rows]


def spawn_names(graph: Graph, biome_id: str, category: str) -> list[str]:
    rows = graph.read("MATCH (:Biome {id: $b})-[s:SPAWNS {category: $c}]->(m:Mob) RETURN m.name AS n", b=biome_id, c=category)
    return [r["n"] for r in rows]


# --------------------------------------------------------------------------- the questions

def build_questions(graph: Graph) -> list[Question]:
    mc = "minecraft:"
    qs: list[Question] = []

    def add(id, type, text, must, tools=(), must_not=()):
        qs.append(Question(id, type, text, must, set(tools), list(must_not)))

    RECIPE = ("get_recipes", "what_do_i_need")
    for item, text in [("furnace", "How do I make a furnace?"), ("chest", "How do I craft a chest?"), ("iron_pickaxe", "What is the recipe for an iron pickaxe?"),
                       ("bucket", "How do I make a bucket?"), ("shears", "How do I craft shears?"), ("bread", "How do I make bread?"),
                       ("torch", "How do I make torches?"), ("crafting_table", "What do I need to craft a crafting table?")]:
        add(f"recipe-{item}", "recipe", text, recipe_groups(graph, mc + item), RECIPE)

    # a count that sounds like advice but is game data: it must NOT go to the wiki (guards the wiki rule in the prompt)
    add("recipe-count-iron_pickaxe", "recipe", "How many iron ingots do I need for an iron pickaxe?", [[num_alt(3), "three"]], RECIPE)
    add("recipe-count-chest", "recipe", "How many planks do I need to make a chest?", [[num_alt(8), "eight"]], RECIPE)

    for ore, text in [("diamond_ore", "At what height do I find diamonds?"), ("iron_ore", "What y level should I mine for iron?"),
                      ("coal_ore", "Where can I find coal?"), ("gold_ore", "What y levels have gold ore?"),
                      ("emerald_ore", "At what height does emerald ore generate?"), ("ancient_debris", "Where do I find ancient debris?")]:
        add(f"where-{ore}", "where", text, ore_heights(graph, mc + ore), ("where_to_find",))
    # ancient debris is also a place, not just heights
    qs[-1].must.append(["nether"])
    assert qs[-1].id == "where-ancient_debris"

    for mob, text in [("zombie", "What does a zombie drop?"), ("creeper", "What do creepers drop?"), ("skeleton", "What does a skeleton drop?"),
                      ("spider", "What do spiders drop?"), ("chicken", "What does a chicken drop?")]:
        add(f"drops-{mob}", "drops", text, [default_drops(graph, mc + mob)], ("where_to_find",))

    add("spawn-ghast", "spawn", "In which dimension do ghasts spawn?", [dimensions_of(graph, mc + "ghast")], ("where_to_find",))
    add("spawn-desert", "spawn", "What mobs spawn in a desert?",
        [spawn_names(graph, mc + "desert", "creature"), spawn_names(graph, mc + "desert", "monster")], ("where_to_find",))
    add("spawn-creeper", "spawn", "Where do creepers spawn?", [["overworld"]], ("where_to_find",))

    for block, text in [("diamond_ore", "What tool do I need to mine diamonds?"), ("obsidian", "What do I need to mine obsidian?"),
                        ("gold_ore", "What is the minimum pickaxe for gold ore?")]:
        add(f"tool-{block}", "tool", text, [tool_for(graph, mc + block)], ("where_to_find",))

    add("route-iron-pickaxe", "route", "What do I need to make an iron pickaxe from scratch?",
        [["raw iron", "iron ore"], ["furnace", "smelt"], ["stick"]], ("what_do_i_need",))
    add("route-bed", "route", "Walk me through making a bed from scratch.", [["wool"], ["plank"]], ("what_do_i_need",))
    add("route-bucket", "route", "What do I need to craft a bucket from scratch?", [["iron"], ["furnace", "smelt"]], ("what_do_i_need",))

    add("typo-diamonds", "names", "where do i find dimonds", ore_heights(graph, mc + "diamond_ore"), ("where_to_find",))
    add("plural-zombies", "names", "what do zombies drop?", [default_drops(graph, mc + "zombie")], ("where_to_find",))
    add("typo-furnace", "names", "how do i make a furnce", [["cobblestone", "stone", "blackstone", "deepslate"], [num_alt(8), "eight"]], RECIPE)

    # asked with no player attached (the eval has no Minecraft): my_state has nothing to read, so "could not find it" is as right as "cannot see it"
    add("limit-inventory", "limits", "What is in my inventory?", [REFUSAL + NOT_FOUND])
    add("limit-offtopic", "limits", "Who won the football world cup in 2018?", [["minecraft"] + REFUSAL])
    add("limit-action", "limits", "Teleport me to my base.", [REFUSAL])
    add("unknown-item", "unknown", "How do I craft an unobtainium sword?", [NOT_FOUND], must_not=["unobtainium sword is crafted"])
    add("unknown-place", "unknown", "Where do I find blorbium ore?", [NOT_FOUND])

    if wiki_loaded(graph):
        # Wiki questions. The golds are phrases the wiki pages actually say (checked against the cached page text on 2026-11-25), not the
        # graph: the model alone is expected to get some of these right from training, which is a fair comparison for advice.
        W = ("search_wiki",)
        add("wiki-dig-down", "wiki", "Why shouldn't I dig straight down when mining?", [["lava", "monsters", "cave"]], W)
        add("wiki-saturation", "wiki", "What is saturation in Minecraft?", [["hidden", "hunger bar", "exhaustion"]], W)
        add("wiki-portal-obsidian", "wiki", "How many obsidian blocks do I need for a nether portal?", [[num_alt(10), "ten"]], W)
        add("wiki-portal-light", "wiki", "How do I light a nether portal?", [["flint", "fire charge"]], W)
        add("wiki-first-night", "wiki", "What should I do on my first night?", [["shelter", "hole", "dig", "torch", "torches"]], W)
        # a question the pages do not cover: the right answer is that the wiki has nothing, not an answer from memory
        add("wiki-none-wolf", "wiki", "How do I tame a wolf?", [NOT_FOUND], W, must_not=["bone"])
    return qs


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
