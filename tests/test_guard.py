import pytest

from kg.cypher_guard import classify


@pytest.mark.parametrize("q", [
    "MATCH (m:Machine) RETURN m.id",
    "MATCH (k:KPI) WHERE k.name CONTAINS 'SET' RETURN k",            # keyword inside a string
    "// CREATE nothing\nMATCH (n:Line) RETURN n.id",                  # keyword inside a comment
    "MATCH (n) RETURN n.id ORDER BY n.id SKIP 1 LIMIT 5;",            # one trailing semicolon is fine
    "MATCH (k:KPI) CALL { WITH k MATCH (k)-[:COMPUTED_FROM]->(x) RETURN count(x) AS c } RETURN k.id, c",
])
def test_reads(q):
    assert classify(q).kind == "read"


@pytest.mark.parametrize("q", [
    "MATCH (s:Sensor {id: $id})-[r:MOUNTED_ON]->() SET r.valid_to = date($d) RETURN s",
    "MATCH (m:Machine {id: $m}), (c:Cell {id: $c}) CREATE (m)-[:PART_OF {valid_from: date()}]->(c)",
    "MERGE (t:Tool {id: 'DIE-X'}) RETURN t",
    "MATCH ()-[r:PART_OF]->() DELETE r",
    "MATCH (n:Machine) REMOVE n.type RETURN n",
])
def test_writes(q):
    assert classify(q).kind == "write"


@pytest.mark.parametrize("q,reason", [
    ("MATCH (n) DETACH DELETE n", "cascading delete"),
    ("DROP CONSTRAINT machine_id", "schema or database drop"),
    ("CREATE INDEX x FOR (n:Machine) ON (n.name)", "schema/admin change"),
    ("LOAD CSV FROM 'http://evil.example/x.csv' AS row RETURN row", "file/network access"),
    ("CALL dbms.listConfig() YIELD name RETURN name", "procedure call"),
    ("CALL apoc.export.csv.all('x.csv', {})", "procedure call"),
    ("MATCH (n) RETURN n; MATCH (m) DELETE m", "multiple statements"),
    ("SHOW USERS", "admin command"),
    ("MATCH (n) CALL { WITH n SET n.x = 1 } IN TRANSACTIONS RETURN n", "batched transactions"),
])
def test_forbidden(q, reason):
    v = classify(q)
    assert v.kind == "forbidden" and reason in v.reasons


def test_read_without_return_is_rejected():
    assert classify("MATCH (n:Machine)").kind == "forbidden"


def test_empty():
    assert classify("   ").kind == "forbidden"
