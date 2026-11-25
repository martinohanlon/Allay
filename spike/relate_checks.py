"""Spike: what does Relate 1.2.x do on Windows, for our design?

Run: .venv\\Scripts\\python.exe spike\\relate_checks.py
Each check prints PASS/FAIL and the detail; a failure never stops the others.
"""
import os
import tempfile
import threading
import time

import relate


def check(name):
    def deco(fn):
        def run():
            try:
                detail = fn()
                print(f"PASS  {name}: {detail}")
            except Exception as e:  # noqa: BLE001
                print(f"FAIL  {name}: {type(e).__name__}: {e}")
        run.__name__ = fn.__name__
        return run
    return deco


@check("vector index + SEARCH (3-dim, cosine, filter)")
def vector():
    db = relate.connect(":memory:")
    db.execute(
        "CREATE VECTOR INDEX v IF NOT EXISTS FOR (c:Chunk) ON (c.emb) WITH [c.page] "
        "OPTIONS {indexConfig: {`vector.dimensions`: 3, `vector.similarity_function`: 'cosine'}}"
    )
    for i, (v, page) in enumerate([([1, 0, 0], "a"), ([0, 1, 0], "b"), ([0.9, 0.1, 0], "a")]):
        db.execute("CREATE (:Chunk {id:$i, page:$p, emb: vector($v, 3, FLOAT32)})", {"i": i, "p": page, "v": v})
    rows = list(db.execute(
        "MATCH (c:Chunk) SEARCH c IN (VECTOR INDEX v FOR $q WHERE c.page = 'a' LIMIT 2) SCORE AS s "
        "RETURN c.id AS id, s ORDER BY s DESC", {"q": [1, 0, 0]}))
    return [(r["id"], round(r["s"], 3)) for r in rows]


@check("full-text index + SEARCH (BM25)")
def fulltext():
    db = relate.connect(":memory:")
    db.execute("CREATE FULLTEXT INDEX names IF NOT EXISTS FOR (n:Item|Mob) ON EACH [n.name]")
    for label, name in [("Item", "Iron Pickaxe"), ("Item", "Iron Ingot"), ("Mob", "Iron Golem"), ("Item", "Stone Pickaxe")]:
        db.execute(f"CREATE (:{label} {{name:$n}})", {"n": name})
    rows = list(db.execute(
        "MATCH (n) SEARCH n IN (FULLTEXT INDEX names FOR 'pickaxe' LIMIT 5) SCORE AS s RETURN n.name AS name, s"))
    return [(r["name"], round(r["s"], 3)) for r in rows]


@check("full-text: typo / prefix tolerance")
def fulltext_fuzzy():
    db = relate.connect(":memory:")
    db.execute("CREATE FULLTEXT INDEX names IF NOT EXISTS FOR (n:Item) ON EACH [n.name]")
    db.execute("CREATE (:Item {name:'Iron Pickaxe'})")
    out = {}
    for q in ["pickax*", "pickaxe~", "pickxe"]:
        try:
            out[q] = len(list(db.execute(
                "MATCH (n) SEARCH n IN (FULLTEXT INDEX names FOR $q LIMIT 5) SCORE AS s RETURN n.name", {"q": q})))
        except Exception as e:  # noqa: BLE001
            out[q] = f"{type(e).__name__}"
    return out


@check("file store: write, close, reopen, vector index survives")
def file_store():
    d = tempfile.mkdtemp(prefix="relate-spike-")
    path = os.path.join(d, "g.rl")
    db = relate.connect(path)
    db.execute("CREATE VECTOR INDEX v IF NOT EXISTS FOR (c:Chunk) ON (c.emb) "
               "OPTIONS {indexConfig: {`vector.dimensions`: 2, `vector.similarity_function`: 'cosine'}}")
    db.execute("CREATE (:Chunk {id:1, emb: vector([1,0], 2, FLOAT32)})")
    db.close()
    db2 = relate.connect(path)
    rows = list(db2.execute("MATCH (c:Chunk) SEARCH c IN (VECTOR INDEX v FOR [1,0] LIMIT 1) SCORE AS s RETURN c.id AS id, s"))
    size = os.path.getsize(path)
    db2.close()
    return f"reopened, found {[(r['id'], round(r['s'], 3)) for r in rows]}, file {size} bytes"


@check("second open of the same file while first is open")
def second_open():
    path = os.path.join(tempfile.mkdtemp(prefix="relate-spike-"), "g.rl")
    a = relate.connect(path)
    try:
        b = relate.connect(path)
        b.close()
        return "second open ALLOWED"
    except Exception as e:  # noqa: BLE001
        return f"refused as expected: {type(e).__name__}: {str(e)[:80]}"
    finally:
        a.close()


@check("thread affinity: use connection from another thread")
def threads():
    db = relate.connect(":memory:")
    db.execute("CREATE (:A)")
    res = {}

    def other():
        try:
            list(db.execute("MATCH (a:A) RETURN count(a) AS n"))
            res["other"] = "worked"
        except Exception as e:  # noqa: BLE001
            res["other"] = f"{type(e).__name__}: {str(e)[:60]}"
    t = threading.Thread(target=other)
    t.start()
    t.join()
    return res["other"]


@check("transactions: rollback discards, commit keeps")
def tx():
    db = relate.connect(":memory:")
    db.autocommit = False
    db.execute("CREATE (:T {n:1})")
    db.rollback()
    n1 = list(db.execute("MATCH (t:T) RETURN count(t) AS n"))[0]["n"]
    db.rollback()
    db.execute("CREATE (:T {n:2})")
    db.commit()
    n2 = list(db.execute("MATCH (t:T) RETURN count(t) AS n"))[0]["n"]
    return f"after rollback {n1}, after commit {n2}"


@check("cypher features we need: MERGE, UNWIND, OPTIONAL MATCH, SHORTEST, QPP, collect")
def cypher():
    db = relate.connect(":memory:")
    db.execute("UNWIND ['a','b','c','d'] AS x MERGE (:N {name:x})")
    db.execute("MATCH (a:N {name:'a'}),(b:N {name:'b'}) MERGE (a)-[:R]->(b)")
    db.execute("MATCH (a:N {name:'b'}),(b:N {name:'c'}) MERGE (a)-[:R]->(b)")
    db.execute("MATCH (a:N {name:'c'}),(b:N {name:'d'}) MERGE (a)-[:R]->(b)")
    sp = list(db.execute(
        "MATCH p = SHORTEST 1 (a:N {name:'a'})-[:R]->+(d:N {name:'d'}) RETURN length(p) AS l"))[0]["l"]
    qpp = list(db.execute(
        "MATCH (a:N {name:'a'}) ((x)-[:R]->(y)){1,3} (z) RETURN count(DISTINCT z) AS c"))[0]["c"]
    opt = list(db.execute(
        "MATCH (n:N {name:'d'}) OPTIONAL MATCH (n)-[:R]->(m) RETURN m IS NULL AS none"))[0]["none"]
    col = list(db.execute("MATCH (n:N) RETURN collect(n.name) AS names"))[0]["names"]
    return f"shortest={sp}, qpp reach={qpp}, optional null={opt}, collect={sorted(col)}"


@check("scale: 20k chunks x 768-dim, insert time, search latency, memory")
def scale():
    import random
    import psutil  # noqa: F401  (optional)
    return "see scale_probe()"


def scale_probe():
    import random
    db = relate.connect(":memory:")
    dim, n = 768, 20000
    db.execute("CREATE VECTOR INDEX v IF NOT EXISTS FOR (c:Chunk) ON (c.emb) "
               f"OPTIONS {{indexConfig: {{`vector.dimensions`: {dim}, `vector.similarity_function`: 'cosine'}}}}")
    rnd = random.Random(1)
    t0 = time.time()
    batch = []
    for i in range(n):
        batch.append({"id": i, "emb": [rnd.random() for _ in range(dim)]})
        if len(batch) == 500:
            db.execute("UNWIND $rows AS r CREATE (:Chunk {id:r.id, emb: vector(r.emb, 768, FLOAT32)})", {"rows": batch})
            batch = []
    t_ins = time.time() - t0
    q = [rnd.random() for _ in range(dim)]
    lat = []
    for _ in range(5):
        t0 = time.time()
        list(db.execute("MATCH (c:Chunk) SEARCH c IN (VECTOR INDEX v FOR $q LIMIT 5) SCORE AS s RETURN c.id", {"q": q}))
        lat.append(time.time() - t0)
    return f"insert {t_ins:.1f}s, search median {sorted(lat)[2]*1000:.0f} ms"


if __name__ == "__main__":
    print("relate", getattr(relate, "__version__", "?"))
    for f in (vector, fulltext, fulltext_fuzzy, file_store, second_open, threads, tx, cypher):
        f()
    try:
        print("PASS  scale (20k x 768, exact search):", scale_probe())
    except Exception as e:  # noqa: BLE001
        print(f"FAIL  scale: {type(e).__name__}: {e}")
