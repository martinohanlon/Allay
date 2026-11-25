"""search_wiki: hybrid retrieval, the relevance checks, and that the agent only offers the tool when a wiki is loaded."""
import json
from dataclasses import replace

import pytest

from agent import wiki as tool
from agent.config import Settings
from agent.loop import Agent
from graph import wiki as build
from tests.test_loop import FakeLLM, call, say
from tests.test_wiki_build import CountingEmbedder

DIMS = 64

PAGES = {
    "Tutorial:Mining": """
<p>Mining is how you get ores and stone.</p>
<h2 id="Safety">Safety</h2>
<p>Never dig straight down because you can fall into lava. Dig a staircase instead and always carry a bucket of water.</p>
<h2 id="Branch">Branch mining</h2>
<p>Branch mining means digging long tunnels with side branches every third block to expose many ores at one depth.</p>""",
    "Tutorial:Hunger management": """
<p>Eating keeps the hunger bar full.</p>
<h2 id="Saturation">Saturation</h2>
<p>Saturation is a hidden value that is used up before the hunger bar starts to drop. Golden carrots restore the most saturation.</p>""",
    "Tutorial:Nether portals": """
<p>A nether portal is a frame of obsidian.</p>
<h2 id="Building">Building a portal</h2>
<p>You need at least ten obsidian blocks and a flint and steel to light the portal frame.</p>""",
}


class WordEmbedder(CountingEmbedder):
    """Bag-of-words vectors, so a question and a passage that share words are close (a stand-in for a real embedding model)."""
    def __init__(self):
        super().__init__(DIMS)


class ExecOnGraph:
    """Lets graph.wiki.write_store, which takes an open Relate connection, write through the agent's Graph worker thread."""
    def __init__(self, g):
        self.g = g

    def execute(self, query, params=None):
        return self.g.write(query, **(params or {}))


@pytest.fixture
def with_wiki(graph, monkeypatch):
    emb = WordEmbedder()
    built = [build.build_page({"title": t, "revisionId": 1, "html": h, "fetchedAt": "t"}) for t, h in PAGES.items()]
    build.embed_chunks([c for b in built for c in b["chunks"]], emb, None)
    build.write_store(ExecOnGraph(graph), built, DIMS)
    tool.use_embedder(emb)
    # a bag-of-words vector is nowhere near as close as a real embedding, so the thresholds measured on nomic do not apply
    monkeypatch.setattr(tool, "HARD_FLOOR", 0.2)
    monkeypatch.setattr(tool, "WEAK_BELOW", 0.4)
    monkeypatch.setattr(tool, "LOOKUP_MIN_STRONG", 1)           # the tiny three-page wiki has one strong passage per question, not two
    yield graph
    tool.use_embedder(None)
    graph.write("MATCH (n:WikiChunk|WikiSection|WikiPage) DETACH DELETE n")


# ----------------------------------------------------------------------------- pieces

def test_query_words_drop_stopwords_and_search_syntax():
    assert tool.query_words("How do I survive my first night?") == ["survive", "first", "night"]
    assert tool.query_words("why shouldn't I dig (straight) down? AND NOT lava*") == ["dig", "straight", "down", "not", "lava"]
    assert tool.query_words("what is saturation in Minecraft") == ["saturation"]            # every page is about Minecraft: not a key word
    assert tool.query_words("what is the") == []


def test_stem_and_coverage_match_plurals_and_endings():
    assert tool.stem("diamonds") == tool.stem("diamond") and tool.stem("mining") == tool.stem("mined") == tool.stem("mine")
    assert tool.stem("digging") == tool.stem("dig") and tool.stem("taming") == tool.stem("tame")
    assert tool.coverage(["tame", "wolf"], "Kennel for the dog") == 0.0
    assert tool.coverage(["branch", "mining"], "Branch mining digs tunnels") == 1.0
    assert tool.coverage(["diamonds"], "a diamond ore") == 1.0
    assert tool.coverage([], "anything") == 1.0


def test_fusion_puts_a_chunk_found_by_both_searches_first():
    fused = tool.fuse(["a", "b", "c"], ["c", "d"])
    assert [i for i, _ in fused][0] == "c"                           # third by vector, first by text: beats a (first by vector only)
    assert {i for i, _ in fused} == {"a", "b", "c", "d"}
    assert tool.fuse([], []) == []


# ----------------------------------------------------------------------------- the tool

def test_the_tool_is_not_loaded_without_a_wiki(graph):
    assert tool.wiki_loaded(graph) is False


def test_a_question_finds_the_passage_with_its_page_section_and_address(with_wiki):
    assert tool.wiki_loaded(with_wiki) is True
    r = tool.tool_search_wiki(with_wiki, {"query": "why shouldn't I dig straight down"})
    top = r["hits"][0]
    assert top["page"] == "Tutorial:Mining" and top["section"] == "Safety" and "lava" in top["text"]
    assert top["url"] == "https://minecraft.wiki/w/Tutorial:Mining#Safety"
    assert r["source"].startswith("Minecraft Wiki") and "CC BY-NC-SA" in r["source"]
    assert "name the page" in r["note"]


@pytest.mark.parametrize("question, page, word", [
    ("what is saturation", "Tutorial:Hunger management", "hidden"),
    ("what is branch mining", "Tutorial:Mining", "tunnels"),
    ("how many obsidian blocks for a nether portal", "Tutorial:Nether portals", "ten obsidian"),
])
def test_the_right_page_comes_first(with_wiki, question, page, word):
    top = tool.tool_search_wiki(with_wiki, {"query": question})["hits"][0]
    assert top["page"] == page and word in top["text"]


def test_a_question_the_wiki_does_not_cover_gets_no_passages(with_wiki):
    r = tool.tool_search_wiki(with_wiki, {"query": "how do I tame a wolf"})
    assert r["hits"] == [] and "could not find" in r["note"]
    assert tool.tool_search_wiki(with_wiki, {"query": "what is the capital of France"})["hits"] == []


def test_a_passage_missing_most_of_the_question_words_is_dropped_even_when_it_is_close(with_wiki, monkeypatch):
    monkeypatch.setattr(tool, "HARD_FLOOR", 0.0)                       # the vector search alone would return something
    assert tool.tool_search_wiki(with_wiki, {"query": "how do I tame a wolf"})["hits"] == []


def test_a_passage_only_just_over_the_floor_is_marked_weak(with_wiki, monkeypatch):
    monkeypatch.setattr(tool, "WEAK_BELOW", 2.0)                       # every passage is under it
    assert all(h.get("weak") for h in tool.tool_search_wiki(with_wiki, {"query": "what is saturation"})["hits"])


def test_at_most_three_passages_and_none_is_cut_in_the_middle(with_wiki):
    r = tool.tool_search_wiki(with_wiki, {"query": "mining ores tunnels dig lava saturation obsidian"})
    assert 1 <= len(r["hits"]) <= tool.RETURN


def test_the_loops_own_lookup_is_stricter_than_the_tool(with_wiki, monkeypatch):
    assert tool.confident(with_wiki, "why shouldn't I dig straight down") is True
    assert tool.confident(with_wiki, "what is the capital of France") is False
    assert tool.confident(with_wiki, "how do I tame a wolf") is False
    assert tool.confident(with_wiki, "what is the") is False                       # no key words: nothing to be sure about
    monkeypatch.setattr(tool, "LOOKUP_MIN_STRONG", 2)                              # as shipped: one passage is not enough
    assert tool.confident(with_wiki, "why shouldn't I dig straight down") is False


def test_an_empty_question_is_a_bad_argument(with_wiki):
    assert tool.tool_search_wiki(with_wiki, {"query": "  "})["type"] == "bad_argument"


def test_a_failed_embedding_service_is_reported_as_unavailable(with_wiki):
    import httpx
    from agent.budget import classify

    class Down:
        def embed(self, texts, query=False):
            raise httpx.ConnectError("Ollama is not running")
    tool.use_embedder(Down())
    with pytest.raises(httpx.ConnectError) as e:
        tool.tool_search_wiki(with_wiki, {"query": "what is saturation"})
    assert classify(e.value)[0] == "unavailable"                          # the loop turns this into a clear message for the model


# ----------------------------------------------------------------------------- the agent

def agent(graph, llm, tmp_path):
    return Agent(replace(Settings(), trace=tmp_path / "t.jsonl"), graph, llm)


def test_the_wiki_questions_exist_only_when_a_wiki_is_loaded(graph, with_wiki):
    from evals.questions import build_questions
    ids = {q.id for q in build_questions(with_wiki)}
    assert {i for i in ids if i.startswith("wiki-")} == {"wiki-dig-down", "wiki-saturation", "wiki-portal-obsidian", "wiki-portal-light",
                                                         "wiki-first-night", "wiki-none-wolf"}
    with_wiki.write("MATCH (n:WikiChunk|WikiSection|WikiPage) DETACH DELETE n")
    assert not any(q.id.startswith("wiki-") for q in build_questions(with_wiki))


def test_the_topics_of_the_loaded_pages_count_as_game_words(with_wiki):
    from agent.names import GameWords
    w = GameWords(with_wiki)
    assert w.mentions("how do I handle hunger") and w.mentions("what is a nether portal")
    assert not w.mentions("who won the football world cup")


def test_the_model_is_not_shown_the_tool_when_there_is_no_wiki(graph, tmp_path):
    names = [s["function"]["name"] for s in agent(graph, FakeLLM(), tmp_path).tool_specs]
    assert "search_wiki" not in names and "get_recipes" in names


def test_the_model_is_shown_the_tool_when_a_wiki_is_loaded(with_wiki, tmp_path):
    names = [s["function"]["name"] for s in agent(with_wiki, FakeLLM(), tmp_path).tool_specs]
    assert "search_wiki" in names


def test_an_answer_from_the_wiki_goes_through_the_loop_and_the_trace_records_what_was_read(with_wiki, tmp_path):
    llm = FakeLLM(call("search_wiki", query="why shouldn't I dig straight down"), say("Dig a staircase: the wiki's Mining tutorial says straight down risks lava."))
    r = agent(with_wiki, llm, tmp_path).run("why shouldn't I dig straight down?")
    assert [s.tool for s in r.steps] == ["search_wiki"] and r.status == "ok"
    assert "lava" in r.steps[0].result and "Tutorial:Mining" in r.steps[0].result
    sent = json.loads(llm.calls[1]["messages"][-1]["content"])
    assert sent["hits"][0]["section"] == "Safety"
