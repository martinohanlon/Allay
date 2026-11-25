"""Spike: speed and tool-calling reliability of local models through Ollama.

Run: .venv\\Scripts\\python.exe spike\\model_smoke.py qwen3:4b [qwen3:8b ...]
Measures (CPU, so slow is expected):
  - generation speed (tokens/s) and prompt speed on a plain answer
  - tool choice: 6 questions x REPEATS runs; right tool + right argument?
  - time to a final answer after a tool result is fed back (the full round trip)
Embeddings: python spike\\model_smoke.py --embed nomic-embed-text
"""
import json
import statistics
import sys
import time

import httpx

BASE = "http://localhost:11434"
REPEATS = 3

TOOLS = [
    {"type": "function", "function": {
        "name": "find", "description": "Look up the exact name of an item, mob, block or biome from a rough name.",
        "parameters": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}}},
    {"type": "function", "function": {
        "name": "get_recipes", "description": "How an item is crafted or smelted: ingredients and the station.",
        "parameters": {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]}}},
    {"type": "function", "function": {
        "name": "where_to_find", "description": "Where something is found: blocks to mine and heights, mobs to kill, biomes.",
        "parameters": {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]}}},
    {"type": "function", "function": {
        "name": "my_state", "description": "The asking player's inventory and surroundings right now.",
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {
        "name": "search_wiki", "description": "Search wiki passages for how a mechanic works. Not for recipes, drops or places.",
        "parameters": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}}},
]

SYSTEM = ("You are a Minecraft helper. Answer in at most 4 short lines of plain text. "
          "Use the tools for facts; never guess.")

# (question, expected tool, substring expected in the arguments or None)
CASES = [
    ("How do I craft a furnace?", "get_recipes", "furnace"),
    ("Where do I find diamonds?", "where_to_find", "diamond"),
    ("What do I have in my inventory?", "my_state", None),
    ("How does the hunger bar work?", "search_wiki", "hunger"),
    ("What is the recipe for an iron pickaxe?", "get_recipes", "pickaxe"),
    ("Where can I find creepers?", "where_to_find", "creeper"),
]


def chat(model, messages, tools=None, think=False):
    body = {"model": model, "messages": messages, "stream": False, "think": think,
            "options": {"temperature": 0, "num_ctx": 4096}}
    if tools:
        body["tools"] = tools
    t0 = time.time()
    r = httpx.post(f"{BASE}/api/chat", json=body, timeout=600)
    r.raise_for_status()
    d = r.json()
    d["_wall"] = time.time() - t0
    return d


def tps(d):
    ec, ed = d.get("eval_count", 0), d.get("eval_duration", 1)
    pc, pd = d.get("prompt_eval_count", 0), d.get("prompt_eval_duration", 1)
    return ec / (ed / 1e9) if ed else 0, pc / (pd / 1e9) if pd else 0


def run_model(model):
    print(f"\n=== {model}")
    # warm-up (load into memory) so load time does not pollute the numbers
    t0 = time.time()
    chat(model, [{"role": "user", "content": "hi"}])
    print(f"load+first reply: {time.time() - t0:.1f}s")

    d = chat(model, [{"role": "system", "content": SYSTEM},
                     {"role": "user", "content": "In three short lines, why do creepers explode?"}])
    g, p = tps(d)
    print(f"plain answer: {d['eval_count']} tokens, generation {g:.1f} tok/s, prompt {p:.0f} tok/s, wall {d['_wall']:.1f}s")

    ok_tool = ok_arg = total = 0
    walls = []
    for q, want, arg in CASES:
        for _ in range(REPEATS):
            total += 1
            d = chat(model, [{"role": "system", "content": SYSTEM}, {"role": "user", "content": q}], TOOLS)
            walls.append(d["_wall"])
            calls = d["message"].get("tool_calls") or []
            if calls and calls[0]["function"]["name"] == want:
                ok_tool += 1
                a = json.dumps(calls[0]["function"].get("arguments", {})).lower()
                if arg is None or arg in a:
                    ok_arg += 1
    print(f"tool choice: right tool {ok_tool}/{total}, right tool and argument {ok_arg}/{total}; "
          f"median time to tool call {statistics.median(walls):.1f}s")

    # full round trip: question -> tool call -> tool result -> final answer
    result = json.dumps({"name": "Furnace", "recipes": [{"station": "Crafting Table", "ingredients": {"Cobblestone": 8}}]})
    msgs = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": "How do I craft a furnace?"}]
    t0 = time.time()
    d1 = chat(model, msgs, TOOLS)
    calls = d1["message"].get("tool_calls") or []
    if not calls:
        print("round trip: no tool call made")
        return
    msgs += [d1["message"], {"role": "tool", "tool_name": calls[0]["function"]["name"], "content": result}]
    d2 = chat(model, msgs, TOOLS)
    print(f"round trip: {time.time() - t0:.1f}s total; answer: {d2['message']['content'].strip()[:200]!r}")


def run_embed(model):
    print(f"\n=== embeddings {model}")
    texts = ["How do I craft a furnace?", "Iron ore is found underground between y -64 and 72."] * 8
    t0 = time.time()
    r = httpx.post(f"{BASE}/api/embed", json={"model": model, "input": texts}, timeout=300)
    r.raise_for_status()
    v = r.json()["embeddings"]
    print(f"{len(texts)} texts in {time.time() - t0:.2f}s, dimensions {len(v[0])}")


if __name__ == "__main__":
    args = sys.argv[1:]
    if args and args[0] == "--embed":
        for m in args[1:]:
            run_embed(m)
    else:
        for m in args:
            run_model(m)
