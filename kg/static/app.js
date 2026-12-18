// Small vanilla-JS front end for the REST API. No build step, no framework.
const $ = (s) => document.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

async function api(path, opts = {}) {
  const r = await fetch(path, { headers: { "Content-Type": "application/json" }, ...opts });
  const body = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(body.detail || r.statusText);
  return body;
}

// ---------------------------------------------------------------- assets
async function loadLines() {
  const lines = await api("/lines");
  $("#line").innerHTML = lines.map((l) => `<option value="${l.id}">${esc(l.name)}</option>`).join("");
  $("#line").value = "L1";
  loadTree();
}

async function loadTree() {
  const data = await api(`/lines/${$("#line").value}/assets?as_of=${$("#asof").value}`);
  $("#tree").innerHTML = `<div class="hint">${data.machine_count} machines · ${data.sensor_count} sensors on ${data.as_of}</div>` +
    data.cells.map((c) => `
      <div class="cell"><b>${esc(c.id)} · ${esc(c.name)}</b>
        ${c.machines.map((m) => `
          <div class="mach" data-id="${m.id}">
            <div><b>${esc(m.id)}</b> ${esc(m.name)} <span class="t">${esc(m.type)}</span>
              ${m.tools.map((t) => `<span class="tool">${esc(t)}</span>`).join("")}</div>
            <div class="sens">${m.sensors.slice(0, 14).map((s) =>
              `<span class="${/-2$/.test(s.id) ? "new" : ""}" title="${esc(s.name)} · on ${esc(s.on)}">${esc(s.id.replace(m.id + "-", ""))}</span>`).join("")}
              ${m.sensors.length > 14 ? `<span>+${m.sensors.length - 14}</span>` : ""}</div>
          </div>`).join("")}
      </div>`).join("");
  document.querySelectorAll(".mach").forEach((el) => el.addEventListener("click", () => {
    const id = el.dataset.id;
    $("#kpi").value = id.startsWith("P-") && id.endsWith("01") ? `${id}.HEALTH` :
      id.startsWith("H-") || id.startsWith("F-") ? `${id}.FTC` : id.startsWith("R-") ? `${id}.AVAIL` : `${id}.OEE`;
    trace();
  }));
}

// --------------------------------------------------------------- lineage
const COLORS = { KPI: "#0b6bcb", Sensor: "#13834a", Parameter: "#7a4fd0", DataSource: "#b25e00" };

async function trace() {
  const id = $("#kpi").value.trim().toUpperCase();
  let data;
  try { data = await api(`/kpis/${encodeURIComponent(id)}/lineage?as_of=${$("#asof").value}`); }
  catch (e) { $("#lsum").textContent = e.message; $("#lgraph").innerHTML = ""; $("#prov").innerHTML = ""; return; }
  const s = data.summary;
  $("#lsum").innerHTML = `<b>${esc(data.kpi.name)}</b> = <code>${esc(data.kpi.formula)}</code><br>` +
    `${s.upstream_kpis} upstream KPIs · ${s.sensors} sensors · ${s.parameters} parameters · ` +
    `${s.source_systems.length} source systems · as of ${data.as_of}`;
  drawLineage(data);
  const v = data.latest_value;
  $("#prov").innerHTML = v ? `<div class="prov"><b>Layer 3 · latest value</b> ${esc(v.id)} = <b>${v.value}</b>
    <span class="st ${v.quality === "ok" ? "answered" : "pending"}">${esc(v.quality)}</span>
    · run ${v.runs.map((r) => `<code>${esc(r.id)}</code>`).join(", ")}
    ${v.cleaned.map((c) => `<div class="layer"><b>Layer 2 · ${esc(c.id)}</b><br>
      ${c.strokes_raw != null ? `<span class="hint">${c.strokes_raw} strokes in → ${c.strokes_clean} out ·
        ${c.duplicates_removed ?? 0} duplicates · ${c.spikes_repaired ?? 0} spikes repaired ·
        ${c.strokes_dropped ?? 0} dropped · ${c.die_temp_imputed ?? 0} die temps imputed</span>` : `<span class="hint">${esc(c.method)}</span>`}
      <table><tr><th>Layer 1 raw record</th><th>Sensor</th><th>Source</th><th>Samples</th><th>Missing</th><th>SHA-256</th></tr>
      ${c.raw.map((r) => `<tr><td>${esc(r.id.replace("RAW-", ""))}</td><td>${esc(r.sensor)}</td><td>${esc(r.source)}</td>
        <td>${r.samples.toLocaleString()}</td><td>${r.missing}</td><td><code>${esc(r.sha256.slice(0, 10))}…</code></td></tr>`).join("")}
      </table></div>`).join("")}</div>` : `<div class="prov">No values yet for this KPI.</div>`;
}

function drawLineage(data) {
  const svg = $("#lgraph");
  const depth = { [data.kpi.id]: 0 };
  let changed = true;
  while (changed) {                       // longest-path depth from the target KPI
    changed = false;
    for (const e of data.edges) {
      const d = (depth[e.source] ?? -1) + 1;
      if (depth[e.source] !== undefined && (depth[e.target] ?? -1) < d) { depth[e.target] = d; changed = true; }
    }
  }
  const byId = Object.fromEntries(data.nodes.map((n) => [n.id, n]));
  const maxD = Math.max(...Object.values(depth));
  const cols = Array.from({ length: maxD + 2 }, () => []);
  for (const [id, d] of Object.entries(depth)) cols[d].push(id);
  const sources = [...new Set(data.nodes.map((n) => n.source).filter(Boolean))].sort();
  cols[maxD + 1] = sources.map((s) => "src:" + s);
  cols.forEach((c) => c.sort());

  const W = svg.clientWidth || 600, rowH = 19, pad = 14;
  const H = Math.max(260, Math.max(...cols.map((c) => c.length)) * rowH + 2 * pad);
  svg.setAttribute("viewBox", `0 0 ${W} ${H}`); svg.style.height = H + "px";
  const colW = (W - 2 * pad) / cols.length;
  const pos = {};
  cols.forEach((c, i) => c.forEach((id, j) => {
    const off = (H - c.length * rowH) / 2;
    pos[id] = { x: pad + i * colW, y: off + j * rowH + rowH / 2 };
  }));
  const link = (a, b) => `<path class="edge" d="M${a.x + colW - 18},${a.y} C${a.x + colW},${a.y} ${b.x - 8},${b.y} ${b.x},${b.y}"/>`;
  let out = "";
  for (const e of data.edges) if (pos[e.source] && pos[e.target]) out += link(pos[e.source], pos[e.target]);
  for (const n of data.nodes) if (n.source && pos[n.id]) out += link(pos[n.id], pos["src:" + n.source]);
  const maxChars = Math.max(8, Math.floor((colW - 24) / 6));
  for (const [id, p] of Object.entries(pos)) {
    const isSrc = id.startsWith("src:");
    const type = isSrc ? "DataSource" : byId[id]?.type || "KPI";
    const label = isSrc ? id.slice(4) : id;
    const txt = label.length > maxChars ? label.slice(0, maxChars - 1) + "…" : label;
    out += `<g><title>${esc(isSrc ? label : (byId[id]?.name || id) + (byId[id]?.asset ? " · on " + byId[id].asset : ""))}</title>
      <circle cx="${p.x + 5}" cy="${p.y}" r="4.5" fill="${COLORS[type]}"/>
      <text x="${p.x + 13}" y="${p.y + 4}">${esc(txt)}</text></g>`;
  }
  const legend = Object.entries(COLORS).map(([k, c], i) =>
    `<circle cx="${pad + 5 + i * 92}" cy="${H - 6}" r="4" fill="${c}"/><text x="${pad + 13 + i * 92}" y="${H - 2}">${k}</text>`).join("");
  svg.innerHTML = out + legend;
}

// ------------------------------------------------------------- assistant
const EXAMPLES = [
  "Which machine has the lowest OEE?",
  "Which machines are on line 2 on 2026-12-01?",
  "Which die is installed in P-101 on 2026-12-04?",
  "How was P-201's data cleaned on 2026-12-09?",
  "Where does the health of P-101 come from on 2026-12-02?",
  "Move R-102 to C1B from 2026-12-14",
  "Retire sensor P-201-HYD from 2026-12-14",
];

function table(rows) {
  if (!rows?.length) return `<div class="hint">No rows.</div>`;
  const cols = Object.keys(rows[0]);
  return `<table><tr>${cols.map((c) => `<th>${esc(c)}</th>`).join("")}</tr>${rows.slice(0, 25).map((r) =>
    `<tr>${cols.map((c) => `<td>${esc(typeof r[c] === "object" ? JSON.stringify(r[c]) : r[c])}</td>`).join("")}</tr>`).join("")}</table>` +
    (rows.length > 25 ? `<div class="hint">${rows.length - 25} more rows</div>` : "");
}

async function ask(q) {
  $("#q").value = q;
  $("#answer").innerHTML = `<div class="hint">Thinking…</div>`;
  try {
    const r = await api("/assistant/ask", { method: "POST", body: JSON.stringify({ question: q, user: "operator" }) });
    let html = `<div><span class="st ${r.status}">${r.status.replace("_", " ").toUpperCase()}</span>
      <span class="hint">${esc(r.translator || "")} · classified as ${esc(r.classified_as || "-")}</span></div>`;
    if (r.explanation) html += `<div class="hint">${esc(r.explanation)}</div>`;
    if (r.cypher) html += `<pre>${esc(r.cypher)}\nparams: ${esc(JSON.stringify(r.params))}</pre>`;
    if (r.status === "answered") html += table(r.rows);
    if (r.status === "pending_approval") html += `<div class="hint"><b>${esc(r.change_request)}</b> · dry run: ${esc(JSON.stringify(r.impact))}. ${esc(r.message)}</div>`;
    if (["blocked", "error", "unsupported"].includes(r.status)) html += `<div class="hint">${esc(r.message)}</div>`;
    $("#answer").innerHTML = html;
    loadCRs();
  } catch (e) { $("#answer").innerHTML = `<div class="st error">${esc(e.message)}</div>`; }
}

async function loadCRs() {
  const all = await api("/change-requests");
  $("#crs").innerHTML = all.length ? all.slice(0, 8).map((c) => `
    <div class="cr"><span class="st ${c.status}">${c.status.toUpperCase()}</span> <b>${esc(c.id)}</b> · ${esc(c.question)}
      <div class="hint">${esc(c.explanation)} · impact ${esc(JSON.stringify(c.impact))}
      ${c.reviewed_by ? ` · reviewed by ${esc(c.reviewed_by)}` : ""}</div>
      ${c.status === "pending" ? `<div class="row"><button data-a="approve" data-id="${c.id}">Approve</button>
        <button class="danger" data-a="reject" data-id="${c.id}">Reject</button></div>` : ""}
    </div>`).join("") : `<div class="hint">Nothing waiting. Ask for a change (e.g. "Move M-205 to C2A") to create one.</div>`;
  document.querySelectorAll(".cr button").forEach((b) => b.addEventListener("click", async () => {
    try {
      await api(`/change-requests/${b.dataset.id}/${b.dataset.a}`, { method: "POST",
        body: JSON.stringify({ reviewer: $("#reviewer").value, note: "via UI" }) });
    } catch (e) { alert(e.message); }
    loadCRs(); loadTree();
  }));
}

$("#examples").innerHTML = EXAMPLES.map((e) => `<button type="button">${esc(e)}</button>`).join("");
document.querySelectorAll("#examples button").forEach((b) => b.addEventListener("click", () => ask(b.textContent)));
$("#askf").addEventListener("submit", (e) => { e.preventDefault(); if ($("#q").value.trim()) ask($("#q").value.trim()); });
$("#line").addEventListener("change", loadTree);
$("#asof").addEventListener("change", () => { loadTree(); trace(); });
$("#go").addEventListener("click", trace);
api("/assistant/info").then((i) => { $("#mode").textContent = "translator: " + i.translator; }).catch(() => {});
loadLines(); trace(); loadCRs();
