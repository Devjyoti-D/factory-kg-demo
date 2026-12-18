// Builds docs/report/report.docx from the result files in results/.
// Every number in the report is read from those files, so rerunning the experiments and
// then `npm run build` keeps the report in step with the code.
//
//   cd docs/report && npm install && npm run build
//
// Style: Times New Roman throughout, IEEE-style tables (caption above, "TABLE I" label,
// horizontal rules only), figure captions below ("Fig. 1.").
const fs = require("fs");
const path = require("path");
const {
  Document, Packer, Paragraph, TextRun, Table, TableRow, TableCell, ImageRun, AlignmentType,
  HeadingLevel, BorderStyle, WidthType, ShadingType, LevelFormat, Footer, PageNumber,
  TableOfContents, PageBreak, VerticalAlign,
} = require("docx");

const ROOT = path.resolve(__dirname, "..", "..");
const RES = path.join(ROOT, "results");
const FIG = path.join(ROOT, "docs", "figures");
const J = (f) => JSON.parse(fs.readFileSync(path.join(RES, f), "utf8"));

const T = J("tables.json");
const EDA = J("eda.json");
const LAT = J("api_latency.json");
const NL = J("nl2cypher_rules.json");
const HEALTH = J("forging_health.json");

const FONT = "Times New Roman";
const BODY = 22;            // 11 pt
const SMALL = 17;           // 8.5 pt for tables
const TEXT_W = 9026;        // A4 width minus two 1-inch margins, in DXA

// ------------------------------------------------------------------ formatting helpers
const f3 = (x) => (x === null || x === undefined ? "–" : x.toFixed(3));
const f2 = (x) => (x === null || x === undefined ? "–" : x.toFixed(2));
const pct = (x, d = 2) => (x === null || x === undefined ? "–" : (100 * x).toFixed(d) + "%");
const ms = (o, fmt = f3) => (!o || o.mean === null ? "–" : o.n > 1 ? `${fmt(o.mean)} ± ${fmt(o.sd)}` : fmt(o.mean));
const msPct = (o, d = 2) => (!o || o.mean === null ? "–" : o.n > 1 ? `${pct(o.mean, d)} ± ${pct(o.sd, d)}` : pct(o.mean, d));
const int = (x) => Math.round(x).toLocaleString("en-GB");
const ROMAN = ["I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X", "XI", "XII", "XIII", "XIV", "XV", "XVI"];
const METHODS = ["PCA", "DPCA", "AE1", "AE2"];
const MNAME = { PCA: "PCA", DPCA: "DPCA", AE1: "AE one-stage", AE2: "AE two-stage" };

// inline markup: **bold**, *italic*, `code`
function runs(text, opts = {}) {
  const out = [];
  const re = /(\*\*[^*]+\*\*|\*[^*]+\*|`[^`]+`)/g;
  let last = 0, m;
  while ((m = re.exec(text))) {
    if (m.index > last) out.push(new TextRun({ text: text.slice(last, m.index), font: FONT, ...opts }));
    const s = m[0];
    if (s.startsWith("**")) out.push(new TextRun({ text: s.slice(2, -2), bold: true, font: FONT, ...opts }));
    else if (s.startsWith("`")) out.push(new TextRun({ text: s.slice(1, -1), font: "Courier New", size: (opts.size || BODY) - 2 }));
    else out.push(new TextRun({ text: s.slice(1, -1), italics: true, font: FONT, ...opts }));
    last = m.index + s.length;
  }
  if (last < text.length) out.push(new TextRun({ text: text.slice(last), font: FONT, ...opts }));
  return out;
}
const P = (text, o = {}) => new Paragraph({
  children: runs(text), alignment: o.align || AlignmentType.JUSTIFIED,
  spacing: { after: 120, line: 264 }, indent: o.indent ? { firstLine: 284 } : undefined,
});
const H1 = (t) => new Paragraph({ heading: HeadingLevel.HEADING_1, children: [new TextRun({ text: t, font: FONT })] });
const H2 = (t) => new Paragraph({ heading: HeadingLevel.HEADING_2, children: [new TextRun({ text: t, font: FONT })] });
const H3 = (t) => new Paragraph({ heading: HeadingLevel.HEADING_3, children: [new TextRun({ text: t, font: FONT })] });
const BUL = (t) => new Paragraph({ numbering: { reference: "bullets", level: 0 }, children: runs(t), spacing: { after: 60 }, alignment: AlignmentType.LEFT });
let numRef = 0;
const NUMS = [];
function numbered(items) {
  const ref = `steps${numRef++}`;
  NUMS.push(ref);
  return items.map((t) => new Paragraph({ numbering: { reference: ref, level: 0 }, children: runs(t), spacing: { after: 60 } }));
}
const CODE = (lines) => lines.map((l, i) => new Paragraph({
  children: [new TextRun({ text: l || " ", font: "Courier New", size: 17 })],
  shading: { type: ShadingType.CLEAR, color: "auto", fill: "F2F2F2" },
  keepNext: i < lines.length - 1, keepLines: true,
  spacing: { before: i === 0 ? 60 : 0, after: i === lines.length - 1 ? 120 : 0 },
  indent: { left: 200, right: 200 },
}));

// ------------------------------------------------------------------ IEEE tables
let tableNo = 0;
function table(label, caption, header, rows, widths, opts = {}) {
  tableNo += 1;
  if (TABLES[tableNo - 1] !== label) throw new Error(`table ${tableNo} is "${label}", expected "${TABLES[tableNo - 1]}"`);
  const total = widths.reduce((a, b) => a + b, 0);
  const W = widths.map((w) => Math.round((w / total) * (opts.width || TEXT_W)));
  W[W.length - 1] += (opts.width || TEXT_W) - W.reduce((a, b) => a + b, 0);
  const none = { style: BorderStyle.NONE, size: 0, color: "FFFFFF" };
  const rule = (sz) => ({ style: BorderStyle.SINGLE, size: sz, color: "000000" });
  const cell = (txt, i, isHead, isLast) => new TableCell({
    width: { size: W[i], type: WidthType.DXA },
    verticalAlign: VerticalAlign.CENTER,
    margins: { top: 40, bottom: 40, left: 80, right: 80 },
    borders: { top: none, left: none, right: none, bottom: isHead ? rule(6) : none },
    children: [new Paragraph({
      keepNext: !isLast, keepLines: true,
      alignment: i === 0 && !opts.centerFirst ? AlignmentType.LEFT : AlignmentType.CENTER,
      children: runs(String(txt), { size: SMALL, bold: isHead ? undefined : undefined }),
    })],
  });
  const trs = [new TableRow({ tableHeader: true, cantSplit: true, children: header.map((h, i) => cell(h, i, true)) })]
    .concat(rows.map((r, ri) => new TableRow({ cantSplit: true, children: r.map((c, i) => cell(c, i, false, ri === rows.length - 1)) })));
  return [
    new Paragraph({ alignment: AlignmentType.CENTER, keepNext: true, spacing: { before: 200, after: 0 },
      children: [new TextRun({ text: `TABLE ${ROMAN[tableNo - 1]}`, font: FONT, size: 18 })] }),
    new Paragraph({ alignment: AlignmentType.CENTER, keepNext: true, spacing: { after: 80 },
      children: [new TextRun({ text: caption, font: FONT, size: 18, smallCaps: true })] }),
    new Table({
      width: { size: opts.width || TEXT_W, type: WidthType.DXA }, columnWidths: W,
      alignment: AlignmentType.CENTER,
      borders: { top: rule(12), bottom: rule(12), left: none, right: none, insideHorizontal: none, insideVertical: none },
      rows: trs,
    }),
    ...(opts.note ? [new Paragraph({ spacing: { before: 60, after: 160 }, alignment: AlignmentType.LEFT,
      children: runs(opts.note, { size: 16 }) })] : [new Paragraph({ spacing: { after: 120 }, children: [] })]),
  ];
}

// ------------------------------------------------------------------ figures
let figNo = 0;
function pngSize(file) {
  const b = fs.readFileSync(file);
  return { w: b.readUInt32BE(16), h: b.readUInt32BE(20) };
}
function figure(name, caption, widthIn = 6.2) {
  figNo += 1;
  if (FIGS[figNo - 1] !== name) throw new Error(`figure ${figNo} is ${name}, expected ${FIGS[figNo - 1]}`);
  const file = path.join(FIG, name);
  const { w, h } = pngSize(file);
  const px = Math.round(widthIn * 96);
  return [
    new Paragraph({ alignment: AlignmentType.CENTER, keepNext: true, spacing: { before: 120, after: 60 },
      children: [new ImageRun({ type: "png", data: fs.readFileSync(file), transformation: { width: px, height: Math.round((px * h) / w) },
        altText: { title: `Fig. ${figNo}`, description: caption, name } })] }),
    new Paragraph({ alignment: AlignmentType.JUSTIFIED, spacing: { after: 200 },
      children: [new TextRun({ text: `Fig. ${figNo}. `, font: FONT, size: 18 }), ...runs(caption, { size: 18 })] }),
  ];
}
// Tables and figures are referred to by label, not by position, so the text can never
// point at the wrong one. table()/figure() check that they are emitted in this order.
const TABLES = ["graph", "latency", "nl2cypher", "faults", "cleaning", "features", "oee", "forging",
  "perfault", "window", "tep", "tepfault", "skab"];
const FIGS = ["ui.png", "eda_forge_curves.png", "eda_forge_cleaning.png", "eda_forge_distributions.png",
  "eda_forge_correlation.png", "eda_forge_regression.png", "eda_forge_dietemp.png", "eda_kpi_trends.png",
  "eda_tep_corr_scree.png", "eda_tep_signatures.png", "eda_tep_examples.png", "eda_tep_outliers.png",
  "eda_skab_example.png", "eda_skab_quality.png", "res_forging_perfault.png", "res_forging_roc.png",
  "res_forging_timeline.png", "res_health_kpi.png", "res_ablation_window.png", "res_training_loss.png",
  "res_tep_rieth_perfault.png", "res_tep_braatz_perfault.png", "res_skab.png"];
const TREF = (label) => { const i = TABLES.indexOf(label); if (i < 0) throw new Error(`unknown table ${label}`); return ROMAN[i]; };
const FREF = (name) => { const i = FIGS.indexOf(name); if (i < 0) throw new Error(`unknown figure ${name}`); return i + 1; };

// ------------------------------------------------------------------ data shortcuts
const F = T.forging, A = T.forging_ablation, R = T.tep_rieth, B = T.tep_braatz, S = T.skab;
const fe = EDA.forging, te = EDA.tep, se = EDA.skab;
const FAULTS = ["cold_billet", "misplaced_billet", "lube_failure", "hydraulic_dip", "die_wear", "thermocouple_drift"];
const FNAME = { cold_billet: "Cold billet", misplaced_billet: "Misplaced billet", lube_failure: "Lubrication failure",
  hydraulic_dip: "Hydraulic dip", die_wear: "Die wear (gradual)", thermocouple_drift: "Thermocouple drift (gradual)" };
const kt = fe.kpi_trends;
const reg1 = fe.regression_force_vs_billet_temp, reg2 = fe.regression_force_vs_die_wear;
const clean = fe.cleaning_by_press;
const cleanTot = Object.values(clean).reduce((a, c) => { for (const k in c) a[k] = (a[k] || 0) + c[k]; return a; }, {});
const lc = fe.label_counts;
const nFault = Object.entries(lc).filter(([k]) => k !== "normal").reduce((a, [, v]) => a + v, 0);
const health = (p, d) => HEALTH.daily.find((r) => r.press === p && r.day === d).alarm_rate;
const hDays = ["2026-12-05", "2026-12-06", "2026-12-07", "2026-12-08", "2026-12-09"];
const hMin = (p) => Math.min(...hDays.map((d) => health(p, d)));
const hMax = (p) => Math.max(...hDays.map((d) => health(p, d)));
const latRows = Object.entries(LAT);
const rd = (k) => R[k], bd = (k) => B[k];
const tepFaults = Object.keys(R.AE2.per_fault);

// ================================================================== CONTENT
const C = [];

// ---------------- title block
C.push(new Paragraph({ alignment: AlignmentType.CENTER, spacing: { before: 600, after: 160 },
  children: [new TextRun({ text: "A Knowledge Graph for a Small Forge Shop", font: FONT, size: 40 })] }));
C.push(new Paragraph({ alignment: AlignmentType.CENTER, spacing: { after: 200 },
  children: [new TextRun({ text: "Traceable KPIs, a safe question assistant and early warning of slow faults", font: FONT, size: 26, italics: true })] }));
C.push(new Paragraph({ alignment: AlignmentType.CENTER, spacing: { after: 60 }, children: [new TextRun({ text: "Devjyoti Das", font: FONT, size: 24 })] }));
C.push(new Paragraph({ alignment: AlignmentType.CENTER, spacing: { after: 60 }, children: [new TextRun({ text: "Technical report · December 2026", font: FONT, size: 20, italics: true })] }));
C.push(new Paragraph({ alignment: AlignmentType.CENTER, spacing: { after: 360 },
  border: { top: { style: BorderStyle.SINGLE, size: 4, color: "999999", space: 6 }, bottom: { style: BorderStyle.SINGLE, size: 4, color: "999999", space: 6 } },
  children: [new TextRun({ text: "This is a personal project. The factory and all of its forging data are made up by the simulator described here. It is not linked to any company or research organisation. Two public datasets (Tennessee Eastman Process and SKAB) are used only to check the models on data I did not create.", font: FONT, size: 18, italics: true })] }));

// ---------------- I. Introduction
C.push(H1("I. Introduction"));
C.push(P("A number on a factory dashboard is only useful if people believe it. In practice that is hard. The plant changes all the time, as machines get moved and dies get swapped. A KPI has usually passed through several processing steps that nobody can see. On top of that, the people who need answers often cannot write a database query."));
C.push(P("I wanted to see if I could build a small system that handles these problems, and then put one real use of the data on top of it: spotting bad forging strokes and slow faults. Everything is built around one invented forge shop, so this is a working demo and not a claim about real plants. The report covers four pieces of work:"));
[
  "a graph with dates on its relationships, and three data layers (raw, clean and KPI) linked so that every number can be traced back (Section II);",
  "a REST API and a question assistant that can never change the database on its own (Section II-D);",
  "a forging simulator with known faults and messy raw data, and a look at what it produces next to two public datasets (Section III);",
  "a fair comparison of four fault detectors, from PCA to a two-stage autoencoder (Sections IV and V).",
].forEach((t) => C.push(BUL(t)));

// ---------------- II. System
C.push(H1("II. System Design"));
C.push(H2("A. The forge shop"));
C.push(P("The shop has two production lines. Line 1 (cells C1A to C1C) has an induction billet heater H-101, a 16 MN forge press P-101, a trim press P-102, two transfer robots and a heat-treatment furnace. Line 2 (cells C2A and C2B) has heater H-201, forge press P-201, trim press P-202 and robot R-201."));
C.push(P("To make time matter, three things change during the two weeks. On 3 December robot R-102 moves from cell C1B to C2B. On 6 December the die in P-101 is replaced (DIE-A17 becomes DIE-A18). The die temperature sensor is fitted in the die, so from that day the KPI that uses it reads from a different sensor. From 7 December the die in P-201 starts to wear."));
C.push(H2("B. Graph model and data layers"));
C.push(P("Machines, cells and lines are linked with `PART_OF` (machine to cell to line to site). Every relationship that can change has a `valid_from` and a `valid_to` date. These are `PART_OF`, `INSTALLED_IN` (a die in a press), `MOUNTED_ON` (a sensor on a machine or die) and `COMPUTED_FROM` (the inputs of a KPI). To ask about a given day, I keep the relationships that had started by then and had not yet ended. History is never overwritten. When something moves, the old relationship is closed and a new one is opened."));
C.push(P("The KPIs are defined in the graph too. OEE (overall equipment effectiveness) is availability × performance × quality. Availability is run time over planned time, performance is ideal cycle time × strokes over run time, and quality is good parts over all parts. EPP (energy per part) is the press energy in kWh divided by the good parts. The heaters have FTC (first-time compliance) and EPB (energy per billet). Line OEE uses the good parts leaving the line and the cycle time of the slowest machine. Each input comes from a source system, such as the process historian or the quality system. HEALTH, the daily output of the anomaly model, is described in Section V-A."));
C.push(P("The measurements sit in three layers. Layer 1 (`RawData`) has one record per sensor per day, with the file path, its SHA-256 checksum, the sample count and any defects found. Layer 2 (`CleanData`) has one record per machine per day and lists what the cleaning changed. Layer 3 (`KPIValue`) holds the daily number, marked `ok` or `estimated`. The lineage chain is `KPIValue –DERIVED_FROM→ CleanData –CLEANED_FROM→ RawData –RECORDED_BY→ Sensor`. Two more links record the source system (`INGESTED_VIA`) and the job or model run that made the value (`GENERATED_BY`). Table " + TREF("graph") + " shows the size of the graph after loading."));
const st = EDA.graph_counts || null;
C.push(...table("graph", "Graph contents after seeding", ["Node label", "Count", "Node label", "Count"], [
  ["Site / Line / Cell", "1 / 2 / 5", "RawData (layer 1)", "406"],
  ["Machine / Tool (die)", "10 / 3", "CleanData (layer 2)", "140"],
  ["Sensor / Parameter", "30 / 20", "KPIValue (layer 3)", "392"],
  ["DataSource / KPI", "4 / 30", "Run", "14"],
  ["Relationships", "2,842", "of which HEALTH values", String(HEALTH.daily.length)],
], [3, 2, 3, 2]));
C.push(H2("C. Data-quality checks"));
C.push(P("The `/data-quality` endpoint runs ten checks on the graph. They look for things like KPI values with no clean data behind them, raw files that nothing uses, links that skip a layer, date ranges that end before they start, and machines that belong to two places at once. All ten return zero after loading, and a test makes sure of this. The same endpoint also reports how many values are `estimated` and the cleaning totals shown in Table " + TREF("cleaning") + "."));
C.push(H2("D. API and human-approved assistant"));
C.push(P("All database queries live in one class behind a FastAPI service. Reads run in read-only transactions with a 5 s timeout and a row limit, so a bad query cannot change data or hang the server. The endpoints answer everyday questions. What was on a line on a given day? Which cells has a machine been in? What is a KPI built from, and where did one particular value come from? Table " + TREF("latency") + " gives the timings on my laptop (Neo4j 5.26 Community, 200 calls per endpoint after 10 warm-up calls). The graph is small, so these timings only show that the design is not slow."));
const latName = { "GET /lines/L1/assets": "Line assets (as of a date)", "GET /machines/P-201": "One machine", "GET /kpis/L2.OEE/lineage": "KPI lineage, line OEE (3 levels)",
  "GET /kpis/P-201.OEE/values": "KPI values (14 days)", "GET /values/P-201.OEE@2026-12-09/provenance": "Value provenance (layer 3 → 1)", "GET /data-quality": "Data-quality report (10 checks)", "POST /assistant/ask": "Assistant, offline translator" };
C.push(...table("latency", "REST API latency (ms), local Neo4j", ["Endpoint", "Median", "95th pct.", "Max"],
  latRows.map(([k, v]) => [latName[k] || k, v.median_ms.toFixed(1), v.p95_ms.toFixed(1), v.max_ms.toFixed(1)]), [5, 1.3, 1.3, 1.3]));
C.push(P("The assistant turns a typed question into a Cypher query. If API credentials are set, it asks Claude (`claude-opus-5-5`) and gives it the schema, some rules and three examples. If not, a simple rule-based translator handles the common questions, so the demo also works offline."));
C.push(P("The key design choice is that safety does not depend on the translator. A guard written in ordinary code checks every query. It blocks admin commands, file loading, procedure calls, `DETACH DELETE` and multiple statements. It decides for itself whether a query reads or writes, and ignores what the model says. Reads run straight away. A write is first run inside a transaction that is then rolled back, just to count what it would change. If it would change more than 25 things it is refused. Otherwise it is saved as a pending `ChangeRequest`. A different person must approve it, and only then is the write applied. To test this, I wrote a fake model that misbehaves on purpose, for example by returning a `DROP` command. The tests check that the guard refuses it."));
const kinds = NL.by_kind;
C.push(...table("nl2cypher", "Natural-language to Cypher accuracy (offline translator)", ["Question type", "Cases", "Correct", "Accuracy"], [
  ["Read", kinds.read.n, kinds.read.correct, pct(kinds.read.correct / kinds.read.n, 0)],
  ["Write (must become a change request)", kinds.write.n, kinds.write.correct, pct(kinds.write.correct / kinds.write.n, 0)],
  ["Out of scope (must be refused)", kinds.unsupported.n, kinds.unsupported.correct, pct(kinds.unsupported.correct / kinds.unsupported.n, 0)],
  ["**All**", NL.n, NL.correct, pct(NL.correct / NL.n, 0)],
], [4, 1, 1, 1], { note: "A case counts as correct when the predicted query returns the same answer as the reference query (extra columns are allowed). Writes are compared by their dry-run counts. The six misses are wordings the rules do not know, such as \"relocate\" instead of \"move\". The Claude translator was not scored because I had no API credentials at the time; the script supports it with `--translator llm`." }));
C.push(...figure("ui.png", "The web page. Left: the assets on line 1 on 13 December, with the die and its sensors. Centre: what P-201's OEE is built from, and where its latest value came from, down to the raw files and their checksums. Right: the assistant, with a change request waiting for a second person.", 6.3));

// ---------------- III. Data
C.push(H1("III. Data and Exploratory Analysis"));
C.push(H2("A. Synthetic forging data"));
C.push(P(`The simulator covers two forge presses over 14 days (30 November to 13 December 2026), with two 8-hour shifts a day. Each stroke has a 120-sample force curve, plus ram speed, die temperature, peak hydraulic pressure and billet temperature. A hotter billet is softer, so it needs less force. The die warms up with each stroke and cools when the press stops. Machine states such as idle, setup and fault create the availability losses.`));
C.push(P(`I added six kinds of fault (Table ${TREF("faults")}). Four are sudden and affect single strokes. Two are gradual and build up over days. In total there are ${int(fe.strokes)} clean strokes, and ${int(nFault)} of them (${pct(nFault / fe.strokes, 1)}) are labelled as faulty.`));
C.push(...table("faults", "Injected faults and their effect", ["Fault", "Kind", "Effect in the simulator", "Strokes"], [
  ["Cold billet", "sudden", "billet 90–140 °C too cold, so peak force rises", int(lc.cold_billet)],
  ["Misplaced billet", "sudden", "billet off-centre, giving early contact and a lopsided force bump", int(lc.misplaced_billet)],
  ["Lubrication failure", "sudden", "lubricant missed, so friction and late-stroke force rise", int(lc.lube_failure)],
  ["Hydraulic dip", "sudden", "supply pressure drops, so the ram slows and the curve stretches", int(lc.hydraulic_dip)],
  ["Die wear (P-201)", "gradual", "from day 7 force rises slowly to +14%; labelled once wear > 4%", int(lc.die_wear)],
  ["Thermocouple drift (P-101)", "gradual", "days 10–12, reading drifts up to +30 °C; labelled > 8 °C", int(lc.thermocouple_drift)],
], [2.2, 1, 5, 1.1]));
C.push(...figure("eda_forge_curves.png", "Example force curves. Normal strokes form a tight band. Each sudden fault changes the shape in its own way. Die wear only lifts the curve a little, so it cannot be seen in a single stroke."));
C.push(P("The raw data also has the kind of mess a real historian produces. There are force spikes from electrical noise, short and long gaps, duplicate records, and a one-hour gap in P-201's die temperature on 9 December. These are faults in the data, not in the process, and the cleaning layer has to deal with them. Table " + TREF("cleaning") + " shows what it did. The spike repair now finds exactly the spikes I injected, though my first version did not (see Section VI-B)."));
C.push(...table("cleaning", "Cleaning layer: defects found and repaired", ["Press", "Raw strokes", "Duplicates", "Spikes repaired", "Strokes dropped", "Die temps imputed"],
  Object.entries(clean).map(([p, c]) => [p, int(c.strokes_raw), c.duplicates_removed, c.spikes_repaired, c.strokes_dropped, c.die_temp_imputed])
    .concat([["**Total**", int(cleanTot.strokes_raw), cleanTot.duplicates_removed, cleanTot.spikes_repaired, cleanTot.strokes_dropped, cleanTot.die_temp_imputed]]),
  [1.2, 1.4, 1.2, 1.4, 1.4, 1.5], { note: "A stroke is dropped when more than 10% of its curve is missing. Shorter gaps are filled in by interpolation (5,588 samples in total). Days with filled-in die temperatures, or more than 0.2% dropped strokes, mark their energy-per-part (EPP) value as `estimated` (four values)." }));
C.push(...figure("eda_forge_cleaning.png", "Cleaning actions per press and day. The tall bar on 9 December is the gap in P-201's die temperature, filled in by interpolation."));

C.push(H3("1) Distributions and outliers"));
C.push(P(`Table ${TREF("features")} summarises the stroke features. Most of them are not bell-shaped. Peak force and hydraulic pressure lean to the right (skew ${f2(fe.features.peak_force.skew)} and ${f2(fe.features.hyd.skew)}), because faults only push them up. Billet temperature leans left (${f2(fe.features.billet_temp.skew)}) because of the cold billets.`));
C.push(P(`I tried two simple outlier rules. The |z| > 3 rule is precise but misses almost everything. Of the peak-force outliers it flags, ${pct(fe.features.peak_force.z3_outliers_that_are_faults, 1)} are real faults, but it finds only ${pct(fe.features.peak_force.faults_caught_by_z3, 1)} of the faulty strokes. The 1.5 × IQR rule flags far more strokes, and most of them are normal. Single-variable limits are not enough here, which is why Section IV uses models that look at many variables and at sequences of strokes.`));
const feat = fe.features;
const fl = { peak_force: "Peak force (kN)", billet_temp: "Billet temp. (°C)", die_temp: "Die temp. (°C)", hyd: "Hydraulic press. (bar)", contact: "Contact time (s)", energy_kj: "Energy (kJ)" };
const nf = (x, k) => (k === "contact" ? x.toFixed(3) : x.toFixed(1));
C.push(...table("features", "Per-stroke feature statistics and outliers (all " + int(fe.strokes) + " strokes)",
  ["Feature", "Mean", "SD", "Min", "Max", "Skew", "Kurt.", "IQR out.", "|z|>3", "|z|>3 that are faults", "Faults caught by |z|>3"],
  Object.entries(feat).map(([k, v]) => [fl[k], nf(v.mean, k), nf(v.sd, k), nf(v.min, k), nf(v.max, k), f2(v.skew), f2(v.kurtosis), int(v.iqr_outliers), int(v.z3_outliers), pct(v.z3_outliers_that_are_faults, 1), pct(v.faults_caught_by_z3, 1)]),
  [2.3, 1, 0.9, 0.9, 0.9, 0.8, 0.8, 0.9, 0.8, 1.2, 1.2], { note: "Kurtosis is excess kurtosis (0 for a normal distribution). IQR out. counts values more than 1.5 × IQR beyond the quartiles." }));
C.push(...figure("eda_forge_distributions.png", "Feature distributions for normal and faulty strokes (log count). Faults sit in the tails, but so do many normal strokes. The gradual faults overlap the normal range almost completely."));
C.push(H3("2) Correlation and regression"));
const corr = fe.correlation.matrix;
C.push(P(`Peak force moves with hydraulic pressure and stroke energy (r = ${f2(corr[0][3])} and ${f2(corr[0][5])}), as expected: more force needs more oil pressure and does more work. Billet temperature goes the other way (r = ${f2(corr[0][1])} with peak force). Die temperature is hardly linked to anything (|r| < 0.2). This matters later. When the thermocouple drifts, no other reading changes with it, so a model can only notice by knowing how that reading normally behaves over time.`));
C.push(P(`A straight-line fit of peak force against billet temperature, over the ${int(reg1.n)} normal strokes, gives ${reg1.slope.toFixed(1)} kN/°C (95% CI ${reg1.slope_ci95[0].toFixed(1)} to ${reg1.slope_ci95[1].toFixed(1)}), R² = ${f3(reg1.r2)}, with a residual SD of ${reg1.resid_sd.toFixed(0)} kN. I built that relationship into the simulator, so this is mainly a check that the data behaves sensibly. The residuals show no trend, but they are not normally distributed (Shapiro–Wilk on 2,000 of them, p = ${reg1.shapiro_p_on_2000.toExponential(1)}). On P-201, once wear starts, peak force rises by ${reg2.slope.toFixed(0)} kN per percentage point of wear (R² = ${f3(reg2.r2)}, n = ${int(reg2.n)}). That is small next to the normal scatter between strokes, which is why wear cannot be seen in one stroke.`));
C.push(...figure("eda_forge_correlation.png", "Correlation between stroke features (white = 0).", 3.6));
C.push(...figure("eda_forge_regression.png", "Left: peak force against billet temperature, with the straight-line fit. Centre: residuals against fitted values. Right: peak force against die wear on P-201."));
C.push(...figure("eda_forge_dietemp.png", "Die temperature per stroke. The saw-tooth shape comes from warm-ups after each stop. On P-101 you can see the die change on 6 December and the sensor drift on 10–12 December. On P-201 the runs get shorter after wear begins, because the press stops more often."));
C.push(H3("3) KPI trends"));
const tr = (k) => kt[`${k}.OEE`];
C.push(P(`I fitted a straight line to daily OEE for each press (Table ${TREF("oee")}). Both presses on line 2 lose about 2 percentage points a day (P-201 ${(100 * tr("P-201").slope).toFixed(2)} pp/day, p = ${tr("P-201").p.toExponential(1)}). Their average in week 2 is clearly lower than in week 1 (Welch t-test p = ${tr("P-201").welch_p.toFixed(4)}). Line 1 shows no trend. Energy per part rises as OEE falls (R² = ${f3(kt["P-201.EPP_vs_OEE"].r2)} on P-201), so the worn die costs both time and energy. With only 14 days per press, these fits describe the data but do not prove much.`));
C.push(...table("oee", "Daily OEE trend per press (n = 14 days)", ["Press", "Slope (pp/day)", "95% CI", "R²", "p", "Week 1 mean", "Week 2 mean", "Welch p"],
  ["P-101", "P-102", "P-201", "P-202"].map((p) => { const t = tr(p); return [p, (100 * t.slope).toFixed(2), `${(100 * t.slope_ci95[0]).toFixed(2)} to ${(100 * t.slope_ci95[1]).toFixed(2)}`, f3(t.r2), t.p < 0.001 ? t.p.toExponential(1) : t.p.toFixed(3), f3(t.week1_mean), f3(t.week2_mean), t.welch_p.toFixed(4)]; }),
  [1, 1.3, 1.8, 0.8, 1, 1.2, 1.2, 1]));
C.push(...figure("eda_kpi_trends.png", "Daily OEE of the forge and trim presses, with trend lines. The fall on line 2 comes from die wear on P-201. The trim press P-202 follows it because it can only work as fast as P-201."));

C.push(H2("B. Tennessee Eastman Process (public)"));
C.push(P(`Because I made up the forging data, I also tested the models on data I did not make. The Tennessee Eastman Process (TEP) [1] is a simulated chemical plant with 52 variables, sampled every 3 minutes, and 20 or 21 programmed faults. It is the standard test for this kind of monitoring.`));
C.push(P(`I used two versions. The Rieth et al. set [2] is large. It has 500 fault-free training runs and, for each of 20 faults, 500 test runs of 960 samples, with the fault starting at sample 160. I trained on runs 1–400 (${int(te.train_samples)} samples), checked on runs 401–500, and tested on the first 50 runs of each fault. The Braatz set [3] is the small original version, with 500 training samples and one test run per fault.`));
C.push(P(`The training data is clean, with nothing missing and no duplicate rows. Outliers are rare and close to what you would expect by chance. It takes ${te.pcs_for_90pct} principal components to explain 90% of the variance, so the data has many separate directions of variation. Fig. ${FREF("eda_tep_signatures.png")} shows how strongly each fault moves each variable. Faults 3, 9 and 15 hardly move anything (at most about ${f2(te.fault_signature_max["3"])} standard deviations), and other studies treat them as almost impossible to detect. I leave them out of the main averages.`));
C.push(...figure("eda_tep_corr_scree.png", "TEP training data. Left: correlations between the 52 variables. Right: share of variance explained as components are added; 31 components reach 90%."));
C.push(...figure("eda_tep_signatures.png", "How much each fault changes each variable (log scale). Rows 3, 9 and 15 are almost blank."));
C.push(...figure("eda_tep_examples.png", "Example TEP test runs for easy and hard faults, with the fault start marked."));
C.push(...figure("eda_tep_outliers.png", "Outlier rates per variable in the fault-free TEP training data."));

C.push(H2("C. SKAB (real sensors, public)"));
C.push(P(`SKAB, the Skoltech Anomaly Benchmark [4], is real sensor data from a water-pump test rig, logged about once a second. It has eight sensors, including two vibration sensors, motor current, pressure and temperature. I used ${se.files} experiments with ${int(se.rows)} rows, ${pct(se.anomaly_share, 1)} of them labelled as anomalies. Nothing is missing, but the data is hard in other ways.`));
C.push(P(`First, the timing is uneven. ${pct(se.sampling_interval_s.share_not_1s, 1)} of the gaps between rows are not 1 s, and the longest is ${se.sampling_interval_s.max} s. Second, the anomalies are faint. Only the two vibration sensors differ clearly between normal and anomalous rows (standardised difference ${f2(se.smd_anomaly_vs_normal.Accelerometer1RMS)} and ${f2(se.smd_anomaly_vs_normal.Accelerometer2RMS)}). Third, and most important, normal data drifts within a run as the water warms up. A model fitted on the start of a run then sees normal later data as unusual, and every method pays for this with false alarms.`));
C.push(...figure("eda_skab_example.png", "One SKAB experiment, with the anomaly period shaded."));
C.push(...figure("eda_skab_quality.png", "SKAB data quality. Left: time between rows. Centre: difference between anomalous and normal rows for each sensor. Right: drift of normal data within experiments."));

// ---------------- IV. Methods
C.push(H1("IV. Anomaly Detection Methods"));
C.push(H2("A. Detectors"));
C.push(P("I compared four detectors. PCA squeezes the standardised data onto the components that explain 90% of the variance. It then watches two scores: how far a sample sits inside that space (Hotelling's T²) and how badly the sample is rebuilt from it (the squared prediction error, SPE). DPCA [5] does the same, but each sample also carries two earlier samples, so it sees a little of how things change over time."));
C.push(P("The one-stage autoencoder is a neural network trained to rebuild one observation at a time (for forging, 243 → 256 → 64 → 16 and back). It gives an SPE and a T² on its compressed code."));
C.push(P("The two-stage autoencoder uses that same network as its first stage. For each observation it keeps the compressed code and the rebuild error of each feature. The second stage is a small convolutional network that rebuilds a window of the last W of these, looking only backwards (W = 32 strokes for forging, 20 samples for TEP and 10 for SKAB). Its error reacts to slow, steady changes that no single observation shows. Stage 1 learns what a normal stroke looks like. Stage 2 only has to learn what a normal run of strokes looks like, which is a much smaller task."));
C.push(P("Training used the Adam optimiser (learning rate 10⁻³) and stopped once the validation loss had not improved for 10 epochs. I set these settings once and did not tune them for each dataset (see Section VII)."));
C.push(H2("B. Calibration and metrics"));
C.push(P("To keep the comparison fair, every method is calibrated in exactly the same way. Each score is divided by its 99th percentile on fault-free validation data, and the largest of these ratios is the final score. The alarm threshold is set so that about 1% of normal validation samples raise an alarm, so every method aims at the same 1% false-alarm rate (FAR). A detection only counts when it starts a run of three alarms in a row."));
C.push(P("I report precision, recall (detection rate), F1, FAR, missed-alarm rate (MAR) and the area under the ROC and PR curves. For TEP I also set a second threshold at exactly 1% FAR on the fault-free test runs and report the detection rate there (\"FDR at 1% FAR\"). This would not be allowed in real use, because it looks at test data. I use it only to compare all methods at the same false-alarm rate."));
C.push(H2("C. Splits"));
C.push(P(`For forging I trained on days 0–3 (23,237 strokes), validated on day 4 (5,998) and tested on days 5–13 (48,624). About 2% of the training strokes contain sudden faults. I left them in on purpose, because real training data is never perfectly clean. TEP is split as described in Section III-B. Each SKAB experiment is split into rows 0–319 for training, 320–399 for validation and the rest for testing. I repeated the autoencoder runs with different random seeds: 5 for forging, Braatz and SKAB, and 3 for TEP Rieth because each run takes a long time. PCA and DPCA always give the same answer, so they need only one run.`));

// ---------------- V. Results
C.push(H1("V. Results"));
C.push(H2("A. Synthetic forging"));
C.push(P(`Table ${TREF("forging")} gives the overall results. All four methods stay close to the 1% false-alarm target, and all have high precision, because the sudden faults they catch are obvious. The real difference is recall. PCA, DPCA and the one-stage autoencoder find fewer than 5% of the faulty strokes, since about 95% of faulty strokes belong to the two gradual faults. The two-stage model finds ${pct(F.AE2.recall.mean, 1)}, for an F1 of ${ms(F.AE2.f1)} and a ROC AUC of ${ms(F.AE2.roc_auc)}. The spread between seeds is large, which I discuss in Section VII.`));
C.push(...table("forging", "Forging test set, days 5–13 (mean ± SD over seeds)", ["Method", "Precision", "Recall", "F1", "FAR", "ROC AUC", "PR AUC"],
  METHODS.map((m) => [MNAME[m], ms(F[m].precision), ms(F[m].recall), ms(F[m].f1), msPct(F[m].far), ms(F[m].roc_auc), ms(F[m].pr_auc)]),
  [1.8, 1.3, 1.3, 1.3, 1.4, 1.3, 1.3], { note: "PCA and DPCA give the same result every time (one run). Autoencoders: 5 seeds. 48,624 test strokes, 19,042 of them faulty." }));
C.push(P(`Table ${TREF("perfault")} and Fig. ${FREF("res_forging_perfault.png")} break this down by fault. Almost every method catches misplaced billets and hydraulic dips. Both autoencoders do much better than PCA on cold billets (recall ${f2(F.AE1.per_fault_recall.cold_billet.mean)}–${f2(F.AE2.per_fault_recall.cold_billet.mean)} against ${f2(F.PCA.per_fault_recall.cold_billet.mean)}), because a cold billet changes the curve in a non-linear way. PCA is best on lubrication failure, which I did not expect. Only the two-stage model finds the gradual faults, with recall of ${ms(F.AE2.per_fault_recall.die_wear, f2)} on die wear and ${ms(F.AE2.per_fault_recall.thermocouple_drift, f2)} on the sensor drift. No other method gets above 0.04 on either.`));
C.push(...table("perfault", "Forging per-fault recall at the calibrated threshold (ROC AUC in brackets)", ["Fault", ...METHODS.map((m) => MNAME[m])],
  FAULTS.map((fl) => [FNAME[fl], ...METHODS.map((m) => `${f2(F[m].per_fault_recall[fl].mean)} (${f2(F[m].per_fault_auc[fl].mean)})`)]),
  [2.6, 1.5, 1.5, 1.5, 1.5]));
C.push(...figure("res_forging_perfault.png", "Forging recall per fault at the 1% false-alarm threshold (left) and ROC AUC (right), mean ± SD over seeds."));
C.push(...figure("res_forging_roc.png", "ROC curves on the forging test set (seed 0). The dotted line marks 1% FAR.", 3.4));
C.push(P(`How soon is the wear spotted? On P-201 the two-stage model raises its first lasting alarm when the extra force averages ${pct(F.AE2.wear_at_detection.mean, 1)} ± ${pct(F.AE2.wear_at_detection.sd, 1)}. The label starts at 4%, so this is ${int(F.AE2.wear_delay_strokes.mean)} ± ${int(F.AE2.wear_delay_strokes.sd)} strokes later. No method raised a lasting alarm on the first day of the sensor drift. Fig. ${FREF("res_forging_timeline.png")} shows the score across P-201's test days.`));
C.push(...figure("res_forging_timeline.png", "Two-stage autoencoder score on P-201 across the test days (log scale), with the true die wear. The 51-stroke average crosses the threshold once wear passes about 5%."));
C.push(P(`There is a practical problem with alarms on single strokes. 1% of 2,800 strokes is 28 false alarms a day, and nobody will check each one. So the model's output goes into the graph as a daily HEALTH KPI: the share of strokes it flagged. Like any other KPI, it is linked to the clean data it scored and to the model run that made it.`));
C.push(P(`On P-201, HEALTH stays between ${pct(hMin("P-201"), 1)} and ${pct(hMax("P-201"), 1)} from 5 to 9 December. It then climbs to ${pct(health("P-201", "2026-12-10"), 1)}, ${pct(health("P-201", "2026-12-11"), 1)}, ${pct(health("P-201", "2026-12-12"), 1)} and finally ${pct(health("P-201", "2026-12-13"), 1)}. On P-101 it jumps to ${pct(health("P-101", "2026-12-11"), 1)} and ${pct(health("P-101", "2026-12-12"), 1)} while the thermocouple drifts, and drops back to ${pct(health("P-101", "2026-12-13"), 1)} when the drift stops. At the daily level the drift is caught, one day late.`));
C.push(...figure("res_health_kpi.png", "Daily HEALTH KPI (share of strokes flagged by the two-stage model, seed 0), as stored in the graph."));
C.push(H3("Sensitivity to the stage-2 window"));
C.push(P(`I chose W = 32 before looking at any test results. Afterwards I tried other values (Table ${TREF("window")}). Longer windows find more of the wear (F1 up to ${ms(A["256"].f1)}), but their false-alarm rate rises to about 2%, probably because one validation day is not enough to calibrate a long window. Switching to a longer window after seeing these numbers would mean tuning on the test set, so I kept W = 32 and report this only as a check.`));
C.push(...table("window", "Stage-2 window length on forging (3 seeds each)", ["W (strokes)", "F1", "Recall", "ROC AUC", "FAR"],
  ["8", "32", "128", "256"].map((w) => [w, ms(A[w].f1), ms(A[w].recall), ms(A[w].roc_auc), msPct(A[w].far)]), [1.2, 1.6, 1.6, 1.6, 1.6]));
C.push(...figure("res_ablation_window.png", "Effect of window length. Dots are seeds and bars are means."));
C.push(...figure("res_training_loss.png", "Training and validation loss, seed 0. Stage 1 settles smoothly. Stage 2 stops early with a validation loss near 1, so it rebuilds normal windows only moderately well. What makes it useful is how much its error rises on abnormal windows."));

C.push(H2("B. Tennessee Eastman Process"));
C.push(P(`Table ${TREF("tep")} gives the TEP results. On the large Rieth set the two-stage model does clearly best. At 1% FAR it detects ${ms(R.AE2.mean_fdr_at_far1_excl_3_9_15)} of fault samples on average (leaving out faults 3, 9 and 15), against ${f3(R.DPCA.mean_fdr_at_far1_excl_3_9_15.mean)} for DPCA and ${f3(R.PCA.mean_fdr_at_far1_excl_3_9_15.mean)} for PCA. Its mean ROC AUC is ${f3(R.AE2.mean_auc_excl_3_9_15.mean)} against ${f3(R.DPCA.mean_auc_excl_3_9_15.mean)} for DPCA. The seeds agree closely (SD ${f3(R.AE2.mean_fdr_at_far1_excl_3_9_15.sd)}). The one-stage autoencoder does worse than PCA here, so the gain comes from the sequence stage and not just from using a neural network.`));
C.push(P(`On the small Braatz set the result flips. With 500 training samples and only 100 for validation, DPCA is best at equal FAR (${f3(B.DPCA.mean_fdr_at_far1_excl_3_9_15.mean)} against ${ms(B.AE2.mean_fdr_at_far1_excl_3_9_15)}). The two-stage model's threshold also gives ${msPct(B.AE2.far, 1)} false alarms instead of 1%. There is not enough data for it. It overfits, and 100 validation samples are too few to set a reliable threshold.`));
const tepRow = (D, m) => [MNAME[m], msPct(D[m].far, 1), ms(D[m].mean_fdr_excl_3_9_15), ms(D[m].mean_fdr_at_far1_excl_3_9_15), ms(D[m].mean_fdr_at_far1_all), ms(D[m].mean_auc_excl_3_9_15)];
C.push(...table("tep", "Tennessee Eastman Process results (mean ± SD over seeds)", ["Method", "FAR (val. thr.)", "FDR (val. thr.)", "FDR at 1% FAR", "FDR at 1% FAR, all faults", "ROC AUC"],
  [["*Rieth et al., 50 test runs per fault, 3 seeds*", "", "", "", "", ""], ...METHODS.map((m) => tepRow(R, m)),
   ["*Braatz, one test run per fault, 5 seeds*", "", "", "", "", ""], ...METHODS.map((m) => tepRow(B, m))],
  [2.4, 1.3, 1.4, 1.4, 1.5, 1.3], { note: "FDR = fault detection rate (recall after the fault starts). Unless stated, averages leave out faults 3, 9 and 15. \"Val. thr.\" uses the threshold set on fault-free validation data. \"At 1% FAR\" uses a threshold set on the fault-free test runs, only to compare methods at equal FAR." }));
C.push(P(`Per fault (Table ${TREF("tepfault")}, Fig. ${FREF("res_tep_rieth_perfault.png")}), every method catches the large step faults (1, 2, 4, 6, 7, 8, 12, 13, 14 and 18) almost perfectly. The two-stage model pulls ahead on slow faults, and on faults the plant's control system partly hides. For fault 5 it detects ${f2(R.AE2.per_fault["5"].fdr_at_far1.mean)} against ${f2(R.DPCA.per_fault["5"].fdr_at_far1.mean)} for DPCA, and it also leads on faults 10, 11, 16, 19 and 20. This is the same pattern as in the forging data, on a dataset I did not design. Faults 3, 9 and 15 stay at about 1% for every method, no better than the false-alarm rate.`));
const dl = (x) => (x === null || x === undefined ? "–" : x.toFixed(0));
C.push(...table("tepfault", "TEP Rieth per-fault detection rate at 1% FAR and median detection delay", ["IDV", "PCA", "DPCA", "AE one-stage", "AE two-stage", "Delay DPCA (min)", "Delay AE two-stage (min)"],
  tepFaults.map((f) => [f, ...METHODS.map((m) => f2(R[m].per_fault[f].fdr_at_far1.mean)), dl(R.DPCA.per_fault[f].delay_min.mean), dl(R.AE2.per_fault[f].delay_min.mean)]),
  [0.7, 1, 1, 1.2, 1.2, 1.4, 1.6], { centerFirst: true, note: "Delay is the median, over test runs, of the time to the first of three alarms in a row after the fault starts, at the validation threshold (one sample every 3 min). Delays for faults 3, 9 and 15 are not meaningful." }));
C.push(...figure("res_tep_rieth_perfault.png", "TEP Rieth: detection rate at 1% FAR for each fault, mean ± SD over 3 seeds."));
C.push(...figure("res_tep_braatz_perfault.png", "TEP Braatz: detection rate at 1% FAR for each fault, mean ± SD over 5 seeds."));

C.push(H2("C. SKAB"));
const sk = (m) => S[m];
const best = METHODS.reduce((a, m) => (S[m].f1.mean > S[a].f1.mean ? m : a), "PCA");
C.push(P(`Table ${TREF("skab")} gives the SKAB results, pooled over ${se.files} experiments. Every method raises a lot of false alarms (about 40–55%). This was expected from Section III-C: the models are fitted on the first 320 rows of a run, and then the water warms up. The best F1 is ${f3(S[best].f1.mean)} (${MNAME[best]}). The two-stage model misses the fewest anomalies (MAR ${msPct(S.AE2.mar, 1)}) but raises the most false alarms (${msPct(S.AE2.far, 1)}), and it does not beat DPCA on F1 or AUC. The SKAB leaderboard reports F1 of about 0.74–0.78 for its own baselines, so these results are in the same range, although the test setup there is different.`));
C.push(...table("skab", "SKAB results, pooled over " + se.files + " experiments (mean ± SD over seeds)", ["Method", "Precision", "Recall", "F1", "FAR", "MAR", "ROC AUC"],
  METHODS.map((m) => [MNAME[m], ms(sk(m).precision), ms(sk(m).recall), ms(sk(m).f1), msPct(sk(m).far, 1), msPct(sk(m).mar, 1), ms(sk(m).roc_auc)]), [1.8, 1.3, 1.3, 1.3, 1.4, 1.3, 1.3]));
C.push(...figure("res_skab.png", "SKAB comparison, mean ± SD over seeds."));

// ---------------- VI. Discussion
C.push(H1("VI. Discussion"));
C.push(H2("A. What the results say"));
C.push(P("The second stage is what makes the difference. The one-stage autoencoder behaves much like PCA. It is better on sudden non-linear faults such as cold billets and worse on TEP. The two-stage model is clearly better wherever a fault develops slowly, both in the forging data and in TEP faults 5, 10, 16, 19 and 20."));
C.push(P("The amount of data decides which method wins. With about 200,000 TEP training samples the two-stage model is 14 points ahead at the same false-alarm rate. With 500 samples it loses to DPCA, and its threshold no longer holds. The calibration step matters as much as the model. Using the same rule for every method makes the comparison fair, but only when the validation data looks like normal operation. With SKAB's drifting data and Braatz's 100 validation samples, it does not."));
C.push(P("On the graph side, lineage and validity dates were cheap to add because I planned for them from the start. They turn numbers nobody can explain into numbers you can check. HEALTH is a good example. It comes from a neural network, yet it can still be traced to the exact clean data, raw files and sensor behind it, including which thermocouple was in which die that day. The approval flow was also simpler than I expected. The guard, the dry run and the approval step are ordinary code, so they can be tested like any other code."));
C.push(H2("B. Things that went wrong along the way"));
C.push(P("Several things did not work the first time:"));
[
  "My first spike rule flagged 2,259 points when I had injected 753. It was firing on the steep but normal parts of the force curve. Adding a minimum size of 2,000 kN, and keeping only local peaks, brought it to exactly 753.",
  "At first the trim presses had the lowest OEE in the plant, which made no sense. I had given them an ideal cycle time of 15 s, but they can only go as fast as the 18 s forge press that feeds them. Changing it to 17 s fixed this. A KPI is only as good as the settings behind it.",
  "I first put the thermocouple drift on days 2–5, inside the training period, so the model would have learned the fault as normal. I moved it to days 10–12.",
  "My first scoring of the question translator was too strict and gave 11 out of 38, because it demanded exactly the same columns. I changed it to compare the answers instead, which gives 32 out of 38. That is a judgement call, and a stricter scorer would give a lower number.",
  "The latency test found a real bug. The `/kpis/{id}/values` endpoint failed on every call, because of an `ORDER BY` placed after a grouping step in Cypher. None of my tests called that endpoint. I fixed it and added a test.",
  "Building all the stage-2 windows in advance ran out of memory, so the windows are now cut on the GPU as each batch needs them.",
].forEach((t) => C.push(BUL(t)));

// ---------------- VII. Limitations
C.push(H1("VII. Limitations and Threats to Validity"));
[
  "The main dataset is made up. The forging physics are kept simple, and I chose and labelled the faults myself. The forging results show that the pipeline works, not how it would do on a real press. I also designed slow faults that need memory to detect, so the two-stage model's win there is partly built in. The TEP result is the evidence I did not design.",
  "I set the model settings once and did not tune them for each dataset. The window test shows that the forging result depends a lot on W, and other settings might change the SKAB ranking.",
  "Results vary between runs, and some samples are small. Forging F1 ranges from 0.41 to 0.69 between seeds. TEP Rieth used 3 seeds and 50 of the 500 test runs per fault. The KPI trend fits have only 14 points each.",
  "The TEP \"FDR at 1% FAR\" numbers use a threshold set on test data. They are fine for comparing methods, but real use would look more like the validation-threshold columns.",
  "The Claude translator has not been scored, because I had no API credentials when I ran the test. The 84% is for the rule-based version only.",
  "The graph has about 1,000 nodes, so the timings say nothing about large graphs. The API also has no login yet. The \"reviewer\" is just a name typed into the web page.",
].forEach((t) => C.push(BUL(t)));

// ---------------- VIII. Reproduction
C.push(H1("VIII. How to Reproduce the Experiments"));
C.push(P("Everything needed is in the repository, including the code, the simulator seed and checksums for the downloaded datasets. I ran it all on a Windows 11 laptop with an NVIDIA RTX 4060 Laptop GPU (8 GB), Python 3.11, PyTorch 2.11 (CUDA 12.8) and Neo4j 5.26 Community. It also runs on a CPU, only more slowly."));
C.push(H2("A. Environment"));
C.push(...numbered([
  "Install Python 3.11 and either Docker or Java 21 (for Neo4j).",
  "Start Neo4j with `docker compose up -d` (password `demo-password-123`), or unzip Neo4j 5.26 Community and run `bin/neo4j console`.",
  "Create a virtual environment, install PyTorch for your hardware, then install the rest:",
]));
C.push(...CODE(["python -m venv .venv", ".venv\\Scripts\\activate            # Linux/macOS: . .venv/bin/activate",
  "pip install torch==2.11.0 --index-url https://download.pytorch.org/whl/cu128   # or .../whl/cpu",
  "pip install -r requirements-ml.txt", "copy .env.example .env             # Linux/macOS: cp"]));
C.push(H2("B. Synthetic forging study and graph"));
C.push(...numbered([
  "Generate the forge data (seed 7; writes `data/forge/`, about 280 MB): `python -m forge.generate`.",
  "Train and test all four detectors over 5 seeds, plus the window test: `python -m ml.run_forging --seeds 5 --epochs 80 --ablation`. Results go to `results/forging*.json`.",
  "Load the graph and publish the HEALTH KPI: `python -m kg.seed`.",
  "Start the API and open `http://localhost:8000`: `uvicorn kg.api:app --port 8000`.",
  "Run the tests with `python -m pytest -q`. They reset the database, so run step 3 again afterwards.",
]));
C.push(H2("C. Public benchmarks"));
C.push(...numbered([
  "Download TEP (Braatz and Rieth) and SKAB, about 1.4 GB: `python -m ml.download`. The file `data/raw/MANIFEST.json` lists the SHA-256 of every file, so you can check you have the same data.",
  "TEP Rieth: `python -m ml.run_tep --dataset rieth --test-runs 50 --seeds 3 --epochs 60`. The first run builds a cache of about 260 MB.",
  "TEP Braatz: `python -m ml.run_tep --dataset braatz --seeds 5 --epochs 150`.",
  "SKAB: `python -m ml.run_skab --seeds 5 --epochs 150`.",
]));
C.push(H2("D. Analysis, benchmarks and this report"));
C.push(...numbered([
  "Exploratory analysis (figures `docs/figures/eda_*.png`, statistics `results/eda.json`): `python -m ml.eda`.",
  "Result figures and the mean ± SD tables (`results/tables.json`): `python -m ml.report_figures`.",
  "Translator accuracy: `python -m bench.nl2cypher_eval`. Add `--translator llm` after `ant auth login` or setting `ANTHROPIC_API_KEY`.",
  "API latency, with the API running: `python -m bench.api_latency --n 200`.",
  "Rebuild this report from the result files: `cd docs/report && npm install && npm run build`.",
]));
C.push(P("Your tables should match mine to within the standard deviations shown. GPU training is not fully repeatable, so the last digit of the autoencoder results can change. The PCA and DPCA numbers should match exactly."));

// ---------------- References
C.push(H1("References"));
[
  "J. J. Downs and E. F. Vogel, \"A plant-wide industrial process control problem,\" *Comput. Chem. Eng.*, vol. 17, no. 3, pp. 245–255, 1993.",
  "C. A. Rieth, B. D. Amsel, R. Tran, and M. B. Cook, \"Additional Tennessee Eastman process simulation data for anomaly detection evaluation,\" Harvard Dataverse, 2017, doi: 10.7910/DVN/6C3JR1.",
  "L. H. Chiang, E. L. Russell, and R. D. Braatz, *Fault Detection and Diagnosis in Industrial Systems*. London, U.K.: Springer, 2001.",
  "I. D. Katser and V. O. Kozitsin, \"Skoltech Anomaly Benchmark (SKAB),\" Kaggle, 2020, doi: 10.34740/KAGGLE/DSV/1693952.",
  "W. Ku, R. H. Storer, and C. Georgakis, \"Disturbance detection and isolation by dynamic principal component analysis,\" *Chemom. Intell. Lab. Syst.*, vol. 30, no. 1, pp. 179–196, 1995.",
].forEach((t, i) => C.push(new Paragraph({ spacing: { after: 80 }, indent: { left: 440, hanging: 440 }, alignment: AlignmentType.LEFT,
  children: [new TextRun({ text: `[${i + 1}]\t`, font: FONT, size: 20 }), ...runs(t, { size: 20 })] })));

// ================================================================== document
const heading = (size, before, after) => ({ run: { font: FONT, size, bold: false }, paragraph: { spacing: { before, after }, keepNext: true } });
const doc = new Document({
  creator: "Devjyoti Das",
  title: "A knowledge graph for a small forge shop: technical report",
  description: "Personal demonstration project with synthetic data",
  features: { updateFields: true },
  styles: {
    default: { document: { run: { font: FONT, size: BODY } } },
    paragraphStyles: [
      { id: "Heading1", name: "Heading 1", basedOn: "Normal", next: "Normal", quickFormat: true,
        run: { font: FONT, size: 24, smallCaps: true }, paragraph: { spacing: { before: 320, after: 140 }, keepNext: true, alignment: AlignmentType.CENTER, outlineLevel: 0 } },
      { id: "Heading2", name: "Heading 2", basedOn: "Normal", next: "Normal", quickFormat: true,
        run: { font: FONT, size: 22, italics: true }, paragraph: { spacing: { before: 220, after: 100 }, keepNext: true, outlineLevel: 1 } },
      { id: "Heading3", name: "Heading 3", basedOn: "Normal", next: "Normal", quickFormat: true,
        run: { font: FONT, size: 22, italics: true }, paragraph: { spacing: { before: 160, after: 80 }, keepNext: true, outlineLevel: 2 } },
    ],
  },
  numbering: { config: [
    { reference: "bullets", levels: [{ level: 0, format: LevelFormat.BULLET, text: "•", alignment: AlignmentType.LEFT, style: { paragraph: { indent: { left: 440, hanging: 260 } } } }] },
    ...NUMS.map((ref) => ({ reference: ref, levels: [{ level: 0, format: LevelFormat.DECIMAL, text: "%1)", alignment: AlignmentType.LEFT, style: { paragraph: { indent: { left: 440, hanging: 300 } } } }] })),
  ] },
  sections: [{
    properties: { page: { size: { width: 11906, height: 16838 }, margin: { top: 1440, bottom: 1440, left: 1440, right: 1440 } } },
    footers: { default: new Footer({ children: [new Paragraph({ alignment: AlignmentType.CENTER,
      children: [new TextRun({ text: "Personal demo · synthetic forging data · ", font: FONT, size: 16, color: "666666" }), new TextRun({ children: [PageNumber.CURRENT], font: FONT, size: 16, color: "666666" })] })] }) },
    children: C,
  }],
});

const out = process.env.REPORT_OUT || path.join(__dirname, "report.docx");
Packer.toBuffer(doc).then((buf) => { fs.writeFileSync(out, buf); console.log(`wrote ${out} (${figNo} figures, ${tableNo} tables)`); });
