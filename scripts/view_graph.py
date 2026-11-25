"""Render a Cypher result from the Relate graph as an interactive HTML page and open it.

    python scripts/view_graph.py                                  # the default: how an iron pickaxe is made
    python scripts/view_graph.py "MATCH p = (b:Biome {name:'Desert'})-[:SPAWNS]->(:Mob) RETURN p"
    python scripts/view_graph.py --store data/world.rl --out data/view.html --no-open "MATCH ... RETURN a, r, b"

The query must RETURN nodes, relationships or paths (not just properties). Uses relate.viz (neo4j-viz).
The store can be opened by one process at a time, so stop the agent first.
"""
import argparse
import sys
import webbrowser
from pathlib import Path

import os

import relate
from relate.viz import to_visualization_graph

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from graph.envfile import data_dir  # noqa: E402  (also reads .env)

DEFAULT = """
MATCH p = (:Item {id:'minecraft:iron_pickaxe'})<-[:CREATES]-(:Recipe)-[:REQUIRES]->(:Item)<-[:CREATES]-(:Recipe)-[:REQUIRES]->(:Item)
RETURN p LIMIT 80
"""


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("query", nargs="?", default=DEFAULT)
    ap.add_argument("--store", type=Path, default=Path(os.environ.get("ALLAY_STORE") or data_dir() / "world.rl"))
    ap.add_argument("--out", type=Path, default=data_dir() / "view.html")
    ap.add_argument("--no-open", action="store_true")
    a = ap.parse_args()
    if not a.store.exists():
        sys.exit(f"No store at {a.store}. Build it first: python -m graph.build")

    try:
        db = relate.connect(str(a.store))
    except relate.OperationalError as e:
        if "storage locked" in str(e):
            sys.exit(f"{a.store} is open in another process. Relate allows one at a time: stop the agent or `relate serve`, "
                     "or view a read-only copy (copy the file first).")
        raise
    try:
        vg = to_visualization_graph(db.execute(a.query))
    finally:
        db.close()
    html = vg.render().data
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(html, encoding="utf-8")
    print(f"{len(vg.nodes)} nodes, {len(vg.relationships)} relationships -> {a.out}")
    if not a.no_open:
        webbrowser.open(a.out.resolve().as_uri())
    return 0


if __name__ == "__main__":
    sys.exit(main())
