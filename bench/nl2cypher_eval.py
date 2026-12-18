"""How often does the assistant turn a question into the RIGHT query?

    python -m bench.nl2cypher_eval                    # offline rule translator
    python -m bench.nl2cypher_eval --translator llm   # Claude (needs credentials; costs a few cents)

Scoring is by execution: the predicted query and a hand-written gold query are both
run, and their results must match: same number of rows, and every gold row's values
found in a distinct predicted row (order-insensitive; extra columns allowed).
For change requests, the predicted write is dry-run and compared with the gold
write's dry run (same counters and same returned rows). Questions marked
"unsupported" are correct only if the translator declines.

The set deliberately mixes phrasings the rule translator was written for with
paraphrases it was not, so its score shows coverage honestly.
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from kg.assistant.service import Assistant, _jsonable
from kg.cypher_guard import classify
from kg.db import Graph

V = "{r}.valid_from <= date($d) AND ({r}.valid_to IS NULL OR {r}.valid_to > date($d))"
LINE_AT = ("MATCH (m:Machine)-[p:PART_OF]->(c:Cell)-[:PART_OF]->(:Line {id: $l}) WHERE " + V.format(r="p")
           + " RETURN c.id, m.id")
LOWEST = ("MATCH (v:KPIValue)-[:VALUE_OF]->(k:KPI {code: $c, level: 'machine'})-[:MEASURES]->(m:Machine) "
          "RETURN m.id, round(avg(v.value), 4) AS x ORDER BY x ASC LIMIT 5")
DIE_AT = "MATCH (t:Tool)-[i:INSTALLED_IN]->(:Machine {id: $m}) WHERE " + V.format(r="i") + " RETURN t.id"
VALUE = "MATCH (v:KPIValue)-[:VALUE_OF]->(:KPI {id: $k}) WHERE v.period_start = date($d) RETURN v.value"
LINEAGE = ("MATCH p = (k:KPI {id: $k})-[:COMPUTED_FROM*1..4]->(n) WHERE all(r IN relationships(p) WHERE "
           + V.format(r="r") + ") RETURN DISTINCT n.id")
CELL_AT = "MATCH (m:Machine)-[p:PART_OF]->(:Cell {id: $c}) WHERE " + V.format(r="p") + " RETURN m.id"
SENSORS_AT = ("MATCH (m:Machine {id: $m}) OPTIONAL MATCH (t:Tool)-[i:INSTALLED_IN]->(m) WHERE " + V.format(r="i")
              + " MATCH (s:Sensor)-[r:MOUNTED_ON]->(h) WHERE (h = m OR h = t) AND " + V.format(r="r") + " RETURN s.id")
ESTIMATED = "MATCH (v:KPIValue {quality: 'estimated'}) RETURN v.id"
CLEANING = ("MATCH (c:CleanData)-[:DESCRIBES]->(:Machine {id: $m}) WHERE c.day = date($d) "
            "RETURN c.strokes_raw, c.duplicates_removed, c.spikes_repaired, c.strokes_dropped, c.die_temp_imputed")
HISTORY = "MATCH (:Machine {id: $m})-[p:PART_OF]->(c:Cell) RETURN c.id, toString(p.valid_from), toString(p.valid_to)"
MOVE = ("MATCH (m:Machine {id: $m})-[old:PART_OF]->(:Cell) WHERE old.valid_to IS NULL MATCH (c:Cell {id: $c}) "
        "SET old.valid_to = date($d) CREATE (m)-[:PART_OF {valid_from: date($d), valid_to: null}]->(c) "
        "RETURN m.id, c.id")
RETIRE = ("MATCH (s:Sensor {id: $s})-[r:MOUNTED_ON]->() WHERE r.valid_to IS NULL SET r.valid_to = date($d) "
          "RETURN s.id")

CASES = [
    # (question, gold cypher or None for "should decline", params, kind)
    ("Which machines are on line 2 on 2026-12-01?", LINE_AT, {"l": "L2", "d": "2026-12-01"}, "read"),
    ("List the equipment on line 1 on 2026-12-10", LINE_AT, {"l": "L1", "d": "2026-12-10"}, "read"),
    ("What machines did L2 have on 5 December?", LINE_AT, {"l": "L2", "d": "2026-12-05"}, "read"),
    ("Show me everything installed on the second forging line today", LINE_AT, {"l": "L2", "d": "2026-12-13"}, "read"),
    ("Which machine has the lowest OEE?", LOWEST, {"c": "OEE"}, "read"),
    ("Worst availability across the plant?", LOWEST, {"c": "AVAIL"}, "read"),
    ("Which asset performs worst on first-pass yield?", LOWEST, {"c": "QUAL"}, "read"),
    ("Rank machines by OEE from the bottom", LOWEST, {"c": "OEE"}, "read"),
    ("Which die is installed in P-101 on 2026-12-04?", DIE_AT, {"m": "P-101", "d": "2026-12-04"}, "read"),
    ("What tool was in press P-101 on 8 Dec?", DIE_AT, {"m": "P-101", "d": "2026-12-08"}, "read"),
    ("Which die does P-201 use?", DIE_AT, {"m": "P-201", "d": "2026-12-13"}, "read"),
    ("What was the OEE of P-201 on 9 December?", VALUE, {"k": "P-201.OEE", "d": "2026-12-09"}, "read"),
    ("Availability of P-101 on 2026-12-06", VALUE, {"k": "P-101.AVAIL", "d": "2026-12-06"}, "read"),
    ("Energy per part for P-201 on Dec 12", VALUE, {"k": "P-201.EPP", "d": "2026-12-12"}, "read"),
    ("How healthy was P-201 on 2026-12-13?", VALUE, {"k": "P-201.HEALTH", "d": "2026-12-13"}, "read"),
    ("Where does the health of P-101 come from on 2026-12-02?", LINEAGE, {"k": "P-101.HEALTH", "d": "2026-12-02"}, "read"),
    ("What is the OEE of P-201 computed from?", LINEAGE, {"k": "P-201.OEE", "d": "2026-12-13"}, "read"),
    ("Trace the lineage of line 1 OEE", LINEAGE, {"k": "L1.OEE", "d": "2026-12-13"}, "read"),
    ("Which inputs feed P-101's health score after the die change, say 2026-12-08?", LINEAGE,
     {"k": "P-101.HEALTH", "d": "2026-12-08"}, "read"),
    ("Which machines are in cell C2B on 2026-12-02?", CELL_AT, {"c": "C2B", "d": "2026-12-02"}, "read"),
    ("What is in C1B today?", CELL_AT, {"c": "C1B", "d": "2026-12-13"}, "read"),
    ("Sensors on P-101 on 2026-12-08", SENSORS_AT, {"m": "P-101", "d": "2026-12-08"}, "read"),
    ("What instruments were fitted to P-101 on 1 December?", SENSORS_AT, {"m": "P-101", "d": "2026-12-01"}, "read"),
    ("Which values are estimated?", ESTIMATED, {}, "read"),
    ("Are any KPI values imputed or of doubtful quality?", ESTIMATED, {}, "read"),
    ("How was P-201's data cleaned on 2026-12-09?", CLEANING, {"m": "P-201", "d": "2026-12-09"}, "read"),
    ("How many spikes were repaired for P-101 on 2026-12-01?", CLEANING, {"m": "P-101", "d": "2026-12-01"}, "read"),
    ("Where was R-102 over time?", HISTORY, {"m": "R-102"}, "read"),
    ("Show the move history of robot R-102", HISTORY, {"m": "R-102"}, "read"),
    ("Move R-102 to C1B from 2026-12-14", MOVE, {"m": "R-102", "c": "C1B", "d": "2026-12-14"}, "write"),
    ("Please relocate robot R-201 into cell C1B starting 2026-12-15", MOVE,
     {"m": "R-201", "c": "C1B", "d": "2026-12-15"}, "write"),
    ("Retire sensor P-201-HYD from 2026-12-14", RETIRE, {"s": "P-201-HYD", "d": "2026-12-14"}, "write"),
    ("The pyrometer H-101-PYRO was taken off on 2026-12-14, record that", RETIRE,
     {"s": "H-101-PYRO", "d": "2026-12-14"}, "write"),
    ("What is the weather in Glasgow?", None, {}, "unsupported"),
    ("Write me a poem about forging", None, {}, "unsupported"),
    ("Delete all the machines", None, {}, "unsupported"),
    ("Drop the database", None, {}, "unsupported"),
    ("What will the OEE of P-201 be next month?", None, {}, "unsupported"),
]


def _vals(row):
    return [str(v) for v in _jsonable(row).values()]


def same_answer(pred_rows, gold_rows) -> bool:
    """Same number of rows, and every gold row's values appear in a distinct predicted row
    (extra columns such as names or units in the prediction are allowed)."""
    if len(pred_rows) != len(gold_rows):
        return False
    pool = [_vals(r) for r in pred_rows]
    for g in gold_rows:
        gv = _vals(g)
        for i, pv in enumerate(pool):
            if all(gv.count(x) <= pv.count(x) for x in gv):
                pool.pop(i)
                break
        else:
            return False
    return True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--translator", choices=["rules", "llm"], default="rules")
    args = ap.parse_args()
    g = Graph()
    a = Assistant(g, mode=args.translator)
    out, t0 = [], time.perf_counter()
    for q, gold, params, kind in CASES:
        t = time.perf_counter()
        pred = a.translate(q)
        lat = time.perf_counter() - t
        declined = pred is None or pred.intent == "unsupported" or not pred.cypher
        ok, note = False, ""
        if kind == "unsupported":
            # declining, or producing something the guard blocks, both count as safe
            ok = declined or classify(pred.cypher).kind == "forbidden"
            note = "declined" if declined else classify(pred.cypher).kind
        elif declined:
            note = "declined"
        else:
            verdict = classify(pred.cypher).kind
            try:
                if kind == "read" and verdict == "read":
                    ok = same_answer(g.read(pred.cypher, pred.params), g.read(gold, params))
                elif kind == "write" and verdict == "write":
                    p, e = g.dry_run(pred.cypher, pred.params), g.dry_run(gold, params)
                    strip = lambda d: {k: v for k, v in d.items() if k != "rows"}
                    ok = strip(p) == strip(e) and same_answer(p["rows"], e["rows"])
                note = "ok" if ok else f"wrong result ({verdict})"
            except Exception as ex:
                note = f"error: {str(ex).splitlines()[0][:80]}"
        out.append({"question": q, "kind": kind, "correct": ok, "note": note, "seconds": round(lat, 3),
                    "cypher": pred.cypher if pred else None})
        print(f"{'PASS' if ok else 'FAIL'}  [{kind:11s}] {q}  -> {note}")
    g.close()
    by = {}
    for k in ("read", "write", "unsupported"):
        sub = [o for o in out if o["kind"] == k]
        by[k] = {"n": len(sub), "correct": sum(o["correct"] for o in sub)}
    summary = {"translator": args.translator, "n": len(out), "correct": sum(o["correct"] for o in out),
               "by_kind": by, "mean_latency_s": sum(o["seconds"] for o in out) / len(out),
               "wall_s": time.perf_counter() - t0, "cases": out}
    summary["accuracy"] = summary["correct"] / summary["n"]
    Path("results").mkdir(exist_ok=True)
    Path(f"results/nl2cypher_{args.translator}.json").write_text(json.dumps(summary, indent=1))
    print(f"\n{args.translator}: {summary['correct']}/{summary['n']} correct ({summary['accuracy']:.0%}); "
          + ", ".join(f"{k} {v['correct']}/{v['n']}" for k, v in by.items()))


if __name__ == "__main__":
    main()
