"""Reads the decision-trace file (data/traces.jsonl) and lays entries out for a person. Used by scripts/show-trace."""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path


def read_entries(path: Path) -> list[dict]:
    """All entries, oldest first. A line that is not JSON (a half-written last line) is skipped."""
    entries = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            entries.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return entries


def select(entries: list[dict], request_id: str | None = None, last: int = 1) -> list[dict]:
    """The entry with this request id (a prefix is enough), or the last `last` entries."""
    if request_id:
        return [e for e in entries if str(e.get("requestId", "")).startswith(request_id)]
    return entries[-last:] if last > 0 else entries


def _clock(iso: str | None) -> str:
    try:
        return datetime.fromisoformat(iso).astimezone().strftime("%H:%M:%S")
    except (TypeError, ValueError):
        return "?"


def summary_line(e: dict) -> str:
    u = e.get("usage") or {}
    return (f"{_clock(e.get('at'))}  {e.get('requestId', '?'):<12}  {e.get('status', '?'):<10} {e.get('ms', 0) / 1000:5.1f} s  "
            f"{len(e.get('steps') or [])} tools  {u.get('prompt_tokens', 0)}+{u.get('eval_tokens', 0)} tokens  {e.get('question', '')[:60]}")


def format_state(state: dict | None) -> list[str]:
    if state is None:
        return ["  player: none (the question carried no player)"]
    if state.get("known") is False:
        return ["  player: no state was ever saved for them"]
    if "error" in state:
        return [f"  player: state could not be read ({state['error']})"]
    where = ", ".join(str(x) for x in (state.get("dimension"), state.get("biome")) if x)
    pos = state.get("position")
    head = f"  player: {state.get('player', '?')}" + (f" in {where}" if where else "") + (f" at {pos['x']} {pos['y']} {pos['z']}" if pos else "")
    inv = state.get("inventory") or {}
    items = ", ".join(f"{n} {name}" for name, n in inv.items()) or "nothing"
    held = f" (holding {state['holding']})" if state.get("holding") else ""
    return [head + held, f"  inventory: {items}"]


def format_entry(e: dict, results: bool = False, width: int = 1200) -> str:
    """One entry in full: the question, what the agent knew, each tool call, and the answer."""
    u = e.get("usage") or {}
    state = format_state(e["state"]) if "state" in e else ["  player: not recorded (written before traces held the player)"]
    lines = [summary_line(e), f"  Q: {e.get('question', '')}", *state]
    for s in e.get("steps") or []:
        err = f"  ERROR {s['error']}" if s.get("error") else ""
        lines.append(f"  [tool] {s.get('tool')}({json.dumps(s.get('args'))}) {s.get('ms')} ms, {s.get('result_chars')} chars{err}")
        if results:
            text = s.get("result")
            if text is None:
                lines.append("         (result not recorded: ALLAY_TRACE_RESULTS was off)")
            else:
                lines.append("         " + (text if len(text) <= width else text[:width] + f"... [{len(text) - width} more characters]"))
    lines.append(f"  [model] {u.get('model_calls', 0)} calls, {u.get('prompt_tokens', 0)} prompt tokens ({u.get('prompt_ms', 0) / 1000:.1f} s), "
                 f"{u.get('eval_tokens', 0)} generated ({u.get('eval_ms', 0) / 1000:.1f} s)" + ("  [nudged]" if u.get("nudged") else ""))
    if e.get("error"):
        lines.append(f"  error: {e['error']}")
    lines.append("  A: " + str(e.get("answer", "")).replace("\n", "\n     "))
    return "\n".join(lines)
