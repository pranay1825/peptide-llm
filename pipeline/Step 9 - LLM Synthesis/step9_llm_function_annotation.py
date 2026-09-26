#!/usr/bin/env python3

import argparse
import json
import os
from typing import Any, Dict, List

from openai import OpenAI


def load_json(path: str) -> Any:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def index_pubmed_records(records: Any) -> Dict[str, Dict[str, Any]]:
    if isinstance(records, list):
        items = records
    elif isinstance(records, dict):
        items = records.get("records") or records.get("pubmed_records") or []
    else:
        items = []

    indexed = {}
    for record in items:
        if not isinstance(record, dict):
            continue
        pmid = record.get("pmid")
        if pmid is not None:
            indexed[str(pmid)] = record
    return indexed


def get_pubmed_ids(kg_results: Dict[str, Any]) -> List[str]:
    ids = []
    for item in kg_results.get("pubmed_ids", []):
        pmid = item.get("pmid") if isinstance(item, dict) else item
        if pmid is not None:
            ids.append(str(pmid))
    return list(dict.fromkeys(ids))


def build_literature_context(pubmed_ids, pubmed_index, max_abstract_chars=3500):
    if not pubmed_ids:
        return "No PubMed records were retrieved."

    sections = []
    for pmid in pubmed_ids:
        record = pubmed_index.get(pmid)
        if not record:
            sections.append(f"PMID: {pmid}\nRecord metadata was not available in the supplied file.")
            continue

        title = record.get("title") or ""
        abstract = record.get("abstract") or ""
        journal = record.get("journal") or ""
        year = record.get("year") or ""
        doi = record.get("doi") or ""

        if len(abstract) > max_abstract_chars:
            abstract = abstract[:max_abstract_chars] + "..."

        sections.append(
            f"PMID: {pmid}\n"
            f"Title: {title}\n"
            f"Journal: {journal}\n"
            f"Year: {year}\n"
            f"DOI: {doi}\n"
            f"Abstract: {abstract}"
        )

    return "\n\n".join(sections)


def build_prompt(sequence, question, kg_results, literature_context):
    go_lines = []
    for item in kg_results.get("candidate_go_terms", []):
        go_id = item.get("go_id", "")
        support = item.get("support", 0)
        proteins = item.get("supporting_proteins", [])
        evidence = item.get("evidence", [])

        evidence_text = []
        for ev in evidence:
            if not isinstance(ev, dict):
                continue
            evidence_text.append(
                f"{ev.get('protein', '')}: evidence={ev.get('evidence', '')}; source={ev.get('source', '')}"
            )

        go_lines.append(
            f"GO term: {go_id}\n"
            f"Support count: {support}\n"
            f"Supporting proteins: {', '.join(proteins)}\n"
            f"Annotation evidence: {('; '.join(evidence_text) if evidence_text else 'not provided')}"
        )

    go_context = "\n\n".join(go_lines) if go_lines else "No candidate GO terms were retrieved."
    query_proteins = kg_results.get("query_proteins", [])
    found_proteins = kg_results.get("found_proteins", [])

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
{', '.join(query_proteins)}

Proteins successfully found in the knowledge graph:
{', '.join(found_proteins)}

KNOWLEDGE GRAPH GO EVIDENCE
---------------------------
{go_context}

PUBMED EVIDENCE
---------------
{literature_context}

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


def main():
    parser = argparse.ArgumentParser(
        description="Step 9: RAG-style LLM synthesis using FAISS/KG/literature evidence."
    )
    parser.add_argument("--sequence", required=True, help="Query peptide/protein sequence")
    parser.add_argument(
        "--question",
        default="What functional annotation is most strongly supported for this peptide?",
        help="Question to ask the LLM",
    )
    parser.add_argument("--kg_results", default="kg_query_results.json", help="Step 8 output JSON")
    parser.add_argument(
        "--pubmed_records",
        default="literature_data/pubmed_records.json",
        help="Step 6 PubMed records JSON",
    )
    parser.add_argument("--model", default="gpt-5.6-luna", help="OpenAI model to use")
    parser.add_argument("--output", default="llm_function_annotation.json", help="Output JSON file")
    args = parser.parse_args()

    if not os.environ.get("OPENAI_API_KEY"):
        raise RuntimeError(
            "OPENAI_API_KEY is not set. Set it as an environment variable before running this script."
        )

    if not os.path.exists(args.kg_results):
        raise FileNotFoundError(f"KG results not found: {args.kg_results}")
    if not os.path.exists(args.pubmed_records):
        raise FileNotFoundError(f"PubMed records not found: {args.pubmed_records}")

    kg_results = load_json(args.kg_results)
    pubmed_records = load_json(args.pubmed_records)
    pubmed_index = index_pubmed_records(pubmed_records)
    pubmed_ids = get_pubmed_ids(kg_results)

    literature_context = build_literature_context(pubmed_ids, pubmed_index)
    prompt = build_prompt(args.sequence, args.question, kg_results, literature_context)

    client = OpenAI()

    print("Sending retrieved evidence to the LLM...")
    print(f"Model: {args.model}")
    print(f"Candidate GO terms: {len(kg_results.get('candidate_go_terms', []))}")
    print(f"PubMed IDs: {len(pubmed_ids)}")

    response = client.responses.create(
        model=args.model,
        input=prompt,
    )

    answer = response.output_text

    result = {
        "query_sequence": args.sequence,
        "question": args.question,
        "model": args.model,
        "candidate_go_terms": kg_results.get("candidate_go_terms", []),
        "pubmed_ids": pubmed_ids,
        "answer": answer,
    }

    with open(args.output, "w", encoding="utf-8") as f:
        json.dump(result, f, indent=2, ensure_ascii=False)

    print("\n========================================")
    print("LLM FUNCTION ANNOTATION")
    print("========================================\n")
    print(answer)
    print(f"\nSaved to: {os.path.abspath(args.output)}")


if __name__ == "__main__":
    main()
