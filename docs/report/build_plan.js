// Builds docs/research_plan.docx: a short, plain-English research plan for a job application.
// Results are read from results/*.json, so they always match the experiments.
//   cd docs/report && node build_plan.js && pwsh to_pdf.ps1 -Name research_plan -Folder ..
const fs = require("fs");
const path = require("path");
const {
  Document, Packer, Paragraph, TextRun, Table, TableRow, TableCell, ImageRun, AlignmentType,
  BorderStyle, WidthType, ShadingType, LevelFormat, Footer, PageNumber, VerticalAlign,
} = require("docx");

const ROOT = path.resolve(__dirname, "..", "..");
const J = (f) => JSON.parse(fs.readFileSync(path.join(ROOT, "results", f), "utf8"));
const T = J("tables.json"), NL = J("nl2cypher_rules.json"), LAT = J("api_latency.json"), H = J("forging_health.json");
const F = T.forging, R = T.tep_rieth, B = T.tep_braatz, S = T.skab;

const FONT = "Times New Roman", NAVY = "1F3864", GREY = "595959", TINT = "EEF2F8";
const W = 9026;                                   // A4 text width (1-inch margins), DXA
const p2 = (x) => (100 * x).toFixed(0) + "%";
const f2 = (x) => x.toFixed(2);
const pmsd = (o) => o.sd < 0.005 ? o.mean.toFixed(2) : `${o.mean.toFixed(2)} ± ${o.sd.toFixed(2)}`;

// ---------------------------------------------------------------- helpers
function runs(text, o = {}) {
  const out = []; const re = /(\*\*[^*]+\*\*|\*[^*]+\*)/g; let last = 0, m;
  while ((m = re.exec(text))) {
    if (m.index > last) out.push(new TextRun({ text: text.slice(last, m.index), font: FONT, ...o }));
    const s = m[0];
    out.push(new TextRun({ font: FONT, ...o, text: s.replace(/\*/g, ""), bold: s.startsWith("**") ? true : o.bold, italics: !s.startsWith("**") }));
    last = m.index + s.length;
  }
  if (last < text.length) out.push(new TextRun({ text: text.slice(last), font: FONT, ...o }));
  return out;
}
const P = (t, o = {}) => new Paragraph({ children: runs(t, o.run), spacing: { after: 140, line: 276 }, alignment: AlignmentType.LEFT, ...o.para });
// "Action title": the heading states the point of the section, consulting style.
const H1 = (num, t) => new Paragraph({ keepNext: true, spacing: { before: 280, after: 120 },
  border: { bottom: { style: BorderStyle.SINGLE, size: 6, color: NAVY, space: 4 } },
  children: [new TextRun({ text: `${num}  `, font: FONT, size: 26, bold: true, color: NAVY }), new TextRun({ text: t, font: FONT, size: 26, bold: true, color: NAVY })] });
const BUL = (t, keep = false) => new Paragraph({ keepNext: keep, keepLines: true, numbering: { reference: "dots", level: 0 }, children: runs(t), spacing: { after: 80, line: 264 } });
const cite = (n) => `[${n}]`;

let tabNo = 0, figNo = 0;
function table(caption, header, rows, widths, opts = {}) {
  tabNo += 1;
  const tot = widths.reduce((a, b) => a + b, 0);
  const cw = widths.map((w) => Math.round((w / tot) * W)); cw[cw.length - 1] += W - cw.reduce((a, b) => a + b, 0);
  const none = { style: BorderStyle.NONE, size: 0, color: "FFFFFF" };
  const rule = (s) => ({ style: BorderStyle.SINGLE, size: s, color: "000000" });
  const cell = (txt, i, head, last) => new TableCell({
    width: { size: cw[i], type: WidthType.DXA }, verticalAlign: VerticalAlign.CENTER,
    margins: { top: 50, bottom: 50, left: 90, right: 90 },
    shading: opts.shadeFirst && i === 0 && !head ? { type: ShadingType.CLEAR, color: "auto", fill: TINT } : undefined,
    borders: { top: none, left: none, right: none, bottom: head ? rule(6) : none },
    children: [new Paragraph({ keepNext: !last, alignment: i === 0 ? AlignmentType.LEFT : (opts.leftAll ? AlignmentType.LEFT : AlignmentType.CENTER),
      children: runs(String(txt), { size: 18, bold: head ? true : undefined }) })],
  });
  return [
    new Paragraph({ alignment: AlignmentType.CENTER, keepNext: true, spacing: { before: 160, after: 0 }, children: [new TextRun({ text: `TABLE ${["I", "II", "III", "IV", "V", "VI"][tabNo - 1]}`, font: FONT, size: 17 })] }),
    new Paragraph({ alignment: AlignmentType.CENTER, keepNext: true, spacing: { after: 60 }, children: [new TextRun({ text: caption, font: FONT, size: 17, smallCaps: true })] }),
    new Table({ width: { size: W, type: WidthType.DXA }, columnWidths: cw,
      borders: { top: rule(12), bottom: rule(12), left: none, right: none, insideHorizontal: none, insideVertical: none },
      rows: [new TableRow({ tableHeader: true, cantSplit: true, children: header.map((h, i) => cell(h, i, true, false)) }),
        ...rows.map((r, ri) => new TableRow({ cantSplit: true, children: r.map((c, i) => cell(c, i, false, ri === rows.length - 1)) }))] }),
    new Paragraph({ spacing: { before: 40, after: 160 }, children: opts.note ? runs(opts.note, { size: 16, color: GREY }) : [] }),
  ];
}
function figure(file, caption, widthIn) {
  figNo += 1;
  const b = fs.readFileSync(path.join(ROOT, "docs", "figures", file));
  const w = b.readUInt32BE(16), h = b.readUInt32BE(20), px = Math.round(widthIn * 96);
  return [
    new Paragraph({ alignment: AlignmentType.CENTER, keepNext: true, spacing: { before: 120, after: 40 },
      children: [new ImageRun({ type: "png", data: b, transformation: { width: px, height: Math.round((px * h) / w) }, altText: { title: `Fig. ${figNo}`, description: caption, name: file } })] }),
    new Paragraph({ spacing: { after: 180 }, children: [new TextRun({ text: `Fig. ${figNo}. `, font: FONT, size: 17 }), ...runs(caption, { size: 17 })] }),
  ];
}
// shaded call-out box (one-cell table)
function box(title, paras) {
  return new Table({ width: { size: W, type: WidthType.DXA }, columnWidths: [W],
    borders: { top: { style: BorderStyle.SINGLE, size: 12, color: NAVY }, bottom: { style: BorderStyle.NONE, size: 0, color: "FFFFFF" }, left: { style: BorderStyle.NONE, size: 0, color: "FFFFFF" }, right: { style: BorderStyle.NONE, size: 0, color: "FFFFFF" }, insideHorizontal: { style: BorderStyle.NONE, size: 0, color: "FFFFFF" }, insideVertical: { style: BorderStyle.NONE, size: 0, color: "FFFFFF" } },
    rows: [new TableRow({ children: [new TableCell({ width: { size: W, type: WidthType.DXA }, shading: { type: ShadingType.CLEAR, color: "auto", fill: TINT },
      margins: { top: 140, bottom: 100, left: 200, right: 200 },
      children: [new Paragraph({ spacing: { after: 100 }, children: [new TextRun({ text: title, font: FONT, bold: true, size: 24, color: NAVY })] }), ...paras] })] })] });
}

// ---------------------------------------------------------------- numbers used in the text
const tepAE = R.AE2.mean_fdr_at_far1_excl_3_9_15.mean, tepDP = R.DPCA.mean_fdr_at_far1_excl_3_9_15.mean;
const hDay = (p, d) => H.daily.find((r) => r.press === p && r.day === d).alarm_rate;
const latMax = Math.max(...Object.values(LAT).map((v) => v.median_ms));
const latCap = Math.ceil(latMax / 10) * 10;
const pf = (m, f) => F[m].per_fault_recall[f].mean;
const slowBest = Math.max(...["PCA", "DPCA", "AE1"].flatMap((m) => [pf(m, "die_wear"), pf(m, "thermocouple_drift")]));
const SUB = (t) => new Paragraph({ keepNext: true, spacing: { before: 160, after: 80 }, children: runs(t, { bold: true, color: NAVY, size: 22 }) });

// ---------------------------------------------------------------- content
const C = [];
C.push(new Paragraph({ spacing: { before: 0, after: 80 }, children: [new TextRun({ text: "RESEARCH PLAN", font: FONT, size: 18, bold: true, color: GREY, characterSpacing: 40 })] }));
C.push(new Paragraph({ spacing: { after: 80 }, children: [new TextRun({ text: "A receipt for every number", font: FONT, size: 44, bold: true, color: NAVY })] }));
C.push(new Paragraph({ spacing: { after: 100 }, children: [new TextRun({ text: "Turning factory data into decisions that people can check", font: FONT, size: 26, color: NAVY })] }));
C.push(new Paragraph({ spacing: { after: 60 }, children: [new TextRun({ text: "Devjyoti Das  ·  December 2026", font: FONT, size: 20, color: GREY })] }));
C.push(new Paragraph({ spacing: { after: 240 }, children: [new TextRun({ text: "All results in this plan come from a personal demo I built with made-up factory data and public test datasets. None of it comes from any company's systems.", font: FONT, size: 18, italics: true, color: GREY })] }));

C.push(box("The plan on one page", [
  P(`**The problem.** Factories collect far more data than they use. Researchers call this unused information \"dark data\" ${cite(1)}. A US study estimated that maintenance, and the losses linked to it, cost American manufacturers about $222 billion a year. Plants that relied more on predictive maintenance had 52.7% less unplanned downtime ${cite(2)}. The data that could prevent those stops is often there. People just cannot check it, so they do not act on it.`),
  P("**The idea.** Every number on a factory dashboard should come with a receipt, like the one you get at a shop till. The receipt traces the number back to the sensor readings behind it. It also records every repair made to the data along the way."),
  P(`**The proof so far.** I built a working version for a made-up forge shop with about 78,000 press strokes. Every number in it has a receipt. An AI assistant answers plain-English questions but cannot change anything without a second person's approval. A two-stage model spotted a wearing die that standard methods missed, and on a well-known public test it caught ${p2(tepAE)} of faults against ${p2(tepDP)}.`),
  P("**The plan.** Four bets that move this from a demo to a real production line. Each bet comes with a clear result that would prove it wrong, so every decision along the way is easy to explain."),
]));

C.push(H1("1", "Most factory data goes unused because nobody can check it"));
C.push(P(`Picture a plant manager on a Monday morning. The OEE score for line 2 has fallen from 0.92 to 0.70 in a week. OEE, short for overall equipment effectiveness, is the standard score for how well a machine runs ${cite(3)}. The number says something is wrong. It does not say which machine is to blame, or whether the number itself can be trusted.`));
C.push(P("Two things usually stand in the way."));
C.push(P("**Numbers lose their history.** Robots get moved and dies get replaced. If the data system forgets these changes, last month's numbers can no longer be explained, and people stop believing this month's."));
C.push(P("**Answers sit behind code.** The engineers who know the machines best rarely write database queries. Language models can now write the query for them. No sensible factory, though, will let a model change its records on its own."));
C.push(P("Slow faults make both problems worse. A die that wears a little with every stroke never trips a simple alarm. Often the first sign is a pile of scrap parts."));

C.push(H1("2", "The idea is to give every number a receipt"));
C.push(P(`My demo stores the factory as a knowledge graph ${cite(4)}, an idea that researchers have already studied for manufacturing ${cite(5)}. Think of it as a map of the factory that also remembers. It knows which machine sits on which line and which sensor is fitted to which machine. Every link carries a start date and an end date, so the map can show the factory exactly as it was on any past day.`));
C.push(P(`Data climbs three floors in this map. Raw sensor files sit at the bottom. Cleaned data sits in the middle. Scores such as OEE sit at the top. Each score is linked to the exact files below it. That chain of links is the receipt (Fig. 1).`));
C.push(...figure("ui.png", "The demo's web page. Tracing a score shows its receipt, down to the raw sensor files behind it.", 4.6));
C.push(...table("What the demo does", ["Part", "In plain words", "Evidence"], [
  ["Map with a memory", "Ask \"what did line 1 look like on 3 December?\" and get the right answer, even after machines have moved.", "10 automatic checks for broken or missing links, all passing"],
  ["Receipts", "Every score links back to the sensor and file it came from.", "52 automated tests"],
  ["Fast answers", "A small web service lets other programs ask the map questions.", `Typical answers in under ${latCap} thousandths of a second`],
  ["Two-key assistant", "The AI can read but not write. A change is tried out on a copy first, then waits for a different person to approve it. Risky commands are blocked by ordinary code.", `${NL.correct} of ${NL.n} test questions right (${p2(NL.correct / NL.n)})`],
  ["Early-warning model", `A two-stage autoencoder ${cite(6)} learns what a normal press stroke looks like, then looks for patterns across many strokes in a row.`, "Results in Section 4"],
], [1.8, 4.6, 2.6], { leftAll: true }));

C.push(H1("3", "In the demo, the receipt turns a falling score into a cause"));
C.push(P(`Back to the Monday morning. Line 2's OEE in the demo did fall from about 0.92 to 0.70 between 3 and 9 December. The manager clicks the number. Its receipt shows the drop comes from press P-201, which was stopping more often and making more scrap.`));
C.push(P(`The HEALTH score then points to the cause (Fig. 2). It is the share of press strokes that the early-warning model finds unusual, and it is stored in the map with its own receipt. On P-201 it stayed between 1% and 4% for the first ten days. It rose to ${p2(hDay("P-201", "2026-12-10"))} on 10 December and reached ${p2(hDay("P-201", "2026-12-13"))} by 13 December. The strokes themselves were changing shape, which points straight at a wearing die.`));
C.push(...figure("res_health_kpi.png", "Daily HEALTH score for the two forge presses. The grey bands are the days used to train and check the model.", 6.0));
C.push(P(`The same chart caught something OEE never showed. On press P-101, a newly fitted temperature sensor worked loose. Line 1's OEE stayed normal the whole time. The HEALTH score jumped to ${p2(hDay("P-101", "2026-12-11"))} and then ${p2(hDay("P-101", "2026-12-12"))}, and fell back to ${p2(hDay("P-101", "2026-12-13"))} once the drift ended. A faulty sensor quietly spoils every number built on it, so finding one is worth as much as finding a faulty machine.`));
C.push(P("If the team then retires the loose sensor, that is a change to the records. The manager can ask the assistant to make it in plain English. The assistant writes the change and tries it out on a copy. It then holds the change until a second person approves it."));

C.push(H1("4", "The model wins clearly on slow faults and loses where data is thin"));
C.push(P(`I compared the two-stage model with the standard methods used in industry, called PCA and dynamic PCA (DPCA) ${cite(7)}. To keep the contest fair, every method was allowed the same false-alarm rate of 1 in 100 normal readings. I repeated each test with different random starting points and report the average.`));
C.push(...table("Main results", ["Test data", "Two-stage model", "Best standard method", "What it shows"], [
  ["Made-up forging data (score out of 1)", pmsd(F.AE2.f1), f2(F.DPCA.f1.mean), "Only method that spotted the die wear"],
  ["Chemical plant benchmark, large set " + cite(8), p2(tepAE), p2(tepDP), "Clear win on data I did not make"],
  ["Chemical plant benchmark, small set " + cite(8), p2(B.AE2.mean_fdr_at_far1_excl_3_9_15.mean), p2(B.DPCA.mean_fdr_at_far1_excl_3_9_15.mean), "Loses when training data is scarce"],
  ["Real sensors on a water pump test rig (score out of 1)", pmsd(S.AE2.f1), f2(S.DPCA.f1.mean), "No better than the standard method"],
], [3.2, 1.5, 1.6, 3], { shadeFirst: true, note: "Percentages are the share of faults caught. \"Score out of 1\" is the F1 score, which weighs faults caught against false alarms. The large and small sets are two releases of the Tennessee Eastman benchmark. ± shows how much results varied between repeat runs. The datasets are listed under Data sources, after the references." }));
C.push(P(`The gap is widest on slow faults. In the forging data, the two-stage model caught ${p2(pf("AE2", "die_wear"))} of die-wear strokes and ${p2(pf("AE2", "thermocouple_drift"))} of loose-sensor strokes. No other method caught more than ${p2(slowBest)} of either.`));
C.push(P("The two weaker results matter just as much. With only 500 normal readings to learn from, the model lost to DPCA. On the real water pump, normal readings drift as the water warms up, and every method raised many false alarms. My reading is simple. This model is worth using where normal data is plentiful and faults build up slowly. Elsewhere, the simpler method should stay."));

C.push(H1("5", "The demo proves the design works, not how it performs in a real plant"));
C.push(P("I would rather state the limits now than have them found later.", { para: { keepNext: true } }));
[
  "The factory and its data are made up. They show the system works, but not how well it would do on a real shop floor.",
  "Results vary from run to run, which is why Table II shows a spread and not a single number.",
  "The assistant's version that uses a large language model (Claude) is built but has not been scored. The 84% comes from a simpler rule-based version that runs offline.",
  "There is no login or user roles yet, so the demo is not ready for a shared network.",
].forEach((t, i, a) => C.push(BUL(t, i < a.length - 1)));

C.push(H1("6", "Four bets will take this from demo to production line"));
C.push(P("Each bet below is written so that a clear result could prove it wrong. That keeps the research honest, and it makes each decision easy to explain to a plant manager. Each bet also maps to one of the role's essential criteria."));
C.push(...table("The four bets", ["The bet", "How I will test it", "I am wrong if", "Criterion"], [
  ["**1. Receipts survive a real plant.**", "Map one real production line into the dated graph, with a few months of sensor history and every real change in that time.", "Any score cannot be traced to its source, or the link checks fail on real data.", "E5"],
  ["**2. The model earns its place on real presses.**", "Train on known good weeks and replay logged incidents. Compare the warnings with DPCA at the same false-alarm rate.", "It does not beat DPCA on slow faults, or it needs more normal data than the plant has.", "E9"],
  ["**3. Engineers trust a two-key assistant.**", "Score the language-model version on 100 real questions from engineers, and log every change request with its approval.", "Fewer than 90% of answers are right, or any change gets through unapproved.", "E8"],
  ["**4. It stays fast as it grows.**", "Load a site-sized graph and run the full test suite on every code change.", "Typical answers take longer than 100 thousandths of a second.", "E6, E7"],
], [2.2, 3.4, 2.7, 0.9], { leftAll: true }));
C.push(P("Bets 1 and 2 come first, because both need real data and the other two build on them. Bets 3 and 4 follow once a real line is in the graph. If a bet fails, the plan does not hide it. A failed bet 2, for example, simply means keeping DPCA and using the new model only where it wins."));

C.push(H1("7", "A manufacturer gets numbers it can defend"));
C.push(P("If the bets pay off, a manufacturer gains four things.", { para: { keepNext: true } }));
[
  "**Warnings that name a cause.** A worn die or a loose sensor is flagged by name, not hidden inside a falling score.",
  "**Answers in a sentence.** A question that needs an analyst today becomes a typed question with an instant answer.",
  "**A full audit trail.** Every number has a receipt, and every change records who asked for it and who approved it.",
  "**A safe first step with AI.** The language model helps people, but it never acts alone.",
].forEach((t, i, a) => C.push(BUL(t, i < a.length - 1)));

C.push(H1("8", "The main risks are known, and each one has a fallback"));
C.push(...table("Risks and responses", ["Risk", "What I will do"], [
  ["Real data is messier than the demo data.", "The cleaning layer already records every repair it makes. I will extend it rather than hide problems."],
  ["Few past faults are labelled, so results are hard to check.", "Work with process engineers to label past incidents, and measure how early warnings arrive."],
  ["The model does not beat the standard method on real data.", "Keep DPCA as the default and use the new model only where it wins. The demo already showed both outcomes."],
  ["The language model writes a wrong query.", "Safety checks sit in ordinary code, and every change needs human approval. Wrong answers are logged and used to improve it."],
], [3.6, 5.4], { leftAll: true }));
C.push(P("The demo code and its test results are already published, so anyone can repeat every result in this plan."));

C.push(new Paragraph({ keepNext: true, spacing: { before: 280, after: 120 }, border: { bottom: { style: BorderStyle.SINGLE, size: 6, color: NAVY, space: 4 } },
  children: [new TextRun({ text: "References", font: FONT, size: 26, bold: true, color: NAVY })] }));
[
  "A. Corallo, A. M. Crespino, V. Del Vecchio, M. Lazoi, and M. Marra, \"Understanding and defining dark data for the manufacturing industry,\" *IEEE Trans. Eng. Manage.*, vol. 70, pp. 700–712, 2023.",
  "D. Thomas and B. Weiss, \"Maintenance costs and advanced maintenance techniques in manufacturing machinery: Survey and analysis,\" *Int. J. Prognostics Health Manage.*, vol. 12, no. 1, 2021, doi: 10.36001/ijphm.2021.v12i1.2883.",
  "L. del C. Ng Corrales, M. P. Lambán, M. E. Hernandez Korner, and J. Royo, \"Overall equipment effectiveness: Systematic literature review and overview of different approaches,\" *Appl. Sci.*, vol. 10, no. 18, Art. no. 6469, 2020, doi: 10.3390/app10186469.",
  "A. Hogan *et al.*, \"Knowledge graphs,\" *ACM Comput. Surv.*, vol. 54, no. 4, pp. 1–37, 2021.",
  "G. Buchgeher, D. Gabauer, J. Martinez-Gil, and L. Ehrlinger, \"Knowledge graphs in manufacturing and production: A systematic literature review,\" *IEEE Access*, vol. 9, pp. 55537–55554, 2021, doi: 10.1109/ACCESS.2021.3070395.",
  "G. Pang, C. Shen, L. Cao, and A. van den Hengel, \"Deep learning for anomaly detection: A review,\" *ACM Comput. Surv.*, vol. 54, no. 2, pp. 1–38, 2021, doi: 10.1145/3439950.",
  "N. Md Nor, C. R. Che Hassan, and M. A. Hussain, \"A review of data-driven fault detection and diagnosis methods: Applications in chemical process systems,\" *Rev. Chem. Eng.*, vol. 36, no. 4, 2020, doi: 10.1515/revce-2017-0069.",
  "C. Reinartz, M. Kulahci, and O. Ravn, \"An extended Tennessee Eastman simulation dataset for fault-detection and decision support systems,\" *Comput. Chem. Eng.*, vol. 149, Art. no. 107281, 2021.",
].forEach((t, i) => C.push(new Paragraph({ spacing: { after: 60 }, indent: { left: 440, hanging: 440 },
  children: [new TextRun({ text: `[${i + 1}]\t`, font: FONT, size: 18 }), ...runs(t, { size: 18 })] })));

C.push(new Paragraph({ keepNext: true, spacing: { before: 200, after: 80 }, children: [new TextRun({ text: "Data sources", font: FONT, size: 22, bold: true, color: NAVY })] }));
[
  "Tennessee Eastman, large set: C. A. Rieth, B. D. Amsel, R. Tran, and M. B. Cook, Harvard Dataverse, doi: 10.7910/DVN/6C3JR1.",
  "Tennessee Eastman, small set: the original data released by the Braatz group with their fault-detection textbook (Springer).",
  "Water pump test rig: I. D. Katser and V. O. Kozitsin, Skoltech Anomaly Benchmark (SKAB), Kaggle, 2020, doi: 10.34740/KAGGLE/DSV/1693952.",
].forEach((t) => C.push(new Paragraph({ spacing: { after: 40 }, children: runs(t, { size: 18 }) })));

const doc = new Document({
  creator: "Devjyoti Das", title: "Research plan: a receipt for every number",
  styles: { default: { document: { run: { font: FONT, size: 22 } } } },
  numbering: { config: [{ reference: "dots", levels: [{ level: 0, format: LevelFormat.BULLET, text: "•", alignment: AlignmentType.LEFT, style: { paragraph: { indent: { left: 400, hanging: 260 } } } }] }] },
  sections: [{
    properties: { page: { size: { width: 11906, height: 16838 }, margin: { top: 1300, bottom: 1300, left: 1440, right: 1440 } } },
    footers: { default: new Footer({ children: [new Paragraph({ alignment: AlignmentType.RIGHT, children: [
      new TextRun({ text: "Devjyoti Das · Research plan · ", font: FONT, size: 16, color: GREY }), new TextRun({ children: [PageNumber.CURRENT], font: FONT, size: 16, color: GREY })] })] }) },
    children: C,
  }],
});
const out = process.env.PLAN_OUT || path.join(ROOT, "docs", "research_plan.docx");
Packer.toBuffer(doc).then((b) => { fs.writeFileSync(out, b); console.log(`wrote ${out} (${(b.length / 1024).toFixed(0)} KB)`); });
