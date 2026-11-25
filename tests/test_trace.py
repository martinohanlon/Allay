"""The decision trace: what is written, what is left out, and how it is shown."""
import json
from dataclasses import replace

from agent import live
from agent.config import Settings
from agent.loop import Agent
from agent.traceview import format_entry, read_entries, select, summary_line
from tests.test_loop import FakeLLM, call, say

ALEX = "55555555-5555-5555-5555-555555555555"


def run(graph, tmp_path, llm, player=None, **settings):
    trace = tmp_path / "t.jsonl"
    Agent(replace(Settings(), trace=trace, **settings), graph, llm).run("what do i have?", "req1", player=player)
    return read_entries(trace)[0]


def test_the_trace_records_the_text_the_model_was_given(graph, tmp_path):
    e = run(graph, tmp_path, FakeLLM(call("where_to_find", name="spider"), say("String.")))
    step = e["steps"][0]
    assert step["result"] and "String" in step["result"] and len(step["result"]) == step["result_chars"]


def test_results_can_be_left_out(graph, tmp_path):
    e = run(graph, tmp_path, FakeLLM(call("where_to_find", name="spider"), say("String.")), trace_results=False)
    assert e["steps"][0]["result"] is None and e["steps"][0]["result_chars"] > 0


def test_the_trace_names_the_player_and_what_the_agent_knew(graph, tmp_path):
    live.save(graph, live.parse_snapshot({"uuid": ALEX, "name": "Alex", "biome": "minecraft:plains", "x": 1, "y": 64, "z": 2,
                                          "inventory": [{"id": "minecraft:stick", "count": 4}]}))
    try:
        e = run(graph, tmp_path, FakeLLM(call("my_state"), say("Sticks.")), player=ALEX)
    finally:
        live.forget(graph, ALEX)
    assert e["player"] == ALEX
    assert e["state"]["inventory"] == {"Stick": 4} and e["state"]["biome"] == "Plains" and e["state"]["player"] == "Alex"
    assert "_player" not in e["steps"][0]["args"]


def test_a_question_without_a_player_says_so(graph, tmp_path):
    e = run(graph, tmp_path, FakeLLM(say("Sorry.")))
    assert e["player"] is None and e["state"] is None


def test_a_player_with_no_saved_state_is_marked_unknown(graph, tmp_path):
    e = run(graph, tmp_path, FakeLLM(say("Sorry.")), player="66666666-6666-6666-6666-666666666666")
    assert e["state"] == {"known": False}


# ----------------------------------------------------------------------------- the viewer

def sample(**over):
    e = {"requestId": "40ce72b066ec", "at": "2026-11-25T10:27:15+00:00", "question": "what do i need for a crafting table?",
         "answer": "4 planks.\nCraft in the 2x2 grid.", "status": "ok", "model": "m", "ms": 18367, "error": None, "player": ALEX,
         "state": {"player": "Alex", "biome": "Plains", "inventory": {"Oak Planks": 12}, "holding": "Stick", "position": {"x": 1, "y": 64, "z": 2}},
         "usage": {"model_calls": 2, "prompt_tokens": 2411, "eval_tokens": 74, "prompt_ms": 8456, "eval_ms": 7789, "nudged": True},
         "steps": [{"turn": 1, "tool": "what_do_i_need", "args": {"name": "crafting table"}, "ms": 18, "result_chars": 5,
                    "error": None, "result": "{\"a\":1}"}]}
    return {**e, **over}


def test_the_viewer_shows_question_state_tools_and_answer():
    text = format_entry(sample())
    for part in ("Q: what do i need for a crafting table?", "player: Alex in Plains at 1 64 2 (holding Stick)", "inventory: 12 Oak Planks",
                 "[tool] what_do_i_need", "2411 prompt tokens", "[nudged]", "A: 4 planks.\n     Craft in the 2x2 grid."):
        assert part in text
    assert '{"a":1}' not in text                       # results only on request


def test_the_viewer_shows_results_when_asked_and_cuts_long_ones():
    assert '{"a":1}' in format_entry(sample(), results=True)
    long = sample(steps=[{"tool": "t", "args": {}, "ms": 1, "result_chars": 5000, "result": "x" * 5000}])
    assert "more characters" in format_entry(long, results=True, width=100)
    assert "not recorded" in format_entry(sample(steps=[{"tool": "t", "args": {}, "ms": 1, "result_chars": 3, "result": None}]), results=True)


def test_the_viewer_copes_with_no_player_and_errors():
    assert "none" in format_entry(sample(state=None, player=None))
    assert "never saved" not in format_entry(sample(state={"known": False})) and "no state" in format_entry(sample(state={"known": False}))
    assert "boom" in format_entry(sample(status="error", error="RuntimeError: boom"))


def test_select_by_id_prefix_or_last_n(tmp_path):
    a, b, c = sample(requestId="aaa111"), sample(requestId="bbb222"), sample(requestId="ccc333")
    assert [e["requestId"] for e in select([a, b, c], "bbb")] == ["bbb222"]
    assert [e["requestId"] for e in select([a, b, c], last=2)] == ["bbb222", "ccc333"]
    assert select([a], "zzz") == []
    assert "aaa111" in summary_line(a)


def test_a_half_written_last_line_is_skipped(tmp_path):
    f = tmp_path / "t.jsonl"
    f.write_text(json.dumps(sample()) + "\n" + '{"requestId": "cut off', encoding="utf-8")
    assert len(read_entries(f)) == 1
