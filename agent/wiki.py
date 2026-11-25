"""search_wiki: passages from the Minecraft Wiki pages loaded by scripts/build-wiki, found by vector search and BM25 together.

The wiki is community-written (CC BY-NC-SA 3.0) and the game data is authoritative for recipes, drops, spawns and ore heights, so this
tool is for the questions the data cannot answer: how to start, why to do something, tips, what a mechanic is. Every hit carries its
page title, section path and URL so the answer can say where it came from.

Hybrid search without Relate's preview COMBINE: the vector index and the full-text index are each asked for their best chunks and the two
rankings are fused here with reciprocal rank fusion (a chunk found by both ranks high). A vector score floor drops passages that are
nowhere near the question; see HARD_FLOOR and WEAK_BELOW for how it was set.
"""
from __future__ import annotations

import os
import re
from typing import Any

from graph.wiki import EMBED_MODEL, LICENCE, OLLAMA_URL, TEXT_INDEX, VECTOR_INDEX, OllamaEmbedder

from .graph import Graph

# Characters of JSON the result may use: three passages (the model reads about 60 tokens a second, so this costs about 10 s over two). It was
# 2,200 (two passages) until the saturation question: the passage that defines saturation ranked third and the budget cut it out.
WIKI_BUDGET = 3600
CANDIDATES = 12             # best chunks asked of each index
RETURN = 3                  # passages given to the model
RRF_K = 60                  # reciprocal rank fusion constant
# nomic-embed-text scores are compressed. Measured on 18 questions the 10 pages cover and 12 they do not (2026-11-25): the top score was
# 0.817 to 0.922 (median 0.90) for covered and 0.754 to 0.902 for uncovered, so a score cannot tell them apart, except the clearly
# unrelated ("capital of France" 0.754, "best pizza topping" 0.780). The floor only removes those; the model judges the rest from the text.
HARD_FLOOR = 0.79           # a passage whose vector score is below this is dropped
WEAK_BELOW = 0.83           # between the floor and this the passage is marked weak: use it only if it answers the question
# A second signal, because the first run of "how do I tame a wolf?" got a loosely related shelter passage and the 4B model invented an answer
# around it. The share of the question's key words (lightly stemmed) found in a passage and its section path was 0.50 to 1.00 for all 18
# covered questions and 0.00 for "tame a wolf", "capital of France" and "pizza topping". A passage with under a third of them is dropped.
MIN_COVERAGE = 0.34
COVERAGE_BONUS = 0.003      # added to the fusion score times the share of key words held (adjacent ranks differ by about 0.0003)

STOPWORDS = {"a", "an", "the", "is", "are", "was", "were", "do", "does", "did", "i", "you", "my", "me", "we", "to", "of", "in", "on", "for",
             "and", "or", "it", "its", "what", "how", "why", "when", "where", "which", "who", "can", "should", "with", "about", "that",
             "this", "there", "be", "get", "make", "use", "need", "best", "way", "much", "many", "any", "if", "at", "from", "by",
             "minecraft", "game", "should", "shouldn't", "don't", "doesn't", "can't", "won't", "isn't", "also", "just", "please", "tell",
             "want", "know", "would", "could", "will", "i'm", "it's"}      # every page is about Minecraft: the word says nothing about which passage
WORD = re.compile(r"[a-z0-9']+")

_embedder: Any = None


_query_vectors: dict = {}


def use_embedder(embedder: Any) -> None:
    """Replace the embedder (tests use a fake one; None goes back to Ollama from the environment)."""
    global _embedder
    _embedder = embedder
    _query_vectors.clear()


def query_vector(query: str) -> list[float]:
    """The question's embedding, remembered for a while: the loop asks the wiki twice about the same question (does it hold a passage?
    then the real lookup), and an embedding costs about 2 s on a CPU."""
    emb = embedder()
    key = (id(emb), query)
    if key not in _query_vectors:
        if len(_query_vectors) >= 64:
            _query_vectors.clear()
        _query_vectors[key] = emb.embed([query], query=True)[0]
    return _query_vectors[key]


def embedder() -> Any:
    global _embedder
    if _embedder is None:
        _embedder = OllamaEmbedder(OLLAMA_URL, EMBED_MODEL)
    return _embedder


def wiki_loaded(graph: Graph) -> bool:
    """True when the store has wiki chunks (scripts/build-wiki was run). The tool is only offered to the model then."""
    try:
        return bool(graph.read("MATCH (c:WikiChunk) RETURN c.id AS id LIMIT 1"))
    except Exception:  # noqa: BLE001 - an old store with no such label or index: no wiki
        return False


def query_words(text: str) -> list[str]:
    """The words worth a full-text match: lower case, no stopwords, no characters that mean something to the search syntax."""
    seen: list[str] = []
    for w in WORD.findall(text.lower()):
        w = w.strip("'")
        if w and w not in STOPWORDS and w not in seen:
            seen.append(w)
    return seen


def stem(word: str) -> str:
    """A crude stem for matching a question's words against passage words: no common ending, no final e, no doubled last letter
    (digging and dig, mining and mine, tame and taming meet), first six letters."""
    for suffix in ("ing", "ed", "es", "s", "ly"):
        if word.endswith(suffix) and len(word) - len(suffix) >= 3:
            word = word[: -len(suffix)]
            break
    if word.endswith("e") and len(word) > 3:
        word = word[:-1]
    if len(word) > 3 and word[-1] == word[-2]:
        word = word[:-1]
    return word[:6]


def coverage(words: list[str], text: str) -> float:
    """The share of `words` (from query_words) that appear in `text`, by stem. 1.0 when there are no words to check."""
    if not words:
        return 1.0
    present = {stem(t) for t in WORD.findall(text.lower())}
    return sum(1 for w in words if stem(w) in present) / len(words)


def fuse(vector_ids: list[str], text_ids: list[str], k: int = RRF_K) -> list[tuple[str, float]]:
    """Reciprocal rank fusion of two ranked id lists: [(id, score)], best first. An id in both lists beats one in a single list."""
    scores: dict[str, float] = {}
    for ranking in (vector_ids, text_ids):
        for rank, ident in enumerate(ranking, 1):
            scores[ident] = scores.get(ident, 0.0) + 1.0 / (k + rank)
    return sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))


def candidates(graph: Graph, query: str, limit: int = CANDIDATES) -> list[dict]:
    """Chunks for a query, best first, each with `vector` (cosine score or None when only the text search found it),
    `viaText` (the full-text search found it too) and `fused` (the reciprocal rank fusion score)."""
    vec = query_vector(query)
    by_vector = graph.read(
        f"MATCH (c:WikiChunk) SEARCH c IN (VECTOR INDEX {VECTOR_INDEX} FOR $q LIMIT {int(limit)}) SCORE AS score "
        "RETURN c.id AS id, c.pageTitle AS page, c.path AS path, c.url AS url, c.text AS text, score", q=vec)
    words = query_words(query)
    by_text: list[dict] = []
    if words:
        by_text = graph.read(
            f"MATCH (c:WikiChunk) SEARCH c IN (FULLTEXT INDEX {TEXT_INDEX} FOR $q LIMIT {int(limit)}) SCORE AS score "
            "RETURN c.id AS id, c.pageTitle AS page, c.path AS path, c.url AS url, c.text AS text, score", q=" ".join(words))
    rows = {r["id"]: {**r, "vector": r["score"], "viaText": False} for r in by_vector}
    for r in by_text:
        if r["id"] in rows:
            rows[r["id"]]["viaText"] = True
        else:
            rows[r["id"]] = {**r, "vector": None, "viaText": True}
    out = []
    for ident, fused in fuse([r["id"] for r in by_vector], [r["id"] for r in by_text]):
        row = dict(rows[ident])
        row.pop("score", None)
        row["fused"] = round(fused, 5)
        out.append(row)
    return out


# The loop makes a wiki lookup itself when the model gives up (agent/loop.py). That must be much stricter than the tool, which the model
# chooses to call: "Teleport me to my base." and "What is in my inventory?" both got passages that passed the tool's filters, and a lookup
# the model did not ask for sent it off answering from them. Measured 2026-11-25: questions the wiki answers had 3 to 12 "strong" passages
# (not weak, and at least this share of the question's key words); the questions it must not answer had 0 or 1.
LOOKUP_MIN_STRONG = 2
LOOKUP_COVERAGE = 0.67


def confident(graph: Graph, question: str) -> bool:
    """Is the wiki sure enough about this question for the loop to look it up unasked?"""
    words = query_words(question)
    if not words:
        return False
    strong = [r for r in candidates(graph, question[:300])
              if r["vector"] is not None and r["vector"] >= WEAK_BELOW and coverage(words, r["path"] + " " + r["text"]) >= LOOKUP_COVERAGE]
    return len(strong) >= LOOKUP_MIN_STRONG


def tool_search_wiki(graph: Graph, args: dict) -> dict:
    """search_wiki: the passages of the wiki that best answer a question, with where each came from."""
    query = str(args.get("query") or args.get("name") or "").strip()
    if not query:
        return {"error": "Give the words of the question to look up.", "type": "bad_argument"}
    found = candidates(graph, query[:300])
    words = query_words(query)
    scored = [(coverage(words, r["path"] + " " + r["text"]), n, r) for n, r in enumerate(found)
              if r["vector"] is not None and r["vector"] >= HARD_FLOOR]
    # Fusion order, with a small bonus for holding more of the question's words: the intro of the hunger page outranked the section that says
    # what saturation is, and the result budget (which drops passages from the end) then cut the answer out. Only a bonus: sorting by
    # coverage first lifted passages that merely repeat the words over the one that answers.
    ranked = sorted((s for s in scored if s[0] >= MIN_COVERAGE), key=lambda s: (-(s[2]["fused"] + COVERAGE_BONUS * s[0]), s[1]))
    kept = [r for _, _, r in ranked][:RETURN]
    if not kept:
        return {"query": query, "hits": [], "note": "Nothing in the wiki pages I have is about this. Say you could not find it."}
    hits = []
    for r in kept:
        hit = {"page": r["page"], "section": r["path"].split(" > ", 1)[1] if " > " in r["path"] else r["page"], "url": r["url"], "text": r["text"]}
        if r["vector"] < WEAK_BELOW:
            hit["weak"] = True
        hits.append(hit)
    return {"query": query, "source": LICENCE, "hits": hits,
            "note": ("Passages from community-written wiki pages. Answer only from them, in your own short words, and name the page "
                     "(for example 'the wiki's Mining tutorial'). A hit marked weak may not answer the question: skip it if it does not. "
                     "For recipes, drops, spawns and ore heights the game-data tools are right and the wiki may differ.")}
