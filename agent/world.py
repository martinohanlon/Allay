"""World tools: find (search by name) and where_to_find (where things are: ores and their heights, what drops an item, where mobs spawn).

Written for this project, from MineCorp's design (agent/minecorp_agent/world.py): the same follow-the-graph idea in a much smaller form.
An item goes to the blocks to mine and the mobs to kill that give it; a block to its ore heights; a mob to its biomes; a biome to
its mobs, ores and structures; a structure to its biomes. Biome lists are compressed ("every Overworld biome except ...") because a
list of 40 names costs seconds to read on a local model.
"""
from __future__ import annotations

from .graph import Graph
from .names import KIND_NAMES, search_names
from .recipes import resolve_item  # noqa: F401  (re-exported for the tool registry)

MAX_LISTED = 8


def num(x):
    """1.0 -> 1, 2.5 stays 2.5 (counts come from the data as floats)."""
    return int(x) if isinstance(x, float) and x == int(x) else x

WHEN_WORDS = {"silk_touch": "only with Silk Touch", "shears": "only with shears", "state": "only in some block states (for example fully grown)",
              "chance": "sometimes", "killed_by_player": "only when a player kills it"}


def when_text(condition: str | None) -> str | None:
    """Plain words for a drop condition; None for a normal drop."""
    if not condition or condition == "default":
        return None
    return ", ".join(WHEN_WORDS.get(part, part) for part in condition.split("+"))


def names_phrase(names: list[str], limit: int = MAX_LISTED) -> str:
    names = sorted(set(names))
    if len(names) <= limit:
        return ", ".join(names)
    return f"{', '.join(names[:limit])} and {len(names) - limit} more"


def biome_phrase(graph: Graph, names: list[str]) -> str:
    """A set of biomes in words: 'every Overworld biome', 'every Overworld biome except Deep Dark', or a short list."""
    chosen = set(names)
    if not chosen:
        return "none"
    dims = graph.read("MATCH (d:Dimension)-[:HAS_BIOME]->(:BiomeClass)-[:INCLUDES*0..]->(b:Biome) "
                      "RETURN d.name AS dim, collect(DISTINCT b.name) AS names")
    parts = []
    covered: set[str] = set()
    for d in sorted(dims, key=lambda d: -len(set(d["names"]) & chosen)):
        members = set(d["names"])
        inside = chosen & members
        if not inside:
            continue
        missing = members - chosen
        if not missing:
            parts.append(f"every {d['dim'].removeprefix('The ')} biome")
            covered |= inside
        elif len(missing) <= 4 and len(inside) >= 8:
            parts.append(f"every {d['dim'].removeprefix('The ')} biome except {', '.join(sorted(missing))}")
            covered |= inside
    rest = chosen - covered
    if rest:
        parts.append(names_phrase(sorted(rest)))
    return "; ".join(parts)


# --------------------------------------------------------------------------- ores

def ore_places(graph: Graph, block_ids: list[str]) -> list[dict]:
    """Where the ore blocks generate: one entry per placement (blocks found in the same places share it)."""
    rows = graph.read(
        """
        MATCH (p:PlacedFeature:Ore)-[:PLACES]->(f:Feature)-[:CREATES]->(b:Block) WHERE b.id IN $ids
        OPTIONAL MATCH (p)-[:IN_DIMENSION]->(d:Dimension)
        RETURN p.id AS pid, collect(DISTINCT b.name) AS blocks, p.minY AS lo, p.maxY AS hi, p.peakY AS peak,
               p.countMin AS cmin, p.countMax AS cmax, p.rarityChance AS rarity, f.size AS size, d.name AS dim
        ORDER BY p.id
        """, ids=block_ids)
    out = []
    for r in rows:
        biomes = [b["n"] for b in graph.read("MATCH (b:Biome)-[:GENERATES]->(:PlacedFeature {id: $pid}) RETURN b.name AS n", pid=r["pid"])]
        entry = {"blocks": sorted(r["blocks"]), "dimension": r["dim"], "biomes": biome_phrase(graph, biomes),
                 "_lo": r["lo"], "_hi": r["hi"], "_peak": r["peak"]}
        out.append(entry)
    return out


def merge_places(places: list[dict]) -> list[dict]:
    """Placements in the same dimension and biomes are one entry with the whole height range: Diamond Ore and Deepslate Diamond Ore,
    or the several placements (vein sizes) one ore has. Vein sizes and counts are left out: a player needs the heights."""
    merged: dict[tuple, dict] = {}
    for p in places:
        key = (p["dimension"], p["biomes"])
        m = merged.setdefault(key, {"blocks": set(), "dimension": p["dimension"], "biomes": p["biomes"], "_lo": None, "_hi": None, "_peaks": set()})
        m["blocks"] |= set(p["blocks"])
        for k, pick in (("_lo", min), ("_hi", max)):
            if p[k] is not None:
                m[k] = p[k] if m[k] is None else pick(m[k], p[k])
        if p["_peak"] is not None:
            m["_peaks"].add(p["_peak"])                 # iron has two: 16 (the middle placement) and 232 (the upper one)
    out = []
    for m in merged.values():
        e = {"blocks": sorted(m["blocks"]), "dimension": m["dimension"]}
        if m["_lo"] is not None:
            e["y"] = f"{m['_lo']} to {m['_hi']}"
            if m["_peaks"]:
                e["mostCommonAround"] = sorted(m["_peaks"])
        e["biomes"] = m["biomes"]
        out.append(e)
    return out


# --------------------------------------------------------------------------- per kind

def item_view(graph: Graph, item_id: str, name: str) -> dict:
    rows = graph.read(
        """
        MATCH (a:Action)-[c:CREATES]->(i:Item {id: $id}) WHERE a:Mine OR a:Kill OR a:Shear
        OPTIONAL MATCH (a)-[:TARGETS]->(b:Block) OPTIONAL MATCH (a)-[:TARGETS]->(m:Mob)
        OPTIONAL MATCH (a)-[n:NEEDS_TOOL]->(t:Item)
        RETURN b.id AS bid, b.name AS block, m.id AS mid, m.name AS mob, c.condition AS cond, c.count AS count,
               t.name AS tool, coalesce(n.orBetter, false) AS better
        ORDER BY (m IS NULL), coalesce(b.name, m.name)
        """, id=item_id)
    out: dict = {"name": name, "kind": "item"}
    mine = [r for r in rows if r["bid"]]
    kill = [r for r in rows if r["mid"]]
    if mine:
        out["mine"] = []
        for r in mine[:MAX_LISTED]:
            e = {"block": r["block"], "gives": num(r["count"])}
            if r["tool"]:
                e["tool"] = r["tool"] + (" or better" if r["better"] else "")
            if when_text(r["cond"]):
                e["when"] = when_text(r["cond"])
            out["mine"].append(e)
        places = merge_places(ore_places(graph, sorted({r["bid"] for r in mine})))
        if places:
            out["oreHeights"] = places[:3]
    if kill:
        out["kill"] = []
        for r in kill[:MAX_LISTED]:
            e = {"mob": r["mob"], "gives": num(r["count"])}
            if when_text(r["cond"]):
                e["when"] = when_text(r["cond"])
            out["kill"].append(e)
        out["note"] = "For where a mob spawns, call where_to_find with the mob."
    crafted = graph.read("MATCH (:Item {id: $id})<-[:CREATES]-(r:Recipe) RETURN count(r) AS n", id=item_id)[0]["n"]
    if crafted:
        out["alsoCrafted"] = "yes: call get_recipes"
    if not mine and not kill and not crafted:
        out["note"] = "This item is not mined, dropped or crafted in the data."
    return out


def block_view(graph: Graph, block_id: str, name: str) -> dict:
    places = merge_places(ore_places(graph, [block_id]))
    out: dict = {"name": name, "kind": "block"}
    if places:
        out["oreHeights"] = places[:3]
    else:
        out["note"] = "Not an ore: it has no set heights (it generates as part of the terrain or a structure)."
    return out


def mob_view(graph: Graph, mob_id: str, name: str) -> dict:
    rows = graph.read("MATCH (b:Biome)-[s:SPAWNS]->(:Mob {id: $id}) RETURN s.category AS cat, collect(DISTINCT b.name) AS biomes ORDER BY cat", id=mob_id)
    structs = graph.read("MATCH (st:Structure)-[s:SPAWNS]->(:Mob {id: $id}) RETURN collect(DISTINCT st.name) AS names", id=mob_id)
    out: dict = {"name": name, "kind": "mob",
                 "spawnsIn": [{"category": r["cat"], "biomes": biome_phrase(graph, r["biomes"])} for r in rows]}
    if structs and structs[0]["names"]:
        out["alsoInStructures"] = names_phrase(structs[0]["names"])
    if not rows and not out.get("alsoInStructures"):
        out["note"] = "It does not spawn naturally in any biome in the data."
    drops = graph.read(
        "MATCH (a:Action)-[:TARGETS]->(:Mob {id: $id}) MATCH (a)-[c:CREATES]->(i:Item) "
        "RETURN i.name AS item, c.count AS count, c.condition AS cond ORDER BY (c.condition <> 'default'), i.name", id=mob_id)
    if drops:
        out["drops"] = [{"item": d["item"], "count": num(d["count"]), **({"when": when_text(d["cond"])} if when_text(d["cond"]) else {})}
                        for d in drops[:MAX_LISTED]]
    return out


def biome_view(graph: Graph, biome_id: str, name: str) -> dict:
    mobs = graph.read("MATCH (:Biome {id: $id})-[s:SPAWNS]->(m:Mob) RETURN s.category AS cat, collect(DISTINCT m.name) AS mobs ORDER BY cat", id=biome_id)
    ores = graph.read(
        """
        MATCH (:Biome {id: $id})-[:GENERATES]->(p:PlacedFeature:Ore)-[:PLACES]->(:Feature)-[:CREATES]->(b:Block)
        WITH b.name AS block, min(p.minY) AS lo, max(p.maxY) AS hi
        RETURN block, lo, hi ORDER BY block
        """, id=biome_id)
    structs = graph.read(
        "MATCH (st:Structure)-[:GENERATES_IN]->(c)-[:INCLUDES*0..]->(:Biome {id: $id}) RETURN DISTINCT st.name AS n ORDER BY n", id=biome_id)
    out: dict = {"name": name, "kind": "biome",
                 "mobs": {r["cat"]: names_phrase(r["mobs"]) for r in mobs}}
    if ores:
        out["ores"] = [f"{r['block']} (y {r['lo']} to {r['hi']})" for r in ores[:MAX_LISTED]]
    if structs:
        out["structures"] = names_phrase([r["n"] for r in structs])
    return out


def structure_view(graph: Graph, structure_id: str, name: str) -> dict:
    biomes = graph.read(
        "MATCH (:Structure {id: $id})-[:GENERATES_IN]->(c)-[:INCLUDES*0..]->(b:Biome) RETURN DISTINCT b.name AS n", id=structure_id)
    return {"name": name, "kind": "structure", "biomes": biome_phrase(graph, [r["n"] for r in biomes])}


VIEWS = {"item": item_view, "block": block_view, "mob": mob_view, "biome": biome_view, "structure": structure_view}


# --------------------------------------------------------------------------- tools

def tool_find(graph: Graph, args: dict) -> dict:
    """find: search every kind of named thing by words."""
    kind = str(args.get("kind") or "").lower().strip() or None
    if kind and kind not in KIND_NAMES:
        return {"error": f"Unknown kind '{kind}'. Use one of: {', '.join(KIND_NAMES)}."}
    rows = search_names(graph, str(args.get("query", "")), (kind,) if kind else None, 8)
    if not rows:
        return {"matches": [], "note": "Nothing matched."}
    return {"matches": [{"name": r["name"], "kind": r["kind"], "id": r["id"]} for r in rows],
            "next": "These are only names. To answer, call get_recipes (how to make it), where_to_find (where it is, what it drops) "
                    "or what_do_i_need (the full route) with the exact name."}


def mined_material(graph: Graph, ref: str) -> dict | None:
    """For a bare material name ("iron", "gold", "copper") the item a player mines from its ore: raw iron, not iron axes.

    None when no item of that name is mined from an ore. "Raw ..." items come first (raw gold, not the nuggets of Nether gold ore)."""
    items = search_names(graph, ref, ("item",), 60)
    mined = {r["id"] for r in graph.read(
        "MATCH (a:Mine)-[c:CREATES]->(i:Item) WHERE i.id IN $ids AND c.condition = 'default' "
        "MATCH (a)-[:TARGETS]->(b:Block) WHERE EXISTS { (:Feature)-[:CREATES]->(b) } RETURN DISTINCT i.id AS id", ids=[r["id"] for r in items])}
    ores = sorted((r for r in items if r["id"] in mined), key=lambda r: (not r["name"].startswith("Raw "), r["rank"], len(r["name"])))
    return ores[0] if ores else None


def tool_where_to_find(graph: Graph, args: dict) -> dict:
    """where_to_find: where an item, block, mob, biome or structure is in the world."""
    ref = str(args.get("name") or args.get("item") or "")
    rows = search_names(graph, ref, tuple(VIEWS) + ("category",), 12)
    if not rows:
        return {"error": f"Nothing is called '{ref}'. Try find with other words."}
    best = [r for r in rows if r["rank"] <= 1] or [r for r in rows if r["rank"] == rows[0]["rank"]]
    chosen = [r for r in best if r["kind"] in VIEWS]
    if not chosen and ref.lower().strip().endswith("s"):
        # "zombies" is the exact name of a group (a mob class), but the player means the mob: try the singular
        single = search_names(graph, ref.strip()[:-1], tuple(VIEWS), 12)
        chosen = [r for r in single if r["rank"] <= 1]
    if not chosen or len({r["name"] for r in best}) > 4:
        material = mined_material(graph, ref)           # a group ("Copper") or many matches ("iron"): the player means the mined material
        if material:
            best = chosen = [material]
    if len({r["name"] for r in best}) > 4:
        return {"error": f"'{ref}' fits many things. Retry with one of these names.",
                "candidates": [{"name": r["name"], "kind": r["kind"], "id": r["id"]} for r in best[:8]]}
    if not chosen:
        return {"name": best[0]["name"], "kind": best[0]["kind"],
                "note": "This is a group of things. Ask about one specific member (use find to see them)."}
    results = []
    done: set[tuple[str, str]] = set()
    item_ids = {r["id"] for r in chosen if r["kind"] == "item"}
    for r in chosen:
        key = (r["kind"], r["id"])
        if key in done or (r["kind"] == "block" and r["id"] in item_ids):   # the item view already covers a block of the same name
            continue
        done.add(key)
        results.append(VIEWS[r["kind"]](graph, r["id"], r["name"]))
    return results[0] if len(results) == 1 else {"results": results}
