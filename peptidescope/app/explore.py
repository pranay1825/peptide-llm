"""Knowledge-graph explorer: browse the global Protein -> GO graph behind the annotations.

Search a UniProt accession, GO ID or GO term name, then walk the graph one hop at a time:
a protein shows its GO terms and the proteins sharing its most specific terms; a GO term shows
its proteins (paged) and the terms most often annotated together with it. Works on either
knowledge-graph backend (app/kg.py).
"""

import re

from .kg import kg

SPECIFIC = 5000     # GO terms on at most this many proteins count as specific (for "shared terms")
CO_SAMPLE = 5000    # co-annotation counts use at most this many of a term's proteins
PAGE = 50
ASPECTS = {"BP": 0, "MF": 1, "CC": 2}

GO_ID = re.compile(r"^(GO:)?(\d{1,7})$", re.I)
ACCESSION = re.compile(r"^[A-Z0-9]{1,10}(-\d+)?$")

_stats = None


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
    out = {"proteins": [], "go_terms": []}
    if not q:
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
    return out


def protein(acc):
    p, terms = kg.protein(acc)
    if not p:
        return None
    terms.sort(key=lambda t: (ASPECTS.get(t["namespace"], 3), t["protein_count"], t["go_id"]))
    similar = [{**o, "shared": n} for o, n in kg.shared_specific(acc, SPECIFIC, 12)]
    return {"protein": p, "terms": terms, "similar": similar, "specific_max": SPECIFIC}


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
        "term": t,
        "proteins": kg.term_proteins(go_id, offset, PAGE),
        "offset": offset, "page": PAGE,
        "related": related[:12],
        "related_sampled": sample < n, "related_sample": sample,
    }
