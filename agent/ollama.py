"""A small Ollama chat client with tool calling (https://github.com/ollama/ollama/blob/main/docs/api.md).

One call: `chat(messages, tools)` returns the model's message and how long it took. Temperature is 0 so the same question gives
the same tool choices, and thinking is switched off: it costs hundreds of tokens, which is far too slow on a CPU.
"""
from __future__ import annotations

import httpx


class Ollama:
    def __init__(self, url: str, model: str, num_ctx: int = 4096, timeout: float = 300.0, max_tokens: int = 350) -> None:
        self.model = model
        self.num_ctx = num_ctx
        self.max_tokens = max_tokens          # a chat answer is a few short lines; this stops a model that rambles or loops
        self._client = httpx.Client(base_url=url, timeout=timeout)

    def chat(self, messages: list[dict], tools: list[dict] | None = None) -> dict:
        """Returns {"message": {...}, "prompt_tokens", "eval_tokens", "prompt_ms", "eval_ms"}."""
        body = {"model": self.model, "messages": messages, "stream": False, "think": False, "keep_alive": "30m",
                "options": {"temperature": 0, "num_ctx": self.num_ctx, "num_predict": self.max_tokens}}
        if tools:
            body["tools"] = tools
        r = self._client.post("/api/chat", json=body)
        if r.status_code == 404:
            raise ConnectionError(f"Ollama does not have the model '{self.model}'. Run: ollama pull {self.model}")
        r.raise_for_status()
        d = r.json()
        return {"message": d["message"], "prompt_tokens": d.get("prompt_eval_count", 0), "eval_tokens": d.get("eval_count", 0),
                "prompt_ms": int(d.get("prompt_eval_duration", 0) / 1e6), "eval_ms": int(d.get("eval_duration", 0) / 1e6)}

    def close(self) -> None:
        self._client.close()
