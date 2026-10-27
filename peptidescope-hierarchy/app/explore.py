"""Knowledge-graph explorer: browse the global Protein -> GO graph behind the annotations.

Search a UniProt accession, GO ID or GO term name, then walk the graph one hop at a time:
a protein shows its GO terms (with the papers behind each) and the proteins sharing its most
specific terms; a GO term shows its proteins (paged), the papers supporting it and the terms most
often annotated together with it; a paper shows the GO annotations it supports. With the KEGG layer
(local use only), a protein also shows its KO groups and pathways, a KO its pathways and proteins,
and a pathway its KOs, proteins and the GO terms most associated with it; KofamScan-predicted links
are marked ("predicted", or "low" for low-confidence ones). With the GO hierarchy, a GO
term also shows its parents, children and path to the root, and how many proteins carry it or a more
specific term. Works on either knowledge-graph backend (app/kg.py).
"""

import re

from .kg import LINKS, definition, kg, link

SPECIFIC = 5000     # GO terms on at most this many proteins count as specific (for "shared terms")
CO_SAMPLE = 5000    # co-annotation counts use at most this many of a term's proteins
PAGE = 50
ASPECTS = {"BP": 0, "MF": 1, "CC": 2}

GO_ID = re.compile(r"^(GO:)?(\d{1,7})$", re.I)
PMID = re.compile(r"^pmid:?\s*(\d{1,9})$", re.I)
TERM_PAPERS = 50
KO_ID = re.compile(r"^K\d{1,5}$", re.I)
MAP_ID = re.compile(r"^(map)?(\d{5})$", re.I)
PATHWAY_KOS = 80
ACCESSION = re.compile(r"^[A-Z0-9]{1,10}(-\d+)?$")

MAP_SIZES = (100, 150, 300)
MAP_LINKS_PER_TERM = 3      # the map keeps about this many links per term, strongest overlap first
MAP_PAPERS = 40             # papers overlaid on the map: those supporting the most of its terms
MAP_PATHWAYS = 25           # KEGG pathways overlaid on the map: those associated with the most of its terms

_stats = None
_maps = {}


def stats():
    """Graph-wide counts and the most used GO terms per aspect (the graph is static, so cached)."""
    global _stats
    if _stats is None:
        _stats = {**kg.counts(), "namespaces": [
            {"namespace": ns, "terms": n, "edges": e, "top": kg.top_terms(ns, 8)}
            for ns, n, e in kg.namespaces()]}
    return _stats


def search(q, limit=12):
    """Proteins by accession prefix; GO terms by ID (prefix, or exact for bare digits) or name."""
    q = q.strip()
    out = {"proteins": [], "go_terms": [], "papers": [], "kos": [], "pathways": []}
    if not q:
        return out
    if (p := PMID.match(q)) and kg.paper(int(p.group(1))):
        out["papers"] = [{"pmid": p.group(1)}]
        return out
    m = GO_ID.match(q)
    if m and m.group(1):
        out["go_terms"] = kg.terms_by_id("GO:" + m.group(2), limit)
    elif m and q.isdigit():
        out["go_terms"] = kg.terms_by_id(f"GO:{int(q):07d}", 1)
    if ACCESSION.match(q.upper()) and not q.isdigit() and not (m and m.group(1)):
        out["proteins"] = kg.find_proteins(q.upper(), limit)
    if len(q) >= 3 and not m:
        out["go_terms"] = kg.terms_by_name(q, limit)
    if KO_ID.match(q):
        out["kos"] = kg.find_kos(q.upper(), limit)
    if (mm := MAP_ID.match(q)):
        out["pathways"] = kg.find_pathways("map" + mm.group(2), limit)
    elif len(q) >= 3 and not m:
        out["pathways"] = kg.find_pathways(q, limit)
    return out


def protein(acc):
    p, terms = kg.protein(acc)
    if not p:
        return None
    terms.sort(key=lambda t: (ASPECTS.get(t["namespace"], 3), t["protein_count"], t["go_id"]))
    papers = {}
    for go_id, pmid, evidence in kg.protein_papers(acc):
        papers.setdefault(go_id, []).append({"pmid": str(pmid), "evidence": evidence})
    for t in terms:
        t["papers"] = sorted(papers.get(t["go_id"], []), key=lambda x: -int(x["pmid"]))
    similar = [{**o, "shared": n} for o, n in kg.shared_specific(acc, SPECIFIC, 12)]
    return {"protein": p, "terms": terms, "similar": similar, "specific_max": SPECIFIC, "kegg": protein_kegg(acc)}


def protein_kegg(acc):
    """A protein's KO groups, each with its pathways and how the protein is linked to it (KEGG, or a
    KofamScan prediction with its score, the KO's threshold and the profile's F-measure)."""
    kos = {}
    for _, ko, name, map_id, map_name, category, subcategory, _size, source, score, threshold, f, low in kg.kegg_rows([acc]):
        k = kos.setdefault(ko, {"ko": ko, "name": name, "pathways": [], "link": LINKS[link(source, low)],
                                "score": score, "threshold": threshold, "f_measure": f})
        if map_id:
            k["pathways"].append({"map_id": map_id, "name": map_name, "category": category, "subcategory": subcategory})
    for k in kos.values():
        k["pathways"].sort(key=lambda m: m["map_id"])
    return sorted(kos.values(), key=lambda k: k["ko"])


def go_term(go_id, offset=0):
    t = kg.term(go_id)
    if not t:
        return None
    n = t["protein_count"]
    sample = min(n, CO_SAMPLE)
    scale = n / sample if sample else 0
    related = []
    for other, c in kg.co_terms(go_id, CO_SAMPLE):
        shared = min(c * scale, n, other["protein_count"])       # estimated from the sample
        jaccard = shared / (n + other["protein_count"] - shared)
        related.append({**other, "shared": round(shared), "fraction": c / sample, "jaccard": jaccard})
    related.sort(key=lambda r: (-r["jaccard"], r["go_id"]))
    return {
        "term": {**t, "definition": definition(go_id)},
        "proteins": kg.term_proteins(go_id, offset, PAGE),
        "offset": offset, "page": PAGE,
        "related": related[:12],
        "related_sampled": sample < n, "related_sample": sample,
        "papers": term_papers(go_id), "paper_count": kg.term_paper_count(go_id),
        "pathways": [{**m, "shared": n, "jaccard": j} for m, n, j in kg.term_pathways(go_id)],
        **go_hierarchy(go_id, t),
    }


def go_hierarchy(go_id, t):
    """Parents, children and lineage of a term, plus its propagated protein count (empty without the
    hierarchy layer)."""
    if not kg.hierarchy:
        return {}
    h = kg.hierarchy.term(go_id)
    t.update(propagated_count=h["propagated_count"], obsolete=h["obsolete"])
    return {"hierarchy": kg.hierarchy.neighbourhood(go_id)}


def term_papers(go_id):
    """The newest papers supporting a GO term, each with the proteins whose annotation it backs."""
    out = {}
    for pmid, acc, evidence in kg.term_papers(go_id, TERM_PAPERS * 4):
        paper = out.setdefault(str(pmid), {"pmid": str(pmid), "proteins": []})
        paper["proteins"].append({"uniprot_id": acc, "evidence": evidence})
    return list(out.values())[:TERM_PAPERS]


def paper(pmid):
    """The GO annotations a paper supports, grouped by GO term."""
    terms = {}
    for t, acc, evidence in kg.paper(pmid):
        terms.setdefault(t["go_id"], {**t, "proteins": []})["proteins"].append({"uniprot_id": acc, "evidence": evidence})
    if not terms:
        return None
    return {"pmid": str(pmid), "terms": sorted(terms.values(), key=lambda t: (ASPECTS.get(t["namespace"], 3), t["go_id"]))}


def ko(ko_id, offset=0):
    k, pathways = kg.ko(ko_id)
    if not k:
        return None
    return {"ko": k, "pathways": sorted(pathways, key=lambda m: m["map_id"]),
            "proteins": kg.ko_proteins(ko_id, offset, PAGE), "offset": offset, "page": PAGE}


def pathway(map_id, offset=0):
    m = kg.pathway(map_id)
    if not m:
        return None
    kos = kg.pathway_kos(map_id)
    return {"pathway": m, "kos": kos[:PATHWAY_KOS], "ko_count": len(kos),
            "proteins": kg.pathway_proteins(map_id, offset, PAGE), "offset": offset, "page": PAGE,
            "terms": [{**t, "shared": n, "jaccard": j} for t, n, j in kg.pathway_terms(map_id)]}


def term_map(aspect=None, size=150):
    """The most used GO terms, linked by shared proteins: a map of the whole graph at term level.

    Links are ranked by Jaccard overlap; the strongest size x MAP_LINKS_PER_TERM are kept, plus each
    term's best link so no term floats alone. Cached: the graph does not change while the app runs.
    """
    key = (aspect, size)
    if key in _maps:
        return _maps[key]
    terms = kg.top_terms(aspect, size)
    count = {t["go_id"]: t["protein_count"] for t in terms}
    links = []
    for a, b, shared in kg.term_pairs(list(count)):
        links.append({"source": a, "target": b, "shared": shared,
                      "jaccard": shared / (count[a] + count[b] - shared)})
    links.sort(key=lambda l: (-l["jaccard"], l["source"], l["target"]))
    keep = links[: size * MAP_LINKS_PER_TERM]
    linked = {x for l in keep for x in (l["source"], l["target"])}
    for l in links[len(keep):]:
        for x in (l["source"], l["target"]):
            if x not in linked:
                keep.append(l)
                linked.update((l["source"], l["target"]))
    total = stats()["edges"] if aspect is None else next(
        (n["edges"] for n in stats()["namespaces"] if n["namespace"] == aspect), 0)
    # literature: each term's paper count, and the papers that tie the most map terms together
    by_paper, term_papers = {}, {}
    for pmid, go_id, n in kg.term_paper_links(list(count)):
        by_paper.setdefault(pmid, {})[go_id] = n
        term_papers[go_id] = term_papers.get(go_id, 0) + 1
    for t in terms:
        t["papers"] = term_papers.get(t["go_id"], 0)
    top = sorted(by_paper.items(), key=lambda kv: (-len(kv[1]), -sum(kv[1].values()), -kv[0]))[:MAP_PAPERS]
    papers = [{"pmid": str(pmid), "go_ids": sorted(links), "annotations": sum(links.values())} for pmid, links in top]
    # KEGG: the pathways associated (by shared proteins) with the most map terms, overview maps aside
    by_map = {}
    for m, go_id, shared, jaccard in kg.term_pathway_links(list(count)):
        if m["subcategory"] != "Global and overview maps":
            by_map.setdefault(m["map_id"], {**m, "go_ids": {}})["go_ids"][go_id] = jaccard
    top = sorted(by_map.values(), key=lambda m: (-len(m["go_ids"]), -sum(m["go_ids"].values()), m["map_id"]))[:MAP_PATHWAYS]
    pathways = [{**m, "go_ids": sorted(m["go_ids"]), "jaccard": m["go_ids"]} for m in top]
    _maps[key] = {"aspect": aspect, "size": size, "terms": terms, "links": keep, "pairs": len(links),
                  "coverage": sum(count.values()) / total if total else 0,
                  "papers": papers, "paper_total": len(by_paper),
                  "pathways": pathways, "pathway_total": len(by_map)}
    return _maps[key]
