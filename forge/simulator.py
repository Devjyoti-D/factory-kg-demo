"""SYNTHETIC hot-forging simulator for a FICTIONAL forge shop.

Every number produced here is simulated. The physics is deliberately simple
(enough to give realistic-looking, internally consistent data), not a validated
process model. One simulator feeds everything in the project: the raw layer of
the knowledge graph, the cleaned layer, the KPIs and the autoencoder study.

Per forge-press stroke it produces
  * a force curve and a ram-speed curve (120 samples over the stroke),
  * billet temperature (pyrometer at the induction heater exit),
  * die temperature (thermocouple in the die) and peak hydraulic pressure,
  * a ground-truth label (normal or one of the fault types below), never shown
    to the models during training.

Process faults (what the anomaly detector should find)
  cold_billet         billet 90-140 degC too cold -> higher flow stress, higher force
  misplaced_billet    billet off-centre -> early contact and an asymmetric force bump
  lube_failure        die lubricant missed -> friction up, late-stage force up
  hydraulic_dip       supply pressure sag -> slower ram, stretched force curve
  die_wear            P-201, week 2: friction rises slowly over thousands of strokes
  thermocouple_drift  P-101, 10-12 Dec: the die thermocouple fitted at the die change
                      works loose and its reading drifts upward

Data-quality defects (what the cleaning layer should repair, not process faults)
  single-sample spikes, short dropouts (NaN runs), long dropouts, duplicated
  strokes, and a one-hour historian gap in P-201's die temperature on 9 Dec.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

import numpy as np

START = date(2026, 11, 30)
DAYS = 14
PLANNED_MIN = 960                 # two 8-hour shifts
N_SAMPLES = 120                   # samples per stroke curve
U = np.linspace(0.0, 1.0, N_SAMPLES)

FAULTS = ["normal", "cold_billet", "misplaced_billet", "lube_failure", "hydraulic_dip",
          "die_wear", "thermocouple_drift"]
SUDDEN_RATES = {"cold_billet": 0.006, "misplaced_billet": 0.004, "lube_failure": 0.004,
                "hydraulic_dip": 0.004}
DIE_CHANGE = date(2026, 12, 6)     # P-101 gets a new die (and a new die thermocouple)
WEAR_START_DAY = 7                 # P-201 die wear starts on 7 Dec
WEAR_MAX = 0.14                    # friction increase reached on the last day
WEAR_LABEL = 0.04                  # wear above this counts as a fault
DRIFT_DAYS = (10, 12)              # P-101 thermocouple drift, days 10..12 inclusive (new, loose sensor)
DRIFT_MAX = 30.0                   # degC
DRIFT_LABEL = 8.0
GAP = ("P-201", 9)                 # historian gap: P-201 die temperature, day 9

PRESSES = {  # forge presses: nominal peak force (kN), ideal cycle time (s)
    "P-101": {"f_nom": 16000.0, "ideal_ct": 18.0, "line": "L1"},
    "P-201": {"f_nom": 16000.0, "ideal_ct": 18.0, "line": "L2"},
}


def day(i: int) -> date:
    return START + timedelta(days=i)


@dataclass
class PressDay:
    """Raw (uncleaned) stroke data for one forge press on one day."""
    press: str
    day: int
    t: np.ndarray            # seconds since 00:00 for each stroke
    stroke_id: np.ndarray
    force: np.ndarray        # (n, 120) kN
    speed: np.ndarray        # (n, 120) mm/s
    billet_temp: np.ndarray  # (n,) degC
    die_temp: np.ndarray     # (n,) degC (reading, includes any drift)
    hyd_pressure: np.ndarray # (n,) bar
    label: np.ndarray        # (n,) index into FAULTS  (ground truth)
    scrap: np.ndarray        # (n,) bool, from the quality system
    wear: np.ndarray         # (n,) true die-wear level (ground truth)
    run_min: float
    down_min: float
    stops: int
    trim_force: np.ndarray   # (n,) peak force at the trim press, kN
    coil_kw: np.ndarray      # (n,) induction heater power while heating that billet
    defects: dict            # counts of injected data-quality defects


def force_curve(fp, u0, bump, late, stretch):
    """Vectorised force curves. All arguments are (n,) arrays; returns (n, 120)."""
    u = U[None, :] ** stretch[:, None]                      # time warp for slow strokes
    x = np.clip((u - u0[:, None]) / (0.92 - u0[:, None]), 0.0, 1.0)
    shape = 0.22 * x ** 1.5 + 0.78 * x ** 9                 # upsetting, then flash filling
    shape = shape * (1.0 + late[:, None] * x ** 3)          # extra friction near the end
    shape = shape + bump[:, None] * np.exp(-((x - 0.3) / 0.07) ** 2) * (x > 0)
    release = np.clip((1.0 - U[None, :]) / 0.08, 0.0, 1.0)  # unloading at the end
    return fp[:, None] * shape * np.where(U[None, :] > 0.92, release, 1.0)


def simulate_press_day(press: str, i: int, rng: np.random.Generator) -> PressDay:
    cfg = PRESSES[press]
    d = day(i)

    # ---- die wear (true state) and availability ------------------------------
    wearing = press == "P-201" and i >= WEAR_START_DAY
    w0 = WEAR_MAX * (i - WEAR_START_DAY) / (DAYS - WEAR_START_DAY) if wearing else 0.0
    w1 = WEAR_MAX * (i + 1 - WEAR_START_DAY) / (DAYS - WEAR_START_DAY) if wearing else 0.0
    if press == "P-101" and d < DIE_CHANGE:       # normal, harmless wear on the old die
        w0, w1 = 0.005 * i, 0.005 * (i + 1)
    stops = rng.poisson(3.0) + (int(rng.poisson(4.0 * w1 / WEAR_MAX * 2)) if wearing else 0)
    if press == "P-101" and d == DIE_CHANGE:
        stops += 1                                   # the die change itself
    durations = rng.gamma(2.0, 9.0, size=stops)
    if press == "P-101" and d == DIE_CHANGE:
        durations[-1] = 95.0                         # die change takes ~1.5 h
    down = float(np.clip(durations.sum(), 4.0, 500.0))
    run = PLANNED_MIN - down
    speed_factor = rng.uniform(0.90, 0.97) - (0.05 * w1 / WEAR_MAX if wearing else 0.0)
    n = int(run * 60.0 / (cfg["ideal_ct"] / speed_factor))

    # stroke timestamps: shift start 06:00, with stops inserted at random strokes
    gaps = np.full(n, cfg["ideal_ct"] / speed_factor) + rng.normal(0, 0.4, n)
    stop_at = rng.choice(n, size=stops, replace=False) if stops else np.array([], int)
    gaps[stop_at] += durations * 60.0
    t = 6 * 3600 + np.cumsum(gaps)
    wear = np.linspace(w0, w1, n)

    # ---- per-stroke process state --------------------------------------------
    label = np.zeros(n, dtype=np.int8)
    for name, rate in SUDDEN_RATES.items():
        hit = (rng.random(n) < rate) & (label == 0)
        label[hit] = FAULTS.index(name)
    is_ = {name: label == FAULTS.index(name) for name in SUDDEN_RATES}

    billet = rng.normal(1200.0, 12.0, n)
    billet[is_["cold_billet"]] -= rng.uniform(90, 140, is_["cold_billet"].sum())
    flow = np.exp(-0.0025 * (billet - 1200.0))                # colder steel is stiffer
    friction = 1.0 + 0.9 * wear + 0.12 * is_["lube_failure"]
    vol = rng.normal(1.0, 0.008, n)                            # billet volume scatter
    fp = cfg["f_nom"] * flow * friction * vol * (1 + rng.normal(0, 0.012, n))

    u0 = np.full(n, 0.15) + rng.normal(0, 0.004, n)
    u0[is_["misplaced_billet"]] -= rng.uniform(0.05, 0.08, is_["misplaced_billet"].sum())
    bump = np.where(is_["misplaced_billet"], rng.uniform(0.12, 0.2, n), 0.0)
    late = np.where(is_["lube_failure"], rng.uniform(0.10, 0.16, n), 0.0) + 0.6 * wear
    stretch = np.where(is_["hydraulic_dip"], rng.uniform(1.12, 1.22, n), 1.0)
    force = force_curve(fp, u0, bump, late, stretch)
    force += rng.normal(0, 25.0, force.shape)                  # load-cell noise

    v0 = 260.0 * rng.normal(1.0, 0.01, n)
    speed = v0[:, None] * (1.0 - 0.55 * force / cfg["f_nom"]) * np.where(U[None, :] > 0.92, 0.0, 1.0)
    dip = is_["hydraulic_dip"][:, None] & (U[None, :] > 0.3) & (U[None, :] < 0.85)
    speed = np.where(dip, speed * 0.78, speed) + rng.normal(0, 2.0, speed.shape)

    hyd = 280.0 * fp / cfg["f_nom"] * rng.normal(1.0, 0.01, n)
    hyd[is_["hydraulic_dip"]] *= 0.9

    # die temperature: first-order heating each stroke, cooling during stops
    die = np.empty(n)
    temp = 180.0 if (press == "P-101" and d == DIE_CHANGE) else 230.0
    stopped = np.zeros(n, bool)
    stopped[stop_at] = True
    for k in range(n):
        temp += 0.004 * (265.0 + 0.02 * (billet[k] - 1200.0) - temp) * (1 + 3 * wear[k])
        if stopped[k]:
            temp -= 18.0
        die[k] = temp
    die += rng.normal(0, 1.2, n)

    if press == "P-101" and DRIFT_DAYS[0] <= i <= DRIFT_DAYS[1]:
        span = DRIFT_DAYS[1] - DRIFT_DAYS[0] + 1
        off = DRIFT_MAX * np.linspace(i - DRIFT_DAYS[0], i - DRIFT_DAYS[0] + 1, n) / span
        die += off
        label[(off > DRIFT_LABEL) & (label == 0)] = FAULTS.index("thermocouple_drift")
    label[(wear > WEAR_LABEL) & (label == 0)] = FAULTS.index("die_wear")

    p_scrap = (0.012 + 0.6 * wear + 0.33 * is_["cold_billet"] + 0.55 * is_["misplaced_billet"]
               + 0.2 * is_["lube_failure"] + 0.05 * is_["hydraulic_dip"])
    scrap = rng.random(n) < p_scrap
    trim = 0.08 * fp * rng.normal(1.0, 0.03, n) * (1 + 0.4 * wear)   # more flash on worn dies
    coil = rng.normal(850.0, 15.0, n) * (1 - 0.1 * is_["cold_billet"])

    # ---- data-quality defects in the RAW record ---------------------------------
    force_raw, speed_raw, die_raw = force.copy(), speed.copy(), die.copy()
    defects = {"spikes": 0, "short_dropouts": 0, "long_dropouts": 0, "duplicates": 0, "gap_strokes": 0}
    spk = np.flatnonzero(rng.random(n) < 0.01)
    for k in spk:
        j = rng.integers(10, N_SAMPLES - 10)
        force_raw[k, j] = rng.choice([-1, 1]) * rng.uniform(3, 6) * cfg["f_nom"] * 0.2 + force_raw[k, j]
    defects["spikes"] = len(spk)
    for k in np.flatnonzero(rng.random(n) < 0.005):
        j, L = rng.integers(5, N_SAMPLES - 15), rng.integers(3, 12)
        force_raw[k, j:j + L] = np.nan
        speed_raw[k, j:j + L] = np.nan
        defects["short_dropouts"] += 1
    for k in np.flatnonzero(rng.random(n) < 0.001):
        force_raw[k, 20:70] = np.nan
        defects["long_dropouts"] += 1
    if (press, i) == GAP:
        h = (t > 14 * 3600) & (t < 15 * 3600)
        die_raw[h] = np.nan
        defects["gap_strokes"] = int(h.sum())

    ids = np.arange(n)
    dup = np.flatnonzero(rng.random(n) < 0.002)
    defects["duplicates"] = len(dup)
    order = np.sort(np.concatenate([ids, dup]))                # duplicated rows sit next to originals

    return PressDay(press=press, day=i, t=t[order], stroke_id=ids[order],
                    force=force_raw[order], speed=speed_raw[order], billet_temp=billet[order],
                    die_temp=die_raw[order], hyd_pressure=hyd[order], label=label[order],
                    scrap=scrap[order], wear=wear[order], run_min=run, down_min=down, stops=stops,
                    trim_force=trim[order], coil_kw=coil[order], defects=defects)


def simulate_all(seed: int = 7) -> dict[tuple[str, int], PressDay]:
    rng = np.random.default_rng(seed)
    return {(p, i): simulate_press_day(p, i, rng) for i in range(DAYS) for p in PRESSES}
