#!/usr/bin/env python3

"""Step 8: Query the GLOBAL Swiss-Prot Knowledge Graph with FAISS results.

Input:
  --results_file : FAISS retrieval JSON
  --graph        : global KG GraphML

Output:
  kg_query_results.json

The output preserves:
  peptide -> FAISS matched UniProt IDs -> GO terms

Support means the number of retrieved proteins carrying that GO term in
Swiss-Prot. It is not a probability or confidence score.
"""

import argparse
import json
import os
import sys
import networkx as nx

DEFAULT_GRAPH = "knowledge_graph/global_knowledge_graph.graphml"
DEFAULT_OUTPUT = "kg_query_results.json"


def first(d, keys, default=None):
    if not isinstance(d, dict):
        return default
    for k in keys:
        if k in d and d[k] is not None:
            return d[k]
    return default


def normalize_match(m):
    if not isinstance(m, dict):
        return None, None, None
    uid = first(m, ["uniprot_id", "id", "entry", "protein_id", "accession"])
    score = first(m, ["similarity", "score", "cosine_similarity", "distance"])
    rank = first(m, ["rank", "position"])
    return (str(uid) if uid is not None else None), score, rank


def extract_queries(data):
    """Accept common single- and multi-query FAISS JSON layouts."""
    queries = []

    if isinstance(data, list):
        items = data
    elif isinstance(data, dict):
        multi = first(data, ["queries", "peptides", "searches"])
        if isinstance(multi, list):
            items = multi
        else:
            items = [data]
    else:
        return queries

    for item in items:
        if not isinstance(item, dict):
            continue
        seq = first(item, ["query_sequence", "sequence", "query", "peptide_sequence"])
        matches = first(item, ["results", "matches", "retrieved", "hits"], [])
        if seq is not None and isinstance(matches, list):
            queries.append({"query_sequence": str(seq), "matches": matches})

    return queries


def query_graph(G, matches):
    found = []
    missing = []
    go_support = {}
    seen = set()

    for match in matches:
        uid, score, rank = normalize_match(match)
        if not uid or uid in seen:
            continue
        seen.add(uid)

        if uid not in G:
            missing.append({"uniprot_id": uid, "similarity": score, "rank": rank})
            continue

        found.append({"uniprot_id": uid, "similarity": score, "rank": rank})

        for _, target, attrs in G.out_edges(uid, data=True):
            if attrs.get("relation") != "HAS_GO_TERM":
                continue

            go_id = str(target)
            if go_id not in go_support:
                go_support[go_id] = {"support": 0, "supporting_proteins": []}

            go_support[go_id]["support"] += 1
            go_support[go_id]["supporting_proteins"].append({
                "uniprot_id": uid,
                "similarity": score,
                "rank": rank
            })

    ranked = []
    for go_id, info in go_support.items():
        scores = [
            x["similarity"] for x in info["supporting_proteins"]
            if isinstance(x["similarity"], (int, float))
        ]
        ranked.append({
            "go_id": go_id,
            "support": info["support"],
            "max_faiss_similarity": max(scores) if scores else None,
            "supporting_proteins": info["supporting_proteins"]
        })

    ranked.sort(
        key=lambda x: (
            -x["support"],
            -(x["max_faiss_similarity"] if x["max_faiss_similarity"] is not None else -1.0)
        )
    )

    return found, missing, ranked


def main():
    parser = argparse.ArgumentParser(
        description="Query the global Swiss-Prot KG using FAISS retrieval results."
    )
    parser.add_argument(
        "--results_file", required=True,
        help="JSON file containing FAISS retrieval results"
    )
    parser.add_argument(
        "--graph", default=DEFAULT_GRAPH,
        help=f"Global KG GraphML (default: {DEFAULT_GRAPH})"
    )
    parser.add_argument(
        "--output", default=DEFAULT_OUTPUT,
        help=f"Output JSON (default: {DEFAULT_OUTPUT})"
    )
    args = parser.parse_args()

    if not os.path.exists(args.graph):
        print(f"ERROR: Global KG not found: {args.graph}")
        sys.exit(1)
    if not os.path.exists(args.results_file):
        print(f"ERROR: FAISS results not found: {args.results_file}")
        sys.exit(1)

    print("=" * 70)
    print("STEP 8 - QUERY GLOBAL KNOWLEDGE GRAPH")
    print("=" * 70)

    with open(args.results_file, "r", encoding="utf-8") as f:
        data = json.load(f)

    queries = extract_queries(data)
    if not queries:
        print("ERROR: No peptide query/results found in the FAISS JSON.")
        print("Expected query_sequence + results/matches fields.")
        sys.exit(1)

    print(f"Queries found: {len(queries)}")
    print(f"Loading global KG: {args.graph}")
    print("This can take some time for a complete Swiss-Prot graph.")

    G = nx.read_graphml(args.graph)

    print(f"KG nodes: {G.number_of_nodes():,}")
    print(f"KG edges: {G.number_of_edges():,}")

    output_queries = []

    for i, query in enumerate(queries, 1):
        sequence = query["query_sequence"]
        matches = query["matches"]
        found, missing, ranked = query_graph(G, matches)

        print("\n" + "-" * 70)
        print(f"Query {i}/{len(queries)}")
        print(f"Sequence: {sequence}")
        print(f"FAISS matches: {len(matches)}")
        print(f"Proteins found : {len(found)}")
        print(f"Proteins missing: {len(missing)}")
        print(f"Candidate GO terms: {len(ranked)}")

        for item in ranked[:10]:
            print(
                f"  {item['go_id']} "
                f"support={item['support']} "
                f"max_similarity={item['max_faiss_similarity']}"
            )

        output_queries.append({
            "query_sequence": sequence,
            "faiss_match_count": len(matches),
            "proteins_found_in_global_kg": len(found),
            "proteins_missing_from_global_kg": len(missing),
            "retrieved_proteins": found,
            "missing_proteins": missing,
            "candidate_go_terms": ranked
        })

    output = {
        "description": "GO candidates obtained by querying the global Swiss-Prot KG with FAISS-retrieved proteins.",
        "global_kg": args.graph,
        "queries": output_queries
    }

    with open(args.output, "w", encoding="utf-8") as f:
        json.dump(output, f, indent=2)

    print("\n" + "=" * 70)
    print("STEP 8 COMPLETE")
    print("=" * 70)
    print(f"Output saved: {args.output}")


if __name__ == "__main__":
    main()
