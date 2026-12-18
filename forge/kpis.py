"""Layer 2 (cleaned) -> layer 3 (KPIs). Every formula is stated next to its code.

Counts (parts made, scrap) come from the PLC counter and the quality system,
which are independent of the historian, so a stroke whose curve was dropped
during cleaning still counts as a part made.
"""
from __future__ import annotations

import numpy as np

from .cleaning import CleanDay
from .simulator import N_SAMPLES, PLANNED_MIN, PRESSES, PressDay

CONTACT_S = 0.8          # duration represented by one 120-sample stroke curve
EFFICIENCY = 0.6         # hydraulic efficiency (wire-to-work)
IDLE_KW = 90.0           # hydraulic power pack idling
HEAT_S = 45.0            # induction heating time per billet
TEMP_WINDOW = (1150.0, 1250.0)
TRIM_CT = 17.0           # trim press ideal cycle time (s); it is paced by the forge press


def stroke_energy_kwh(c: CleanDay) -> np.ndarray:
    """Work per stroke = sum(F * v * dt); kN * mm/s * s = J."""
    dt = CONTACT_S / N_SAMPLES
    return (c.force * c.speed * dt).sum(axis=1) / EFFICIENCY / 3.6e6


def forge_press(raw: PressDay, c: CleanDay) -> dict[str, float]:
    ideal = PRESSES[raw.press]["ideal_ct"]
    total = len(np.unique(raw.stroke_id))
    _, first = np.unique(raw.stroke_id, return_index=True)
    scrap = int(raw.scrap[first].sum())
    good = total - scrap
    avail = raw.run_min / PLANNED_MIN                                 # run time / planned time
    perf = ideal * total / (raw.run_min * 60.0)                       # ideal CT x count / run time
    qual = good / total                                               # first-pass yield
    e = stroke_energy_kwh(c).mean() * total + IDLE_KW * raw.run_min / 60.0
    return {"AVAIL": avail, "PERF": perf, "QUAL": qual, "OEE": avail * perf * qual,
            "EPP": e / good, "_good": good, "_total": total}


def trim_press(raw: PressDay, forge_good: int, rng: np.random.Generator) -> dict[str, float]:
    run = raw.run_min - rng.uniform(2, 8)            # trim press stops a little more than the forge press
    trim_scrap = int(rng.binomial(forge_good, 0.003))
    good = forge_good - trim_scrap
    avail = run / PLANNED_MIN
    perf = TRIM_CT * forge_good / (run * 60.0)
    qual = good / forge_good
    return {"AVAIL": avail, "PERF": perf, "QUAL": qual, "OEE": avail * perf * qual,
            "_good": good, "_run": run}


def heater(c: CleanDay) -> dict[str, float]:
    t = c.billet_temp
    ftc = float(((t >= TEMP_WINDOW[0]) & (t <= TEMP_WINDOW[1])).mean())
    return {"FTC": ftc, "EPB": float((c.coil_kw * HEAT_S / 3600.0).mean())}


def line_oee(good_out: int) -> float:
    """Good parts leaving the line x bottleneck ideal cycle time / planned time."""
    return good_out * 18.0 / (PLANNED_MIN * 60.0)
