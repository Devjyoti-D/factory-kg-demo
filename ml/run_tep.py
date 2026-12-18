"""External validation on the public Tennessee Eastman Process benchmark.

    python -m ml.run_tep --dataset rieth --test-runs 50 --seeds 3
    python -m ml.run_tep --dataset braatz --seeds 5

Same detectors and calibration as the forging study (ml/core.py). The TEP data
is simulated too, but it is the standard public benchmark for process
monitoring, so results can be compared with published work.

Metrics per fault
  FDR    fault detection rate: share of post-onset samples in alarm
  AUC    ROC-AUC, post-onset faulty samples vs fault-free test samples (threshold-free)
  delay  median over runs of the first alarm that starts 3 consecutive alarms, in minutes
False-alarm rate (FAR): alarm rate on fault-free test runs plus the pre-onset part of faulty runs.
FDR@FAR1%: FDR with the threshold set to give exactly 1 % false alarms on the fault-free
test runs, so methods are compared at the same false-alarm rate (an evaluation view,
not a deployable threshold, since it uses test data).
Faults 3, 9 and 15 are widely reported as practically undetectable, so averages are
given with and without them.
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import numpy as np
from sklearn.metrics import roc_auc_score

from .core import DEVICE, OneStageAE, PCADetector, TwoStageAE, calibrate, first_sustained
from .datasets import TEP_ONSET, tep_braatz, tep_rieth

OUT = Path(__file__).resolve().parents[1] / "results"
HARD = {3, 9, 15}


def evaluate(det, cal, data):
    normal_stats = det.stats(data["test_normal"])
    s_norm, a_norm = cal.score(normal_stats), cal.alarm(normal_stats)
    pre_alarms = [a_norm]
    per = {}
    for f, runs in data["test_fault"].items():
        st = det.stats(runs)
        score, alarm = cal.score(st), cal.alarm(st)
        n = len(runs[0])
        score, alarm = score.reshape(len(runs), n), alarm.reshape(len(runs), n)
        post_s, post_a = score[:, TEP_ONSET:], alarm[:, TEP_ONSET:]
        pre_alarms.append(alarm[:, :TEP_ONSET].ravel())
        delays = [first_sustained(r, 3) for r in post_a]
        hit = [d for d in delays if d is not None]
        y = np.r_[np.ones(post_s.size), np.zeros(s_norm.size)]
        thr1 = np.quantile(s_norm, 0.99)   # FAR-matched view: threshold at 1 % FAR on fault-free TEST runs
        per[f] = {"fdr": float(post_a.mean()), "fdr_at_far1": float((post_s > thr1).mean()),
                  "auc": float(roc_auc_score(y, np.r_[post_s.ravel(), s_norm])),
                  "delay_min": float(np.median(hit) * 3) if hit else None,
                  "runs_detected": len(hit) / len(runs)}
    far = float(np.concatenate(pre_alarms).mean())
    easy = [v for f, v in per.items() if f not in HARD]
    return {"far": far, "far_normal_runs": float(a_norm.mean()), "per_fault": per,
            "mean_fdr_all": float(np.mean([v["fdr"] for v in per.values()])),
            "mean_fdr_excl_3_9_15": float(np.mean([v["fdr"] for v in easy])),
            "mean_auc_all": float(np.mean([v["auc"] for v in per.values()])),
            "mean_fdr_at_far1_all": float(np.mean([v["fdr_at_far1"] for v in per.values()])),
            "mean_fdr_at_far1_excl_3_9_15": float(np.mean([v["fdr_at_far1"] for v in easy])),
            "mean_auc_excl_3_9_15": float(np.mean([v["auc"] for v in easy]))}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset", choices=["rieth", "braatz"], default="rieth")
    ap.add_argument("--test-runs", type=int, default=50)
    ap.add_argument("--seeds", type=int, default=3)
    ap.add_argument("--epochs", type=int, default=60)
    args = ap.parse_args()
    OUT.mkdir(exist_ok=True)

    t = time.perf_counter()
    data = tep_rieth(args.test_runs) if args.dataset == "rieth" else tep_braatz()
    n_tr = sum(map(len, data["train"]))
    print(f"{args.dataset}: loaded in {time.perf_counter() - t:.0f}s; train {n_tr} samples, "
          f"val {sum(map(len, data['val']))}, faults {len(data['test_fault'])}, device {DEVICE}")
    small = args.dataset == "braatz"
    batch = 64 if small else 1024
    configs = [
        ("PCA", lambda s: PCADetector(0.90)),
        ("DPCA", lambda s: PCADetector(0.90, lags=2)),
        ("AE1", lambda s: OneStageAE(latent=12, hidden=(128, 64), seed=s, epochs=args.epochs, batch=batch,
                                     noise=0.05)),
        ("AE2", lambda s: TwoStageAE(window=20, latent=12, hidden=(128, 64), seed=s, epochs=args.epochs,
                                     batch=batch, noise=0.05)),
    ]
    results = {}
    for key, make in configs:
        seeds = [0] if key in ("PCA", "DPCA") else list(range(args.seeds))
        results[key] = []
        for s in seeds:
            t = time.perf_counter()
            det = make(s).fit(data["train"], data["val"])
            fit_s = time.perf_counter() - t
            cal = calibrate(det.stats(data["val"]))
            r = evaluate(det, cal, data)
            r.update(seed=s, fit_seconds=fit_s, components=getattr(det, "k", None))
            if hasattr(det, "log1"):
                r["epochs"] = [det.log1.epochs] + ([det.log2.epochs] if hasattr(det, "log2") else [])
            results[key].append(r)
            print(f"{key:4s} seed {s}: FAR {r['far']:.2%}  mean FDR {r['mean_fdr_all']:.3f} "
                  f"(excl. 3/9/15 {r['mean_fdr_excl_3_9_15']:.3f})  FDR@FAR1% {r['mean_fdr_at_far1_excl_3_9_15']:.3f}  mean AUC {r['mean_auc_excl_3_9_15']:.3f}  "
                  f"fit {fit_s:.0f}s")
    (OUT / f"tep_{args.dataset}.json").write_text(json.dumps(results, indent=1, default=float))
    print(f"wrote results/tep_{args.dataset}.json")


if __name__ == "__main__":
    main()
