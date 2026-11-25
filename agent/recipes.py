"""Recipe tools: get_recipes (every way to make one item) and what_do_i_need (the ordered route from base materials).

Ported from MineCorp (https://github.com/martinohanlon/minecorp, agent/minecorp_agent/tools.py), MIT licensed like this project. The
route logic is unchanged: stop at gathered resources, avoid silk-touch-only inputs and reversals (ingot <- nuggets <- ingot), prefer
the simplest recipe. Changes for this graph: gathering actions point at their target with TARGETS and at their tool with NEEDS_TOOL,
and the notes and size limits are much shorter because a local model reads them slowly.

How to read the graph (repeated in tool output so the model cannot misread it):
- every requirement of a recipe is needed together (AND);
- an `anyOf` entry is a category of items: use any ONE of its options, except those listed in `except`.
"""
from __future__ import annotations

import json
import math
from typing import Any

from . import live
from .graph import Graph
from .names import search_names

READING_NOTE = ("Everything in 'requires' is needed together. 'anyOf' is a category: any ONE option works (not those in 'except'). "
               )
WHAT_BUDGET = 3800   # characters: what_do_i_need shrinks the route depth until the answer fits

# Lower is preferred when choosing the main route in what_do_i_need.
TYPE_PRIORITY = {
    "crafting_shaped": 0, "crafting_shapeless": 0, "crafting_transmute": 1,
    "smelting": 2, "smoking": 3, "campfire_cooking": 3, "blasting": 4,
    "smithing_transform": 5, "stonecutting": 6, "smithing_trim": 7,
}


# --------------------------------------------------------------------------- finding items

def search_items(graph: Graph, text: str, limit: int = 10) -> list[dict]:
    """Items and categories matching the text, best matches first (see names.search_names)."""
    return search_names(graph, text, ("item", "category"), limit)


def resolve_item(graph: Graph, ref: str, want_category: bool | None = None) -> tuple[dict | None, dict | None]:
    """Turn a name or id into one item. Returns (item, None) or (None, error-for-the-model)."""
    rows = search_items(graph, ref, 12)
    if want_category is not None:
        rows = [r for r in rows if r["isCategory"] == want_category]
    if not rows:
        kind = "category" if want_category else "item"
        return None, {"error": f"No {kind} matches '{ref}'. Try find with other words."}
    top = rows[0]
    best = [r for r in rows if r["rank"] == top["rank"]]
    if top["rank"] <= 1 or len(best) == 1:
        return top, None
    return None, {"error": f"'{ref}' is ambiguous. Retry now with the first candidate's id, or ask for a specific kind (not just '{ref}').",
                  "candidates": [_brief(r) for r in rows[:8]]}


def _brief(r: dict) -> dict:
    """Compact item description for the model."""
    out = {"id": r["id"], "name": r["name"]}
    if r.get("isCategory"):
        out["category"] = True
        out["options"] = r.get("options")
    return out


# --------------------------------------------------------------------------- recipes

def fetch_recipes(graph: Graph, item_id: str) -> list[dict]:
    """All recipes that create the item, each with its requirements and (for categories) examples."""
    recipes = graph.read(
        """
        MATCH (i:Item {id: $id})<-[cr:CREATES]-(r:Recipe)
        OPTIONAL MATCH (r)-[u:USES_STATION]->(s:Station)
        RETURN r.id AS id, r.name AS name, r.type AS type, cr.count AS yields, s.name AS station, s.id AS stationId,
               coalesce(u.optional, false) AS stationOptional, r.pattern AS pattern, r.special AS special
        ORDER BY r.id
        """, id=item_id)
    if not recipes:
        return []
    ids = [r["id"] for r in recipes]
    reqs = graph.read(
        """
        MATCH (r:Recipe)-[q:REQUIRES]->(t:Item) WHERE r.id IN $ids
        RETURN r.id AS rid, t.id AS id, t.name AS name, t:ItemClass AS isCategory, t.size AS options,
               q.count AS count, q.role AS role, q.slot AS slot, q.excludesNames AS excluded
        ORDER BY rid, q.role, q.slot
        """, ids=ids)
    cat_ids = sorted({q["id"] for q in reqs if q["isCategory"]})
    members: dict[str, list[dict]] = {}
    if cat_ids:
        for row in graph.read(
                """
                MATCH (c:ItemClass)-[:INCLUDES*]->(m:Item) WHERE c.id IN $ids AND NOT m:ItemClass
                WITH c, m ORDER BY m.name
                WITH c, collect(DISTINCT {id: m.id, name: m.name}) AS ms
                RETURN c.id AS id, ms[0..40] AS members
                """, ids=cat_ids):
            members[row["id"]] = row["members"]
    by_recipe: dict[str, list] = {}
    for q in reqs:
        q = {**q, "examples": []}
        if q["isCategory"]:
            ms = [m for m in members.get(q["id"], []) if m["name"] not in (q["excluded"] or [])]
            if q["options"] == 1 and ms:
                # a category with a single member is just that item
                q.update(via=q["name"], id=ms[0]["id"], name=ms[0]["name"], isCategory=False, options=None)
            else:
                q["examples"] = [m["name"] for m in ms[:3]]
        by_recipe.setdefault(q["rid"], []).append(q)
    for r in recipes:
        r["reqs"] = by_recipe.get(r["id"], [])
    return recipes


def _req_view(q: dict) -> dict:
    """One requirement as the model should see it."""
    out: dict = {}
    if q["isCategory"]:
        out["anyOf"] = q["name"]
        out["options"] = q["options"]
        out["examples"] = q["examples"]
        if q["excluded"]:
            out["except"] = q["excluded"]
    else:
        out["item"] = q["name"]
        if q.get("via"):
            out["_via"] = q["via"]            # the category the graph really requires (private: see budget.without_private)
    out["count"] = q["count"]
    if q["role"] != "ingredient":
        out["role"] = q["role"]
    return out


RECIPE_VERBS = {"smelting": "Smelt", "blasting": "Blast", "smoking": "Smoke", "campfire_cooking": "Cook",
                "stonecutting": "Cut", "smithing_transform": "Smith", "smithing_trim": "Smith"}


def do_text(r: dict, item_name: str) -> str:
    """The recipe as one line with the totals: 'Craft: 3 Iron Ingot, 2 Stick -> 1 Iron Pickaxe at Crafting Table'.

    A small model reads a list of ingredients but does not add them up (it said shears need 'an iron ingot' when the layout shows one
    ingot in each of two slots); the route steps already use this form and the model repeats them accurately."""
    inputs = ", ".join(f"{q['count'] or 1} of any {q['name']}" if q["isCategory"] else f"{q['count'] or 1} {q['name']}" for q in r["reqs"])
    text = f"{RECIPE_VERBS.get(r['type'], 'Craft')}: {inputs or 'see requires'} -> {r['yields'] or 1} {item_name}"
    if r["station"]:
        text += f" at {r['station']}" + (" (or in your 2x2 inventory grid)" if r.get("stationOptional") else "")
    return text


def _recipe_view(r: dict, item_name: str | None = None) -> dict:
    """One recipe as the model should see it, including the crafting layout when there is one."""
    out = {"do": do_text(r, item_name or r["name"]), "recipe": r["name"], "type": r["type"], "station": r["station"], "makes": r["yields"],
           "requires": [_req_view(q) for q in r["reqs"]]}
    if r.get("stationOptional"):
        out["stationOptional"] = True
    if r["special"]:
        out["note"] = "Special recipe: inputs are not listed in the data."
    if r.get("pattern"):
        out["layout"] = layout_rows(r["pattern"], {q["slot"]: (f"{q['name']} (any)" if q["isCategory"] else q["name"])
                                                   for q in r["reqs"] if q["slot"]})
    elif r["type"] == "crafting_shapeless":
        out["shapeless"] = True                      # the ingredients go anywhere in the grid
    return out


def layout_rows(pattern: list[str], key: dict[str, str]) -> list[str]:
    """A crafting grid in words, one line per row: 'top: 3 Planks (any)', 'middle: Planks (any), empty, Planks (any)'.

    The raw pattern ("###", "# #", "###") is easy for a small model to misread (it described a chest as a furnace with 3, 1, 3 planks), so
    the code does the reading."""
    labels = {1: ["row"], 2: ["top", "bottom"], 3: ["top", "middle", "bottom"]}[min(max(len(pattern), 1), 3)]
    rows = []
    for label, row in zip(labels, pattern):
        cells = [key.get(c, "empty") if c != " " else "empty" for c in row]
        same = len(set(cells)) == 1 and cells[0] != "empty"
        rows.append(f"{label}: " + (f"{len(cells)} {cells[0]}" if same and len(cells) > 1 else ", ".join(cells)))
    return rows


MANY_ITEMS = 8   # a name that fits this many items or fewer shows the recipes of each, so the model need not ask again


def _recipes_for_each(graph: Graph, ref: str, candidates: list[dict]) -> dict:
    """The recipes of several items a name could mean, for a generic name such as 'pickaxe'."""
    out = []
    for c in candidates:
        recipes = fetch_recipes(graph, c["id"])
        out.append({"item": c["name"], "recipes": [_recipe_view(r, c["name"]) for r in recipes]})
    return {"note": f"'{ref}' fits {len(out)} items, so each is shown. " + READING_NOTE, "items": out}


def name_arg(args: dict) -> str:
    """The name the model gave: `name`, or `item` as older prompts and traces spell it."""
    return str(args.get("name") or args.get("item") or "")


def _category_recipes(graph: Graph, ref: str) -> dict | None:
    """get_recipes for a category name ('planks', 'wool'): the recipes of its simplest craftable member, with how many members can be
    crafted. None when the name is not exactly a category (or an item of that name exists), so the usual rules apply."""
    rows = search_items(graph, ref, 12)
    cats = [r for r in rows if r["isCategory"] and r["rank"] <= 1]
    if not cats or any(not r["isCategory"] and r["rank"] <= 1 for r in rows):
        return None
    cat = cats[0]
    craftable = _craftable_members(graph, cat["id"])
    if not craftable["simplest"]:
        return {"category": cat["name"], "members": craftable["total"], "recipes": [],
                "note": "No item of this category is crafted. It is gathered from the world: use where_to_find."}
    recipes = fetch_recipes(graph, next(r["id"] for r in search_items(graph, craftable["simplest"], 5) if not r["isCategory"] and r["name"] == craftable["simplest"]))
    return {"category": cat["name"], "members": craftable["total"],
            "craftableMembers": f"{craftable['made']} of {craftable['total']}",
            "shownFor": craftable["simplest"], "recipes": [_recipe_view(r, craftable["simplest"]) for r in recipes],
            "note": (f"'{cat['name']}' is a category of {craftable['total']} items; these are the recipes for {craftable['simplest']}, the simplest. "
                     f"The others are made the same way from their own materials: call get_recipes with one specific item for its exact recipe. "
                     + READING_NOTE)}


def tool_get_recipes(graph: Graph, args: dict) -> dict:
    """get_recipes: every way to make one item (for a category, the simplest member's)."""
    by_category = _category_recipes(graph, name_arg(args))
    if by_category:
        return by_category
    item, err = resolve_item(graph, name_arg(args), want_category=False)
    if err:
        if "candidates" in err:
            several = [r for r in search_items(graph, name_arg(args), 40) if not r["isCategory"]]
            if 1 < len(several) <= MANY_ITEMS:
                return _recipes_for_each(graph, name_arg(args), several)   # "pickaxe": every kind, one call
        return err
    recipes = fetch_recipes(graph, item["id"])
    if not recipes:
        return {"item": item["name"], "recipes": [],
                "note": "No recipe creates this item. It is gathered from the world: use where_to_find."}
    out = {"item": item["name"], "note": READING_NOTE, "recipes": [_recipe_view(r, item["name"]) for r in recipes]}
    overview = route_overview(graph, item["id"])
    if overview:
        out["overview"] = {**overview, "meaning": "size of the main route from base materials to this item"}
    return out



# --------------------------------------------------------------------------- what do I need

class Route:
    """Works out the main route from base materials to one item, as an ordered list of steps."""

    VERBS = {"smelting": "Smelt", "blasting": "Blast", "smoking": "Smoke", "campfire_cooking": "Cook",
             "stonecutting": "Cut", "smithing_transform": "Smith", "smithing_trim": "Smith"}

    def __init__(self, graph: Graph, max_depth: int, shared: dict | None = None, player: str | None = None) -> None:
        """`shared` is an optional dict that lets many routes reuse one recipe/reversal cache.

        With a `player` (uuid) the route is worked out for what that player holds: an item they already have is not made
        or gathered again, and `used` says what was taken from their inventory. Each item is used once (a ledger)."""
        self.graph = graph
        self.max_depth = max_depth
        self.player = player
        self.have: dict[str, int] = live.inventory(graph, player) if player else {}
        self.start_have: dict[str, int] = dict(self.have)   # what they held before the route used any of it
        self.used: dict[str, int] = {}                   # item name -> how many came from the player's inventory
        shared = shared if shared is not None else {}
        self.recipes: dict[str, list[dict]] = shared.setdefault("recipes", {})
        self.reversal: dict[tuple[str, str], bool] = shared.setdefault("reversal", {})
        self.silk: dict[str, bool] = shared.setdefault("silk", {})
        self.mined: dict[str, list] = shared.setdefault("mined", {})
        self.sources: dict[str, list] = shared.setdefault("sources", {})
        self.totals: dict[tuple[str, bool], dict] = {}   # (name, is_category) -> {"count", "examples"}
        self.steps: dict[str, dict] = {}                 # item id -> step, in the order they must be done
        self.levels = 0                                  # deepest chain of crafted items
        self.not_expanded: set[str] = set()

    def recipes_for(self, item_id: str) -> list[dict]:
        if item_id not in self.recipes:
            self.recipes[item_id] = fetch_recipes(self.graph, item_id)
        return self.recipes[item_id]

    def is_reversal(self, made_id: str, input_id: str) -> bool:
        """True if the input can itself be made from the product (e.g. ingot <- nuggets <- ingot)."""
        key = (made_id, input_id)
        if key not in self.reversal:
            rows = self.graph.read(
                """
                MATCH (a:Item {id: $a})<-[:CREATES]-(r:Recipe)-[:REQUIRES]->(t:Item)
                WHERE t.id = $x OR EXISTS { (t)-[:INCLUDES*]->(:Item {id: $x}) }
                RETURN count(r) > 0 AS rev
                """, a=input_id, x=made_id)
            self.reversal[key] = bool(rows and rows[0]["rev"])
        return self.reversal[key]

    def mined_from(self, item_id: str) -> list[dict]:
        """Sources that make this item a gathered resource: a DIFFERENT block drops it (iron ore drops raw
        iron), or a mob drops it when killed or sheared (spiders drop string).

        Used to decide where a route stops. Empty if a block of the same name also drops the item (a log,
        obsidian): the data cannot tell a natural block from a placed one. Mob drops that are rare or
        conditional (an iron ingot from a zombie) do not count. For display use sources_of.
        """
        if item_id not in self.mined:
            self.mined[item_id] = self.graph.read(
                """
                MATCH (i:Item {id: $id})
                WHERE NOT EXISTS { (:Block {id: $id})<-[:TARGETS]-(:Mine)-[:CREATES {condition: 'default'}]->(i) }
                MATCH (h:Action)-[c:CREATES]->(i)
                WHERE h:Mine OR h:Kill OR h:Shear
                OPTIONAL MATCH (h)-[:TARGETS]->(b:Block) WHERE b.id <> i.id
                OPTIONAL MATCH (h)-[:TARGETS]->(m:Mob)
                WITH h, c, b, m
                WHERE (b IS NOT NULL AND c.condition = 'default')
                   OR (m IS NOT NULL AND c.condition IN ['default', 'killed_by_player'])
                OPTIONAL MATCH (h)-[:NEEDS_TOOL]->(t:Item)
                RETURN CASE WHEN h:Mine THEN 'mine' WHEN h:Kill THEN 'kill' ELSE 'shear' END AS how, coalesce(b.name, m.name) AS source, t.name AS tool
                ORDER BY (m IS NULL), (t IS NULL), source LIMIT 3
                """, id=item_id)
        return self.mined[item_id]

    def sources_of(self, item_id: str) -> list[dict]:
        """Ways to get this item from the world, for display: blocks that drop it (including a block of the
        same name), and mobs that drop it when killed or sheared.

        Each entry has how (mine, kill, shear), the source, and the tool if one is needed (`orBetter` says a
        better tool also works). Mobs come first, then a block that drops itself (obsidian before ender
        chest), then blocks that need a tool.
        """
        if item_id not in self.sources:
            self.sources[item_id] = self.graph.read(
                """
                MATCH (h:Action)-[c:CREATES]->(i:Item {id: $id})
                WHERE h:Mine OR h:Kill OR h:Shear
                OPTIONAL MATCH (h)-[:TARGETS]->(b:Block)
                OPTIONAL MATCH (h)-[:TARGETS]->(m:Mob)
                WITH h, c, i, b, m
                WHERE (b IS NOT NULL AND c.condition = 'default')
                   OR (m IS NOT NULL AND c.condition IN ['default', 'killed_by_player'])
                OPTIONAL MATCH (h)-[q:NEEDS_TOOL]->(t:Item)
                RETURN CASE WHEN h:Mine THEN 'mine' WHEN h:Kill THEN 'kill' ELSE 'shear' END AS how, coalesce(b.name, m.name) AS source, t.name AS tool,
                       coalesce(q.orBetter, false) AS orBetter, (b IS NOT NULL AND b.id = i.id) AS selfDrop
                ORDER BY (m IS NULL), (NOT selfDrop), (t IS NULL), source LIMIT 4
                """, id=item_id)
        return self.sources[item_id]

    def silk_only(self, item_id: str) -> bool:
        """True if mining only gives this item with silk touch (iron ore: the block drops raw iron)."""
        if item_id not in self.silk:
            rows = self.graph.read(
                "MATCH (a:Action)-[c:CREATES]->(:Item {id: $id}) WHERE a:Mine OR a:Kill OR a:Shear RETURN collect(DISTINCT c.condition) AS conds", id=item_id)
            conds = set(rows[0]["conds"]) if rows else set()
            self.silk[item_id] = bool(conds) and conds <= {"silk_touch"}
        return self.silk[item_id]

    def choose(self, item_id: str, path: frozenset) -> tuple[dict | None, list[dict], bool]:
        """Pick the preferred recipe for an item. Returns (recipe, other usable recipes, good).

        `good` is False when the best recipe only reverses a compaction (raw iron from a raw iron block) or
        needs an item that is only available with silk touch; such an item is better treated as mined.
        """
        usable = []
        for r in self.recipes_for(item_id):
            if r["special"] or not r["reqs"]:
                continue
            ids = {q["id"] for q in r["reqs"] if not q["isCategory"]}
            if ids & path:
                continue  # would need something already on this route
            reversal = any(self.is_reversal(item_id, i) for i in ids)
            # an input that mining only gives with silk touch is a poor route (smelt raw iron, not iron ore)
            silk = any(self.silk_only(i) and not self.recipes_for(i) for i in ids)
            usable.append((reversal, silk, TYPE_PRIORITY.get(r["type"], 9), len(r["reqs"]), len(r["id"]), r["id"], r))
        usable.sort(key=lambda x: x[:6])  # simplest recipe first: shorter id, then alphabetical
        ordered = [u[6] for u in usable]
        good = bool(usable) and not usable[0][0] and not usable[0][1]
        return (ordered[0] if ordered else None), ordered[1:], good

    def _add_total(self, name: str, is_category: bool, count: int, examples: list | None = None,
                   item_id: str | None = None) -> None:
        entry = self.totals.setdefault((name, is_category), {"count": 0, "examples": examples or [], "id": item_id})
        entry["count"] += count

    def _take_from_class(self, q: dict, count: int) -> int:
        """Use what the player holds of a category (any planks) and return how many are still needed."""
        if not self.player or not self.have:
            return count
        for held in live.held_in_class(self.graph, self.player, q["id"]):
            if count <= 0:
                break
            if held["name"] in (q["excluded"] or []):
                continue
            take = min(self.have.get(held["id"], 0), count)
            if take:
                self.have[held["id"]] -= take
                self.used[held["name"]] = self.used.get(held["name"], 0) + take
                count -= take
        return count

    def build(self, item_id: str, name: str, needed: int, path: frozenset, depth: int) -> None:
        """Record what is needed to get `needed` of this item. Steps are stored children-first."""
        if depth > 0 and self.have.get(item_id):         # the player already holds some (the item asked about is never taken)
            take = min(self.have[item_id], needed)
            self.have[item_id] -= take
            self.used[name] = self.used.get(name, 0) + take
            needed -= take
            if needed <= 0:
                return
        too_deep = depth >= self.max_depth
        recipe, others, good = (None, [], False) if too_deep else self.choose(item_id, path | {item_id})
        # A mined resource is a base material. For the item asked about (depth 0) only when its recipe needs a block
        # that mining gives with silk touch alone: diamonds are mined, not smelted from diamond ore.
        needs_silk = recipe is not None and any(self.silk_only(q["id"]) and not self.recipes_for(q["id"])
                                                for q in recipe["reqs"] if not q["isCategory"])
        mined = (depth > 0 or needs_silk) and not good and bool(self.mined_from(item_id))
        if mined:
            recipe, others = None, []
        if recipe is None:
            if too_deep and not mined:
                self.not_expanded.add(name)
            self._add_total(name, False, needed, item_id=item_id)
            return
        self.levels = max(self.levels, depth + 1)
        crafts = math.ceil(needed / (recipe["yields"] or 1))
        uses: dict[str, dict] = {}
        for q in recipe["reqs"]:
            count = (q["count"] or 1) * crafts
            if q["isCategory"]:
                still = self._take_from_class(q, count)
                if still:
                    self._add_total(q["name"], True, still, q["examples"])
                uses[f"any {q['name']}"] = {"anyOf": q["name"], "count": count, "examples": q["examples"],
                                            **({"except": q["excluded"]} if q["excluded"] else {})}
            else:
                self.build(q["id"], q["name"], count, path | {item_id}, depth + 1)
                uses[q["name"]] = {"item": q["name"], "count": count, **({"_via": q["via"]} if q.get("via") else {})}
        step = self.steps.get(item_id)
        if step is None:
            self.steps[item_id] = {
                "makes": name, "amount": crafts * (recipe["yields"] or 1), "recipe": recipe["name"],
                "type": recipe["type"], "station": recipe["station"], "stationId": recipe["stationId"],
                "stationOptional": bool(recipe.get("stationOptional")), "times": crafts, "uses": uses,
                "otherWays": [f"{o['name']} ({o['type']})" for o in others[:2]],
            }
        else:  # the same item is needed in two places: do it once, in bulk
            step["times"] += crafts
            step["amount"] += crafts * (recipe["yields"] or 1)
            for key, u in uses.items():
                if key in step["uses"]:
                    step["uses"][key]["count"] += u["count"]
                else:
                    step["uses"][key] = u

    def ordered_steps(self) -> list[dict]:
        """The steps in the order to do them, each with a ready-to-read `do` line."""
        out = []
        for n, s in enumerate(self.steps.values(), 1):
            verb = self.VERBS.get(s["type"], "Craft")
            inputs = ", ".join(
                f"{u['count']} {u['anyOf']} (any)" if "anyOf" in u else f"{u['count']} {u['item']}"
                for u in s["uses"].values())
            do = f"{verb}: {inputs} -> {s['amount']} {s['makes']}"
            if s["station"]:
                do += f" at {s['station']}" + (" (or in your 2x2 inventory grid)" if s.get("stationOptional") else "")
            if s["times"] > 1:
                do += f" ({s['times']} times)"
            step = {"step": n, "do": do, "uses": list(s["uses"].values())}
            if s["otherWays"]:
                step["otherWays"] = s["otherWays"]
            out.append(step)
        return out

    def gather(self) -> list[dict]:
        """Base materials to collect first, with totals."""
        out = []
        for (name, is_cat), v in sorted(self.totals.items()):
            entry = {("anyOf" if is_cat else "item"): name, "total": v["count"]}
            if is_cat and v["examples"]:
                entry["examples"] = v["examples"]
            if not is_cat and v.get("id"):
                how = self.sources_of(v["id"])
                if how:
                    entry["getFrom"] = [{"how": h["how"], "from": h["source"],
                                         **({"tool": h["tool"] + (" or better" if h["orBetter"] else "")} if h["tool"] else {})}
                                        for h in how]
            out.append(entry)
        return out

    def stations_to_make(self) -> list[dict]:
        """How to make each station the steps use (a furnace, a crafting table), by its own preferred recipe.

        A station is where a recipe is done, not an ingredient, so the steps do not include making it. Only the
        station's own recipe is given: its inputs are ordinary items the player gathers."""
        used: dict[str, str] = {}
        for s in self.steps.values():
            if s["stationId"] and not s.get("stationOptional"):        # a station the player can do without is not one they must make
                used.setdefault(s["stationId"], s["station"])
        out = []
        for sid, name in sorted(used.items(), key=lambda kv: kv[1]):
            recipe, _, _ = self.choose(sid, frozenset({sid}))
            if recipe is None:
                out.append({"station": name, "_id": sid, "make": "no recipe in the data"})
                continue
            inputs = ", ".join(f"{q['count'] or 1} {q['name']}" + (f" (any, such as {', '.join(q['examples'][:3])})" if q["isCategory"] and q["examples"] else " (any)" if q["isCategory"] else "")
                               for q in recipe["reqs"])
            entry = {"station": name, "_id": sid, "make": f"Craft: {inputs} -> {recipe['yields'] or 1} {name}"}
            if recipe["station"] and recipe["station"] != name and not recipe.get("stationOptional"):
                entry["at"] = recipe["station"]
            elif recipe.get("stationOptional"):
                entry["note"] = "this fits the 2x2 grid in your inventory: no crafting table is needed to make it"
            out.append(entry)
        return out

    def overview(self) -> dict:
        """A small summary of how big the job is."""
        return {"craftingSteps": len(self.steps), "chainLength": self.levels,
                "baseMaterials": len(self.totals),
                "stations": sorted({s["station"] for s in self.steps.values() if s["station"] and not s.get("stationOptional")}),
                "truncated": bool(self.not_expanded)}


def route_overview(graph: Graph, item_id: str) -> dict | None:
    """Overview of the main route for one item, or None if it cannot be worked out."""
    try:
        route = Route(graph, 6)
        route.build(item_id, "", 1, frozenset(), 0)
        return route.overview() if route.steps else None
    except Exception:
        return None


def tool_what_do_i_need(graph: Graph, args: dict) -> dict:
    """what_do_i_need: ordered steps from base materials to an item, with totals to gather."""
    item, err = resolve_item(graph, name_arg(args), want_category=False)
    variant_note = None
    if err:
        # "bed" or "wool": many kinds that differ only by colour. Show one and say so, rather than asking the player to choose.
        kinds = [r for r in search_items(graph, name_arg(args), 40) if not r["isCategory"]]
        word = name_arg(args).strip().split()[-1].lower() if name_arg(args).strip() else ""
        if "candidates" in err and len(kinds) > MANY_ITEMS and all(r["name"].lower().endswith(word) for r in kinds):
            def size_of(r: dict) -> tuple:
                ov = route_overview(graph, r["id"])
                return (ov["craftingSteps"] if ov else 99, r["name"])
            item = min(kinds[:24], key=size_of)                      # the simplest kind: a white bed needs no dye
            variant_note = (f"'{name_arg(args)}' comes in {len(kinds)} kinds (colours); this route is for {item['name']}, the simplest. "
                            f"The others use the same steps with their own dye or materials.")
        else:
            return err
    quantity = max(1, min(int(args.get("quantity", 1) or 1), 64))
    player = args.get("_player") or None                     # set by the loop from the request, never by the model
    for depth in (6, 4, 3, 2):  # shrink if the answer would be too large for the model (it reads slowly)
        route = Route(graph, depth, player=player)
        route.build(item["id"], item["name"], quantity, frozenset(), 0)
        result = {"item": item["name"], "quantity": quantity,
                  "gather": route.gather(),
                  "steps": route.ordered_steps(),
                  "overview": route.overview(),
                  "note": ("'gather' = base materials to collect (with getFrom). 'steps' = the main route, in order; "
                           "'otherWays' are alternatives. " + READING_NOTE +
                           " Add 'stations' (how to make a furnace or crafting table) only when the player wants every detail.")}
        if variant_note:
            result["shownFor"] = variant_note
        stations = route.stations_to_make()
        if player:
            held = [s["station"] for s in stations if route.start_have.get(s["_id"])]
            stations = [s for s in stations if not route.start_have.get(s["_id"])]
            result["forYou"] = True
            result["fromYourInventory"] = [{"item": n, "count": c} for n, c in sorted(route.used.items())]
            if held:
                result["youHoldStations"] = held
            result["summary"] = _missing_summary(result["gather"], route.used)
            result["note"] += (" This route is for the asking player: 'fromYourInventory' is what they already hold and need not gather or make; "
                               "'gather' and 'steps' are only what is still missing; 'summary' says it in one line. "
                               "Whether they have a placed furnace or crafting table is not known: say which stations the steps use.")
        if stations:
            result["stations"] = stations
        if route.not_expanded:
            result["notExpanded"] = sorted(route.not_expanded)
        if len(json.dumps(result, separators=(',', ':'))) <= WHAT_BUDGET:
            return result
    return result


# --------------------------------------------------------------------------- helpers

def _missing_summary(gather: list[dict], used: dict[str, int]) -> str:
    """One sentence a small model can repeat: what is still to gather and what the player already holds."""
    to_gather = ", ".join(f"{g['total']} {g.get('item') or 'any ' + g['anyOf']}" for g in gather)
    holds = ", ".join(f"{c} {n}" for n, c in sorted(used.items()))
    first = f"Still to gather: {to_gather}." if to_gather else "No materials are missing: the player holds everything the steps use."
    return first + (f" Already held and used: {holds}." if holds else "")


def _craftable_members(graph: Graph, class_id: str) -> dict:
    """How many items of a category have a recipe, and the simplest of them to make (fewest steps from base materials)."""
    rows = graph.read("""
        MATCH (:ItemClass {id: $id})-[:INCLUDES*]->(m:Item) WHERE NOT m:ItemClass
        WITH DISTINCT m
        RETURN m.name AS name, EXISTS { (m)<-[:CREATES]-(:Recipe) } AS made, coalesce(m.routeSteps, 99) AS steps""", id=class_id)
    made = sorted((r for r in rows if r["made"]), key=lambda r: (r["steps"], r["name"]))
    return {"total": len(rows), "made": len(made), "simplest": made[0]["name"] if made else None}
