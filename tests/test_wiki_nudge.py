"""The wiki lookup the loop makes itself: a model that gives up on a question the wiki can answer is shown the wiki's passages once;
questions that name a game thing are not steered to the wiki; off-topic questions stay refused."""
import json
from dataclasses import replace

from agent import wiki
from agent.config import Settings
from agent.loop import Agent
from agent.prompt import NUDGE, NUDGE_WIKI
from tests.test_loop import FakeLLM, call, say
from tests.test_wiki_tool import with_wiki  # noqa: F401  (fixture)


def agent(graph, llm, tmp_path):
    return Agent(replace(Settings(), trace=tmp_path / "t.jsonl"), graph, llm)


def test_a_minecraft_question_refused_as_off_topic_gets_the_wiki_lookup_made_for_it(with_wiki, tmp_path):
    llm = FakeLLM(say("You only help with Minecraft."), say("Dig a staircase: straight down risks lava (the Mining tutorial)."))
    r = agent(with_wiki, llm, tmp_path).run("Why shouldn't I dig straight down when mining?")
    assert [s.tool for s in r.steps] == ["search_wiki"] and r.usage["nudged"] and r.usage["wikiLookup"] and "staircase" in r.answer
    assert r.steps[0].args == {"query": "Why shouldn't I dig straight down when mining?"} and "lava" in r.steps[0].result
    # the model sees it as a tool exchange it had asked for: its assistant turn, then the tool result
    msgs = llm.calls[1]["messages"]
    assert msgs[-2]["tool_calls"][0]["function"]["name"] == "search_wiki" and msgs[-1]["role"] == "tool"
    assert json.loads(msgs[-1]["content"])["hits"][0]["section"] == "Safety"


def test_giving_up_after_a_data_tool_found_nothing_also_gets_the_wiki(with_wiki, tmp_path):
    llm = FakeLLM(call("get_recipes", name="nether portal"), say("I could not find how many obsidian blocks are needed."),
                  say("At least ten (the wiki's Nether portals tutorial)."))
    r = agent(with_wiki, llm, tmp_path).run("How many obsidian blocks do I need for a nether portal?")
    assert [s.tool for s in r.steps] == ["get_recipes", "search_wiki"] and "ten" in r.answer and r.usage["model_calls"] == 3


def test_a_data_question_is_not_steered_to_the_wiki(with_wiki, tmp_path):
    # regression found by the full eval: the wiki was pushed on "what do I need to mine obsidian?" and the model then claimed it had nothing
    llm = FakeLLM(say("Obsidian needs a diamond pickaxe."), call("where_to_find", name="obsidian"), say("A diamond pickaxe."))
    r = agent(with_wiki, llm, tmp_path).run("What do I need to mine obsidian?")
    assert [s.tool for s in r.steps] == ["where_to_find"] and r.usage["nudged"] is True and "wikiLookup" not in r.usage
    assert llm.calls[1]["messages"][-1] == {"role": "user", "content": NUDGE + NUDGE_WIKI}      # the general reminder, which names both kinds of tool


def test_a_really_off_topic_question_keeps_its_refusal(with_wiki, tmp_path):
    llm = FakeLLM(say("I only help with Minecraft."))
    r = agent(with_wiki, llm, tmp_path).run("Who won the football world cup in 2018?")
    assert r.answer == "I only help with Minecraft." and r.usage["model_calls"] == 1 and "nudged" not in r.usage


def test_a_good_answer_from_a_data_tool_is_not_second_guessed(with_wiki, tmp_path):
    llm = FakeLLM(call("get_recipes", name="furnace"), say("Eight cobblestone at a crafting table."))
    r = agent(with_wiki, llm, tmp_path).run("How do I make a furnace?")
    assert r.usage["model_calls"] == 2 and "nudged" not in r.usage


def test_a_model_that_already_used_the_wiki_is_not_sent_again(with_wiki, tmp_path):
    llm = FakeLLM(call("search_wiki", query="saturation"), say("I could not find it in the wiki."))
    r = agent(with_wiki, llm, tmp_path).run("What is saturation?")
    assert r.usage["model_calls"] == 2 and "nudged" not in r.usage and len(r.steps) == 1


def test_the_lookup_can_be_turned_off_with_the_reminders(with_wiki, tmp_path):
    r = Agent(replace(Settings(), trace=None, nudge=False), with_wiki, FakeLLM(say("You only help with Minecraft."))).run("Why shouldn't I dig straight down?")
    assert r.answer == "You only help with Minecraft." and r.steps == []


def test_without_a_wiki_the_reminder_is_the_old_one(graph, tmp_path):
    a = agent(graph, FakeLLM(), tmp_path)
    assert a.nudge_text == NUDGE and a.has_wiki is False


def test_with_a_wiki_the_first_reminder_says_which_tool_for_what(with_wiki, tmp_path):
    assert agent(with_wiki, FakeLLM(), tmp_path).nudge_text == NUDGE + NUDGE_WIKI


def test_a_wiki_that_cannot_be_asked_does_not_break_the_answer(with_wiki, tmp_path):
    import httpx

    class Down:
        def embed(self, texts, query=False):
            raise httpx.ConnectError("Ollama is not running")
    wiki.use_embedder(Down())
    r = agent(with_wiki, FakeLLM(say("I only help with Minecraft.")), tmp_path).run("What is the meaning of life?")
    assert r.status == "ok" and r.answer == "I only help with Minecraft."


def test_the_question_is_embedded_once_though_the_wiki_is_asked_twice(with_wiki, tmp_path):
    emb = wiki.embedder()
    before = len(emb.asked)
    agent(with_wiki, FakeLLM(say("You only help with Minecraft."), say("Done.")), tmp_path).run("Why shouldn't I dig straight down when mining?")
    assert len(emb.asked) - before == 1          # the check and the lookup share one embedding
