"""Layer 1 (raw) -> layer 2 (cleaned) for forge-press stroke data.

Steps, in order, with every count recorded so the graph can show exactly what
cleaning did to each day of data:
  1. remove duplicated strokes (same stroke id twice; keep the first)
  2. repair single-sample spikes in the force curve
  3. drop strokes with more than 10 % of force samples missing
  4. linearly interpolate the remaining short gaps inside a curve
  5. impute missing die-temperature readings by interpolating across strokes
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from .simulator import PressDay

METHOD = ("dedupe(stroke_id) -> spike repair (2nd-difference > 8 robust SD and > 2000 kN) -> "
          "drop strokes >10% missing -> linear interpolation within curve -> "
          "die-temperature interpolation across strokes")
SPIKE_K = 8.0
SPIKE_FLOOR = 2000.0   # kN; the steepest legitimate corner of a curve is ~800 kN
MAX_MISSING = 0.10


@dataclass
class CleanDay:
    press: str
    day: int
    t: np.ndarray
    stroke_id: np.ndarray
    force: np.ndarray
    speed: np.ndarray
    billet_temp: np.ndarray
    die_temp: np.ndarray
    hyd_pressure: np.ndarray
    label: np.ndarray
    scrap: np.ndarray
    wear: np.ndarray
    trim_force: np.ndarray
    coil_kw: np.ndarray
    report: dict = field(default_factory=dict)


def _interp_rows(a: np.ndarray) -> tuple[np.ndarray, int]:
    a = a.copy()
    filled = 0
    x = np.arange(a.shape[1])
    for k in np.flatnonzero(np.isnan(a).any(axis=1)):
        bad = np.isnan(a[k])
        a[k, bad] = np.interp(x[bad], x[~bad], a[k, ~bad])
        filled += int(bad.sum())
    return a, filled


def _spikes(force: np.ndarray) -> tuple[np.ndarray, int]:
    """A spike is a sample far from the mean of its neighbours, measured against the
    robust spread of that same quantity at that sample index across the day."""
    f = force.copy()
    d2 = f[:, 1:-1] - 0.5 * (f[:, :-2] + f[:, 2:])
    med = np.nanmedian(d2, axis=0)
    mad = np.nanmedian(np.abs(d2 - med), axis=0) * 1.4826 + 1e-6
    hit = (np.abs(d2 - med) > SPIKE_K * np.maximum(mad, np.nanmedian(mad))) & (np.abs(d2 - med) > SPIKE_FLOOR)
    hit &= ~np.isnan(d2)
    a = np.nan_to_num(np.abs(d2 - med))
    peak = np.ones_like(hit)                       # a spike also disturbs its two neighbours
    peak[:, 1:] &= a[:, 1:] >= a[:, :-1]           # (at half the size), so only the local
    peak[:, :-1] &= a[:, :-1] >= a[:, 1:]          # maximum is the spike itself
    hit &= peak
    rows, cols = np.nonzero(hit)
    f[rows, cols + 1] = 0.5 * (f[rows, cols] + f[rows, cols + 2])
    return f, len(rows)


def clean(raw: PressDay) -> CleanDay:
    rep = {"strokes_raw": int(len(raw.stroke_id))}
    _, first = np.unique(raw.stroke_id, return_index=True)
    keep = np.sort(first)
    rep["duplicates_removed"] = int(len(raw.stroke_id) - len(keep))
    sel = lambda a: a[keep]

    force, speed = sel(raw.force), sel(raw.speed)
    force, rep["spikes_repaired"] = _spikes(force)

    missing = np.isnan(force).mean(axis=1)
    ok = missing <= MAX_MISSING
    rep["strokes_dropped"] = int((~ok).sum())
    force, speed = force[ok], speed[ok]
    force, f1 = _interp_rows(force)
    speed, f2 = _interp_rows(speed)
    rep["samples_interpolated"] = f1 + f2

    die = sel(raw.die_temp)[ok]
    gaps = np.isnan(die)
    if gaps.any():
        idx = np.arange(len(die))
        die = die.copy()
        die[gaps] = np.interp(idx[gaps], idx[~gaps], die[~gaps])
    rep["die_temp_imputed"] = int(gaps.sum())
    rep["strokes_clean"] = int(ok.sum())
    rep["method"] = METHOD

    pick = lambda a: sel(a)[ok]
    return CleanDay(press=raw.press, day=raw.day, t=pick(raw.t), stroke_id=pick(raw.stroke_id),
                    force=force, speed=speed, billet_temp=pick(raw.billet_temp), die_temp=die,
                    hyd_pressure=pick(raw.hyd_pressure), label=pick(raw.label),
                    scrap=pick(raw.scrap), wear=pick(raw.wear), trim_force=pick(raw.trim_force),
                    coil_kw=pick(raw.coil_kw), report=rep)
