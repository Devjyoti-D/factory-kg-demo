"""Every Cypher query used by the REST API lives here, in one place.

Validity rule used throughout: a relationship r is valid on date d when
    r.valid_from <= d AND (r.valid_to IS NULL OR r.valid_to > d)
i.e. valid_from is inclusive and valid_to is exclusive.

Data layers: RawData (layer 1) -> CleanData (layer 2) -> KPIValue (layer 3).
"""
from __future__ import annotations

from datetime import date
from typing import Any

from .db import Graph

VALID = "{r}.valid_from <= $as_of AND ({r}.valid_to IS NULL OR {r}.valid_to > $as_of)"


def valid(r: str) -> str:
    return VALID.format(r=r)


class Repository:
    def __init__(self, graph: Graph):
        self.g = graph

    # ---------------------------------------------------------------- assets
    def lines(self) -> list[dict[str, Any]]:
        return self.g.read("""
            MATCH (l:Line)-[:PART_OF]->(s:Site)
            OPTIONAL MATCH (c:Cell)-[:PART_OF]->(l)
            OPTIONAL MATCH (m:Machine)-[pm:PART_OF]->(c) WHERE pm.valid_to IS NULL
            RETURN l.id AS id, l.name AS name, s.name AS site,
                   count(DISTINCT c) AS cells, count(DISTINCT m) AS machines
            ORDER BY id""")

    def line_assets(self, line_id: str, as_of: date) -> dict[str, Any] | None:
        """Cells > machines > (installed tools) > sensors, as they stood on `as_of`."""
        line = self.g.read("MATCH (l:Line {id: $id}) RETURN l.id AS id, l.name AS name", {"id": line_id})
        if not line:
            return None
        rows = self.g.read(f"""
            MATCH (c:Cell)-[:PART_OF]->(:Line {{id: $line}})
            OPTIONAL MATCH (m:Machine)-[pm:PART_OF]->(c) WHERE {valid('pm')}
            OPTIONAL MATCH (t:Tool)-[ti:INSTALLED_IN]->(m) WHERE {valid('ti')}
            OPTIONAL MATCH (s:Sensor)-[ms:MOUNTED_ON]->(host) WHERE (host = m OR host = t) AND {valid('ms')}
            RETURN c.id AS cell, c.name AS cell_name, m.id AS machine, m.name AS name, m.type AS type,
                   collect(DISTINCT t.id) AS tools,
                   collect(DISTINCT {{id: s.id, name: s.name, unit: s.unit, on: host.id}}) AS sensors
            ORDER BY cell, machine""", {"line": line_id, "as_of": as_of})
        cells: dict[str, dict] = {}
        for r in rows:
            cell = cells.setdefault(r["cell"], {"id": r["cell"], "name": r["cell_name"], "machines": []})
            if r["machine"]:
                cell["machines"].append({
                    "id": r["machine"], "name": r["name"], "type": r["type"], "tools": sorted(r["tools"]),
                    "sensors": sorted((s for s in r["sensors"] if s["id"]), key=lambda s: s["id"])})
        out = {**line[0], "as_of": as_of.isoformat(), "cells": list(cells.values())}
        out["machine_count"] = sum(len(c["machines"]) for c in out["cells"])
        out["sensor_count"] = sum(len(m["sensors"]) for c in out["cells"] for m in c["machines"])
        return out

    def machine(self, machine_id: str, as_of: date) -> dict[str, Any] | None:
        rows = self.g.read(f"""
            MATCH (m:Machine {{id: $id}})
            OPTIONAL MATCH (m)-[pm:PART_OF]->(c:Cell)-[:PART_OF]->(l:Line) WHERE {valid('pm')}
            OPTIONAL MATCH (t:Tool)-[ti:INSTALLED_IN]->(m) WHERE {valid('ti')}
            OPTIONAL MATCH (s:Sensor)-[ms:MOUNTED_ON]->(host) WHERE (host = m OR host = t) AND {valid('ms')}
            OPTIONAL MATCH (k:KPI)-[:MEASURES]->(m)
            RETURN m {{.*}} AS machine, c.id AS cell, l.id AS line, collect(DISTINCT t.id) AS tools,
                   collect(DISTINCT s.id) AS sensors, collect(DISTINCT k.id) AS kpis""",
            {"id": machine_id, "as_of": as_of})
        if not rows or rows[0]["machine"] is None:
            return None
        r = rows[0]
        return {**r["machine"], "cell": r["cell"], "line": r["line"], "tools": sorted(r["tools"]),
                "sensors": sorted(r["sensors"]), "kpis": sorted(r["kpis"]), "as_of": as_of.isoformat()}

    def asset_history(self, asset_id: str) -> list[dict[str, Any]]:
        """Cell membership of a machine, or press installations of a tool, over time."""
        return self.g.read("""
            MATCH (a {id: $id})-[p:PART_OF|INSTALLED_IN]->(parent)
            WHERE (a:Machine AND parent:Cell) OR a:Tool
            RETURN type(p) AS relation, parent.id AS parent, parent.name AS parent_name,
                   toString(p.valid_from) AS valid_from, toString(p.valid_to) AS valid_to
            ORDER BY p.valid_from""", {"id": asset_id})

    def sensor_history(self, sensor_id: str) -> list[dict[str, Any]]:
        return self.g.read("""
            MATCH (s:Sensor {id: $id})-[r:MOUNTED_ON]->(host)
            RETURN s.id AS sensor, host.id AS mounted_on, labels(host)[0] AS host_type,
                   toString(r.valid_from) AS valid_from, toString(r.valid_to) AS valid_to""",
            {"id": sensor_id})

    # ------------------------------------------------------------------ KPIs
    def kpis(self, asset: str | None = None, code: str | None = None) -> list[dict[str, Any]]:
        return self.g.read("""
            MATCH (k:KPI)-[:MEASURES]->(a)
            WHERE ($asset IS NULL OR a.id = $asset) AND ($code IS NULL OR k.code = $code)
            RETURN k.id AS id, k.name AS name, k.code AS code, k.unit AS unit,
                   k.level AS level, a.id AS asset ORDER BY id""", {"asset": asset, "code": code})

    def kpis_exist(self, kpi_id: str) -> bool:
        return bool(self.g.read("MATCH (k:KPI {id: $id}) RETURN k.id AS id", {"id": kpi_id}))

    def kpi_lineage(self, kpi_id: str, as_of: date) -> dict[str, Any] | None:
        """Definition lineage (which KPIs, sensors and parameters feed this KPI, valid on
        `as_of`) plus data lineage of the latest value (KPI -> cleaned -> raw -> sensor)."""
        head = self.g.read("MATCH (k:KPI {id: $id})-[:MEASURES]->(a) "
                           "RETURN k {.*} AS kpi, a.id AS asset", {"id": kpi_id})
        if not head:
            return None
        edges = self.g.read(f"""
            MATCH p = (k:KPI {{id: $id}})-[:COMPUTED_FROM*1..4]->(n)
            WHERE all(r IN relationships(p) WHERE {valid('r')})
            WITH last(relationships(p)) AS r
            RETURN DISTINCT startNode(r).id AS source, endNode(r).id AS target,
                   r.role AS role""", {"id": kpi_id, "as_of": as_of})
        ids = {kpi_id} | {e["target"] for e in edges}
        nodes = self.g.read(f"""
            UNWIND $ids AS nid
            MATCH (n {{id: nid}}) WHERE n:KPI OR n:Sensor OR n:Parameter
            OPTIONAL MATCH (n)-[:PUBLISHES_TO]->(src:DataSource)
            OPTIONAL MATCH (n)-[ms:MOUNTED_ON]->(host) WHERE {valid('ms')}
            OPTIONAL MATCH (n)-[:DEFINED_FOR]->(pm:Machine)
            RETURN n.id AS id, labels(n)[0] AS type, n.name AS name,
                   coalesce(n.formula, n.unit) AS detail, src.name AS source,
                   coalesce(host.id, pm.id) AS asset""", {"ids": list(ids), "as_of": as_of})
        latest = self.g.read("""
            MATCH (v:KPIValue)-[:VALUE_OF]->(:KPI {id: $id})
            WHERE v.period_start <= $as_of
            WITH v ORDER BY v.period_start DESC LIMIT 1
            RETURN v.id AS id""", {"id": kpi_id, "as_of": as_of})
        counts = {t: sum(1 for n in nodes if n["type"] == t) for t in ("KPI", "Sensor", "Parameter")}
        return {
            "kpi": head[0]["kpi"], "asset": head[0]["asset"], "as_of": as_of.isoformat(),
            "nodes": sorted(nodes, key=lambda n: (n["type"], n["id"])), "edges": edges,
            "summary": {"upstream_kpis": counts["KPI"] - 1, "sensors": counts["Sensor"],
                        "parameters": counts["Parameter"],
                        "source_systems": sorted({n["source"] for n in nodes if n["source"]})},
            "latest_value": self.value_provenance(latest[0]["id"]) if latest else None,
        }

    def kpi_values(self, kpi_id: str, start: date | None, end: date | None) -> list[dict[str, Any]]:
        return self.g.read("""
            MATCH (v:KPIValue)-[:VALUE_OF]->(:KPI {id: $id})
            WHERE ($start IS NULL OR v.period_start >= $start)
              AND ($end IS NULL OR v.period_start <= $end)
            OPTIONAL MATCH (v)-[:GENERATED_BY]->(run:Run)
            RETURN v.id AS id, toString(v.period_start) AS period_start, v.value AS value,
                   v.quality AS quality, collect(run.id) AS runs
            ORDER BY period_start""", {"id": kpi_id, "start": start, "end": end})

    def value_provenance(self, value_id: str) -> dict[str, Any] | None:
        """Layer 3 -> layer 2 -> layer 1 -> sensor -> source system, for one value."""
        rows = self.g.read("""
            MATCH (v:KPIValue {id: $id})-[:VALUE_OF]->(k:KPI)
            OPTIONAL MATCH (v)-[:GENERATED_BY]->(run:Run)
            WITH v, k, collect(run {.id, .kind, .code_version, .model}) AS runs
            OPTIONAL MATCH (v)-[:DERIVED_FROM]->(c:CleanData)
            OPTIONAL MATCH (c)-[:CLEANED_FROM]->(r:RawData)-[:RECORDED_BY]->(s:Sensor)
            OPTIONAL MATCH (r)-[:INGESTED_VIA]->(src:DataSource)
            WITH v, k, runs, c, collect({id: r.id, sensor: s.id, source: src.name, samples: r.samples,
                                         missing: r.missing, sha256: r.sha256, defects: r.defects}) AS raw
            RETURN v {.id, .value, .quality, .layer, period_start: toString(v.period_start),
                      computed_at: toString(v.computed_at)} AS value, k.id AS kpi, runs,
                   collect({id: c.id, method: c.method, sha256: c.sha256, strokes_raw: c.strokes_raw,
                            strokes_clean: c.strokes_clean, duplicates_removed: c.duplicates_removed,
                            spikes_repaired: c.spikes_repaired, strokes_dropped: c.strokes_dropped,
                            samples_interpolated: c.samples_interpolated,
                            die_temp_imputed: c.die_temp_imputed, raw: raw}) AS cleaned""",
            {"id": value_id})
        if not rows:
            return None
        r = rows[0]
        cleaned = [c for c in r["cleaned"] if c["id"]]
        for c in cleaned:
            c["raw"] = sorted([x for x in c["raw"] if x["id"]], key=lambda x: x["id"])
            for k in [k for k, v in c.items() if v is None]:
                del c[k]
        return {**r["value"], "kpi": r["kpi"], "runs": r["runs"], "cleaned": cleaned}

    def worst_kpi(self, code: str, start: date, end: date, n: int = 5) -> list[dict[str, Any]]:
        return self.g.read("""
            MATCH (v:KPIValue)-[:VALUE_OF]->(k:KPI {code: $code, level: 'machine'})-[:MEASURES]->(m:Machine)
            WHERE v.period_start >= $start AND v.period_start <= $end
            RETURN m.id AS machine, round(avg(v.value), 4) AS mean, count(v) AS days
            ORDER BY mean ASC LIMIT $n""", {"code": code, "start": start, "end": end, "n": n})

    # --------------------------------------------------------------- quality
    def data_quality(self) -> dict[str, Any]:
        """Checks the panel would ask about: is every number traceable through the
        layers, are validity intervals well formed, and does each asset have exactly
        one parent at a time?"""
        one = lambda q: self.g.read(q)[0]
        q: dict[str, Any] = {}
        q["layer_counts"] = {r["label"]: r["c"] for r in self.g.read(
            "MATCH (n) WHERE n:RawData OR n:CleanData OR n:KPIValue "
            "RETURN labels(n)[0] AS label, count(*) AS c")}
        q["kpi_values_without_clean_data"] = one(
            "MATCH (v:KPIValue) WHERE NOT (v)-[:DERIVED_FROM]->(:CleanData) RETURN count(v) AS c")["c"]
        q["kpi_values_without_run"] = one(
            "MATCH (v:KPIValue) WHERE NOT (v)-[:GENERATED_BY]->(:Run) RETURN count(v) AS c")["c"]
        q["clean_without_raw"] = one(
            "MATCH (c:CleanData) WHERE NOT (c)-[:CLEANED_FROM]->(:RawData) RETURN count(c) AS c")["c"]
        q["raw_without_sensor"] = one(
            "MATCH (r:RawData) WHERE NOT (r)-[:RECORDED_BY]->(:Sensor) RETURN count(r) AS c")["c"]
        q["raw_unused"] = one(
            "MATCH (r:RawData) WHERE NOT ()-[:CLEANED_FROM]->(r) RETURN count(r) AS c")["c"]
        q["layer_violations"] = one("""
            MATCH (a)-[x:DERIVED_FROM|CLEANED_FROM]->(b)
            WHERE NOT ((a:KPIValue AND b:CleanData AND type(x) = 'DERIVED_FROM')
                    OR (a:CleanData AND b:RawData AND type(x) = 'CLEANED_FROM'))
            RETURN count(x) AS c""")["c"]
        q["sensors_with_no_raw_data"] = one("""
            MATCH (s:Sensor) WHERE NOT ()-[:RECORDED_BY]->(s) RETURN collect(s.id) AS ids""")["ids"]
        q["inverted_intervals"] = one(
            "MATCH ()-[r]->() WHERE r.valid_to IS NOT NULL AND r.valid_to <= r.valid_from "
            "RETURN count(r) AS c")["c"]
        q["overlapping_parents"] = one("""
            MATCH (m)-[a:PART_OF|INSTALLED_IN]->(p1), (m)-[b:PART_OF|INSTALLED_IN]->(p2)
            WHERE elementId(a) < elementId(b) AND a.valid_from IS NOT NULL AND b.valid_from IS NOT NULL
              AND a.valid_from < coalesce(b.valid_to, date('9999-12-31'))
              AND b.valid_from < coalesce(a.valid_to, date('9999-12-31'))
            RETURN count(*) AS c""")["c"]
        q["kpis_without_values"] = one(
            "MATCH (k:KPI) WHERE NOT ()-[:VALUE_OF]->(k) RETURN collect(k.id) AS ids")["ids"]
        q["values_estimated"] = one(
            "MATCH (v:KPIValue {quality: 'estimated'}) RETURN collect(v.id) AS ids")["ids"]
        q["cleaning_totals"] = one("""
            MATCH (c:CleanData) WHERE c.strokes_raw IS NOT NULL AND c.spikes_repaired IS NOT NULL
            RETURN sum(c.strokes_raw) AS strokes_raw, sum(c.duplicates_removed) AS duplicates_removed,
                   sum(c.spikes_repaired) AS spikes_repaired, sum(c.strokes_dropped) AS strokes_dropped,
                   sum(c.samples_interpolated) AS samples_interpolated,
                   sum(c.die_temp_imputed) AS die_temp_imputed, sum(c.strokes_clean) AS strokes_clean""")
        return q

    def counts(self) -> dict[str, Any]:
        nodes = self.g.read("MATCH (n) RETURN labels(n)[0] AS label, count(*) AS c ORDER BY label")
        rels = self.g.read("MATCH ()-[r]->() RETURN type(r) AS type, count(*) AS c ORDER BY type")
        return {"nodes": {r["label"]: r["c"] for r in nodes},
                "relationships": {r["type"]: r["c"] for r in rels}}
