# Anomaly detection: data, methods and results

The short version is in the [README](../README.md). Figures and discussion are in the
[report](report/report.pdf).

## Data

**Synthetic forging data** (`forge/simulator.py`). The simulator models 2 presses × 14 days
× 2 shifts, about 2,800 strokes per press per day. Each stroke records:

- a 120-sample force curve, with peak force set by billet temperature
- ram speed
- die temperature, with heat-up and cool-down whenever the press stops
- hydraulic pressure
- the billet temperature from the heater pyrometer

Six faults are injected:

| Fault | Type | Days |
|---|---|---|
| Cold billet | sudden | any |
| Misplaced billet | sudden | any |
| Lubrication failure | sudden | any |
| Hydraulic dip | sudden | any |
| Die wear on P-201 | gradual, 0 → 14% extra force | from day 7 |
| Loose thermocouple on P-101 | drift up to +30 °C | days 10–12 |

The raw layer also gets realistic defects:

- force spikes
- short and long dropouts
- duplicated records
- a historian gap

**Everything about this data is synthetic.** It is useful because the ground truth is
known; it is not evidence about real presses.

**Public data for outside validation:**

- **TEP, Rieth et al. 2017.** Tennessee Eastman simulation; 500 fault-free training runs,
  20 faults × 500 test runs, of which 50 test runs per fault are used. Harvard Dataverse,
  doi:10.7910/DVN/6C3JR1.
- **TEP, Braatz.** The classic small set: 500 training samples, 21 faults with one test
  run each.
- **SKAB.** Real sensors on a water-circulation test bench at Skoltech. 34 experiments,
  37,401 rows, 8 sensors (DOI 10.34740/KAGGLE/DSV/1693952).

`python -m ml.download` fetches all of it and writes SHA-256 checksums to
`data/raw/MANIFEST.json`.

## Methods

**Baselines:**

- **PCA:** keeps the components that explain 90% of variance.
- **DPCA:** PCA with 2 lags.

**AE one-stage.** An MLP autoencoder on single strokes. It uses three statistics:

- SPE (reconstruction error)
- T² (Mahalanobis distance in the latent space)
- a combination of the two

**AE two-stage.** The one-stage model is stage 1. Stage 2 is a 1-D convolutional
autoencoder that reads a causal window of the last W = 32 stage-1 outputs (latent code and
residual), so it can see slow changes that no single stroke shows.

**Same calibration for every method.** Each statistic is scaled by its 99th percentile on
fault-free validation data, the score is the largest scaled statistic, and the alarm
threshold is the 99th percentile of that score. So every method aims at a 1% false-alarm
rate (FAR). Threshold-free ROC AUC is reported as well.

**Forging split, by day:**

| Split | Days | Strokes |
|---|---|---|
| Train | 0–3 | 23,237 |
| Validation | 4 | 5,998 |
| Test | 5–13 | 48,624 |

About 2% of the training strokes contain sudden faults that were left in on purpose, as
they would be in a real plant.

## Results

Mean ± SD over seeds. PCA and DPCA are deterministic, so they have no SD.

**TABLE I. Synthetic forging, test days 5–13 (5 seeds)**

| Method | F1 | ROC AUC | FAR | Die-wear recall | Drift recall |
|---|---|---|---|---|---|
| PCA | 0.063 | 0.633 | 0.07% | 0.01 | 0.00 |
| DPCA | 0.078 | 0.636 | 0.82% | 0.04 | 0.01 |
| AE one-stage | 0.094 ± 0.016 | 0.687 ± 0.011 | 0.19% | 0.01 | 0.03 |
| **AE two-stage** | **0.536 ± 0.099** | **0.895 ± 0.018** | 1.03% | **0.37** | **0.35** |

- **Sudden faults.** Every method catches misplaced billets and hydraulic dips (recall
  1.00, except DPCA). Both autoencoders catch cold billets better (0.54–0.58, against 0.10
  for PCA).
- **Slow faults.** Only the two-stage model sees them. It detects die wear when the extra
  force averages 5.1% ± 0.9%, about 1,300 strokes after wear passes the 4% label threshold.
- **Thermocouple drift.** The two-stage model does not raise a sustained alarm on the day
  the drift starts. It does flag 24% of P-101's strokes the next day and 69% the day after.

**TABLE II. Stage-2 window length (3 seeds; W = 32 was fixed before testing)**

| W | 8 | 32 | 128 | 256 |
|---|---|---|---|---|
| F1 | 0.39 ± 0.06 | 0.58 ± 0.09 | 0.72 ± 0.04 | 0.73 ± 0.01 |
| FAR | 0.8% | 1.1% | 2.3% | 2.0% |

Longer windows find more of the wear, but their false-alarm rate creeps above the 1%
target. I report this as a sensitivity check and did not use it to pick W.

**TABLE III. TEP: mean detection rate at 1% FAR, faults 3, 9 and 15 excluded**

| Method | Rieth (3 seeds) | Braatz (5 seeds) |
|---|---|---|
| PCA | 0.755 | 0.756 |
| DPCA | 0.772 | **0.788** |
| AE one-stage | 0.704 ± 0.003 | 0.673 ± 0.029 |
| **AE two-stage** | **0.916 ± 0.001** | 0.754 ± 0.036 |

On the Rieth set the two-stage model wins clearly (mean AUC 0.986 against 0.937 for DPCA).
The gain comes from the slow faults:

| TEP fault | AE two-stage | DPCA |
|---|---|---|
| IDV 5 | 1.00 | 0.25 |
| IDV 10 | 0.68 | 0.32 |
| IDV 16 | 0.72 | 0.27 |
| IDV 19 | 0.62 | 0.23 |
| IDV 20 | 0.82 | 0.55 |

On the small Braatz set, with only 500 training samples, it does **not** beat DPCA, and its
threshold from 100 validation samples gives a 10% FAR instead of 1%. **The deep model needs
data.** For the 1% FAR column, the threshold is set on the fault-free test runs, which is
an oracle setting used only so the methods can be compared fairly.

**TABLE IV. SKAB (real sensors), pooled over 34 experiments, 5 seeds**

| Method | F1 | ROC AUC | False-alarm rate | Missed-alarm rate |
|---|---|---|---|---|
| PCA | 0.755 | 0.780 | 45.9% | 15.3% |
| **DPCA** | **0.783** | **0.833** | 47.3% | 9.3% |
| AE one-stage | 0.767 ± 0.004 | 0.798 ± 0.005 | 41.4% | 15.6% |
| AE two-stage | 0.777 ± 0.004 | 0.825 ± 0.006 | 52.8% | **7.4%** |

On real sensors, **the two-stage model does not beat DPCA.** It misses the fewest
anomalies, but it also raises the most false alarms. Every method has a high false-alarm
rate here, because SKAB's normal data drifts during each experiment as the water warms up
(see the EDA in the report).

All figures are in [`figures/`](figures/).
