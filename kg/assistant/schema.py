"""The graph schema as the language model sees it.

Kept short and exact. The model only gets labels, relationship types, property
names and the validity convention, never data values.
"""

SCHEMA = """\
Neo4j graph of a small FICTIONAL hot-forging shop (synthetic data). Node labels:
  (:Site {id, name})
  (:Line {id, name})                        ids: L1, L2
  (:Cell {id, name})                        ids: C1A, C1B, C1C, C2A, C2B
  (:Machine {id, name, type})               ids: H-101, H-201 (induction heaters), P-101, P-201
        (forge presses), P-102, P-202 (trim presses), R-101, R-102, R-201 (robots), F-101 (furnace)
  (:Tool {id, name})                        forging dies: DIE-A17, DIE-A18, DIE-B04
  (:Sensor {id, name, code, quantity, unit}) ids like P-101-FORCE, P-201-HYD, P-101-DIE_TEMP-2,
        H-101-PYRO, QMS-L1; code in FORCE, SPEED, DIE_TEMP, HYD, STROKES, STATE, PYRO, COIL,
        ZONE1, ZONE2, SCRAP
  (:Parameter {id, name, code, unit, value})  code in PLANNED, IDEAL_CT
  (:DataSource {id, name, system})          ids: SRC-PLC, SRC-HIST, SRC-QMS, SRC-MES
  (:KPI {id, code, name, unit, formula, level})  ids like P-101.OEE, H-201.FTC, L2.OEE;
        code in AVAIL, PERF, QUAL, OEE, EPP, HEALTH, FTC, EPB
  Data layers (lineage runs top to bottom):
  (:KPIValue {id, layer: 3, value, period_start: date, period_end: date, quality})
        quality is 'ok' or 'estimated'; ids like P-101.OEE@2026-12-01
  (:CleanData {id, layer: 2, day: date, method, strokes_raw, strokes_clean, duplicates_removed,
        spikes_repaired, strokes_dropped, samples_interpolated, die_temp_imputed, sha256})
  (:RawData {id, layer: 1, day: date, samples, missing, sha256, uri, defects})
  (:Run {id, kind, code_version, model})
  (:ChangeRequest {...})   -- managed by the application; never read or write it

Relationships:
  (:Cell)-[:PART_OF]->(:Line)-[:PART_OF]->(:Site)
  (:Machine)-[:PART_OF {valid_from, valid_to}]->(:Cell)
  (:Tool)-[:INSTALLED_IN {valid_from, valid_to}]->(:Machine)
  (:Sensor)-[:MOUNTED_ON {valid_from, valid_to}]->(:Machine|Tool)
  (:Sensor|Parameter)-[:PUBLISHES_TO]->(:DataSource)
  (:Parameter)-[:DEFINED_FOR]->(:Machine)
  (:KPI)-[:MEASURES]->(:Machine|Line)
  (:KPI)-[:COMPUTED_FROM {role, valid_from, valid_to}]->(:KPI|Sensor|Parameter)
  (:KPIValue)-[:VALUE_OF]->(:KPI)
  (:KPIValue)-[:DERIVED_FROM]->(:CleanData)-[:CLEANED_FROM]->(:RawData)
  (:RawData)-[:RECORDED_BY]->(:Sensor),  (:RawData)-[:INGESTED_VIA]->(:DataSource)
  (:CleanData)-[:DESCRIBES]->(:Machine)
  (:KPIValue)-[:GENERATED_BY]->(:Run)

Validity convention: valid_from and valid_to are Neo4j dates; valid_to IS NULL means
"still valid". A relationship r is valid on day d when
  r.valid_from <= d AND (r.valid_to IS NULL OR r.valid_to > d).
Production data covers 2026-11-30 to 2026-12-13. "Today" means date('2026-12-13').
"""

RULES = """\
Translate the user's question into ONE Cypher statement for Neo4j 5.
- Use query parameters ($name) for every literal the user supplied (ids, dates, numbers).
  Give parameter values as strings; convert dates in Cypher with date($param).
- Read questions: return a small table with readable column names, ORDER BY something
  sensible, and LIMIT 50 unless the user asks for an aggregate.
- Filter hierarchy relationships by the validity convention when a date is mentioned,
  and by "valid_to IS NULL" when the user asks about the present.
- Change requests (move, retire, install, flag): write ONE statement that makes the
  change while keeping history: close the old relationship by setting valid_to, then
  create the new one with valid_from. Never delete nodes, never use DETACH DELETE,
  procedures, LOAD CSV, schema commands or multiple statements. The application will
  hold the change for human approval; do not claim it has been applied.
- If the question cannot be answered from this schema, set intent to "unsupported" and
  leave cypher empty.
"""

EXAMPLES = [
    ("Which machines are on line 2 today?",
     "MATCH (m:Machine)-[p:PART_OF]->(c:Cell)-[:PART_OF]->(:Line {id: $line}) "
     "WHERE p.valid_to IS NULL RETURN c.id AS cell, m.id AS machine, m.name AS name "
     "ORDER BY cell, machine", {"line": "L2"}, "read"),
    ("What was the OEE of P-101 on 3 December?",
     "MATCH (v:KPIValue)-[:VALUE_OF]->(:KPI {id: $kpi}) WHERE v.period_start = date($day) "
     "RETURN v.id AS id, v.value AS oee, v.quality AS quality",
     {"kpi": "P-101.OEE", "day": "2026-12-03"}, "read"),
    ("Retire sensor P-201-HYD from 2026-12-14",
     "MATCH (s:Sensor {id: $sensor})-[r:MOUNTED_ON]->() WHERE r.valid_to IS NULL "
     "SET r.valid_to = date($day) RETURN s.id AS sensor, r.valid_to AS retired_from",
     {"sensor": "P-201-HYD", "day": "2026-12-14"}, "write"),
]
