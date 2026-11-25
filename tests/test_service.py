"""The HTTP service: secret, validation, and that the snapshot reaches the graph before the agent runs."""
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from agent import live
from agent.config import Settings
from agent.loop import Agent
from agent.service import create_app
from tests.test_loop import FakeLLM, call, say

ALEX = "33333333-3333-3333-3333-333333333333"
SECRET = "s3cret"


@pytest.fixture(autouse=True)
def clean(graph):
    live.forget(graph, ALEX)
    yield
    live.forget(graph, ALEX)


def client(graph, llm):
    settings = replace(Settings(), secret=SECRET, trace=None)
    return TestClient(create_app(settings, graph, Agent(settings, graph, llm)))


def ask(c, **body):
    return c.post("/ask", json={"playerUuid": ALEX, "question": "what do i have?", **body}, headers={"X-Agent-Secret": SECRET})


def test_health_needs_no_secret(graph):
    assert client(graph, FakeLLM()).get("/health").json()["ok"] is True


@pytest.mark.parametrize("headers", [{}, {"X-Agent-Secret": "wrong"}])
def test_a_missing_or_wrong_secret_is_refused(graph, headers):
    r = client(graph, FakeLLM()).post("/ask", json={"playerUuid": ALEX, "question": "hi"}, headers=headers)
    assert r.status_code == 401


def test_a_service_without_a_secret_refuses_everything(graph):
    settings = replace(Settings(), secret="", trace=None)
    c = TestClient(create_app(settings, graph, Agent(settings, graph, FakeLLM())))
    assert c.post("/ask", json={"playerUuid": ALEX, "question": "hi"}, headers={"X-Agent-Secret": ""}).status_code == 401


def test_the_snapshot_is_saved_and_the_agent_answers_for_that_player(graph):
    llm = FakeLLM(call("my_state"), say("You have 3 iron ingots."))
    r = ask(client(graph, llm), state={"name": "Alex", "inventory": [{"id": "minecraft:iron_ingot", "count": 3}], "biome": "minecraft:plains"})
    assert r.status_code == 200 and r.json()["answer"] == "You have 3 iron ingots." and r.json()["status"] == "ok"
    assert '"Iron Ingot"' in llm.calls[1]["messages"][-1]["content"]
    assert live.inventory(graph, ALEX) == {"minecraft:iron_ingot": 3}


def test_the_snapshot_cannot_claim_to_be_another_player(graph):
    other = "44444444-4444-4444-4444-444444444444"
    ask(client(graph, FakeLLM(say("ok"))), state={"uuid": other, "inventory": [{"id": "minecraft:stick", "count": 1}]})
    assert live.inventory(graph, ALEX) == {"minecraft:stick": 1} and live.inventory(graph, other) == {}


@pytest.mark.parametrize("body", [
    {"playerUuid": "not-a-uuid", "question": "hi"},
    {"playerUuid": ALEX, "question": ""},
    {"playerUuid": ALEX, "question": "x" * 501},
    {"playerUuid": ALEX, "question": "hi", "state": {"inventory": [{"id": "minecraft:stick", "count": -1}]}},
])
def test_bad_requests_are_refused(graph, body):
    r = client(graph, FakeLLM(say("never"))).post("/ask", json=body, headers={"X-Agent-Secret": SECRET})
    assert r.status_code in (400, 422)


def test_a_question_without_state_still_gets_an_answer(graph):
    r = ask(client(graph, FakeLLM(say("Sorry, I cannot see your inventory."))))
    assert r.status_code == 200 and live.view(graph, ALEX) is None
