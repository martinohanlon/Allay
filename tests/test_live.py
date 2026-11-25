"""Live state: the snapshot is checked, written to the graph, read back, and used to make the route player-aware."""
import json
from dataclasses import replace

import pytest

from agent import live
from agent.config import Settings
from agent.loop import Agent
from agent.recipes import tool_what_do_i_need
from tests.test_loop import FakeLLM, call, say

ALEX = "11111111-1111-1111-1111-111111111111"
BLAKE = "22222222-2222-2222-2222-222222222222"


def snap(uuid=ALEX, inventory=None, **extra):
    return live.parse_snapshot({"uuid": uuid, "name": "Alex", "inventory": inventory or [], **extra})


@pytest.fixture(autouse=True)
def clean(graph):
    for u in (ALEX, BLAKE):
        live.forget(graph, u)
    yield
    for u in (ALEX, BLAKE):
        live.forget(graph, u)


# ----------------------------------------------------------------------------- the snapshot

def test_a_good_snapshot_is_parsed_and_stacks_are_merged():
    s = snap(inventory=[{"id": "minecraft:cobblestone", "count": 64}, {"id": "minecraft:cobblestone", "count": 20}],
             biome="minecraft:plains", x=1.5, y=64, z=-3, health=18, food=17.0)
    assert s.inventory == {"minecraft:cobblestone": 84} and s.uuid == ALEX and s.food == 17


@pytest.mark.parametrize("bad", [
    None, [], {"uuid": "nope"}, {"uuid": ALEX, "inventory": "x"},
    {"uuid": ALEX, "inventory": [{"id": "minecraft:stick", "count": 0}]},
    {"uuid": ALEX, "inventory": [{"id": "minecraft:stick", "count": True}]},
    {"uuid": ALEX, "inventory": [{"count": 3}]},
    {"uuid": ALEX, "inventory": [{"id": "minecraft:stick", "count": 1}] * 201},
])
def test_a_bad_snapshot_is_refused(bad):
    with pytest.raises(ValueError):
        live.parse_snapshot(bad)


def test_out_of_range_numbers_are_dropped_not_stored():
    s = snap(x=1e12, y=9999, health=-5)
    assert (s.x, s.y, s.health) == (None, None, None)


# ----------------------------------------------------------------------------- the graph

def test_save_then_view(graph):
    out = live.save(graph, snap(inventory=[{"id": "minecraft:iron_ingot", "count": 3}, {"id": "minecraft:not_a_thing", "count": 1}],
                                biome="minecraft:plains", dimension="minecraft:overworld", x=10.2, y=64, z=-5.7, health=20, food=18,
                                holding="minecraft:stick"))
    assert out == {"items": 1, "unknown": ["minecraft:not_a_thing"]}
    v = live.view(graph, ALEX)
    assert v["inventory"] == [{"item": "Iron Ingot", "count": 3}]
    assert (v["biome"], v["dimension"], v["holding"]) == ("Plains", "Overworld", "Stick")
    assert v["position"] == {"x": 10, "y": 64, "z": -6} and v["health"] == 20 and v["secondsAgo"] < 60


def test_a_new_snapshot_replaces_the_old_one(graph):
    live.save(graph, snap(inventory=[{"id": "minecraft:iron_ingot", "count": 3}], biome="minecraft:plains"))
    live.save(graph, snap(inventory=[{"id": "minecraft:stick", "count": 2}], biome="minecraft:desert"))
    v = live.view(graph, ALEX)
    assert v["inventory"] == [{"item": "Stick", "count": 2}] and v["biome"] == "Desert"
    assert graph.read("MATCH (p:Player {uuid: $u}) RETURN count(p) AS n", u=ALEX)[0]["n"] == 1


def test_players_do_not_see_each_other(graph):
    live.save(graph, snap(ALEX, inventory=[{"id": "minecraft:diamond", "count": 5}]))
    live.save(graph, snap(BLAKE, inventory=[{"id": "minecraft:stick", "count": 1}]))
    assert live.inventory(graph, ALEX) == {"minecraft:diamond": 5}
    assert live.inventory(graph, BLAKE) == {"minecraft:stick": 1}


def test_an_empty_inventory_is_said_so(graph):
    live.save(graph, snap())
    assert live.view(graph, ALEX)["inventory"] == []


# ----------------------------------------------------------------------------- the tool

def test_my_state_needs_a_player_and_a_snapshot(graph):
    assert live.tool_my_state(graph, {})["type"] == "unavailable"
    assert live.tool_my_state(graph, {"_player": ALEX})["type"] == "unavailable"
    live.save(graph, snap(inventory=[{"id": "minecraft:stick", "count": 4}]))
    assert live.tool_my_state(graph, {"_player": ALEX})["inventory"] == [{"item": "Stick", "count": 4}]


def test_the_model_cannot_read_another_players_state(graph):
    live.save(graph, snap(ALEX, inventory=[{"id": "minecraft:stick", "count": 4}]))
    live.save(graph, snap(BLAKE, inventory=[{"id": "minecraft:diamond", "count": 9}]))
    # the model asks for Blake's state through a private argument; the loop drops it and uses the asking player
    llm = FakeLLM(call("my_state", _player=BLAKE), say("You have sticks."))
    agent = Agent(replace(Settings(), trace=None), graph, llm)
    r = agent.run("What do I have?", player=ALEX)
    seen = json.loads(llm.calls[1]["messages"][-1]["content"])
    assert seen["inventory"] == [{"item": "Stick", "count": 4}]
    assert "_player" not in r.steps[0].args          # and the trace does not carry the uuid


# ----------------------------------------------------------------------------- the player-aware route

def gather_names(result):
    return {g.get("item") or g.get("anyOf"): g["total"] for g in result["gather"]}


def test_route_without_a_player_is_unchanged(graph):
    r = tool_what_do_i_need(graph, {"name": "iron pickaxe"})
    assert "forYou" not in r and gather_names(r)["Raw Iron"] == 3


def test_what_the_player_holds_is_subtracted(graph):
    live.save(graph, snap(inventory=[{"id": "minecraft:iron_ingot", "count": 3}, {"id": "minecraft:stick", "count": 2}]))
    r = tool_what_do_i_need(graph, {"name": "iron pickaxe", "_player": ALEX})
    assert r["forYou"] is True
    assert {"item": "Iron Ingot", "count": 3} in r["fromYourInventory"] and {"item": "Stick", "count": 2} in r["fromYourInventory"]
    assert "Raw Iron" not in gather_names(r)                       # ingots in hand: no mining, no smelting
    assert [s["do"].split(":")[0] for s in r["steps"]] == ["Craft"]
    assert "Iron Pickaxe" in r["steps"][0]["do"]


def test_a_partial_inventory_leaves_the_rest_to_gather(graph):
    live.save(graph, snap(inventory=[{"id": "minecraft:iron_ingot", "count": 1}]))
    r = tool_what_do_i_need(graph, {"name": "iron pickaxe", "_player": ALEX})
    assert gather_names(r)["Raw Iron"] == 2                        # 3 ingots needed, 1 held


def test_a_category_ingredient_is_taken_from_any_member(graph):
    live.save(graph, snap(inventory=[{"id": "minecraft:oak_planks", "count": 8}]))
    r = tool_what_do_i_need(graph, {"name": "chest", "_player": ALEX})   # a chest is 8 planks of any kind
    assert any(u["item"] == "Oak Planks" and u["count"] == 8 for u in r["fromYourInventory"])
    assert not r["gather"]


def test_holding_the_item_asked_about_is_not_subtracted(graph):
    live.save(graph, snap(inventory=[{"id": "minecraft:iron_pickaxe", "count": 1}]))
    r = tool_what_do_i_need(graph, {"name": "iron pickaxe", "_player": ALEX})
    assert gather_names(r)["Raw Iron"] == 3                        # they asked how to make one: show the route
