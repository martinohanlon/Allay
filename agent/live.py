"""The live-state graph: what the asking player has and where they are, written from the snapshot the plugin sends with each question.

(:Player {uuid, name, dimension, x, y, z, health, food, holding, updatedAt})
   -[:HOLDS {count}]-> (:Item)        replaced on every snapshot
   -[:IN_BIOME]-> (:Biome)            replaced on every snapshot

The player always comes from the request (the plugin knows who typed the command), never from the model's tool arguments.
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass, field

from .graph import Graph

UUID = re.compile(r"^[0-9a-fA-F-]{32,36}$")
MAX_STACKS = 200           # a player has 41 slots; anything near this is a broken client
MAX_COUNT = 100_000


@dataclass
class Snapshot:
    uuid: str
    name: str
    inventory: dict[str, int]          # item id -> total count (stacks merged)
    dimension: str | None = None
    biome: str | None = None
    x: float | None = None
    y: float | None = None
    z: float | None = None
    health: float | None = None
    food: int | None = None
    holding: str | None = None         # item id in the main hand
    extra: dict = field(default_factory=dict)


def _number(value, low: float, high: float) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if low <= value <= high else None


def parse_snapshot(data: object) -> Snapshot:
    """Check a snapshot from the plugin. Raises ValueError with a short message when it is unusable."""
    if not isinstance(data, dict):
        raise ValueError("state must be an object")
    uuid = str(data.get("uuid") or "")
    if not UUID.match(uuid):
        raise ValueError("state.uuid is not a UUID")
    stacks = data.get("inventory") or []
    if not isinstance(stacks, list) or len(stacks) > MAX_STACKS:
        raise ValueError("state.inventory must be a list of at most %d stacks" % MAX_STACKS)
    inventory: dict[str, int] = {}
    for stack in stacks:
        if not isinstance(stack, dict) or not isinstance(stack.get("id"), str):
            raise ValueError("each inventory entry needs an id")
        count = stack.get("count")
        if isinstance(count, bool) or not isinstance(count, int) or not 1 <= count <= MAX_COUNT:
            raise ValueError("each inventory entry needs a count from 1 to %d" % MAX_COUNT)
        inventory[stack["id"]] = inventory.get(stack["id"], 0) + count
    text = lambda key, limit=64: (str(data[key])[:limit] if isinstance(data.get(key), str) else None)  # noqa: E731
    food = _number(data.get("food"), 0, 20)
    return Snapshot(
        uuid=uuid.lower(), name=text("name", 32) or "player", inventory=inventory,
        dimension=text("dimension"), biome=text("biome"),
        x=_number(data.get("x"), -3e7, 3e7), y=_number(data.get("y"), -2048, 2048), z=_number(data.get("z"), -3e7, 3e7),
        health=_number(data.get("health"), 0, 1024), food=None if food is None else int(food), holding=text("holding"))


def save(graph: Graph, snap: Snapshot) -> dict:
    """Replace this player's state. Returns {'items': n, 'unknown': [ids not in the game data]}."""
    now = int(time.time())
    graph.write("""
        MERGE (p:Player {uuid: $uuid})
        SET p.name = $name, p.dimension = $dimension, p.x = $x, p.y = $y, p.z = $z,
            p.health = $health, p.food = $food, p.holding = $holding, p.updatedAt = $now
        """, uuid=snap.uuid, name=snap.name, dimension=snap.dimension, x=snap.x, y=snap.y, z=snap.z,
        health=snap.health, food=snap.food, holding=snap.holding, now=now)
    graph.write("MATCH (:Player {uuid: $uuid})-[r:HOLDS|IN_BIOME]->() DELETE r", uuid=snap.uuid)
    known: set[str] = set()
    if snap.inventory:
        rows = [{"id": i, "count": c} for i, c in snap.inventory.items()]
        known = {r["id"] for r in graph.write("""
            UNWIND $rows AS row
            MATCH (p:Player {uuid: $uuid}), (i:Item {id: row.id})
            CREATE (p)-[:HOLDS {count: row.count}]->(i)
            RETURN i.id AS id
            """, uuid=snap.uuid, rows=rows)}
    if snap.biome:
        graph.write("MATCH (p:Player {uuid: $uuid}), (b:Biome {id: $biome}) CREATE (p)-[:IN_BIOME]->(b)", uuid=snap.uuid, biome=snap.biome)
    return {"items": len(known), "unknown": sorted(set(snap.inventory) - known)}


def forget(graph: Graph, uuid: str) -> None:
    graph.write("MATCH (p:Player {uuid: $uuid}) DETACH DELETE p", uuid=uuid.lower())


def inventory(graph: Graph, uuid: str) -> dict[str, int]:
    """What the player holds, as item id -> count. Empty when nothing is known."""
    rows = graph.read("MATCH (:Player {uuid: $uuid})-[h:HOLDS]->(i:Item) RETURN i.id AS id, h.count AS count", uuid=uuid.lower())
    return {r["id"]: r["count"] for r in rows}


def held_in_class(graph: Graph, uuid: str, class_id: str) -> list[dict]:
    """The items the player holds that belong to a category (any planks, any stone crafting material), most first."""
    return graph.read("""
        MATCH (:Player {uuid: $uuid})-[h:HOLDS]->(i:Item)<-[:INCLUDES*]-(:ItemClass {id: $cls})
        RETURN DISTINCT i.id AS id, i.name AS name, h.count AS count ORDER BY count DESC, name
        """, uuid=uuid.lower(), cls=class_id)


def view(graph: Graph, uuid: str) -> dict | None:
    """The player's state as the model should see it, or None when no snapshot was ever saved."""
    rows = graph.read("""
        MATCH (p:Player {uuid: $uuid})
        OPTIONAL MATCH (p)-[:IN_BIOME]->(b:Biome)
        RETURN p.name AS name, p.dimension AS dimension, p.x AS x, p.y AS y, p.z AS z, p.health AS health, p.food AS food,
               p.holding AS holding, p.updatedAt AS updatedAt, b.name AS biome
        """, uuid=uuid.lower())
    if not rows:
        return None
    p = rows[0]
    items = graph.read("""
        MATCH (:Player {uuid: $uuid})-[h:HOLDS]->(i:Item) RETURN i.name AS item, h.count AS count ORDER BY count DESC, item""", uuid=uuid.lower())
    out: dict = {"player": p["name"], "inventory": items}
    if not items:
        out["inventory"] = []
        out["note"] = "The inventory is empty."
    if p["dimension"]:
        out["dimension"] = p["dimension"].replace("minecraft:", "").replace("_", " ").title()
    if p["biome"]:
        out["biome"] = p["biome"]
    if p["x"] is not None and p["y"] is not None and p["z"] is not None:
        out["position"] = {"x": round(p["x"]), "y": round(p["y"]), "z": round(p["z"])}
    if p["health"] is not None:
        out["health"] = round(p["health"], 1)
    if p["food"] is not None:
        out["food"] = p["food"]
    if p["holding"]:
        held = graph.read("MATCH (i:Item {id: $id}) RETURN i.name AS name", id=p["holding"])
        out["holding"] = held[0]["name"] if held else p["holding"]
    if p["updatedAt"]:
        out["secondsAgo"] = max(0, int(time.time()) - int(p["updatedAt"]))
    return out


def tool_my_state(graph: Graph, args: dict) -> dict:
    """my_state: the asking player's inventory and position. The player is injected by the loop (`_player`), not chosen by the model."""
    uuid = args.get("_player")
    if not uuid:
        return {"error": "No player is attached to this question, so there is no state to read.", "type": "unavailable"}
    state = view(graph, uuid)
    if state is None:
        return {"error": "The server has not sent this player's state, so I cannot see their inventory.", "type": "unavailable"}
    return state
