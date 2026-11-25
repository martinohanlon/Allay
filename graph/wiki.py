"""Build the lexical graph: a short list of Minecraft Wiki pages, split into sections and chunks with local embeddings.

    python -m graph.wiki                         # fetch the pages in graph/wiki_pages.txt, embed them, add them to data/world.rl
    python -m graph.wiki --dry-run               # fetch and chunk only; no embedding, nothing written
    python -m graph.wiki --refresh               # fetch the pages again (otherwise the local cache is used)

The text comes from https://minecraft.wiki, which is CC BY-NC-SA 3.0: it is fetched here, on your machine, into data/wiki-cache/
(git-ignored) and into your store. It is never committed or shipped. Every chunk keeps its page title, section path and URL so an
answer can say where it came from. Needs Ollama running with the embedding model (scripts/models.txt) and the store free
(Relate lets one process open it).

The parser and chunker are ported from MineCorp's loader/load_wiki.py, simplified: no link tracking (no MENTIONS job), and tokens are
estimated from words instead of tiktoken, because the embedding model is not an OpenAI one.

Graph written (replaces any earlier wiki in the store):
  (:WikiPage {url, title, revisionId, fetchedAt})-[:HAS_SECTION]->(:WikiSection {url, title, path, level, order})
  (:WikiSection)-[:HAS_CHUNK]->(:WikiChunk {id, text, path, pageTitle, url, index, tokens, embedding})
  (:WikiSection)-[:SUBSECTION_OF]->(:WikiSection)
  VECTOR INDEX wiki_chunk_embedding (cosine) and FULLTEXT INDEX wiki_text (chunk text and section path).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import sqlite3
import struct
import sys
import time
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import quote

import httpx
import relate

from graph.envfile import data_dir

ROOT = Path(__file__).resolve().parent.parent
WIKI_URL = "https://minecraft.wiki"
API_URL = f"{WIKI_URL}/api.php"
LICENCE = "Minecraft Wiki, CC BY-NC-SA 3.0"
# A generic client name on purpose: the wiki asks automated clients to identify themselves, and this says what the client is
# without naming a person or a project.
USER_AGENT = "LocalWikiLoader/0.1 (non-commercial; builds a private local index; fetches a handful of pages once)"
PAGES_FILE = Path(__file__).with_name("wiki_pages.txt")
DATA = data_dir()                                              # ALLAY_DATA_DIR
CACHE_DIR = Path(os.environ.get("ALLAY_WIKI_CACHE") or DATA / "wiki-cache")
DEFAULT_STORE = Path(os.environ.get("ALLAY_STORE") or DATA / "world.rl")
OLLAMA_URL = os.environ.get("ALLAY_OLLAMA_URL", "http://localhost:11434").rstrip("/")

EMBED_MODEL = os.environ.get("ALLAY_EMBED_MODEL", "nomic-embed-text")    # changing it needs build-wiki again (768 dimensions are assumed)
DOC_PREFIX, QUERY_PREFIX = "search_document: ", "search_query: "      # nomic-embed-text was trained with these task prefixes
CHUNK_TOKENS = 220           # a small model on a CPU reads slowly: short passages
OVERLAP_TOKENS = 30
EMBED_BATCH = 32
VECTOR_INDEX = "wiki_chunk_embedding"
TEXT_INDEX = "wiki_text"


class WikiError(RuntimeError):
    """The wiki did not return the page."""


# --------------------------------------------------------------------------- fetching

def page_url(title: str) -> str:
    """Canonical URL of a page: spaces become underscores and an apostrophe is written %27."""
    return f"{WIKI_URL}/w/" + quote(title.replace(" ", "_"), safe=":/(),!*")


def fetch_page(title: str, client: httpx.Client) -> dict:
    """Fetch a page through the MediaWiki API. Returns {title, revisionId, html}."""
    params = {"action": "parse", "page": title, "prop": "text|revid", "format": "json", "formatversion": "2",
              "redirects": "1", "disableeditsection": "1", "disabletoc": "1", "disablelimitreport": "1"}
    response = client.get(API_URL, params=params)
    response.raise_for_status()
    body = response.json()
    if "error" in body:
        raise WikiError(f"{title!r}: {body['error'].get('info', body['error'])}")
    parsed = body["parse"]
    return {"title": parsed["title"], "revisionId": parsed["revid"], "html": parsed["text"]}


def cached_page(title: str, cache: Path, refresh: bool, client: httpx.Client | None) -> tuple[dict, bool]:
    """The page from the local cache, or fetched and cached. Returns (page, fetched)."""
    cache.mkdir(parents=True, exist_ok=True)
    path = cache / (hashlib.sha1(title.encode("utf-8")).hexdigest()[:12] + ".json")
    if path.exists() and not refresh:
        return json.loads(path.read_text(encoding="utf-8")), False
    if client is None:
        raise WikiError(f"{title!r} is not cached and no client was given")
    page = fetch_page(title, client)
    page["fetchedAt"] = datetime.now(timezone.utc).isoformat()
    path.write_text(json.dumps(page), encoding="utf-8")
    return page, True


def read_page_list(path: Path = PAGES_FILE) -> list[str]:
    """Titles, one per line; blank lines and # comments are ignored."""
    titles = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.split(" #", 1)[0].strip() if not line.lstrip().startswith("#") else ""
        if line:
            titles.append(line.replace("_", " "))
    return titles


# --------------------------------------------------------------------------- HTML to sections

BLOCK_TAGS = {"p", "div", "li", "ul", "ol", "dl", "dt", "dd", "tr", "table", "blockquote", "pre", "figure",
              "figcaption", "caption", "section", "center", "details", "summary", "tbody", "thead"}
HEADING_TAGS = {"h2": 2, "h3": 3, "h4": 4, "h5": 5, "h6": 6}
VOID_TAGS = {"br", "img", "hr", "wbr", "input", "meta", "link", "source", "col", "area", "base", "embed", "param", "track"}
SKIP_TAGS = {"script", "style", "noscript", "template"}
SKIP_CLASSES = {"mw-editsection", "reference", "references", "mw-references-wrap", "toc", "navbox", "noprint",
                "mw-cite-backlink", "mw-empty-elt"}
SKIP_CLASS_PREFIXES = ("mcui", "invslot")      # recipe grids and item slots: pictures whose only text is stack counts
ZERO_WIDTH = re.compile("[​‌‍⁠﻿]")


def normalise_space(text: str) -> str:
    """Drop zero-width characters and collapse every run of whitespace (including non-breaking spaces) to one space."""
    return re.sub(r"\s+", " ", ZERO_WIDTH.sub("", text).replace("\xa0", " ")).strip()


def slug(title: str) -> str:
    return normalise_space(title).replace(" ", "_")


class _SectionParser(HTMLParser):
    """Walks parsed wiki HTML and collects, per heading, the text blocks under it.

    Paragraphs, list items and table rows each become one line (list items start with "- ", table cells are separated by " | ").
    Edit links, references, navigation boxes, scripts, styles and recipe pictures are left out.
    """

    def __init__(self, page_title: str):
        super().__init__(convert_charrefs=True)
        self.sections = [{"title": page_title, "level": 1, "anchor": "", "blocks": []}]
        self.current = self.sections[0]
        self.stack: list[tuple[str, bool]] = []       # (tag, started a skipped region)
        self.skip = 0
        self.buf: list[str] = []
        self.prefix = ""
        self.heading: dict | None = None

    def flush(self) -> None:
        text = normalise_space("".join(self.buf))
        self.buf = []
        if text:
            self.current["blocks"].append(self.prefix + text)
            self.prefix = ""

    def handle_starttag(self, tag, attrs):
        if tag in VOID_TAGS:
            if tag == "br" and not self.skip:
                (self.heading["parts"] if self.heading else self.buf).append(" ")
            return
        a = dict(attrs)
        classes = set((a.get("class") or "").split())
        hidden = "display:none" in (a.get("style") or "").replace(" ", "")
        picture = any(c.startswith(SKIP_CLASS_PREFIXES) for c in classes)
        starts_skip = not self.skip and (tag in SKIP_TAGS or bool(classes & SKIP_CLASSES) or picture or hidden)
        self.stack.append((tag, starts_skip))
        if starts_skip:
            self.skip += 1
        if self.skip:
            return
        if tag in HEADING_TAGS:
            self.flush()
            self.heading = {"level": HEADING_TAGS[tag], "anchor": a.get("id"), "parts": []}
        elif self.heading is not None:
            if a.get("id") and not self.heading["anchor"]:       # older markup: <h2><span class="mw-headline" id=...>
                self.heading["anchor"] = a["id"]
        elif tag in BLOCK_TAGS:
            self.flush()
            if tag == "li":
                self.prefix = "- "
        elif tag in ("td", "th") and "".join(self.buf).strip():
            self.buf.append(" | ")

    def handle_endtag(self, tag):
        if tag in VOID_TAGS or not any(t == tag for t, _ in self.stack):
            return
        while self.stack:
            top, starts_skip = self.stack.pop()
            if starts_skip:
                self.skip -= 1
            if top == tag:
                break
        if self.skip:
            return
        if tag in HEADING_TAGS and self.heading is not None:
            title = normalise_space("".join(self.heading["parts"]))
            if title:
                self.current = {"title": title, "level": self.heading["level"], "anchor": self.heading["anchor"] or slug(title), "blocks": []}
                self.sections.append(self.current)
            self.heading = None
        elif tag in BLOCK_TAGS:
            self.flush()
            if tag == "li":
                self.prefix = ""

    def handle_data(self, data):
        if self.skip:
            return
        (self.heading["parts"] if self.heading is not None else self.buf).append(data)

    def close(self):
        super().close()
        self.flush()


def parse_sections(html_text: str, page_title: str) -> list[dict]:
    """Split page HTML into sections in document order: [{title, level, anchor, blocks}]. The first is the intro."""
    parser = _SectionParser(page_title)
    parser.feed(html_text)
    parser.close()
    return parser.sections


def build_tree(raw: list[dict], page_title: str, url: str) -> list[dict]:
    """The flat list as a section tree: each has url (page URL plus #anchor), title, level, order, parent (url or None),
    path ("Page > Section > Subsection") and text. An intro with no text is dropped."""
    out: list[dict] = []
    stack: list[dict] = []
    seen: dict[str, int] = {}
    for section in raw:
        text = "\n".join(section["blocks"])
        if section["level"] == 1 and not text:
            continue
        anchor = section["anchor"]
        if anchor:                                           # MediaWiki makes repeated anchors unique with _2, _3...
            seen[anchor] = seen.get(anchor, 0) + 1
            if seen[anchor] > 1:
                anchor = f"{anchor}_{seen[anchor]}"
        node = {"url": f"{url}#{anchor}" if anchor else url, "title": section["title"], "level": section["level"],
                "order": len(out), "parent": None, "path": page_title, "text": text}
        if section["level"] > 1:
            while stack and stack[-1]["level"] >= section["level"]:
                stack.pop()
            if stack:
                node["parent"] = stack[-1]["url"]
            node["path"] = f"{stack[-1]['path'] if stack else page_title} > {section['title']}"
            stack.append(node)
        out.append(node)
    return out


# --------------------------------------------------------------------------- chunking

def count_tokens(text: str) -> int:
    """An estimate: about 1.35 tokens per word. Chunk sizes only need to be roughly right."""
    return math.ceil(len(text.split()) * 1.35)


SENTENCE_END = re.compile(r"""(?<=[.!?])\s+(?=[A-Z0-9"'(\[])""")


def split_units(text: str) -> list[tuple[str, str]]:
    """Cut text into sentences: [(separator before, sentence)]. The separator is a newline between lines."""
    units: list[tuple[str, str]] = []
    for line in text.split("\n"):
        line = line.strip()
        if not line:
            continue
        for i, sentence in enumerate(SENTENCE_END.split(line)):
            units.append(("" if not units else "\n" if i == 0 else " ", sentence))
    return units


def render(units: list[tuple[str, str]]) -> str:
    return "".join((sep if i else "") + text for i, (sep, text) in enumerate(units))


def split_long(text: str, size: int) -> list[str]:
    """Cut one over-long sentence at word boundaries into pieces of at most `size` tokens."""
    pieces: list[str] = []
    current: list[str] = []
    for word in text.split(" "):
        if current and count_tokens(" ".join(current + [word])) > size:
            pieces.append(" ".join(current))
            current = []
        current.append(word)
    if current:
        pieces.append(" ".join(current))
    return pieces


def overlap_tail(units: list[tuple[str, str]], overlap: int) -> list[tuple[str, str]]:
    """The end of a finished chunk to repeat at the start of the next: whole sentences up to `overlap` tokens."""
    tail: list[tuple[str, str]] = []
    for unit in reversed(units):
        if count_tokens(render([unit] + tail)) <= overlap:
            tail = [unit] + tail
        else:
            break
    return tail


def chunk_text(text: str, size: int = CHUNK_TOKENS, overlap: int = OVERLAP_TOKENS) -> list[str]:
    """Cut one section's text into chunks of at most `size` tokens (a section that fits is one chunk)."""
    units: list[tuple[str, str]] = []
    for sep, sentence in split_units(text):
        if count_tokens(sentence) > size:
            units += [(sep if i == 0 else " ", p) for i, p in enumerate(split_long(sentence, size))]
        else:
            units.append((sep, sentence))
    if not units:
        return []
    chunks: list[str] = []
    current: list[tuple[str, str]] = []
    for unit in units:
        if current and count_tokens(render(current + [unit])) > size:
            chunks.append(render(current))
            current = overlap_tail(current, overlap)
            while current and count_tokens(render(current + [unit])) > size:
                current = current[1:]                       # make room: give up the oldest overlap first
        current = current + [unit]
    chunks.append(render(current))
    return chunks


def build_page(page: dict, size: int = CHUNK_TOKENS, overlap: int = OVERLAP_TOKENS) -> dict:
    """A fetched page to rows: {page, sections, chunks}. A chunk's `embedText` is its section path plus its text, so a
    passage from "Mining > Diamonds" is about diamonds even if the word is not in the passage itself."""
    title = page["title"]
    url = page_url(title)
    sections = build_tree(parse_sections(page["html"], title), title, url)
    chunks: list[dict] = []
    for section in sections:
        for n, text in enumerate(chunk_text(section["text"], size, overlap)):
            chunks.append({"id": f"{section['url']}~{n}", "section": section["url"], "pageTitle": title, "path": section["path"],
                           "url": section["url"], "index": len(chunks), "text": text, "tokens": count_tokens(text),
                           "embedText": f"{section['path']}\n\n{text}"})
    return {"page": {"url": url, "title": title, "revisionId": page.get("revisionId"), "fetchedAt": page.get("fetchedAt")},
            "sections": sections, "chunks": chunks}


# --------------------------------------------------------------------------- embeddings

class OllamaEmbedder:
    """Embeds text with a local Ollama model. Documents and queries get nomic's task prefixes."""

    def __init__(self, url: str = "http://localhost:11434", model: str = EMBED_MODEL, timeout: float = 120.0):
        self.url, self.model, self.timeout = url.rstrip("/"), model, timeout

    def embed(self, texts: list[str], query: bool = False) -> list[list[float]]:
        prefix = QUERY_PREFIX if query else DOC_PREFIX
        r = httpx.post(f"{self.url}/api/embed", timeout=self.timeout,
                       json={"model": self.model, "input": [prefix + t for t in texts], "keep_alive": "30m"})
        r.raise_for_status()
        vectors = r.json()["embeddings"]
        if len(vectors) != len(texts):
            raise WikiError(f"asked for {len(texts)} embeddings, got {len(vectors)}")
        return vectors


class EmbeddingCache:
    """A local cache of {text hash: vector}, so rebuilding the graph does not embed the same text again."""

    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.execute("CREATE TABLE IF NOT EXISTS v (key TEXT PRIMARY KEY, vec BLOB)")

    @staticmethod
    def key(model: str, text: str) -> str:
        return hashlib.sha256(f"{model}\n{DOC_PREFIX}{text}".encode("utf-8")).hexdigest()

    def get(self, key: str) -> list[float] | None:
        row = self.db.execute("SELECT vec FROM v WHERE key = ?", (key,)).fetchone()
        return list(struct.unpack(f"{len(row[0]) // 4}f", row[0])) if row else None

    def put(self, key: str, vector: list[float]) -> None:
        self.db.execute("INSERT OR REPLACE INTO v VALUES (?, ?)", (key, struct.pack(f"{len(vector)}f", *vector)))

    def close(self) -> None:
        self.db.commit()
        self.db.close()


def embed_chunks(chunks: list[dict], embedder, cache: EmbeddingCache | None, model: str = EMBED_MODEL, batch: int = EMBED_BATCH) -> int:
    """Put an `embedding` on every chunk, from the cache where it can. Returns how many were embedded (not cached)."""
    todo = []
    for c in chunks:
        key = EmbeddingCache.key(model, c["embedText"]) if cache else None
        hit = cache.get(key) if cache else None
        if hit is not None:
            c["embedding"] = hit
        else:
            todo.append((c, key))
    for i in range(0, len(todo), batch):
        part = todo[i:i + batch]
        for (c, key), vector in zip(part, embedder.embed([c["embedText"] for c, _ in part])):
            c["embedding"] = vector
            if cache:
                cache.put(key, vector)
    return len(todo)


# --------------------------------------------------------------------------- writing

def write_store(db, pages: list[dict], dimensions: int) -> dict:
    """Replace the wiki in an open Relate connection with these built pages. Returns counts."""
    db.execute("MATCH (n:WikiChunk|WikiSection|WikiPage) DETACH DELETE n")
    for label, prop in (("WikiPage", "url"), ("WikiSection", "url"), ("WikiChunk", "id")):
        db.execute(f"CREATE CONSTRAINT {label.lower()}_{prop} IF NOT EXISTS FOR (n:{label}) REQUIRE n.{prop} IS UNIQUE")
    db.execute(f"CREATE VECTOR INDEX {VECTOR_INDEX} IF NOT EXISTS FOR (c:WikiChunk) ON (c.embedding) "
               f"OPTIONS {{indexConfig: {{`vector.dimensions`: {dimensions}, `vector.similarity_function`: 'cosine'}}}}")
    db.execute(f"CREATE FULLTEXT INDEX {TEXT_INDEX} IF NOT EXISTS FOR (c:WikiChunk) ON EACH [c.text, c.path]")
    counts = {"pages": 0, "sections": 0, "chunks": 0}
    for built in pages:
        p = built["page"]
        db.execute("CREATE (:WikiPage {url: $url, title: $title, revisionId: $rev, fetchedAt: $at, licence: $licence})",
                   {"url": p["url"], "title": p["title"], "rev": p["revisionId"], "at": p["fetchedAt"], "licence": LICENCE})
        rows = [{"url": s["url"], "title": s["title"], "path": s["path"], "level": s["level"], "order": s["order"],
                 "parent": s["parent"], "page": p["url"]} for s in built["sections"]]
        db.execute("UNWIND $rows AS r MATCH (p:WikiPage {url: r.page}) "
                   "CREATE (p)-[:HAS_SECTION]->(:WikiSection {url: r.url, title: r.title, path: r.path, level: r.level, order: r.order})", {"rows": rows})
        db.execute("UNWIND $rows AS r MATCH (s:WikiSection {url: r.url}), (up:WikiSection {url: r.parent}) CREATE (s)-[:SUBSECTION_OF]->(up)",
                   {"rows": [r for r in rows if r["parent"]]})
        chunks = [{k: c[k] for k in ("id", "section", "pageTitle", "path", "url", "index", "text", "tokens", "embedding")} for c in built["chunks"]]
        for i in range(0, len(chunks), 200):
            db.execute(f"UNWIND $rows AS r MATCH (s:WikiSection {{url: r.section}}) "
                       f"CREATE (s)-[:HAS_CHUNK]->(:WikiChunk {{id: r.id, text: r.text, path: r.path, pageTitle: r.pageTitle, url: r.url, "
                       f"index: r.index, tokens: r.tokens, embedding: vector(r.embedding, {dimensions}, FLOAT32)}})", {"rows": chunks[i:i + 200]})
        counts["pages"] += 1
        counts["sections"] += len(rows)
        counts["chunks"] += len(chunks)
    return counts


# --------------------------------------------------------------------------- command line

def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(errors="replace")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--store", type=Path, default=DEFAULT_STORE)
    ap.add_argument("--pages", type=Path, default=PAGES_FILE, help="a text file of page titles, one per line")
    ap.add_argument("--refresh", action="store_true", help="fetch the pages again instead of using the cache in data/wiki-cache")
    ap.add_argument("--dry-run", action="store_true", help="fetch and chunk, report, but embed and write nothing")
    ap.add_argument("--ollama", default=OLLAMA_URL)
    ap.add_argument("--model", default=EMBED_MODEL)
    a = ap.parse_args(argv)

    titles = read_page_list(a.pages)
    started = time.time()
    built, fetched = [], 0
    with httpx.Client(headers={"User-Agent": USER_AGENT}, timeout=30.0) as client:
        for title in titles:
            try:
                page, was_fetched = cached_page(title, CACHE_DIR / "pages", a.refresh, client)
            except (WikiError, httpx.HTTPError) as exc:
                print(f"  SKIPPED {title}: {exc}", file=sys.stderr)
                continue
            if was_fetched:
                fetched += 1
                time.sleep(1.0)                                       # be polite to the wiki
            b = build_page(page)
            built.append(b)
            print(f"  {b['page']['title']:<38} {len(b['sections']):>3} sections {len(b['chunks']):>4} chunks "
                  f"{sum(c['tokens'] for c in b['chunks']):>6} tokens {'(fetched)' if was_fetched else '(cached)'}")
    chunks = [c for b in built for c in b["chunks"]]
    print(f"{len(built)} of {len(titles)} pages, {len(chunks)} chunks, {sum(c['tokens'] for c in chunks)} tokens ({fetched} fetched)")
    if not built:
        print("No pages. Check the network, or run again (pages already fetched are cached).", file=sys.stderr)
        return 1
    if a.dry_run:
        return 0

    from graph.build import refuse_if_open_elsewhere
    if not a.store.exists():
        print(f"No store at {a.store}. Run scripts/build-graph first.", file=sys.stderr)
        return 2
    refuse_if_open_elsewhere(a.store)
    embedder = OllamaEmbedder(a.ollama, a.model)
    cache = EmbeddingCache(CACHE_DIR / "embeddings.sqlite")
    try:
        embedded = embed_chunks(chunks, embedder, cache, a.model)
    except (httpx.HTTPError, WikiError) as exc:
        print(f"Embedding failed: {exc}\nIs Ollama running with `{a.model}`? (scripts/check-models)", file=sys.stderr)
        return 1
    finally:
        cache.close()
    dims = len(chunks[0]["embedding"])
    db = relate.connect(str(a.store))
    try:
        counts = write_store(db, built, dims)
    finally:
        db.close()
    print(f"wrote {counts['pages']} pages, {counts['sections']} sections, {counts['chunks']} chunks ({dims} dimensions; "
          f"{embedded} embedded, {len(chunks) - embedded} from cache) to {a.store} in {time.time() - started:.0f} s")
    print(f"Source: {LICENCE}. Page text stays on this machine; it is not committed or shipped.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
