"""Offline translator: a handful of regular-expression templates.

It exists so the demo, the tests and CI work with no API key, and as a baseline
to compare the language model against. It only understands the phrasings below;
anything else returns None ("unsupported").
"""
from __future__ import annotations

import re
from datetime import date

from .. import config
from .types import Translation

TODAY = config.TODAY.isoformat()
MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}

KPI_WORDS = {"oee": "OEE", "availability": "AVAIL", "performance": "PERF", "quality": "QUAL",
             "first-pass yield": "QUAL", "yield": "QUAL", "energy per part": "EPP",
             "energy per good part": "EPP", "energy per billet": "EPB", "heating energy": "EPB",
             "energy": "EPP", "health": "HEALTH", "anomaly": "HEALTH",
             "temperature compliance": "FTC", "compliance": "FTC"}

MACHINE = r"\b([PHRF]-\d{3})\b"


def find_date(q: str) -> str | None:
    """Return the first date in the question as YYYY-MM-DD, or None.

    Raises ValueError for a date that doesn't exist (31 November). Returning None
    there would make the caller fall back to today, which is worse than an error.
    """
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", q)
    if m:
        return date.fromisoformat(m.group(0)).isoformat()
    m = re.search(r"(\d{1,2})(?:st|nd|rd|th)?\s+(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*"
                  r"(?:\s+(\d{4}))?", q, re.I)
    if m:
        y = int(m.group(3) or 2026)
        return date(y, MONTHS[m.group(2).lower()[:3]], int(m.group(1))).isoformat()
    m = re.search(r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\s+(\d{1,2})(?:st|nd|rd|th)?"
                  r"(?:,?\s+(\d{4}))?", q, re.I)
    if m:
        y = int(m.group(3) or 2026)
        return date(y, MONTHS[m.group(1).lower()[:3]], int(m.group(2))).isoformat()
    return None


def find_kpi(q: str) -> str | None:
    ql = q.lower()
    for word in sorted(KPI_WORDS, key=len, reverse=True):
        if word in ql:
            return KPI_WORDS[word]
    return None


def translate(question: str) -> Translation | None:
    q = question.strip()
    ql = q.lower()
    d = find_date(q)
    machine = re.search(MACHINE, q, re.I)
    mid = machine.group(1).upper() if machine else None
    line = re.search(r"\bline\s*(\d)\b|\b(L\d)\b", q, re.I)
    lid = f"L{line.group(1)}" if line and line.group(1) else (line.group(2).upper() if line else None)
    cell = re.search(r"\b(C\d[A-C])\b", q, re.I)
    cid = cell.group(1).upper() if cell else None
    sensor = re.search(r"\b([PHRF]-\d{3}-[A-Z0-9_]+(?:-\d)?|QMS-L\d)\b", q, re.I)
    sid = sensor.group(1).upper() if sensor else None
    kpi = find_kpi(q)

    # ---------------- change requests (writes) ----------------
    m = re.search(r"\bmove\b.*?" + MACHINE + r".*?\bto\b.*?\b(C\d[A-C])\b", q, re.I)
    if m:
        return Translation(
            cypher=("MATCH (m:Machine {id: $machine})-[old:PART_OF]->(:Cell) WHERE old.valid_to IS NULL "
                    "MATCH (c:Cell {id: $cell}) "
                    "SET old.valid_to = date($day) "
                    "CREATE (m)-[:PART_OF {valid_from: date($day), valid_to: null}]->(c) "
                    "RETURN m.id AS machine, c.id AS new_cell, date($day) AS effective"),
            params={"machine": m.group(1).upper(), "cell": m.group(2).upper(), "day": d or TODAY},
            explanation=f"Close {m.group(1).upper()}'s current cell membership and add it to "
                        f"{m.group(2).upper()} from {d or TODAY}, keeping the history.",
            intent="write")
    if re.search(r"\b(retire|remove|decommission)\b", ql) and sid:
        return Translation(
            cypher=("MATCH (s:Sensor {id: $sensor})-[r:MOUNTED_ON]->() WHERE r.valid_to IS NULL "
                    "SET r.valid_to = date($day) RETURN s.id AS sensor, r.valid_to AS retired_from"),
            params={"sensor": sid, "day": d or TODAY},
            explanation=f"Mark sensor {sid} as unmounted from {d or TODAY} (history is kept).",
            intent="write")
    if re.search(r"\b(flag|mark)\b.*\b(suspect|estimated|bad)\b", ql) and mid and kpi and d:
        return Translation(
            cypher=("MATCH (v:KPIValue)-[:VALUE_OF]->(:KPI {id: $kpi}) WHERE v.period_start = date($day) "
                    "SET v.quality = 'estimated' RETURN v.id AS value, v.quality AS quality"),
            params={"kpi": f"{mid}.{kpi}", "day": d},
            explanation=f"Flag the {kpi} value of {mid} on {d} as estimated.", intent="write")

    # ---------------- reads ----------------
    if re.search(r"\b(lineage|come from|comes from|derived|calculated from|computed from|depend)", ql) and kpi:
        target = f"{mid}.{kpi}" if mid else (f"{lid}.{kpi}" if lid else None)
        if target:
            return Translation(
                cypher=("MATCH p = (k:KPI {id: $kpi})-[:COMPUTED_FROM*1..4]->(n) "
                        "WHERE all(r IN relationships(p) WHERE r.valid_from <= date($day) "
                        "AND (r.valid_to IS NULL OR r.valid_to > date($day))) "
                        "OPTIONAL MATCH (n)-[:PUBLISHES_TO]->(s:DataSource) "
                        "RETURN DISTINCT labels(n)[0] AS type, n.id AS input, s.name AS source "
                        "ORDER BY type, input"),
                params={"kpi": target, "day": d or TODAY},
                explanation=f"Walk the COMPUTED_FROM edges upstream from {target} as of {d or TODAY}.",
                intent="read")
    if re.search(r"\b(lowest|worst|poorest|bottom)\b", ql) and kpi:
        return Translation(
            cypher=("MATCH (v:KPIValue)-[:VALUE_OF]->(k:KPI {code: $code, level: 'machine'})-[:MEASURES]->(m:Machine) "
                    "RETURN m.id AS machine, round(avg(v.value), 4) AS mean_value "
                    "ORDER BY mean_value ASC LIMIT 5"),
            params={"code": kpi},
            explanation=f"Average each machine's daily {kpi} over the whole period and sort ascending.",
            intent="read")
    if re.search(r"\b(highest|best|top)\b", ql) and kpi:
        return Translation(
            cypher=("MATCH (v:KPIValue)-[:VALUE_OF]->(k:KPI {code: $code, level: 'machine'})-[:MEASURES]->(m:Machine) "
                    "RETURN m.id AS machine, round(avg(v.value), 4) AS mean_value "
                    "ORDER BY mean_value DESC LIMIT 5"),
            params={"code": kpi},
            explanation=f"Average each machine's daily {kpi} and sort descending.", intent="read")
    if re.search(r"\bestimated\b|\bdata quality\b|\bsuspect\b", ql):
        return Translation(
            cypher=("MATCH (v:KPIValue {quality: 'estimated'})-[:VALUE_OF]->(k:KPI) "
                    "RETURN v.id AS value, k.id AS kpi, toString(v.period_start) AS day ORDER BY day"),
            params={}, explanation="List KPI values flagged as estimated.", intent="read")
    if re.search(r"\bsensors?\b", ql) and mid:
        return Translation(
            cypher=("MATCH (m:Machine {id: $machine}) "
                    "OPTIONAL MATCH (t:Tool)-[i:INSTALLED_IN]->(m) "
                    "WHERE i.valid_from <= date($day) AND (i.valid_to IS NULL OR i.valid_to > date($day)) "
                    "MATCH (s:Sensor)-[r:MOUNTED_ON]->(h) WHERE (h = m OR h = t) "
                    "AND r.valid_from <= date($day) AND (r.valid_to IS NULL OR r.valid_to > date($day)) "
                    "RETURN s.id AS sensor, s.quantity AS quantity, s.unit AS unit, h.id AS mounted_on "
                    "ORDER BY sensor"),
            params={"machine": mid, "day": d or TODAY},
            explanation=f"Sensors mounted on {mid} on {d or TODAY}.", intent="read")
    if kpi and mid and d:
        return Translation(
            cypher=("MATCH (v:KPIValue)-[:VALUE_OF]->(:KPI {id: $kpi}) WHERE v.period_start = date($day) "
                    "RETURN v.id AS id, v.value AS value, v.quality AS quality"),
            params={"kpi": f"{mid}.{kpi}", "day": d},
            explanation=f"Look up the {kpi} value of {mid} for {d}.", intent="read")
    if re.search(r"\b(die|tool)\b", ql) and mid:
        return Translation(
            cypher=("MATCH (t:Tool)-[i:INSTALLED_IN]->(:Machine {id: $machine}) "
                    "WHERE i.valid_from <= date($day) AND (i.valid_to IS NULL OR i.valid_to > date($day)) "
                    "RETURN t.id AS die, t.name AS name, toString(i.valid_from) AS installed"),
            params={"machine": mid, "day": d or TODAY},
            explanation=f"Die installed in {mid} on {d or TODAY}.", intent="read")
    if re.search(r"\b(clean|cleaning|cleaned|spikes?|duplicates?|dropped)\b", ql) and mid:
        return Translation(
            cypher=("MATCH (c:CleanData)-[:DESCRIBES]->(:Machine {id: $machine}) "
                    "WHERE ($day IS NULL OR c.day = date($day)) "
                    "RETURN toString(c.day) AS day, c.strokes_raw AS strokes_raw, "
                    "c.duplicates_removed AS duplicates, c.spikes_repaired AS spikes, "
                    "c.strokes_dropped AS dropped, c.die_temp_imputed AS die_temp_imputed "
                    "ORDER BY day"),
            params={"machine": mid, "day": d},
            explanation=f"What the cleaning layer did to {mid}'s data" + (f" on {d}." if d else ", per day."),
            intent="read")
    if re.search(r"\b(history|moved|where was)\b", ql) and mid:
        return Translation(
            cypher=("MATCH (:Machine {id: $machine})-[p:PART_OF]->(c:Cell) "
                    "RETURN c.id AS cell, toString(p.valid_from) AS valid_from, "
                    "toString(p.valid_to) AS valid_to ORDER BY valid_from"),
            params={"machine": mid}, explanation=f"Cell membership history of {mid}.", intent="read")
    if cid and re.search(r"\b(machine|asset|what|which)", ql):
        return Translation(
            cypher=("MATCH (m:Machine)-[p:PART_OF]->(:Cell {id: $cell}) "
                    "WHERE p.valid_from <= date($day) AND (p.valid_to IS NULL OR p.valid_to > date($day)) "
                    "RETURN m.id AS machine, m.name AS name ORDER BY machine"),
            params={"cell": cid, "day": d or TODAY},
            explanation=f"Machines in cell {cid} on {d or TODAY}.", intent="read")
    if lid and re.search(r"\b(machine|asset|equipment|what|which|list)", ql):
        return Translation(
            cypher=("MATCH (m:Machine)-[p:PART_OF]->(c:Cell)-[:PART_OF]->(:Line {id: $line}) "
                    "WHERE p.valid_from <= date($day) AND (p.valid_to IS NULL OR p.valid_to > date($day)) "
                    "RETURN c.id AS cell, m.id AS machine, m.name AS name ORDER BY cell, machine"),
            params={"line": lid, "day": d or TODAY},
            explanation=f"Machines on line {lid} on {d or TODAY}, grouped by cell.", intent="read")
    return None
