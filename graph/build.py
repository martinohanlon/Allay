"""Build the domain graph from the Paper jar into a Relate store.

    python -m graph.build                       # data/world.rl from server/versions/26.2/paper-26.2.jar
    python -m graph.build --out data/test.rl --jar path/to/paper.jar
    python -m graph.build --dry-run             # parse and report, write nothing

The store is rebuilt from scratch every time (an existing file is replaced): the graph can always be
rebuilt from the jar. Relate allows one process to have the store open, so run this before starting the agent.
"""
from __future__ import annotations

import argparse
import os
import shutil
import sys
import time
from pathlib import Path

import relate

from graph import gathering, recipes, world
from graph.envfile import data_dir

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT = Path(os.environ.get("ALLAY_STORE") or data_dir() / "world.rl")
BATCH = 5000

NAME_INDEX = "names"
NAMED_LABELS = ("Item", "Mob", "Block", "Biome", "Structure", "MobClass", "BiomeClass")
UNIQUE = ("Item", "Recipe", "Block", "Mob", "Action", "Biome", "BiomeClass", "MobClass", "Structure",
          "Dimension", "Feature", "PlacedFeature")


class Writer:
    """Runs one parameterised statement over rows in batches."""

    def __init__(self, db):
        self.db = db
        self.statements = 0

    def run(self, query: str, rows: list[dict] | None = None) -> None:
        if rows is None:
            self.db.execute(query)
            self.statements += 1
            return
        for start in range(0, len(rows), BATCH):
            self.db.execute(query, {"rows": rows[start:start + BATCH]})
            self.statements += 1


def create_schema(w: Writer) -> None:
    for label in UNIQUE:
        w.run(f"CREATE CONSTRAINT {label.lower()}_id IF NOT EXISTS FOR (n:{label}) REQUIRE n.id IS UNIQUE")
    w.run(f"CREATE FULLTEXT INDEX {NAME_INDEX} IF NOT EXISTS FOR (n:{'|'.join(NAMED_LABELS)}) ON EACH [n.name]")


def write_recipes(w: Writer, g: dict) -> None:
    w.run("UNWIND $rows AS r MERGE (n:Item {id: r.id}) SET n.name = r.name", g["items"])
    w.run("UNWIND $rows AS r MERGE (n:Item {id: r.id}) SET n:ItemClass, n.name = r.name, n.inline = r.inline, n.size = r.size",
          g["classes"])
    w.run("UNWIND $rows AS r MERGE (n:Item {id: r.id}) SET n:Station, n.name = r.name", g["stations"])
    w.run("""UNWIND $rows AS r CREATE (n:Recipe {id: r.id, name: r.name, type: r.type, category: r.category, group: r.group,
                 experience: r.experience, cookingTime: r.cookingTime, pattern: r.pattern, key: r.key, special: r.special})""",
          g["recipes"])
    w.run("UNWIND $rows AS r MATCH (c:Item {id: r.cls}) MATCH (m:Item {id: r.target}) CREATE (c)-[:INCLUDES]->(m)", g["includes"])
    w.run("UNWIND $rows AS r MATCH (a:Recipe {id: r.recipe}) MATCH (b:Item {id: r.item}) CREATE (a)-[:CREATES {count: r.count}]->(b)",
          g["creates"])
    w.run("UNWIND $rows AS r MATCH (a:Recipe {id: r.recipe}) MATCH (b:Station {id: r.station}) "
          "CREATE (a)-[:USES_STATION {optional: r.optional}]->(b)", g["uses_station"])
    w.run("""UNWIND $rows AS r MATCH (a:Recipe {id: r.recipe}) MATCH (b:Item {id: r.target})
             CREATE (a)-[:REQUIRES {role: r.role, slot: r.slot, count: r.count, excludes: r.excludes,
                                    excludesNames: r.excludesNames}]->(b)""", g["requires"])


def write_gathering(w: Writer, g: dict) -> None:
    w.run("UNWIND $rows AS r MERGE (i:Item {id: r.id}) SET i.name = coalesce(i.name, r.name)", g["items"])
    w.run("UNWIND $rows AS r MERGE (b:Block {id: r.id}) SET b.name = r.name", g["blocks"])
    w.run("UNWIND $rows AS r MERGE (m:Mob {id: r.id}) SET m.name = r.name", g["mobs"])
    for verb in ("Mine", "Kill", "Shear"):
        w.run(f"""UNWIND $rows AS r WITH r WHERE r.verb = '{verb}'
                  CREATE (a:Action:{verb} {{id: r.id, name: r.name, tool: r.tool, minTier: r.minTier,
                                            toolRequired: r.toolRequired}})""", g["actions"])
    w.run("UNWIND $rows AS r WITH r WHERE r.kind = 'Block' MATCH (a:Action {id: r.action}), (b:Block {id: r.target}) "
          "CREATE (a)-[:TARGETS]->(b)", g["targets"])
    w.run("UNWIND $rows AS r WITH r WHERE r.kind = 'Mob' MATCH (a:Action {id: r.action}), (m:Mob {id: r.target}) "
          "CREATE (a)-[:TARGETS]->(m)", g["targets"])
    w.run("UNWIND $rows AS r MATCH (a:Action {id: r.action}), (i:Item {id: r.item}) "
          "CREATE (a)-[:CREATES {count: r.count, condition: r.condition}]->(i)", g["creates"])
    w.run("UNWIND $rows AS r MATCH (a:Action {id: r.action}), (i:Item {id: r.item}) "
          "CREATE (a)-[:NEEDS_TOOL {orBetter: r.orBetter}]->(i)", g["tools"])


def split(rows: list[dict], key: str) -> tuple[list[dict], list[dict]]:
    """Rows whose `key` is a class ('#...') and those whose is not."""
    return ([r for r in rows if r[key].startswith("#")], [r for r in rows if not r[key].startswith("#")])


def write_world(w: Writer, g: dict) -> None:
    w.run("UNWIND $rows AS r MERGE (m:Mob {id: r.id}) SET m.name = coalesce(m.name, r.name)", g["mobs"])
    w.run("UNWIND $rows AS r CREATE (:MobClass {id: r.id, name: r.name})", g["mobClasses"])
    classes, things = split(g["mobIncludes"], "member")
    w.run("UNWIND $rows AS r MATCH (c:MobClass {id: r.class}) MATCH (m:Mob {id: r.member}) CREATE (c)-[:INCLUDES]->(m)", things)
    w.run("UNWIND $rows AS r MATCH (c:MobClass {id: r.class}), (m:MobClass {id: r.member}) CREATE (c)-[:INCLUDES]->(m)", classes)
    w.run("""UNWIND $rows AS r CREATE (:Biome {id: r.id, name: r.name, temperature: r.temperature, downfall: r.downfall,
                 hasPrecipitation: r.hasPrecipitation, temperatureModifier: r.temperatureModifier,
                 spawnProbability: r.spawnProbability})""", g["biomes"])
    w.run("UNWIND $rows AS r CREATE (:BiomeClass {id: r.id, name: r.name})", g["biomeClasses"])
    classes, things = split(g["biomeIncludes"], "member")
    w.run("UNWIND $rows AS r MATCH (c:BiomeClass {id: r.class}) MATCH (b:Biome {id: r.member}) CREATE (c)-[:INCLUDES]->(b)", things)
    w.run("UNWIND $rows AS r MATCH (c:BiomeClass {id: r.class}), (b:BiomeClass {id: r.member}) CREATE (c)-[:INCLUDES]->(b)", classes)
    w.run("""UNWIND $rows AS r MATCH (b:Biome {id: r.biome}), (m:Mob {id: r.mob})
             CREATE (b)-[:SPAWNS {category: r.category, weight: r.weight, min: r.min, max: r.max}]->(m)""", g["spawns"])
    w.run("""UNWIND $rows AS r CREATE (:Dimension {id: r.id, name: r.name, minY: r.minY, height: r.height,
                 logicalHeight: r.logicalHeight, hasSkylight: r.hasSkylight, hasCeiling: r.hasCeiling})""", g["dimensions"])
    w.run("UNWIND $rows AS r MATCH (d:Dimension {id: r.dimension}), (c:BiomeClass {id: r.class}) CREATE (d)-[:HAS_BIOME]->(c)",
          g["hasBiome"])
    w.run("""UNWIND $rows AS r CREATE (:Structure {id: r.id, name: r.name, type: r.type, step: r.step,
                 terrainAdaptation: r.terrainAdaptation, suppressedSpawns: r.suppressedSpawns})""", g["structures"])
    classes, things = split(g["generatesIn"], "biome")
    w.run("UNWIND $rows AS r MATCH (s:Structure {id: r.structure}), (b:BiomeClass {id: r.biome}) CREATE (s)-[:GENERATES_IN]->(b)", classes)
    w.run("UNWIND $rows AS r MATCH (s:Structure {id: r.structure}), (b:Biome {id: r.biome}) CREATE (s)-[:GENERATES_IN]->(b)", things)
    w.run("""UNWIND $rows AS r MATCH (s:Structure {id: r.structure}), (m:Mob {id: r.mob})
             CREATE (s)-[:SPAWNS {category: r.category, boundingBox: r.boundingBox, weight: r.weight, min: r.min, max: r.max}]->(m)""",
          g["structureSpawns"])
    w.run("UNWIND $rows AS r CREATE (:Feature {id: r.id, name: r.name, type: r.type, size: r.size, discardChance: r.discardChance})",
          g["features"])
    w.run("UNWIND $rows AS r MATCH (f:Feature {id: r.feature}), (b:Block {id: r.block}) CREATE (f)-[:CREATES {replaces: r.replaces}]->(b)",
          g["creates"])
    placed = [{**r, "minAnchor": r["minAnchor"] and world.anchor_text(r["minAnchor"]),
               "maxAnchor": r["maxAnchor"] and world.anchor_text(r["maxAnchor"])} for r in g["placed"]]
    w.run("""UNWIND $rows AS r CREATE (:PlacedFeature:Ore {id: r.id, name: r.name, countMin: r.countMin, countMax: r.countMax,
                 rarityChance: r.rarityChance, shape: r.shape, minAnchor: r.minAnchor, maxAnchor: r.maxAnchor,
                 plateau: r.plateau, minY: r.minY, maxY: r.maxY, peakY: r.peakY, biomes: r.biomes})""", placed)
    w.run("UNWIND $rows AS r MATCH (p:PlacedFeature {id: r.placed}), (f:Feature {id: r.feature}) CREATE (p)-[:PLACES]->(f)", g["places"])
    w.run("UNWIND $rows AS r MATCH (p:PlacedFeature {id: r.id}), (d:Dimension {id: r.dimension}) CREATE (p)-[:IN_DIMENSION]->(d)",
          [r for r in g["placed"] if r["dimension"]])
    w.run("UNWIND $rows AS r MATCH (b:Biome {id: r.biome}), (p:PlacedFeature {id: r.placed}) "
          "CREATE (b)-[:GENERATES {step: r.step}]->(p)", g["generates"])


def parse(jar: Path) -> tuple[dict, dict, dict]:
    raw, tags = recipes.read_jar(jar)
    normalised = {rid: recipes.normalise(rid, r) for rid, r in raw.items()}
    recipe_graph = recipes.to_graph(normalised, tags, set(tags), [])
    return recipe_graph, gathering.build(jar), world.build(jar)


def remove_store(path: Path) -> None:
    if path.is_dir():
        shutil.rmtree(path)
    elif path.exists():
        path.unlink()


def refuse_if_open_elsewhere(path: Path) -> None:
    """Exit with a clear message when another process has the store open.

    Windows lets a process delete a file another process holds open, so replacing the store would silently leave
    that process (the agent, `relate serve`) on a deleted copy. Opening it first shows the lock."""
    if not path.exists():
        return
    try:
        relate.connect(str(path)).close()
    except relate.OperationalError as e:
        if "storage locked" in str(e):
            sys.exit(f"{path} is open in another process. Relate allows one at a time: stop the agent or `relate serve`, "
                     "then build again.")
        raise


def counts(db) -> dict:
    out = {}
    for row in db.execute("MATCH (n) UNWIND labels(n) AS l RETURN l AS label, count(*) AS n ORDER BY label"):
        out[row["label"]] = row["n"]
    out["relationships"] = list(db.execute("MATCH ()-[r]->() RETURN count(r) AS n"))[0]["n"]
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--jar", type=Path, default=recipes.DEFAULT_JAR)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT, help="Relate store to create (replaced if it exists)")
    ap.add_argument("--dry-run", action="store_true", help="parse and report; write nothing")
    a = ap.parse_args(argv)
    if not a.jar.exists():
        sys.exit(f"Jar not found: {a.jar}\nRun scripts/get-server once to download Paper.")

    t0 = time.time()
    recipe_graph, gather_graph, world_graph = parse(a.jar)
    print(f"parsed {a.jar.name} in {time.time() - t0:.1f}s: {len(recipe_graph['recipes'])} recipes, "
          f"{len(gather_graph['actions'])} gathering actions, {len(world_graph['biomes'])} biomes, {len(world_graph['mobs'])} mobs")
    if a.dry_run:
        return 0

    a.out.parent.mkdir(parents=True, exist_ok=True)
    refuse_if_open_elsewhere(a.out)
    try:
        remove_store(a.out)
    except PermissionError:
        sys.exit(f"{a.out} cannot be replaced (in use?). Stop the agent or `relate serve`, then build again.")
    db = relate.connect(str(a.out))
    try:
        w = Writer(db)
        t1 = time.time()
        create_schema(w)
        write_recipes(w, recipe_graph)
        write_gathering(w, gather_graph)
        write_world(w, world_graph)
        print(f"wrote {w.statements} statements in {time.time() - t1:.1f}s")
        for label, n in counts(db).items():
            print(f"  {label:16s} {n}")
    finally:
        db.close()
    size = a.out.stat().st_size if a.out.is_file() else sum(f.stat().st_size for f in a.out.rglob("*") if f.is_file())
    print(f"store: {a.out} ({size / 1e6:.1f} MB), built in {time.time() - t0:.1f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
