"""Detectors shared by every experiment: PCA, dynamic PCA, a one-stage autoencoder
and the two-stage autoencoder, plus the calibration and metric code.

Data shape convention: a data set is a list of "runs", each an (n_i, d) array of
consecutive observations in time order (a forge press-day of strokes, a TEP
simulation run, a SKAB experiment). Windows never cross run boundaries.

Two-stage autoencoder
  Stage 1  an MLP autoencoder on single observations. It learns how the
           variables of ONE observation relate to each other. Outputs per
           observation: latent code z (k dims) and residual r = x - x_hat.
  Stage 2  a 1-D convolutional autoencoder on windows of W consecutive
           [z, r] vectors. It learns how observations normally follow each
           other, so slow drifts that look normal one observation at a time
           can still stand out.
  Statistics  SPE = ||r||^2, T2 = Mahalanobis distance of z, and S2 = stage-2
           reconstruction error of the window ending at each observation.

Calibration (identical for every method, so comparisons are fair)
  each statistic is divided by its 99th percentile on validation data; the
  detector's score is the maximum of the normalised statistics; the alarm
  threshold is the 99th percentile of that score on validation data. So every
  method is tuned to the same nominal 1 % false-alarm rate.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field

import numpy as np
import torch
from sklearn.decomposition import PCA
from sklearn.metrics import average_precision_score, roc_auc_score
from torch import nn

DEVICE = torch.device("cuda" if torch.cuda.is_available() else "cpu")
Q = 0.99


# ----------------------------------------------------------------- utilities
class Scaler:
    def fit(self, runs):
        x = np.concatenate(runs)
        self.mu, self.sd = x.mean(0), x.std(0) + 1e-8
        return self

    def __call__(self, runs):
        return [((r - self.mu) / self.sd).astype(np.float32) for r in runs]


def windows(run: np.ndarray, w: int) -> np.ndarray:
    """Causal windows: window t holds observations t-w+1..t (left-padded with the first row)."""
    pad = np.concatenate([np.repeat(run[:1], w - 1, axis=0), run])
    idx = np.arange(len(run))[:, None] + np.arange(w)[None, :]
    return pad[idx]                                    # (n, w, d)


class Windowed:
    """Causal windows built on the fly on the GPU (memory: one copy of the data, not W)."""

    def __init__(self, runs: list[np.ndarray], w: int):
        parts, idx, off = [], [], 0
        for r in runs:
            parts.append(np.concatenate([np.repeat(r[:1], w - 1, axis=0), r]))
            idx.append(off + np.arange(len(r))[:, None] + np.arange(w)[None, :])
            off += len(r) + w - 1
        self.f = torch.as_tensor(np.concatenate(parts).astype(np.float32), device=DEVICE)
        self.idx = torch.as_tensor(np.concatenate(idx), device=DEVICE)

    def __len__(self):
        return len(self.idx)

    def __getitem__(self, sel):
        return self.f[self.idx[sel]]


def lagged(run: np.ndarray, lags: int) -> np.ndarray:
    return windows(run, lags + 1).reshape(len(run), -1)


def mahalanobis(z, mu, inv):
    d = z - mu
    return np.einsum("ij,jk,ik->i", d, inv, d)


# ----------------------------------------------------------------- PCA family
class PCADetector:
    name = "PCA"

    def __init__(self, var: float = 0.90, lags: int = 0):
        self.var, self.lags = var, lags
        if lags:
            self.name = f"DPCA (lags={lags})"

    def _x(self, runs):
        return np.concatenate([lagged(r, self.lags) if self.lags else r for r in runs])

    def fit(self, train, val=None):
        self.sc = Scaler().fit(train)
        x = self._x(self.sc(train))
        self.pca = PCA(n_components=self.var, svd_solver="full").fit(x)
        self.k = self.pca.n_components_
        return self

    def stats(self, runs):
        x = self._x(self.sc(runs))
        t = self.pca.transform(x)
        t2 = (t ** 2 / self.pca.explained_variance_).sum(1)
        spe = ((x - self.pca.inverse_transform(t)) ** 2).sum(1)
        return {"T2": t2, "SPE": spe}


# ------------------------------------------------------------- autoencoders
class MLPAE(nn.Module):
    def __init__(self, d, hidden=(128, 64), latent=16, dropout=0.0):
        super().__init__()
        enc, last = [], d
        for h in hidden:
            enc += [nn.Linear(last, h), nn.GELU(), nn.Dropout(dropout)]
            last = h
        self.enc = nn.Sequential(*enc, nn.Linear(last, latent))
        dec, last = [], latent
        for h in reversed(hidden):
            dec += [nn.Linear(last, h), nn.GELU()]
            last = h
        self.dec = nn.Sequential(*dec, nn.Linear(last, d))

    def forward(self, x):
        z = self.enc(x)
        return self.dec(z), z


class ConvSeqAE(nn.Module):
    """1-D convolutional autoencoder over a window of W observations (channels = features)."""

    def __init__(self, d, w, latent=16, width=64):
        super().__init__()
        self.w = w
        self.enc = nn.Sequential(
            nn.Conv1d(d, width, 3, padding=1), nn.GELU(),
            nn.Conv1d(width, width, 3, padding=1, stride=2), nn.GELU(),
            nn.Flatten(), nn.Linear(width * ((w + 1) // 2), latent))
        self.dec_fc = nn.Linear(latent, width * w)
        self.dec = nn.Sequential(nn.GELU(), nn.Conv1d(width, width, 3, padding=1), nn.GELU(),
                                 nn.Conv1d(width, d, 3, padding=1))
        self.width = width

    def forward(self, x):                 # x: (b, w, d)
        h = self.enc(x.transpose(1, 2))
        y = self.dec(self.dec_fc(h).view(-1, self.width, self.w))
        return y.transpose(1, 2), h


@dataclass
class TrainLog:
    train: list = field(default_factory=list)
    val: list = field(default_factory=list)
    seconds: float = 0.0
    epochs: int = 0


def fit_ae(model, xtr, xva, epochs=80, lr=1e-3, batch=512, noise=0.0, patience=10, seed=0,
          weight_decay=1e-5) -> TrainLog:
    """Mini-batch Adam with early stopping on validation reconstruction loss."""
    torch.manual_seed(seed)
    model.to(DEVICE)
    xtr_t = xtr if isinstance(xtr, Windowed) else torch.as_tensor(xtr, device=DEVICE)
    xva_t = xva if isinstance(xva, Windowed) else torch.as_tensor(xva, device=DEVICE)
    opt = torch.optim.AdamW(model.parameters(), lr=lr, weight_decay=weight_decay)
    sched = torch.optim.lr_scheduler.ReduceLROnPlateau(opt, factor=0.5, patience=4)
    log, best, best_state, bad = TrainLog(), np.inf, None, 0
    g = torch.Generator(device=DEVICE).manual_seed(seed)
    t0 = time.perf_counter()
    for ep in range(epochs):
        model.train()
        perm = torch.randperm(len(xtr_t), device=DEVICE, generator=g)
        tot = 0.0
        for i in range(0, len(perm), batch):
            xb = xtr_t[perm[i:i + batch]]
            inp = xb + noise * torch.randn_like(xb) if noise else xb   # denoising
            loss = ((model(inp)[0] - xb) ** 2).mean()
            opt.zero_grad(set_to_none=True)
            loss.backward()
            opt.step()
            tot += loss.item() * len(xb)
        model.eval()
        with torch.no_grad():
            v = np.mean([((model(xva_t[i:i + 4096])[0] - xva_t[i:i + 4096]) ** 2).mean().item()
                         for i in range(0, len(xva_t), 4096)])
        log.train.append(tot / len(xtr_t))
        log.val.append(float(v))
        sched.step(v)
        if v < best - 1e-5:
            best, bad = v, 0
            best_state = {k: t.detach().clone() for k, t in model.state_dict().items()}
        else:
            bad += 1
            if bad >= patience:
                break
    model.load_state_dict(best_state)
    log.seconds, log.epochs = time.perf_counter() - t0, len(log.train)
    return log


@torch.no_grad()
def run_model(model, x, chunk=8192):
    model.eval()
    outs, codes = [], []
    for i in range(0, len(x), chunk):
        y, z = model(torch.as_tensor(x[i:i + chunk], device=DEVICE))
        outs.append(y.cpu().numpy())
        codes.append(z.cpu().numpy())
    return np.concatenate(outs), np.concatenate(codes)


class OneStageAE:
    name = "AE (one-stage)"

    def __init__(self, latent=16, hidden=(128, 64), seed=0, epochs=80, noise=0.05, batch=512):
        self.latent, self.hidden, self.seed, self.epochs, self.noise, self.batch = latent, hidden, seed, epochs, noise, batch

    def fit(self, train, val):
        self.sc = Scaler().fit(train)
        xtr, xva = np.concatenate(self.sc(train)), np.concatenate(self.sc(val))
        torch.manual_seed(self.seed)
        self.m1 = MLPAE(xtr.shape[1], self.hidden, self.latent)
        self.log1 = fit_ae(self.m1, xtr, xva, epochs=self.epochs, noise=self.noise, seed=self.seed, batch=self.batch)
        _, z = run_model(self.m1, xtr)
        self.zmu, self.zinv = z.mean(0), np.linalg.pinv(np.cov(z, rowvar=False))
        return self

    def stage1(self, runs):
        out = []
        for r in self.sc(runs):
            y, z = run_model(self.m1, r)
            out.append((r, y, z))
        return out

    def stats(self, runs):
        s1 = self.stage1(runs)
        return {"SPE": np.concatenate([((r - y) ** 2).sum(1) for r, y, _ in s1]),
                "T2": np.concatenate([mahalanobis(z, self.zmu, self.zinv) for *_, z in s1])}


class TwoStageAE(OneStageAE):
    name = "AE (two-stage)"

    def __init__(self, window=20, latent2=16, **kw):
        super().__init__(**kw)
        self.window, self.latent2 = window, latent2

    def _feats(self, s1):
        """Stage-2 input features per observation: [z, r], re-standardised."""
        feats = [np.concatenate([z, r - y], 1) for r, y, z in s1]
        if not hasattr(self, "fsc"):
            self.fsc = Scaler().fit(feats)
        return self.fsc(feats)

    def fit(self, train, val):
        super().fit(train, val)
        wtr = Windowed(self._feats(self.stage1(train)), self.window)
        wva = Windowed(self._feats(self.stage1(val)), self.window)
        torch.manual_seed(self.seed)
        self.m2 = ConvSeqAE(wtr.f.shape[1], self.window, self.latent2)
        self.log2 = fit_ae(self.m2, wtr, wva, epochs=self.epochs, seed=self.seed, batch=self.batch)
        return self

    def stats(self, runs):
        s1 = self.stage1(runs)
        st = {"SPE": np.concatenate([((r - y) ** 2).sum(1) for r, y, _ in s1]),
              "T2": np.concatenate([mahalanobis(z, self.zmu, self.zinv) for *_, z in s1])}
        wd = Windowed(self._feats(s1), self.window)
        s2 = []
        with torch.no_grad():
            self.m2.eval()
            for i in range(0, len(wd), 4096):
                xb = wd[i:i + 4096]
                s2.append(((self.m2(xb)[0] - xb) ** 2).mean(dim=(1, 2)).cpu().numpy())
        st["S2"] = np.concatenate(s2)
        return st


# --------------------------------------------------------------- calibration
@dataclass
class Calibrated:
    scales: dict
    threshold: float

    def score(self, stats: dict) -> np.ndarray:
        return np.max(np.stack([stats[k] / self.scales[k] for k in self.scales]), axis=0)

    def alarm(self, stats: dict) -> np.ndarray:
        return self.score(stats) > self.threshold


def calibrate(val_stats: dict, use: list[str] | None = None, q: float = Q) -> Calibrated:
    use = use or list(val_stats)
    scales = {k: np.quantile(val_stats[k], q) + 1e-12 for k in use}
    combo = np.max(np.stack([val_stats[k] / scales[k] for k in use]), axis=0)
    return Calibrated(scales, float(np.quantile(combo, q)))


# ------------------------------------------------------------------ metrics
def binary_metrics(y: np.ndarray, alarm: np.ndarray, score: np.ndarray) -> dict:
    tp = int((alarm & y).sum()); fp = int((alarm & ~y).sum())
    fn = int((~alarm & y).sum()); tn = int((~alarm & ~y).sum())
    prec = tp / (tp + fp) if tp + fp else 0.0
    rec = tp / (tp + fn) if tp + fn else 0.0
    out = {"tp": tp, "fp": fp, "fn": fn, "tn": tn, "precision": prec, "recall": rec,
           "f1": 2 * prec * rec / (prec + rec) if prec + rec else 0.0,
           "far": fp / (fp + tn) if fp + tn else 0.0, "mar": 1 - rec}
    if 0 < y.sum() < len(y):
        out["roc_auc"] = float(roc_auc_score(y, score))
        out["pr_auc"] = float(average_precision_score(y, score))
    return out


def first_sustained(alarm: np.ndarray, k: int = 5) -> int | None:
    """Index of the first alarm that starts a run of at least k consecutive alarms."""
    run = 0
    for i, a in enumerate(alarm):
        run = run + 1 if a else 0
        if run >= k:
            return i - k + 1
    return None
