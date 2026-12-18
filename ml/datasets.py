"""Loaders for the public benchmark data sets (download first: python -m ml.download)."""
from __future__ import annotations

from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
CACHE = ROOT / "data" / "cache"
TEP_ONSET = 160           # test runs: fault introduced after 160 samples (8 h at 3-min sampling)


# ------------------------------------------------------------- TEP (Rieth)
def _rieth_frame(name: str):
    import pyreadr                                     # only needed once, to build the cache
    frames = pyreadr.read_r(str(RAW / "tep_rieth" / f"{name}.RData"))
    return next(iter(frames.values()))


def _runs(df, fault: int, runs: range) -> list[np.ndarray]:
    sub = df[(df.faultNumber == fault) & (df.simulationRun.isin(list(runs)))]
    cols = [c for c in df.columns if c.startswith(("xmeas", "xmv"))]
    out = []
    for _, g in sub.groupby("simulationRun", sort=True):
        out.append(g.sort_values("sample")[cols].to_numpy(np.float32))
    return out


def tep_rieth(test_runs: int = 50):
    """Returns dict with train / val (lists of fault-free runs), test_normal, and
    test_fault[f] for f = 1..20 (lists of 960-sample runs; fault starts at sample 160)."""
    CACHE.mkdir(parents=True, exist_ok=True)
    path = CACHE / f"tep_rieth_{test_runs}.npz"
    if not path.exists():
        tr = _rieth_frame("TEP_FaultFree_Training")
        te0 = _rieth_frame("TEP_FaultFree_Testing")
        te = _rieth_frame("TEP_Faulty_Testing")
        arrays = {"train": np.stack(_runs(tr, 0, range(1, 401))),
                  "val": np.stack(_runs(tr, 0, range(401, 501))),
                  "test_normal": np.stack(_runs(te0, 0, range(1, test_runs + 1)))}
        for f in range(1, 21):
            arrays[f"test_fault_{f}"] = np.stack(_runs(te, f, range(1, test_runs + 1)))
        np.savez(path, **arrays)
    z = np.load(path)
    return {"train": list(z["train"]), "val": list(z["val"]), "test_normal": list(z["test_normal"]),
            "test_fault": {f: list(z[f"test_fault_{f}"]) for f in range(1, 21)}}


# ------------------------------------------------------------ TEP (Braatz)
def tep_braatz():
    """d00.dat (500 normal samples, stored transposed) -> 400 train / 100 validation.
    dXX_te.dat: 960 samples, fault introduced after sample 160."""
    d = RAW / "tep_braatz"
    d00 = np.loadtxt(d / "d00.dat")
    d00 = d00.T if d00.shape[0] == 52 else d00
    return {"train": [d00[:400].astype(np.float32)], "val": [d00[400:].astype(np.float32)],
            "test_normal": [np.loadtxt(d / "d00_te.dat").astype(np.float32)],
            "test_fault": {f: [np.loadtxt(d / f"d{f:02d}_te.dat").astype(np.float32)] for f in range(1, 22)}}


# ------------------------------------------------------------------ SKAB
SKAB_COLS = ["Accelerometer1RMS", "Accelerometer2RMS", "Current", "Pressure", "Temperature",
             "Thermocouple", "Voltage", "Volume Flow RateRMS"]


def skab_files() -> list[Path]:
    root = RAW / "skab"
    files = [root / "valve1" / f"{i}.csv" for i in range(16)] + \
            [root / "valve2" / f"{i}.csv" for i in range(4)] + \
            [root / "other" / f"{i}.csv" for i in range(1, 15)]
    return [f for f in files if f.exists()]


def skab_read(path: Path):
    import pandas as pd
    df = pd.read_csv(path, sep=";", parse_dates=["datetime"]).sort_values("datetime")
    return df
