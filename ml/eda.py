"""Exploratory data analysis of every data set used, with figures and statistics.

    python -m ml.eda        -> docs/figures/eda_*.png and results/eda.json

For each data set: what is in it, missing values and defects, distributions and
outliers, correlations, regressions that check the data behaves as it should,
the faults it contains, and what it cannot tell us.
"""
from __future__ import annotations

import json
from collections import defaultdict
from datetime import date
from pathlib import Path

import numpy as np
from scipy import stats

from forge.simulator import DAYS, FAULTS, day
from .datasets import SKAB_COLS, TEP_ONSET, skab_files, skab_read, tep_rieth
from .plotstyle import BLUE_RAMP, DIVERGING, INK2, NEUTRAL, SERIES, plt, save
from .tep_meta import TEP_FAULTS, TEP_VARIABLES

ROOT = Path(__file__).resolve().parents[1]
FIG = ROOT / "docs" / "figures"
FORGE = ROOT / "data" / "forge"
OUT: dict = {}


def ols(x, y):
    r = stats.linregress(x, y)
    t = stats.t.ppf(0.975, len(x) - 2)
    return {"slope": r.slope, "slope_ci95": [r.slope - t * r.stderr, r.slope + t * r.stderr],
            "intercept": r.intercept, "r2": r.rvalue ** 2, "p": r.pvalue, "n": len(x)}


# ======================================================================= FORGING
def load_forge():
    rows = defaultdict(list)
    for i in range(DAYS):
        for p in ("P-101", "P-201"):
            c = np.load(FORGE / "clean" / day(i).isoformat() / f"{p}.npz")
            lab = np.load(FORGE / "labels" / day(i).isoformat() / f"{p}.npz")
            n = len(lab["label"])
            f = c["force"]
            rows["press"] += [p] * n
            rows["day"] += [i] * n
            rows["stroke"] += list(range(n))
            rows["peak_force"].append(f.max(1))
            rows["contact"].append((f > 0.1 * f.max(1, keepdims=True)).sum(1) / f.shape[1] * 0.8)
            rows["mean_speed"].append(c["speed"][:, :100].mean(1))
            rows["die_temp"].append(c["die_temp"])
            rows["hyd"].append(c["hyd"])
            rows["billet_temp"].append(c["billet_temp"])
            rows["energy_kj"].append((f * c["speed"] * 0.8 / f.shape[1]).sum(1) / 1000 / 0.6)
            rows["label"].append(lab["label"])
            rows["wear"].append(lab["wear"])
    out = {k: (np.concatenate(v) if isinstance(v[0], np.ndarray) else np.array(v)) for k, v in rows.items()}
    return out


def forge_eda():
    d = load_forge()
    summary = json.loads((FORGE / "summary.json").read_text())
    res = {"strokes": int(len(d["label"])),
           "label_counts": {FAULTS[k]: int(v) for k, v in zip(*np.unique(d["label"], return_counts=True))}}

    # --- example curves per fault ------------------------------------------------
    fig, axes = plt.subplots(2, 3, figsize=(7.2, 4.0), sharex=True, sharey=True)
    u = np.linspace(0, 0.8, 120)
    i0 = 4
    c = np.load(FORGE / "clean" / day(i0).isoformat() / "P-101.npz")
    lab = np.load(FORGE / "labels" / day(i0).isoformat() / "P-101.npz")["label"]
    band = np.percentile(c["force"][lab == 0], [5, 50, 95], axis=0) / 1000
    picks = {"cold_billet": None, "misplaced_billet": None, "lube_failure": None, "hydraulic_dip": None,
             "die_wear": None, "thermocouple_drift": None}
    for name in picks:
        f = FAULTS.index(name)
        for i in range(DAYS):
            for p in ("P-101", "P-201"):
                lb = np.load(FORGE / "labels" / day(i).isoformat() / f"{p}.npz")
                idx = np.flatnonzero(lb["label"] == f)
                if len(idx) and picks[name] is None:
                    cc = np.load(FORGE / "clean" / day(i).isoformat() / f"{p}.npz")
                    k = idx[len(idx) - 1] if name == "die_wear" else idx[0]
                    picks[name] = (cc["force"][k] / 1000, f"{p}, {day(i):%d %b}")
    for ax, (name, val) in zip(axes.ravel(), picks.items()):
        ax.fill_between(u, band[0], band[2], color="#e3e3e3", lw=0, label="normal 5-95 %")
        ax.plot(u, band[1], color=NEUTRAL, lw=1.0, label="normal median")
        ax.plot(u, val[0], color=SERIES[0], lw=1.4, label="example stroke")
        ax.set_title(f"{name.replace('_', ' ')}  ({val[1]})", fontsize=8.5)
    for ax in axes[1]:
        ax.set_xlabel("time in stroke (s)")
    for ax in axes[:, 0]:
        ax.set_ylabel("force (MN)")
    axes[0, 0].legend(loc="upper left", fontsize=7)
    fig.suptitle("Synthetic forge-press force curves: each fault type against the normal envelope", fontsize=10)
    save(fig, FIG / "eda_forge_curves.png")

    # --- distributions and outliers -----------------------------------------------
    feats = [("peak_force", "peak force (kN)"), ("billet_temp", "billet temperature (°C)"),
             ("die_temp", "die temperature (°C)"), ("hyd", "peak hydraulic pressure (bar)"),
             ("contact", "contact time (s)"), ("energy_kj", "work per stroke (kJ)")]
    fig, axes = plt.subplots(2, 3, figsize=(7.2, 4.2))
    res["features"] = {}
    for ax, (k, lab_) in zip(axes.ravel(), feats):
        x = d[k]
        q1, q3 = np.percentile(x, [25, 75])
        iqr_out = (x < q1 - 1.5 * (q3 - q1)) | (x > q3 + 1.5 * (q3 - q1))
        z_out = np.abs(stats.zscore(x)) > 3
        faulty = d["label"] > 0
        res["features"][k] = {
            "mean": float(x.mean()), "sd": float(x.std()), "min": float(x.min()), "max": float(x.max()),
            "skew": float(stats.skew(x)), "kurtosis": float(stats.kurtosis(x)),
            "iqr_outliers": int(iqr_out.sum()), "z3_outliers": int(z_out.sum()),
            "z3_outliers_that_are_faults": float(faulty[z_out].mean()) if z_out.any() else None,
            "faults_caught_by_z3": float(z_out[faulty].mean())}
        ax.hist(x[~faulty], bins=60, color=SERIES[0], alpha=0.85, label="normal")
        ax.hist(x[faulty], bins=60, color=SERIES[1], alpha=0.85, label="labelled fault")
        ax.set_xlabel(lab_)
        ax.set_yscale("log")
        ax.text(0.98, 0.95, f"|z|>3: {z_out.sum()}\nIQR: {iqr_out.sum()}", transform=ax.transAxes,
                ha="right", va="top", fontsize=7, color=INK2)
    axes[0, 0].legend(loc="upper left", fontsize=7)
    axes[0, 0].set_ylabel("strokes (log)")
    axes[1, 0].set_ylabel("strokes (log)")
    fig.suptitle("Distributions of per-stroke features (all 77,859 cleaned strokes)", fontsize=10)
    fig.tight_layout()
    save(fig, FIG / "eda_forge_distributions.png")

    # --- correlation ----------------------------------------------------------------
    names = [k for k, _ in feats]
    m = np.corrcoef(np.stack([d[k] for k in names]))
    res["correlation"] = {"features": names, "matrix": np.round(m, 3).tolist()}
    fig, ax = plt.subplots(figsize=(4.2, 3.6))
    im = ax.imshow(m, cmap=DIVERGING, vmin=-1, vmax=1)
    ax.set_xticks(range(len(names)), [n.replace("_", " ") for n in names], rotation=40, ha="right")
    ax.set_yticks(range(len(names)), [n.replace("_", " ") for n in names])
    for i in range(len(names)):
        for j in range(len(names)):
            ax.text(j, i, f"{m[i, j]:.2f}", ha="center", va="center", fontsize=7,
                    color="white" if abs(m[i, j]) > 0.6 else "black")
    ax.grid(False)
    fig.colorbar(im, ax=ax, shrink=0.8, label="Pearson r")
    ax.set_title("Correlation of per-stroke features")
    save(fig, FIG / "eda_forge_correlation.png")

    # --- regressions -------------------------------------------------------------------
    normal = (d["label"] == 0) & (d["wear"] < 0.01)
    reg1 = ols(d["billet_temp"][normal], d["peak_force"][normal])
    resid = d["peak_force"][normal] - (reg1["intercept"] + reg1["slope"] * d["billet_temp"][normal])
    res["regression_force_vs_billet_temp"] = {**reg1, "resid_sd": float(resid.std()),
                                              "shapiro_p_on_2000": float(stats.shapiro(
                                                  np.random.default_rng(0).choice(resid, 2000))[1])}
    w201 = (d["press"] == "P-201") & (d["day"] >= 7) & (d["label"] != FAULTS.index("cold_billet"))
    reg2 = ols(d["wear"][w201] * 100, d["peak_force"][w201])
    res["regression_force_vs_die_wear"] = reg2
    fig, axes = plt.subplots(1, 3, figsize=(7.4, 2.6))
    rng = np.random.default_rng(1)
    s = rng.choice(np.flatnonzero(normal), 4000, replace=False)
    axes[0].scatter(d["billet_temp"][s], d["peak_force"][s] / 1000, s=3, color=SERIES[0], alpha=0.35, lw=0)
    xs = np.linspace(1160, 1240, 10)
    axes[0].plot(xs, (reg1["intercept"] + reg1["slope"] * xs) / 1000, color="black", lw=1.4)
    axes[0].set_xlabel("billet temperature (°C)")
    axes[0].set_ylabel("peak force (MN)")
    axes[0].set_title(f"(a) slope {reg1['slope']:.1f} kN/°C, R² {reg1['r2']:.2f}", fontsize=8.5)
    fitted = reg1["intercept"] + reg1["slope"] * d["billet_temp"][s]
    axes[1].scatter(fitted / 1000, (d["peak_force"][s] - fitted) / 1000, s=3, color=SERIES[0], alpha=0.35, lw=0)
    axes[1].axhline(0, color="black", lw=1)
    axes[1].set_xlabel("fitted peak force (MN)")
    axes[1].set_ylabel("residual (MN)")
    axes[1].set_title("(b) residuals: no structure left", fontsize=8.5)
    ss = rng.choice(np.flatnonzero(w201), 3000, replace=False)
    axes[2].scatter(d["wear"][ss] * 100, d["peak_force"][ss] / 1000, s=3, color=SERIES[1], alpha=0.35, lw=0)
    xw = np.linspace(0, 14, 10)
    axes[2].plot(xw, (reg2["intercept"] + reg2["slope"] * xw) / 1000, color="black", lw=1.4)
    axes[2].set_xlabel("die wear, P-201 (% friction increase)")
    axes[2].set_ylabel("peak force (MN)")
    axes[2].set_title(f"(c) slope {reg2['slope']:.0f} kN per %, R² {reg2['r2']:.2f}", fontsize=8.5)
    fig.tight_layout()
    save(fig, FIG / "eda_forge_regression.png")

    # --- data-quality defects per day ---------------------------------------------------
    cl = [c for c in summary["cleaning"]]
    fig, axes = plt.subplots(1, 2, figsize=(7.2, 2.5), sharey=True)
    keys = [("duplicates_removed", "duplicates"), ("spikes_repaired", "spikes"), ("strokes_dropped", "dropped"),
            ("die_temp_imputed", "die temp imputed")]
    res["cleaning_by_press"] = {}
    for ax, p in zip(axes, ("P-101", "P-201")):
        rows = [c for c in cl if c["asset"] == p]
        x = np.arange(len(rows))
        wdt = 0.2
        for j, (k, nm) in enumerate(keys):
            ax.bar(x + (j - 1.5) * wdt, [r.get(k, 0) for r in rows], width=wdt * 0.9, color=SERIES[j], label=nm)
        ax.set_xticks(x, [r["day"][5:] for r in rows], rotation=60, fontsize=7)
        ax.set_title(p)
        res["cleaning_by_press"][p] = {k: int(sum(r.get(k, 0) for r in rows)) for k, _ in keys} | {
            "strokes_raw": int(sum(r["strokes_raw"] for r in rows))}
    axes[0].set_ylabel("count per day")
    axes[1].legend(ncol=2, fontsize=7, loc="upper left")
    fig.suptitle("What the cleaning layer repaired, per press and day", fontsize=10)
    fig.tight_layout()
    save(fig, FIG / "eda_forge_cleaning.png")

    # --- die temperature over time ----------------------------------------------------
    fig, axes = plt.subplots(2, 1, figsize=(7.2, 3.6), sharex=True)
    for ax, p in zip(axes, ("P-101", "P-201")):
        m_ = d["press"] == p
        xx = d["day"][m_] + d["stroke"][m_] / np.bincount(d["day"][m_])[d["day"][m_]]
        ax.plot(xx, d["die_temp"][m_], color=SERIES[0], lw=0.4)
        bad = m_ & (d["label"] == FAULTS.index("thermocouple_drift"))
        if bad.any():
            xb = d["day"][bad] + d["stroke"][bad] / np.bincount(d["day"][m_], minlength=DAYS)[d["day"][bad]]
            ax.scatter(xb, d["die_temp"][bad], s=1, color=SERIES[7], label="labelled drift")
            ax.legend(loc="upper left", markerscale=6)
        ax.set_ylabel(f"{p} die temp (°C)")
    axes[0].axvline(6, color="black", lw=0.8, ls="--")
    axes[0].text(6.05, axes[0].get_ylim()[0] + 5, "die change", fontsize=7)
    axes[1].axvline(7, color="black", lw=0.8, ls="--")
    axes[1].text(7.05, axes[1].get_ylim()[0] + 5, "wear starts", fontsize=7)
    axes[1].set_xticks(range(0, DAYS + 1, 2), [f"{day(i):%d %b}" for i in range(0, DAYS + 1, 2)])
    fig.suptitle("Die temperature per stroke (dips are machine stops)", fontsize=10)
    save(fig, FIG / "eda_forge_dietemp.png")

    # --- KPI trends with regression ----------------------------------------------------
    vals = defaultdict(list)
    for v in summary["values"]:
        vals[v["kpi"]].append(v["value"])
    res["kpi_trends"] = {}
    fig, axes = plt.subplots(1, 2, figsize=(7.2, 2.6))
    for j, k in enumerate(["P-101.OEE", "P-201.OEE", "P-102.OEE", "P-202.OEE"]):
        y = np.array(vals[k])
        x = np.arange(len(y))
        r = ols(x, y)
        w1, w2 = y[:7], y[7:]
        t = stats.ttest_ind(w1, w2, equal_var=False)
        res["kpi_trends"][k] = {**r, "week1_mean": float(w1.mean()), "week2_mean": float(w2.mean()),
                                "welch_t": float(t.statistic), "welch_p": float(t.pvalue)}
        ax = axes[0] if j < 2 else axes[1]
        ax.plot(x, y, "o-", color=SERIES[j % 2], ms=3, label=f"{k[:5]}  slope {r['slope'] * 100:+.2f} pp/day (p={r['p']:.3f})")
        ax.plot(x, r["intercept"] + r["slope"] * x, color=SERIES[j % 2], lw=0.9, ls="--")
    for ax, t in zip(axes, ("Forge presses", "Trim presses")):
        ax.set_title(t)
        ax.set_xticks(range(0, DAYS, 2), [f"{day(i):%d %b}" for i in range(0, DAYS, 2)], fontsize=7)
        ax.set_ylabel("daily OEE")
        ax.legend(fontsize=7, loc="lower left")
        ax.set_ylim(0.55, 1.0)
    fig.tight_layout()
    save(fig, FIG / "eda_kpi_trends.png")
    for k in ("P-101.EPP", "P-201.EPP"):
        r = ols(np.array(vals[k.replace("EPP", "OEE")]), np.array(vals[k]))
        res["kpi_trends"][k + "_vs_OEE"] = r
    OUT["forging"] = res
    print("forging EDA done")


# =========================================================================== TEP
def tep_eda():
    data = tep_rieth(50)
    tr = np.concatenate(data["train"])
    res = {"train_samples": int(len(tr)), "variables": 52, "missing": int(np.isnan(tr).sum()),
           "duplicate_rows": int(len(tr) - len(np.unique(tr, axis=0))),
           "constant_columns": int((tr.std(0) < 1e-9).sum())}
    z = (tr - tr.mean(0)) / tr.std(0)
    out_rate = (np.abs(z) > 3).mean(0)
    res["z3_rate_per_variable"] = {v["tag"]: float(r) for v, r in zip(TEP_VARIABLES, out_rate)}
    res["skew"] = {v["tag"]: float(s) for v, s in zip(TEP_VARIABLES, stats.skew(tr))}
    res["kurtosis"] = {v["tag"]: float(s) for v, s in zip(TEP_VARIABLES, stats.kurtosis(tr))}
    fig, ax = plt.subplots(figsize=(7.2, 2.4))
    ax.bar(range(52), out_rate * 100, color=[SERIES[0] if i < 41 else SERIES[1] for i in range(52)], width=0.8)
    ax.axhline(0.27, color="black", lw=0.9, ls="--")
    ax.text(51.5, 0.3, "Gaussian expectation 0.27 %", ha="right", va="bottom", fontsize=7)
    ax.set_xticks(range(0, 52, 3), [TEP_VARIABLES[i]["tag"].replace("XMEAS", "M").replace("XMV", "V")
                                    for i in range(0, 52, 3)], rotation=60, fontsize=7)
    ax.set_ylabel("|z| > 3 (% of samples)")
    ax.set_title("TEP fault-free training data: outlier rate per variable (blue = measured, orange = manipulated)")
    save(fig, FIG / "eda_tep_outliers.png")

    m = np.corrcoef(tr.T)
    fig, axes = plt.subplots(1, 2, figsize=(7.4, 3.2), gridspec_kw={"width_ratios": [1.2, 1]})
    im = axes[0].imshow(m, cmap=DIVERGING, vmin=-1, vmax=1)
    axes[0].set_title("Correlation, 52 variables")
    axes[0].set_xlabel("variable index"); axes[0].set_ylabel("variable index")
    axes[0].grid(False)
    fig.colorbar(im, ax=axes[0], shrink=0.8)
    ev = np.linalg.eigvalsh(np.cov(z.T))[::-1]
    cum = np.cumsum(ev) / ev.sum()
    k90 = int(np.searchsorted(cum, 0.9) + 1)
    axes[1].plot(range(1, 53), cum, color=SERIES[0], marker="o", ms=2)
    axes[1].axhline(0.9, color="black", lw=0.8, ls="--")
    axes[1].axvline(k90, color="black", lw=0.8, ls=":")
    axes[1].set_xlabel("principal components"); axes[1].set_ylabel("cumulative variance explained")
    axes[1].set_title(f"Scree: {k90} PCs reach 90 %")
    fig.tight_layout()
    save(fig, FIG / "eda_tep_corr_scree.png")
    res["pcs_for_90pct"] = k90
    off = np.abs(m[np.triu_indices(52, 1)])
    res["abs_corr_pairs_over_0.8"] = int((off > 0.8).sum())

    mu, sd = tr.mean(0), tr.std(0)
    shift = np.zeros((20, 52))
    for f in range(1, 21):
        post = np.concatenate([r[TEP_ONSET:] for r in data["test_fault"][f]])
        shift[f - 1] = np.abs((post.mean(0) - mu) / sd) + (post.std(0) / sd - 1).clip(0)
    res["fault_signature_max"] = {f: float(shift[f - 1].max()) for f in range(1, 21)}
    res["fault_top_variable"] = {f: TEP_VARIABLES[int(shift[f - 1].argmax())]["tag"] for f in range(1, 21)}
    fig, ax = plt.subplots(figsize=(7.2, 3.0))
    im = ax.imshow(np.log10(shift + 0.01), aspect="auto", cmap="Blues")
    ax.set_yticks(range(20), [f"IDV({f})" for f in range(1, 21)], fontsize=6.5)
    ax.set_xlabel("variable index (1-41 measured, 42-52 manipulated)")
    ax.grid(False)
    cb = fig.colorbar(im, ax=ax, shrink=0.85)
    cb.set_label("log10 standardised change")
    ax.set_title("Fault signatures: how far each fault moves each variable (mean shift + extra spread)")
    save(fig, FIG / "eda_tep_signatures.png")

    fig, axes = plt.subplots(1, 3, figsize=(7.4, 2.3), sharex=True)
    for ax, (f, col) in zip(axes, [(1, 3), (6, 0), (13, 6)]):
        for j, r in enumerate(data["test_fault"][f][:3]):
            ax.plot(np.arange(960) * 3 / 60, r[:, col], color=SERIES[j], lw=0.7)
        ax.axvline(TEP_ONSET * 3 / 60, color="black", lw=0.8, ls="--")
        ax.set_title(f"IDV({f}): {TEP_VARIABLES[col]['tag']}", fontsize=8.5)
        ax.set_xlabel("hours")
    axes[0].set_ylabel("value (3 runs)")
    fig.tight_layout()
    save(fig, FIG / "eda_tep_examples.png")
    OUT["tep"] = res
    print("TEP EDA done")


# ========================================================================== SKAB
def skab_eda():
    import pandas as pd
    files = skab_files()
    frames = []
    for f in files:
        df = skab_read(f)
        df["file"] = f"{f.parent.name}/{f.name}"
        df["row"] = np.arange(len(df))
        frames.append(df)
    df = pd.concat(frames)
    dt = np.concatenate([np.diff(f["datetime"].values).astype("timedelta64[ms]").astype(float) / 1000 for f in frames])
    res = {"files": len(files), "rows": int(len(df)), "missing": int(df[SKAB_COLS].isna().sum().sum()),
           "duplicate_timestamps": int(sum(f["datetime"].duplicated().sum() for f in frames)),
           "anomaly_share": float(df["anomaly"].mean()),
           "sampling_interval_s": {"median": float(np.median(dt)), "p05": float(np.percentile(dt, 5)),
                                   "p95": float(np.percentile(dt, 95)), "max": float(dt.max()),
                                   "share_not_1s": float(np.mean(np.abs(dt - 1) > 0.1))},
           "per_file_anomaly_share": {f: float(g["anomaly"].mean()) for f, g in df.groupby("file")}}
    # normal vs anomalous; and non-stationarity of normal data (first 400 rows vs later normal rows)
    res["smd_anomaly_vs_normal"], res["ks_first400_vs_later_normal"] = {}, {}
    for c in SKAB_COLS:
        a, n = df.loc[df.anomaly == 1, c], df.loc[df.anomaly == 0, c]
        res["smd_anomaly_vs_normal"][c] = float((a.mean() - n.mean()) / n.std())
        ks = []
        for f in frames:
            first, later = f[c].values[:400], f.loc[(f.row >= 400) & (f.anomaly == 0), c].values
            if len(later) > 50:
                ks.append(stats.ks_2samp(first, later).statistic)
        res["ks_first400_vs_later_normal"][c] = float(np.median(ks))

    f0 = frames[0]
    fig, axes = plt.subplots(len(SKAB_COLS), 1, figsize=(7.2, 6.2), sharex=True)
    t = (f0["datetime"] - f0["datetime"].iloc[0]).dt.total_seconds() / 60
    for ax, c in zip(axes, SKAB_COLS):
        ax.plot(t, f0[c], color=SERIES[0], lw=0.6)
        ax.fill_between(t, 0, 1, where=f0["anomaly"] == 1, transform=ax.get_xaxis_transform(),
                        color=SERIES[7], alpha=0.12, lw=0)
        ax.axvline(t.iloc[400], color="black", lw=0.7, ls="--")
        ax.set_ylabel(c.replace("Accelerometer", "Acc").replace("Volume Flow RateRMS", "Flow"), fontsize=7, rotation=0,
                      ha="right", va="center")
        ax.tick_params(labelsize=6.5)
    axes[0].set_title("SKAB valve1/0.csv: 8 real sensors; shaded = labelled anomaly; dashed = end of training rows")
    axes[-1].set_xlabel("minutes")
    save(fig, FIG / "eda_skab_example.png")

    fig, axes = plt.subplots(1, 3, figsize=(7.4, 2.5))
    axes[0].hist(dt, bins=np.linspace(0, 3, 61), color=SERIES[0])
    axes[0].set_yscale("log"); axes[0].set_xlabel("sampling interval (s)"); axes[0].set_ylabel("count (log)")
    axes[0].set_title("Irregular sampling", fontsize=8.5)
    smd = res["smd_anomaly_vs_normal"]
    names = [c.replace("Accelerometer", "Acc").replace("Volume Flow RateRMS", "Flow") for c in SKAB_COLS]
    axes[1].barh(names, [smd[c] for c in SKAB_COLS], color=SERIES[1])
    axes[1].axvline(0, color="black", lw=0.8)
    axes[1].set_xlabel("standardised mean difference"); axes[1].set_title("Anomalous vs normal rows", fontsize=8.5)
    ks = res["ks_first400_vs_later_normal"]
    axes[2].barh(names, [ks[c] for c in SKAB_COLS], color=SERIES[2])
    axes[2].set_xlabel("median KS statistic"); axes[2].set_title("Normal data drifts after row 400", fontsize=8.5)
    axes[2].set_yticklabels([])
    fig.tight_layout()
    save(fig, FIG / "eda_skab_quality.png")
    OUT["skab"] = res
    print("SKAB EDA done")


def main():
    forge_eda()
    tep_eda()
    skab_eda()
    (ROOT / "results").mkdir(exist_ok=True)
    (ROOT / "results" / "eda.json").write_text(json.dumps(OUT, indent=1, default=float))
    print("wrote results/eda.json and docs/figures/eda_*.png")


if __name__ == "__main__":
    main()
