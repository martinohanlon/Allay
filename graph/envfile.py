"""Reads the project's `.env` file (KEY=value lines) into the environment, so every entry point is configured the same way.

No dependency: the format is the plain subset (comments with #, optional quotes, optional `export `). A variable that is already set in
the environment wins over the file, so `$env:ALLAY_MODEL = "qwen3:8b"` for one run still works. Set ALLAY_ENV_FILE to use another file, or
ALLAY_NO_ENV_FILE=1 to ignore it (the tests do).
"""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def parse(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].lstrip()
        key, sep, value = line.partition("=")
        key, value = key.strip(), value.strip()
        if not sep or not key:
            continue
        if value[:1] in ("'", '"') and value.find(value[0], 1) > 0:
            value = value[1:value.find(value[0], 1)]            # quoted: up to the closing quote; a comment after it is dropped
        else:
            value = value.split(" #", 1)[0].rstrip()          # a trailing comment on an unquoted value
        out[key] = value
    return out


def load(path: Path | None = None) -> list[str]:
    """Put the file's variables in os.environ (never replacing one that is set). Returns the names it set."""
    if os.environ.get("ALLAY_NO_ENV_FILE", "").lower() in ("1", "true", "yes"):
        return []
    path = Path(path or os.environ.get("ALLAY_ENV_FILE") or ROOT / ".env")
    try:
        values = parse(path.read_text(encoding="utf-8-sig"))
    except OSError:
        return []
    set_now = [k for k, v in values.items() if k not in os.environ]
    for k in set_now:
        os.environ[k] = values[k]
    return set_now


load()


def data_dir() -> Path:
    """Where the store, traces, eval results and the wiki cache live: ALLAY_DATA_DIR, else data/ in the project."""
    return Path(os.environ.get("ALLAY_DATA_DIR") or ROOT / "data")
