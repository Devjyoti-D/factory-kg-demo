"""Generate the whole synthetic forge-shop data set and write it to data/forge/.

    python -m forge.generate

Layout written (all synthetic, all regenerable from the seed):
    data/forge/raw/<date>/<asset>.npz      layer 1: one array per sensor
    data/forge/clean/<date>/<asset>.npz    layer 2: cleaned arrays
    data/forge/labels/<date>/<press>.npz   ground truth for the anomaly study only
    data/forge/summary.json                every KPI value and cleaning report
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from . import kpis
from .cleaning import METHOD, clean
from .simulator import DAYS, PLANNED_MIN, PRESSES, day, simulate_all

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "forge"

LINE_ASSETS = {  # line -> heater, forge press, trim press
    "L1": ("H-101", "P-101", "P-102"),
    "L2": ("H-201", "P-201", "P-202"),
}


def sha(a: np.ndarray) -> str:
    return hashlib.sha256(np.ascontiguousarray(a).tobytes()).hexdigest()


@dataclass
class Generated:
    raw: list[dict] = field(default_factory=list)      # one per (sensor, day)
    clean: list[dict] = field(default_factory=list)    # one per (asset, day)
    values: list[dict] = field(default_factory=list)   # one per (kpi, day)


def _write(path: Path, arrays: dict[str, np.ndarray]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(path, **arrays)


def generate(seed: int = 7, write: bool = True) -> Generated:
    rng = np.random.default_rng(seed + 1000)
    sim = simulate_all(seed)
    g = Generated()

    def raw_rec(asset, sensor, i, arr, source, defects=None):
        d = day(i).isoformat()
        g.raw.append({"id": f"RAW-{sensor}-{d}", "sensor": sensor, "asset": asset, "day": day(i),
                      "samples": int(np.size(arr)), "missing": int(np.isnan(arr).sum()) if arr.dtype.kind == "f" else 0,
                      "sha256": sha(arr), "uri": f"data/forge/raw/{d}/{asset}.npz#{sensor.split(asset + '-')[-1]}",
                      "source": source, "defects": json.dumps(defects or {})})
        return g.raw[-1]["id"]

    def clean_rec(asset, i, arrays, raw_ids, report, method):
        d = day(i).isoformat()
        g.clean.append({"id": f"CLEAN-{asset}-{d}", "asset": asset, "day": day(i), "method": method,
                        "sha256": sha(np.concatenate([np.ravel(a).astype(float) for a in arrays.values()])),
                        "uri": f"data/forge/clean/{d}/{asset}.npz", "raw_ids": raw_ids, **report})
        if write:
            _write(OUT / "clean" / d / f"{asset}.npz", arrays)
        return g.clean[-1]["id"]

    def value(kpi, i, v, clean_ids, quality="ok"):
        d = day(i).isoformat()
        g.values.append({"id": f"{kpi}@{d}", "kpi": kpi, "day": day(i), "value": round(float(v), 5),
                         "clean_ids": clean_ids, "quality": quality})

    for i in range(DAYS):
        d = day(i).isoformat()
        for line, (heater, press, trim) in LINE_ASSETS.items():
            r = sim[(press, i)]
            c = clean(r)
            die_sensor = f"{press}-DIE_TEMP-2" if press == "P-101" and day(i) >= day(6) else (
                f"{press}-DIE_TEMP-1" if press == "P-101" else f"{press}-DIE_TEMP")

            # ---------------- layer 1: raw, one record per sensor -----------------
            state = np.array([r.run_min, r.down_min, r.stops], float)
            raws = {
                "FORCE": raw_rec(press, f"{press}-FORCE", i, r.force, "SRC-HIST",
                                 {k: r.defects[k] for k in ("spikes", "short_dropouts", "long_dropouts")}),
                "SPEED": raw_rec(press, f"{press}-SPEED", i, r.speed, "SRC-HIST"),
                "DIE_TEMP": raw_rec(press, die_sensor, i, r.die_temp, "SRC-HIST",
                                    {"gap_strokes": r.defects["gap_strokes"]}),
                "HYD": raw_rec(press, f"{press}-HYD", i, r.hyd_pressure, "SRC-HIST"),
                "STROKES": raw_rec(press, f"{press}-STROKES", i, r.stroke_id.astype(float), "SRC-PLC",
                                   {"duplicates": r.defects["duplicates"]}),
                "STATE": raw_rec(press, f"{press}-STATE", i, state, "SRC-PLC"),
            }
            h_raw = [raw_rec(heater, f"{heater}-PYRO", i, r.billet_temp, "SRC-HIST"),
                     raw_rec(heater, f"{heater}-COIL", i, r.coil_kw, "SRC-HIST")]
            t_raw = [raw_rec(trim, f"{trim}-FORCE", i, r.trim_force, "SRC-HIST"),
                     raw_rec(trim, f"{trim}-STROKES", i, r.stroke_id.astype(float), "SRC-PLC"),
                     raw_rec(trim, f"{trim}-STATE", i, state, "SRC-PLC")]
            q_raw = raw_rec(press, f"QMS-{line}", i, r.scrap.astype(float), "SRC-QMS")
            if write:
                _write(OUT / "raw" / d / f"{press}.npz", {
                    "FORCE": r.force, "SPEED": r.speed, "DIE_TEMP": r.die_temp, "HYD": r.hyd_pressure,
                    "STROKES": r.stroke_id, "T": r.t, "STATE": state})
                _write(OUT / "raw" / d / f"{heater}.npz", {"PYRO": r.billet_temp, "COIL": r.coil_kw})
                _write(OUT / "raw" / d / f"{trim}.npz", {"FORCE": r.trim_force, "STROKES": r.stroke_id, "STATE": state})
                _write(OUT / "raw" / d / f"QMS-{line}.npz", {"SCRAP": r.scrap})
                _write(OUT / "labels" / d / f"{press}.npz", {"label": c.label, "wear": c.wear,
                                                            "stroke_id": c.stroke_id})

            # ---------------- layer 2: cleaned, one record per asset ----------------
            report = {k: v for k, v in c.report.items() if k != "method"}
            p_clean = clean_rec(press, i, {"force": c.force, "speed": c.speed, "die_temp": c.die_temp,
                                           "hyd": c.hyd_pressure, "billet_temp": c.billet_temp,
                                           "t": c.t, "stroke_id": c.stroke_id},
                                list(raws.values()) + [h_raw[0], q_raw], report, METHOD)
            h_clean = clean_rec(heater, i, {"billet_temp": c.billet_temp, "coil_kw": c.coil_kw}, h_raw,
                                {"strokes_raw": report["strokes_raw"], "duplicates_removed": report["duplicates_removed"],
                                 "strokes_clean": report["strokes_clean"]}, "dedupe(stroke_id)")
            t_clean = clean_rec(trim, i, {"force": c.trim_force}, t_raw + [q_raw],
                                {"strokes_raw": report["strokes_raw"], "duplicates_removed": report["duplicates_removed"],
                                 "strokes_clean": report["strokes_clean"]}, "dedupe(stroke_id)")

            # ---------------- layer 3: KPIs ------------------------------------------
            fk = kpis.forge_press(r, c)
            for code in ("AVAIL", "PERF", "QUAL", "OEE"):
                value(f"{press}.{code}", i, fk[code], [p_clean])
            value(f"{press}.EPP", i, fk["EPP"], [p_clean],
                  "estimated" if report["strokes_dropped"] / report["strokes_clean"] > 0.002 else "ok")
            tk = kpis.trim_press(r, fk["_good"], rng)
            for code in ("AVAIL", "PERF", "QUAL", "OEE"):
                value(f"{trim}.{code}", i, tk[code], [t_clean])
            hk = kpis.heater(c)
            value(f"{heater}.FTC", i, hk["FTC"], [h_clean])
            value(f"{heater}.EPB", i, hk["EPB"], [h_clean])
            value(f"{line}.OEE", i, kpis.line_oee(tk["_good"]), [p_clean, t_clean])

        # robots and the furnace: simple daily records
        for robot in ("R-101", "R-102", "R-201"):
            run = PLANNED_MIN - float(np.clip(rng.gamma(2.0, 6.0), 2, 200))
            arr = np.array([run])
            rid = raw_rec(robot, f"{robot}-STATE", i, arr, "SRC-PLC")
            cid = clean_rec(robot, i, {"run_min": arr}, [rid], {}, "validated (no change)")
            value(f"{robot}.AVAIL", i, run / PLANNED_MIN, [cid])
            if write:
                _write(OUT / "raw" / d / f"{robot}.npz", {"STATE": arr})
        z = 860.0 + rng.normal(0, 2.5, (2, PLANNED_MIN))
        if i == 10:
            z[1, 300:340] += 22.0                                  # a 40-minute over-temperature excursion
        zr = [raw_rec("F-101", f"F-101-ZONE{k + 1}", i, z[k], "SRC-HIST") for k in range(2)]
        zc = clean_rec("F-101", i, {"zone1": z[0], "zone2": z[1]}, zr, {}, "validated (no change)")
        value("F-101.FTC", i, float((np.abs(z - 860.0) <= 10.0).mean()), [zc])
        if write:
            _write(OUT / "raw" / d / "F-101.npz", {"ZONE1": z[0], "ZONE2": z[1]})

    if write:
        OUT.mkdir(parents=True, exist_ok=True)
        (OUT / "summary.json").write_text(json.dumps(
            {"raw": len(g.raw), "clean": len(g.clean), "values": g.values,
             "cleaning": [{k: v for k, v in c.items() if k not in ("raw_ids",)} for c in g.clean
                          if c["asset"] in PRESSES]}, default=str, indent=1))
    return g


if __name__ == "__main__":
    out = generate()
    print(f"raw records {len(out.raw)}, clean records {len(out.clean)}, KPI values {len(out.values)}")
