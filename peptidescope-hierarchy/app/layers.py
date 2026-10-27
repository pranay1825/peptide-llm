"""Graph layers: protein -> GO -> protein -> GO, outward from the query's FAISS neighbours.

Layer 1 is what the annotation always used: the GO terms of the neighbours, each counted once per neighbour
carrying it (its support). Layer 2 walks on through the knowledge graph: from each layer-1 term to the other
Swiss-Prot proteins annotated with it, then from those proteins to their own GO terms. Layers 3 and 4 (MAX_LAYERS,
default 4) walk on the same way from the previous layer's terms: protein -> GO -> protein -> GO -> protein -> GO ->
protein -> GO. Each layer follows its LAYER_FOLLOW (100) strongest terms that are specific enough.

Weights, so that what lies further from the query, or is reached through vaguer terms, counts for less:
  - a term passes its score on to the proteins carrying it, split evenly over all of them (score / protein count):
    a term on 20 proteins passes a lot to each, one on 50,000 almost nothing. Terms on more than LAYER_TERM_CAP
    proteins are not followed at all (each protein's share would be negligible);
  - the LAYER_PROTEINS proteins with the largest shares make up the layer, their weights scaled to add up to the
    number of neighbours, so a layer's GO support is on the scale of layer 1's counts;
  - beyond layer 1, a term's support is also scaled by how specific it is: in full for terms on at most
    SPECIFIC proteins, falling with the logarithm of the protein count to nothing at LAYER_TERM_CAP (layer 1 is the
    neighbours' own annotations and keeps its plain counts);
  - each layer counts LAYER_DECAY times the one before it (1, 0.5, 0.25, ...).
weighted support = sum over the layers of LAYER_DECAY^(layer - 1) x the term's support in that layer.

A protein already in an earlier layer (the neighbours, for layer 2) is not counted again.
"""

import math
from collections import defaultdict

from .config import settings
from .hierarchy import ROOTS

SPECIFIC = 100     # beyond layer 1, terms on at most this many proteins count in full
TOP_SHOWN = 15     # proteins and terms per layer sent to the browser (GO tab panel, evidence graph)


def specificity(count):
    """1 for terms on at most SPECIFIC proteins, falling with log(protein count) to 0 at LAYER_TERM_CAP."""
    cap = settings.layer_term_cap
    if not count or count <= SPECIFIC:
        return 1.0
    if count >= cap:
        return 0.0
    return 1 - math.log(count / SPECIFIC) / math.log(cap / SPECIFIC)


def expand(kg, found, ranked):
    """found: the neighbours present in the graph; ranked: their GO terms (layer 1, from kg.rank).

    Returns (every term, ranked by weighted support; a summary of the layers). Each term gains layer_support
    (its support in each layer), weighted_support, layer (the first layer that reaches it) and layer_proteins
    ({layer: the strongest proteins of that layer carrying it})."""
    decay, n = settings.layer_decay, len(found)
    terms = {t["go_id"]: t for t in ranked}             # layer-1 entries keep everything kg.rank gave them
    for t in ranked:
        t["layer_support"] = [float(t["support"])]
    scores = {t["go_id"]: float(t["support"]) for t in ranked}
    counts = {t["go_id"]: t.get("protein_count") or 0 for t in ranked}
    seen = {p["uniprot_id"] for p in found}
    layers = []
    for layer in range(2, settings.max_layers + 1):
        # the previous layer's strongest terms that are specific enough to follow (deeper layers reach thousands)
        followed = sorted((g for g, s in scores.items() if s > 0 and 0 < counts.get(g, 0) <= settings.layer_term_cap),
                          key=lambda g: (-scores[g], g))[:settings.layer_follow]
        if not followed or not n:
            break
        share, via = defaultdict(float), defaultdict(dict)
        for go_id, acc in kg.term_members(followed, settings.layer_term_cap):
            if acc not in seen:
                share[acc] += scores[go_id] / counts[go_id]
                via[acc][go_id] = scores[go_id] / counts[go_id]      # what each term passed on to this protein
        top = sorted(share, key=lambda a: (-share[a], a))[:settings.layer_proteins]
        if not top:
            break
        total = sum(share[a] for a in top)
        weight = {a: n * share[a] / total for a in top}
        seen.update(top)

        support, carriers, carried = defaultdict(float), defaultdict(list), defaultdict(list)
        for row in kg.rows(top):
            for t in row["terms"]:
                g = t["go_id"]
                spec = specificity(t.get("protein_count"))
                if g in ROOTS or not spec:
                    continue
                support[g] += weight[row["id"]] * spec
                carriers[g].append(row["id"])
                carried[row["id"]].append(g)
                counts.setdefault(g, t.get("protein_count") or 0)
                if g not in terms:
                    terms[g] = {**t, "support": 0, "supporting_proteins": [], "papers": [], "max_faiss_similarity": None,
                                "layer_support": [0.0] * (layer - 1)}
        for g, t in terms.items():
            t["layer_support"] += [0.0] * (layer - 1 - len(t["layer_support"]))
            t["layer_support"].append(round(support.get(g, 0.0), 3))
            if g in carriers:
                t.setdefault("layer_proteins", {})[str(layer)] = sorted(carriers[g], key=lambda a: -weight[a])[:6]
        # literature for the terms this layer adds (first reached here): the papers the knowledge graph links to their
        # annotation on this layer's proteins (Paper -SUPPORTS-> GO term, for that protein), marked with the layer
        added = {g for g in carriers if not any(terms[g]["layer_support"][:layer - 1])}
        if added and getattr(kg, "literature", True):
            for go_id, acc, pmid, evidence in kg.papers(top):
                if go_id in added:
                    terms[go_id]["papers"].append({"pmid": str(pmid), "uniprot_id": acc, "evidence": evidence, "layer": layer})
        # for the GO tab and the evidence graph: the layer's strongest proteins (the terms that reached them, most
        # passed on first, and the terms they carry) and the terms with the most support in this layer
        strongest = sorted(support, key=lambda g: (-support[g], g))[:TOP_SHOWN]
        layers.append({
            "layer": layer, "weight": decay ** (layer - 1), "followed_terms": len(followed), "reached": len(share),
            "proteins": len(top),
            "top": [{"uniprot_id": a, "weight": round(weight[a], 3),
                     "via": sorted(via[a], key=lambda g: -via[a][g])[:6],
                     "carries": sorted(carried[a], key=lambda g: -support[g])[:60]} for a in top[:TOP_SHOWN]],
            "terms": [{"go_id": g, "name": terms[g].get("name"), "namespace": terms[g].get("namespace"),
                       "protein_count": counts.get(g), "support": round(support[g], 3),
                       "earlier": any(terms[g]["layer_support"][:layer - 1]),
                       "carriers": sorted(carriers[g], key=lambda a: -weight[a])[:8]} for g in strongest]})
        scores = dict(support)

    for t in terms.values():
        ls = t["layer_support"] = t["layer_support"] + [0.0] * (len(layers) + 1 - len(t["layer_support"]))
        t["weighted_support"] = round(sum(s * decay ** i for i, s in enumerate(ls)), 3)
        t["layer"] = next((i + 1 for i, s in enumerate(ls) if s > 0), 1)
    out = sorted(terms.values(), key=lambda t: (-t["weighted_support"], t["layer"], -(t["max_faiss_similarity"] or 0),
                                                t["go_id"]))
    return out, {"decay": decay, "term_cap": settings.layer_term_cap, "neighbours": n, "layers": layers}
