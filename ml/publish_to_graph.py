"""Write the anomaly model's output into the graph as the HEALTH KPI, with lineage.

    python -m ml.publish_to_graph          (kg.seed also calls this when results exist)

For each forge press and day it creates a layer-3 KPIValue
    (:KPIValue)-[:VALUE_OF]->(:KPI {id: 'P-201.HEALTH'})
    (:KPIValue)-[:DERIVED_FROM]->(:CleanData)          the strokes that were scored
    (:KPIValue)-[:GENERATED_BY]->(:Run {kind: 'Anomaly model'})
    (:Run)-[:TRAINED_ON]->(:CleanData)                 the days the model learned from
so "where did this health number come from?" has the same answer shape as any KPI.
"""
from __future__ import annotations

import json
import subprocess
from datetime import date, timedelta
from pathlib import Path

from kg.db import Graph

RESULTS = Path(__file__).resolve().parents[1] / "results"


def git_sha() -> str:
    try:
        return subprocess.check_output(["git", "rev-parse", "--short", "HEAD"],
                                       cwd=RESULTS.parent, text=True, stderr=subprocess.DEVNULL).strip()
    except Exception:
        return "uncommitted"


def publish(g: Graph) -> int:
    path = RESULTS / "forging_health.json"
    if not path.exists():
        return 0
    h = json.loads(path.read_text())
    m = h["test_metrics"]
    run_id = f"RUN-MODEL-AE2-s{h['seed']}"
    g.write("""
        MERGE (r:Run {id: $id})
        SET r.kind = 'Anomaly model', r.model = $model, r.seed = $seed, r.threshold = $thr,
            r.code_version = $sha, r.test_f1 = $f1, r.test_roc_auc = $auc, r.test_far = $far,
            r.train_days = $train, r.val_days = $val""",
            {"id": run_id, "model": h["model"], "seed": h["seed"], "thr": h["threshold"], "sha": git_sha(),
             "f1": m["f1"], "auc": m.get("roc_auc"), "far": m["far"], "train": h["train_days"],
             "val": h["val_days"]})
    g.write("""
        UNWIND $days AS d UNWIND ['P-101', 'P-201'] AS p
        MATCH (r:Run {id: $id}), (c:CleanData {id: 'CLEAN-' + p + '-' + d})
        MERGE (r)-[:TRAINED_ON]->(c)""", {"id": run_id, "days": h["train_days"]})
    rows = []
    for x in h["daily"]:
        d = date.fromisoformat(x["day"])
        rows.append({"id": f"{x['press']}.HEALTH@{x['day']}", "kpi": f"{x['press']}.HEALTH",
                     "clean": f"CLEAN-{x['press']}-{x['day']}", "value": round(x["alarm_rate"], 5),
                     "day": d, "end": d + timedelta(days=1), "split": x["split"]})
    g.write("""
        UNWIND $rows AS row
        MATCH (k:KPI {id: row.kpi}), (c:CleanData {id: row.clean}), (r:Run {id: $id})
        MERGE (v:KPIValue {id: row.id})
        SET v.layer = 3, v.value = row.value, v.period_start = row.day, v.period_end = row.end,
            v.computed_at = datetime(), v.split = row.split,
            v.quality = CASE WHEN coalesce(c.die_temp_imputed, 0) > 0 THEN 'estimated' ELSE 'ok' END
        MERGE (v)-[:VALUE_OF]->(k)
        MERGE (v)-[:DERIVED_FROM]->(c)
        MERGE (v)-[:GENERATED_BY]->(r)""", {"rows": rows, "id": run_id})
    return len(rows)


if __name__ == "__main__":
    graph = Graph()
    print(f"published {publish(graph)} HEALTH values")
    graph.close()
