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
  $("#seq").value = r.sequence; $("#question").value = r.question;
  resetView();
  const ev = r.evidence;
  $("#skip-exact").checked = !!ev.skipped?.requested;
  banner(skippedNote(ev.skipped));
  renderMatches(ev.matches.map((m) => ({ ...m })));
  renderGo(ev.terms);
  renderProteins(ev.matches);
  renderLit(ev.articles);
  ["matches", "go_terms", "evidence", "llm"].forEach((s) => setStage(s, "done"));
  $("#answer").innerHTML = md(r.answer);
  $("#run-meta").textContent = `${new Date(r.created * 1000).toLocaleString()} · ${ev.finetuned ? "fine-tuned encoder" : "pretrained encoder"}`;
  renderChat(r.chat);
  $("#chat").hidden = false;
  api(`/api/results/${r.id}/prompt`).then((p) => ($("#prompt").textContent = p.prompt)).catch(() => {});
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
  $("#answer").innerHTML = ""; $("#run-meta").textContent = "";
  $("#go-table tbody").innerHTML = ""; $("#prot-table tbody").innerHTML = ""; $("#lit-list").innerHTML = "";
  $("#n-go").textContent = $("#n-prot").textContent = $("#n-lit").textContent = "";
  $("#chat").hidden = true; $("#chat-log").innerHTML = "";
  $("#prompt").textContent = "";
  state.data = {}; state.note = "";
}

const uniprot = (id) => `<a class="acc" href="https://www.uniprot.org/uniprotkb/${esc(id)}" target="_blank" rel="noopener">${esc(id)}</a>`;
const quickgo = (id) => `<a class="goid" href="https://www.ebi.ac.uk/QuickGO/term/${esc(id)}" target="_blank" rel="noopener">${esc(id)}</a>`;

function skippedNote(s) {
  if (!s?.requested) return "";
  if (!s.available) return "Skip exact matches is unavailable here (sequence fingerprints not built), so nothing was skipped.";
  const n = s.ids.length;
  if (!n) return "Skip exact matches: no Swiss-Prot entry has this exact sequence, so nothing was skipped.";
  const shown = s.ids.slice(0, 8).join(", ") + (n > 8 ? ` and ${n - 8} more` : "");
  return `Skipped ${n} Swiss-Prot ${n === 1 ? "entry" : "entries"} with this exact sequence: ${shown}.`;
}

const kgLink = (type, id) => `<a class="kg-link" href="#kg/${type}/${esc(id)}" title="Open in the knowledge-graph explorer">graph</a>`;

function renderMatches(matches) { state.data.matches = matches; $("#n-prot").textContent = matches.length; }

function renderGo(terms) {
  state.data.terms = terms;
  const max = Math.max(1, ...terms.map((t) => t.support));
  $("#n-go").textContent = terms.length;
  $("#go-table tbody").innerHTML = terms.map((t) => {
    const ev = t.evidence || {};
    const chips = t.supporting_proteins.map((p) => {
      const code = ev[p.uniprot_id];
      return `<span class="chip">${esc(p.uniprot_id)}${code ? ` <span class="code ${codeClass(code)}" title="${esc(code)}">${esc(code.split(":")[0])}</span>` : ""}</span>`;
    }).join("");
    return `<tr><td>${quickgo(t.go_id)} ${kgLink("go", t.go_id)}<br><span>${esc(t.name || "")}</span></td>
      <td><span class="ns ${esc(t.namespace)}">${esc(t.namespace || "?")}</span></td>
      <td class="num"><div class="support"><span class="b" style="width:${(t.support / max) * 40}px"></span>${t.support}</div></td>
      <td class="num">${t.max_faiss_similarity.toFixed(3)}</td>
      <td><div class="chips">${chips}</div></td></tr>`;
  }).join("") || `<tr><td colspan="5" class="muted">No GO terms found for the retrieved neighbours.</td></tr>`;
  drawGraph();
}

function renderProteins(prots) {
  state.data.proteins = prots;
  const sims = prots.map((p) => p.similarity);
  const lo = Math.min(...sims) - 0.02, hi = Math.max(...sims);
  $("#prot-table tbody").innerHTML = prots.map((p) => `<tr>
    <td class="num">${p.rank}</td><td>${uniprot(p.uniprot_id)} ${kgLink("protein", p.uniprot_id)}</td>
    <td><div class="simbar"><span class="track"><span class="fill" style="width:${((p.similarity - lo) / Math.max(1e-6, hi - lo)) * 100}%"></span></span>${p.similarity.toFixed(3)}</div></td>
    <td>${esc(p.protein_name || "")}${p.gene_names?.length ? ` <span class="muted small">(${esc(p.gene_names.slice(0, 2).join(", "))})</span>` : ""}</td>
    <td><i>${esc(p.organism || "")}</i></td></tr>`).join("");
}

function renderLit(articles) {
  $("#n-lit").textContent = articles.length;
  $("#lit-list").innerHTML = articles.map((a) => `<li>
    <a href="https://pubmed.ncbi.nlm.nih.gov/${esc(a.pmid)}/" target="_blank" rel="noopener">${esc(a.title || "PMID " + a.pmid)}</a>
    <div class="meta">${esc(a.journal || "")} ${esc(a.year || "")} · PMID ${esc(a.pmid)}${a.doi ? ` · doi:${esc(a.doi)}` : ""} · cited by ${(a.proteins || []).map(esc).join(", ")}</div></li>`).join("")
    || `<li class="muted">No linked PubMed records for these neighbours.</li>`;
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
  terms.slice(0, 15).forEach((t) => {
    nodes.push({ id: t.go_id, label: (t.name || t.go_id).slice(0, 28), shape: "box", color: { background: css("--" + (t.namespace || "cc").toLowerCase()), border: "transparent" }, font: { color: "#fff", size: 11 }, title: `${t.go_id} · support ${t.support}` });
    t.supporting_proteins.forEach((p) => edges.push({ from: p.uniprot_id, to: t.go_id, color: { color: line }, arrows: "to" }));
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
});

// ---------- run ----------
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
    await stream("/api/annotate", { sequence: $("#seq").value, question: $("#question").value, top_k: +$("#topk").value,
                                   skip_exact: $("#skip-exact").checked }, (ev, d) => {
      if (ev === "start") {
        state.resultId = d.id;
        $("#run-meta").textContent = `${d.length} aa · ${d.finetuned ? "fine-tuned encoder" : "pretrained encoder (stand-in index)"}`;
      } else if (ev === "matches") {
        state.note = skippedNote(d.skipped); banner(state.note);
        renderMatches(d.matches); setStage("matches", "done"); setStage("go_terms", "active");
      } else if (ev === "go_terms") {
        renderGo(d.terms); setStage("go_terms", "done"); setStage("evidence", "active");
        if (d.missing.length) banner([state.note, `${d.missing.length} retrieved protein(s) are not in the knowledge graph: ${d.missing.join(", ")}`].filter(Boolean).join(" "));
      } else if (ev === "evidence") {
        renderGo(d.terms); renderProteins(d.proteins); renderLit(d.articles);
        setStage("evidence", "done"); setStage("llm", "active");
        ansEl.innerHTML = `<p class="muted cursor">Writing the annotation from the evidence</p>`;
      } else if (ev === "token") {
        answer += d.text; ansEl.innerHTML = md(answer); ansEl.lastElementChild?.classList.add("cursor");
      } else if (ev === "done") {
        setStage("llm", "done"); ansEl.innerHTML = md(answer);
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
      if (ev === "error") banner(d.message, true);
    });
  } catch (err) { banner(err.message, true); }
  out.classList.remove("cursor"); state.busy = false;
});

boot();
