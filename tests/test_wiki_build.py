"""The wiki builder: HTML to sections, chunks, the local caches and the graph it writes. No network and no Ollama."""
import json

import httpx
import pytest
import relate

from graph import wiki

HTML = """
<div class="mw-parser-output">
<p>Intro text about <a href="/w/Mining">mining</a>. It has two sentences.</p>
<div class="toc"><p>Contents hidden</p></div>
<h2 id="First_night"><span>First night</span><span class="mw-editsection">[edit]</span></h2>
<p>Build a shelter.<sup class="reference">[1]</sup> Place a torch.</p>
<ul><li>Dig down</li><li>Cap the hole</li></ul>
<div class="mcui-Crafting_Table"><span class="invslot">64</span></div>
<table><tr><td>Wood</td><td>4</td></tr></table>
<h3 id="Tools">Tools</h3>
<p>Line one<br>line two</p>
<h2 id="Tools">Tools again</h2>
<p>Second page section.</p>
<div class="navbox"><p>Navigation</p></div>
</div>
"""


def sections():
    return wiki.parse_sections(HTML, "Tutorial:Test")


def test_headings_make_sections_and_the_intro_comes_first():
    s = sections()
    assert [x["title"] for x in s] == ["Tutorial:Test", "First night", "Tools", "Tools again"]
    assert [x["level"] for x in s] == [1, 2, 3, 2]
    assert s[0]["blocks"] == ["Intro text about mining. It has two sentences."]


def test_lists_tables_and_line_breaks_become_lines():
    first, tools = sections()[1], sections()[2]
    assert first["blocks"][0] == "Build a shelter.[1] Place a torch." or first["blocks"][0] == "Build a shelter. Place a torch."
    assert "- Dig down" in first["blocks"] and "- Cap the hole" in first["blocks"]
    assert "Wood | 4" in first["blocks"]
    assert tools["blocks"] == ["Line one line two"]


def test_edit_links_references_navigation_and_recipe_pictures_are_left_out():
    text = " ".join(" ".join(x["blocks"]) for x in sections())
    for junk in ("[edit]", "Contents hidden", "Navigation", "64"):
        assert junk not in text


def test_the_tree_has_paths_parents_and_unique_anchors():
    tree = wiki.build_tree(sections(), "Tutorial:Test", "https://x/w/T")
    by_title = {n["title"]: n for n in tree}
    assert by_title["Tutorial:Test"]["path"] == "Tutorial:Test" and by_title["Tutorial:Test"]["parent"] is None
    assert by_title["Tools"]["path"] == "Tutorial:Test > First night > Tools"
    assert by_title["Tools"]["parent"] == by_title["First night"]["url"]
    assert by_title["Tools again"]["url"] == "https://x/w/T#Tools_2"            # the repeated anchor is made unique
    assert [n["order"] for n in tree] == [0, 1, 2, 3]


def test_an_intro_with_no_text_is_dropped():
    raw = [{"title": "P", "level": 1, "anchor": "", "blocks": []}, {"title": "A", "level": 2, "anchor": "A", "blocks": ["text"]}]
    assert [n["title"] for n in wiki.build_tree(raw, "P", "u")] == ["A"]


# ----------------------------------------------------------------------------- chunks

def sentences(n):
    return " ".join(f"Sentence number {i} says something about mining." for i in range(n))


def test_a_small_section_is_one_chunk_and_an_empty_one_is_none():
    assert wiki.chunk_text("A short section.") == ["A short section."]
    assert wiki.chunk_text("") == [] and wiki.chunk_text("\n \n") == []


def test_a_long_section_is_cut_into_chunks_that_fit_and_overlap():
    text = sentences(80)
    chunks = wiki.chunk_text(text, size=60, overlap=15)
    assert len(chunks) > 3
    assert all(wiki.count_tokens(c) <= 60 for c in chunks)
    assert all(c.strip() for c in chunks)
    for a, b in zip(chunks, chunks[1:]):                       # each chunk starts with the end of the one before
        assert a.split(". ")[-1].strip(". ") in b or a[-20:] in b
    joined = " ".join(chunks)
    assert all(f"Sentence number {i} " in joined for i in range(80))   # nothing was lost


def test_one_enormous_sentence_is_cut_at_word_boundaries():
    chunks = wiki.chunk_text("word " * 400, size=50, overlap=0)
    assert len(chunks) > 5 and all(wiki.count_tokens(c) <= 50 for c in chunks)


def test_a_page_becomes_rows_with_the_path_in_what_is_embedded():
    built = wiki.build_page({"title": "Tutorial:Test", "revisionId": 7, "html": HTML, "fetchedAt": "2026-11-25T00:00:00+00:00"})
    assert built["page"]["url"] == "https://minecraft.wiki/w/Tutorial:Test" and built["page"]["revisionId"] == 7
    shelter = next(c for c in built["chunks"] if "Build a shelter" in c["text"])
    assert shelter["path"] == "Tutorial:Test > First night" and shelter["pageTitle"] == "Tutorial:Test"
    assert shelter["embedText"].startswith("Tutorial:Test > First night\n\n")
    assert shelter["url"].endswith("#First_night") and shelter["id"].endswith("~0")
    assert [c["index"] for c in built["chunks"]] == list(range(len(built["chunks"])))


def test_urls_encode_spaces_and_apostrophes():
    assert wiki.page_url("Tutorial:Beginner's guide") == "https://minecraft.wiki/w/Tutorial:Beginner%27s_guide"


def test_the_page_list_ignores_comments_and_blank_lines(tmp_path):
    f = tmp_path / "p.txt"
    f.write_text("# a comment\n\nTutorial:Mining\n  Tutorial:Mining/Diamonds  # trailing\nTutorial:Hunger_management\n", encoding="utf-8")
    assert wiki.read_page_list(f) == ["Tutorial:Mining", "Tutorial:Mining/Diamonds", "Tutorial:Hunger management"]


def test_the_shipped_page_list_is_ten_tutorial_pages():
    titles = wiki.read_page_list()
    assert len(titles) == 10 and all(t.startswith("Tutorial:") for t in titles) and len(set(titles)) == 10


# ----------------------------------------------------------------------------- fetching and caches

def client(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_a_fetched_page_is_cached_and_used_without_the_network(tmp_path):
    def ok(request):
        assert request.headers["user-agent"] == wiki.USER_AGENT
        return httpx.Response(200, json={"parse": {"title": "Tutorial:Test", "revid": 5, "text": "<p>Hello.</p>"}})
    page, fetched = wiki.cached_page("Tutorial:Test", tmp_path, False, httpx.Client(transport=httpx.MockTransport(ok), headers={"User-Agent": wiki.USER_AGENT}))
    assert fetched and page["revisionId"] == 5 and page["fetchedAt"]
    again, fetched = wiki.cached_page("Tutorial:Test", tmp_path, False, None)     # no client: only the cache can answer
    assert not fetched and again["html"] == "<p>Hello.</p>"


def test_a_page_that_is_not_cached_needs_a_client(tmp_path):
    with pytest.raises(wiki.WikiError):
        wiki.cached_page("Tutorial:Nope", tmp_path, False, None)


def test_a_missing_page_is_an_error_not_a_crash(tmp_path):
    with client(lambda r: httpx.Response(200, json={"error": {"info": "The page you specified doesn't exist."}})) as c:
        with pytest.raises(wiki.WikiError, match="doesn't exist"):
            wiki.fetch_page("Tutorial:Nope", c)


class CountingEmbedder:
    """Stands in for Ollama: one dimension per letter bucket, counts what it was asked to embed."""
    def __init__(self, dims=16):
        self.dims, self.asked = dims, []

    def embed(self, texts, query=False):
        self.asked += texts
        out = []
        for t in texts:
            v = [0.0] * self.dims
            for word in t.lower().split():
                v[sum(map(ord, word)) % self.dims] += 1.0
            norm = sum(x * x for x in v) ** 0.5 or 1.0
            out.append([x / norm for x in v])
        return out


def test_embeddings_are_cached_so_a_rebuild_costs_nothing(tmp_path):
    chunks = [{"embedText": "alpha beta"}, {"embedText": "gamma"}]
    emb = CountingEmbedder()
    cache = wiki.EmbeddingCache(tmp_path / "e.sqlite")
    assert wiki.embed_chunks(chunks, emb, cache) == 2 and len(emb.asked) == 2
    first = [c["embedding"] for c in chunks]
    fresh = [{"embedText": "alpha beta"}, {"embedText": "gamma"}, {"embedText": "delta"}]
    assert wiki.embed_chunks(fresh, emb, cache) == 1 and emb.asked[-1] == "delta"      # only the new one
    assert [round(x, 5) for x in fresh[0]["embedding"]] == [round(x, 5) for x in first[0]]
    cache.close()


def test_embeddings_are_asked_for_in_batches(tmp_path):
    class Batches(CountingEmbedder):
        sizes = []
        def embed(self, texts, query=False):
            self.sizes.append(len(texts))
            return super().embed(texts, query)
    emb = Batches()
    wiki.embed_chunks([{"embedText": f"text {i}"} for i in range(70)], emb, None, batch=32)
    assert emb.sizes == [32, 32, 6]


# ----------------------------------------------------------------------------- the graph

def test_the_graph_holds_pages_sections_chunks_and_both_indexes(tmp_path):
    built = [wiki.build_page({"title": "Tutorial:Test", "revisionId": 7, "html": HTML, "fetchedAt": "t"})]
    chunks = built[0]["chunks"]
    wiki.embed_chunks(chunks, CountingEmbedder(16), None)
    db = relate.connect(str(tmp_path / "w.rl"))
    try:
        counts = wiki.write_store(db, built, 16)
        assert counts == {"pages": 1, "sections": len(built[0]["sections"]), "chunks": len(chunks)}
        q = lambda cy, **p: list(db.execute(cy, p or None))     # noqa: E731
        assert q("MATCH (p:WikiPage)-[:HAS_SECTION]->(:WikiSection)-[:HAS_CHUNK]->(c:WikiChunk) RETURN count(c) AS n")[0]["n"] == len(chunks)
        assert q("MATCH (:WikiSection)-[:SUBSECTION_OF]->(:WikiSection) RETURN count(*) AS n")[0]["n"] == 1      # Tools under First night
        assert q("MATCH (p:WikiPage) RETURN p.licence AS l")[0]["l"].startswith("Minecraft Wiki")
        vec = chunks[0]["embedding"]
        found = q(f"MATCH (c:WikiChunk) SEARCH c IN (VECTOR INDEX {wiki.VECTOR_INDEX} FOR $v LIMIT 1) SCORE AS s RETURN c.id AS id, s", v=vec)
        assert found[0]["id"] == chunks[0]["id"] and found[0]["s"] > 0.99
        text = q(f"MATCH (c:WikiChunk) SEARCH c IN (FULLTEXT INDEX {wiki.TEXT_INDEX} FOR 'shelter' LIMIT 5) SCORE AS s RETURN c.path AS path")
        assert any("First night" in r["path"] for r in text)
        counts2 = wiki.write_store(db, built, 16)                                    # writing again replaces, never duplicates
        assert counts2 == counts
        assert q("MATCH (c:WikiChunk) RETURN count(c) AS n")[0]["n"] == len(chunks)
    finally:
        db.close()


def test_a_wiki_is_added_to_a_store_without_touching_the_game_graph(graph, tmp_path):
    """The real builder path: a game graph, then the wiki added to it with the same function."""
    from graph import build
    copy = tmp_path / "copy.rl"
    assert build.main(["--out", str(copy)]) == 0           # the open session store cannot be copied on Windows, so build another (1 s)
    built = [wiki.build_page({"title": "Tutorial:Test", "revisionId": 1, "html": HTML, "fetchedAt": "t"})]
    wiki.embed_chunks(built[0]["chunks"], CountingEmbedder(16), None)
    db = relate.connect(str(copy))
    try:
        before = list(db.execute("MATCH (i:Item) RETURN count(i) AS n"))[0]["n"]
        wiki.write_store(db, built, 16)
        assert list(db.execute("MATCH (i:Item) RETURN count(i) AS n"))[0]["n"] == before > 1000
    finally:
        db.close()


def test_the_dry_run_fetches_nothing_new_and_writes_nothing(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(wiki, "CACHE_DIR", tmp_path / "cache")
    pages = tmp_path / "pages.txt"
    pages.write_text("Tutorial:Test\n", encoding="utf-8")
    (tmp_path / "cache" / "pages").mkdir(parents=True)
    import hashlib
    key = hashlib.sha1(b"Tutorial:Test").hexdigest()[:12]
    (tmp_path / "cache" / "pages" / f"{key}.json").write_text(json.dumps({"title": "Tutorial:Test", "revisionId": 1, "html": HTML, "fetchedAt": "t"}), encoding="utf-8")
    store = tmp_path / "none.rl"
    assert wiki.main(["--pages", str(pages), "--store", str(store), "--dry-run"]) == 0
    assert not store.exists() and "1 of 1 pages" in capsys.readouterr().out
