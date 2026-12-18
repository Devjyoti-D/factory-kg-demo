# Forge shop knowledge graph

> **Personal demo with synthetic data.** The factory and every sensor reading in the graph
> come from a small simulator in this repository. The project is not affiliated with,
> endorsed by or based on the software of any company or research centre. Public datasets
> (Tennessee Eastman, SKAB) are used only to test the anomaly model on outside data.

## Summary

**What it does.** A small, complete manufacturing data system for one fictional hot-forging
shop, in four parts that tell one story:

- **Graph (Neo4j).** Lines, cells, machines, dies, sensors and KPIs, with validity dates so
  you can ask what the plant looked like on any day. Data sits in three layers (raw sensor
  records → cleaned data → KPI values), linked so any number traces back to its sensor,
  source system and file checksum.
- **REST API (FastAPI).** For example: assets on line 2 on a given date, the lineage of a
  KPI, the provenance of one value. Median response time 4–28 ms.
- **Assistant with human approval.** Plain-English questions become Cypher. Reads run
  read-only. Any change is dry-run and waits for a *different* person to approve it.
- **Anomaly detection.** A two-stage autoencoder flags abnormal press strokes and slow
  drifts. Its daily output goes back into the graph as a `HEALTH` KPI, with lineage like
  every other number.

![The web interface: assets on a line, KPI lineage with value provenance, and the assistant with a pending change request](docs/figures/ui.png)

**The story.** From 7 December the die on press P-201 slowly wears. OEE falls from 0.91 to
0.74 (weekly means), the HEALTH KPI rises from 1–4% of strokes flagged to 86%, and every one of those
numbers can be traced back to the raw force-curve files.

**Main results.** The two-stage autoencoder is compared with PCA and dynamic PCA (DPCA),
all calibrated to the same 1% false-alarm rate. Mean ± SD over 3–5 seeds:

| Dataset | Two-stage autoencoder | Best baseline (DPCA) | Verdict |
|---|---|---|---|
| Synthetic forging, F1 | **0.536 ± 0.099** | 0.078 | Wins: the only method that catches die wear and sensor drift |
| Tennessee Eastman, large set, detection rate | **0.916 ± 0.001** | 0.772 | Wins on real outside data, mainly on slow faults |
| Tennessee Eastman, small set (500 samples), detection rate | 0.754 ± 0.036 | **0.788** | Loses: too little training data |
| SKAB real sensors, F1 | 0.777 ± 0.004 | **0.783** | No better than DPCA |

The model helps when there is plenty of normal data and the faults are slow; on small or
drifting real data it does not beat DPCA. Other results:

- The offline question translator answers 32 of 38 test questions correctly (84%).
- All 52 tests pass.
- The graph's 10 data-quality checks all return zero.

Full analysis: [technical report (PDF)](docs/report/report.pdf). Plain-language
explanation of every part: [WALKTHROUGH.md](docs/WALKTHROUGH.md).

**Run it** (Python 3.11 and Docker):

```bash
docker compose up -d                  # Neo4j
pip install -r requirements.txt       # no GPU or PyTorch needed for the demo
python -m forge.generate              # simulate 14 days of forging data
python -m kg.seed                     # load the graph
uvicorn kg.api:app --port 8000        # then open http://localhost:8000
```

Retraining the models and running the benchmarks needs `requirements-ml.txt`; see
[section 5](#5-run-it-yourself).

---

## 1. The graph

```mermaid
flowchart LR
  subgraph Assets
    Site --- Line --- Cell --- Machine
    Tool -- "INSTALLED_IN (valid_from/to)" --> Machine
    Sensor -- "MOUNTED_ON (valid_from/to)" --> Machine
    Sensor -- "MOUNTED_ON" --> Tool
    Parameter -- DEFINED_FOR --> Machine
  end
  subgraph Definitions
    KPI -- "COMPUTED_FROM (role, valid_from/to)" --> Sensor
    KPI -- COMPUTED_FROM --> Parameter
    KPI -- COMPUTED_FROM --> KPI2[KPI]
    KPI -- MEASURES --> Machine
  end
  subgraph Layers["Data layers (lineage)"]
    L1["Layer 1 · RawData<br/>one file per sensor per day<br/>sha256, samples, missing, defects"]
    L2["Layer 2 · CleanData<br/>one per machine per day<br/>duplicates, spikes, dropped, imputed"]
    L3["Layer 3 · KPIValue<br/>value, quality = ok / estimated"]
    L3 -- DERIVED_FROM --> L2 -- CLEANED_FROM --> L1
  end
  L1 -- RECORDED_BY --> Sensor
  L1 -- INGESTED_VIA --> DataSource
  Sensor -- PUBLISHES_TO --> DataSource
  L2 -- DESCRIBES --> Machine
  L3 -- VALUE_OF --> KPI
  L3 -- GENERATED_BY --> Run["Run (KPI job or ML model)"]
```

The `PART_OF` links between Site, Line, Cell and Machine are shown as plain lines. Machines
carry validity dates too: robot R-102 moves from line 1 to line 2 on 3 December.

**What the validity dates show.** P-101's die is changed on 6 December, and the die
thermocouple goes with it. Ask for the lineage of `P-101.HEALTH` on 5 December and you get
`P-101-DIE_TEMP-1` on die DIE-A17. Ask on 6 December and you get `P-101-DIE_TEMP-2` on
DIE-A18. One query returns both answers, and nothing is overwritten. The convention
everywhere is `valid_from <= day AND (valid_to IS NULL OR valid_to > day)`.

**Size after seeding:**

| Node type | Count |
|---|---|
| Site | 1 |
| Line | 2 |
| Cell | 5 |
| Machine | 10 |
| Tool | 3 |
| Sensor | 30 |
| Parameter | 20 |
| DataSource | 4 |
| KPI | 30 |
| RawData | 406 |
| CleanData | 140 |
| KPIValue | 392 (28 of them HEALTH) |
| Run | 14 |

There are 2,842 relationships in total.

**Data-quality checks (`GET /data-quality`).** Every structural check returns 0:

- values with no clean data or no run
- clean data with no raw data
- raw data with no sensor
- layer violations
- inverted or overlapping validity intervals

The same endpoint also reports what cleaning had to do. Across 78,092 raw strokes:

| Cleaning step | Count |
|---|---|
| Duplicates removed | 154 |
| Spikes repaired | 753 (all 753 injected spikes were found) |
| Strokes dropped | 79 (more than 10% of samples missing) |
| Samples interpolated | 5,588 |
| Die temperatures imputed during the historian gap | 181 |

Four EPP values are marked `estimated`.

## 2. API

| Endpoint | What it answers |
|---|---|
| `GET /lines/{id}/assets?as_of=` | cells, machines, dies and sensors on a line on a given day |
| `GET /machines/{id}?as_of=` and `/machines/{id}/history` | one machine, and every cell it has belonged to |
| `GET /sensors/{id}/history` | where a sensor has been mounted |
| `GET /kpis`, `GET /kpis/{id}/lineage?as_of=` | the KPI definition tree, down to sensors, parameters and source systems |
| `GET /kpis/{id}/values?start=&end=` | daily values, with quality and the run that produced them |
| `GET /values/{id}/provenance` | one value traced layer 3 → 2 → 1 → sensor → source, with checksums |
| `GET /data-quality`, `GET /stats` | integrity checks and counts |
| `POST /assistant/ask` | plain English → Cypher; reads run, writes become change requests |
| `GET /change-requests`, `POST /change-requests/{id}/approve` and `/reject` | human approval |

Interactive docs are at `/docs` once the server is running.

**Latency.** Local Neo4j 5.26 on a laptop, 200 calls per endpoint after 10 warm-up calls:

| Endpoint | Median (ms) | p95 (ms) |
|---|---|---|
| line assets | 7.5 | 10.6 |
| machine | 4.5 | 5.7 |
| KPI lineage (line OEE, 3 levels) | 16.7 | 21.3 |
| KPI values | 5.8 | 7.3 |
| value provenance | 5.0 | 6.6 |
| data quality (10 checks) | 27.6 | 35.0 |
| assistant, offline rules | 3.7 | 5.7 |

## 3. Assistant and its safety rules

```
question ─► translator (Claude, or offline rules) ─► Cypher + parameters
         ─► guard: forbidden? ─► refuse
                   read?      ─► run in a READ transaction, row limit, timeout
                   write?     ─► dry-run in a transaction that is rolled back
                                 ─► impact over 25 changes? refuse
                                 ─► store ChangeRequest node (status PENDING)
person B ─► approve ─► re-run the write and set status APPLIED in ONE transaction
```

- **The guard is code, not a prompt.** It strips strings and comments, then blocks
  schema and admin commands, `LOAD CSV`, procedure calls, `DETACH DELETE`, multiple
  statements, and reads that have no `RETURN`.
- **Review rules.** Nobody can approve their own request. A request can only be reviewed
  once (a second review returns 409).
- **Tested with a deliberately hostile fake LLM.** The tests feed in a fake LLM that
  returns a `DROP` or mislabels a write as a read, and check the API still refuses.
- **Translator choice.** The Claude translator (`claude-opus-5-5`, structured output) is
  used when credentials are present. Otherwise the offline rule-based translator is used,
  so the demo runs without an API key.

**Translation accuracy, offline rules translator.** 38 test questions, scored by
*executing* both queries and comparing the answers:

| Question type | Correct |
|---|---|
| Read | 25 / 29 |
| Write | 2 / 4 |
| Out of scope (correctly refused) | 5 / 5 |
| **Total** | **32 / 38 (84%)** |

The six failures are paraphrases the regex rules don't cover, such as "relocate" instead
of "move", or "instruments fitted" instead of "sensors". The Claude translator has not been
scored yet (see Limitations). To score it, run
`python -m bench.nl2cypher_eval --translator llm`.

## 4. Anomaly detection

### Data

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

### Methods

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

### Results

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

All figures are in `docs/figures/`. The full report is in `docs/report/`.

## 5. Run it yourself

**Requirements:** Python 3.11; Neo4j 5 (Docker, or the Community zip with Java 21); about
2 GB of disk for the public datasets. A GPU is optional.

```bash
# 1. Neo4j
docker compose up -d          # or unzip Neo4j 5.26 and set NEO4J_PASSWORD

# 2. Python
python -m venv .venv && . .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install torch==2.11.0 --index-url https://download.pytorch.org/whl/cu128   # or /cpu
pip install -r requirements-ml.txt
cp .env.example .env

# 3. Synthetic forge data -> graph
python -m forge.generate      # writes data/forge (about 280 MB)
python -m ml.run_forging      # 5 seeds; add --ablation for the window sweep
python -m kg.seed             # loads the 3 layers and publishes the HEALTH KPI

# 4. API and UI
uvicorn kg.api:app --port 8000          # open http://localhost:8000
python -m pytest -q                     # 52 tests (they reset the database; re-run kg.seed after)

# 5. Outside validation and analysis
python -m ml.download                   # TEP and SKAB, about 1.4 GB, with checksums
python -m ml.run_tep --dataset rieth    # AE two-stage: about 80 s per seed on an RTX 4060
python -m ml.run_tep --dataset braatz
python -m ml.run_skab
python -m ml.eda                        # exploratory figures and results/eda.json
python -m ml.report_figures             # result figures and results/tables.json
python -m bench.nl2cypher_eval          # translator accuracy (add --translator llm for Claude)
python -m bench.api_latency             # needs the API running
```

To use Claude for the assistant, sign in once with `ant auth login`, or set
`ANTHROPIC_API_KEY`. Without either, the offline rule translator is used.

**Random seeds:**

- The simulator uses seed 7.
- Models use seeds 0 to N−1.
- Results JSON files are written to `results/`. Rerunning should reproduce the tables
  above to within the stated SD; GPU non-determinism can change the last digit.

## 6. Limitations

- **The factory is synthetic.** The forging physics are simple: a parametric force curve,
  and a temperature model with one time constant. The faults are ones I chose and labelled
  myself, so the forging results show that the pipeline works, not how well it would do on
  a real press.
- **The model was not tuned per dataset.** Hidden sizes, latent size and W were set once.
  The window ablation shows the forging result depends a lot on W.
- **Seeds and variance.** Seed-to-seed spread is large on forging (F1 0.41–0.69). TEP
  Rieth used 3 seeds and 50 of the 500 test runs per fault.
- **Faults 3, 9 and 15 in TEP** are essentially undetectable by every method here, which
  matches the literature. They are excluded from the headline mean and reported separately.
- **The LLM translator has not been scored**, because no API credentials were available
  when the benchmark ran. The rule translator is a deterministic fallback, not a language
  model.
- **The graph is small** (about 1,000 nodes). Latency figures say nothing about
  million-node graphs.
- **No authentication on the API.** The "reviewer" is a name typed in the UI. A real
  deployment would need sign-in and roles.

## Repository layout

```
forge/   simulator.py  cleaning.py  kpis.py  generate.py      synthetic data, layers 1-3
kg/      factory.py  seed.py  db.py  repository.py  api.py     graph model and REST API
         cypher_guard.py  assistant/ (rules, llm, service)      NL -> Cypher with approval
         static/                                               single-page UI
ml/      core.py  datasets.py  run_*.py  eda.py  report_figures.py  publish_to_graph.py
bench/   nl2cypher_eval.py  api_latency.py
tests/   52 tests (guard, rules, simulator, models, API end to end)
docs/    figures/  report/  WALKTHROUGH.md
```

## References

1. J. J. Downs and E. F. Vogel, "A plant-wide industrial process control problem,"
   *Comput. Chem. Eng.*, vol. 17, no. 3, pp. 245–255, 1993.
2. L. H. Chiang, E. L. Russell, and R. D. Braatz, *Fault Detection and Diagnosis in
   Industrial Systems*. London, U.K.: Springer, 2001.
3. C. A. Rieth, B. D. Amsel, R. Tran, and M. B. Cook, "Additional Tennessee Eastman process
   simulation data for anomaly detection evaluation," Harvard Dataverse, 2017,
   doi:10.7910/DVN/6C3JR1.
4. I. D. Katser and V. O. Kozitsin, "Skoltech Anomaly Benchmark (SKAB)," Kaggle, 2020,
   doi:10.34740/KAGGLE/DSV/1693952.
5. W. Ku, R. H. Storer, and C. Georgakis, "Disturbance detection and isolation by dynamic
   principal component analysis," *Chemom. Intell. Lab. Syst.*, vol. 30, no. 1,
   pp. 179–196, 1995.

## License

MIT © 2026 Devjyoti Das
