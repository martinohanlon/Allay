"""Paper server jar -> the world: mobs, biomes, spawns, structures, dimensions and ore placement.

Ported from MineCorp's loader/load_world.py (https://github.com/martinohanlon/minecorp), MIT licensed like
this project. The parsing and the graph shape are unchanged; the Neo4j writer was replaced (graph/build.py).

    (Mob)                      every creature, not only those that drop something
    (MobClass)-[:INCLUDES]->(Mob | MobClass)          entity-type tags: Undead, Illager, ...
    (Biome {temperature, downfall, hasPrecipitation}) and (BiomeClass)-[:INCLUDES]->(Biome | BiomeClass)   biome tags
    (Biome)-[:SPAWNS {category, weight, min, max}]->(Mob)
    (Structure {type, step, ...})-[:GENERATES_IN]->(Biome | BiomeClass)
    (Structure)-[:SPAWNS {category, boundingBox, weight, min, max}]->(Mob)
    (Dimension {minY, height})-[:HAS_BIOME]->(BiomeClass)
    (Biome)-[:GENERATES {step}]->(PlacedFeature:Ore)-[:PLACES]->(Feature)-[:CREATES {replaces}]->(Block)
    (PlacedFeature)-[:IN_DIMENSION]->(Dimension)

An ore is two things in Minecraft's data: a Feature (what is made: a vein of a size that turns one stone into one ore)
and a PlacedFeature (where and how often: veins per chunk, heights, rarity). Heights are resolved to real block heights
for the dimension and clamped to the world; peakY is where a trapezoid is most common.
"""
from __future__ import annotations

import json
import re
import zipfile
from collections import Counter
from pathlib import Path

from graph.gathering import tag_members
from graph.recipes import DEFAULT_JAR, display_name  # noqa: F401

NOT_CREATURES = {"armor_stand", "player", "mannequin"}          # have entity loot tables but are not creatures
DIMENSION_TAGS = {"minecraft:overworld": "minecraft:is_overworld", "minecraft:the_nether": "minecraft:is_nether",
                  "minecraft:the_end": "minecraft:is_end"}
ORE_TYPES = {"ore", "scattered_ore"}
STEPS = ["raw_generation", "lakes", "local_modifications", "underground_structures", "surface_structures", "strongholds",
         "underground_ores", "underground_decoration", "fluid_springs", "vegetal_decoration", "top_layer_modification"]

READ = {                                                         # folder in the jar -> key in the dict read_world returns
    "worldgen/biome": "biomes", "tags/worldgen/biome": "biome_tags", "tags/entity_type": "entity_tags",
    "worldgen/structure": "structures", "dimension_type": "dimension_types",
    "worldgen/placed_feature": "placed", "worldgen/configured_feature": "configured",
}


# --------------------------------------------------------------------------- read

def read_world(jar: Path) -> dict:
    """The JSON the world graph is built from. Ids are 'minecraft:<path>'; tags are {id: list of values}; entity_loot is the
    set of names with a top-level entity loot table (the nested ones are sheep colours, not creatures)."""
    out: dict = {key: {} for key in READ.values()}
    out["entity_loot"] = set()
    pattern = re.compile(r"data/minecraft/(" + "|".join(re.escape(f) for f in READ) + r")/(.+)\.json")
    with zipfile.ZipFile(jar) as z:
        for name in z.namelist():
            m = pattern.fullmatch(name)
            if m:
                data = json.loads(z.read(name))
                out[READ[m.group(1)]][f"minecraft:{m.group(2)}"] = data["values"] if m.group(1).startswith("tags/") else data
                continue
            m = re.fullmatch(r"data/minecraft/loot_table/entities/([^/]+)\.json", name)
            if m:
                out["entity_loot"].add(m.group(1))
    return out


# --------------------------------------------------------------------------- tags as classes

def classes(tags: dict, members: set, kind: str) -> tuple[list[dict], list[dict]]:
    """Tags as classes with INCLUDES, like item categories. Returns (class rows, includes rows).

    A class is kept when it holds at least one of `members` (directly or through other tags), so tags about boats and arrows
    are not loaded as mob classes. Class ids keep the '#' of a tag reference ('#minecraft:undead')."""
    cache: dict = {}
    kept = {t for t in tags if tag_members(t, tags, cache) & members}
    rows = [{"id": "#" + t, "name": display_name(t.replace("/", "_"))} for t in sorted(kept)]
    includes = []
    for t in sorted(kept):
        for v in tags[t]:
            if isinstance(v, dict):
                v = v.get("id", "")
            if v.startswith("#"):
                if v[1:] in kept:
                    includes.append({"class": "#" + t, "member": v})
            elif v in members:
                includes.append({"class": "#" + t, "member": v})
    return rows, includes


# --------------------------------------------------------------------------- ore placement

def short(t: str) -> str:
    return t.split(":", 1)[-1]


def parse_count(value) -> tuple[int, int] | None:
    """A count provider as (min, max): a number, a constant, or a uniform range. None for anything else."""
    if isinstance(value, int):
        return value, value
    if isinstance(value, dict):
        kind = short(value.get("type", ""))
        if kind == "constant":
            return value["value"], value["value"]
        if kind == "uniform":
            return value["min_inclusive"], value["max_inclusive"]
    return None


def anchor_text(anchor: dict) -> str:
    """'absolute:80', 'above_bottom:-80', 'below_top:7'."""
    (key, value), = anchor.items()
    return f"{key}:{value}"


def anchor_y(anchor: dict, min_y: int, height: int) -> int:
    """A vertical anchor as a block height in a dimension that starts at min_y and is `height` blocks tall."""
    if "absolute" in anchor:
        return anchor["absolute"]
    if "above_bottom" in anchor:
        return min_y + anchor["above_bottom"]
    if "below_top" in anchor:
        return min_y + height - 1 - anchor["below_top"]
    raise ValueError(f"unknown vertical anchor {anchor}")


def parse_placement(placement: list[dict]) -> dict:
    """What the placement modifiers of an ore say: count per chunk, rarity, and the height range as anchors."""
    out = {"countMin": 1, "countMax": 1, "rarityChance": None, "shape": None, "minAnchor": None, "maxAnchor": None, "plateau": None}
    for m in placement:
        kind = short(m["type"])
        if kind == "count":
            parsed = parse_count(m["count"])
            if parsed:
                out["countMin"], out["countMax"] = parsed
        elif kind == "rarity_filter":
            out["rarityChance"] = m["chance"]
        elif kind == "height_range":
            h = m["height"]
            if "type" in h:
                out["shape"] = short(h["type"])
                out["minAnchor"], out["maxAnchor"] = h.get("min_inclusive"), h.get("max_inclusive")
                out["plateau"] = h.get("plateau")
            else:                                               # a single anchor
                out["shape"], out["minAnchor"], out["maxAnchor"] = "constant", h, h
    return out


def resolve_heights(p: dict, dimension: dict | None) -> dict:
    """minY, maxY and peakY as block heights, clamped to the world. None when the dimension or the range is not known."""
    keys = {"minY": None, "maxY": None, "peakY": None}
    if not dimension or not p["minAnchor"] or not p["maxAnchor"]:
        return keys
    low = anchor_y(p["minAnchor"], dimension["minY"], dimension["height"])
    high = anchor_y(p["maxAnchor"], dimension["minY"], dimension["height"])
    bottom, top = dimension["minY"], dimension["minY"] + dimension["height"] - 1
    clamp = lambda y: max(bottom, min(top, y))  # noqa: E731
    keys.update(minY=clamp(low), maxY=clamp(high))
    if p["shape"] == "trapezoid":
        keys["peakY"] = clamp((low + high) // 2)
    return keys


def ore_rows(w: dict, biome_dimension: dict, dimensions: dict, listed_by: dict, stats: Counter) -> dict:
    """Features, placed features and their relationships, for the ore placements only."""
    features, creates, placed_rows, places = {}, [], [], []
    for pid, pf in sorted(w["placed"].items()):
        ref = pf["feature"]
        if not isinstance(ref, str):
            stats["placed features with an inline feature (skipped)"] += 1
            continue
        cf = w["configured"].get(ref)
        if not cf or short(cf["type"]) not in ORE_TYPES:
            continue
        if ref not in features:
            config = cf["config"]
            features[ref] = {"id": ref, "name": display_name(ref), "type": short(cf["type"]), "size": config["size"],
                             "discardChance": config.get("discard_chance_on_air_exposure", 0.0)}
            for t in config["targets"]:
                rule = t["target"]
                replaces = "#" + rule["tag"] if "tag" in rule else rule.get("block", "")
                creates.append({"feature": ref, "block": t["state"]["Name"], "replaces": replaces})
        p = parse_placement(pf["placement"])
        dims = {biome_dimension[b] for b in listed_by.get(pid, ()) if b in biome_dimension}
        if len(dims) > 1:
            stats["ore placements generated in more than one dimension (heights not resolved)"] += 1
        dimension_id = next(iter(dims)) if len(dims) == 1 else None
        placed_rows.append({"id": pid, "name": display_name(pid), "feature": ref, **p,
                            **resolve_heights(p, dimensions.get(dimension_id)), "dimension": dimension_id,
                            "biomes": len(listed_by.get(pid, ()))})
        places.append({"placed": pid, "feature": ref})
    return {"features": list(features.values()), "creates": creates, "placed": placed_rows, "places": places}


# --------------------------------------------------------------------------- build

def biome_refs(value, biome_ids: set, kept_classes: set) -> list[str]:
    """What a structure's `biomes` field names: a biome tag ('#...'), a biome id, or a list of them, as node ids."""
    out = []
    for v in value if isinstance(value, list) else [value]:
        if isinstance(v, str) and v.startswith("#") and v[1:] in kept_classes:
            out.append(v)
        elif isinstance(v, str) and v in biome_ids:
            out.append(v)
    return out


def build(jar: Path) -> dict:
    """Turn the jar into node and relationship rows for the world."""
    w = read_world(jar)
    stats: Counter = Counter()
    biomes, structures = w["biomes"], w["structures"]

    # ---- mobs: every creature the data names
    spawned = {e["type"] for b in biomes.values() for lst in b.get("spawners", {}).values() for e in lst}
    spawned |= {e["type"] for s in structures.values() for ov in s.get("spawn_overrides", {}).values() for e in ov.get("spawns", [])}
    mob_ids = ({f"minecraft:{n}" for n in w["entity_loot"]} | spawned) - {f"minecraft:{n}" for n in NOT_CREATURES}
    mob_classes, mob_includes = classes(w["entity_tags"], mob_ids, "Mob")

    # ---- biomes
    biome_ids = set(biomes)
    biome_classes, biome_includes = classes(w["biome_tags"], biome_ids, "Biome")
    kept = {c["id"][1:] for c in biome_classes}
    cache: dict = {}
    biome_dimension = {}
    for dim, tag in DIMENSION_TAGS.items():
        for b in tag_members(tag, w["biome_tags"], cache) & biome_ids:
            biome_dimension[b] = dim
    biome_rows, spawns = [], []
    for bid, b in sorted(biomes.items()):
        row = {"id": bid, "name": display_name(bid), "temperature": b.get("temperature"), "downfall": b.get("downfall"),
               "hasPrecipitation": b.get("has_precipitation"), "temperatureModifier": b.get("temperature_modifier"),
               "spawnProbability": b.get("creature_spawn_probability")}
        biome_rows.append(row)
        for category, entries in sorted(b.get("spawners", {}).items()):
            for e in entries:
                spawns.append({"biome": bid, "mob": e["type"], "category": category, "weight": e["weight"],
                               "min": e["minCount"], "max": e["maxCount"]})

    # ---- dimensions
    dimensions = {}
    for dim, tag in DIMENSION_TAGS.items():
        d = w["dimension_types"].get(dim)
        if d:
            dimensions[dim] = {"id": dim, "name": display_name(dim), "minY": d["min_y"], "height": d["height"],
                               "logicalHeight": d.get("logical_height"), "hasSkylight": d.get("has_skylight"),
                               "hasCeiling": d.get("has_ceiling"), "tag": "#" + tag if tag in kept else None}
    has_biome = [{"dimension": d["id"], "class": d["tag"]} for d in dimensions.values() if d["tag"]]

    # ---- structures
    structure_rows, generates_in, structure_spawns = [], [], []
    for sid, s in sorted(structures.items()):
        suppressed = sorted(c for c, ov in s.get("spawn_overrides", {}).items() if not ov.get("spawns"))
        structure_rows.append({"id": sid, "name": display_name(sid), "type": short(s["type"]), "step": s.get("step"),
                               "terrainAdaptation": s.get("terrain_adaptation"), "suppressedSpawns": suppressed})
        for ref in biome_refs(s.get("biomes", []), biome_ids, kept):
            generates_in.append({"structure": sid, "biome": ref})
        for category, ov in sorted(s.get("spawn_overrides", {}).items()):
            for e in ov.get("spawns", []):
                structure_spawns.append({"structure": sid, "mob": e["type"], "category": category, "boundingBox": ov.get("bounding_box"),
                                         "weight": e["weight"], "min": e["minCount"], "max": e["maxCount"]})

    # ---- ore
    listed_by: dict = {}
    generates = []
    for bid, b in sorted(biomes.items()):
        for index, step in enumerate(b.get("features", [])):
            for f in step:
                listed_by.setdefault(f, set()).add(bid)
    ores = ore_rows(w, biome_dimension, dimensions, listed_by, stats)
    ore_ids = {p["id"] for p in ores["placed"]}
    for bid, b in sorted(biomes.items()):
        for index, step in enumerate(b.get("features", [])):
            for f in step:
                if f in ore_ids:
                    generates.append({"biome": bid, "placed": f, "step": STEPS[index] if index < len(STEPS) else f"step_{index}"})

    stats.update({"mobs": len(mob_ids), "mob classes": len(mob_classes), "biomes": len(biome_rows), "biome classes": len(biome_classes),
                  "structures": len(structure_rows), "dimensions": len(dimensions), "ore features": len(ores["features"]),
                  "ore placements": len(ores["placed"]), "biome spawn relationships": len(spawns),
                  "structure spawn relationships": len(structure_spawns), "structure to biome links": len(generates_in),
                  "biome to ore placement links": len(generates)})
    return {"mobs": [{"id": m, "name": display_name(m)} for m in sorted(mob_ids)], "mobClasses": mob_classes, "mobIncludes": mob_includes,
            "biomes": biome_rows, "biomeClasses": biome_classes, "biomeIncludes": biome_includes, "spawns": spawns,
            "dimensions": list(dimensions.values()), "hasBiome": has_biome, "structures": structure_rows, "generatesIn": generates_in,
            "structureSpawns": structure_spawns, "generates": generates, **ores, "stats": stats}
