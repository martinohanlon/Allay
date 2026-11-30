"""The HTTP service the Paper plugin talks to: `POST /ask` with a question and a snapshot of the player.

The plugin captures the snapshot on the server's main thread when the player types the command, so the state is as fresh
as the question. The service writes it to the live-state graph, then runs the agent for that player. The player comes from
the request, never from the model.

Run: `python -m agent.service` (see scripts/start-agent). Needs ALLAY_SECRET; the plugin sends it as X-Agent-Secret.
"""
from __future__ import annotations

import hmac
import logging
import sys
import threading
import uuid as uuidlib

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

from . import live
from .book import build_book, empty_book
from .config import Settings
from .graph import Graph
from .history import Exchange, History
from .loop import Agent

log = logging.getLogger("allay.service")
MAX_QUESTION = 500


class Ask(BaseModel):
    playerUuid: str
    question: str = Field(min_length=1, max_length=MAX_QUESTION)
    state: dict | None = None            # the player's snapshot (see live.parse_snapshot); the plugin sends it with every question


class Answer(BaseModel):
    requestId: str
    answer: str
    status: str = "ok"
    sources: list[dict] = []            # where the facts came from (the plugin ignores it; /allay-explain shows it)


class Explain(BaseModel):
    playerUuid: str


def create_app(settings: Settings, graph: Graph, agent: Agent | None = None, history: History | None = None) -> FastAPI:
    agent = agent or Agent(settings, graph)
    history = history if history is not None else History()      # each player's last few exchanges, in memory
    app = FastAPI(title="Allay", docs_url=None, redoc_url=None)
    one_at_a_time = threading.Lock()     # one model on one CPU: two questions at once would both be slow

    def check(secret: str | None) -> None:
        if not settings.secret or not secret or not hmac.compare_digest(secret, settings.secret):
            raise HTTPException(status_code=401, detail="bad or missing secret")

    @app.get("/health")
    def health() -> dict:
        return {"ok": True, "model": settings.model}

    @app.post("/ask", response_model=Answer)
    def ask(body: Ask, x_agent_secret: str | None = Header(default=None)) -> Answer:
        check(x_agent_secret)
        try:
            # the snapshot is about the player who asked: its uuid is the request's, whatever the snapshot says
            snapshot = live.parse_snapshot({**(body.state or {}), "uuid": body.playerUuid})
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        player = snapshot.uuid
        request_id = uuidlib.uuid4().hex[:12]
        with one_at_a_time:
            if body.state is not None:
                try:
                    saved = live.save(graph, snapshot)
                    if saved["unknown"]:
                        log.info("request %s: ids not in the game data: %s", request_id, saved["unknown"])
                except Exception:        # a failed state write must not cost the player an answer
                    log.exception("request %s: could not save the player's state", request_id)
            result = agent.run(body.question, request_id, player=player)
        if result.status == "ok":                                   # only a good answer is remembered: a failure has nothing to explain
            history.add(player, Exchange(body.question, tuple(result.answer.splitlines()) or (result.answer,), tuple(result.sources)))
        return Answer(requestId=request_id, answer=result.answer, status=result.status, sources=result.sources)

    @app.post("/explain")
    def explain(body: Explain, x_agent_secret: str | None = Header(default=None)) -> dict:
        check(x_agent_secret)
        # the book is about the player who asks, whatever else the body says; only the player's own exchanges are ever returned
        return build_book(history.recent(body.playerUuid.strip().lower())) or empty_book()

    return app


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    settings = Settings.from_env()
    if not settings.secret:
        print("ALLAY_SECRET is not set. Set it (and the same value in the plugin's config.yml): scripts/start-agent creates one for you.", file=sys.stderr)
        return 2
    if not settings.store.exists():
        print(f"No graph at {settings.store}. Run scripts/build-graph first.", file=sys.stderr)
        return 2
    import uvicorn
    graph = Graph(settings.store)
    try:
        uvicorn.run(create_app(settings, graph), host=settings.host, port=settings.port, log_level="info")
    finally:
        graph.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
