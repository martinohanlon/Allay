"""Where an answer's facts came from, as the player is shown them in the explain book.

Ported from MineCorp (agent/minecorp_agent/sources.py). Each tool result is turned into a few sources by code, never by the model, so a
source is always something a tool really returned:

    {"kind": "game data", "label": "Recipes for Ender Eye", "graph": ["(Item {Ender Eye})<-[CREATES]-(Recipe)-[REQUIRES]->(Item {Blaze Powder})", ...]}
    {"kind": "wiki", "label": "Tutorial:Mining > Safety", "url": "https://minecraft.wiki/w/Tutorial:Mining#Safety", "graph": [...]}
    {"kind": "your state", "label": "Your inventory and position", "graph": ["(Player {Alex})-[HOLDS]->(Item)"]}

`graph` is the path through the graph the tool walked (graphs.py). The game data is read from the server's own files and is authoritative;
the wiki is community-written text; "your state" is what the plugin sent about the asking player. The player is shown the sources and
nothing else about how the answer was made (the tool calls, timings and tokens are the developer's trace).
"""
from __future__ import annotations

from . import graphs

GAME_DATA, WIKI, STATE = "game data", "wiki", "your state"
MAX_SOURCES = 8


def source(kind: str, label: str, url: str | None = None) -> dict:
    return {"kind": kind, "label": label, **({"url": url} if url else {})}


def merge_sources(*lists: list[dict], cap: int = MAX_SOURCES) -> list[dict]:
    """The sources of every tool call in order, each once, at most `cap`."""
    seen, out = set(), []
    for items in lists:
        for s in items:
            key = (s["kind"], s["label"])
            if key not in seen:
                seen.add(key)
                out.append(s)
    return out[:cap]


def with_graph(src: dict, patterns: list) -> dict:
    """The source with the compact form of its patterns, when it has any."""
    return {**src, "graph": [p.compact() for p in patterns]} if patterns else src


def patterned(tool: str, args: dict, output) -> list[tuple[dict, list]]:
    """The sources one tool result gives, each with the graph patterns it walked: none if it failed, found nothing, or only searched."""
    if not isinstance(output, dict) or "error" in output:
        return []
    if tool == "get_recipes":
        # a category ("bed", "planks") shows the recipes of its simplest member: the source is for that item
        found = output["items"] if "items" in output else [output if "item" in output else {**output, "item": output.get("shownFor")}]
        return [(source(GAME_DATA, f"Recipes for {i['item']}"), graphs.recipe_patterns(i["item"], i["recipes"]))
                for i in found if i.get("item") and i.get("recipes")]
    if tool == "what_do_i_need":
        if not output.get("item") or not (output.get("steps") or output.get("gather")):
            return []
        mine = [(source(GAME_DATA, f"What is needed to make {output['item']}"), graphs.route_patterns(output))]
        if output.get("forYou"):                           # the route was worked out for this player's inventory
            mine.append((source(STATE, "Your inventory"), graphs.held_patterns(output) or [graphs.path("Player", graphs.Rel("HOLDS"), "Item")]))
        return mine
    if tool == "where_to_find":
        views = output["results"] if "results" in output else [output]
        return [(source(GAME_DATA, f"Where to find {v['name']}"), graphs.where_patterns(v)) for v in views if v.get("name") and v.get("kind")]
    if tool == "my_state":
        return [(source(STATE, "Your inventory and position"), graphs.state_patterns(output))] if output.get("player") else []
    if tool == "search_wiki":
        # a passage marked weak was offered to the model but may not have been used: only the others count as a source
        return [(source(WIKI, h["section"] if h["section"] == h["page"] else f"{h['page']} > {h['section']}", h.get("url")),
                 [graphs.wiki_pattern(h["page"], h["section"])])
                for h in output.get("hits", []) if h.get("page") and h.get("section") and not h.get("weak")]
    return []


def sources_for(tool: str, args: dict, output) -> list[dict]:
    """The sources one tool result gives, with their graph lines."""
    return [with_graph(s, patterns) for s, patterns in patterned(tool, args, output)]
