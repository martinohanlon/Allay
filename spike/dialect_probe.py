"""Spike: which of MineCorp's Cypher patterns work on Relate? Run against a built store (default data/dev.rl)."""
import sys

import relate

path = sys.argv[1] if len(sys.argv) > 1 else "data/dev.rl"
db = relate.connect(path)

CASES = {
    "var-length *": "MATCH (c:ItemClass {id:'#minecraft:planks'})-[:INCLUDES*]->(m:Item) WHERE NOT m:ItemClass RETURN count(m) AS n",
    "var-length *0..": "MATCH (x:Item {id:'minecraft:oak_planks'})<-[:INCLUDES*0..]-(t:Item) RETURN count(t) AS n",
    "EXISTS { }": "MATCH (t:Item {id:'minecraft:iron_ingot'}) WHERE EXISTS { (t)<-[:CREATES]-(:Recipe) } RETURN t.name AS n",
    "label test in RETURN": "MATCH (t:Item {id:'#minecraft:planks'}) RETURN t:ItemClass AS isCat, t.size AS size",
    "map collect + slice": "MATCH (c:ItemClass {id:'#minecraft:planks'})-[:INCLUDES]->(m:Item) WITH c, m ORDER BY m.name "
                           "WITH c, collect(DISTINCT {id: m.id, name: m.name}) AS ms RETURN ms[0..3] AS first",
    "list comprehension": "MATCH (n:Biome) WITH n, size([w IN ['des','arid'] WHERE toLower(n.name) CONTAINS w]) AS hits "
                          "WHERE hits > 0 RETURN n.name AS n, hits LIMIT 3",
    "rel property filter": "MATCH (a:Action)-[:TARGETS]->(b:Block {id:'minecraft:diamond_ore'}) RETURN a.id AS id",
    "labels() and char_length": "MATCH (n:Item {id:'minecraft:furnace'}) RETURN labels(n) AS l, char_length(n.name) AS len",
    "CASE": "MATCH (h:Action {id:'mine:minecraft:stone'}) RETURN CASE WHEN h:Mine THEN 'mine' ELSE 'other' END AS how",
    "toLower/STARTS WITH/ORDER BY multi": "MATCH (n:Item) WHERE toLower(n.name) STARTS WITH 'iron p' RETURN n.name AS n ORDER BY char_length(n.name), n.name LIMIT 3",
    "OPTIONAL MATCH + coalesce": "MATCH (r:Recipe {id:'minecraft:torch'}) OPTIONAL MATCH (r)-[u:USES_STATION]->(s:Station) RETURN s.name AS s, coalesce(u.optional,false) AS o",
    "fulltext SEARCH": "MATCH (n) SEARCH n IN (FULLTEXT INDEX names FOR 'pickax* OR pickaxe~' LIMIT 5) SCORE AS s RETURN n.name AS n, s",
    "fulltext SEARCH + id lookup": "MATCH (node) WHERE node.id IN ['iron_pickaxe','minecraft:iron_pickaxe'] RETURN node.name AS n",
    "min/max/avg": "MATCH (p:PlacedFeature:Ore) RETURN min(p.minY) AS lo, max(p.maxY) AS hi",
    "UNION": "MATCH (i:Item {id:'minecraft:furnace'}) RETURN i.name AS n UNION MATCH (b:Block {id:'minecraft:stone'}) RETURN b.name AS n",
    "CALL () { } subquery": "CALL () { MATCH (b:Biome) RETURN b.name AS n LIMIT 1 } RETURN n",
    "record as dict": "MATCH (i:Item {id:'minecraft:furnace'}) RETURN i.id AS id, i.name AS name",
}
for name, q in CASES.items():
    try:
        rows = list(db.execute(q))
        print(f"OK    {name}: {[dict(r) for r in rows][:2]}")
    except Exception as e:  # noqa: BLE001
        print(f"FAIL  {name}: {type(e).__name__}: {str(e)[:110]}")
db.close()
