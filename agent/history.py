"""What each player has asked Allay recently, so `/allay-explain` can show how the answers were made.

Ported from MineCorp (agent/minecorp_agent/history.py), without the conversation timestamps. The service keeps it, not the plugin: it
already knows the player (the uuid on every request) and the page layout is then written once. In memory, bounded, and lost when the
service restarts (owner's decision 2026-11-25: that is enough).
"""
from __future__ import annotations

import threading
from collections import OrderedDict, deque
from dataclasses import dataclass

MAX_EXCHANGES = 5            # per player
MAX_PLAYERS = 500            # players remembered at once; the longest-quiet one is forgotten first


@dataclass(frozen=True)
class Exchange:
    """One question, the answer the player was shown (one entry per line), and where its facts came from."""
    question: str
    lines: tuple[str, ...]
    sources: tuple[dict, ...]


class History:
    """Each player's last few exchanges. Safe to share between threads (the service answers several players at once)."""

    def __init__(self, limit: int = MAX_EXCHANGES, max_players: int = MAX_PLAYERS) -> None:
        self._limit, self._max_players = limit, max_players
        self._players: OrderedDict[str, deque[Exchange]] = OrderedDict()
        self._lock = threading.Lock()

    def add(self, player: str, exchange: Exchange) -> None:
        with self._lock:
            items = self._players.setdefault(player, deque(maxlen=self._limit))
            items.append(exchange)
            self._players.move_to_end(player)
            while len(self._players) > self._max_players:
                self._players.popitem(last=False)

    def recent(self, player: str) -> list[Exchange]:
        """The player's last exchanges, oldest first (as a notebook reads); empty for a player not seen. A copy."""
        with self._lock:
            return list(self._players.get(player, ()))

    def forget(self, player: str) -> None:
        with self._lock:
            self._players.pop(player, None)
