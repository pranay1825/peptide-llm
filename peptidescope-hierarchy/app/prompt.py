"""Step 9 prompt. The instructions and six-part structure are kept from
step9_llm_function_annotation.py, except that section 1 is limited to the sequence and its length (the
model used to add its own guesses there, before any evidence). The evidence block states the length and,
when the neighbours are distant, a similarity warning (pipeline.closeness); it additionally carries GO term
names/namespaces from the knowledge graph, UniProt evidence codes per protein, and for each
GO term the papers linked to it in the knowledge graph. With the GO hierarchy, each term's support
also counts neighbours annotated with a more specific term, and a hierarchy section lists the most
specific terms a majority of the neighbours carry. With the local KEGG layer, a KEGG section lists the
KO groups and pathways of the retrieved proteins, ranked by support like GO terms; links that KofamScan
predicted (rather than KEGG) are marked, and those of low-confidence profiles (F-measure < 0.7) flagged."""

from .config import settings

MAX_GO_TERMS = 25
MAX_KOS = 8
MAX_PATHWAYS = 12
LINEAGE_SHOWN = 2       # nearest ancestors shown for each consensus term (the aspect's root is implied)

SYSTEM = "You are a biological function-annotation assistant."

# The question asked when the question box is left empty: answered with the standard six-part annotation. A question
# of the user's own is answered directly instead, in the format it asks for (OWN_QUESTION).
DEFAULT_QUESTION = "What functional annotation is most strongly supported for this peptide?"
SIX_PARTS = """Return the answer using this structure:

1. Query peptide (the sequence and its length only; no interpretation here)
2. Retrieved evidence
3. Candidate functional annotations
4. Literature support
5. Evidence-based interpretation
6. Limitations / uncertainty"""
OWN_QUESTION = """Answer the user question above directly and completely, using only the retrieved evidence. If the question
asks for a format (a table, a list, a length, particular sections), follow it. Then add two short sections:
- Evidence: the UniProt IDs, GO IDs and PMIDs the answer rests on
- Limitations: what the evidence does not establish"""


def _layer_support(t):
    """Graph layers (app/layers.py): the term's support in each layer and its weighted support."""
    ls, decay = t["layer_support"], settings.layer_decay
    parts = [f"{int(ls[0])} neighbours (layer 1)"] + [f"+{s:.2f} at layer {k + 1} (x{decay ** k:g})"
                                                       for k, s in enumerate(ls) if k and s > 0]
    return f"{', '.join(parts)}; weighted {t['weighted_support']:.2f}"


def _by_evidence(t, proteins):
    """A term's supporting proteins grouped by UniProt evidence code, each protein once: "IDA: P01308; IEA: Q6YK33, ..."
    (the code tells experimental from electronic evidence; the source after it is left out to keep the prompt short)."""
    groups = {}
    for sp in t["supporting_proteins"]:
        rec = proteins.get(sp["uniprot_id"], {})
        code = next((g.get("evidence") for g in rec.get("go_terms", []) if g.get("go_id") == t["go_id"] and g.get("evidence")), None)
        groups.setdefault(code.split(":")[0] if code else "code not provided", []).append(sp["uniprot_id"])
    return "; ".join(f"{c}: {', '.join(ids)}" for c, ids in groups.items())


def _go_context(ranked, proteins, included, max_terms=MAX_GO_TERMS):
    lines = []
    if any("weighted_support" in t for t in ranked[:max_terms]):
        lines.append(f"Ranked by weighted support over the graph layers protein -> GO -> protein -> GO. Layer 1 counts the "
                     f"neighbours carrying the term. Layer 2 counts the GO terms of other Swiss-Prot proteins that share the "
                     f"neighbours' specific GO terms (a shared term's influence is split over every protein carrying it, "
                     f"so vague terms pass on almost nothing, and vague terms count less as layer-2 support); each layer "
                     f"counts x{settings.layer_decay:g} the one before (layers 3 and 4 the same, one hop further). Support beyond layer 1 is "
                     f"indirect association, written as +support at layer k.")
    shown_ids = {t["go_id"] for t in ranked[:max_terms]}
    for t in ranked[:max_terms]:
        linked = {p["pmid"] for p in t.get("papers", [])}
        shown = sorted(linked & included, key=int)
        papers = (f"{', '.join('PMID ' + p for p in shown)} (abstracts below)" if shown else "none included")
        if linked - included:
            papers += f"; {len(linked - included)} more linked in the knowledge graph, not included"
        support = str(t["support"])
        if (t.get("propagated_support") or 0) > t["support"]:
            support += f" ({t['propagated_support']} incl. more specific terms)"
        if "weighted_support" in t:
            support = _layer_support(t) + (f" ({t['propagated_support']} neighbours incl. more specific terms)"
                                           if (t.get("propagated_support") or 0) > t["support"] else "")
        broader = [b for b in t.get("broader", []) if b in shown_ids]
        if t["supporting_proteins"]:
            who = f"Supporting proteins by evidence code: {_by_evidence(t, proteins)}\n"
        else:      # reached only beyond layer 1: no neighbour carries it
            far = [a for k in sorted(t.get("layer_proteins", {})) for a in t["layer_proteins"][k]][:6]
            who = (f"Supporting proteins: none of the neighbours (indirect, layer {t.get('layer', 2)}); "
                   f"layer-{t.get('layer', 2)} proteins carrying it: {', '.join(far)}\n")
        lines.append(
            f"GO term: {t['go_id']} ({t.get('name') or 'name unavailable'}; {t.get('namespace') or '?'})\n"
            f"Support: {support}\n"
            + (f"Broader term(s) in this list: {', '.join(broader)}\n" if broader else "") + who +
            f"Linked papers: {papers if linked else 'none in the knowledge graph'}"
        )
    if len(ranked) > max_terms:
        lines.append(f"({len(ranked) - max_terms} lower-support GO terms omitted.)")
    return "\n\n".join(lines) if lines else "No candidate GO terms were retrieved."


def _protein_context(matches, proteins):
    rows = []
    for m in matches:
        r = proteins.get(m["uniprot_id"], {})
        fn = " ".join(r.get("function", []))[:600]
        rows.append(
            f"{m['uniprot_id']} (rank {m['rank']}, cosine {m['similarity']:.3f}): "
            f"{r.get('protein_name') or 'unknown name'}; organism: {r.get('organism') or '?'}"
            + (f"\n  UniProt FUNCTION: {fn}" if fn else "")
        )
    return "\n".join(rows)


def _literature_context(articles, max_chars):
    if not articles:
        return "No PubMed records were linked to the top GO terms in the knowledge graph."
    out = []
    for a in articles:
        abstract = a.get("abstract") or ""
        if len(abstract) > max_chars:
            abstract = abstract[:max_chars] + "..."
        links = a.get("supports", [])
        # graph layers: a paper behind a term the layers add concerns a layer-k protein, not a neighbour
        far = lambda s: (f" (a layer-{s['layer']} protein, not a neighbour)" if s.get("layer", 1) > 1 else "")  # noqa: E731
        supports = "; ".join(f"{s['go_id']} ({s.get('name') or '?'}) for {s['uniprot_id']}{far(s)}, evidence {s.get('evidence') or '?'}"
                             for s in links[:6]) + (f"; and {len(links) - 6} more" if len(links) > 6 else "")
        out.append(
            f"PMID: {a['pmid']}\nSupports: {supports or 'cited by ' + ', '.join(a.get('proteins', []))}\n"
            f"Title: {a.get('title') or ''}\nJournal: {a.get('journal') or ''}\n"
            f"Year: {a.get('year') or ''}\nDOI: {a.get('doi') or ''}\nAbstract: {abstract}"
        )
    return "\n\n".join(out)


def _predicted(e, ko=False):
    """How much of a KO's or pathway's support rests on KofamScan predictions (results saved before
    the predictions were added have no link fields: nothing to say)."""
    if not e.get("predicted"):
        return ""
    sp = e["supporting_proteins"]
    who = lambda links: "all" if all(p.get("link") in links for p in sp) else ", ".join(
        p["uniprot_id"] for p in sp if p.get("link") in links)
    if ko:
        f = e.get("f_measure")
        return (f" [KOfam-predicted for {who(('predicted', 'low'))}; profile F-measure {f:.2f}"
                f"{', LOW CONFIDENCE' if e.get('low_confidence') else ''}]")
    if e.get("low_confidence") == e["predicted"]:
        return f" [only via LOW-CONFIDENCE predicted KOs for {who(('low',))}]"
    low = f"; only via LOW-CONFIDENCE ones for {who(('low',))}" if e.get("low_confidence") else ""
    return f" [only via predicted KOs for {who(('predicted', 'low'))}{low}]"


def _pathway_line(m, shown_kos):
    """Compact: a pathway's supporting proteins are those of its KO groups, listed above, so they are
    repeated only when one of its KOs is not among them (and predictions only when all are low confidence)."""
    line = f"{m['map_id']} {m.get('name') or '?'} ({m.get('subcategory') or '?'}): support {m['support']} via {', '.join(m['kos'][:6])}"
    if not set(m["kos"]) <= shown_kos:
        line += f" ({', '.join(p['uniprot_id'] for p in m['supporting_proteins'])})"
    if m.get("low_confidence") and m["low_confidence"] == m["support"]:
        line += " [tentative: only LOW-CONFIDENCE predicted KOs]"
    return line


def _kegg_context(kegg):
    kos, pathways = kegg["kos"][:MAX_KOS], kegg["pathways"][:MAX_PATHWAYS]
    lines = ["KEGG Orthology (KO) groups of the retrieved proteins:"]
    lines += [f"{k['ko']} ({k.get('name') or 'name unavailable'}): support {k['support']} "
              f"({', '.join(p['uniprot_id'] for p in k['supporting_proteins'])}){_predicted(k, ko=True)}"
              for k in kos] or ["none"]
    lines.append("")
    lines.append("KEGG pathways reached through those KO groups (reference maps, global overview maps omitted; "
                 "supporting proteins = those of the KO groups):")
    shown = {k["ko"] for k in kos}
    lines += [_pathway_line(m, shown) for m in pathways] or ["none"]
    if kegg["total_pathways"] > len(pathways):
        lines.append(f"({kegg['total_pathways'] - len(pathways)} lower-support pathways omitted.)")
    return "\n".join(lines)


def _closeness_line(closeness):
    if not closeness:
        return ""
    return (f"\nSimilarity warning: {closeness['message']} Open section 5 with this warning, and do not present "
            f"the annotation as established.\n")


def _path(lineage):
    above = [p["name"] or p["go_id"] for p in lineage[:-1]][-LINEAGE_SHOWN:]
    return " > ".join((["..."] if len(lineage) - 1 > LINEAGE_SHOWN else []) + above) or "none (obsolete term)"


def _hierarchy_section(h):
    """Kept short: the evidence prompt must stay under the free API tiers' request limits."""
    if not h:
        return ""
    head = ("\nGO HIERARCHY (is_a/part_of of go-basic.obo; a neighbour counts for a term if annotated with it or a more "
            "specific term)\n------------------------------------------------------------------------------\n")
    if not h["terms"]:
        return head + "No GO term is carried by a majority of the neighbours, even counting more specific terms.\n"
    n = h["neighbours"]
    lines = [f"Most specific terms carried by more than half of the {n} neighbours in the knowledge graph:"]
    for t in h["terms"]:
        who = "" if t["support"] == n else ": " + ", ".join(p["uniprot_id"] for p in t["supporting_proteins"])
        lines.append(f"{t['go_id']} {t.get('name') or '?'} ({t.get('namespace') or '?'}) {t['support']}/{n} "
                     f"[{t['direct_support']} direct]{who}; under: {_path(t['lineage'])}")
    return head + "\n".join(lines) + "\n"


def _kegg_section(kegg):
    if not kegg:
        return ""
    note = ""
    if any(e.get("predicted") for e in kegg["kos"][:MAX_KOS] + kegg["pathways"][:MAX_PATHWAYS]):
        note = ("KOfam-predicted = assigned by KofamScan (sequence match to KEGG's KO profiles) for a protein KEGG links "
                "to no KO. LOW CONFIDENCE = a profile with F-measure < 0.7 (about 59% agreed with KEGG in validation): "
                "mention such KOs and pathways only as tentative.\n")
    return f"""
KEGG ORTHOLOGY AND PATHWAYS (pathway membership is inferred from orthology: context, not direct evidence)
-------------------------------------------------------------------------------------------------------
{note}{_kegg_context(kegg)}
"""


def build_prompt(sequence, question, matches, found, ranked, proteins, articles, max_chars, kegg=None, hierarchy=None,
                 closeness=None, max_terms=MAX_GO_TERMS):
    return f"""You are a biological function-annotation assistant.

Your task is to interpret a peptide using ONLY the retrieved evidence provided below. Do not invent GO terms, protein functions, publications, or experimental evidence.

QUERY PEPTIDE
-------------
Sequence:
{sequence}
Length: {len(sequence)} residues

User question:
{question}

FAISS-RETRIEVED PROTEINS
------------------------
Retrieved UniProt IDs:
{', '.join(m['uniprot_id'] for m in matches)}
{_closeness_line(closeness)}
Proteins successfully found in the knowledge graph:
{', '.join(p['uniprot_id'] for p in found)}

Retrieved protein details:
{_protein_context(matches, proteins)}

KNOWLEDGE GRAPH GO EVIDENCE
---------------------------
{_go_context(ranked, proteins, {a["pmid"] for a in articles}, max_terms)}
{_hierarchy_section(hierarchy)}{_kegg_section(kegg)}
PUBMED EVIDENCE (papers linked to the GO terms above in the knowledge graph)
---------------------------------------------------------------------------
{_literature_context(articles, max_chars)}

INSTRUCTIONS
------------
1. Identify the GO terms that have the strongest retrieval support.
2. Explain which retrieved proteins support each candidate function.
3. Use the PubMed evidence only when it is actually relevant.
4. Distinguish direct annotation evidence from inference.
5. Do not treat support count as a probability.
6. Do not claim that the query peptide has a confirmed function unless the supplied evidence directly establishes that.
7. If the evidence is insufficient or conflicting, say so explicitly.
8. Give the final interpretation specifically for the query peptide.
9. Weighted support adds the graph layers beyond the neighbours. Base the annotation on layer-1 support; present GO
   terms supported only at layer 2 or beyond as hypotheses from related proteins, not as annotations.

{SIX_PARTS if question.strip() == DEFAULT_QUESTION else OWN_QUESTION}

Use GO IDs exactly as supplied in the retrieved evidence.
""".strip()


FOLLOWUP_RULES = """Answer a follow-up question about the query peptide above.
Use ONLY the retrieved evidence in the first message and your earlier answer.
If the evidence does not cover the question, say so plainly instead of guessing.
Cite UniProt IDs, GO IDs, KEGG IDs and PMIDs exactly as supplied. Keep answers concise."""

CONTINUE_RULES = """Your annotation above was cut off by the length limit{tail}.
Continue it from exactly where it stops, with the next sentence, line, table row or list item. Do not
repeat anything already written and add no preamble. Keep the same format and the same rules: use ONLY
the retrieved evidence, and cite IDs and PMIDs exactly as supplied."""
