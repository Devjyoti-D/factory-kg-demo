"""Load the fictional factory into Neo4j.

    python -m kg.seed            # wipe the database and load everything
    python -m kg.seed --keep     # load without wiping (MERGE makes it idempotent)
"""
from __future__ import annotations

import argparse
import time
from collections import defaultdict

from .db import Graph
from .factory import build

LABELS = ["Site", "Line", "Cell", "Machine", "Tool", "Sensor", "Parameter", "DataSource",
          "KPI", "RawData", "CleanData", "KPIValue", "Run", "ChangeRequest"]


def ensure_schema(g: Graph) -> None:
    for label in LABELS:
        g.write(f"CREATE CONSTRAINT {label.lower()}_id IF NOT EXISTS "
                f"FOR (n:{label}) REQUIRE n.id IS UNIQUE")
    g.write("CREATE INDEX kpivalue_period IF NOT EXISTS FOR (v:KPIValue) ON (v.period_start)")
    g.write("CREATE INDEX cr_status IF NOT EXISTS FOR (c:ChangeRequest) ON (c.status)")


def load(g: Graph, wipe: bool = True, seed: int = 7) -> dict[str, int]:
    data = build(seed)
    if wipe:
        _wipe(g)
    ensure_schema(g)

    label_of: dict[str, str] = {}
    for label, items in data.nodes.items():
        for item in items:
            label_of[item["id"]] = label
        for chunk in _chunks(items, 2000):
            g.write(f"UNWIND $rows AS row MERGE (n:{label} {{id: row.id}}) SET n += row",
                    {"rows": chunk})

    grouped = defaultdict(list)
    for rel, items in data.rels.items():
        for r in items:
            try:
                key = (rel, label_of[r["src"]], label_of[r["dst"]])
            except KeyError as e:
                raise KeyError(f"{rel} refers to unknown node {e}") from None
            grouped[key].append(r)
    for (rel, sl, dl), items in grouped.items():
        for chunk in _chunks(items, 2000):
            g.write(f"""UNWIND $rows AS row
                        MATCH (a:{sl} {{id: row.src}}), (b:{dl} {{id: row.dst}})
                        MERGE (a)-[r:{rel}]->(b) SET r += row.props""", {"rows": chunk})

    return {label: len(items) for label, items in data.nodes.items()} | {
        "relationships": sum(len(v) for v in data.rels.values())}


def _wipe(g: Graph) -> None:
    while g.write("MATCH (n) WITH n LIMIT 5000 DETACH DELETE n RETURN count(*) AS c")[0]["c"]:
        pass


def _chunks(items: list, n: int):
    for i in range(0, len(items), n):
        yield items[i:i + n]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--keep", action="store_true", help="do not wipe the database first")
    args = ap.parse_args()
    g = Graph()
    t = time.perf_counter()
    counts = load(g, wipe=not args.keep)
    from ml.publish_to_graph import publish          # model output -> HEALTH KPI (if trained)
    counts["HEALTH values"] = publish(g)
    g.close()
    print(f"Loaded in {time.perf_counter() - t:.1f}s:")
    for k, v in counts.items():
        print(f"  {k:<14}{v:>6}")


if __name__ == "__main__":
    main()
