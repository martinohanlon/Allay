"""The built graph against facts about the game that must hold for this server version.

Builds the store once from the real Paper jar into a temp folder (about a second). Skipped if the jar is missing.
Facts are checked in the graph, not by the parsers, so the Relate writer is tested too.
"""
import pytest
import relate

from graph import build, recipes

pytestmark = pytest.mark.skipif(not recipes.DEFAULT_JAR.exists(), reason="Paper jar not downloaded")


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    path = tmp_path_factory.mktemp("store") / "world.rl"
    assert build.main(["--out", str(path)]) == 0
    conn = relate.connect(str(path))
    yield conn
    conn.close()


def test_build_refuses_to_replace_a_store_another_process_has_open(tmp_path):
    # Relate allows one opener at a time; the builder must not delete a store out from under it (Windows would let it)
    path = tmp_path / "held.rl"
    holder = relate.connect(str(path))
    try:
        with pytest.raises(SystemExit) as exc:
            build.main(["--out", str(path)])
        assert "open in another process" in str(exc.value)
        assert path.exists()
    finally:
        holder.close()


def q(db, query, **params):
    return list(db.execute(query, params))


def test_counts_match_the_jar(db):
    assert q(db, "MATCH (r:Recipe) RETURN count(r) AS n")[0]["n"] == 1585
    assert q(db, "MATCH (a:Mine) RETURN count(a) AS n")[0]["n"] == 1099
    assert q(db, "MATCH (a:Kill) RETURN count(a) AS n")[0]["n"] == 63
    assert q(db, "MATCH (b:Biome) RETURN count(b) AS n")[0]["n"] == 66
    assert q(db, "MATCH (m:Mob) RETURN count(m) AS n")[0]["n"] == 90


def test_furnace_is_eight_cobblestone_at_a_crafting_table(db):
    # the ingredient is a CLASS ("Stone Crafting Materials", 8) that includes Cobblestone: tools must expand classes
    rows = q(db, """MATCH (r:Recipe)-[:CREATES]->(:Item {id:'minecraft:furnace'})
                    MATCH (r)-[q:REQUIRES]->(i:Item) MATCH (r)-[:USES_STATION]->(s:Station)
                    RETURN i.id AS id, q.count AS n, s.name AS station""")
    assert [(r["id"], r["n"], r["station"]) for r in rows] == [("#minecraft:stone_crafting_materials", 8, "Crafting Table")]
    members = q(db, "MATCH (:ItemClass {id:'#minecraft:stone_crafting_materials'})-[:INCLUDES]->(i:Item) RETURN collect(i.id) AS ids")
    assert "minecraft:cobblestone" in members[0]["ids"]


def test_a_torch_needs_no_table(db):
    rows = q(db, """MATCH (r:Recipe)-[:CREATES]->(:Item {id:'minecraft:torch'})
                    MATCH (r)-[u:USES_STATION]->(:Station) RETURN u.optional AS optional""")
    assert rows and all(r["optional"] for r in rows)


def test_iron_ore_peaks_high_and_diamond_is_at_the_bottom(db):
    iron = q(db, """MATCH (p:PlacedFeature:Ore)-[:PLACES]->(:Feature)-[:CREATES]->(:Block {id:'minecraft:iron_ore'})
                    RETURN max(p.peakY) AS peak""")[0]["peak"]
    assert iron == 232
    diamond = q(db, """MATCH (p:PlacedFeature:Ore)-[:PLACES]->(:Feature)-[:CREATES]->(:Block {id:'minecraft:diamond_ore'})
                       RETURN min(p.minY) AS low""")[0]["low"]
    assert diamond == -64


def test_ancient_debris_only_in_the_nether(db):
    dims = q(db, """MATCH (p:PlacedFeature:Ore)-[:PLACES]->(:Feature)-[:CREATES]->(:Block {id:'minecraft:ancient_debris'})
                    OPTIONAL MATCH (p)-[:IN_DIMENSION]->(d:Dimension) RETURN DISTINCT d.name AS dim""")
    assert {r["dim"] for r in dims} == {"The Nether"}


def test_diamond_ore_needs_an_iron_pickaxe(db):
    rows = q(db, """MATCH (a:Mine)-[:TARGETS]->(:Block {id:'minecraft:diamond_ore'})
                    MATCH (a)-[t:NEEDS_TOOL]->(i:Item) RETURN i.name AS tool, t.orBetter AS better""")
    assert [(r["tool"], r["better"]) for r in rows] == [("Iron Pickaxe", True)]


def test_creepers_drop_gunpowder_and_spawn_in_the_overworld(db):
    gunpowder = q(db, """MATCH (a:Kill)-[:TARGETS]->(:Mob {id:'minecraft:creeper'})
                         MATCH (a)-[:CREATES]->(i:Item) RETURN collect(i.name) AS items""")[0]["items"]
    assert "Gunpowder" in gunpowder
    biomes = q(db, "MATCH (b:Biome)-[:SPAWNS]->(:Mob {id:'minecraft:creeper'}) RETURN count(b) AS n")[0]["n"]
    assert biomes > 20


def test_name_search_finds_with_prefix_and_typo_marks(db):
    for query in ("pickax*", "pickaxe~", "iron pickaxe"):
        rows = q(db, """MATCH (n) SEARCH n IN (FULLTEXT INDEX names FOR $q LIMIT 10) SCORE AS s
                        RETURN n.name AS name""", q=query)
        assert any("Pickaxe" in r["name"] for r in rows), query


def test_only_trims_and_repair_create_nothing(db):
    # an armor trim changes armor, it makes no item; the repair recipe is a special type with no result
    rows = q(db, "MATCH (r:Recipe) WHERE NOT (r)-[:CREATES]->() RETURN r.id AS id, r.type AS type")
    assert len(rows) == 19
    assert {r["type"] for r in rows} == {"smithing_trim", "crafting_special_repairitem"}
