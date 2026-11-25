"""Settings, from environment variables with defaults that work on a laptop with the models from scripts/models.txt."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from graph.envfile import ROOT, data_dir          # importing it reads .env into the environment (see .env.example)

DEFAULT_MODEL = "qwen3:4b-instruct-2507-q4_K_M"
DATA = data_dir()                                 # ALLAY_DATA_DIR


@dataclass(frozen=True)
class Settings:
    store: Path = DATA / "world.rl"                   # ALLAY_STORE
    ollama_url: str = "http://localhost:11434"        # ALLAY_OLLAMA_URL
    model: str = DEFAULT_MODEL                        # ALLAY_MODEL (for example qwen3:8b for the slower, stronger one)
    num_ctx: int = 4096                               # ALLAY_NUM_CTX: the model's context window; bigger is slower and uses more memory
    max_turns: int = 4                                # ALLAY_MAX_TURNS: model calls per question; the last one is not allowed to use tools
    max_tokens: int = 350                             # ALLAY_MAX_TOKENS: the most the model may generate in one call (stops runaway output)
    nudge: bool = True                                # ALLAY_NUDGE=0 turns off the one reminder to use a tool when a game question is answered without one
    timeout: float = 300.0                            # ALLAY_TIMEOUT: seconds for one model call
    trace: Path | None = DATA / "traces.jsonl"   # ALLAY_TRACE: where each question's decision trace goes ("off" turns it off)

    trace_results: bool = True                        # ALLAY_TRACE_RESULTS=0: leave the text of each tool result out of the trace (smaller file)
    host: str = "127.0.0.1"                          # ALLAY_HOST: the service listens on this machine only unless you change it
    port: int = 8765                                  # ALLAY_PORT
    secret: str = ""                                  # ALLAY_SECRET: shared with the plugin (X-Agent-Secret); the service will not start without one

    @classmethod
    def from_env(cls) -> "Settings":
        env = os.environ
        d = cls()
        return cls(
            store=Path(env.get("ALLAY_STORE", d.store)),
            ollama_url=env.get("ALLAY_OLLAMA_URL", d.ollama_url).rstrip("/"),
            model=env.get("ALLAY_MODEL", d.model),
            num_ctx=int(env.get("ALLAY_NUM_CTX", d.num_ctx)),
            max_turns=int(env.get("ALLAY_MAX_TURNS", d.max_turns)),
            max_tokens=int(env.get("ALLAY_MAX_TOKENS", d.max_tokens)),
            nudge=env.get("ALLAY_NUDGE", "1").lower() not in ("0", "false", "off", "no"),
            timeout=float(env.get("ALLAY_TIMEOUT", d.timeout)),
            trace_results=env.get("ALLAY_TRACE_RESULTS", "1").lower() not in ("0", "false", "off", "no"),
            host=env.get("ALLAY_HOST", d.host),
            port=int(env.get("ALLAY_PORT", d.port)),
            secret=env.get("ALLAY_SECRET", d.secret),
            trace=d.trace if "ALLAY_TRACE" not in env else (None if env["ALLAY_TRACE"].lower() in ("", "off", "none") else Path(env["ALLAY_TRACE"])),
        )
