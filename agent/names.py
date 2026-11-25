"""Finding things by name: one search over every kind of named node.

Candidates come from the full-text index `names` (made by graph.build): the words as written, as a prefix (so "pick" finds a
pickaxe) and with typo tolerance (so "creepers" or "dimond" still find something). A fixed ranking then orders them: id, exact name,
name starts with the text, name contains it, all the words, some of the words, and last the typo matches. A match that is only a
typo is shown only when nothing else matched. Ported from MineCorp (agent/minecorp_agent/names.py); the ranking moved from Cypher
to Python and the lookup uses Relate's SEARCH clause.
"""
from __future__ import annotations

import difflib
import re

from .graph import Graph

INDEX = "names"

# the label that says what a node is, most specific first
KINDS = (("ItemClass", "category"), ("MobClass", "mob class"), ("BiomeClass", "biome class"),
         ("Item", "item"), ("Mob", "mob"), ("Block", "block"), ("Biome", "biome"), ("Structure", "structure"))
KIND_NAMES = tuple(k for _, k in KINDS)

_LUCENE_SPECIAL = re.compile(r'([+\-!(){}\[\]^"~*?:\\/&|])')


def lucene_words(text: str) -> list[str]:
    """The words of a search text, safe to put in a Lucene query (no operators, no wildcards)."""
    cleaned = _LUCENE_SPECIAL.sub(" ", text.replace("_", " ").replace("#", " "))
    return [w for w in cleaned.lower().split() if w and w not in ("and", "or", "not")]


def lucene_query(words: list[str]) -> str:
    """Each word as written, as a prefix and (from four letters) with typo tolerance, joined by OR."""
    parts = []
    for w in words:
        parts += [w, f"{w}*"]
        if len(w) >= 4:
            parts.append(f"{w}~")
    return " OR ".join(parts)


class GameWords:
    """Does a text mention a game thing? The words of every item, mob, block, biome and structure name, loaded once.

    Used to catch a small model that answers a game question from memory (or wrongly says it only helps with Minecraft): a question
    that names a game thing must be answered from the tools. A word counts if it is one of those words (singular or plural) or a close
    misspelling of one (from five letters: "furnce" is close to "furnace"). Words of fewer than four letters never count."""

    COMMON = {"base", "with", "from", "that", "this", "have", "make", "what", "where", "when", "your", "into", "head", "type", "mining"}   # also in names, but ordinary English

    def __init__(self, graph: Graph) -> None:
        self._graph = graph
        self._words: set[str] | None = None
        self._list: list[str] = []

    WIKI_GENERIC = {"tutorial", "guide", "tips", "tricks", "management", "beginner", "gathering"}   # in wiki page titles, but not about the game

    def _load(self) -> None:
        rows = self._graph.read("MATCH (n) WHERE n:Item OR n:Mob OR n:Block OR n:Biome OR n:Structure RETURN DISTINCT n.name AS n")
        self._data_words = {w for r in rows if r["n"] for w in re.findall(r"[a-z]+", r["n"].lower()) if len(w) >= 4} - self.COMMON
        self._data_list = sorted(self._data_words)
        self._words = set(self._data_words)
        self._words.add("minecraft")                       # a question that says so is about the game (and is not a reason to say "I only help with Minecraft")
        try:                                               # the topics of the loaded wiki pages (hunger, shelters, trading...) are game words too
            pages = self._graph.read("MATCH (p:WikiPage) RETURN p.title AS t")
        except Exception:  # noqa: BLE001 - a store without a wiki
            pages = []
        self._words |= {w for r in pages if r["t"] for w in re.findall(r"[a-z]+", r["t"].lower()) if len(w) >= 4} - self.WIKI_GENERIC - self.COMMON
        self._list = sorted(self._words)

    def mentions(self, text: str, data_only: bool = False) -> bool:
        """True if the text names a game thing. `data_only` counts only the names in the game data (items, mobs, blocks, biomes,
        structures), not the word "minecraft" or the topics of the wiki pages: it asks "can a data tool answer about this thing?"."""
        if self._words is None:
            self._load()
        words, ordered = (self._data_words, self._data_list) if data_only else (self._words, self._list)
        for w in re.findall(r"[a-z]+", text.lower()):
            if len(w) < 4:
                continue
            if w in words or w.rstrip("s") in words:
                return True
            if not data_only and len(w) >= 5 and difflib.get_close_matches(w, ordered, n=1, cutoff=0.82):   # typo tolerance: not for the exact "names a thing" test
                return True
        return False


def kind_of_labels(labels: list[str]) -> str | None:
    return next((k for label, k in KINDS if label in labels), None)


def search_names(graph: Graph, text: str, kinds: tuple[str, ...] | None = None, limit: int = 10, _retry: bool = False) -> list[dict]:
    """Things whose name matches the text, best first. Each row has id, name, kind, options, rank and isCategory.

    `kinds` limits the search to those kinds (from KIND_NAMES). Rank 0 is an id, 1 an exact name, 2 a name starting with the text,
    3 a name containing it, 4 all the words, 5 some of the words, 6 a typo match.
    """
    t = " ".join(re.sub(r"^\s*#?minecraft:", "", text.lower()).replace("_", " ").split())
    words = lucene_words(t)
    if not words:
        return []
    slug = "_".join(words)
    ids = [slug, f"minecraft:{slug}", f"#minecraft:{slug}"]
    found = graph.read(
        "MATCH (n) SEARCH n IN (FULLTEXT INDEX names FOR $q LIMIT 200) SCORE AS score "
        "RETURN n.id AS id, n.name AS name, labels(n) AS labels, n.size AS options",
        q=lucene_query(words))
    found += graph.read("MATCH (n) WHERE n.id IN $ids RETURN n.id AS id, n.name AS name, labels(n) AS labels, n.size AS options", ids=ids)
    need = min(2, len(words))
    seen: dict[tuple[str, str], dict] = {}
    for r in found:
        kind = kind_of_labels(r["labels"])            # a Recipe or an Action with the same id is not a thing to find
        if kind is None or (kinds and kind not in kinds) or r["name"] is None:
            continue
        lname = r["name"].lower()
        hits = sum(1 for w in words if w in lname or w in r["id"])
        if r["id"] in ids:
            rank = 0
        elif lname == t:
            rank = 1
        elif lname.startswith(t):
            rank = 2
        elif t in lname:
            rank = 3
        elif hits == len(words):
            rank = 4
        elif hits >= need:
            rank = 5
        else:
            rank = 6
        row = {"id": r["id"], "name": r["name"], "kind": kind, "options": r["options"], "rank": rank,
               "isCategory": kind == "category", "_hits": hits}
        key = (r["id"], kind)
        if key not in seen or rank < seen[key]["rank"]:
            seen[key] = row
    out = sorted(seen.values(), key=lambda r: (r["rank"], -r["_hits"], len(r["name"]), r["name"]))
    if any(r["rank"] <= 5 for r in out):
        out = [r for r in out if r["rank"] <= 5]
    elif not _retry:
        # "creepers" or "diamonds" matches only as a typo: a plural is the player's habit, not a different thing, so try the singular
        for strip in (1, 2):
            singular = " ".join(w[:-strip] if len(w) > 3 + strip and w.endswith("s" if strip == 1 else "es") else w for w in t.split())
            if singular != t:
                again = search_names(graph, singular, kinds, limit, _retry=True)
                if any(r["rank"] <= 5 for r in again):
                    return again
    for r in out:
        del r["_hits"]
    return out[:limit]
