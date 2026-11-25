"""Run the eval questions against one or more local models, with and without the graph, and print the comparison.

    python -m evals.run_evals                                  # default model, both arms, 1 repeat
    python -m evals.run_evals --models qwen3:4b-instruct-2507-q4_K_M qwen3:8b --repeats 2
    python -m evals.run_evals --arms graph --only recipe,where    # question types or ids (comma separated)
    python -m evals.run_evals --list                           # the questions and their golds, no model calls
    python -m evals.run_evals --report data/evals/20261124-1200.json    # print a saved run again

Arms: `graph` is the agent with its tools; `bare` is the same model, same chat style, no tools (what it knows from training).
Scoring is deterministic (evals/questions.py), so a run costs only the model's time: expect about 10 to 20 seconds per question on a CPU.
Each result is saved to data/evals/ as it is produced, so an interrupted run keeps what it did.
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from dataclasses import replace
from datetime import datetime
from pathlib import Path

from agent.config import DATA, ROOT, Settings
from agent.graph import Graph
from agent.loop import Agent
from agent.ollama import Ollama
from evals.questions import Question, build_questions, score

BARE_PROMPT = ("You are Allay, a small helper, talking to a player in Minecraft chat (vanilla Java Edition). Answer from your own knowledge; "
               "if you do not know, say you could not find it rather than guessing. You cannot see the player's inventory or the world and cannot "
               "take actions. If the question is not about Minecraft, say in one line that you only help with Minecraft.\n"
               "Style: plain text, no markdown, at most 5 short lines.")
OUT_DIR = DATA / "evals"


def run_bare(llm: Ollama, text: str) -> dict:
    started = time.monotonic()
    reply = llm.chat([{"role": "system", "content": BARE_PROMPT}, {"role": "user", "content": text}])
    answer = Agent._tidy((reply["message"].get("content") or "").strip())
    return {"answer": answer, "ms": int((time.monotonic() - started) * 1000), "tools": [], "status": "ok",
            "prompt_tokens": reply["prompt_tokens"], "eval_tokens": reply["eval_tokens"]}


def run_graph(agent: Agent, text: str) -> dict:
    r = agent.run(text)
    return {"answer": r.answer, "ms": r.ms, "tools": [s.tool for s in r.steps], "status": r.status,
            "prompt_tokens": r.usage["prompt_tokens"], "eval_tokens": r.usage["eval_tokens"], "error": r.error}


def select(questions: list[Question], only: str | None) -> list[Question]:
    if not only:
        return questions
    wanted = {w.strip() for w in only.split(",") if w.strip()}
    return [q for q in questions if q.type in wanted or q.id in wanted]


def report(results: list[dict], questions: dict[str, Question]) -> str:
    lines = []
    keys = sorted({(r["model"], r["arm"]) for r in results})
    lines.append(f"{'model':34s} {'arm':6s} {'right':>9s} {'tool ok':>8s} {'median s':>9s} {'tools/q':>8s} {'tokens/q':>9s}")
    for model, arm in keys:
        rs = [r for r in results if r["model"] == model and r["arm"] == arm]
        right = sum(r["correct"] for r in rs)
        expecting = [r for r in rs if questions[r["id"]].tools]
        tool_ok = sum(1 for r in expecting if r["tools"] and r["tools"][0] in questions[r["id"]].tools)
        tool_text = f"{tool_ok}/{len(expecting)}" if arm == "graph" else "-"
        median = statistics.median(r["ms"] for r in rs) / 1000
        tools = statistics.mean(len(r["tools"]) for r in rs)
        tokens = statistics.mean(r["prompt_tokens"] + r["eval_tokens"] for r in rs)
        lines.append(f"{model:34s} {arm:6s} {f'{right}/{len(rs)}':>9s} {tool_text:>8s} {median:9.1f} {tools:8.1f} {tokens:9.0f}")
    lines.append("")
    types = sorted({q.type for q in questions.values()})
    lines.append("right answers by question type:")
    lines.append(f"{'type':10s} " + " ".join(f"{m.split(':')[-1][:14] + '/' + a:>20s}" for m, a in keys))
    for t in types:
        cells = []
        for model, arm in keys:
            rs = [r for r in results if r["model"] == model and r["arm"] == arm and questions[r["id"]].type == t]
            cells.append(f"{sum(r['correct'] for r in rs)}/{len(rs)}".rjust(20))
        lines.append(f"{t:10s} " + " ".join(cells))
    wrong = [r for r in results if not r["correct"] and r["arm"] == "graph"]
    if wrong:
        lines.append("")
        lines.append("graph-arm misses:")
        for r in wrong[:20]:
            lines.append(f"  [{r['model'].split(':')[-1][:12]}] {r['id']}: tools {r['tools']} -> {r['answer'][:140]!r}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--models", nargs="+", default=[Settings().model])
    ap.add_argument("--arms", default="graph,bare", help="graph, bare or both (comma separated)")
    ap.add_argument("--repeats", type=int, default=1)
    ap.add_argument("--only", help="question types or ids, comma separated")
    ap.add_argument("--store", type=Path, default=Settings.from_env().store, help="default: ALLAY_STORE, else data/world.rl")
    ap.add_argument("--list", action="store_true", help="show the questions and their golds, call no model")
    ap.add_argument("--report", type=Path, help="print the report of a saved run")
    a = ap.parse_args(argv)

    settings = replace(Settings.from_env(), store=a.store, trace=None)
    graph = Graph(settings.store)
    try:
        questions = select(build_questions(graph), a.only)
        by_id = {q.id: q for q in build_questions(graph)}
        if a.report:
            print(report(json.loads(a.report.read_text(encoding="utf-8"))["results"], by_id))
            return 0
        if a.list:
            for q in questions:
                print(f"{q.id:24s} {q.type:8s} {q.text}\n{'':33s}must {[g[:4] + (['...'] if len(g) > 4 else []) for g in q.must]}  tools {sorted(q.tools)}")
            print(f"\n{len(questions)} questions")
            return 0
        arms = [x.strip() for x in a.arms.split(",")]
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        out = OUT_DIR / f"{datetime.now():%Y%m%d-%H%M%S}.json"
        results: list[dict] = []
        total = len(a.models) * len(arms) * len(questions) * a.repeats
        done = 0
        for model in a.models:
            cfg = replace(settings, model=model)
            llm = Ollama(cfg.ollama_url, model, cfg.num_ctx, cfg.timeout, cfg.max_tokens)
            agent = Agent(cfg, graph, llm)
            for arm in arms:
                for q in questions:
                    for rep in range(a.repeats):
                        t0 = time.monotonic()
                        try:
                            run = run_graph(agent, q.text) if arm == "graph" else run_bare(llm, q.text)
                        except Exception as exc:  # noqa: BLE001  (a timeout on one question must not lose the rest of the run)
                            run = {"answer": "", "ms": int((time.monotonic() - t0) * 1000), "tools": [], "status": "error",
                                   "prompt_tokens": 0, "eval_tokens": 0, "error": f"{type(exc).__name__}: {exc}"}
                        ok = score(q, run["answer"])
                        results.append({"model": model, "arm": arm, "id": q.id, "rep": rep, "correct": ok, **run})
                        done += 1
                        print(f"[{done}/{total}] {model.split(':')[-1][:14]:14s} {arm:5s} {q.id:24s} {'ok  ' if ok else 'MISS'} {run['ms'] / 1000:5.1f}s {run['tools']}", flush=True)
                        out.write_text(json.dumps({"settings": {"models": a.models, "arms": arms, "repeats": a.repeats}, "results": results}, indent=1),
                                       encoding="utf-8")
            llm.close()
        print("\n" + report(results, by_id))
        print(f"\nsaved {out}")
    finally:
        graph.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
