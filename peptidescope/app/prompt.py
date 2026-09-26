"""Step 9 prompt. The instructions and six-part structure are kept verbatim from
step9_llm_function_annotation.py; the evidence block additionally carries GO term
names/namespaces from the knowledge graph and UniProt evidence codes per protein."""

MAX_GO_TERMS = 25

SYSTEM = "You are a biological function-annotation assistant."


def _go_context(ranked, proteins):
    lines = []
    for t in ranked[:MAX_GO_TERMS]:
        evidence = []
        for sp in t["supporting_proteins"]:
            rec = proteins.get(sp["uniprot_id"], {})
            codes = [g.get("evidence") for g in rec.get("go_terms", []) if g.get("go_id") == t["go_id"]]
            evidence.append(f"{sp['uniprot_id']}: evidence={codes[0] if codes and codes[0] else 'not provided'}")
        lines.append(
            f"GO term: {t['go_id']} ({t.get('name') or 'name unavailable'}; {t.get('namespace') or '?'})\n"
            f"Support count: {t['support']}\n"
            f"Supporting proteins: {', '.join(sp['uniprot_id'] for sp in t['supporting_proteins'])}\n"
            f"Annotation evidence: {'; '.join(evidence) if evidence else 'not provided'}"
        )
    if len(ranked) > MAX_GO_TERMS:
        lines.append(f"({len(ranked) - MAX_GO_TERMS} lower-support GO terms omitted.)")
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
        return "No PubMed records were retrieved."
    out = []
    for a in articles:
        abstract = a.get("abstract") or ""
        if len(abstract) > max_chars:
            abstract = abstract[:max_chars] + "..."
        out.append(
            f"PMID: {a['pmid']} (cited by {', '.join(a.get('proteins', []))})\n"
            f"Title: {a.get('title') or ''}\nJournal: {a.get('journal') or ''}\n"
            f"Year: {a.get('year') or ''}\nDOI: {a.get('doi') or ''}\nAbstract: {abstract}"
        )
    return "\n\n".join(out)


def build_prompt(sequence, question, matches, found, ranked, proteins, articles, max_chars):
    return f"""You are a biological function-annotation assistant.

Your task is to interpret a peptide using ONLY the retrieved evidence provided below. Do not invent GO terms, protein functions, publications, or experimental evidence.

QUERY PEPTIDE
-------------
Sequence:
{sequence}

User question:
{question}

FAISS-RETRIEVED PROTEINS
------------------------
Retrieved UniProt IDs:
{', '.join(m['uniprot_id'] for m in matches)}

Proteins successfully found in the knowledge graph:
{', '.join(p['uniprot_id'] for p in found)}

Retrieved protein details:
{_protein_context(matches, proteins)}

KNOWLEDGE GRAPH GO EVIDENCE
---------------------------
{_go_context(ranked, proteins)}

PUBMED EVIDENCE
---------------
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

Return the answer using this structure:

1. Query peptide
2. Retrieved evidence
3. Candidate functional annotations
4. Literature support
5. Evidence-based interpretation
6. Limitations / uncertainty

Use GO IDs exactly as supplied in the retrieved evidence.
""".strip()


FOLLOWUP_RULES = """Answer a follow-up question about the query peptide above.
Use ONLY the retrieved evidence in the first message and your earlier answer.
If the evidence does not cover the question, say so plainly instead of guessing.
Cite UniProt IDs, GO IDs and PMIDs exactly as supplied. Keep answers concise."""
