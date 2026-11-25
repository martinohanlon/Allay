"""Ollama: is it there, which models does it have, pull the ones Allay needs. Uses Ollama's HTTP API so nothing depends on where the
`ollama` program was installed."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Callable

import httpx

from .serverinfo import InstallError

DOWNLOAD_PAGE = "https://ollama.com/download"


def full_name(model: str) -> str:
    """Ollama lists 'nomic-embed-text' as 'nomic-embed-text:latest'."""
    return model if ":" in model else f"{model}:latest"


def reachable(url: str, client: httpx.Client | None = None) -> bool:
    try:
        return (client or httpx).get(f"{url}/api/version", timeout=3.0).status_code == 200
    except httpx.HTTPError:
        return False


def local_models(url: str, client: httpx.Client | None = None) -> set[str]:
    r = (client or httpx).get(f"{url}/api/tags", timeout=10.0)
    r.raise_for_status()
    return {full_name(m["name"]) for m in r.json().get("models", [])}


def missing(wanted: list[str], have: set[str]) -> list[str]:
    seen: list[str] = []
    for m in wanted:
        if full_name(m) not in have and m not in seen:
            seen.append(m)
    return seen


def pull(url: str, model: str, say: Callable[[str], None] = print, client: httpx.Client | None = None) -> None:
    """Download a model, printing progress about every 10 percent of the largest layer."""
    last = 0
    with (client or httpx.Client(timeout=None)).stream("POST", f"{url}/api/pull", json={"model": model, "stream": True}) as r:
        if r.status_code != 200:
            raise InstallError(f"Ollama could not pull {model} (HTTP {r.status_code}). Is the name right? Try: ollama pull {model}")
        for line in r.iter_lines():
            if not line.strip():
                continue
            msg = json.loads(line)
            if msg.get("error"):
                raise InstallError(f"Ollama could not pull {model}: {msg['error']}")
            total, done = msg.get("total"), msg.get("completed")
            if total and done is not None and total > 50_000_000:         # the big layer, not the small config ones
                pct = int(100 * done / total)
                if pct >= last + 10:
                    last = pct - pct % 10
                    say(f"    {model}: {pct}% of {total / 1e9:.1f} GB")
            elif msg.get("status") == "success":
                say(f"    {model}: done")


def find_binary() -> str | None:
    found = shutil.which("ollama")
    if found:
        return found
    local = os.environ.get("LOCALAPPDATA")
    if local:
        p = Path(local) / "Programs" / "Ollama" / "ollama.exe"
        if p.exists():
            return str(p)
    return None


def start_server(url: str, binary: str, wait: float = 30.0) -> bool:
    """Start `ollama serve` in the background and wait for it to answer. Returns whether it did."""
    flags = {"creationflags": 0x00000008 | 0x08000000} if sys.platform == "win32" else {"start_new_session": True}   # detached, no window
    subprocess.Popen([binary, "serve"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **flags)
    deadline = time.time() + wait
    while time.time() < deadline:
        if reachable(url):
            return True
        time.sleep(1.0)
    return False


def total_ram_gb() -> float | None:
    """Installed memory in GB, or None when it cannot be found."""
    try:
        if sys.platform == "win32":
            import ctypes

            class Status(ctypes.Structure):
                _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong), ("total", ctypes.c_ulonglong), ("avail", ctypes.c_ulonglong),
                            ("pt", ctypes.c_ulonglong), ("pa", ctypes.c_ulonglong), ("vt", ctypes.c_ulonglong), ("va", ctypes.c_ulonglong),
                            ("ext", ctypes.c_ulonglong)]
            s = Status()
            s.length = ctypes.sizeof(Status)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(s))
            return s.total / 1e9
        if sys.platform == "darwin":
            return int(subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True, text=True, check=True).stdout) / 1e9
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemTotal:"):
                return int(line.split()[1]) * 1024 / 1e9
    except (OSError, ValueError, subprocess.SubprocessError, AttributeError):
        pass
    return None
