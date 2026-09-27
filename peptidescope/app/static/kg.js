"use strict";
// Knowledge-graph explorer. Routes: #kg (overview), #kg/protein/<accession>, #kg/go/<GO id>[/<offset>].
// Shares $, esc and api with app.js.

const KG_EXAMPLES = [
  { label: "P69905 · haemoglobin α", hash: "#kg/protein/P69905" },
  { label: "GO:0042742 · defense response to bacterium", hash: "#kg/go/GO:0042742" },
  { label: "P01308 · insulin", hash: "#kg/protein/P01308" },
  { label: "\"antimicrobial\"", q: "antimicrobial" },
];
const ASPECT = { BP: "Biological process", MF: "Molecular function", CC: "Cellular component" };
const ASPECT_ORDER = ["BP", "MF", "CC"];
const MAX_GRAPH_TERMS = 60;
const fmt = (n) => Number(n).toLocaleString();
const kgProt = (id) => `<a class="acc" href="#kg/protein/${esc(id)}">${esc(id)}</a>`;
const kgGo = (id) => `<a class="goid" href="#kg/go/${esc(id)}">${esc(id)}</a>`;
const nsChip = (n) => `<span class="ns ${esc(n)}" title="${esc(ASPECT[n] || "")}">${esc(n || "?")}</span>`;
const cssVar = (v) => getComputedStyle(document.documentElement).getPropertyValue(v).trim();
let kgNet = null, kgStats = null, kgSeq = 0;

// ---------- routing ----------
function route() {
  const h = decodeURIComponent(location.hash.slice(1));
  const inKg = h === "kg" || h.startsWith("kg/");
  $("#view-annotate").hidden = inKg;
  $("#view-kg").hidden = !inKg;
  document.querySelectorAll(".views a").forEach((a) => {
    if ((a.dataset.view === "kg") === inKg) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current");
  });
  if (!inKg) return;
  const [, type, id, offset] = h.split("/");
  if (type === "protein" && id) showProtein(id);
  else if (type === "go" && id) showGo(id, Math.max(0, parseInt(offset, 10) || 0));
  else showOverview();
}
window.addEventListener("hashchange", route);

function kgMain(html) { $("#kg-main").innerHTML = html; }
function kgLoading() {
  if (kgNet) { kgNet.destroy(); kgNet = null; }
  kgMain(`<section class="panel"><p class="muted">Loading…</p></section>`);
  window.scrollTo({ top: 0 });
  return ++kgSeq;
}
function kgFailed(tok, err) {
  if (tok === kgSeq) kgMain(`<div class="banner error">${esc(err.message)}</div>`);
}

// ---------- search ----------
$("#kg-examples").innerHTML = KG_EXAMPLES.map((x, i) => `<button type="button" data-i="${i}">${esc(x.label)}</button>`).join("");
$("#kg-examples").addEventListener("click", (e) => {
  const b = e.target.closest("button"); if (!b) return;
  const x = KG_EXAMPLES[b.dataset.i];
  if (x.hash) location.hash = x.hash; else { $("#kg-q").value = x.q; kgSearch(); }
});

let searchTimer, searchSeq = 0;
$("#kg-q").addEventListener("input", () => { clearTimeout(searchTimer); searchTimer = setTimeout(kgSearch, 250); });
$("#kg-search").addEventListener("submit", async (e) => {
  e.preventDefault();
  clearTimeout(searchTimer);
  await kgSearch();
  const first = $("#kg-results a");
  if (first) location.hash = first.getAttribute("href");
});

async function kgSearch() {
  const q = $("#kg-q").value.trim(), tok = ++searchSeq, ul = $("#kg-results");
  if (!q) { ul.innerHTML = ""; return; }
  let r;
  try { r = await api(`/api/kg/search?q=${encodeURIComponent(q)}`); } catch (err) {
    if (tok === searchSeq) ul.innerHTML = `<li class="error small">${esc(err.message)}</li>`;
    return;
  }
  if (tok !== searchSeq) return;
  const items = [
    ...r.proteins.map((p) => `<li><a href="#kg/protein/${esc(p.uniprot_id)}"><span class="acc">${esc(p.uniprot_id)}</span>
      <span class="name">${esc(p.protein_name || "")}${p.organism ? ` <i class="muted">${esc(p.organism)}</i>` : ""}</span>
      <span class="count">${p.go_count} GO</span></a></li>`),
    ...r.go_terms.map((t) => `<li><a href="#kg/go/${esc(t.go_id)}">${nsChip(t.namespace)}
      <span class="name">${esc(t.name)} <span class="goid muted">${esc(t.go_id)}</span></span>
      <span class="count">${fmt(t.protein_count)}</span></a></li>`),
  ];
  ul.innerHTML = items.join("") || `<li class="muted small">No match. Search by UniProt accession (P69905), GO ID (GO:0042742)
    or words from a GO term name. Protein names are not stored in the graph.</li>`;
}

// ---------- overview ----------
async function showOverview() {
  const tok = kgLoading();
  try { kgStats ||= await api("/api/kg/stats"); } catch (err) { return kgFailed(tok, err); }
  if (tok !== kgSeq) return;
  const s = kgStats;
  const tile = (value, label) => `<div class="tile"><b>${value}</b><span>${label}</span></div>`;
  const aspects = [...s.namespaces].sort((a, b) => ASPECT_ORDER.indexOf(a.namespace) - ASPECT_ORDER.indexOf(b.namespace));
  kgMain(`
    <section class="panel">
      <h2>Global knowledge graph</h2>
      <p class="note">All of Swiss-Prot as Protein → GO term links. Search on the left, or start from a frequently used term below;
        every protein and term links onward, so you can walk the graph one hop at a time.</p>
      <div class="tiles">
        ${tile(fmt(s.proteins), "proteins")}${tile(fmt(s.go_terms), "GO terms")}
        ${tile(fmt(s.edges), "Protein → GO links")}${tile((s.edges / s.proteins).toFixed(1), "GO terms per protein, mean")}
      </div>
    </section>
    ${aspects.map((n) => {
      const max = Math.max(1, ...n.top.map((t) => t.protein_count));
      return `<section class="panel">
        <div class="panel-head"><h2>${nsChip(n.namespace)} ${esc(ASPECT[n.namespace] || n.namespace)}</h2>
          <span class="muted small">${fmt(n.terms)} terms · ${fmt(n.edges)} links</span></div>
        <p class="note">Most frequently used terms, with the number of proteins annotated with each.</p>
        <table><tbody>${n.top.map((t) => `<tr>
          <td><a href="#kg/go/${esc(t.go_id)}">${esc(t.name)}</a> <span class="goid muted">${esc(t.go_id)}</span></td>
          <td class="num"><div class="barcell"><span class="bar ${esc(n.namespace)}" style="width:${(t.protein_count / max) * 120}px"></span>${fmt(t.protein_count)}</div></td>
        </tr>`).join("")}</tbody></table>
      </section>`;
    }).join("")}`);
}

// ---------- protein ----------
async function showProtein(id) {
  const tok = kgLoading();
  let r;
  try { r = await api(`/api/kg/protein/${encodeURIComponent(id)}`); } catch (err) { return kgFailed(tok, err); }
  if (tok !== kgSeq) return;
  const p = r.protein, u = r.uniprot || {};
  const by = {};
  r.terms.forEach((t) => (by[t.namespace] = (by[t.namespace] || 0) + 1));
  const facts = [
    u.organism && `<i>${esc(u.organism)}</i>`,
    u.gene_names?.length && `gene ${esc(u.gene_names.slice(0, 3).join(", "))}`,
    `${fmt(p.sequence_length)} aa`,
    `${r.terms.length} GO terms (${ASPECT_ORDER.map((a) => `${by[a] || 0} ${a}`).join(", ")})`,
    `<a href="https://www.uniprot.org/uniprotkb/${esc(p.uniprot_id)}" target="_blank" rel="noopener">UniProt ↗</a>`,
  ].filter(Boolean).join(" · ");
  const shown = [...r.terms].sort((a, b) => a.protein_count - b.protein_count).slice(0, MAX_GRAPH_TERMS);
  kgMain(`
    <section class="panel">
      <div class="kind">Protein</div>
      <h2 class="kg-title"><span class="acc">${esc(p.uniprot_id)}</span> ${esc(u.protein_name || "")}</h2>
      <p class="muted small">${facts}</p>
      ${u.function?.length ? `<p class="kg-function">${esc(u.function[0])}</p>` : ""}
    </section>
    <section class="panel">
      <h2>Neighbourhood</h2>
      <div id="kg-graph" class="kg-graph"></div>
      <p class="note">This protein → its GO terms, coloured by aspect${r.terms.length > shown.length ? ` (the ${shown.length} most specific of ${r.terms.length})` : ""}.
        Dashed: proteins sharing its specific terms. Click a node to move there.</p>
    </section>
    <section class="panel">
      <h2>GO terms <span class="count">${r.terms.length}</span></h2>
      <p class="note">By aspect, most specific first (fewest proteins carrying the term).</p>
      <div class="scroll"><table><thead><tr><th>GO term</th><th>Aspect</th><th class="num">Proteins with this term</th></tr></thead><tbody>
        ${r.terms.map((t) => `<tr><td>${kgGo(t.go_id)}<br>${esc(t.name)}</td><td>${nsChip(t.namespace)}</td><td class="num">${fmt(t.protein_count)}</td></tr>`).join("")
          || `<tr><td colspan="3" class="muted">No GO terms in Swiss-Prot.</td></tr>`}
      </tbody></table></div>
    </section>
    <section class="panel">
      <h2>Proteins sharing its specific GO terms</h2>
      <p class="note">Counted over terms carried by at most ${fmt(r.specific_max)} proteins, so near-universal terms such as "cytoplasm" do not dominate.</p>
      <div class="scroll"><table><thead><tr><th>UniProt</th><th>Protein</th><th>Organism</th><th class="num">Shared terms</th></tr></thead><tbody>
        ${r.similar.map((o) => `<tr><td>${kgProt(o.uniprot_id)}</td><td>${esc(o.protein_name || "")}</td><td><i>${esc(o.organism || "")}</i></td><td class="num">${o.shared}</td></tr>`).join("")
          || `<tr><td colspan="4" class="muted">No other protein shares its specific terms.</td></tr>`}
      </tbody></table></div>
    </section>`);

  const maxShared = Math.max(1, ...r.similar.map((o) => o.shared));
  const nodes = [centerNode(p.uniprot_id, "dot", u.protein_name)];
  const edges = [];
  shown.forEach((t) => { nodes.push(termNode(t)); edges.push({ from: p.uniprot_id, to: t.go_id, arrows: "to", color: { color: cssVar("--line") } }); });
  r.similar.forEach((o) => {
    nodes.push(proteinNode(o, `${o.shared} shared specific terms`));
    edges.push({ from: p.uniprot_id, to: o.uniprot_id, dashes: true, width: 1 + 3 * (o.shared / maxShared), color: { color: cssVar("--muted"), opacity: 0.6 } });
  });
  drawKg(nodes, edges, p.uniprot_id);
}

// ---------- GO term ----------
async function showGo(id, offset) {
  const tok = kgLoading();
  let r;
  try {
    [r, kgStats] = await Promise.all([api(`/api/kg/go/${encodeURIComponent(id)}?offset=${offset}`), kgStats || api("/api/kg/stats")]);
  } catch (err) { return kgFailed(tok, err); }
  if (tok !== kgSeq) return;
  const t = r.term, n = t.protein_count;
  const total = kgStats?.proteins;
  const from = n ? r.offset + 1 : 0, to = r.offset + r.proteins.length;
  const pageLink = (o, label) => `<a href="#kg/go/${esc(t.go_id)}/${o}">${label}</a>`;
  const pager = n > r.page ? `<span class="pager small">
      ${r.offset > 0 ? pageLink(Math.max(0, r.offset - r.page), "← Previous") : ""}
      <span class="muted">${fmt(from)}–${fmt(to)} of ${fmt(n)}</span>
      ${to < n ? pageLink(r.offset + r.page, "Next →") : ""}</span>` : "";
  kgMain(`
    <section class="panel">
      <div class="kind">GO term · ${esc(ASPECT[t.namespace] || t.namespace)}</div>
      <h2 class="kg-title"><span class="goid">${esc(t.go_id)}</span> ${esc(t.name)}</h2>
      <p class="muted small">${nsChip(t.namespace)} · ${fmt(n)} proteins${total ? ` (${((100 * n) / total).toPrecision(2)}% of Swiss-Prot)` : ""} ·
        <a href="https://www.ebi.ac.uk/QuickGO/term/${esc(t.go_id)}" target="_blank" rel="noopener">QuickGO ↗</a></p>
    </section>
    <section class="panel">
      <h2>Neighbourhood</h2>
      <div id="kg-graph" class="kg-graph"></div>
      <p class="note">Proteins annotated with this term (${r.proteins.length === n ? "all" : `${fmt(from)}–${fmt(to)} of ${fmt(n)}`}) → the term.
        Dashed: terms most often annotated together with it. Click a node to move there.</p>
    </section>
    <section class="panel">
      <div class="panel-head"><h2>Proteins <span class="count">${fmt(n)}</span></h2>${pager}</div>
      <div class="scroll"><table><thead><tr><th>UniProt</th><th>Protein</th><th>Organism</th><th class="num">Length</th><th class="num">GO terms</th></tr></thead><tbody>
        ${r.proteins.map((o) => `<tr><td>${kgProt(o.uniprot_id)}</td><td>${esc(o.protein_name || "")}</td><td><i>${esc(o.organism || "")}</i></td>
          <td class="num">${fmt(o.sequence_length)}</td><td class="num">${o.go_count}</td></tr>`).join("")}
      </tbody></table></div>
      ${pager ? `<div class="panel-foot">${pager}</div>` : ""}
    </section>
    <section class="panel">
      <h2>Terms annotated together with it</h2>
      <p class="note">Ranked by overlap (Jaccard: shared proteins ÷ proteins with either term).
        ${r.related_sampled ? `Estimated from the first ${fmt(r.related_sample)} of its ${fmt(n)} proteins (by accession).` : ""}</p>
      <div class="scroll"><table><thead><tr><th>GO term</th><th>Aspect</th><th class="num">Shared proteins</th><th class="num">Of this term's</th><th class="num">Jaccard</th></tr></thead><tbody>
        ${r.related.map((o) => `<tr><td>${kgGo(o.go_id)}<br>${esc(o.name)}</td><td>${nsChip(o.namespace)}</td>
          <td class="num">${r.related_sampled ? "≈" : ""}${fmt(o.shared)}</td><td class="num">${(100 * o.fraction).toFixed(0)}%</td>
          <td class="num">${o.jaccard.toFixed(3)}</td></tr>`).join("")
          || `<tr><td colspan="5" class="muted">Its proteins carry no other terms.</td></tr>`}
      </tbody></table></div>
    </section>`);

  const maxJ = Math.max(1e-6, ...r.related.map((o) => o.jaccard));
  const nodes = [centerNode(t.go_id, "box", t.name, t.namespace)];
  const edges = [];
  r.proteins.forEach((o) => { nodes.push(proteinNode(o)); edges.push({ from: o.uniprot_id, to: t.go_id, arrows: "to", color: { color: cssVar("--line") } }); });
  r.related.forEach((o) => {
    nodes.push(termNode(o));
    edges.push({ from: t.go_id, to: o.go_id, dashes: true, width: 1 + 4 * (o.jaccard / maxJ), color: { color: cssVar("--muted"), opacity: 0.6 } });
  });
  drawKg(nodes, edges, t.go_id);
}

// ---------- graph ----------
function centerNode(id, shape, name, ns) {
  const color = ns ? cssVar("--" + ns.toLowerCase()) : cssVar("--accent");
  return { id, shape, label: shape === "box" ? (name || id).slice(0, 32) : id, size: 22, borderWidth: 3,
    color: { background: color, border: cssVar("--ink") }, font: { color: shape === "box" ? "#fff" : cssVar("--ink"), size: 14, bold: true },
    title: name ? `${id} · ${name}` : id };
}
function termNode(t) {
  return { id: t.go_id, shape: "box", label: (t.name || t.go_id).slice(0, 26), title: `${t.go_id} · ${t.name} · ${fmt(t.protein_count)} proteins`,
    color: { background: cssVar("--" + (t.namespace || "cc").toLowerCase()), border: "transparent" }, font: { color: "#fff", size: 13 } };
}
function proteinNode(o, extra) {
  return { id: o.uniprot_id, shape: "dot", size: 9, label: o.uniprot_id, color: cssVar("--muted"), font: { color: cssVar("--ink"), size: 12 },
    title: [o.uniprot_id, o.protein_name, o.organism, extra].filter(Boolean).join(" · ") };
}
function drawKg(nodes, edges, center) {
  if (kgNet) kgNet.destroy();
  kgNet = new vis.Network($("#kg-graph"), { nodes, edges }, {
    physics: { solver: "forceAtlas2Based", stabilization: { iterations: 250 },
      forceAtlas2Based: { gravitationalConstant: -35, centralGravity: 0.02, springLength: 70 } },
    interaction: { hover: true, tooltipDelay: 150 },
  });
  kgNet.once("stabilizationIterationsDone", () => kgNet.fit({ animation: false }));
  kgNet.on("click", (e) => {
    const id = e.nodes[0];
    if (!id || id === center) return;
    location.hash = id.startsWith("GO:") ? `#kg/go/${id}` : `#kg/protein/${id}`;
  });
  kgNet.on("hoverNode", () => ($("#kg-graph").style.cursor = "pointer"));
  kgNet.on("blurNode", () => ($("#kg-graph").style.cursor = ""));
}
