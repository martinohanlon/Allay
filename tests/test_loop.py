"""The agent loop with a scripted model: no Ollama, no tokens. The real graph runs the tools."""
import json
from dataclasses import replace

import httpx

from agent.config import Settings
from agent.loop import ERROR_ANSWER, FALLBACK, Agent


class FakeLLM:
    """Replies from a script, one per call; records what it was sent."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.calls = []

    def chat(self, messages, tools=None):
        self.calls.append({"messages": json.loads(json.dumps(messages)), "tools": tools})
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return {"prompt_tokens": 100, "eval_tokens": 10, "prompt_ms": 5, "eval_ms": 7, **reply}


def say(text):
    return {"message": {"role": "assistant", "content": text}}


def call(_tool, **args):
    return {"message": {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": _tool, "arguments": args}}]}}


def agent(graph, llm, tmp_path, **settings):
    base = replace(Settings(), trace=tmp_path / "traces.jsonl", **settings)
    return Agent(base, graph, llm)


def test_tool_call_then_answer(graph, tmp_path):
    llm = FakeLLM(call("get_recipes", name="furnace"), say("Eight cobblestone at a crafting table."))
    r = agent(graph, llm, tmp_path).run("how do I make a furnace?", "r1")
    assert r.status == "ok" and r.answer == "Eight cobblestone at a crafting table."
    assert [s.tool for s in r.steps] == ["get_recipes"] and r.steps[0].error is None
    assert r.usage["model_calls"] == 2 and r.usage["prompt_tokens"] == 200
    tool_message = llm.calls[1]["messages"][-1]
    assert tool_message["role"] == "tool" and tool_message["tool_name"] == "get_recipes"
    assert "Stone Crafting Materials" in tool_message["content"]
    assert "_via" not in json.dumps(llm.calls[1]["messages"])      # private keys are stripped before the model sees a result


def test_question_with_no_tool_call(graph, tmp_path):
    r = agent(graph, FakeLLM(say("I only help with Minecraft.")), tmp_path).run("what is the capital of France?")
    assert r.status == "ok" and r.steps == []


def test_the_last_turn_is_not_allowed_to_use_tools(graph, tmp_path):
    llm = FakeLLM(call("find", query="a"), call("find", query="b"), say("Done."))
    agent(graph, llm, tmp_path, max_turns=3).run("q")
    assert [bool(c["tools"]) for c in llm.calls] == [True, True, False]


def test_a_model_that_keeps_calling_tools_ends_with_a_turn_limit(graph, tmp_path):
    llm = FakeLLM(call("find", query="a"), call("find", query="b"))
    r = agent(graph, llm, tmp_path, max_turns=2).run("q")
    assert r.status == "turn_limit" and r.answer == FALLBACK


def test_an_unknown_tool_is_reported_to_the_model_not_raised(graph, tmp_path):
    llm = FakeLLM(call("teleport", name="spawn"), say("I cannot do that."))
    r = agent(graph, llm, tmp_path).run("q")
    assert r.status == "ok" and r.steps[0].error and "unknown tool" in r.steps[0].error
    assert json.loads(llm.calls[1]["messages"][-1]["content"])["type"] == "bad_argument"


def test_arguments_sent_as_a_json_string_are_understood(graph, tmp_path):
    llm = FakeLLM({"message": {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": "find", "arguments": '{"query": "zombie"}'}}]}},
                  say("ok"))
    r = agent(graph, llm, tmp_path).run("q")
    assert r.steps[0].args == {"query": "zombie"} and r.steps[0].error is None


def test_a_tool_result_too_big_for_its_budget_is_cut_by_whole_entries(graph, tmp_path):
    llm = FakeLLM(call("find", query="a"), say("ok"))
    agent(graph, llm, tmp_path).run("q")
    assert len(llm.calls[1]["messages"][-1]["content"]) <= 2500


def test_a_model_failure_gives_a_friendly_answer_and_is_traced(graph, tmp_path):
    r = agent(graph, FakeLLM(httpx.ConnectError("refused")), tmp_path).run("q", "r2")
    assert r.status == "error" and r.answer == ERROR_ANSWER and "ConnectError" in r.error
    line = json.loads((tmp_path / "traces.jsonl").read_text().splitlines()[-1])
    assert line["requestId"] == "r2" and line["status"] == "error"


def test_the_trace_records_steps_and_usage(graph, tmp_path):
    agent(graph, FakeLLM(call("where_to_find", name="diamond"), say("y -64 to 16")), tmp_path).run("where are diamonds?", "r3")
    line = json.loads((tmp_path / "traces.jsonl").read_text().splitlines()[-1])
    assert line["question"] == "where are diamonds?" and line["steps"][0]["tool"] == "where_to_find"
    assert line["usage"]["model_calls"] == 2 and line["model"] == Settings().model


def test_markdown_is_stripped_and_long_answers_are_capped(graph, tmp_path):
    r = agent(graph, FakeLLM(say("**Bold** and `code`\n# Title\n* item")), tmp_path).run("q")
    assert r.answer == "Bold and code\nTitle\n- item"
    long = agent(graph, FakeLLM(say("x" * 2000)), tmp_path).run("q")
    assert len(long.answer) <= 703 and long.answer.endswith("...")


def test_an_empty_answer_falls_back(graph, tmp_path):
    assert agent(graph, FakeLLM(say("   ")), tmp_path).run("q").answer == FALLBACK


def test_settings_from_the_environment(monkeypatch, tmp_path):
    monkeypatch.setenv("ALLAY_MODEL", "qwen3:8b")
    monkeypatch.setenv("ALLAY_MAX_TURNS", "2")
    monkeypatch.setenv("ALLAY_TRACE", "off")
    monkeypatch.setenv("ALLAY_STORE", str(tmp_path / "x.rl"))
    s = Settings.from_env()
    assert (s.model, s.max_turns, s.trace, s.store.name) == ("qwen3:8b", 2, None, "x.rl")
