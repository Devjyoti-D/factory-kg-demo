"""Turn the saved experiment results into report figures and one summary table file.

Run after ml.run_forging, ml.run_tep and ml.run_skab:
    python -m ml.report_figures
Reads results/*.json and results/forging_scores.npz.
Writes docs/figures/res_*.png and results/tables.json (mean and SD over seeds).
"""
import json
from pathlib import Path

import numpy as np
from sklearn.metrics import roc_curve

from ml.plotstyle import INK2, METHOD_COLOR, METHOD_NAME, NEUTRAL, plt, save

ROOT = Path(__file__).resolve().parents[1]
RES, FIG = ROOT / "results", ROOT / "docs" / "figures"
METHODS = ["PCA", "DPCA", "AE1", "AE2"]
FAULTS = ["cold_billet", "misplaced_billet", "lube_failure", "hydraulic_dip", "die_wear", "thermocouple_drift"]
SHORT = {"cold_billet": "cold\nbillet", "misplaced_billet": "misplaced\nbillet", "lube_failure": "lube\nfailure",
         "hydraulic_dip": "hydraulic\ndip", "die_wear": "die\nwear", "thermocouple_drift": "thermo-\ncouple\ndrift"}
FAULT_NAME = {"cold_billet": "cold billet", "misplaced_billet": "misplaced billet", "lube_failure": "lube failure",
              "hydraulic_dip": "hydraulic dip", "die_wear": "die wear", "thermocouple_drift": "thermocouple drift"}


def load(name):
    p = RES / f"{name}.json"
    return json.loads(p.read_text()) if p.exists() else None


def ms(values):
    v = np.asarray([x for x in values if x is not None], float)
    if v.size == 0:
        return {"mean": None, "sd": None, "n": 0}
    return {"mean": float(v.mean()), "sd": float(v.std(ddof=1)) if v.size > 1 else 0.0, "n": int(v.size)}


# ---------------------------------------------------------------- forging
def forging_tables(f):
    out = {}
    for m in METHODS:
        runs = f[m]
        row = {k: ms([r["overall"][k] for r in runs]) for k in
               ["precision", "recall", "f1", "far", "roc_auc", "pr_auc"]}
        row["per_fault_recall"] = {fl: ms([r["per_fault"][fl]["recall"] for r in runs]) for fl in FAULTS}
        row["per_fault_auc"] = {fl: ms([r["per_fault"][fl]["roc_auc"] for r in runs]) for fl in FAULTS}
        row["wear_delay_strokes"] = ms([r["delays"]["die_wear"]["delay_strokes"] for r in runs])
        row["wear_at_detection"] = ms([r["delays"]["die_wear"]["wear_at_detection"] for r in runs])
        row["drift_detected_runs"] = sum(r["delays"]["thermocouple_drift"]["delay_strokes"] is not None for r in runs)
        row["drift_delay_strokes"] = ms([r["delays"]["thermocouple_drift"]["delay_strokes"] for r in runs])
        out[m] = row
    return out


def fig_forging_perfault(t):
    fig, axes = plt.subplots(1, 2, figsize=(7.2, 2.9), sharey=True)
    x = np.arange(len(FAULTS))
    w = 0.2
    for ax, key, title in [(axes[0], "per_fault_recall", "Recall at the 1% false-alarm threshold"),
                           (axes[1], "per_fault_auc", "ROC AUC (threshold-free)")]:
        for j, m in enumerate(METHODS):
            mu = [t[m][key][fl]["mean"] for fl in FAULTS]
            sd = [t[m][key][fl]["sd"] for fl in FAULTS]
            ax.bar(x + (j - 1.5) * w, mu, w * 0.9, yerr=sd, color=METHOD_COLOR[m], label=METHOD_NAME[m],
                   error_kw={"elinewidth": 0.7, "capsize": 1.5, "ecolor": INK2})
        ax.set_xticks(x, [SHORT[f] for f in FAULTS])
        ax.set_title(title)
        ax.set_ylim(0, 1.05)
    axes[1].axhline(0.5, color=NEUTRAL, lw=0.8, ls="--")
    axes[0].set_ylabel("score")
    axes[0].legend(ncol=4, loc="upper left", bbox_to_anchor=(0, 1.28))
    fig.tight_layout()
    fig.subplots_adjust(wspace=0.06)
    save(fig, FIG / "res_forging_perfault.png")


def fig_forging_roc():
    z = np.load(RES / "forging_scores.npz")
    y = (z["labels"] > 0).astype(int)
    fig, ax = plt.subplots(figsize=(3.4, 3.1))
    for m in METHODS:
        fpr, tpr, _ = roc_curve(y, z[f"{m}_score"])
        ax.plot(fpr, tpr, color=METHOD_COLOR[m], label=METHOD_NAME[m])
    ax.plot([0, 1], [0, 1], color=NEUTRAL, lw=0.8, ls="--")
    ax.axvline(0.01, color=INK2, lw=0.8, ls=":")
    ax.text(0.015, 0.03, "1% FAR", fontsize=7, color=INK2)
    ax.set_xlabel("false-alarm rate")
    ax.set_ylabel("detection rate (recall)")
    ax.set_title("Forging test set, seed 0")
    ax.legend(loc="lower right")
    save(fig, FIG / "res_forging_roc.png")


def fig_forging_timeline():
    """AE2 score along P-201's test days, with true die wear and the alarm threshold."""
    z = np.load(RES / "forging_scores.npz")
    meta = [s.split("|") for s in z["meta"]]
    starts = np.cumsum([0] + [int(n) for _, _, n in meta])
    idx = [i for i, (p, _, _) in enumerate(meta) if p == "P-201"]
    seg = np.concatenate([np.arange(starts[i], starts[i + 1]) for i in idx])
    score, wear, lab = z["AE2_score"][seg], z["wear"][seg], z["labels"][seg]
    thr = float(z["AE2_thr"])
    k = 51
    smooth = np.convolve(score, np.ones(k) / k, mode="same")
    fig, (a1, a2) = plt.subplots(2, 1, figsize=(7.2, 3.6), sharex=True, gridspec_kw={"height_ratios": [2.2, 1]})
    s = np.arange(seg.size)
    a1.plot(s, score, color=METHOD_COLOR["AE2"], lw=0.3, alpha=0.45)
    a1.plot(s, smooth, color=METHOD_COLOR["AE2"], lw=1.2, label="AE two-stage score (51-stroke mean)")
    a1.axhline(thr, color=INK2, ls="--", lw=0.9, label="alarm threshold")
    a1.set_yscale("log")
    a1.set_ylabel("anomaly score")
    a1.legend(loc="upper left", ncol=2)
    a1.set_title("P-201 test days: the two-stage AE score rises as the die wears")
    a2.plot(s, wear * 100, color=INK2, lw=1.2)
    a2.axhline(4, color=NEUTRAL, ls=":", lw=0.8)
    a2.text(s[-1], 4.3, "label threshold 4%", ha="right", fontsize=7, color=INK2)
    a2.set_ylabel("die wear (%)")
    a2.set_xlabel("stroke index within the test days")
    a2.set_ylim(-1, wear.max() * 100 * 1.25)
    b = 0
    for i in idx:
        for ax in (a1, a2):
            ax.axvline(b, color="#d0d0d0", lw=0.6)
        a2.text(b + 60, wear.max() * 100 * 1.1, meta[i][1][5:], fontsize=6, color=INK2)
        b += int(meta[i][2])
    a1.set_xlim(0, seg.size)
    save(fig, FIG / "res_forging_timeline.png")


def fig_health(h):
    fig, ax = plt.subplots(figsize=(7.2, 2.6))
    for press, col in [("P-101", METHOD_COLOR["PCA"]), ("P-201", METHOD_COLOR["DPCA"])]:
        d = [r for r in h["daily"] if r["press"] == press]
        days = np.arange(len(d))
        ax.plot(days, [100 * r["alarm_rate"] for r in d], marker="o", ms=4, color=col, label=press)
    ax.axhline(1, color=INK2, ls="--", lw=0.8)
    ax.set_ylim(-3, 100)
    ax.text(5, 8, "nominal 1% false-alarm rate", fontsize=7, color=INK2)
    ax.axvspan(-0.5, 3.5, color="#f2f2f2", zorder=0)
    ax.axvspan(3.5, 4.5, color="#e6e6e6", zorder=0)
    ax.text(1.5, 92, "train", ha="center", fontsize=7, color=INK2)
    ax.text(4, 92, "val", ha="center", fontsize=7, color=INK2)
    ax.annotate("die wear on P-201", (10, 9), (7.2, 30), fontsize=7, color=INK2,
                arrowprops={"arrowstyle": "-", "color": INK2, "lw": 0.6})
    ax.annotate("loose die thermocouple on P-101", (12, 69), (8.6, 75), fontsize=7, color=INK2, ha="right",
                arrowprops={"arrowstyle": "-", "color": INK2, "lw": 0.6})
    d0 = [r["day"][5:] for r in h["daily"] if r["press"] == "P-101"]
    ax.set_xticks(np.arange(len(d0)), d0, rotation=0)
    ax.set_ylabel("strokes flagged (%)")
    ax.set_title("Daily HEALTH KPI published to the graph (share of strokes the model flags)")
    ax.legend(loc="upper left", bbox_to_anchor=(0.36, 1))
    save(fig, FIG / "res_health_kpi.png")


def fig_loss(f):
    r = f["AE2"][0]["train_log"]
    fig, axes = plt.subplots(1, 2, figsize=(7.2, 2.4))
    for ax, st, title in [(axes[0], "stage1", "Stage 1: stroke autoencoder"),
                          (axes[1], "stage2", "Stage 2: sequence autoencoder")]:
        lg = r[st]
        e = np.arange(1, len(lg["train"]) + 1)
        ax.plot(e, lg["train"], color=METHOD_COLOR["PCA"], label="train")
        ax.plot(e, lg["val"], color=METHOD_COLOR["DPCA"], label="validation")
        ax.set_yscale("log" if st == "stage1" else "linear")
        ax.set_xlabel("epoch")
        ax.set_title(f"{title} ({lg['seconds']:.0f} s)")
    axes[1].text(0.98, 0.8, "early stopping keeps the best\nvalidation epoch", transform=axes[1].transAxes,
                 ha="right", fontsize=7, color=INK2)
    axes[0].set_ylabel("MSE (scaled units)")
    axes[0].legend()
    fig.tight_layout()
    save(fig, FIG / "res_training_loss.png")


def fig_ablation(a):
    ws = sorted(int(k) for k in a)
    fig, axes = plt.subplots(1, 3, figsize=(7.2, 2.3))
    for ax, key, lab in [(axes[0], "f1", "F1"), (axes[1], "roc_auc", "ROC AUC"), (axes[2], "far", "false-alarm rate")]:
        for w_i, w in enumerate(ws):
            v = [r["overall"][key] for r in a[str(w)]]
            ax.scatter([w_i] * len(v), v, s=14, color=METHOD_COLOR["AE2"], zorder=3)
            ax.plot([w_i - 0.2, w_i + 0.2], [np.mean(v)] * 2, color="#191919", lw=1.4)
        ax.set_xticks(range(len(ws)), [str(w) for w in ws])
        ax.set_xlabel("stage-2 window (strokes)")
        ax.set_title(lab)
    axes[2].axhline(0.01, color=INK2, ls="--", lw=0.8)
    fig.suptitle("Window-length sensitivity (3 seeds each; W = 32 was fixed before testing)", fontsize=9, y=1.04)
    fig.tight_layout()
    save(fig, FIG / "res_ablation_window.png")


# ---------------------------------------------------------------- TEP
def tep_tables(t):
    out = {}
    for m in METHODS:
        runs = t.get(m, [])
        if not runs:
            continue
        keys = [k for k in ["far", "far_normal_runs", "mean_fdr_all", "mean_fdr_excl_3_9_15", "mean_auc_all",
                            "mean_auc_excl_3_9_15", "mean_fdr_at_far1_all", "mean_fdr_at_far1_excl_3_9_15",
                            "mean_delay_min", "fit_seconds"] if k in runs[0]]
        row = {k: ms([r[k] for r in runs]) for k in keys}
        faults = list(runs[0]["per_fault"])
        row["per_fault"] = {fl: {k: ms([r["per_fault"][fl].get(k) for r in runs])
                                 for k in runs[0]["per_fault"][fl]} for fl in faults}
        out[m] = row
    return out


def fig_tep_perfault(t, name, title):
    faults = list(t["PCA"]["per_fault"])
    key = "fdr_at_far1" if "fdr_at_far1" in t["PCA"]["per_fault"][faults[0]] else "fdr"
    lab = "detection rate at 1% FAR" if key == "fdr_at_far1" else "detection rate (validation threshold)"
    fig, ax = plt.subplots(figsize=(7.2, 2.7))
    x = np.arange(len(faults))
    w = 0.2
    for j, m in enumerate([m for m in METHODS if m in t]):
        mu = [t[m]["per_fault"][f][key]["mean"] for f in faults]
        sd = [t[m]["per_fault"][f][key]["sd"] for f in faults]
        ax.bar(x + (j - 1.5) * w, mu, w * 0.9, yerr=sd, color=METHOD_COLOR[m], label=METHOD_NAME[m],
               error_kw={"elinewidth": 0.6, "capsize": 1, "ecolor": INK2})
    ax.set_xticks(x, [f"{int(f)}" for f in faults])
    ax.set_xlabel("TEP fault (IDV)")
    ax.set_ylabel(lab)
    ax.set_ylim(0, 1.05)
    ax.set_title(title)
    ax.legend(ncol=4, loc="upper left", bbox_to_anchor=(0, 1.25))
    save(fig, FIG / f"res_{name}_perfault.png")


# ---------------------------------------------------------------- SKAB
def skab_tables(s):
    return {m: {k: ms([r[k] for r in s[m]]) for k in ["precision", "recall", "f1", "far", "mar", "roc_auc",
                                                       "pr_auc"]} for m in METHODS if m in s}


def fig_skab(t):
    fig, axes = plt.subplots(1, 4, figsize=(7.2, 2.2), sharey=False)
    for ax, key, lab in zip(axes, ["f1", "roc_auc", "far", "mar"], ["F1", "ROC AUC", "false-alarm rate",
                                                                    "missed-alarm rate"]):
        ms_ = [t[m][key]["mean"] for m in METHODS]
        sd = [t[m][key]["sd"] for m in METHODS]
        ax.bar(range(4), ms_, 0.7, yerr=sd, color=[METHOD_COLOR[m] for m in METHODS],
               error_kw={"elinewidth": 0.7, "capsize": 2, "ecolor": INK2})
        ax.set_xticks(range(4), ["PCA", "DPCA", "AE1", "AE2"])
        ax.set_title(lab)
        lo = min(ms_) - 0.1 if key in ("f1", "roc_auc") else 0
        ax.set_ylim(max(0, lo), max(ms_) * 1.12)
    fig.suptitle("SKAB (real test-bench sensors), pooled over 34 experiments", fontsize=9, y=1.05)
    fig.tight_layout()
    save(fig, FIG / "res_skab.png")


def main():
    tables = {}
    f = load("forging")
    if f:
        tables["forging"] = forging_tables(f)
        fig_forging_perfault(tables["forging"])
        fig_forging_roc()
        fig_forging_timeline()
        fig_loss(f)
    a = load("forging_ablation")
    if a:
        tables["forging_ablation"] = {w: {k: ms([r["overall"][k] for r in runs]) for k in
                                          ["f1", "roc_auc", "far", "recall"]} for w, runs in a.items()}
        fig_ablation(a)
    h = load("forging_health")
    if h:
        fig_health(h)
    for name, title in [("tep_rieth", "TEP, Rieth et al. large set (50 test runs per fault)"),
                        ("tep_braatz", "TEP, Braatz set (one test run per fault)")]:
        t = load(name)
        if t:
            tables[name] = tep_tables(t)
            fig_tep_perfault(tables[name], name, title)
    s = load("skab")
    if s:
        tables["skab"] = skab_tables(s)
        fig_skab(tables["skab"])
    (RES / "tables.json").write_text(json.dumps(tables, indent=1))
    print("wrote results/tables.json and docs/figures/res_*.png")


if __name__ == "__main__":
    main()
