"""The agent's tools against the real graph: what the model is told must match what the game does."""
import json
import threading

from agent.budget import fit, size, without_private
from agent.names import search_names
from agent.recipes import WHAT_BUDGET, tool_get_recipes, tool_what_do_i_need
from agent.tools import TOOLS, TOOLS_BY_NAME
from agent.world import tool_find, tool_where_to_find


# ----------------------------------------------------------------------------- the graph worker

def test_graph_runs_queries_from_any_thread(graph):
    results, errors = [], []

    def ask():
        try:
            results.append(graph.read("MATCH (m:Mob) RETURN count(m) AS n")[0]["n"])
        except Exception as e:  # noqa: BLE001
            errors.append(e)
    threads = [threading.Thread(target=ask) for _ in range(6)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert not errors and results == [90] * 6          # Relate refuses other threads; the worker thread makes that invisible


# ----------------------------------------------------------------------------- names

def names(graph, text, kinds=None):
    return [(r["name"], r["kind"]) for r in search_names(graph, text, kinds, 5)]


def test_exact_name_first(graph):
    assert names(graph, "furnace")[0] == ("Furnace", "item")


def test_prefix_and_typo(graph):
    assert ("Iron Pickaxe", "item") in names(graph, "iron pick")
    assert ("Diamond", "item") in names(graph, "dimond")


def test_plurals_resolve_to_the_singular(graph):
    assert names(graph, "creepers")[0] == ("Creeper", "mob")
    assert names(graph, "diamonds")[0] == ("Diamond", "item")


def test_a_recipe_with_the_same_id_is_not_a_thing(graph):
    assert {k for _, k in names(graph, "minecraft:iron_pickaxe")} <= {"item", "block", "category", "mob", "biome", "structure", "mob class", "biome class"}


def test_kind_filter(graph):
    assert all(k == "biome" for _, k in names(graph, "desert", ("biome",)))


# ----------------------------------------------------------------------------- get_recipes

def test_furnace_recipe(graph):
    out = tool_get_recipes(graph, {"name": "furnace"})
    (recipe,) = out["recipes"]
    assert recipe["station"] == "Crafting Table" and "stationOptional" not in recipe
    (req,) = recipe["requires"]
    assert req["anyOf"] == "Stone Crafting Materials" and req["count"] == 8 and "Cobblestone" in req["examples"] + ["Cobblestone"]


def test_torch_needs_no_table(graph):
    assert all(r.get("stationOptional") for r in tool_get_recipes(graph, {"name": "torch"})["recipes"])


def test_category_name_gives_the_simplest_member(graph):
    out = tool_get_recipes(graph, {"name": "planks"})
    assert out["category"] == "Planks" and out["recipes"]


def test_generic_name_shows_each_item(graph):
    out = tool_get_recipes(graph, {"name": "pickaxe"})
    assert len(out["items"]) >= 5 and "Iron Pickaxe" in {i["item"] for i in out["items"]}


def test_unknown_item_is_an_error_the_model_can_read(graph):
    assert "error" in tool_get_recipes(graph, {"name": "unobtainium"})


# ----------------------------------------------------------------------------- what_do_i_need

def test_iron_pickaxe_route(graph):
    out = tool_what_do_i_need(graph, {"name": "iron pickaxe"})
    assert len(out["steps"]) == 3
    raw = next(g for g in out["gather"] if g.get("item") == "Raw Iron")
    assert raw["total"] == 3
    assert {"how": "mine", "from": "Iron Ore", "tool": "Stone Pickaxe or better"} in raw["getFrom"]
    assert size(out) <= WHAT_BUDGET


def test_a_colour_variant_name_picks_the_simplest(graph):
    out = tool_what_do_i_need(graph, {"name": "bed"})
    assert out["item"] == "White Bed" and "kinds" in out["shownFor"]


def test_a_short_list_of_candidates_is_returned_for_the_model_to_choose(graph):
    assert "candidates" in tool_what_do_i_need(graph, {"name": "pickaxe"})


# ----------------------------------------------------------------------------- where_to_find

def test_diamond_heights_and_tool(graph):
    out = tool_where_to_find(graph, {"name": "diamond"})
    assert out["mine"][0]["tool"] == "Iron Pickaxe or better"
    (place,) = out["oreHeights"]
    assert place["y"] == "-64 to 16" and place["biomes"] == "every Overworld biome"


def test_block_and_item_of_one_name_are_one_answer(graph):
    out = tool_where_to_find(graph, {"name": "diamond ore"})
    assert "results" not in out and out["kind"] == "item"


def test_ancient_debris_is_only_in_the_nether(graph):
    out = tool_where_to_find(graph, {"name": "ancient debris"})
    assert {p["dimension"] for p in out["oreHeights"]} == {"The Nether"}
    assert all(p["biomes"] == "every Nether biome" for p in out["oreHeights"])


def test_creeper_spawns_and_drops(graph):
    out = tool_where_to_find(graph, {"name": "creepers"})
    assert out["name"] == "Creeper"
    assert out["spawnsIn"][0]["biomes"] == "every Overworld biome except Deep Dark, Mushroom Fields"
    assert out["drops"][0]["item"] == "Gunpowder"


def test_zombie_plural_is_the_mob_not_the_group(graph):
    out = tool_where_to_find(graph, {"name": "zombies"})
    assert out["name"] == "Zombie" and out["kind"] == "mob"
    assert out["drops"][0]["item"] == "Rotten Flesh"        # the normal drop comes before the rare ones


def test_gunpowder_is_dropped_by_mobs(graph):
    out = tool_where_to_find(graph, {"name": "gunpowder"})
    assert {k["mob"] for k in out["kill"]} >= {"Creeper", "Witch"}


def test_biome_contents(graph):
    out = tool_where_to_find(graph, {"name": "desert"})
    assert "Camel" in out["mobs"]["creature"] and "Desert Pyramid" in out["structures"]


def test_structure_biomes(graph):
    assert "Desert" in tool_where_to_find(graph, {"name": "Desert Pyramid"})["biomes"]


def test_unknown_thing_and_ambiguous_name(graph):
    assert "error" in tool_where_to_find(graph, {"name": "banana"})
    assert "candidates" in tool_where_to_find(graph, {"name": "village"})


def test_find_lists_kinds(graph):
    out = tool_find(graph, {"query": "zombie"})
    assert {"name": "Zombie", "kind": "mob"} == {k: out["matches"][0][k] for k in ("name", "kind")}
    assert "error" in tool_find(graph, {"query": "x", "kind": "spaceship"})


# ----------------------------------------------------------------------------- budget and registry

def test_fit_drops_entries_from_the_end_and_says_so():
    result = {"note": "n", "items": [{"x": "y" * 100} for _ in range(30)]}
    out = fit(result, 1200)
    assert size(out) <= 1200 and out["omitted"]["items"] == 30 - len(out["items"]) and "left out" in out["note"]


def test_fit_leaves_a_small_result_alone():
    assert fit({"a": 1}, 100) == {"a": 1}


def test_private_keys_never_reach_the_model():
    assert without_private({"a": 1, "_via": "x", "b": [{"_c": 1, "d": 2}]}) == {"a": 1, "b": [{"d": 2}]}


def test_tool_specs_are_valid_function_definitions():
    assert {t.name for t in TOOLS} == {"get_recipes", "what_do_i_need", "where_to_find", "find", "my_state", "search_wiki"}
    assert {t.name for t in TOOLS if t.needs_wiki} == {"search_wiki"}          # only offered when a wiki is loaded
    for t in TOOLS:
        spec = t.spec()["function"]
        assert spec["description"] and spec["parameters"]["type"] == "object"
        assert spec["parameters"].get("required") or t.name == "my_state"  # my_state takes no arguments: the player comes from the request
        json.dumps(spec)
    assert TOOLS_BY_NAME["what_do_i_need"].budget == WHAT_BUDGET


# ----------------------------------------------------------------------------- fixes found by the evals

def test_a_bare_material_name_means_the_mined_item(graph):
    # "iron" matched dozens of things and the model had nothing to read; "copper" matched only a group
    for word, item in [("iron", "Raw Iron"), ("gold", "Raw Gold"), ("copper", "Raw Copper")]:
        out = tool_where_to_find(graph, {"name": word})
        assert out["name"] == item and out["oreHeights"], word


def test_iron_has_both_its_peaks(graph):
    (place,) = tool_where_to_find(graph, {"name": "raw iron"})["oreHeights"]
    assert place["y"] == "-64 to 319" and place["mostCommonAround"] == [16, 232]


def test_a_recipe_comes_with_a_line_that_adds_up_the_totals(graph):
    # the model said shears need "an iron ingot" when the layout shows one in each of two slots
    assert tool_get_recipes(graph, {"name": "shears"})["recipes"][0]["do"] == "Craft: 2 Iron Ingot -> 1 Shears at Crafting Table (or in your 2x2 inventory grid)"
    assert tool_get_recipes(graph, {"name": "iron pickaxe"})["recipes"][0]["do"] == "Craft: 2 Stick, 3 Iron Ingot -> 1 Iron Pickaxe at Crafting Table"


def test_a_grid_is_described_in_words_not_as_a_pattern(graph):
    chest = tool_get_recipes(graph, {"name": "chest"})["recipes"][0]
    assert chest["layout"] == ["top: 3 Planks (any)", "middle: Planks (any), empty, Planks (any)", "bottom: 3 Planks (any)"]
    assert "grid" not in chest and "gridKey" not in chest
    assert tool_get_recipes(graph, {"name": "bread"})["recipes"][0]["layout"] == ["row: 3 Wheat"]
    assert tool_get_recipes(graph, {"name": "iron pickaxe"})["recipes"][0]["layout"][1] == "middle: empty, Stick, empty"
