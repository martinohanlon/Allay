"""Graph patterns: the path through the graph a tool walked to give its result, written as a Cypher pattern.

Ported from MineCorp (agent/minecorp_agent/graphs.py) and rewritten for Allay's graph and tool results. A player is shown them in the
explain book, so they can see the answer came from walking a graph:

    (Item {Ender Eye})<-[CREATES]-(Recipe)-[REQUIRES]->(Item {Blaze Powder})

Each pattern can be written two ways from the same parts: `compact()` for the book (labels and names, no colons or quotes) and `cypher()`,
which is a real Cypher pattern. The tests run the Cypher form against the graph, so a pattern on a page is a path that exists, not
decoration. A name comes from the tool's own result, never from the model. Display only: it is not the query the tool ran.
"""
from __future__ import annotations

import json
from dataclasses import dataclass


@dataclass(frozen=True)
class Node:
    """A node in a pattern: its label, and the name of the one in the result (none for 'any')."""
    label: str | None = None
    name: str | None = None
    key: str = "name"                  # the property holding the name: `title` for the wiki's pages and sections


@dataclass(frozen=True)
class Rel:
    """A relationship, pointing out (`->`) or in (`<-`) as the pattern is read left to right; `length` is e.g. '*0..'."""
    type: str
    out: bool = True
    length: str = ""


@dataclass(frozen=True)
class Pattern:
    """Nodes and relationships alternating, starting and ending with a node."""
    parts: tuple

    def compact(self) -> str:
        out = []
        for part in self.parts:
            if isinstance(part, Node):
                inner = " ".join(x for x in (part.label, f"{{{part.name}}}" if part.name else None) if x)
                out.append(f"({inner})")
            else:
                body = f"[{part.type}{part.length}]"
                out.append(f"-{body}->" if part.out else f"<-{body}-")
        return "".join(out)

    def cypher(self) -> str:
        out = []
        for part in self.parts:
            if isinstance(part, Node):
                label = f":{part.label}" if part.label else ""
                props = f" {{{part.key}: {json.dumps(part.name, ensure_ascii=False)}}}" if part.name else ""
                out.append(f"({label}{props})")
            else:
                body = f"[:{part.type}{part.length}]"
                out.append(f"-{body}->" if part.out else f"<-{body}-")
        return "".join(out)


IN, OUT = False, True
MAX_PATTERNS = 4


def path(*parts) -> Pattern:
    """A pattern from nodes and relationships; a string stands for a node of that label with no name."""
    return Pattern(tuple(Node(p) if isinstance(p, str) else p for p in parts))


def named(label: str, name: str | None, key: str = "name") -> Node:
    return Node(label, name, key)


# --------------------------------------------------------------------------- recipes and routes

def ingredient(q: dict) -> list:
    """The part of a pattern from a recipe to what it needs: a category (any of its members), or an item, through its category if the
    tool showed the single member of a category as that item."""
    if "anyOf" in q:
        return [Rel("REQUIRES"), named("ItemClass", q["anyOf"])]
    if q.get("_via"):
        return [Rel("REQUIRES"), named("ItemClass", q["_via"]), Rel("INCLUDES"), named("Item", q.get("item"))]
    return [Rel("REQUIRES"), named("Item", q.get("item"))]


def recipe_patterns(item: str, recipes: list[dict]) -> list[Pattern]:
    """What the first recipe for an item needs (up to three ingredients) and where it is made."""
    if not recipes:
        return []
    r = recipes[0]
    head = (named("Item", item), Rel("CREATES", IN), Node("Recipe"))
    out = [path(*head, *ingredient(q)) for q in r.get("requires", [])[:3]]
    if r.get("station"):
        out.append(path(*head, Rel("USES_STATION"), named("Item", r["station"])))
    return out[:MAX_PATTERNS]


def source_of_item(item: str, way: dict) -> Pattern | None:
    """How an item is got from the world: `(Item)<-[CREATES]-(Mine)-[TARGETS]->(Block)`, or a mob that is killed or sheared."""
    how, who = way.get("how"), way.get("from")
    if how == "mine" and isinstance(who, str):
        return path(named("Item", item), Rel("CREATES", IN), Node("Mine"), Rel("TARGETS"), named("Block", who))
    if how in ("kill", "shear") and isinstance(who, str):
        return path(named("Item", item), Rel("CREATES", IN), Node(how.capitalize()), Rel("TARGETS"), named("Mob", who))
    return None


def route_patterns(output: dict) -> list[Pattern]:
    """The last step of a route (what it needs) and where the raw materials come from."""
    item, out = output.get("item"), []
    steps = output.get("steps") or []
    if steps and item:
        for use in steps[-1].get("uses", [])[:2]:
            out.append(path(named("Item", item), Rel("CREATES", IN), Node("Recipe"), *ingredient(use)))
    for g in output.get("gather", []):
        if len(out) >= MAX_PATTERNS:
            break
        way = (g.get("getFrom") or [None])[0]
        pattern = source_of_item(g["item"], way) if way and g.get("item") else None
        if pattern:
            out.append(pattern)
    return out[:MAX_PATTERNS]


# --------------------------------------------------------------------------- the world

def ore_biomes(block: str) -> Pattern:
    """The biomes that have a block as ore: block, the feature that makes it, where the feature is placed, the biome that generates it."""
    return path(named("Block", block), Rel("CREATES", IN), Node("Feature"), Rel("PLACES", IN), Node("PlacedFeature"), Rel("GENERATES", IN), Node("Biome"))


def structure_biomes(structure: str) -> Pattern:
    """A structure generates in a biome class and the class includes the biomes."""
    return path(named("Structure", structure), Rel("GENERATES_IN"), Node("BiomeClass"), Rel("INCLUDES", length="*0.."), Node("Biome"))


def where_patterns(result: dict) -> list[Pattern]:
    """Where something is, from one `where_to_find` view: an item's mine and kill ways, an ore's biomes, a mob's biomes, a biome's mobs,
    a structure's biomes."""
    kind, name, out = result.get("kind"), result.get("name"), []
    if not name:
        return out
    if kind == "item":
        for m in result.get("mine", [])[:2]:
            pattern = source_of_item(name, {"how": "mine", "from": m.get("block")})
            if pattern:
                out.append(pattern)
        for k in result.get("kill", [])[:2]:
            pattern = source_of_item(name, {"how": "kill", "from": k.get("mob")})
            if pattern:
                out.append(pattern)
        if result.get("oreHeights") and result.get("mine"):
            out.append(ore_biomes(result["mine"][0]["block"]))
    elif kind == "block" and result.get("oreHeights"):
        out.append(ore_biomes(name))
    elif kind == "mob":
        if result.get("spawnsIn"):
            out.append(path(named("Mob", name), Rel("SPAWNS", IN), Node("Biome")))
        if result.get("alsoInStructures"):
            out.append(path(named("Mob", name), Rel("SPAWNS", IN), Node("Structure")))
        if result.get("drops"):
            out.append(path(named("Mob", name), Rel("TARGETS", IN), Node("Kill"), Rel("CREATES"), named("Item", result["drops"][0]["item"])))
    elif kind == "biome":
        if result.get("mobs"):
            out.append(path(named("Biome", name), Rel("SPAWNS"), Node("Mob")))
        if result.get("structures"):
            out.append(path(Node("Structure"), Rel("GENERATES_IN"), Node("BiomeClass"), Rel("INCLUDES", length="*0.."), named("Biome", name)))
        if result.get("ores"):
            out.append(path(named("Biome", name), Rel("GENERATES"), Node("PlacedFeature"), Rel("PLACES"), Node("Feature"), Rel("CREATES"), Node("Block")))
    elif kind == "structure" and result.get("biomes"):
        out.append(structure_biomes(name))
    return out[:MAX_PATTERNS]


# --------------------------------------------------------------------------- the player and the wiki

def state_patterns(result: dict) -> list[Pattern]:
    """What `my_state` read: the player, what they hold, and the biome they are in."""
    player = named("Player", result.get("player"))
    out = [path(player, Rel("HOLDS"), Node("Item"))] if result.get("inventory") else []
    if result.get("biome"):
        out.append(path(player, Rel("IN_BIOME"), named("Biome", result["biome"])))
    return out


def held_patterns(output: dict) -> list[Pattern]:
    """What a route for the asking player took from their inventory: the player holds each of those items."""
    return [path("Player", Rel("HOLDS"), named("Item", h["item"])) for h in output.get("fromYourInventory", [])[:2]]


def wiki_pattern(page: str, section: str) -> Pattern:
    """A wiki passage: the chunk is in a section (named by the last part of its path), and the page's own section is on the page."""
    last = section.split(" > ")[-1]
    if last == page or section == page:
        return path(named("WikiPage", page, key="title"), Rel("HAS_SECTION"), named("WikiSection", page, key="title"), Rel("HAS_CHUNK"), Node("WikiChunk"))
    return path(named("WikiSection", last, key="title"), Rel("HAS_CHUNK"), Node("WikiChunk"))
