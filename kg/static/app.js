// Plain front end for the REST API. No framework, no build step.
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
  const d = await api(`/lines/${$("#line").value}/assets?as_of=${$("#asof").value}`);
  $("#tree").innerHTML = `<p class="small">${d.machine_count} machines and ${d.sensor_count} sensors on ${d.as_of}</p><ul>` +
    d.cells.map((c) => `<li>${esc(c.id)} ${esc(c.name)}<ul>` +
      c.machines.map((m) => `<li><span class="mach" data-id="${m.id}">${esc(m.id)}</span> ${esc(m.name)}` +
        (m.tools.length ? `, die ${m.tools.map(esc).join(", ")}` : "") +
        `<br><span class="small">sensors: ${m.sensors.map((s) => esc(s.id.replace(m.id + "-", ""))).join(", ") || "none"}</span></li>`).join("") +
      `</ul></li>`).join("") + `</ul>`;
  document.querySelectorAll(".mach").forEach((el) => el.addEventListener("click", () => {
    const id = el.dataset.id;
    $("#kpi").value = id.startsWith("P-") && id.endsWith("01") ? `${id}.HEALTH` :
      id.startsWith("H-") || id.startsWith("F-") ? `${id}.FTC` : id.startsWith("R-") ? `${id}.AVAIL` : `${id}.OEE`;
    trace();
  }));
}

// --------------------------------------------------------------- lineage
async function trace() {
  const id = $("#kpi").value.trim().toUpperCase();
  let d;
  try { d = await api(`/kpis/${encodeURIComponent(id)}/lineage?as_of=${$("#asof").value}`); }
  catch (e) { $("#lineage").innerHTML = `<p class="bad">${esc(e.message)}</p>`; return; }

  const byId = Object.fromEntries(d.nodes.map((n) => [n.id, n]));
  const kids = {};
  for (const e of d.edges) (kids[e.source] ||= []).push(e.target);
  const item = (nid, seen) => {
    const n = byId[nid] || { id: nid, type: "KPI" };
    let label = `${esc(nid)} <span class="small">(${esc(n.type)}${n.asset ? ", on " + esc(n.asset) : ""}${n.source ? ", from " + esc(n.source) : ""})</span>`;
    const ch = (kids[nid] || []).filter((k) => !seen.has(k));
    if (!ch.length) return `<li>${label}</li>`;
    const s = new Set([...seen, nid]);
    return `<li>${label}<ul>${ch.sort().map((k) => item(k, s)).join("")}</ul></li>`;
  };

  let html = `<p><b>${esc(d.kpi.name)}</b> = <code>${esc(d.kpi.formula)}</code></p>` +
    `<p class="small">Built from these inputs on ${esc(d.as_of)}:</p><ul>${(kids[d.kpi.id] || []).sort().map((k) => item(k, new Set([d.kpi.id]))).join("")}</ul>`;

  const v = d.latest_value;
  if (!v) { $("#lineage").innerHTML = html + `<p>No values yet for this KPI.</p>`; return; }
  html += `<p><b>Latest value:</b> ${esc(v.id)} = ${v.value} <span class="${v.quality === "ok" ? "ok" : "warn"}">(${esc(v.quality)})</span></p>`;
  for (const c of v.cleaned) {
    html += `<p class="small">Cleaned data ${esc(c.id)}: ` + (c.strokes_raw != null
      ? `${c.strokes_raw} strokes in, ${c.strokes_clean} out. Removed ${c.duplicates_removed ?? 0} duplicates, repaired ${c.spikes_repaired ?? 0} spikes, dropped ${c.strokes_dropped ?? 0} strokes, filled ${c.die_temp_imputed ?? 0} die temperatures.`
      : esc(c.method)) + `</p>`;
    html += `<table><tr><th>Raw file</th><th>Sensor</th><th>Source</th><th>Samples</th><th>Missing</th><th>SHA-256</th></tr>` +
      c.raw.map((r) => `<tr><td>${esc(r.id.replace("RAW-", ""))}</td><td>${esc(r.sensor)}</td><td>${esc(r.source)}</td>` +
        `<td>${r.samples.toLocaleString()}</td><td>${r.missing}</td><td><code>${esc(r.sha256.slice(0, 10))}</code></td></tr>`).join("") + `</table>`;
  }
  $("#lineage").innerHTML = html;
}

// ------------------------------------------------------------- assistant
const EXAMPLES = [
  "Which machine has the lowest OEE?",
  "Which machines are on line 2 on 2026-12-01?",
  "Which die is installed in P-101 on 2026-12-04?",
  "How was P-201's data cleaned on 2026-12-09?",
  "Move R-102 to C1B from 2026-12-14",
  "Retire sensor P-201-HYD from 2026-12-14",
];
const CLS = { answered: "ok", applied: "ok", pending_approval: "warn", pending: "warn" };

function table(rows) {
  if (!rows?.length) return `<p class="small">No rows.</p>`;
  const cols = Object.keys(rows[0]);
  return `<table><tr>${cols.map((c) => `<th>${esc(c)}</th>`).join("")}</tr>` +
    rows.slice(0, 25).map((r) => `<tr>${cols.map((c) => `<td>${esc(typeof r[c] === "object" ? JSON.stringify(r[c]) : r[c])}</td>`).join("")}</tr>`).join("") +
    `</table>` + (rows.length > 25 ? `<p class="small">${rows.length - 25} more rows</p>` : "");
}

async function ask(q) {
  $("#q").value = q;
  $("#answer").innerHTML = `<p class="small">Working...</p>`;
  try {
    const r = await api("/assistant/ask", { method: "POST", body: JSON.stringify({ question: q, user: "operator" }) });
    let html = `<p>Result: <b class="${CLS[r.status] || "bad"}">${esc(r.status.replace("_", " "))}</b></p>`;
    if (r.explanation) html += `<p class="small">${esc(r.explanation)}</p>`;
    if (r.cypher) html += `<pre>${esc(r.cypher)}\nparams: ${esc(JSON.stringify(r.params))}</pre>`;
    if (r.status === "answered") html += table(r.rows);
    if (r.status === "pending_approval") html += `<p>Saved as ${esc(r.change_request)}. Dry run: ${esc(JSON.stringify(r.impact))}. ${esc(r.message)}</p>`;
    if (["blocked", "error", "unsupported"].includes(r.status)) html += `<p>${esc(r.message)}</p>`;
    $("#answer").innerHTML = html;
    loadCRs();
  } catch (e) { $("#answer").innerHTML = `<p class="bad">${esc(e.message)}</p>`; }
}

async function loadCRs() {
  const all = await api("/change-requests");
  $("#crs").innerHTML = all.length ? all.slice(0, 8).map((c) => `
    <div class="cr"><b>${esc(c.id)}</b> <span class="${CLS[c.status] || "bad"}">${esc(c.status)}</span>: ${esc(c.question)}
      <br><span class="small">${esc(String(c.explanation ?? "").replace(/\.$/, ""))}. Would change: ${esc(JSON.stringify(c.impact))}${c.reviewed_by ? `. Reviewed by ${esc(c.reviewed_by)}` : ""}</span>
      ${c.status === "pending" ? `<br><button data-a="approve" data-id="${c.id}">Approve</button> <button data-a="reject" data-id="${c.id}">Reject</button>` : ""}
    </div>`).join("") : `<p class="small">Nothing waiting.</p>`;
  document.querySelectorAll(".cr button").forEach((b) => b.addEventListener("click", async () => {
    try {
      await api(`/change-requests/${b.dataset.id}/${b.dataset.a}`, { method: "POST",
        body: JSON.stringify({ reviewer: $("#reviewer").value, note: "via UI" }) });
    } catch (e) { alert(e.message); }
    loadCRs(); loadTree();
  }));
}

$("#examples").innerHTML = EXAMPLES.map((e) => `<li><a>${esc(e)}</a></li>`).join("");
document.querySelectorAll("#examples a").forEach((a) => a.addEventListener("click", () => ask(a.textContent)));
$("#askf").addEventListener("submit", (e) => { e.preventDefault(); if ($("#q").value.trim()) ask($("#q").value.trim()); });
$("#line").addEventListener("change", loadTree);
$("#asof").addEventListener("change", () => { loadTree(); trace(); });
$("#go").addEventListener("click", trace);
api("/assistant/info").then((i) => { $("#mode").textContent = "(translator: " + i.translator + ")"; }).catch(() => {});
loadLines(); trace(); loadCRs();
const q0 = new URLSearchParams(location.search).get("q");   // e.g. /?q=Which machine has the lowest OEE?
if (q0) ask(q0);
