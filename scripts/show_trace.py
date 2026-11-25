"""Show the agent's decision traces (data/traces.jsonl) in a readable form.

    python scripts/show_trace.py                   # the last question: what the agent knew, each tool call, the answer
    python scripts/show_trace.py --results         # also the text each tool returned to the model (what it actually read)
    python scripts/show_trace.py --last 5          # the last five
    python scripts/show_trace.py --list            # one line per question, all of them
    python scripts/show_trace.py --id 40ce72       # one request (the start of its id is enough)
    python scripts/show_trace.py --file data/traces-dev.jsonl
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agent.config import Settings  # noqa: E402
from agent.traceview import format_entry, read_entries, select, summary_line  # noqa: E402


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(errors="replace")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--file", type=Path, help="default: ALLAY_TRACE, else data/traces.jsonl")
    ap.add_argument("--id", help="show the request with this id (a prefix is enough)")
    ap.add_argument("--last", type=int, default=1, help="how many of the latest entries (default 1)")
    ap.add_argument("--list", action="store_true", help="one line per entry")
    ap.add_argument("--results", action="store_true", help="include each tool's result text")
    a = ap.parse_args()

    path = a.file or Settings.from_env().trace
    if path is None:
        sys.exit("Traces are turned off (ALLAY_TRACE=off).")
    if not path.exists():
        sys.exit(f"No trace file at {path}. Ask the agent something first.")
    entries = read_entries(path)
    if a.list:
        print("\n".join(summary_line(e) for e in entries) or "(no entries)")
        return 0
    chosen = select(entries, a.id, a.last)
    if not chosen:
        sys.exit(f"No entry for id {a.id}." if a.id else "The trace file is empty.")
    print("\n\n".join(format_entry(e, a.results) for e in chosen))
    return 0


if __name__ == "__main__":
    sys.exit(main())
