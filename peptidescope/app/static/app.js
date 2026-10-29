"use strict";

const $ = (s) => document.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const md = (text) => DOMPurify.sanitize(marked.parse(text || ""));

const EXAMPLES = [
  { label: "Worked example", seq: "MKTLLLTLVVVTIVCLDLGY" },
  { label: "Magainin 2", seq: "GIGKFLHSAKKFGKAFVGEIMNS" },
  { label: "Melittin", seq: "GIGAVLKVLTTGLPALISWIKRKRQQ" },
  { label: "Insulin B chain", seq: "FVNQHLCGSHLVEALYLVCGERGFFYTPKT" },
];

const EXPERIMENTAL = new Set(["EXP", "IDA", "IPI", "IMP", "IGI", "IEP", "HTP", "HDA", "HMP", "HGI", "HEP"]);
const codeClass = (ev) => {
  const c = (ev || "").split(":")[0];
  if (EXPERIMENTAL.has(c)) return "exp";
  if (c === "IEA") return "iea";
  return "cur";
};

let state = { user: null, resultId: null, busy: false, data: {} };

// ---------- API helpers ----------
async function api(path, opts = {}) {
  const res = await fetch(path, { headers: { "Content-Type": "application/json" }, credentials: "same-origin", ...opts });
  // A failed sign-in is also a 401: let its real message ("Wrong username or password.") through.
  if (res.status === 401 && path !== "/api/login") { showLogin(); throw new Error("Please sign in."); }
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(body.detail || `Request failed (${res.status})`);
  return body;
}

async function stream(path, payload, onEvent) {
  const res = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload), credentials: "same-origin" });
  if (res.status === 401) { showLogin(); throw new Error("Please sign in."); }
  if (!res.ok) { const b = await res.json().catch(() => ({})); throw new Error(b.detail || `Request failed (${res.status})`); }
  const reader = res.body.getReader();
  const dec = new TextDecoder();
  let buf = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += dec.decode(value, { stream: true });
    let i;
    while ((i = buf.indexOf("\n\n")) >= 0) {
      const block = buf.slice(0, i); buf = buf.slice(i + 2);
      const ev = /^event: (.*)$/m.exec(block)?.[1];
      const data = /^data: (.*)$/m.exec(block)?.[1];
      if (ev) onEvent(ev, data ? JSON.parse(data) : {});
    }
  }
}

// ---------- auth ----------
function showLogin() { $("#app").hidden = true; $("#login").hidden = false; $("#lu").focus(); }
async function boot() {
  try {
    state.user = await api("/api/me");
    $("#login").hidden = true; $("#app").hidden = false;
    $("#who").textContent = state.user.name + (state.user.role === "admin" ? " · admin" : "");
    $("#logout").hidden = !state.user.auth_enabled;
    refreshStatus(); loadHistory();
    if (typeof route === "function") route();   // kg.js: annotate view or knowledge-graph explorer
  } catch { /* showLogin already called */ }
}
$("#login-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  $("#login-error").hidden = true;
  try {
    await api("/api/login", { method: "POST", body: JSON.stringify({ username: $("#lu").value, password: $("#lp").value }) });
    $("#lp").value = ""; boot();
  } catch (err) { $("#login-error").textContent = err.message; $("#login-error").hidden = false; }
});
$("#logout").addEventListener("click", async () => { await api("/api/logout", { method: "POST" }); showLogin(); });

// ---------- status ----------
async function refreshStatus() {
  try {
    const h = await api("/api/health");
    const r = h.retriever, k = h.knowledge_graph, l = h.llm;
    const dot = (ok, wait) => `<i class="${ok ? "ok" : wait ? "wait" : "bad"}"></i>`;
    $("#status").innerHTML =
      `<span title="${esc(r.error || "")}">${dot(r.ready, !r.error)}Encoder ${r.ready ? (r.finetuned ? "fine-tuned" : "pretrained (stand-in)") + ` · ${r.vectors.toLocaleString()} vectors` : r.error ? "error" : "loading…"}</span>` +
      `<span title="${esc(k.error || "")}">${dot(k.ready)}Knowledge graph</span>` +
      `<span title="${esc(l.error || "")}">${dot(l.ok)}LLM · ${esc(l.provider)} · ${esc(l.model)}</span>`;
    $("#llm-name").textContent = `${l.provider} · ${l.model}`;
    if (!r.ready && !r.error) setTimeout(refreshStatus, 4000);
  } catch { /* ignore */ }
}

// ---------- history ----------
async function loadHistory() {
  const items = await api("/api/results").catch(() => []);
  const ul = $("#history");
  if (!items.length) { ul.innerHTML = `<li class="muted small">No runs yet.</li>`; return; }
  ul.innerHTML = items.map((r) => `<li><button data-id="${r.id}" ${r.id === state.resultId ? 'aria-current="true"' : ""}>
      <span class="seq">${esc(r.sequence)}</span>
      <span class="muted small">${new Date(r.created * 1000).toLocaleString()} · ${r.sequence.length} aa</span></button></li>`).join("");
}
$("#history").addEventListener("click", async (e) => {
  const b = e.target.closest("button[data-id]"); if (!b || state.busy) return;
  const r = await api(`/api/results/${b.dataset.id}`);
  state.resultId = r.id;
  $("#seq").value = r.sequence; $("#question").value = r.question === DEFAULT_QUESTION ? "" : r.question || "";
  resetView();
  renderQuery(r.sequence);
  const ev = r.evidence;
  $("#skip-exact").checked = !!ev.skipped?.requested;
  banner(runNotes(ev));
  renderMatches(ev.matches.map((m) => ({ ...m })));
  renderGo(ev.terms);
  renderConsensus(ev.hierarchy);
  renderProteins(ev.matches);
  renderLit(ev.articles);
  renderKegg(ev.kegg);
  ["matches", "go_terms", "evidence", "llm"].forEach((s) => setStage(s, "done"));
  $("#answer").innerHTML = md(r.answer);
  state.answer = r.answer; $("#continue").hidden = !ev.truncated;
  $("#run-meta").textContent = `${new Date(r.created * 1000).toLocaleString()} · ${ev.finetuned ? "fine-tuned encoder" : "pretrained encoder"}`;
  renderChat(r.chat);
  $("#chat").hidden = false;
  api(`/api/results/${r.id}/prompt`).then((p) => ($("#prompt").textContent = p.prompt)).catch(() => {});
  state.saved = true;
  if (tabOpen("search")) searchIfNeeded();
  loadHistory();
});

// ---------- rendering ----------
function setStage(name, cls) {
  const li = document.querySelector(`#stages li[data-stage="${name}"]`);
  if (li) li.className = cls;
}
function banner(msg, isError) {
  const b = $("#banner"); b.hidden = !msg; b.className = "banner" + (isError ? " error" : ""); b.textContent = msg || "";
}
function resetView() {
  document.querySelectorAll("#stages li").forEach((li) => (li.className = ""));
  banner("");
  $("#answer").innerHTML = ""; $("#run-meta").textContent = ""; $("#continue").hidden = true;
  renderQuery("");
  $("#go-table tbody").innerHTML = ""; $("#prot-table tbody").innerHTML = ""; $("#lit-list").innerHTML = "";
  $("#n-go").textContent = $("#n-prot").textContent = $("#n-lit").textContent = "";
  renderKegg(null);
  renderConsensus(null);
  $("#chat").hidden = true; $("#chat-log").innerHTML = "";
  $("#prompt").textContent = "";
  state.data = {}; state.note = "";
  state.saved = false;
  resetSearch();
  renderSummary();
}

const uniprot = (id) => `<a class="acc" href="https://www.uniprot.org/uniprotkb/${esc(id)}" target="_blank" rel="noopener">${esc(id)}</a>`;
const quickgo = (id) => `<a class="goid" href="https://www.ebi.ac.uk/QuickGO/term/${esc(id)}" target="_blank" rel="noopener">${esc(id)}</a>`;

// Banner text for a run: the distant-neighbour warning (pipeline.closeness) and the skipped exact matches
const runNotes = (d) => [d.closeness?.message, skippedNote(d.skipped)].filter(Boolean).join(" ");

function skippedNote(s) {
  if (!s?.requested) return "";
  if (!s.available) return "Skip exact matches is unavailable here (sequence fingerprints not built), so nothing was skipped.";
  const n = s.ids.length;
  if (!n) return "Skip exact matches: no Swiss-Prot entry has this exact sequence, so nothing was skipped.";
  const shown = s.ids.slice(0, 8).join(", ") + (n > 8 ? ` and ${n - 8} more` : "");
  return `Skipped ${n} Swiss-Prot ${n === 1 ? "entry" : "entries"} with this exact sequence: ${shown}.`;
}

// The query as residues, coloured by chemistry (Clustal X classes), charge, or hydropathy (Kyte-Doolittle):
// lettered blocks of ten up to SHOW_LETTERS residues, a barcode with position ticks beyond that. Hover a residue
// for its name and position; click a legend entry to pick out that class. The colouring is remembered per browser.
const RES = { A: "hyd", V: "hyd", L: "hyd", I: "hyd", M: "hyd", F: "hyd", W: "hyd", K: "pos", R: "pos", D: "neg", E: "neg",
  S: "pol", T: "pol", N: "pol", Q: "pol", G: "gly", P: "pro", H: "aro", Y: "aro", C: "cys" };
const RES_NAME = { hyd: "hydrophobic", pos: "positive", neg: "negative", pol: "polar", gly: "glycine", pro: "proline",
  aro: "aromatic (H, Y)", cys: "cysteine", unk: "other" };
const CHARGE_NAME = { pos: "positive (K, R)", neg: "negative (D, E)", neu: "uncharged" };
const AA = { A: "alanine", R: "arginine", N: "asparagine", D: "aspartate", C: "cysteine", Q: "glutamine", E: "glutamate",
  G: "glycine", H: "histidine", I: "isoleucine", L: "leucine", K: "lysine", M: "methionine", F: "phenylalanine",
  P: "proline", S: "serine", T: "threonine", W: "tryptophan", Y: "tyrosine", V: "valine" };
const KD = { I: 4.5, V: 4.2, L: 3.8, F: 2.8, C: 2.5, M: 1.9, A: 1.8, G: -0.4, T: -0.7, S: -0.8, W: -0.9, Y: -1.3,
  P: -1.6, H: -3.2, E: -3.5, Q: -3.5, D: -3.5, N: -3.5, K: -3.9, R: -4.5 };
const SCHEMES = { chem: "Chemistry", charge: "Charge", hydro: "Hydropathy" };
const SHOW_LETTERS = 160;
const DEFAULT_QUESTION = "What functional annotation is most strongly supported for this peptide?";   // prompt.DEFAULT_QUESTION
let resScheme = "chem";
try { if (SCHEMES[localStorage.getItem("residues")]) resScheme = localStorage.getItem("residues"); } catch { /* default */ }

function resClass(c) {
  if (resScheme === "charge") return c === "K" || c === "R" ? "pos" : c === "D" || c === "E" ? "neg" : "neu";
  if (resScheme === "hydro") return "kd";
  return RES[c] || "unk";
}
// hydropathy colour: blue (hydrophilic) through grey to orange (hydrophobic), from theme tokens
const kdColour = (c) => KD[c] == null ? "var(--r-unk)"
  : `color-mix(in oklab, var(${KD[c] < 0 ? "--kd-lo" : "--kd-hi"}) ${Math.round((Math.abs(KD[c]) / 4.5) * 100)}%, var(--kd-mid))`;
function residue(c, i, letter) {
  const k = resClass(c);
  const style = k === "kd" ? ` style="--c:${kdColour(c)}"` : "";
  const title = `${c}${i + 1} ${AA[c] || "unknown residue"}${RES[c] ? `, ${RES_NAME[RES[c]]}` : ""}${KD[c] != null ? `, hydropathy ${KD[c]}` : ""}`;
  return letter ? `<i class="r ${k}"${style} title="${title}">${esc(c)}</i>` : `<i class="${k}"${style} title="${title}"></i>`;
}

function renderQuery(seq, fresh = true) {
  const el = $("#residues");
  state.seq = seq;
  el.dataset.scheme = resScheme;
  delete el.dataset.focus;
  if (!seq) {
    el.innerHTML = `<p class="muted small residues-empty">Paste a sequence and choose Annotate. Its residues appear here, coloured by chemistry.</p>`;
    return;
  }
  const chem = {}; [...seq].forEach((c) => { const k = RES[c] || "unk"; chem[k] = (chem[k] || 0) + 1; });
  const n = {}; [...seq].forEach((c) => { const k = resClass(c); n[k] = (n[k] || 0) + 1; });
  const charge = (chem.pos || 0) - (chem.neg || 0);
  const kd = [...seq].filter((c) => KD[c] != null);
  const gravy = kd.length ? kd.reduce((s, c) => s + KD[c], 0) / kd.length : 0;
  let body;
  if (seq.length <= SHOW_LETTERS) {
    const blocks = [];
    for (let i = 0; i < seq.length; i += 10) {
      blocks.push(`<span class="blk" style="--i:${i / 10}" data-pos="${Math.min(i + 10, seq.length)}">` +
        [...seq.slice(i, i + 10)].map((c, j) => residue(c, i + j, true)).join("") + "</span>");
    }
    body = `<div class="blocks" aria-label="${esc(seq)}">${blocks.join("")}</div>`;
  } else {
    const step = [100, 250, 500, 1000, 2500].find((s) => seq.length / s <= 10) || 5000;
    const ticks = [];
    for (let p = step; p < seq.length; p += step) ticks.push(`<span style="left:${(p / seq.length) * 100}%">${p}</span>`);
    body = `<div class="barcode" role="img" aria-label="${seq.length} residues coloured by ${SCHEMES[resScheme].toLowerCase()}">${[...seq].map((c, i) => residue(c, i, false)).join("")}</div>
      <div class="ticks" aria-hidden="true">${ticks.join("")}</div>`;
  }
  const names = resScheme === "charge" ? CHARGE_NAME : RES_NAME;
  const legend = resScheme === "hydro"
    ? `<div class="kd-scale" aria-hidden="true"><span>hydrophilic</span><i></i><span>hydrophobic</span></div>`
    : `<ul class="residue-legend">${Object.keys(names).filter((k) => n[k]).map((k) =>
        `<li><button type="button" class="${k}" data-k="${k}" aria-pressed="false" title="Pick out the ${names[k]} residues"><i></i>${names[k]} ${n[k]}</button></li>`).join("")}</ul>`;
  const seg = `<div class="seg" role="group" aria-label="Colour residues by">${Object.entries(SCHEMES).map(([k, v]) =>
    `<button type="button" data-scheme="${k}" aria-pressed="${k === resScheme}">${v}</button>`).join("")}</div>`;
  el.classList.toggle("reveal", fresh);
  el.innerHTML = body +
    `<div class="residue-row"><p class="residue-facts"><span><b>${seq.length.toLocaleString()}</b>residues</span>
       <span title="Lys + Arg − Asp − Glu; ignores His and the termini">net charge ${charge > 0 ? "+" : ""}${charge}</span>
       <span>${Math.round((100 * (chem.hyd || 0)) / seq.length)}% hydrophobic</span>
       <span title="GRAVY: the mean Kyte-Doolittle hydropathy; above 0 is hydrophobic overall">GRAVY ${gravy > 0 ? "+" : ""}${gravy.toFixed(2)}</span></p>
     ${seg}</div>${legend}`;
}
$("#residues").addEventListener("click", (e) => {
  const s = e.target.closest("button[data-scheme]");
  if (s) {
    resScheme = s.dataset.scheme;
    try { localStorage.setItem("residues", resScheme); } catch { /* this page only */ }
    renderQuery(state.seq, false);
    return;
  }
  const b = e.target.closest("button[data-k]");
  if (!b) return;
  const el = $("#residues");
  const k = el.dataset.focus === b.dataset.k ? "" : b.dataset.k;
  if (k) el.dataset.focus = k; else delete el.dataset.focus;
  el.querySelectorAll(".r, .barcode i").forEach((x) => x.classList.toggle("on", !!k && x.classList.contains(k)));
  el.querySelectorAll("button[data-k]").forEach((x) => x.setAttribute("aria-pressed", String(x.dataset.k === k)));
});

// At-a-glance chips from the evidence: the closest neighbour (coloured by the closeness thresholds), the consensus
// GO terms (by aspect), the top KEGG pathway and the papers. Each opens its evidence tab.
const ASPECT_NAME = { BP: "Biological process", MF: "Molecular function", CC: "Cellular component" };
function renderSummary() {
  const { matches = [], hierarchy, terms = [], kegg, articles } = state.data;
  const el = $("#summary");
  if (!matches.length) { el.hidden = true; el.innerHTML = ""; return; }
  const top = Math.max(...matches.map((m) => m.similarity));
  const level = top >= 0.9 ? "close" : top >= 0.85 ? "moderate" : "distant";
  const items = [`<button type="button" class="sum ${level}" data-open="proteins"><span>Closest neighbour</span><b>${top.toFixed(3)}</b></button>`];
  const go = hierarchy?.terms?.length ? hierarchy.terms.slice(0, 3).map((t) => [t, `${t.support}/${hierarchy.neighbours}`])
    : terms.slice(0, 2).map((t) => [t, `${t.support} neighbours`]);
  go.forEach(([t, n]) => items.push(`<button type="button" class="sum asp ${esc(t.namespace)}" data-open="go">
      <span>${ASPECT_NAME[t.namespace] || "GO term"}</span><b>${esc(t.name || t.go_id)}</b><em>${n}</em></button>`));
  if (kegg?.pathways?.length) {
    const p = kegg.pathways[0];
    items.push(`<button type="button" class="sum kegg" data-open="kegg"><span>KEGG pathway</span><b>${esc(p.name || p.map_id)}</b>
      <em>${kegg.total_pathways > 1 ? `+${kegg.total_pathways - 1} more` : ""}</em></button>`);
  }
  if (articles) items.push(`<button type="button" class="sum papers" data-open="lit"><span>KG papers</span><b>${articles.length} paper${articles.length === 1 ? "" : "s"}</b></button>`);
  el.innerHTML = items.join("");
  el.hidden = false;
}
$("#summary").addEventListener("click", (e) => {
  const b = e.target.closest("button[data-open]");
  if (!b) return;
  document.querySelector(`.tabs button[data-tab="${b.dataset.open}"]`)?.click();
  $(".evidence").scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
});

// Hovering a protein's chip lights up the same protein everywhere in the evidence tables
function lightChips(e, on) {
  const c = e.target.closest(".chip[data-acc]");
  if (!c) return;
  document.querySelectorAll(`.evidence .chip[data-acc="${CSS.escape(c.dataset.acc)}"]`).forEach((x) => x.classList.toggle("hl", on));
}
$(".evidence").addEventListener("mouseover", (e) => lightChips(e, true));
$(".evidence").addEventListener("mouseout", (e) => lightChips(e, false));

const kgLink = (type, id) => `<a class="kg-link" href="#kg/${type}/${esc(id)}" title="Open in the knowledge-graph explorer">graph</a>`;

function renderMatches(matches) { state.data.matches = matches; $("#n-prot").textContent = matches.length; }

// GO definition (go-basic.obo), two lines with the rest on hover; results saved before definitions have none
const goDef = (t) => t.definition ? `<div class="go-def" title="${esc(t.definition)}">${esc(t.definition)}</div>` : "";
function renderGo(terms) {
  state.data.terms = terms;
  const max = Math.max(1, ...terms.map((t) => t.support));
  const hier = terms.some((t) => t.propagated_support != null);   // runs saved before the GO hierarchy have none
  $("#go-table").classList.toggle("no-hier", !hier);
  $("#tab-go .hier-note").hidden = !hier;
  $("#n-go").textContent = terms.length;
  $("#go-table tbody").innerHTML = terms.map((t) => {
    const ev = t.evidence || {};
    const chips = t.supporting_proteins.map((p) => {
      const code = ev[p.uniprot_id];
      return `<span class="chip" data-acc="${esc(p.uniprot_id)}">${esc(p.uniprot_id)}${code ? ` <span class="code ${codeClass(code)}" title="${esc(code)}">${esc(code.split(":")[0])}</span>` : ""}</span>`;
    }).join("");
    const np = t.paper_count ?? (t.papers || []).length;
    return `<tr data-ns="${esc(t.namespace || "")}"><td>${quickgo(t.go_id)} ${kgLink("go", t.go_id)}<br><span>${esc(t.name || "")}</span>
      ${np ? `<span class="muted small" title="Papers linked to this term for its supporting proteins in the knowledge graph"> · ${np} paper${np === 1 ? "" : "s"}</span>` : ""}
      ${goDef(t)}</td>
      <td><span class="ns ${esc(t.namespace)}">${esc(t.namespace || "?")}</span></td>
      <td class="num"><div class="support"><span class="b ${esc(t.namespace)}" style="width:${(t.support / max) * 40}px"></span>${t.support}</div></td>
      <td class="num prop">${t.propagated_support > t.support ? `<b title="${t.propagated_support - t.support} more neighbour(s) carry a more specific term below it">${t.propagated_support}</b>` : t.propagated_support ?? ""}</td>
      <td class="num">${t.max_faiss_similarity.toFixed(3)}</td>
      <td><div class="chips">${chips}</div></td></tr>`;
  }).join("") || `<tr><td colspan="6" class="muted">No GO terms found for the retrieved neighbours.</td></tr>`;
  drawGraph();
}

// GO hierarchy: the most specific terms that a majority of the neighbours carry, directly or through a
// more specific term, each with its path from the root. Hidden without the hierarchy layer.
// root first; a term linked to the one before it by part_of (or replacing it) says so after its name
const REL = { PART_OF: "part of ↑", REPLACED_BY: "replaced by ↑" };
function lineage(path) {
  return path.map((p, i) => (i ? `<span class="sep">›</span> ` : "")
    + `<a href="#kg/go/${esc(p.go_id)}" title="${esc(p.go_id)}">${esc(p.name || p.go_id)}</a>`
    + (REL[p.rel] ? ` <i class="rel">${REL[p.rel]}</i>` : "")).join(" ");
}
function renderConsensus(h) {
  state.data.hierarchy = h;
  const el = $("#go-consensus");
  el.hidden = !h;
  if (!h) { el.innerHTML = ""; return; }
  el.innerHTML = `<h3>Consensus through the GO hierarchy</h3>
    <p class="note">The most specific GO terms carried by more than half of the ${h.neighbours} neighbours found in the knowledge graph
      (at least ${h.threshold}), counting a neighbour annotated with a more specific term below them. Every term on the path above is implied.</p>` +
    (h.terms.length ? `<ul>${h.terms.map((t) => `<li>
        <div><span class="ns ${esc(t.namespace)}">${esc(t.namespace || "?")}</span> ${quickgo(t.go_id)} ${kgLink("go", t.go_id)}
          <b>${esc(t.name || "")}</b>
          <span class="count" title="${t.direct_support} of them annotated with this term itself">${t.support}/${h.neighbours} neighbours</span></div>
        ${goDef(t)}
        <div class="lineage">${lineage(t.lineage.slice(0, -1))}</div></li>`).join("")}</ul>`
      : `<p class="muted small">No GO term is carried by a majority of the neighbours, even counting more specific terms.</p>`)
    + (h.total > h.terms.length ? `<p class="note">${h.total - h.terms.length} more consensus terms (up to 6 per aspect are shown, most supported first).</p>` : "");
}

function renderProteins(prots) {
  state.data.proteins = prots;
  const sims = prots.map((p) => p.similarity);
  const lo = Math.min(...sims) - 0.02, hi = Math.max(...sims);
  $("#prot-table tbody").innerHTML = prots.map((p) => `<tr>
    <td class="num">${p.rank}</td><td>${uniprot(p.uniprot_id)} ${kgLink("protein", p.uniprot_id)}</td>
    <td><div class="simbar"><span class="track"><span class="fill ${p.similarity >= 0.9 ? "close" : p.similarity >= 0.85 ? "moderate" : "distant"}"
      style="width:${((p.similarity - lo) / Math.max(1e-6, hi - lo)) * 100}%"></span></span>${p.similarity.toFixed(3)}</div></td>
    <td>${esc(p.protein_name || "")}${p.gene_names?.length ? ` <span class="muted small">(${esc(p.gene_names.slice(0, 2).join(", "))})</span>` : ""}</td>
    <td><i>${esc(p.organism || "")}</i></td></tr>`).join("");
}

// Each paper is linked in the knowledge graph to the GO annotations it supports; older saved
// results (before the literature was in the graph) only list the proteins citing it.
function litSupports(a) {
  if (!a.supports?.length) return `cited by ${(a.proteins || []).map(esc).join(", ")}`;
  const byTerm = {};
  a.supports.forEach((s) => (byTerm[s.go_id] ||= { ...s, prots: [] }).prots.push(`${s.uniprot_id}${s.evidence ? ` ${s.evidence}` : ""}`));
  const terms = Object.values(byTerm);
  return `supports ${terms.slice(0, 3).map((t) => `${quickgo(t.go_id)} ${esc(t.name || "")} <span class="muted">(${t.prots.map(esc).join(", ")})</span>`).join("; ")}` +
    (terms.length > 3 ? ` and ${terms.length - 3} more terms` : "");
}

function renderLit(articles) {
  state.data.articles = articles;
  renderSummary();
  $("#n-lit").textContent = articles.length;
  $("#lit-list").innerHTML = articles.map((a) => `<li>
    <a href="https://pubmed.ncbi.nlm.nih.gov/${esc(a.pmid)}/" target="_blank" rel="noopener">${esc(a.title || "PMID " + a.pmid)}</a>
    <div class="meta">${esc(a.journal || "")} ${esc(a.year || "")} · PMID ${esc(a.pmid)}${a.doi ? ` · doi:${esc(a.doi)}` : ""}
      ${a.supports?.length ? kgLink("paper", a.pmid) : ""}</div>
    <div class="meta">${litSupports(a)}</div></li>`).join("")
    || `<li class="muted">No papers are linked to the top GO terms in the knowledge graph (their annotations cite no PubMed paper).</li>`;
}

// KEGG (local-only layer): pathways and KO groups of the neighbours, ranked by support. The tab is
// hidden when the graph has no KEGG layer, or for results saved before it was added.
const keggMap = (id) => `<a class="kegg-id" href="https://www.kegg.jp/pathway/${esc(id)}" target="_blank" rel="noopener">${esc(id)}</a>`;
const keggKo = (id) => `<a class="kegg-id" href="https://www.kegg.jp/entry/${esc(id)}" target="_blank" rel="noopener">${esc(id)}</a>`;
// KO links KofamScan predicted for proteins KEGG links to no KO: "predicted", or "low" when the KO's profile
// has an F-measure below 0.7. Results saved before the predictions were added carry no link field.
const LINK_TITLE = {
  predicted: "KO predicted by KofamScan (sequence match to KEGG's KO profile), not a KEGG link",
  low: "Low confidence: KO predicted by KofamScan from a profile with F-measure < 0.7 (about 59% of such predictions agreed with KEGG in validation)",
};
const linkBadge = (l, text) => (l === "predicted" || l === "low")
  ? `<span class="link-tag ${l}" title="${esc(LINK_TITLE[l])}">${esc(text || (l === "low" ? "low confidence" : "predicted"))}</span>` : "";
function predictedTags(e) {      // a ranked KO or pathway: how much of its support rests on predictions
  if (!e.predicted) return "";
  const of = (n) => (n === e.support ? "" : ` ${n}/${e.support}`);
  const f = e.f_measure != null ? `, F ${e.f_measure.toFixed(2)}` : "";
  if (e.low_confidence === e.predicted) return linkBadge("low", `low confidence${of(e.low_confidence)}${f}`);
  return linkBadge("predicted", `predicted${of(e.predicted)}${f}`) + (e.low_confidence ? " " + linkBadge("low", `low confidence${of(e.low_confidence)}`) : "");
}
function renderKegg(kegg) {
  state.data.kegg = kegg;
  renderSummary();
  const btn = $("#tab-btn-kegg");
  btn.hidden = !kegg;
  if (!kegg && btn.getAttribute("aria-selected") === "true") document.querySelector('.tabs button[data-tab="go"]').click();
  $("#n-kegg").textContent = kegg ? kegg.pathways.length : "";
  $("#kegg-pred-note").hidden = !kegg || ![...kegg.kos, ...kegg.pathways].some((e) => e.predicted);
  if (!kegg) { $("#kegg-table tbody").innerHTML = $("#ko-table tbody").innerHTML = ""; return; }
  const chip = (p) => (p.link === "predicted" || p.link === "low")
    ? `<span class="chip link-${p.link}" data-acc="${esc(p.uniprot_id)}" title="${esc(LINK_TITLE[p.link])}">${esc(p.uniprot_id)}</span>`
    : `<span class="chip" data-acc="${esc(p.uniprot_id)}">${esc(p.uniprot_id)}</span>`;
  const chips = (sp) => `<div class="chips">${sp.map(chip).join("")}</div>`;
  const max = Math.max(1, ...kegg.pathways.map((m) => m.support), ...kegg.kos.map((k) => k.support));
  const bar = (n) => `<div class="support"><span class="b kegg" style="width:${(n / max) * 40}px"></span>${n}</div>`;
  const koLink = (k) => `<a class="kegg-id" href="#kg/ko/${esc(k)}" title="Open in the knowledge-graph explorer">${esc(k)}</a>`;
  $("#kegg-table tbody").innerHTML = kegg.pathways.map((m) => `<tr>
      <td>${keggMap(m.map_id)} ${kgLink("pathway", m.map_id)}<br>${esc(m.name || "")} ${predictedTags(m)}</td>
      <td class="small">${esc(m.category || "")}<br><span class="muted">${esc(m.subcategory || "")}</span></td>
      <td class="num">${bar(m.support)}</td><td>${chips(m.supporting_proteins)}</td>
      <td class="small">${m.kos.slice(0, 4).map(koLink).join(", ")}${m.kos.length > 4 ? ` +${m.kos.length - 4}` : ""}</td></tr>`).join("")
    || `<tr><td colspan="5" class="muted">The neighbours' KO groups are in no KEGG pathway (or the neighbours have no KO).</td></tr>`;
  $("#ko-table tbody").innerHTML = kegg.kos.map((k) => `<tr><td>${keggKo(k.ko)} ${kgLink("ko", k.ko)}</td><td>${esc(k.name || "")} ${predictedTags(k)}</td>
      <td class="num">${bar(k.support)}</td><td>${chips(k.supporting_proteins)}</td></tr>`).join("")
    || `<tr><td colspan="4" class="muted">No retrieved neighbour has a KEGG Orthology group.</td></tr>`;
}

let network;
function drawGraph() {
  const { matches = [], terms = [] } = state.data;
  if (!matches.length || $("#tab-graph").hidden) return;
  const css = (v) => getComputedStyle(document.documentElement).getPropertyValue(v).trim();
  const ink = css("--ink"), line = css("--line");
  const nodes = [{ id: "query", label: "Query", shape: "star", size: 22, color: css("--accent"), font: { color: ink } }];
  const edges = [];
  matches.forEach((m) => {
    nodes.push({ id: m.uniprot_id, label: m.uniprot_id, shape: "dot", size: 8 + 14 * m.similarity, color: css("--muted"), font: { color: ink, size: 11 }, title: `cosine ${m.similarity}` });
    edges.push({ from: "query", to: m.uniprot_id, width: 1 + 4 * Math.max(0, m.similarity - 0.5), color: { color: css("--accent"), opacity: 0.6 } });
  });
  const shown = terms.slice(0, 15), ids = new Set(shown.map((t) => t.go_id));
  shown.forEach((t) => {
    nodes.push({ id: t.go_id, label: (t.name || t.go_id).slice(0, 28), shape: "box", color: { background: css("--" + (t.namespace || "cc").toLowerCase()), border: "transparent" }, font: { color: "#fff", size: 11 }, title: `${t.go_id} · support ${t.support}` });
    t.supporting_proteins.forEach((p) => edges.push({ from: p.uniprot_id, to: t.go_id, color: { color: line }, arrows: "to" }));
    // GO hierarchy: the term is a (part of a) broader term that is also shown
    (t.broader || []).filter((b) => ids.has(b)).forEach((b) => edges.push({ from: t.go_id, to: b, dashes: true, width: 2, arrows: "to",
      color: { color: ink, opacity: 0.7 }, title: "more specific → broader (GO hierarchy)" }));
  });
  if (network) network.destroy();
  network = new vis.Network($("#graph"), { nodes, edges }, { physics: { solver: "forceAtlas2Based", stabilization: { iterations: 200 } }, interaction: { hover: true } });
  network.on("doubleClick", (p) => {
    const id = p.nodes[0]; if (!id || id === "query") return;
    window.open(id.startsWith("GO:") ? `https://www.ebi.ac.uk/QuickGO/term/${id}` : `https://www.uniprot.org/uniprotkb/${id}`, "_blank", "noopener");
  });
}

function renderChat(chat) {
  $("#chat-log").innerHTML = (chat || []).map((m) => `<div class="msg ${m.role}">${m.role === "user" ? esc(m.content) : md(m.content)}</div>`).join("");
}

// ---------- tabs ----------
document.querySelector(".tabs").addEventListener("click", (e) => {
  const b = e.target.closest("button[data-tab]"); if (!b) return;
  document.querySelectorAll(".tabs button").forEach((x) => x.setAttribute("aria-selected", x === b));
  document.querySelectorAll(".tab").forEach((t) => (t.hidden = t.id !== "tab-" + b.dataset.tab));
  if (b.dataset.tab === "graph") drawGraph();
  if (b.dataset.tab === "search") searchIfNeeded();
});

// ---------- Literature tab: PubMed, bioRxiv/medRxiv, Semantic Scholar and OpenAlex (app/search.py) ----------
// Searched when the tab opens, for a saved run (an annotation is saved when it finishes); independent of the
// knowledge graph and of the annotation.
const SOURCE_LABEL = { kg: "Knowledge graph", pubmed: "PubMed", preprints: "bioRxiv / medRxiv", s2: "Semantic Scholar", openalex: "OpenAlex" };
const tabOpen = (t) => !$(`#tab-${t}`).hidden;
function resetSearch() {
  state.search = null;
  $("#search-sources").innerHTML = ""; $("#search-list").innerHTML = ""; $("#n-search").textContent = "";
  $("#search-status").textContent = state.saved ? "" : "Run or open an annotation, then search here.";
}
function searchIfNeeded() {
  if (!state.saved || !state.resultId) {
    $("#search-status").textContent = state.busy ? "The search opens when the annotation finishes." : "Run or open an annotation, then search here.";
    return;
  }
  if (state.search?.rid !== state.resultId) runSearch();
}
// the query is built on the server from the run (app/search.py: neighbours' protein names + question keywords)
async function runSearch() {
  const rid = state.resultId;
  state.search = { rid, data: null, filter: "all" };
  $("#search-status").textContent = "Searching PubMed, bioRxiv, medRxiv, Semantic Scholar and OpenAlex…";
  $("#search-list").innerHTML = ""; $("#search-sources").innerHTML = ""; $("#n-search").textContent = "";
  try {
    const d = await api(`/api/results/${rid}/literature`);
    if (state.search?.rid !== rid) return;            // another run was opened meanwhile
    state.search.data = d;
    renderSearch();
  } catch (err) {
    if (state.search?.rid === rid) $("#search-status").textContent = `The search failed: ${err.message}`;
  }
}
const fmtN = (n) => (n == null ? "" : n.toLocaleString());
function paperAuthors(p) {
  if (!p.authors?.length) return "";
  return esc(p.authors.join(", ")) + (p.n_authors > p.authors.length ? " et al." : "");
}
function renderSearch() {
  const { data: d, filter } = state.search;
  const counts = { all: d.items.length };
  d.items.forEach((p) => p.sources.forEach((s) => (counts[s] = (counts[s] || 0) + 1)));
  $("#n-search").textContent = d.items.length || "";
  $("#search-sources").innerHTML =
    `<button type="button" class="src-chip" data-src="all" aria-pressed="${filter === "all"}">All <b>${counts.all}</b></button>` +
    d.sources.map((s) => s.error
      ? `<span class="src-chip src-${s.key} off" title="${esc(s.error)}">${esc(s.label)} <b>unavailable</b></span>`
      : `<button type="button" class="src-chip src-${s.key}" data-src="${s.key}" aria-pressed="${filter === s.key}"
           title="${s.key === "kg" ? "Papers the knowledge graph links to this run's GO terms (the KG papers tab)"
             : `${fmtN(s.total)} matches in ${esc(s.label)}; the top ${counts[s.key] || 0} are listed`}">${esc(s.label)} <b>${counts[s.key] || 0}</b></button>`).join("");
  const order = $("#search-sort").value;
  const items = d.items.filter((p) => filter === "all" || p.sources.includes(filter));
  const year = (p) => +(p.year || 0);
  if (order === "new") items.sort((a, b) => year(b) - year(a) || a.rank - b.rank);
  if (order === "cited") items.sort((a, b) => (b.cited_by ?? -1) - (a.cited_by ?? -1) || a.rank - b.rank);
  const errors = d.sources.filter((s) => s.error).map((s) => s.error);
  const links = d.sources.filter((s) => !s.error && s.url).map((s) => `<a href="${esc(s.url)}" target="_blank" rel="noopener">${esc(s.label)}</a>`);
  $("#search-status").innerHTML = (items.length ? `${items.length} paper${items.length === 1 ? "" : "s"}. ` : "No papers found for this query. ")
    + (links.length ? `See every match on ${links.join(", ")}.` : "") + (errors.length ? ` ${errors.map(esc).join(" ")}` : "");
  $("#search-list").innerHTML = items.map((p) => `<li class="paper">
      <a class="paper-title" href="${esc(p.url || "#")}" target="_blank" rel="noopener">${esc(p.title)}</a>
      <div class="paper-meta">${paperAuthors(p)}${p.venue ? ` <i>${esc(p.venue)}</i>` : ""}${p.year ? ` <span>${esc(p.year)}</span>` : ""}</div>
      <div class="paper-tags">${p.sources.map((s) => `<span class="src-tag src-${s}">${SOURCE_LABEL[s] || s}</span>`).join("")}
        ${p.preprint ? `<span class="src-tag pre">Preprint</span>` : ""}
        ${p.cited_by != null ? `<span class="cites" title="Citations counted by ${p.sources.includes("s2") ? "Semantic Scholar" : "OpenAlex or Europe PMC"}">${fmtN(p.cited_by)} citation${p.cited_by === 1 ? "" : "s"}</span>` : ""}
        ${p.pmid ? `<a class="pmid" href="https://pubmed.ncbi.nlm.nih.gov/${esc(p.pmid)}/" target="_blank" rel="noopener">PMID ${esc(p.pmid)}</a>` : ""}
        ${p.doi ? `<a class="doi" href="https://doi.org/${esc(p.doi)}" target="_blank" rel="noopener">doi:${esc(p.doi)}</a>` : ""}</div>
      ${p.kg_terms?.length ? `<div class="paper-kg">Evidence in the knowledge graph for ${p.kg_terms.map(esc).join(", ")}</div>` : ""}
      ${p.abstract ? `<details><summary>Abstract</summary><p>${esc(p.abstract)}</p></details>` : ""}</li>`).join("");
}
$("#search-sort").addEventListener("change", () => state.search?.data && renderSearch());
$("#search-sources").addEventListener("click", (e) => {
  const b = e.target.closest("button[data-src]");
  if (!b || !state.search?.data) return;
  state.search.filter = b.dataset.src;
  renderSearch();
});

// ---------- run ----------
// "wait" events: the provider's per-minute limit is used up and the server retries after a pause (llm.stream_chat)
const waitText = (d) => `The model's per-minute limit (${d.provider}) is used up: trying again in about ${d.seconds} s`;

$("#examples").innerHTML = EXAMPLES.map((x, i) => `<button type="button" data-i="${i}">${esc(x.label)}</button>`).join("");
$("#examples").addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) $("#seq").value = EXAMPLES[b.dataset.i].seq; });

$("#query-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  if (state.busy) return;
  state.busy = true; $("#run").disabled = true; $("#run").textContent = "Running…";
  resetView();
  setStage("matches", "active");
  let answer = "";
  const ansEl = $("#answer");
  try {
    // an empty question box asks the standard question (prompt.DEFAULT_QUESTION): the six-part annotation
    await stream("/api/annotate", { sequence: $("#seq").value, question: $("#question").value.trim(), top_k: +$("#topk").value,
                                   skip_exact: $("#skip-exact").checked }, (ev, d) => {
      if (ev === "start") {
        state.resultId = d.id; renderQuery(d.sequence);
        $("#run-meta").textContent = `${d.length} aa · ${d.finetuned ? "fine-tuned encoder" : "pretrained encoder (stand-in index)"}`;
      } else if (ev === "matches") {
        state.note = runNotes(d); banner(state.note);
        renderMatches(d.matches); setStage("matches", "done"); setStage("go_terms", "active");
      } else if (ev === "go_terms") {
        renderGo(d.terms); renderConsensus(d.hierarchy); renderKegg(d.kegg); setStage("go_terms", "done"); setStage("evidence", "active");
        if (d.missing.length) banner([state.note, `${d.missing.length} retrieved protein(s) are not in the knowledge graph: ${d.missing.join(", ")}`].filter(Boolean).join(" "));
      } else if (ev === "evidence") {
        renderGo(d.terms); renderProteins(d.proteins); renderLit(d.articles);
        setStage("evidence", "done"); setStage("llm", "active");
        ansEl.innerHTML = `<p class="muted cursor">Writing the annotation from the evidence</p>`;
      } else if (ev === "wait") {
        ansEl.innerHTML = `<p class="muted cursor">${esc(waitText(d))}, then writing the annotation</p>`;
      } else if (ev === "token") {
        answer += d.text; ansEl.innerHTML = md(answer); ansEl.lastElementChild?.classList.add("cursor");
      } else if (ev === "done") {
        setStage("llm", "done"); ansEl.innerHTML = md(answer);
        state.answer = answer; $("#continue").hidden = !d.truncated;
        $("#run-meta").textContent += ` · ${d.seconds}s`;
        $("#chat").hidden = false;
      } else if (ev === "error") {
        document.querySelectorAll("#stages li.active").forEach((li) => (li.className = "failed"));
        banner(d.message, true);
      }
    });
    if (state.resultId) api(`/api/results/${state.resultId}/prompt`).then((p) => ($("#prompt").textContent = p.prompt)).catch(() => {});
  } catch (err) {
    banner(err.message, true);
    document.querySelectorAll("#stages li.active").forEach((li) => (li.className = "failed"));
  } finally {
    state.busy = false; $("#run").disabled = false; $("#run").textContent = "Annotate";
    state.saved = !!state.resultId;       // the run is saved when the stream ends, even after an LLM error
    if (tabOpen("search")) searchIfNeeded();
    loadHistory();
  }
});

$("#chat-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const msg = $("#chat-input").value.trim();
  if (!msg || !state.resultId || state.busy) return;
  state.busy = true; $("#chat-input").value = "";
  const log = $("#chat-log");
  log.insertAdjacentHTML("beforeend", `<div class="msg user">${esc(msg)}</div><div class="msg assistant cursor"></div>`);
  const out = log.lastElementChild;
  let reply = "";
  try {
    await stream(`/api/results/${state.resultId}/chat`, { message: msg }, (ev, d) => {
      if (ev === "token") { reply += d.text; out.innerHTML = md(reply); }
      if (ev === "wait") out.innerHTML = `<span class="muted">${esc(waitText(d))}…</span>`;
      if (ev === "error") banner(d.message, true);
    });
  } catch (err) { banner(err.message, true); }
  out.classList.remove("cursor"); state.busy = false;
  // nothing came back (refused, e.g. the hourly limit, or the model failed): the question goes back in the box
  if (!reply) { out.previousElementSibling.remove(); out.remove(); if (!$("#chat-input").value) $("#chat-input").value = msg; }
});

// Resume an answer cut off by the length limit: the server trims it back to its last complete line
// ("resume"), then streams the rest, which is appended
$("#continue-btn").addEventListener("click", async () => {
  if (!state.resultId || state.busy) return;
  state.busy = true; $("#continue-btn").disabled = true; $("#continue-btn").textContent = "Continuing…";
  const ansEl = $("#answer");
  const before = state.answer || "";
  let answer = before, added = false, truncated = true;
  try {
    await stream(`/api/results/${state.resultId}/continue`, {}, (ev, d) => {
      if (ev === "resume") answer = d.answer;
      else if (ev === "wait") $("#continue-btn").textContent = `Waiting about ${d.seconds} s (model's per-minute limit)…`;
      else if (ev === "token") {
        answer += d.text; added = true;
        ansEl.innerHTML = md(answer); ansEl.lastElementChild?.classList.add("cursor");
      } else if (ev === "done") truncated = d.truncated;
      else if (ev === "error") banner(d.message, true);
    });
  } catch (err) { banner(err.message, true); }
  if (!added) answer = before;         // nothing came back: the saved answer is unchanged
  state.answer = answer; ansEl.innerHTML = md(answer);
  $("#continue").hidden = added && !truncated;
  state.busy = false; $("#continue-btn").disabled = false; $("#continue-btn").textContent = "Continue answer";
});

// Theme: light (white) by default; Dark mode is remembered per browser. Graphs read the colours when drawn,
// so the open one is redrawn.
function showTheme() {
  $("#theme-toggle").textContent = document.documentElement.dataset.theme === "dark" ? "Light mode" : "Dark mode";
}
$("#theme-toggle").addEventListener("click", () => {
  const dark = document.documentElement.dataset.theme !== "dark";
  document.documentElement.dataset.theme = dark ? "dark" : "light";
  try { localStorage.setItem("theme", dark ? "dark" : "light"); } catch { /* private window: this page only */ }
  showTheme();
  drawGraph();
  if (location.hash.startsWith("#kg") && typeof route === "function") route();
});
showTheme();

renderQuery("");
boot();
