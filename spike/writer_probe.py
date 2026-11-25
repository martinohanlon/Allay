import relate, time
db = relate.connect(":memory:")
for q in ["CREATE CONSTRAINT item_id IF NOT EXISTS FOR (n:Item) REQUIRE n.id IS UNIQUE",
          "CREATE CONSTRAINT recipe_id IF NOT EXISTS FOR (n:Recipe) REQUIRE n.id IS UNIQUE"]:
    try: db.execute(q); print("ok", q[:40])
    except Exception as e: print("FAIL", q[:40], e)
rows = [{"id": f"i{k}", "name": f"I {k}", "tags": ["a", "b"], "n": None} for k in range(3000)]
t = time.time()
db.execute("UNWIND $rows AS r MERGE (n:Item {id: r.id}) SET n.name = r.name, n.tags = r.tags, n.n = r.n", {"rows": rows})
print("merge 3000", round(time.time() - t, 2), "s")
db.execute("UNWIND $rows AS r MERGE (n:Item {id: r.id}) SET n:Station, n.name = r.name", {"rows": rows[:2]})
print(list(db.execute("MATCH (n:Station) RETURN count(n) AS c"))[0]["c"], "stations; labels:", list(db.execute("MATCH (n:Item {id:'i0'}) RETURN labels(n) AS l"))[0]["l"])
rel = [{"a": f"i{k}", "b": f"i{k+1}", "c": k} for k in range(2999)]
t = time.time()
db.execute("UNWIND $rows AS r MATCH (a:Item {id: r.a}) MATCH (b:Item {id: r.b}) MERGE (a)-[x:R {role:'x', slot:''}]->(b) SET x.count = r.c", {"rows": rel})
print("rel 2999", round(time.time() - t, 2), "s", list(db.execute("MATCH ()-[x:R]->() RETURN count(x) AS c"))[0]["c"])
