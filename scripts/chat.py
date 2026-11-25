"""A terminal stand-in for the Minecraft plugin: ask the agent questions without a server.

    python scripts/chat.py                       # interactive
    python scripts/chat.py "how do I make a furnace?"   # one question, then exit
    python scripts/chat.py --trace               # also show each tool call, its time and the model's token counts
    python scripts/chat.py --state examples/player-iron.json   # play a player: the snapshot is saved before each question, as the plugin does

Interactive commands: /trace (toggle the tool-call view), /model NAME (switch model), /quit.
Settings come from ALLAY_* environment variables (see agent/config.py); --model and --store override them.
The store can be open in one process only: stop `relate serve` first.
"""
import argparse
import dataclasses
import json
import re
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agent import live  # noqa: E402
from agent.config import Settings  # noqa: E402
from agent.graph import Graph  # noqa: E402
from agent.loop import Agent  # noqa: E402

CHAT_LINES = 6
CHAT_WIDTH = 100


def style_problems(answer: str) -> list[str]:
    """Things that would look wrong in Minecraft chat (the plugin shows plain text, a line at a time)."""
    out = []
    lines = [line for line in answer.splitlines() if line.strip()]
    if len(lines) > CHAT_LINES:
        out.append(f"{len(lines)} lines (more than {CHAT_LINES})")
    if any(len(line) > CHAT_WIDTH for line in lines):
        out.append(f"a line over {CHAT_WIDTH} characters")
    if re.search(r"\*\*|^#|\|---|`", answer, re.M):
        out.append("markdown")
    return out


def show(result, trace: bool) -> None:
    if trace:
        for s in result.steps:
            flag = f"  ERROR {s.error}" if s.error else ""
            print(f"  [tool] {s.tool}({s.args}) {s.ms} ms, {s.result_chars} chars{flag}")
        u = result.usage
        print(f"  [model] {u['model_calls']} calls, {u['prompt_tokens']} prompt tokens ({u['prompt_ms'] / 1000:.1f} s), "
              f"{u['eval_tokens']} generated ({u['eval_ms'] / 1000:.1f} s)")
    print(result.answer)
    problems = style_problems(result.answer)
    note = f"  ({result.ms / 1000:.1f} s, {len(result.steps)} tool calls, {result.status}"
    print(note + (f"; style: {', '.join(problems)}" if problems else "") + ")")


STUB_PLAYER = "00000000-0000-0000-0000-000000000001"


def ask(agent: Agent, graph: Graph, question: str, state_file: Path | None) -> object:
    """Do what the plugin does: save the player's snapshot, then ask for that player. The file is read for every question,
    so you can edit the inventory between questions."""
    player = None
    if state_file:
        try:
            snap = live.parse_snapshot({**json.loads(state_file.read_text(encoding="utf-8")), "uuid": STUB_PLAYER})
        except (OSError, ValueError) as exc:
            sys.exit(f"Cannot use {state_file}: {exc}")
        live.save(graph, snap)
        player = snap.uuid
    return agent.run(question, uuid.uuid4().hex[:8], player=player)


def main() -> int:
    for stream in (sys.stdout, sys.stderr):       # the Windows console is cp1252: an arrow or accent in an answer must not crash the chat
        stream.reconfigure(errors="replace")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("question", nargs="*", help="ask one question and exit")
    ap.add_argument("--trace", action="store_true")
    ap.add_argument("--model")
    ap.add_argument("--store", type=Path)
    ap.add_argument("--state", type=Path, help="a JSON file with the player's snapshot (see examples/); read again for every question")
    a = ap.parse_args()

    settings = Settings.from_env()
    if a.model:
        settings = dataclasses.replace(settings, model=a.model)
    if a.store:
        settings = dataclasses.replace(settings, store=a.store)
    if not settings.store.exists():
        sys.exit(f"No store at {settings.store}. Build it first: scripts/build-graph")
    try:
        graph = Graph(settings.store)
    except Exception as exc:  # noqa: BLE001
        if "storage locked" in str(exc):
            sys.exit(f"{settings.store} is open in another process (the agent service or `relate serve`). Stop it and try again.")
        raise
    agent = Agent(settings, graph)
    trace = a.trace
    try:
        if a.question:
            show(ask(agent, graph, " ".join(a.question), a.state), trace)
            return 0
        print(f"Allay chat. Model {settings.model}. Ask about recipes, mining, drops and spawns. /quit to leave.")
        while True:
            try:
                q = input("\n> ").strip()
            except (EOFError, KeyboardInterrupt):
                print()
                return 0
            if not q:
                continue
            if q in ("/quit", "/exit"):
                return 0
            if q == "/trace":
                trace = not trace
                print(f"tool-call view {'on' if trace else 'off'}")
                continue
            if q.startswith("/model"):
                name = q[6:].strip()
                if name:
                    settings = dataclasses.replace(settings, model=name)
                    agent = Agent(settings, graph)
                print(f"model {settings.model}")
                continue
            show(ask(agent, graph, q, a.state), trace)
    finally:
        graph.close()


if __name__ == "__main__":
    sys.exit(main())
