"""The agent loop: model call -> tool calls -> model call ... -> answer. No framework.

Each question gets a bounded number of model calls (`max_turns`); the last one is not allowed to use tools, so the model must answer.
Every tool call is recorded as a Step; the steps, token counts and timing are the decision trace, appended to a JSON-lines file.
The loop is shaped after MineCorp's (agent/minecorp_agent/agent.py), with Ollama in place of OpenAI.
"""
from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any

from . import live
from .budget import classify, fit, without_private
from .config import Settings
from .graph import Graph
from .names import GameWords
from .ollama import Ollama
from .prompt import NUDGE, NUDGE_AFTER_FIND, NUDGE_WIKI, SYSTEM_PROMPT
from .sources import merge_sources, sources_for
from .tools import TOOLS, TOOLS_BY_NAME
from .wiki import confident, wiki_loaded

# An answer that gives up: "could not find", "I only help with Minecraft", "no information"...
UNANSWERED = re.compile(r"could not find|couldn't find|can't find|cannot find|not find|no information|only help|don't know|do not know|unable to|not sure", re.I)

log = logging.getLogger("allay.agent")

MAX_ANSWER_CHARS = 700    # chat is not the place for essays
FALLBACK = "Sorry, I could not work out an answer to that. Try asking in a different way."
ERROR_ANSWER = "Sorry, something went wrong on my side and I could not get an answer. Please try again in a moment."


@dataclass
class Step:
    turn: int
    tool: str
    args: dict
    ms: int
    result_chars: int
    error: str | None = None
    result: str | None = None         # the text the model was given (only when settings.trace_results; see ALLAY_TRACE_RESULTS)
    sources: list = field(default_factory=list)   # what this call gives the explain book (sources.py), from the tool's own output


@dataclass
class Result:
    answer: str
    status: str                       # ok, turn_limit or error
    model: str
    ms: int
    steps: list[Step] = field(default_factory=list)
    usage: dict = field(default_factory=dict)
    error: str | None = None

    @property
    def sources(self) -> list[dict]:
        """Where the answer's facts came from: every tool call's sources in order, each once (what /allay-explain shows)."""
        return merge_sources(*(s.sources for s in self.steps))


class Agent:
    """Answers one question at a time using the graph tools."""

    def __init__(self, settings: Settings, graph: Graph, llm: Any | None = None) -> None:
        self.settings = settings
        self.graph = graph
        self.llm = llm or Ollama(settings.ollama_url, settings.model, settings.num_ctx, settings.timeout, settings.max_tokens)
        self.has_wiki = has_wiki = wiki_loaded(graph) if any(t.needs_wiki for t in TOOLS) else False
        self.tool_specs = [t.spec() for t in TOOLS if has_wiki or not t.needs_wiki]      # a tool that cannot work is not shown to the model
        self.nudge_text = NUDGE + (NUDGE_WIKI if has_wiki else "")
        self.game_words = GameWords(graph)

    def run(self, question: str, request_id: str = "", player: str | None = None) -> Result:
        """Answer a question. Never raises: failures become a friendly answer and a trace entry.

        `player` is the uuid of whoever asked, taken from the request. Tools that are about the player (my_state, the
        player-aware route) get it as `_player`; the model cannot choose or change it."""
        started = time.monotonic()
        steps: list[Step] = []
        usage = {"model_calls": 0, "prompt_tokens": 0, "eval_tokens": 0, "prompt_ms": 0, "eval_ms": 0}
        messages: list[dict] = [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": question}]
        answer, status, error = "", "ok", None
        nudged = False
        try:
            for turn in range(1, self.settings.max_turns + 1):
                last = turn == self.settings.max_turns
                reply = self.llm.chat(messages, None if last else self.tool_specs)
                usage["model_calls"] += 1
                for key in ("prompt_tokens", "eval_tokens", "prompt_ms", "eval_ms"):
                    usage[key] += reply.get(key, 0)
                msg = reply["message"]
                calls = msg.get("tool_calls") or []
                content = msg.get("content") or ""
                if not calls and not nudged and not last and self.settings.nudge and self._wants_wiki(question, steps, content):
                    # The model gave up, or refused a Minecraft question, and the wiki holds a relevant passage. The 4B model ignored a
                    # reminder to call search_wiki (it claimed the wiki had nothing without looking), so the loop makes the call itself
                    # and shows the model the result as if it had asked.
                    nudged = usage["nudged"] = usage["wikiLookup"] = True
                    text, step = self._run_tool(turn, "search_wiki", {"query": question}, player)
                    steps.append(step)
                    messages += [{"role": "assistant", "content": "", "tool_calls": [{"function": {"name": "search_wiki", "arguments": {"query": question}}}]},
                                 {"role": "tool", "tool_name": "search_wiki", "content": text}]
                    continue
                nudge = self._nudge(question, steps, content) if not calls and not nudged and not last and self.settings.nudge else None
                if nudge:
                    # a game question answered from memory, or given up on: the small model sometimes skips the tools (or stops after find,
                    # which only gives a name), refuses a Minecraft question as off-topic, or says it could not find what the wiki holds
                    nudged = usage["nudged"] = True
                    messages += [{"role": "assistant", "content": msg.get("content") or ""}, {"role": "user", "content": nudge}]
                    continue
                if not calls or last:
                    answer = (msg.get("content") or "").strip()
                    if not answer and calls:
                        status = "turn_limit"
                    break
                messages.append({"role": "assistant", "content": msg.get("content") or "", "tool_calls": calls})
                for call in calls:
                    fn = call.get("function", {})
                    text, step = self._run_tool(turn, fn.get("name", ""), fn.get("arguments"), player)
                    steps.append(step)
                    messages.append({"role": "tool", "tool_name": fn.get("name", ""), "content": text})
            else:
                status = "turn_limit"
        except Exception as exc:  # Ollama down, model missing, timeout...
            log.exception("agent failed for request %s", request_id)
            status, error = "error", f"{type(exc).__name__}: {exc}"

        result = Result(answer=ERROR_ANSWER if status == "error" else self._tidy(answer) or FALLBACK, status=status,
                        model=self.settings.model, ms=int((time.monotonic() - started) * 1000), steps=steps, usage=usage, error=error)
        self._write_trace(question, request_id, result, player)
        return result

    # ------------------------------------------------------------------ internals

    def _wants_wiki(self, question: str, steps: list[Step], content: str) -> bool:
        """Should the loop look in the wiki for this question itself? Only with a wiki loaded, no wiki search yet, and the wiki holding a
        relevant passage (the tool's own floor and word check: one embedding, about 2 s), so a question that is really off-topic ("who won
        the world cup") keeps its refusal.

        It must not steer a data question to the wiki ("what do I need to mine obsidian?" regressed that way), so with no tool used yet it
        applies only when the question names no item, mob, block or biome; one that does gets the general reminder in `_nudge`, which lists
        both kinds of tool. After a data tool was tried and the model gave up, the wiki is a fair second place to look either way."""
        if not self.has_wiki or any(s.tool == "search_wiki" for s in steps):
            return False
        gave_up = bool(steps) and bool(UNANSWERED.search(content))
        if not (gave_up or (not steps and not self.game_words.mentions(question, data_only=True))):
            return False
        return self._wiki_knows(question)

    def _nudge(self, question: str, steps: list[Step], content: str) -> str | None:
        """The one reminder to send when the model answered without a tool call, or None: a question that names a game thing, answered with
        no tool (or after only `find`, which gives a name), must be answered from the tools."""
        if {s.tool for s in steps} <= {"find"} and self.game_words.mentions(question):
            return NUDGE_AFTER_FIND if steps else self.nudge_text
        return None

    def _wiki_knows(self, question: str) -> bool:
        try:
            return confident(self.graph, question)
        except Exception:  # noqa: BLE001 - the embedding service being down is not a reason to fail
            return False

    def _run_tool(self, turn: int, name: str, args: Any, player: str | None = None) -> tuple[str, Step]:
        """Run one tool call; always returns text for the model and a Step for the trace."""
        started = time.monotonic()
        tool = TOOLS_BY_NAME.get(name)
        error = None
        sources: list = []
        if isinstance(args, str):                       # some models send the arguments as a JSON string
            try:
                args = json.loads(args or "{}")
            except json.JSONDecodeError:
                args = {}
        args = {k: v for k, v in args.items() if not str(k).startswith("_")} if isinstance(args, dict) else {}   # no private keys from the model
        try:
            if tool is None:
                raise ValueError(f"unknown tool {name}")
            output = fit(tool.fn(self.graph, {**args, "_player": player} if player else args), tool.budget)   # the trace keeps args without it
            try:
                sources = sources_for(name, args, output)          # from what the tool returned, private keys included, before the model's copy drops them
            except Exception:  # noqa: BLE001 - the book is a nicety: it must never cost the player an answer
                log.warning("could not work out the sources of %s", name, exc_info=True)
        except Exception as exc:
            log.warning("tool %s failed: %s", name, exc)
            error = f"{type(exc).__name__}: {exc}"
            kind, message = classify(exc)
            output = {"error": message, "type": kind}
        text = json.dumps(without_private(output), separators=(",", ":"))
        return text, Step(turn=turn, tool=name, args=args, ms=int((time.monotonic() - started) * 1000), result_chars=len(text), error=error,
                          result=text if self.settings.trace_results else None, sources=sources)

    @staticmethod
    def _tidy(text: str) -> str:
        """Strip markdown the chat cannot show, and cap the length."""
        text = text.replace("**", "").replace("__", "").replace("`", "")
        text = text.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
        text = re.sub(r"(?m)^\s*#+\s*", "", text)
        text = re.sub(r"(?m)^\s*[*•]\s+", "- ", text)
        text = text.strip()
        return text if len(text) <= MAX_ANSWER_CHARS else text[:MAX_ANSWER_CHARS].rstrip() + "..."

    def _state_for_trace(self, player: str | None) -> dict | None:
        """What the agent knew about the player when it answered, compact: the inventory as {item: count}. Never raises."""
        if not player:
            return None
        try:
            state = live.view(self.graph, player)
        except Exception as exc:  # noqa: BLE001 - a trace is a diary, not a reason to fail
            return {"error": f"{type(exc).__name__}: {exc}"}
        if state is None:
            return {"known": False}
        state["inventory"] = {s["item"]: s["count"] for s in state["inventory"]}
        return state

    def _write_trace(self, question: str, request_id: str, r: Result, player: str | None = None) -> None:
        """Append the decision trace as one JSON line. A failure to write must never fail the answer."""
        if not self.settings.trace:
            return
        try:
            self.settings.trace.parent.mkdir(parents=True, exist_ok=True)
            entry = {"requestId": request_id, "at": datetime.now(timezone.utc).isoformat(), "question": question, "answer": r.answer,
                     "status": r.status, "model": r.model, "ms": r.ms, "usage": r.usage, "error": r.error,
                     "player": player, "state": self._state_for_trace(player),
                     "steps": [asdict(s) for s in r.steps]}
            with self.settings.trace.open("a", encoding="utf-8") as f:
                f.write(json.dumps(entry) + "\n")
        except OSError as exc:
            log.warning("could not write trace: %s", exc)
