"""Anomaly detection on the SYNTHETIC forging strokes: two-stage AE vs baselines.

    python -m forge.generate          # once, creates data/forge/
    python -m ml.run_forging          # ~5-10 min on a laptop GPU

Protocol
  observation  one press stroke: force curve (120) + ram-speed curve (120) +
               die temperature + peak hydraulic pressure + billet temperature = 243 values
  runs         one press-day of strokes in time order (P-101 and P-201)
  train        days 0-3 (30 Nov - 3 Dec), unlabeled; contains the rare sudden faults,
               as real "normal" data would (about 1.8 % of strokes)
  validation   day 4 (4 Dec): early stopping and the 1 %-false-alarm threshold
  test         days 5-13 (5-13 Dec): die change on P-101 (day 6, not a fault),
               P-201 die wear (labelled once wear > 4 %), P-101 thermocouple drift (10-12 Dec)
  methods      PCA (90 % variance), DPCA (2 lags), one-stage AE, two-stage AE (W = 32 strokes)
  seeds        5 for the autoencoders; PCA is deterministic
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np

from forge.simulator import DAYS, FAULTS, PRESSES, day
from .core import (DEVICE, OneStageAE, PCADetector, TwoStageAE, binary_metrics, calibrate,
                   first_sustained)

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "forge"
OUT = ROOT / "results"
TRAIN_DAYS, VAL_DAYS, TEST_DAYS = range(0, 4), range(4, 5), range(5, DAYS)


def load_run(press: str, i: int):
    d = day(i).isoformat()
    c = np.load(DATA / "clean" / d / f"{press}.npz")
    lab = np.load(DATA / "labels" / d / f"{press}.npz")
    x = np.concatenate([c["force"], c["speed"], c["die_temp"][:, None], c["hyd"][:, None],
                        c["billet_temp"][:, None]], axis=1)
    return x.astype(np.float32), lab["label"], lab["wear"], c["die_temp"]


def split(days):
    runs, labels, wear, meta = [], [], [], []
    for i in days:
        for p in PRESSES:
            x, y, w, _ = load_run(p, i)
            runs.append(x); labels.append(y); wear.append(w); meta.append((p, i))
    return runs, labels, wear, meta


def evaluate(det, cal, runs, labels, wear, meta):
    st = det.stats(runs)
    score, alarm = cal.score(st), cal.alarm(st)
    y_all = np.concatenate(labels)
    res = {"overall": binary_metrics(y_all > 0, alarm, score), "per_fault": {}, "per_day": []}
    normal = y_all == 0
    for f, name in enumerate(FAULTS[1:], start=1):
        m = y_all == f
        if m.any():
            sel = m | normal
            res["per_fault"][name] = {
                "n": int(m.sum()), "recall": float(alarm[m].mean()),
                **{k: v for k, v in binary_metrics(m[sel], alarm[sel], score[sel]).items()
                   if k in ("roc_auc", "pr_auc")}}
    # per press-day alarm rate, and detection delay for the gradual faults
    off = 0
    delays = {}
    for (p, i), y, w in zip(meta, labels, wear):
        n = len(y)
        a = alarm[off:off + n]
        res["per_day"].append({"press": p, "day": day(i).isoformat(), "alarm_rate": float(a.mean()),
                               "label_rate": float((y > 0).mean()),
                               "normal_far": float(a[y == 0].mean()) if (y == 0).any() else None})
        for name in ("die_wear", "thermocouple_drift"):
            f = FAULTS.index(name)
            if (y == f).any() and name not in delays:
                onset = int(np.flatnonzero(y == f)[0])
                hit = first_sustained(a[onset:], 5)
                delays[name] = {"press": p, "day": day(i).isoformat(), "onset_stroke": onset,
                                "delay_strokes": hit,
                                "wear_at_detection": float(w[onset + hit]) if hit is not None and name == "die_wear" else None}
        off += n
    res["delays"] = delays
    res["_score"], res["_alarm"] = score, alarm
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", type=int, default=5)
    ap.add_argument("--epochs", type=int, default=80)
    ap.add_argument("--ablation", action="store_true", help="also sweep the stage-2 window length")
    args = ap.parse_args()
    OUT.mkdir(exist_ok=True)

    tr, _, _, _ = split(TRAIN_DAYS)
    va, va_y, _, _ = split(VAL_DAYS)
    te, te_y, te_w, te_meta = split(TEST_DAYS)
    print(f"device {DEVICE}; strokes train {sum(map(len, tr))}, val {sum(map(len, va))}, "
          f"test {sum(map(len, te))}; contamination in train/val "
          f"{np.mean(np.concatenate(split(TRAIN_DAYS)[1]) > 0):.2%}/{np.mean(np.concatenate(va_y) > 0):.2%}")

    configs = [("PCA", lambda s: PCADetector(0.90)), ("DPCA", lambda s: PCADetector(0.90, lags=2)),
               ("AE1", lambda s: OneStageAE(latent=16, hidden=(256, 64), seed=s, epochs=args.epochs)),
               ("AE2", lambda s: TwoStageAE(window=32, latent=16, hidden=(256, 64), seed=s, epochs=args.epochs))]
    results, keep = {}, {}
    for key, make in configs:
        seeds = [0] if key in ("PCA", "DPCA") else list(range(args.seeds))
        runs = []
        for s in seeds:
            det = make(s).fit(tr, va)
            cal = calibrate(det.stats(va))
            r = evaluate(det, cal, te, te_y, te_w, te_meta)
            r["seed"] = s
            if hasattr(det, "log1"):
                r["train_log"] = {"stage1": {"epochs": det.log1.epochs, "seconds": det.log1.seconds,
                                             "train": det.log1.train, "val": det.log1.val}}
                if hasattr(det, "log2"):
                    r["train_log"]["stage2"] = {"epochs": det.log2.epochs, "seconds": det.log2.seconds,
                                                "train": det.log2.train, "val": det.log2.val}
            if hasattr(det, "k"):
                r["components"] = int(det.k)
            if s == 0:
                keep[key] = {"score": r["_score"], "alarm": r["_alarm"], "threshold": cal.threshold}
            if key == "AE2" and s == 0:          # daily alarm rate on EVERY day -> HEALTH KPI in the graph
                allr, ally, _, allm = split(range(DAYS))
                al = cal.alarm(det.stats(allr))
                off, health = 0, []
                for (p, i), y in zip(allm, ally):
                    health.append({"press": p, "day": day(i).isoformat(), "alarm_rate": float(al[off:off + len(y)].mean()),
                                   "split": "train" if i in TRAIN_DAYS else "validation" if i in VAL_DAYS else "test"})
                    off += len(y)
                (OUT / "forging_health.json").write_text(json.dumps(
                    {"model": "two-stage AE (MLP 243-256-64-16 + Conv1d window 32)", "seed": 0,
                     "threshold": cal.threshold, "train_days": [day(i).isoformat() for i in TRAIN_DAYS],
                     "val_days": [day(i).isoformat() for i in VAL_DAYS], "daily": health,
                     "test_metrics": r["overall"]}, indent=1, default=float))
            del r["_score"], r["_alarm"]
            runs.append(r)
            o = r["overall"]
            print(f"{key:5s} seed {s}: F1 {o['f1']:.3f}  AUC {o.get('roc_auc', 0):.3f}  "
                  f"FAR {o['far']:.3%}  recall {o['recall']:.3f}  "
                  + "  ".join(f"{k[:6]} {v['recall']:.2f}" for k, v in r["per_fault"].items()))
        results[key] = runs

    if args.ablation:   # sensitivity to the stage-2 window, reported as an ablation, NOT used for tuning
        abl = {}
        for w in (8, 32, 128, 256):
            abl[w] = []
            for s in range(3):
                det = TwoStageAE(window=w, latent=16, hidden=(256, 64), seed=s, epochs=args.epochs).fit(tr, va)
                r = evaluate(det, calibrate(det.stats(va)), te, te_y, te_w, te_meta)
                del r["_score"], r["_alarm"]
                abl[w].append({"overall": r["overall"], "per_fault": r["per_fault"], "delays": r["delays"]})
                print(f"ablation W={w} seed {s}: F1 {r['overall']['f1']:.3f} AUC {r['overall']['roc_auc']:.3f} "
                      f"wear {r['per_fault']['die_wear']['recall']:.2f} drift {r['per_fault']['thermocouple_drift']['recall']:.2f}")
        (OUT / "forging_ablation.json").write_text(json.dumps(abl, indent=1, default=float))

    np.savez_compressed(OUT / "forging_scores.npz", labels=np.concatenate(te_y), wear=np.concatenate(te_w),
                        meta=np.array([f"{p}|{day(i).isoformat()}|{len(y)}" for (p, i), y in zip(te_meta, te_y)]),
                        **{f"{k}_score": v["score"] for k, v in keep.items()},
                        **{f"{k}_alarm": v["alarm"] for k, v in keep.items()},
                        **{f"{k}_thr": v["threshold"] for k, v in keep.items()})
    (OUT / "forging.json").write_text(json.dumps(results, indent=1, default=float))
    print("wrote results/forging.json")


if __name__ == "__main__":
    main()
