#!/usr/bin/env python3

import argparse
import json
import os
import networkx as nx

DEFAULT_GRAPH = "knowledge_graph/knowledge_graph.graphml"
DEFAULT_OUTPUT = "kg_query_results.json"


def load_graph(path):
    if not os.path.exists(path):
        raise FileNotFoundError(
            f"Knowledge graph not found: {path}\n"
            "Run Step 7 first, or provide the correct path with --graph."
        )
    return nx.read_graphml(path)


def get_ids(args):
    ids = []
    if args.ids:
        ids.extend(x.strip() for x in args.ids.split(",") if x.strip())
    if args.id_file:
        if not os.path.exists(args.id_file):
            raise FileNotFoundError(f"ID file not found: {args.id_file}")
        with open(args.id_file, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    ids.append(line)
    return list(dict.fromkeys(ids))


def main():
    parser = argparse.ArgumentParser(
        description="Query the Step 7 biological knowledge graph for GO terms and PubMed evidence."
    )
    parser.add_argument("--graph", default=DEFAULT_GRAPH)
    parser.add_argument("--ids", help="Comma-separated UniProt IDs")
    parser.add_argument("--id_file", help="Text file containing one UniProt ID per line")
    parser.add_argument("--output", default=DEFAULT_OUTPUT)
    args = parser.parse_args()

    ids = get_ids(args)
    if not ids:
        parser.error("Provide UniProt IDs using --ids or --id_file.")

    print(f"Loading graph: {args.graph}")
    G = load_graph(args.graph)
    print(f"Graph nodes: {G.number_of_nodes()}")
    print(f"Graph edges: {G.number_of_edges()}")

    go_support = {}
    go_proteins = {}
    go_evidence = {}
    pubmed_ids = {}
    found_proteins = []
    missing_proteins = []

    for uid in ids:
        if uid not in G:
            missing_proteins.append(uid)
            continue

        found_proteins.append(uid)

        for _, target, edge_data in G.out_edges(uid, data=True):
            relation = str(edge_data.get("relation", ""))

            if relation == "HAS_GO_TERM":
                go_id = str(target)
                go_support[go_id] = go_support.get(go_id, 0) + 1
                go_proteins.setdefault(go_id, []).append(uid)
                go_evidence.setdefault(go_id, []).append({
                    "protein": uid,
                    "evidence": edge_data.get("evidence", ""),
                    "source": edge_data.get("source", ""),
                })

            elif relation == "DESCRIBED_IN":
                target_str = str(target)
                pmid = target_str[5:] if target_str.startswith("PMID:") else target_str
                pubmed_ids.setdefault(pmid, []).append(uid)

    ranked_go = sorted(go_support.items(), key=lambda x: (-x[1], x[0]))
    candidate_go_terms = [
        {
            "go_id": go_id,
            "support": support,
            "supporting_proteins": go_proteins.get(go_id, []),
            "evidence": go_evidence.get(go_id, []),
        }
        for go_id, support in ranked_go
    ]

    results = {
        "query_proteins": ids,
        "found_proteins": found_proteins,
        "missing_proteins": missing_proteins,
        "candidate_go_terms": candidate_go_terms,
        "pubmed_ids": [
            {"pmid": pmid, "supporting_proteins": proteins}
            for pmid, proteins in sorted(pubmed_ids.items())
        ],
    }

    with open(args.output, "w", encoding="utf-8") as f:
        json.dump(results, f, indent=2, ensure_ascii=False)

    print("\n========================================")
    print("Knowledge Graph Query Results")
    print("========================================")
    print(f"\nProteins requested : {len(ids)}")
    print(f"Proteins found     : {len(found_proteins)}")
    print(f"Proteins missing   : {len(missing_proteins)}")

    if missing_proteins:
        print("\nMissing proteins:")
        for uid in missing_proteins:
            print(f"  {uid}")

    print("\nCandidate GO terms:")
    if candidate_go_terms:
        for item in candidate_go_terms:
            print(
                f"  {item['go_id']}  support={item['support']}  "
                f"proteins={','.join(item['supporting_proteins'])}"
            )
    else:
        print("  No GO terms found.")

    print(f"\nPubMed IDs: {len(pubmed_ids)}")
    if pubmed_ids:
        for pmid, proteins in sorted(pubmed_ids.items()):
            print(f"  PMID:{pmid}  proteins={','.join(proteins)}")

    print(f"\nOutput: {os.path.abspath(args.output)}")


if __name__ == "__main__":
    main()
