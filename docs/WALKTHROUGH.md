# Walkthrough: how each part works, in plain language

A plain-language tour of the code. Each section says
what the part does, why it is built that way, and where the code is.

---

## 1. The story in one minute

A fictional forge shop has two lines. Billets are heated in an induction heater, pressed in
a 16 MN forge press, trimmed, and moved by robots. Over two weeks, two things go wrong:

- **Die wear on press P-201.** From 7 December its die slowly wears, so each stroke needs a
  little more force, cycles get slower and more parts are scrapped. OEE falls from 0.91 to
  0.74.
- **A loose thermocouple on press P-101.** From 10 to 12 December the die-temperature sensor
  works loose and reads up to 30 °C too high. Nothing is wrong with the parts; only the
  data is wrong.

The project shows four things a data platform has to do with that story:

1. Describe the factory as it was on any day (the graph).
2. Let people and programs query it (the API).
3. Let people ask in plain English, with changes approved by a human (the assistant).
4. Spot the problems automatically, and feed the result back as a KPI with its own lineage
   (the anomaly model).

## 2. The simulator (`forge/simulator.py`)

**What a press stroke looks like.** The force on the ram rises as the die closes on the
billet, peaks and falls away. I model that curve with a few parameters:

- Peak force depends on billet temperature. Colder steel is stiffer, at about −38 kN per °C;
  the EDA recovers this slope from the data.
- Contact time depends on ram speed.

**Die temperature.** Each stroke heats the die and each pause cools it. This is a
first-order (one time constant) model, which is why the die-temperature plot shows
saw-tooth warm-ups after every stop.

**How faults change the curve:**

| Fault | What changes |
|---|---|
| Cold billet | higher peak |
| Misplaced billet | early contact and an asymmetric force bump |
| Lube failure | higher friction, so more force late in the stroke |
| Hydraulic dip | slower ram, so a stretched curve with a sagging middle |
| Die wear | slowly rising force |
| Thermocouple drift | only the die-temperature *reading* changes |

**Defects in the raw data.** These model data problems, not process problems:

- spikes (an electrical glitch)
- dropouts (lost samples)
- duplicated records (a gateway that resends)
- a historian gap: P-201's die temperature is missing for part of day 9

They exist so the cleaning layer has real work to do.

*Why synthetic?* Real forging data is proprietary. A simulator also gives exact ground
truth, which lets me measure detection delay to the stroke.

## 3. The three data layers (`forge/cleaning.py`, `forge/kpis.py`, `kg/factory.py`)

| Layer | Node | One per | What it holds |
|---|---|---|---|
| 1 Raw | `RawData` | sensor × day | file path, SHA-256, samples, missing count, list of injected defects |
| 2 Clean | `CleanData` | machine × day | what cleaning did: duplicates removed, spikes repaired, strokes dropped, samples interpolated, die temps imputed |
| 3 KPI | `KPIValue` | KPI × day | the number, and quality `ok` or `estimated` |

**Lineage links:** `KPIValue -DERIVED_FROM-> CleanData -CLEANED_FROM-> RawData
-RECORDED_BY-> Sensor`, and `RawData -INGESTED_VIA-> DataSource`.

**Cleaning rules** (deliberately simple, so I can explain every one):

1. **Duplicates.** Keep the first record for each stroke ID.
2. **Spikes.** A sample whose second difference is more than 8 robust SDs *and* more than
   2,000 kN, and is a local maximum, is replaced by interpolation. Both conditions are
   needed: without the absolute floor the rule flagged 3× too many points on the steep
   parts of the curve. With it, the rule finds exactly the 753 spikes that were injected.
3. **Dropouts.** If more than 10% of a curve is missing, drop the stroke. Otherwise
   interpolate inside the curve.
4. **Die temperature during the historian gap.** Interpolated across strokes, and the KPI
   values for that day are marked `estimated`.

**KPIs:**

- **OEE = availability × performance × quality.** Availability is run time over planned
  time. Performance is ideal cycle time × strokes over run time. Quality is good parts over
  total parts.
- **EPP** is energy per part.
- **FTC** (first-time compliance) and **EPB** (energy per billet) are for the heater.
- **Line OEE** is good parts leaving the line × the bottleneck's ideal cycle time (18 s), divided by planned time.

## 4. The graph model (`kg/factory.py`, `kg/seed.py`)

**Why a graph?** The questions are about relationships: what is on line 2, what feeds this
KPI, which sensor was on this die that day. Those are path queries. In SQL they would need
recursive joins; in Cypher they are a single pattern match.

**Validity dates on relationships, not nodes.** A machine doesn't change when it moves; its
membership of a cell does. So `PART_OF`, `INSTALLED_IN`, `MOUNTED_ON` and `COMPUTED_FROM`
carry `valid_from` and `valid_to`. History is never overwritten: moving R-102 *closes* one
relationship and *opens* another.

**Two worked examples:**

- R-102 moves cell on 3 December, so it is on line 1 before that date and on line 2 after.
- On 6 December P-101's die DIE-A17 is replaced by DIE-A18. The thermocouple is mounted on
  the *die*, so the HEALTH KPI's lineage changes sensor that day without anyone editing the
  KPI.

**Loading.** Nodes are loaded with `UNWIND … MERGE`, and relationships in batches grouped
by type. Unique-ID constraints are created first. `MERGE` makes reseeding repeatable.

## 5. The API (`kg/api.py`, `kg/repository.py`)

- FastAPI, with one repository class that holds all the Cypher.
- Every read uses a READ-mode transaction with a timeout, so a bad query cannot write and
  cannot hang the server.
- `/values/{id}/provenance` is the key endpoint for lineage: it walks layer 3 → 2 → 1 →
  sensor → source system and returns the checksums.
- `/data-quality` runs 10 integrity checks. The test suite asserts they are all zero.

## 6. The assistant (`kg/assistant/`, `kg/cypher_guard.py`)

How a question is handled:

1. **Translate.** If credentials exist, Claude gets the schema, the rules and three
   examples, and must return a structured object: Cypher, parameters, intent and
   explanation. Otherwise a set of regex rules does the same for the common questions.
2. **Guard.** Independent of the translator. It decides read, write or forbidden from the
   Cypher text itself, so it never trusts the LLM's own "intent" label.
3. **Read:** run it.
4. **Write:** run it inside a transaction that is rolled back (a dry run) to count what it
   *would* change. More than 25 changes is refused. Otherwise it is stored as a
   `ChangeRequest` node with status PENDING.
5. **Approve.** A *different* person approves. The write is re-run and the status set to
   APPLIED in **one** transaction, so either both happen or neither does. A second approval
   gets HTTP 409.

*Why store change requests in the graph?* The audit trail lives next to the data it
changed, and it is queryable like everything else.

## 7. The anomaly model (`ml/core.py`, `ml/run_forging.py`)

**Stage 1** is an autoencoder on one stroke. Its input is the 120 force samples plus the
scalar sensors (243 inputs). It squeezes them into 16 numbers (the latent code *z*) and
rebuilds them; what it can't rebuild is the residual *r*. A cold billet gives a strange
curve, so the residual is large and the stroke is flagged.

**Stage 2** is a 1-D convolutional autoencoder over the last 32 strokes' *z* and *r*. Die
wear adds only about 0.07% force per hundred strokes, invisible in one stroke. Over 32 strokes,
though, the latent codes drift in one direction, which stage 2 has never seen in training,
so its error grows.

**Three statistics per model:**

- **SPE** (squared prediction error): how badly the input was rebuilt.
- **T²**: how far the latent code is from normal, in Mahalanobis distance.
- **S2**: the stage-2 reconstruction error.

Each statistic is divided by its 99th percentile on clean validation data. The score is the
largest of these, and the alarm threshold is the 99th percentile of the score. Every
method, PCA included, gets exactly the same calibration, so the comparison is fair.

**The baselines:**

- **PCA** is the textbook method, with the same SPE and T² logic but linear.
- **DPCA** adds two lagged copies of each variable, so it sees a little bit of time.

## 8. What the results mean, and what they don't

- **On the forging data**, only the two-stage model catches the slow faults (F1 0.54 vs
  0.08). That is *by design*: the simulator contains slow faults, and stage 2 is the only
  part with a long memory. It shows the pipeline works, not that it would work on a real
  press.
- **On TEP Rieth**, real outside data with plenty of training runs, the two-stage model
  clearly beats DPCA (0.92 vs 0.77 detection at 1% FAR). The faults it wins on (5, 10, 16,
  19, 20) are the slow or subtle ones, which is the same pattern as in forging. This is the
  strongest evidence in the project.
- **On TEP Braatz**, with only 500 training samples, DPCA wins. A deep model needs data. I
  report it because it is the honest boundary of the claim.
- **On SKAB**, real sensors with only ~400 normal rows per experiment, the methods are close
  and none is clearly best (see the report). Short, noisy experiments favour simple models.

## 9. Design questions

**Why Neo4j and not a relational database?**
The core questions are variable-length paths (KPI → KPI → sensor → source) and "as of" a
date. Cypher expresses both in one pattern. A relational design would work, but with
recursive CTEs and much more code.

**How do you stop the LLM doing damage?**
Three layers: a deterministic guard on the Cypher text, read-only transactions for reads,
and dry-run plus human approval for writes. The LLM's own classification is never trusted.
The tests use a fake LLM that tries to `DROP` or to disguise a write as a read.

**What if the dry run and the real write differ?**
The approval re-runs the same Cypher and parameters in one transaction, together with the
status change. If the data changed in between, the counts can differ; the stored dry-run
impact is there for the reviewer to compare. The validity dates are checked again, so a
change that has become impossible fails and nothing is written. A stricter version would re-check the impact
and refuse if it changed.

**Why a two-stage model rather than one big sequence model?**
Stage 1 learns what a normal *stroke* looks like from plenty of data, and compresses it.
Stage 2 then only has to learn normal *sequences* of 16+ numbers, which is much easier than
sequences of 243. It also gives two kinds of explanation: a strange stroke or a strange
trend.

**How did you choose the window length W?**
W = 32 was fixed before looking at test data. The ablation later showed 128 or 256 finds
more die wear but raises false alarms to 2–3%. I report that as sensitivity and did not
re-pick W, because that would be tuning on test data.

**Is 1% FAR realistic?**
On a press making 2,800 strokes a day, 1% is 28 false alarms a day, which is too many to
act on stroke by stroke. That is why the model's output is published as a *daily* HEALTH
KPI (the share of strokes flagged): on normal days it sits around 1–3%, and it jumps to
24–86% when something is really wrong.

**What would you do with real data?**

1. Replace the simulator with historian extracts.
2. Keep the three layers and checksums exactly as they are.
3. Retrain on known-good weeks, and validate thresholds on a held-out good week.
4. Ask the process engineers to label past incidents, so detection delay can be measured
   for real.

**What are the weak points?**

- The data is synthetic.
- The LLM translator is not yet scored.
- The API has no authentication.
- The SKAB result is not a win.
- The seed variance on forging is large.

All of this is listed in the README.
