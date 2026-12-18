"""Turn the synthetic forge-shop data into graph nodes and relationships.

The plant is FICTIONAL and all data is SYNTHETIC (see forge/simulator.py).

The graph is organised in layers, with lineage links between them:

    layer 3   KPIValue   --DERIVED_FROM-->  CleanData      --GENERATED_BY--> Run
    layer 2   CleanData  --CLEANED_FROM-->  RawData
    layer 1   RawData    --RECORDED_BY--->  Sensor,  --INGESTED_VIA--> DataSource
    context   Site > Line > Cell > Machine (> Tool) > Sensor, with validity dates

Stories planted in the data:
  * P-201's die (DIE-B04) wears through week 2: peak force, scrap and stops rise.
  * P-101's die is changed on 2026-12-06 (DIE-A17 -> DIE-A18); the die thermocouple
    is replaced with it, so lineage of P-101's KPIs depends on the date.
  * P-101's new thermocouple works loose and drifts upward on 10-12 Dec.
  * Robot R-102 is redeployed from line 1 to line 2 on 2026-12-03.
  * P-201's historian loses die temperature for an hour on 2026-12-09.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone

from forge.generate import Generated, generate
from forge.simulator import DIE_CHANGE, START

COMMISSIONED = date(2025, 1, 6)
MOVE_DAY = date(2026, 12, 3)
KPI_ENGINE = "kpi-engine 1.0"

SITE = {"id": "SITE-1", "name": "Demo Forge (fictional)"}
LINES = [{"id": "L1", "name": "Hot forging line 1"}, {"id": "L2", "name": "Hot forging line 2"}]
CELLS = [
    {"id": "C1A", "name": "Billet heating", "line": "L1"},
    {"id": "C1B", "name": "Forming", "line": "L1"},
    {"id": "C1C", "name": "Heat treatment", "line": "L1"},
    {"id": "C2A", "name": "Billet heating", "line": "L2"},
    {"id": "C2B", "name": "Forming", "line": "L2"},
]
MACHINES = [
    {"id": "H-101", "name": "Induction billet heater 1", "type": "Induction heater", "cell": "C1A"},
    {"id": "P-101", "name": "Forge press 1 (16 MN)", "type": "Hydraulic forge press", "cell": "C1B"},
    {"id": "P-102", "name": "Trim press 1", "type": "Trim press", "cell": "C1B"},
    {"id": "R-101", "name": "Transfer robot 1", "type": "Robot", "cell": "C1B"},
    {"id": "R-102", "name": "Transfer robot 2", "type": "Robot", "cell": "C1B"},
    {"id": "F-101", "name": "Heat-treatment furnace", "type": "Furnace", "cell": "C1C"},
    {"id": "H-201", "name": "Induction billet heater 2", "type": "Induction heater", "cell": "C2A"},
    {"id": "P-201", "name": "Forge press 2 (16 MN)", "type": "Hydraulic forge press", "cell": "C2B"},
    {"id": "P-202", "name": "Trim press 2", "type": "Trim press", "cell": "C2B"},
    {"id": "R-201", "name": "Transfer robot 3", "type": "Robot", "cell": "C2B"},
]
TOOLS = [
    {"id": "DIE-A17", "name": "Closed die A17", "press": "P-101", "from": COMMISSIONED, "to": DIE_CHANGE},
    {"id": "DIE-A18", "name": "Closed die A18", "press": "P-101", "from": DIE_CHANGE, "to": None},
    {"id": "DIE-B04", "name": "Closed die B04", "press": "P-201", "from": COMMISSIONED, "to": None},
]
SOURCES = [
    {"id": "SRC-PLC", "name": "PLC / OPC UA gateway", "system": "OT"},
    {"id": "SRC-HIST", "name": "Process historian", "system": "OT"},
    {"id": "SRC-QMS", "name": "Quality management system", "system": "IT"},
    {"id": "SRC-MES", "name": "Manufacturing execution system", "system": "IT"},
]

# code -> (name, quantity, unit, source)
SENSOR_TYPES = {
    "FORCE": ("Load cell (press force)", "force", "kN", "SRC-HIST"),
    "SPEED": ("Ram speed encoder", "speed", "mm/s", "SRC-HIST"),
    "DIE_TEMP": ("Die thermocouple", "temperature", "degC", "SRC-HIST"),
    "HYD": ("Hydraulic pressure transmitter", "pressure", "bar", "SRC-HIST"),
    "STROKES": ("Stroke counter", "count", "strokes", "SRC-PLC"),
    "STATE": ("Machine state", "state", "enum", "SRC-PLC"),
    "PYRO": ("Billet pyrometer", "temperature", "degC", "SRC-HIST"),
    "COIL": ("Coil power meter", "power", "kW", "SRC-HIST"),
    "ZONE1": ("Zone 1 thermocouple", "temperature", "degC", "SRC-HIST"),
    "ZONE2": ("Zone 2 thermocouple", "temperature", "degC", "SRC-HIST"),
}
SENSORS_BY_TYPE = {
    "Hydraulic forge press": ["FORCE", "SPEED", "HYD", "STROKES", "STATE"],   # DIE_TEMP sits on the die
    "Trim press": ["FORCE", "STROKES", "STATE"],
    "Induction heater": ["PYRO", "COIL"],
    "Robot": ["STATE"],
    "Furnace": ["ZONE1", "ZONE2"],
}

# KPI code -> (name, unit, formula, inputs as (kind, code, role))
KPI_TYPES = {
    "AVAIL": ("Availability", "ratio", "run_time / planned_time",
              [("param", "PLANNED", "denominator"), ("sensor", "STATE", "run time")]),
    "PERF": ("Performance", "ratio", "ideal_cycle_time * part_count / run_time",
             [("param", "IDEAL_CT", "factor"), ("sensor", "STROKES", "part count"), ("sensor", "STATE", "run time")]),
    "QUAL": ("Quality (first-pass yield)", "ratio", "(parts - scrap) / parts",
             [("sensor", "STROKES", "part count"), ("qms", None, "scrap")]),
    "OEE": ("Overall equipment effectiveness", "ratio", "availability * performance * quality",
            [("kpi", "AVAIL", "factor"), ("kpi", "PERF", "factor"), ("kpi", "QUAL", "factor")]),
    "EPP": ("Energy per good part", "kWh/part", "(sum(F * v * dt) / efficiency + idle power * run_time) / good parts",
            [("sensor", "FORCE", "work"), ("sensor", "SPEED", "work"), ("sensor", "STATE", "idle energy"),
             ("kpi", "QUAL", "good parts")]),
    "HEALTH": ("Press health: anomaly alarm rate (two-stage autoencoder)", "fraction of strokes",
               "share of strokes whose two-stage autoencoder score exceeds the threshold calibrated "
               "for a 1% false-alarm rate on validation data",
               [("sensor", "FORCE", "model input"), ("sensor", "SPEED", "model input"),
                ("sensor", "DIE_TEMP", "model input"), ("sensor", "HYD", "model input")]),
    "FTC": ("Temperature compliance", "ratio", "share of readings inside the specified window", []),
    "EPB": ("Heating energy per billet", "kWh/billet", "mean(coil power * heating time)",
            [("sensor", "COIL", "energy")]),
}
KPIS_BY_TYPE = {
    "Hydraulic forge press": ["AVAIL", "PERF", "QUAL", "OEE", "EPP", "HEALTH"],
    "Trim press": ["AVAIL", "PERF", "QUAL", "OEE"],
    "Induction heater": ["FTC", "EPB"],
    "Robot": ["AVAIL"],
    "Furnace": ["FTC"],
}
FTC_INPUTS = {"Induction heater": [("sensor", "PYRO", "billet temperature")],
              "Furnace": [("sensor", "ZONE1", "zone temperature"), ("sensor", "ZONE2", "zone temperature")]}


@dataclass
class FactoryData:
    nodes: dict[str, list[dict]] = field(default_factory=dict)
    rels: dict[str, list[dict]] = field(default_factory=dict)

    def add(self, label: str, **props) -> dict:
        self.nodes.setdefault(label, []).append(props)
        return props

    def link(self, rel: str, src: str, dst: str, **props) -> None:
        self.rels.setdefault(rel, []).append({"src": src, "dst": dst, "props": props})


def die_sensors(press: str) -> list[tuple[str, str, date, date | None]]:
    """(sensor id, die id, valid_from, valid_to) for each die thermocouple."""
    if press == "P-101":
        return [("P-101-DIE_TEMP-1", "DIE-A17", COMMISSIONED, DIE_CHANGE),
                ("P-101-DIE_TEMP-2", "DIE-A18", DIE_CHANGE, None)]
    return [("P-201-DIE_TEMP", "DIE-B04", COMMISSIONED, None)]


def build(seed: int = 7, data: Generated | None = None) -> FactoryData:
    data = data or generate(seed)
    g = FactoryData()
    machine_type = {m["id"]: m["type"] for m in MACHINES}

    # ---------------- context: asset hierarchy with validity -------------------
    g.add("Site", **SITE)
    for ln in LINES:
        g.add("Line", **ln)
        g.link("PART_OF", ln["id"], SITE["id"])
    for c in CELLS:
        g.add("Cell", id=c["id"], name=c["name"])
        g.link("PART_OF", c["id"], c["line"])
    for s in SOURCES:
        g.add("DataSource", **s)
    for m in MACHINES:
        g.add("Machine", id=m["id"], name=m["name"], type=m["type"])
        if m["id"] == "R-102":
            g.link("PART_OF", "R-102", "C1B", valid_from=COMMISSIONED, valid_to=MOVE_DAY)
            g.link("PART_OF", "R-102", "C2B", valid_from=MOVE_DAY, valid_to=None)
        else:
            g.link("PART_OF", m["id"], m["cell"], valid_from=COMMISSIONED, valid_to=None)
        for code in SENSORS_BY_TYPE[m["type"]]:
            name, qty, unit, src = SENSOR_TYPES[code]
            sid = f"{m['id']}-{code}"
            g.add("Sensor", id=sid, name=f"{m['name']} {name.lower()}", code=code, quantity=qty, unit=unit)
            g.link("MOUNTED_ON", sid, m["id"], valid_from=COMMISSIONED, valid_to=None)
            g.link("PUBLISHES_TO", sid, src)
        for code, name, unit, val in (("PLANNED", "Planned production time", "min", 960),
                                      ("IDEAL_CT", "Ideal cycle time", "s", 18 if m["type"] == "Hydraulic forge press" else 17)):
            pid = f"{m['id']}-{code}"
            g.add("Parameter", id=pid, name=name, code=code, unit=unit, value=val)
            g.link("DEFINED_FOR", pid, m["id"])
            g.link("PUBLISHES_TO", pid, "SRC-MES")
    for t in TOOLS:
        g.add("Tool", id=t["id"], name=t["name"], type="Closed forging die")
        g.link("INSTALLED_IN", t["id"], t["press"], valid_from=t["from"], valid_to=t["to"])
    for press in ("P-101", "P-201"):
        for sid, die, vf, vt in die_sensors(press):
            g.add("Sensor", id=sid, name=f"Die thermocouple ({die})", code="DIE_TEMP",
                  quantity="temperature", unit="degC")
            g.link("MOUNTED_ON", sid, die, valid_from=vf, valid_to=vt)
            g.link("PUBLISHES_TO", sid, "SRC-HIST")
    for line in ("L1", "L2"):
        g.add("Sensor", id=f"QMS-{line}", name=f"Final inspection, line {line[-1]}", code="SCRAP",
              quantity="count", unit="parts")
        g.link("PUBLISHES_TO", f"QMS-{line}", "SRC-QMS")
        g.link("MOUNTED_ON", f"QMS-{line}", "P-101" if line == "L1" else "P-201",
               valid_from=COMMISSIONED, valid_to=None)

    # ---------------- KPI definitions (semantic lineage) ----------------------
    for m in MACHINES:
        for code in KPIS_BY_TYPE[m["type"]]:
            name, unit, formula, inputs = KPI_TYPES[code]
            if code == "FTC":
                inputs = FTC_INPUTS[m["type"]]
            kid = f"{m['id']}.{code}"
            g.add("KPI", id=kid, code=code, name=f"{name} - {m['id']}", unit=unit, formula=formula, level="machine")
            g.link("MEASURES", kid, m["id"])
            for kind, icode, role in inputs:
                if kind == "kpi":
                    g.link("COMPUTED_FROM", kid, f"{m['id']}.{icode}", role=role, valid_from=COMMISSIONED, valid_to=None)
                elif kind == "param":
                    g.link("COMPUTED_FROM", kid, f"{m['id']}-{icode}", role=role, valid_from=COMMISSIONED, valid_to=None)
                elif kind == "qms":
                    qline = "L1" if m["id"] in ("P-101", "P-102") else "L2"
                    g.link("COMPUTED_FROM", kid, f"QMS-{qline}", role=role, valid_from=COMMISSIONED, valid_to=None)
                elif icode == "DIE_TEMP":
                    for sid, _, vf, vt in die_sensors(m["id"]):
                        g.link("COMPUTED_FROM", kid, sid, role=role, valid_from=vf, valid_to=vt)
                else:
                    g.link("COMPUTED_FROM", kid, f"{m['id']}-{icode}", role=role, valid_from=COMMISSIONED, valid_to=None)
    for line, members in (("L1", ("P-101", "P-102")), ("L2", ("P-201", "P-202"))):
        kid = f"{line}.OEE"
        g.add("KPI", id=kid, code="OEE", name=f"Line OEE - {line}", unit="ratio",
              formula="good parts leaving the trim press * bottleneck ideal cycle time / planned time",
              level="line")
        g.link("MEASURES", kid, line)
        for mid in members:
            g.link("COMPUTED_FROM", kid, f"{mid}.OEE", role="line input", valid_from=COMMISSIONED, valid_to=None)

    # ---------------- layer 1: raw data ------------------------------------------
    for r in data.raw:
        g.add("RawData", id=r["id"], layer=1, day=r["day"], samples=r["samples"], missing=r["missing"],
              sha256=r["sha256"], uri=r["uri"], defects=r["defects"], synthetic=True)
        g.link("RECORDED_BY", r["id"], r["sensor"])
        g.link("INGESTED_VIA", r["id"], r["source"])

    # ---------------- layer 2: cleaned data --------------------------------------
    for c in data.clean:
        props = {k: v for k, v in c.items() if k not in ("raw_ids", "asset")}
        g.add("CleanData", layer=2, synthetic=True, **props)
        g.link("DESCRIBES", c["id"], c["asset"])
        for rid in c["raw_ids"]:
            g.link("CLEANED_FROM", c["id"], rid)

    # ---------------- layer 3: KPI values + runs ----------------------------------
    days = sorted({v["day"] for v in data.values})
    for d in days:
        run_id = f"RUN-KPI-{d.isoformat()}"
        end = datetime.combine(d + timedelta(days=1), datetime.min.time(), tzinfo=timezone.utc) + timedelta(hours=2, minutes=5)
        g.add("Run", id=run_id, kind="Daily KPI batch", code_version=KPI_ENGINE,
              started_at=end - timedelta(minutes=5), ended_at=end)
    for v in data.values:
        d = v["day"]
        g.add("KPIValue", id=v["id"], layer=3, value=v["value"], period_start=d, period_end=d + timedelta(days=1),
              quality=v["quality"], computed_at=datetime.combine(d + timedelta(days=1), datetime.min.time(),
                                                                 tzinfo=timezone.utc) + timedelta(hours=2, minutes=5))
        g.link("VALUE_OF", v["id"], v["kpi"])
        g.link("GENERATED_BY", v["id"], f"RUN-KPI-{d.isoformat()}")
        for cid in v["clean_ids"]:
            g.link("DERIVED_FROM", v["id"], cid)
    g.generated = data
    return g
