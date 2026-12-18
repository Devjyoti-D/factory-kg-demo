"""External validation on SKAB: REAL sensor data from a physical water-circulation
test rig (Skoltech Anomaly Benchmark, Katser & Kozitsin 2020), 34 labelled experiments.

    python -m ml.run_skab --seeds 5

Protocol (per experiment file, as in the SKAB baselines: the first 400 rows are
anomaly-free)
  rows 0-319    fit the detector
  rows 320-399  validation: early stopping and the 1 % threshold
  rows 400-end  test, scored against the `anomaly` column
Metrics are pooled over all test rows of all 34 files: F1, FAR (false-alarm rate)
and MAR (missed-alarm rate), plus ROC-AUC. Note: the public SKAB leaderboard uses
a somewhat different split and scoring, so it is context, not a like-for-like target.
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import numpy as np

from .core import OneStageAE, PCADetector, TwoStageAE, binary_metrics, calibrate
from .datasets import SKAB_COLS, skab_files, skab_read

OUT = Path(__file__).resolve().parents[1] / "results"
FIT, VAL = 320, 400


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", type=int, default=5)
    ap.add_argument("--epochs", type=int, default=150)
    args = ap.parse_args()
    files = skab_files()
    data = []
    for f in files:
        df = skab_read(f)
        x = df[SKAB_COLS].to_numpy(np.float32)
        data.append((f"{f.parent.name}/{f.name}", x, df["anomaly"].to_numpy().astype(bool)))
    print(f"SKAB: {len(data)} files, {sum(len(x) for _, x, _ in data)} rows, "
          f"anomaly share in test part {np.mean(np.concatenate([y[VAL:] for *_, y in data])):.1%}")

    configs = [
        ("PCA", lambda s: PCADetector(0.90)),
        ("DPCA", lambda s: PCADetector(0.90, lags=2)),
        ("AE1", lambda s: OneStageAE(latent=4, hidden=(32, 16), seed=s, epochs=args.epochs, batch=32, noise=0.05)),
        ("AE2", lambda s: TwoStageAE(window=10, latent=4, latent2=8, hidden=(32, 16), seed=s, epochs=args.epochs,
                                     batch=32, noise=0.05)),
    ]
    results = {}
    for key, make in configs:
        seeds = [0] if key in ("PCA", "DPCA") else list(range(args.seeds))
        results[key] = []
        for s in seeds:
            t = time.perf_counter()
            ys, alarms, scores, per_file = [], [], [], []
            for name, x, y in data:
                det = make(s).fit([x[:FIT]], [x[FIT:VAL]])
                cal = calibrate(det.stats([x[FIT:VAL]]))
                st = det.stats([x])              # score the whole file so windows have history,
                sc, al = cal.score(st)[VAL:], cal.alarm(st)[VAL:]   # then keep the test rows
                ys.append(y[VAL:]); alarms.append(al); scores.append(sc)
                m = binary_metrics(y[VAL:], al, sc)
                per_file.append({"file": name, "f1": m["f1"], "far": m["far"], "mar": m["mar"]})
            m = binary_metrics(np.concatenate(ys), np.concatenate(alarms), np.concatenate(scores))
            m.update(seed=s, seconds=time.perf_counter() - t, per_file=per_file)
            results[key].append(m)
            print(f"{key:4s} seed {s}: F1 {m['f1']:.3f}  FAR {m['far']:.1%}  MAR {m['mar']:.1%}  "
                  f"AUC {m['roc_auc']:.3f}  ({m['seconds']:.0f}s)")
    OUT.mkdir(exist_ok=True)
    (OUT / "skab.json").write_text(json.dumps(results, indent=1, default=float))
    print("wrote results/skab.json")


if __name__ == "__main__":
    main()
