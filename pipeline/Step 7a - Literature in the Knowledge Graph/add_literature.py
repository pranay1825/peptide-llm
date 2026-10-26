#!/usr/bin/env python3
"""Add literature to the global knowledge graph: Paper nodes linked to the GO terms they support.

UniProt records, for each GO annotation of a protein, the PubMed papers that annotation rests on
(for example P69905 -> GO:0031838 haptoglobin-hemoglobin complex, IDA, PMID 19740759). This script
turns those into graph data, so literature is retrieved per GO term instead of per protein:

    (:Paper {pmid})-[:SUPPORTS {uniprot_id, evidence}]->(:GOTerm)

Only annotations that are already HAS_GO_TERM edges of the graph are kept, so every SUPPORTS
edge backs a (protein, GO term) pair the graph contains. Paper titles and abstracts are not
stored; the app fetches them from PubMed when needed and caches them.

Input: the GO annotations of every Swiss-Prot entry, with their evidence, from UniProt:
    curl -o swissprot_go_evidence.json.gz \
      "https://rest.uniprot.org/uniprotkb/stream?query=reviewed:true&fields=accession,go&format=json&compressed=true"

Output (next to the other neo4j_import CSVs, read by setup_neo4j.sh and build_kg_sqlite.py):
    neo4j_import/papers.csv     pmid:ID,:LABEL
    neo4j_import/supports.csv   :START_ID,:END_ID,:TYPE,uniprot_id,evidence

    python add_literature.py swissprot_go_evidence.json.gz      (needs: pip install ijson)
"""

import csv
import gzip
import sys
import time
from pathlib import Path

import ijson

OUT = Path(__file__).resolve().parent / "neo4j_import"


def edges():
    """The graph's HAS_GO_TERM pairs, as {uniprot_id: {go_id, ...}}."""
    pairs = {}
    with open(OUT / "has_go_term.csv", newline="", encoding="utf-8") as f:
        r = csv.reader(f)
        next(r)
        for row in r:
            pairs.setdefault(row[0], set()).add(row[1])
    return pairs


def main(src):
    t0 = time.time()
    graph = edges()
    print(f"graph: {len(graph):,} proteins, {sum(map(len, graph.values())):,} HAS_GO_TERM edges")

    supports = {}            # (pmid, go_id, uniprot_id) -> evidence code
    entries = annotations = outside = 0
    with gzip.open(src, "rb") as f:
        for entry in ijson.items(f, "results.item"):
            entries += 1
            acc = entry["primaryAccession"]
            terms = graph.get(acc)
            for x in entry.get("uniProtKBCrossReferences", []):
                if x.get("database") != "GO":
                    continue
                pmids = [e["id"] for e in x.get("evidences", []) if e.get("source") == "PubMed" and e.get("id")]
                if not pmids:
                    continue
                annotations += 1
                if not terms or x["id"] not in terms:
                    outside += 1          # newer UniProt release, or a GO term the graph does not hold
                    continue
                code = next((p["value"] for p in x.get("properties", []) if p["key"] == "GoEvidenceType"), "")
                code = code.split(":")[0]  # "IDA:UniProtKB" -> "IDA"
                for pmid in pmids:
                    supports[(pmid, x["id"], acc)] = code
            if entries % 100_000 == 0:
                print(f"  {entries:,} entries read, {len(supports):,} SUPPORTS edges ({time.time() - t0:.0f}s)")

    papers = sorted({k[0] for k in supports}, key=int)
    with open(OUT / "papers.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["pmid:ID", ":LABEL"])
        w.writerows((p, "Paper") for p in papers)
    with open(OUT / "supports.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow([":START_ID", ":END_ID", ":TYPE", "uniprot_id", "evidence"])
        for (pmid, go_id, acc), code in sorted(supports.items(), key=lambda kv: (kv[0][1], kv[0][2], int(kv[0][0]))):
            w.writerow([pmid, go_id, "SUPPORTS", acc, code])

    pairs = {(go, acc) for _, go, acc in supports}
    print(f"UniProt entries: {entries:,}; GO annotations with a PubMed reference: {annotations:,} "
          f"({outside:,} not in the graph, skipped)")
    print(f"wrote {len(papers):,} Paper nodes and {len(supports):,} SUPPORTS edges, covering "
          f"{len(pairs):,} of the graph's (protein, GO term) pairs, in {time.time() - t0:.0f}s")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
