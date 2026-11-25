"""Spike: where does the time go for one tool-calling turn? (thinking, prompt size, threads)

Run: .venv\\Scripts\\python.exe spike\\latency_probe.py qwen3:4b
"""
import sys

import httpx

sys.path.insert(0, __file__.rsplit("\\", 1)[0])
from model_smoke import BASE, SYSTEM, TOOLS  # noqa: E402


def call(model, system, q, think, tools=True, num_thread=None):
    opts = {"temperature": 0, "num_ctx": 4096}
    if num_thread:
        opts["num_thread"] = num_thread
    body = {"model": model, "stream": False, "think": think, "options": opts, "keep_alive": "30m",
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": q}]}
    if tools:
        body["tools"] = TOOLS
    d = httpx.post(f"{BASE}/api/chat", json=body, timeout=900).json()
    m = d["message"]
    print(f"  think={think!s:5} thread={num_thread} prompt_tokens={d['prompt_eval_count']:4d} "
          f"prompt={d['prompt_eval_duration']/1e9:5.1f}s gen_tokens={d['eval_count']:4d} "
          f"gen={d['eval_duration']/1e9:5.1f}s total={d['total_duration']/1e9:5.1f}s "
          f"thinking_field={bool(m.get('thinking'))} tool={[c['function']['name'] for c in m.get('tool_calls') or []]}")


if __name__ == "__main__":
    model = sys.argv[1]
    q = "How do I craft a furnace?"
    print(model, "- warm-up")
    call(model, SYSTEM, "hi", False, tools=False)
    print("tool turn, think flag:")
    call(model, SYSTEM, q, False)
    call(model, SYSTEM, q, True)
    print("tool turn, '/no_think' in system prompt:")
    call(model, SYSTEM + " /no_think", q, False)
    print("no tools (prompt size effect):")
    call(model, SYSTEM, q, False, tools=False)
    print("threads:")
    for n in (4, 8):
        call(model, SYSTEM + " /no_think", q, False, num_thread=n)
