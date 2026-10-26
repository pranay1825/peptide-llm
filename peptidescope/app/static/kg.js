"use strict";
// Knowledge-graph explorer. Routes: #kg (overview), #kg/protein/<accession>, #kg/go/<GO id>[/<offset>],
// #kg/paper/<PMID>, #kg/ko/<KO>[/<offset>], #kg/pathway/<map id>[/<offset>] (KEGG: local-only layer).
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
const kgKo = (id) => `<a class="kegg-id" href="#kg/ko/${esc(id)}">${esc(id)}</a>`;
const kgPathway = (id) => `<a class="kegg-id" href="#kg/pathway/${esc(id)}">${esc(id)}</a>`;
const keggSite = (path, text) => `<a href="https://www.kegg.jp/${path}" target="_blank" rel="noopener">${text}</a>`;
const kgPaper = (pmid) => `<a class="pmid" href="#kg/paper/${esc(pmid)}">PMID ${esc(pmid)}</a>`;
const pubmed = (pmid, text) => `<a href="https://pubmed.ncbi.nlm.nih.gov/${esc(pmid)}/" target="_blank" rel="noopener">${text}</a>`;
const nsChip = (n) => `<span class="ns ${esc(n)}" title="${esc(ASPECT[n] || "")}">${esc(n || "?")}</span>`;
const cssVar = (v) => getComputedStyle(document.documentElement).getPropertyValue(v).trim();
let kgNet = null, mapNet = null, kgStats = null, kgSeq = 0;
const mapOpts = { aspect: "", size: 150, papers: true, pathways: true };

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
  else if (type === "paper" && id) showPaper(id);
  else if (type === "ko" && id) showKo(id, Math.max(0, parseInt(offset, 10) || 0));
  else if (type === "pathway" && id) showPathway(id, Math.max(0, parseInt(offset, 10) || 0));
  else showOverview();
}
window.addEventListener("hashchange", route);

function kgMain(html) {
  $("#kg-main").innerHTML = html;
  $("#kg-about-kegg").hidden = !kgStats?.kos;
  $("#kg-about-hier").hidden = !kgStats?.go_links;
  $("#kg-about-direct").hidden = !!kgStats?.go_links;
}
function kgLoading() {
  if (kgNet) { kgNet.destroy(); kgNet = null; }
  if (mapNet) { mapNet.destroy(); mapNet = null; }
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
    ...(r.papers || []).map((p) => `<li><a href="#kg/paper/${esc(p.pmid)}"><span class="name">Paper PMID ${esc(p.pmid)}</span></a></li>`),
    ...(r.pathways || []).map((m) => `<li><a href="#kg/pathway/${esc(m.map_id)}"><i class="dot pathway"></i>
      <span class="name">${esc(m.name)} <span class="kegg-id">${esc(m.map_id)}</span></span>
      <span class="count">${fmt(m.protein_count)}</span></a></li>`),
    ...(r.kos || []).map((k) => `<li><a href="#kg/ko/${esc(k.ko)}"><span class="kegg-id">${esc(k.ko)}</span>
      <span class="name">${esc(k.name || "")}</span><span class="count">${fmt(k.protein_count)}</span></a></li>`),
  ];
  ul.innerHTML = items.join("") || `<li class="muted small">No match. Search by UniProt accession (P69905), GO ID (GO:0042742),
    words from a GO term name, or a paper as PMID 19740759${kgStats?.kos ? `; KEGG by KO (K13822), pathway (map00010) or pathway name` : ""}.
    Protein names are not stored in the graph.</li>`;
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
      <p class="note">All of Swiss-Prot as Protein → GO term links. Explore the map below, search on the left, or start from a
        frequently used term; every protein and term links onward, so you can walk the graph one hop at a time.</p>
      <div class="tiles">
        ${tile(fmt(s.proteins), "proteins")}${tile(fmt(s.go_terms), "GO terms")}
        ${tile(fmt(s.edges), "Protein → GO links")}${tile((s.edges / s.proteins).toFixed(1), "GO terms per protein, mean")}
        ${s.papers ? tile(fmt(s.papers), "papers") + tile(fmt(s.supports), "Paper → GO term links") : ""}
        ${s.go_links ? tile(fmt(s.go_links), "GO term → parent links") : ""}
        ${s.kos ? tile(fmt(s.ko_links), "Protein → KEGG KO links") + tile(fmt(s.kos), "KEGG KO groups") + tile(fmt(s.pathways), "KEGG pathways") : ""}
        ${s.predicted_links ? tile(fmt(s.predicted_links), `KO links predicted by KofamScan (${fmt(s.low_confidence_links)} low confidence)`) : ""}
      </div>
      ${s.papers ? `<p class="note">Papers are linked to the GO terms they support, for the protein whose annotation cites them,
        so literature is retrieved per GO term.</p>` : ""}
      ${s.go_links ? `<p class="note">The GO hierarchy links each term to its parents (is_a, part_of) up to the three roots;
        ${fmt(s.go_terms_all - s.go_terms)} broader terms that no protein is annotated with directly complete the paths.</p>` : ""}
      ${s.kos ? `<p class="note">KEGG (on this machine only, not shared): proteins are linked to KEGG Orthology groups and, through them, to
        KEGG reference pathways; each pathway is linked to the GO terms its proteins share most.${s.predicted_links ? ` Of the KO links,
        ${fmt(s.predicted_links)} were predicted by KofamScan for proteins KEGG links to no KO (${linkBadge("predicted")};
        ${linkBadge("low")} when the KO's profile has an F-measure below 0.7).` : ""}</p>` : ""}
    </section>
    <section class="panel">
      <div class="panel-head">
        <h2>Map of the global graph</h2>
        <div class="map-controls">
          <div class="seg" role="group" aria-label="Aspect">${["", ...ASPECT_ORDER].map((a) =>
            `<button type="button" data-aspect="${a}" aria-pressed="${mapOpts.aspect === a}" title="${esc(ASPECT[a] || "All aspects")}">${a || "All"}</button>`).join("")}</div>
          <label class="small muted">Terms <select id="map-size">${[100, 150, 300].map((n) =>
            `<option ${n === mapOpts.size ? "selected" : ""}>${n}</option>`).join("")}</select></label>
          ${s.papers ? `<label class="small muted" title="Overlay the papers that support the most terms on the map">
            <input type="checkbox" id="map-papers" ${mapOpts.papers ? "checked" : ""}> Papers</label>` : ""}
          ${s.kos ? `<label class="small muted" title="Overlay the KEGG pathways associated with the most terms on the map">
            <input type="checkbox" id="map-pathways" ${mapOpts.pathways ? "checked" : ""}> Pathways</label>` : ""}
        </div>
      </div>
      <div id="kg-map" class="kg-graph kg-map"></div>
      <div class="map-foot">
        <span class="legend small">${ASPECT_ORDER.map((a) => `<span><i class="dot ${a}"></i>${esc(ASPECT[a])}</span>`).join("")}
          ${s.papers ? `<span><i class="dot paper"></i>Paper</span>` : ""}
          ${s.kos ? `<span><i class="dot pathway"></i>KEGG pathway</span>` : ""}</span>
        <p class="note" id="map-note"></p>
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
  loadMap();
}

// ---------- map of the whole graph (GO terms linked by shared proteins) ----------
$("#kg-main").addEventListener("click", (e) => {
  const b = e.target.closest("button[data-aspect]"); if (!b) return;
  mapOpts.aspect = b.dataset.aspect;
  document.querySelectorAll("button[data-aspect]").forEach((x) => x.setAttribute("aria-pressed", x === b));
  loadMap();
});
$("#kg-main").addEventListener("change", (e) => {
  if (e.target.id === "map-size") { mapOpts.size = +e.target.value; loadMap(); }
  if (e.target.id === "map-papers") { mapOpts.papers = e.target.checked; loadMap(); }
  if (e.target.id === "map-pathways") { mapOpts.pathways = e.target.checked; loadMap(); }
});

async function loadMap() {
  const tok = kgSeq, el = $("#kg-map"), opts = { ...mapOpts };
  if (mapNet) { mapNet.destroy(); mapNet = null; }
  el.innerHTML = `<p class="muted map-wait">Building the map… a few seconds the first time.</p>`;
  $("#map-note").textContent = "";
  let m;
  try { m = await api(`/api/kg/map?size=${opts.size}${opts.aspect ? `&aspect=${opts.aspect}` : ""}`); } catch (err) {
    if (tok === kgSeq) el.innerHTML = `<p class="error">${esc(err.message)}</p>`;
    return;
  }
  if (tok !== kgSeq || opts.aspect !== mapOpts.aspect || opts.size !== mapOpts.size || opts.papers !== mapOpts.papers || opts.pathways !== mapOpts.pathways) return;
  el.innerHTML = "";
  const ink = cssVar("--ink"), muted = cssVar("--muted");
  const nodes = m.terms.map((t) => {
    const c = cssVar("--" + (t.namespace || "cc").toLowerCase());
    return { id: t.go_id, value: t.protein_count, shape: "dot", label: t.name.length > 30 ? t.name.slice(0, 29) + "…" : t.name,
      title: `${t.name} · ${t.go_id} · ${fmt(t.protein_count)} proteins` + (t.papers != null ? ` · ${fmt(t.papers)} papers` : ""),
      color: { background: c, border: c, highlight: { background: c, border: ink }, hover: { background: c, border: ink } },
      font: { color: ink } };
  });
  const edges = m.links.map((l) => ({ from: l.source, to: l.target, width: 0.5 + 6 * l.jaccard,
    color: { color: muted, highlight: cssVar("--accent"), hover: cssVar("--accent"), opacity: 0.2 + 0.6 * l.jaccard },
    title: `${fmt(l.shared)} shared proteins · Jaccard ${l.jaccard.toFixed(2)}` }));
  // literature overlay: the papers supporting the most of these terms, joined to each term they support
  const papers = opts.papers ? (m.papers || []) : [];
  const accent = cssVar("--accent");
  papers.forEach((p) => {
    nodes.push({ id: "PMID:" + p.pmid, shape: "square", size: 5 + Math.min(10, p.go_ids.length), label: "",
      title: `PMID ${p.pmid} · supports ${p.go_ids.length} of these terms (${fmt(p.annotations)} annotations)`,
      color: { background: accent, border: accent, highlight: { background: accent, border: ink }, hover: { background: accent, border: ink } } });
    p.go_ids.forEach((g) => edges.push({ from: "PMID:" + p.pmid, to: g, dashes: [2, 3], width: 0.6,
      color: { color: accent, highlight: accent, hover: accent, opacity: 0.35 }, title: `PMID ${p.pmid} supports this term` }));
  });
  // KEGG overlay: the pathways associated (by shared proteins) with the most of these terms
  const pathways = opts.pathways ? (m.pathways || []) : [];
  const kegg = cssVar("--kegg");
  pathways.forEach((p) => {
    nodes.push({ id: "PATH:" + p.map_id, shape: "diamond", size: 6 + Math.min(10, p.go_ids.length), label: p.name.length > 24 ? p.name.slice(0, 23) + "…" : p.name,
      title: `${p.name} · ${p.map_id} · KEGG pathway, ${fmt(p.protein_count)} proteins · associated with ${p.go_ids.length} of these terms`,
      font: { color: kegg, size: 12 },
      color: { background: kegg, border: kegg, highlight: { background: kegg, border: ink }, hover: { background: kegg, border: ink } } });
    p.go_ids.forEach((g) => edges.push({ from: "PATH:" + p.map_id, to: g, dashes: [6, 3], width: 0.6 + 4 * p.jaccard[g],
      color: { color: kegg, highlight: kegg, hover: kegg, opacity: 0.45 }, title: `${p.name}: Jaccard ${p.jaccard[g].toFixed(2)} with this term` }));
  });
  mapNet = new vis.Network(el, { nodes, edges }, {
    // square-root sizing: "cytoplasm" (130k proteins) would otherwise shrink every other term to a speck
    nodes: { scaling: { min: 7, max: 38, customScalingFunction: (min, max, total, v) =>
      (max === min ? 0.5 : (Math.sqrt(v) - Math.sqrt(min)) / (Math.sqrt(max) - Math.sqrt(min))),
      label: { enabled: true, min: 13, max: 26, drawThreshold: 5, maxVisible: 30 } } },
    edges: { smooth: { type: "continuous" } },
    physics: { solver: "forceAtlas2Based", stabilization: { iterations: 300 },
      forceAtlas2Based: { gravitationalConstant: -70, centralGravity: 0.01, springLength: 110, avoidOverlap: 0.3 } },
    interaction: { hover: true, tooltipDelay: 120, hideEdgesOnDrag: true },
  });
  mapNet.once("stabilizationIterationsDone", () => { mapNet.setOptions({ physics: false }); mapNet.fit({ animation: false }); });
  mapNet.on("click", (e) => {
    const id = e.nodes[0]; if (!id) return;
    location.hash = nodeHash(id);
  });
  mapNet.on("hoverNode", () => (el.style.cursor = "pointer"));
  mapNet.on("blurNode", () => (el.style.cursor = ""));
  const which = opts.aspect ? `${ASPECT[opts.aspect].toLowerCase()} ` : "";
  $("#map-note").textContent = `The ${m.size} most used ${which}GO terms, which carry ${(100 * m.coverage).toFixed(0)}% of the ` +
    `${opts.aspect ? opts.aspect + " " : ""}protein → GO links. Lines join terms that share proteins, thicker for a larger overlap ` +
    `(Jaccard); the ${fmt(m.links.length)} strongest of ${fmt(m.pairs)} overlapping pairs are drawn. Dot size = number of proteins. ` +
    `Scroll to zoom, drag to pan, click a term to open it.` +
    (papers.length ? ` Squares: the ${papers.length} papers (of ${fmt(m.paper_total)} supporting these terms) that support the most of them; ` +
      `dashed lines join a paper to each term it supports. Hover a term for its paper count; click a paper to open it.` : "") +
    (pathways.length ? ` Diamonds: the ${pathways.length} KEGG pathways (of ${fmt(m.pathway_total)} associated with these terms) linked to the ` +
      `most of them, joined to each term their proteins share (thicker for a larger overlap).` : "");
}

// ---------- protein ----------
async function showProtein(id) {
  const tok = kgLoading();
  let r;
  try {
    [r, kgStats] = await Promise.all([api(`/api/kg/protein/${encodeURIComponent(id)}`), kgStats || api("/api/kg/stats")]);
  } catch (err) { return kgFailed(tok, err); }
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
      <div class="scroll"><table><thead><tr><th>GO term</th><th>Aspect</th><th>Papers behind this annotation</th><th class="num">Proteins with this term</th></tr></thead><tbody>
        ${r.terms.map((t) => `<tr><td>${kgGo(t.go_id)}<br>${esc(t.name)}</td><td>${nsChip(t.namespace)}</td>
          <td class="small">${(t.papers || []).slice(0, 4).map((x) => `${kgPaper(x.pmid)}${x.evidence ? ` <span class="muted">${esc(x.evidence)}</span>` : ""}`).join("<br>")
            + ((t.papers || []).length > 4 ? `<br><span class="muted">+${t.papers.length - 4} more</span>` : "") || `<span class="muted">none</span>`}</td>
          <td class="num">${fmt(t.protein_count)}</td></tr>`).join("")
          || `<tr><td colspan="4" class="muted">No GO terms in Swiss-Prot.</td></tr>`}
      </tbody></table></div>
    </section>
    ${r.kegg?.length || kgStats?.kos ? `<section class="panel">
      <h2>KEGG <span class="count">${r.kegg.length} KO</span></h2>
      <p class="note">KEGG Orthology groups of this protein and the KEGG reference pathways they belong to (on this machine only).
        ${r.kegg.some((k) => linkBadge(k.link)) ? "Predicted: KEGG links this protein to no KO; KofamScan's score for the KO's profile passed its threshold." : ""}</p>
      <div class="scroll"><table><thead><tr><th>KO</th><th>Name</th><th>Pathways</th></tr></thead><tbody>
        ${r.kegg.map((k) => `<tr><td>${kgKo(k.ko)}${linkBadge(k.link) ? `<br>${linkBadge(k.link)}` : ""}</td><td>${esc(k.name || "")}${linkBadge(k.link)
            ? `<br><span class="muted small">KofamScan score ${k.score} ≥ threshold ${k.threshold} · profile F-measure ${k.f_measure.toFixed(2)}</span>` : ""}</td>
          <td class="small">${k.pathways.map((m) => `${kgPathway(m.map_id)} ${esc(m.name)}`).join("<br>") || `<span class="muted">none</span>`}</td></tr>`).join("")
          || `<tr><td colspan="3" class="muted">No KEGG Orthology group (the protein has no KEGG gene, or its gene has no KO).</td></tr>`}
      </tbody></table></div>
    </section>` : ""}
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
  const pathSeen = new Set();
  (r.kegg || []).forEach((k) => {
    nodes.push(koNode(k));
    edges.push(koEdge(p.uniprot_id, k, k.link, 0.7));
    k.pathways.slice(0, 12).forEach((m) => {
      if (!pathSeen.has(m.map_id)) { pathSeen.add(m.map_id); nodes.push(pathwayNode(m)); }
      edges.push({ from: "KO:" + k.ko, to: "PATH:" + m.map_id, arrows: "to", dashes: true, color: { color: cssVar("--kegg"), opacity: 0.5 } });
    });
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
      <p class="muted small">${nsChip(t.namespace)}${t.obsolete ? ` <span class="obsolete" title="Obsolete in the GO release the graph uses">obsolete</span>` : ""}
        · ${fmt(n)} proteins${total ? ` (${((100 * n) / total).toPrecision(2)}% of Swiss-Prot)` : ""}
        ${t.propagated_count != null ? ` · ${fmt(t.propagated_count)} including more specific terms` : ""} ·
        <a href="https://www.ebi.ac.uk/QuickGO/term/${esc(t.go_id)}" target="_blank" rel="noopener">QuickGO ↗</a></p>
      ${t.definition ? `<p class="kg-def"><span class="muted small">Definition (GO):</span> ${esc(t.definition)}</p>` : ""}
      ${r.hierarchy ? `<div class="kg-lineage">${goLineage(r.hierarchy.lineage)}</div>` : ""}
    </section>
    ${r.hierarchy ? goHierarchyPanel(t, r.hierarchy) : ""}
    <section class="panel">
      <h2>Neighbourhood</h2>
      <div id="kg-graph" class="kg-graph"></div>
      <p class="note">Proteins annotated with this term (${r.proteins.length === n ? "all" : `${fmt(from)}–${fmt(to)} of ${fmt(n)}`}) → the term.
        ${r.hierarchy ? "Solid arrows: its parents and largest children in the GO hierarchy (child → parent). " : ""}Dashed: terms most often annotated together with it. Click a node to move there.</p>
    </section>
    <section class="panel">
      <div class="panel-head"><h2>Proteins <span class="count">${fmt(n)}</span></h2>${pager}</div>
      <div class="scroll"><table><thead><tr><th>UniProt</th><th>Protein</th><th>Organism</th><th class="num">Length</th><th class="num">GO terms</th></tr></thead><tbody>
        ${r.proteins.map((o) => `<tr><td>${kgProt(o.uniprot_id)}</td><td>${esc(o.protein_name || "")}</td><td><i>${esc(o.organism || "")}</i></td>
          <td class="num">${fmt(o.sequence_length)}</td><td class="num">${o.go_count}</td></tr>`).join("")
          || `<tr><td colspan="5" class="muted">No protein is annotated with this term directly${t.propagated_count ? `; ${fmt(t.propagated_count)} carry a more specific term below it` : ""}.</td></tr>`}
      </tbody></table></div>
      ${pager ? `<div class="panel-foot">${pager}</div>` : ""}
    </section>
    <section class="panel">
      <h2>Papers supporting this term <span class="count">${fmt(r.paper_count)}</span></h2>
      <p class="note">Papers that a protein's annotation with this term cites in UniProt, newest first${r.paper_count > r.papers.length ? ` (the ${r.papers.length} newest)` : ""}.</p>
      <div class="scroll"><table><thead><tr><th>Paper</th><th>For proteins (evidence)</th></tr></thead><tbody>
        ${r.papers.map((x) => `<tr><td>${pubmed(x.pmid, esc(x.title || "PMID " + x.pmid))}<div class="muted small">${esc(x.journal || "")} ${esc(x.year || "")} · ${kgPaper(x.pmid)}</div></td>
          <td class="small">${x.proteins.slice(0, 6).map((o) => `${kgProt(o.uniprot_id)}${o.evidence ? ` <span class="muted">${esc(o.evidence)}</span>` : ""}`).join(", ")}${x.proteins.length > 6 ? ` <span class="muted">+${x.proteins.length - 6}</span>` : ""}</td></tr>`).join("")
          || `<tr><td colspan="2" class="muted">No annotation with this term cites a PubMed paper (they are electronic or curator inferences).</td></tr>`}
      </tbody></table></div>
    </section>
    ${r.pathways?.length || kgStats?.kos ? `<section class="panel">
      <h2>KEGG pathways associated with it <span class="count">${(r.pathways || []).length}</span></h2>
      <p class="note">Pathways whose proteins (through their KO groups) most often carry this term, by Jaccard overlap; KEGG maps nothing to GO
        directly, so this is an association, not a mapping. Each pathway keeps its 25 strongest terms.</p>
      <div class="scroll"><table><thead><tr><th>Pathway</th><th>Class</th><th class="num">Shared proteins</th><th class="num">Jaccard</th></tr></thead><tbody>
        ${(r.pathways || []).map((m) => `<tr><td>${kgPathway(m.map_id)}<br>${esc(m.name)}</td><td class="small">${esc(m.subcategory || "")}</td>
          <td class="num">${fmt(m.shared)}</td><td class="num">${m.jaccard.toFixed(3)}</td></tr>`).join("")
          || `<tr><td colspan="4" class="muted">No KEGG pathway counts this term among its most shared GO terms.</td></tr>`}
      </tbody></table></div>
    </section>` : ""}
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
  const edges = [], seen = new Set([t.go_id]);
  r.proteins.forEach((o) => { nodes.push(proteinNode(o)); edges.push({ from: o.uniprot_id, to: t.go_id, arrows: "to", color: { color: cssVar("--line") } }); });
  // GO hierarchy: parents above, the largest children below (solid arrows, child -> parent)
  const h = r.hierarchy;
  (h ? [...h.parents.map((p) => [t.go_id, p]), ...h.children.slice(0, 8).map((c) => [c.go_id, c])] : []).forEach(([from, o]) => {
    if (!seen.has(o.go_id)) { seen.add(o.go_id); nodes.push(termNode(o)); }
    edges.push({ from, to: from === t.go_id ? o.go_id : t.go_id, arrows: "to", width: 2, color: { color: cssVar("--ink"), opacity: 0.6 },
      title: `${o.rel === "PART_OF" ? "part of" : o.rel === "REPLACED_BY" ? "replaced by" : "is a"} (GO hierarchy)` });
  });
  r.related.forEach((o) => {
    if (!seen.has(o.go_id)) { seen.add(o.go_id); nodes.push(termNode(o)); }
    edges.push({ from: t.go_id, to: o.go_id, dashes: true, width: 1 + 4 * (o.jaccard / maxJ), color: { color: cssVar("--muted"), opacity: 0.6 } });
  });
  drawKg(nodes, edges, t.go_id);
}

// GO hierarchy: path from the root, parents and children of a term
const REL_NAME = { IS_A: "is a", PART_OF: "part of", REPLACED_BY: "replaced by" };
function goLineage(path) {     // root first; part_of and replaced_by links are named after the lower term
  return path.map((p, i) => (i ? `<span class="sep"> › </span>` : "")
    + (i === path.length - 1 ? `<b>${esc(p.name || p.go_id)}</b>` : `<a href="#kg/go/${esc(p.go_id)}" title="${esc(p.go_id)}">${esc(p.name || p.go_id)}</a>`)
    + (p.rel && p.rel !== "IS_A" ? ` <i class="rel">${esc(REL_NAME[p.rel])} ↑</i>` : "")).join("");
}
function goHierarchyPanel(t, h) {
  const row = (o) => `<tr><td>${kgGo(o.go_id)}<br>${esc(o.name || "")}${o.obsolete ? ` <span class="obsolete">obsolete</span>` : ""}</td>
    <td class="small">${esc(REL_NAME[o.rel] || "")}</td><td class="num">${fmt(o.protein_count)}</td><td class="num">${fmt(o.propagated_count)}</td></tr>`;
  const head = `<thead><tr><th>GO term</th><th>Link</th><th class="num">Proteins</th><th class="num">Incl. more specific</th></tr></thead>`;
  return `<section class="panel">
      <h2>Place in the GO hierarchy</h2>
      <p class="note">From go-basic.obo: is_a and part_of links up to the root${t.obsolete ? "; an obsolete term links to its replacement, when GO names one" : ""}.
        A protein annotated with a term also has every term above it.</p>
      <div class="split">
        <div><h3>Parents <span class="count">${h.parents.length}</span></h3>
          <div class="scroll"><table>${head}<tbody>${h.parents.map(row).join("")
            || `<tr><td colspan="4" class="muted">${t.obsolete ? "Obsolete, and GO names no single replacement." : "None: this is a root of the ontology."}</td></tr>`}</tbody></table></div></div>
        <div><h3>Children <span class="count">${fmt(h.child_count)}</span></h3>
          <div class="scroll"><table>${head}<tbody>${h.children.map(row).join("")
            || `<tr><td colspan="4" class="muted">None: no more specific term.</td></tr>`}</tbody></table></div>
          ${h.child_count > h.children.length ? `<p class="note">The ${h.children.length} with the most proteins (including more specific terms) are shown.</p>` : ""}</div>
      </div>
    </section>`;
}

// ---------- paper ----------
async function showPaper(pmid) {
  const tok = kgLoading();
  let r;
  try { r = await api(`/api/kg/paper/${encodeURIComponent(pmid)}`); } catch (err) { return kgFailed(tok, err); }
  if (tok !== kgSeq) return;
  const a = r.record || {}, names = r.names || {};
  const nProt = new Set(r.terms.flatMap((t) => t.proteins.map((o) => o.uniprot_id))).size;
  kgMain(`
    <section class="panel">
      <div class="kind">Paper</div>
      <h2 class="kg-title">${pubmed(r.pmid, esc(a.title || "PMID " + r.pmid))}</h2>
      <p class="muted small">${[esc(a.journal || ""), esc(a.year || ""), `PMID ${esc(r.pmid)}`, a.doi && `doi:${esc(a.doi)}`].filter(Boolean).join(" · ")}
        · supports ${r.terms.length} GO term${r.terms.length === 1 ? "" : "s"} for ${nProt} protein${nProt === 1 ? "" : "s"}</p>
      ${a.abstract ? `<p class="kg-function">${esc(a.abstract.length > 900 ? a.abstract.slice(0, 900) + "…" : a.abstract)}</p>` : ""}
    </section>
    <section class="panel">
      <h2>Neighbourhood</h2>
      <div id="kg-graph" class="kg-graph"></div>
      <p class="note">This paper → the GO terms it supports; dashed: the proteins whose annotation with that term cites it. Click a node to move there.</p>
    </section>
    <section class="panel">
      <h2>GO annotations it supports <span class="count">${r.terms.length}</span></h2>
      <div class="scroll"><table><thead><tr><th>GO term</th><th>Aspect</th><th>For proteins (evidence)</th></tr></thead><tbody>
        ${r.terms.map((t) => `<tr><td>${kgGo(t.go_id)}<br>${esc(t.name)}</td><td>${nsChip(t.namespace)}</td>
          <td class="small">${t.proteins.map((o) => `${kgProt(o.uniprot_id)} ${esc(names[o.uniprot_id]?.protein_name || "")}${o.evidence ? ` <span class="muted">${esc(o.evidence)}</span>` : ""}`).join("<br>")}</td></tr>`).join("")}
      </tbody></table></div>
    </section>`);
  const id = "PMID:" + r.pmid;
  const nodes = [{ id, shape: "box", label: `PMID ${r.pmid}`, borderWidth: 3, color: { background: cssVar("--accent"), border: cssVar("--ink") },
    font: { color: "#fff", size: 14, bold: true }, title: a.title || id }];
  const edges = [], seen = new Set();
  r.terms.slice(0, MAX_GRAPH_TERMS).forEach((t) => {
    nodes.push(termNode(t));
    edges.push({ from: id, to: t.go_id, arrows: "to", color: { color: cssVar("--line") } });
    t.proteins.forEach((o) => {
      if (!seen.has(o.uniprot_id)) { seen.add(o.uniprot_id); nodes.push(proteinNode({ ...o, ...(names[o.uniprot_id] || {}) })); }
      edges.push({ from: o.uniprot_id, to: t.go_id, dashes: true, color: { color: cssVar("--muted"), opacity: 0.6 } });
    });
  });
  drawKg(nodes, edges, id);
}

// ---------- KEGG: KO group ----------
function proteinPager(base, offset, page, shown, total) {
  const from = total ? offset + 1 : 0, to = offset + shown;
  const link = (o, label) => `<a href="${base}/${o}">${label}</a>`;
  return total > page ? `<span class="pager small">
      ${offset > 0 ? link(Math.max(0, offset - page), "← Previous") : ""}
      <span class="muted">${fmt(from)}–${fmt(to)} of ${fmt(total)}</span>
      ${to < total ? link(offset + page, "Next →") : ""}</span>` : "";
}
const proteinTable = (rows) => `<div class="scroll"><table><thead><tr><th>UniProt</th><th>Protein</th><th>Organism</th><th class="num">Length</th><th class="num">GO terms</th></tr></thead><tbody>
  ${rows.map((o) => `<tr><td>${kgProt(o.uniprot_id)}${linkBadge(o.link) ? `<br>${linkBadge(o.link)}` : ""}</td><td>${esc(o.protein_name || "")}</td><td><i>${esc(o.organism || "")}</i></td>
    <td class="num">${fmt(o.sequence_length)}</td><td class="num">${o.go_count}</td></tr>`).join("")}</tbody></table></div>`;

async function showKo(id, offset) {
  const tok = kgLoading();
  let r;
  try { r = await api(`/api/kg/ko/${encodeURIComponent(id)}?offset=${offset}`); } catch (err) { return kgFailed(tok, err); }
  if (tok !== kgSeq) return;
  const k = r.ko, n = k.protein_count;
  const pager = proteinPager(`#kg/ko/${esc(k.ko)}`, r.offset, r.page, r.proteins.length, n);
  kgMain(`
    <section class="panel">
      <div class="kind">KEGG Orthology group</div>
      <h2 class="kg-title"><span class="kegg-id">${esc(k.ko)}</span> ${esc(k.name || "")}</h2>
      <p class="muted small">${fmt(n)} Swiss-Prot proteins${k.predicted_count ? ` (${fmt(k.predicted_count)} predicted by KofamScan)` : ""} ·
        ${r.pathways.length} pathway${r.pathways.length === 1 ? "" : "s"} · ${keggSite(`entry/${esc(k.ko)}`, "KEGG ↗")}</p>
      ${k.predicted_count ? `<p class="note">KofamScan assigned this KO to ${fmt(k.predicted_count)} protein${k.predicted_count === 1 ? "" : "s"} KEGG links to no KO
        (score above the KO's threshold); its profile's F-measure is ${k.f_measure.toFixed(2)}${k.low_confidence_count
          ? `, below 0.7: ${linkBadge("low")}, about 59% of such predictions agreed with KEGG in validation` : ""}.</p>` : ""}
    </section>
    <section class="panel">
      <h2>Neighbourhood</h2>
      <div id="kg-graph" class="kg-graph"></div>
      <p class="note">Proteins in this KO group (${r.proteins.length === n ? "all" : `${fmt(r.offset + 1)}–${fmt(r.offset + r.proteins.length)} of ${fmt(n)}`}) → the KO → its pathways. Click a node to move there.</p>
    </section>
    <section class="panel">
      <h2>Pathways <span class="count">${r.pathways.length}</span></h2>
      <div class="scroll"><table><thead><tr><th>Pathway</th><th>Class</th><th class="num">Proteins</th></tr></thead><tbody>
        ${r.pathways.map((m) => `<tr><td>${kgPathway(m.map_id)}<br>${esc(m.name)}</td><td class="small">${esc(m.category || "")}<br><span class="muted">${esc(m.subcategory || "")}</span></td>
          <td class="num">${fmt(m.protein_count)}</td></tr>`).join("") || `<tr><td colspan="3" class="muted">This KO is in no KEGG pathway map.</td></tr>`}
      </tbody></table></div>
    </section>
    <section class="panel">
      <div class="panel-head"><h2>Proteins <span class="count">${fmt(n)}</span></h2>${pager}</div>
      ${proteinTable(r.proteins)}
      ${pager ? `<div class="panel-foot">${pager}</div>` : ""}
    </section>`);
  const center = "KO:" + k.ko;
  const nodes = [{ ...koNode(k), borderWidth: 3, size: 22, font: { color: cssVar("--ink"), size: 14, bold: true } }];
  const edges = [];
  r.proteins.forEach((o) => { nodes.push(proteinNode(o)); edges.push(koEdge(o.uniprot_id, k, o.link, 1, cssVar("--line"))); });
  r.pathways.slice(0, MAX_GRAPH_TERMS).forEach((m) => { nodes.push(pathwayNode(m)); edges.push({ from: center, to: "PATH:" + m.map_id, arrows: "to", color: { color: cssVar("--kegg"), opacity: 0.6 } }); });
  drawKg(nodes, edges, center);
}

// ---------- KEGG: pathway ----------
async function showPathway(id, offset) {
  const tok = kgLoading();
  let r;
  try { r = await api(`/api/kg/pathway/${encodeURIComponent(id)}?offset=${offset}`); } catch (err) { return kgFailed(tok, err); }
  if (tok !== kgSeq) return;
  const m = r.pathway, n = m.protein_count;
  const pager = proteinPager(`#kg/pathway/${esc(m.map_id)}`, r.offset, r.page, r.proteins.length, n);
  kgMain(`
    <section class="panel">
      <div class="kind">KEGG pathway · ${esc(m.category || "")}</div>
      <h2 class="kg-title"><span class="kegg-id">${esc(m.map_id)}</span> ${esc(m.name)}</h2>
      <p class="muted small">${esc(m.subcategory || "")} · ${fmt(r.ko_count)} KO groups with Swiss-Prot proteins · ${fmt(n)} proteins ·
        ${keggSite(`pathway/${esc(m.map_id)}`, "KEGG map ↗")}</p>
      ${m.predicted_count ? `<p class="note">${fmt(m.predicted_count)} of the proteins are in it only through KOs predicted by KofamScan
        (${linkBadge("predicted")})${m.low_confidence_count ? `, ${fmt(m.low_confidence_count)} only through ${linkBadge("low")} ones` : ""}.</p>` : ""}
    </section>
    <section class="panel">
      <h2>Neighbourhood</h2>
      <div id="kg-graph" class="kg-graph"></div>
      <p class="note">KO groups in this pathway${r.ko_count > 30 ? " (the 30 with the most proteins)" : ""} → the pathway → the GO terms most associated with it
        (dashed, thicker for a larger overlap). Click a node to move there.</p>
    </section>
    <section class="panel">
      <h2>GO terms associated with it <span class="count">${r.terms.length}</span></h2>
      <p class="note">GO terms most often carried by this pathway's proteins, by Jaccard overlap (shared proteins ÷ proteins in either).
        KEGG maps nothing to GO directly, so this is an association computed from the graph (from KEGG's own links; KofamScan predictions are not counted).</p>
      <div class="scroll"><table><thead><tr><th>GO term</th><th>Aspect</th><th class="num">Shared proteins</th><th class="num">Jaccard</th></tr></thead><tbody>
        ${r.terms.map((t) => `<tr><td>${kgGo(t.go_id)}<br>${esc(t.name)}</td><td>${nsChip(t.namespace)}</td><td class="num">${fmt(t.shared)}</td>
          <td class="num">${t.jaccard.toFixed(3)}</td></tr>`).join("") || `<tr><td colspan="4" class="muted">No associated GO terms.</td></tr>`}
      </tbody></table></div>
    </section>
    <section class="panel">
      <h2>KO groups <span class="count">${fmt(r.ko_count)}</span></h2>
      <p class="note">By number of Swiss-Prot proteins${r.ko_count > r.kos.length ? ` (the ${r.kos.length} largest)` : ""}.</p>
      <div class="scroll"><table><thead><tr><th>KO</th><th>Name</th><th class="num">Proteins</th></tr></thead><tbody>
        ${r.kos.map((k) => `<tr><td>${kgKo(k.ko)}</td><td>${esc(k.name || "")}${k.low_confidence_count ? ` ${linkBadge("low", `low confidence, F ${k.f_measure.toFixed(2)}`)}` : ""}</td>
          <td class="num">${fmt(k.protein_count)}${k.predicted_count ? `<br><span class="muted small">${fmt(k.predicted_count)} predicted</span>` : ""}</td></tr>`).join("")}
      </tbody></table></div>
    </section>
    <section class="panel">
      <div class="panel-head"><h2>Proteins <span class="count">${fmt(n)}</span></h2>${pager}</div>
      ${proteinTable(r.proteins)}
      ${pager ? `<div class="panel-foot">${pager}</div>` : ""}
    </section>`);
  const center = "PATH:" + m.map_id;
  const nodes = [{ ...pathwayNode(m), borderWidth: 3, size: 24, font: { color: cssVar("--ink"), size: 14, bold: true } }];
  const edges = [];
  const maxJ = Math.max(1e-6, ...r.terms.map((t) => t.jaccard));
  r.kos.slice(0, 30).forEach((k) => { nodes.push(koNode(k)); edges.push({ from: "KO:" + k.ko, to: center, arrows: "to", color: { color: cssVar("--kegg"), opacity: 0.6 } }); });
  r.terms.forEach((t) => { nodes.push(termNode(t)); edges.push({ from: center, to: t.go_id, dashes: true, width: 1 + 4 * (t.jaccard / maxJ), color: { color: cssVar("--muted"), opacity: 0.6 } }); });
  drawKg(nodes, edges, center);
}

// ---------- graph ----------
function nodeHash(id) {
  if (id.startsWith("GO:")) return `#kg/go/${id}`;
  if (id.startsWith("PMID:")) return `#kg/paper/${id.slice(5)}`;
  if (id.startsWith("KO:")) return `#kg/ko/${id.slice(3)}`;
  if (id.startsWith("PATH:")) return `#kg/pathway/${id.slice(5)}`;
  return `#kg/protein/${id}`;
}
function koNode(k) {
  const c = cssVar("--kegg");
  return { id: "KO:" + k.ko, shape: "dot", size: 10, label: k.ko, color: { background: cssVar("--panel"), border: c },
    borderWidth: 2, font: { color: cssVar("--ink"), size: 12 }, title: [k.ko, k.name, k.protein_count != null && `${fmt(k.protein_count)} proteins`,
      k.predicted_count && `${fmt(k.predicted_count)} predicted by KofamScan (profile F-measure ${k.f_measure.toFixed(2)})`].filter(Boolean).join(" · ") };
}
// Protein -> KO: dashed when KofamScan predicted it, red when that prediction is low confidence
function koEdge(from, k, link, opacity, color) {
  const pred = link === "predicted" || link === "low";
  return { from, to: "KO:" + k.ko, arrows: "to", dashes: pred, title: pred ? LINK_TITLE[link] : undefined,
    color: { color: link === "low" ? cssVar("--danger") : color || cssVar("--kegg"), opacity } };
}
function pathwayNode(m) {
  return { id: "PATH:" + m.map_id, shape: "diamond", size: 11, label: (m.name || m.map_id).slice(0, 26), color: cssVar("--kegg"),
    font: { color: cssVar("--ink"), size: 12 }, title: [m.map_id, m.name, m.subcategory].filter(Boolean).join(" · ") };
}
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
    location.hash = nodeHash(id);
  });
  kgNet.on("hoverNode", () => ($("#kg-graph").style.cursor = "pointer"));
  kgNet.on("blurNode", () => ($("#kg-graph").style.cursor = ""));
}
