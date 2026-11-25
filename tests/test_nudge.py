"""The reminder to use a tool: a game question answered from memory gets one nudge; nothing else does."""
import json
from dataclasses import replace

from agent.config import Settings
from agent.loop import Agent
from agent.names import GameWords
from agent.prompt import NUDGE, NUDGE_AFTER_FIND
from tests.test_loop import FakeLLM, call, say


def agent(graph, llm, tmp_path, **settings):
    return Agent(replace(Settings(), trace=tmp_path / "t.jsonl", **settings), graph, llm)


def test_game_words(graph):
    w = GameWords(graph)
    assert w.mentions("What do spiders drop?")            # a plural
    assert w.mentions("How do I make a furnce?")           # a misspelling
    assert w.mentions("where do i find dimonds")
    assert not w.mentions("What is in my inventory?")
    assert not w.mentions("Teleport me to my base.")        # "base" is ordinary English, though a block category has it
    assert not w.mentions("Who won the football world cup in 2018?")
    assert w.mentions("What is saturation in Minecraft?")   # a question that says Minecraft is about the game, whatever else it says
    assert not w.mentions("What is saturation in Minecraft?", data_only=True)     # but it names no item, mob, block or biome
    assert w.mentions("What do I need to mine obsidian?", data_only=True)


def test_a_game_question_answered_without_a_tool_is_nudged_once(graph, tmp_path):
    llm = FakeLLM(say("Spiders drop eyes."), call("where_to_find", name="spider"), say("String."))
    r = agent(graph, llm, tmp_path).run("What do spiders drop?")
    assert [s.tool for s in r.steps] == ["where_to_find"] and r.answer == "String." and r.usage["nudged"] is True
    assert llm.calls[1]["messages"][-1] == {"role": "user", "content": NUDGE}
    assert llm.calls[1]["tools"], "the nudged call can still use tools"


def test_a_model_that_ignores_the_nudge_is_not_nudged_again(graph, tmp_path):
    llm = FakeLLM(say("Eyes."), say("Still eyes."))
    r = agent(graph, llm, tmp_path).run("What do spiders drop?")
    assert r.answer == "Still eyes." and r.usage["model_calls"] == 2


def test_stopping_after_find_is_nudged_because_find_only_gives_a_name(graph, tmp_path):
    # the eval's one miss: find said "Furnace", then the model made up the recipe instead of calling get_recipes
    llm = FakeLLM(call("find", query="furnce"), say("3x3x3 blocks of wood."), call("get_recipes", name="furnace"), say("8 cobblestone."))
    r = agent(graph, llm, tmp_path).run("how do i make a furnce")
    assert [s.tool for s in r.steps] == ["find", "get_recipes"] and r.answer == "8 cobblestone." and r.usage["nudged"] is True
    assert llm.calls[2]["messages"][-1] == {"role": "user", "content": NUDGE_AFTER_FIND}      # a nudge after find says which tools to call
    assert "next" in json.loads(llm.calls[1]["messages"][-1]["content"])                        # and find's own result says so too


def test_no_nudge_after_a_real_tool_was_used_or_for_a_non_game_question(graph, tmp_path):
    used = FakeLLM(call("where_to_find", name="spider"), say("Found."))
    assert "nudged" not in agent(graph, used, tmp_path).run("What do spiders drop?").usage
    other = FakeLLM(say("I only help with Minecraft."))
    assert agent(graph, other, tmp_path).run("Who won the football world cup in 2018?").usage["model_calls"] == 1


def test_the_nudge_can_be_turned_off(graph, tmp_path):
    r = agent(graph, FakeLLM(say("Eyes.")), tmp_path, nudge=False).run("What do spiders drop?")
    assert r.usage["model_calls"] == 1
