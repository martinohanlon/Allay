"""The explain book: each player's history, the pages, the sources and the graph patterns (every pattern shown must be a path that exists),
and the two service endpoints. Ported from MineCorp's explain book; see docs/design.md."""
import json
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from agent import graphs, live, recipes, sources, wiki as wikimod, world
from agent.book import MAX_PAGE_CHARS, NO_SOURCES, build_book, empty_book, paginate
from agent.config import Settings
from agent.history import MAX_EXCHANGES, Exchange, History
from agent.loop import Agent
from agent.service import create_app
from tests.test_loop import FakeLLM, call, say
from tests.test_wiki_tool import with_wiki  # noqa: F401  (fixture)

ALEX = "33333333-3333-3333-3333-333333333333"
BEA = "55555555-5555-5555-5555-555555555555"
SECRET = "s3cret"


def ex(q="how do i make a stick?", lines=("Two planks.",), srcs=()):
    return Exchange(q, tuple(lines), tuple(srcs))


# ----------------------------------------------------------------------------- history

def test_a_player_keeps_only_their_last_five_exchanges_oldest_first():
    h = History()
    for n in range(8):
        h.add(ALEX, ex(f"q{n}"))
    assert [e.question for e in h.recent(ALEX)] == [f"q{n}" for n in range(8 - MAX_EXCHANGES, 8)]


def test_players_never_see_each_other_and_a_forgotten_player_has_nothing():
    h = History()
    h.add(ALEX, ex("mine"))
    h.add(BEA, ex("hers"))
    assert [e.question for e in h.recent(ALEX)] == ["mine"] and h.recent("nobody") == []
    h.forget(ALEX)
    assert h.recent(ALEX) == [] and len(h.recent(BEA)) == 1


def test_the_quietest_player_is_forgotten_first_when_there_are_too_many():
    h = History(max_players=2)
    h.add("a", ex())
    h.add("b", ex())
    h.add("a", ex())            # a is now the busier
    h.add("c", ex())
    assert h.recent("b") == [] and h.recent("a") and h.recent("c")


def test_recent_returns_a_copy():
    h = History()
    h.add(ALEX, ex())
    h.recent(ALEX).clear()
    assert len(h.recent(ALEX)) == 1


# ----------------------------------------------------------------------------- the book

def test_no_exchanges_no_book():
    assert build_book([]) is None and empty_book()["pages"] == []


def test_the_contents_page_jumps_to_each_question_and_the_pages_follow():
    book = build_book([ex("first?", ("A1",), [{"kind": "game data", "label": "Recipes for Stick"}]), ex("second one?", ("A2",))])
    pages = [p["lines"] for p in book["pages"]]
    assert book["title"] == "Allay notes" and book["author"] == "Allay"
    contents = pages[0]
    assert contents[2]["text"] == "Last 2 question(s):"
    assert [(l["text"], l["goto"]) for l in contents[3:]] == [("1. first?", 2), ("2. second one?", 4)]
    assert pages[1][0]["text"] == "1. first?" and pages[1][2]["text"] == "A1"
    assert pages[2][0]["text"] == "Sources for 1:" and pages[2][2]["text"] == "- game data: Recipes for Stick"
    assert pages[4][2]["text"] == NO_SOURCES                                    # an answer given without looking anything up says so


def test_a_wiki_source_is_a_link_and_its_graph_lines_follow_it_without_links():
    srcs = [{"kind": "wiki", "label": "Tutorial:Mining > Safety", "url": "https://minecraft.wiki/w/Tutorial:Mining#Safety",
             "graph": ["(WikiSection {Safety})-[HAS_CHUNK]->(WikiChunk)"]}]
    lines = build_book([ex(srcs=srcs)])["pages"][2]["lines"]
    assert lines[2] == {"text": "- wiki: Tutorial:Mining > Safety", "url": "https://minecraft.wiki/w/Tutorial:Mining#Safety"}
    assert lines[3] == {"text": "   (WikiSection {Safety})-[HAS_CHUNK]->(WikiChunk)"}


def test_no_page_is_longer_than_the_limit_even_for_a_long_answer_and_a_long_word():
    book = build_book([ex("q" * 300, ("word " * 400, "x" * 2000), [{"kind": "game data", "label": "L" * 50, "graph": ["g" * 80] * 4}] * 3)])
    assert all(len("\n".join(l["text"] for l in p["lines"])) <= MAX_PAGE_CHARS for p in book["pages"])
    assert paginate([]) == [[{"text": ""}]]


# ----------------------------------------------------------------------------- sources from the real tools

def exists(graph, pattern: graphs.Pattern) -> bool:
    """The pattern, written as Cypher, matches something in the graph."""
    return graph.read(f"MATCH {pattern.cypher()} RETURN count(*) AS n")[0]["n"] > 0


def check(graph, tool, args, output):
    """Every source the tool result gives has patterns that exist in the graph; returns the sources."""
    made = sources.patterned(tool, args, output)
    assert made, f"{tool} gave no sources"
    for src, patterns in made:
        for p in patterns:
            assert exists(graph, p), f"{src['label']}: {p.compact()} is not in the graph ({p.cypher()})"
    return [sources.with_graph(s, p) for s, p in made]


@pytest.fixture
def alex_holds(graph):
    live.save(graph, live.parse_snapshot({"uuid": ALEX, "name": "Alex", "biome": "minecraft:plains",
                                          "inventory": [{"id": "minecraft:iron_ingot", "count": 3}, {"id": "minecraft:stick", "count": 2}]}))
    yield
    live.forget(graph, ALEX)


@pytest.mark.parametrize("name", ["iron pickaxe", "stick", "chest", "torch", "bed", "furnace"])
def test_recipe_patterns_are_paths_in_the_graph(graph, name):
    out = recipes.tool_get_recipes(graph, {"name": name})
    for s in check(graph, "get_recipes", {}, out):
        assert s["kind"] == "game data" and s["label"].startswith("Recipes for") and s["graph"]


def test_a_generic_name_gives_a_source_for_each_item_shown(graph):
    made = sources.sources_for("get_recipes", {}, recipes.tool_get_recipes(graph, {"name": "pickaxe"}))
    assert len(made) > 2 and all(m["label"].startswith("Recipes for") for m in made)


@pytest.mark.parametrize("name", ["iron pickaxe", "diamond pickaxe", "furnace", "compass"])
def test_route_patterns_are_paths_in_the_graph(graph, name):
    s = check(graph, "what_do_i_need", {}, recipes.tool_what_do_i_need(graph, {"name": name}))
    assert s[0]["label"].startswith("What is needed to make") and not any(x["kind"] == "your state" for x in s)


def test_a_route_for_a_player_also_names_their_inventory_as_a_source(graph, alex_holds):
    s = check(graph, "what_do_i_need", {}, recipes.tool_what_do_i_need(graph, {"name": "iron pickaxe", "_player": ALEX}))
    assert [x["kind"] for x in s] == ["game data", "your state"] and s[1]["label"] == "Your inventory"
    assert any("HOLDS" in g for g in s[1]["graph"])


@pytest.mark.parametrize("name", ["diamond", "diamond ore", "creeper", "desert", "pillager outpost", "iron ingot", "cow", "raw copper", "zombie"])
def test_where_patterns_are_paths_in_the_graph(graph, name):
    out = world.tool_where_to_find(graph, {"name": name})
    for s in check(graph, "where_to_find", {}, out):
        assert s["label"].startswith("Where to find")


def test_my_state_is_a_source_with_the_player_and_what_they_hold(graph, alex_holds):
    out = live.tool_my_state(graph, {"_player": ALEX})
    s = check(graph, "my_state", {}, out)[0]
    assert s["kind"] == "your state" and s["graph"][0] == "(Player {Alex})-[HOLDS]->(Item)" and "(Player {Alex})-[IN_BIOME]->(Biome {Plains})" in s["graph"]


def test_a_failed_or_empty_lookup_and_a_name_search_are_not_sources(graph):
    assert sources.sources_for("get_recipes", {}, {"error": "x", "type": "bad_argument"}) == []
    assert sources.sources_for("get_recipes", {}, {"item": "Dirt", "recipes": [], "note": "none"}) == []
    assert sources.sources_for("find", {}, world.tool_find(graph, {"query": "stick"})) == []
    assert sources.sources_for("my_state", {}, {"error": "no player", "type": "unavailable"}) == []
    assert sources.sources_for("where_to_find", {}, {"error": "fits many", "candidates": []}) == []
    assert sources.sources_for("nonsense", {}, {"a": 1}) == [] and sources.sources_for("get_recipes", {}, "text") == []


def test_wiki_passages_are_sources_but_a_weak_one_the_model_may_have_skipped_is_not(with_wiki):
    out = wikimod.tool_search_wiki(with_wiki, {"query": "why shouldn't I dig straight down"})
    s = check(with_wiki, "search_wiki", {}, out)
    assert s[0]["kind"] == "wiki" and s[0]["label"] == "Tutorial:Mining > Safety" and s[0]["url"] == "https://minecraft.wiki/w/Tutorial:Mining#Safety"
    weak = {"hits": [{"page": "P", "section": "S", "url": "https://x/y", "text": "t", "weak": True}]}
    assert sources.sources_for("search_wiki", {}, weak) == []


def test_every_wiki_hit_has_a_pattern_that_exists_including_a_pages_intro(with_wiki):
    seen = 0
    for query in ("what is branch mining", "why shouldn't I dig straight down", "what is saturation", "how many obsidian for a nether portal"):
        for h in wikimod.tool_search_wiki(with_wiki, {"query": query})["hits"]:
            assert exists(with_wiki, graphs.wiki_pattern(h["page"], h["section"])), (h["page"], h["section"])
            seen += 1
    assert seen >= 4
    assert exists(with_wiki, graphs.wiki_pattern("Tutorial:Mining", "Tutorial:Mining"))          # a page's own opening section


def test_sources_merge_in_order_each_once_and_capped():
    a = {"kind": "game data", "label": "A"}
    b = {"kind": "wiki", "label": "B"}
    assert sources.merge_sources([a, b], [a], [b, {"kind": "game data", "label": "C"}]) == [a, b, {"kind": "game data", "label": "C"}]
    many = [{"kind": "game data", "label": str(n)} for n in range(20)]
    assert len(sources.merge_sources(many)) == sources.MAX_SOURCES


# ----------------------------------------------------------------------------- the loop and the service

def agent(graph, llm, tmp_path):
    return Agent(replace(Settings(), trace=tmp_path / "t.jsonl"), graph, llm)


def test_the_loop_collects_each_tool_s_sources_and_the_trace_records_them(graph, tmp_path):
    llm = FakeLLM(call("get_recipes", name="stick"), call("where_to_find", name="diamond"), say("Two planks; diamonds are deep."))
    r = agent(graph, llm, tmp_path).run("stick and diamond?", "rid")
    assert [s["label"] for s in r.sources] == ["Recipes for Stick", "Where to find Diamond"]
    logged = json.loads((tmp_path / "t.jsonl").read_text().splitlines()[-1])
    assert logged["steps"][0]["sources"][0]["label"] == "Recipes for Stick"


def test_a_tool_that_cannot_make_sources_does_not_cost_the_answer(graph, tmp_path, monkeypatch):
    from agent import loop

    def broken(*a, **k):
        raise RuntimeError("boom")
    monkeypatch.setattr(loop, "sources_for", broken)
    r = agent(graph, FakeLLM(call("get_recipes", name="stick"), say("Two planks.")), tmp_path).run("stick?")
    assert r.status == "ok" and r.answer == "Two planks." and r.sources == []


def client(graph, llm, history=None):
    settings = replace(Settings(), secret=SECRET, trace=None)
    return TestClient(create_app(settings, graph, Agent(settings, graph, llm), history))


def post(c, path, uuid=ALEX, secret=SECRET, **body):
    return c.post(path, json={"playerUuid": uuid, **body}, headers={"X-Agent-Secret": secret})


def test_ask_returns_sources_and_explain_returns_the_book_for_that_player_only(graph):
    c = client(graph, FakeLLM(call("get_recipes", name="stick"), say("Two planks.\nAt a table."), say("Nothing here.")))
    first = post(c, "/ask", question="how do I make a stick?").json()
    assert first["sources"][0]["label"] == "Recipes for Stick" and first["sources"][0]["graph"]
    book = post(c, "/explain").json()
    texts = [l["text"] for p in book["pages"] for l in p["lines"]]
    assert "1. how do I make a stick?" in texts and "Two planks." in texts and "At a table." in texts and "- game data: Recipes for Stick" in texts
    assert post(c, "/explain", uuid=BEA).json()["pages"] == []                    # someone else has asked nothing


def test_explain_before_any_question_is_an_empty_book(graph):
    r = post(client(graph, FakeLLM()), "/explain")
    assert r.status_code == 200 and r.json() == empty_book()


def test_explain_needs_the_secret_and_a_valid_body(graph):
    c = client(graph, FakeLLM())
    assert post(c, "/explain", secret="wrong").status_code == 401
    assert c.post("/explain", json={"playerUuid": ALEX}).status_code == 401
    assert c.post("/explain", json={}, headers={"X-Agent-Secret": SECRET}).status_code == 422


def test_a_failed_answer_is_not_remembered_and_asking_for_the_book_is_not_remembered_either(graph):
    class Down:
        def chat(self, messages, tools=None):
            raise RuntimeError("model down")
    c = client(graph, Down())
    assert post(c, "/ask", question="hi").json()["status"] == "error"
    assert post(c, "/explain").json()["pages"] == []
    c2 = client(graph, FakeLLM(say("Hello.")))
    post(c2, "/ask", question="hi")
    post(c2, "/explain")
    assert len([l for l in post(c2, "/explain").json()["pages"][0]["lines"] if l.get("goto")]) == 1


def test_the_uuid_is_matched_whatever_its_case(graph):
    c = client(graph, FakeLLM(say("Hello.")))
    post(c, "/ask", question="hi", uuid=ALEX.upper())
    assert post(c, "/explain", uuid=ALEX).json()["pages"]
