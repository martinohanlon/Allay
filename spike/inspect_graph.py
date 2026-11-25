"""Ad-hoc look at the built graph: python spike\\inspect_graph.py"""
import relate

db = relate.connect("data/world.rl")
print("recipes with no CREATES:")
for r in db.execute("MATCH (r:Recipe) WHERE NOT (r)-[:CREATES]->() RETURN r.id AS id, r.type AS type, r.special AS special ORDER BY id"):
    print("  ", r["id"], r["type"], r["special"])
print("furnace:")
for r in db.execute("""MATCH (r:Recipe)-[:CREATES]->(:Item {id:'minecraft:furnace'})
                       MATCH (r)-[q:REQUIRES]->(i:Item) RETURN r.id AS rid, i.id AS id, i.name AS name, q.count AS n"""):
    print("  ", dict(r))
db.close()
