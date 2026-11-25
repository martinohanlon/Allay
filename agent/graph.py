"""The graph, as the tools see it: `graph.read(cypher, **params)` returns a list of dicts.

Relate connections belong to the thread that opened them (using one from another thread raises WrongThread), and a
store file can be open in one process only. So the store is opened on ONE dedicated worker thread, and every query
from any thread (the HTTP service, the chat loop, tests) is run there, one at a time. `read` and `write` are the same
call; the two names say what the caller means.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import relate


class Graph:
    def __init__(self, path: str | Path) -> None:
        self.path = str(path)
        self._db = None
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="relate")
        try:
            self._pool.submit(self._open).result()
        except Exception:
            self._pool.shutdown(wait=False)
            raise

    # runs on the worker thread --------------------------------------------------
    def _open(self) -> None:
        self._db = relate.connect(self.path)

    def _run(self, query: str, params: dict) -> list[dict]:
        return [dict(row) for row in self._db.execute(query, params or None)]

    def _close(self) -> None:
        if self._db is not None:
            self._db.close()
            self._db = None

    # any thread --------------------------------------------------------------
    def read(self, query: str, **params) -> list[dict]:
        return self._pool.submit(self._run, query, params).result()

    write = read

    def close(self) -> None:
        self._pool.submit(self._close).result()
        self._pool.shutdown(wait=True)

    def __enter__(self) -> "Graph":
        return self

    def __exit__(self, *exc) -> None:
        self.close()
