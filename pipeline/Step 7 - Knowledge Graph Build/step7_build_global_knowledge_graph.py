#!/usr/bin/env python3

"""
Step 7: Build a GLOBAL Knowledge Graph from Swiss-Prot.

Input:
    swissprot_full.tsv

Expected columns:
    Entry
    Sequence
    Gene Ontology IDs

The script builds a reusable global protein -> GO knowledge graph.

Graph structure:
    UniProt protein --HAS_GO_TERM--> GO term

Protein attributes:
    node_type = protein
    sequence_length

GO attributes:
    node_type = go_term

Outputs:
    knowledge_graph/
        global_knowledge_graph.graphml
        nodes.json
        edges.json

Notes:
    - The sequence itself is NOT stored as a GraphML node attribute.
      This keeps the graph considerably smaller.
    - GO IDs are taken directly from the TSV.
    - Empty/missing GO annotations are skipped.
    - Duplicate protein-GO relationships are removed.
"""

import csv
import json
import os
import sys
import networkx as nx


INPUT_FILE = "swissprot_full.tsv"
OUTPUT_DIR = "knowledge_graph"

GRAPH_FILE = os.path.join(
    OUTPUT_DIR, "global_knowledge_graph.graphml"
)

NODES_FILE = os.path.join(
    OUTPUT_DIR, "nodes.json"
)

EDGES_FILE = os.path.join(
    OUTPUT_DIR, "edges.json"
)


def clean_go_id(go_id):
    """Clean a GO ID while preserving the source value."""
    go_id = go_id.strip()

    # Remove surrounding quotes if present
    go_id = go_id.strip('"').strip("'")

    return go_id


def main():

    if not os.path.exists(INPUT_FILE):
        print(f"ERROR: Input file not found: {INPUT_FILE}")
        print("Run this script from the directory containing swissprot_full.tsv")
        sys.exit(1)

    os.makedirs(OUTPUT_DIR, exist_ok=True)

    print("=" * 70)
    print("STEP 7 - BUILD GLOBAL KNOWLEDGE GRAPH")
    print("=" * 70)
    print(f"Input : {INPUT_FILE}")
    print(f"Output: {OUTPUT_DIR}/")
    print()

    # ------------------------------------------------------------------
    # Create graph
    # ------------------------------------------------------------------

    G = nx.MultiDiGraph()

    protein_count = 0
    go_node_count = 0
    edge_count = 0

    proteins_with_go = 0
    proteins_without_go = 0

    unique_go_ids = set()
    unique_edges = set()

    # ------------------------------------------------------------------
    # Read Swiss-Prot TSV
    # ------------------------------------------------------------------

    print("Reading Swiss-Prot TSV...")

    with open(
        INPUT_FILE,
        "r",
        encoding="utf-8",
        errors="replace",
        newline=""
    ) as f:

        reader = csv.DictReader(f, delimiter="\t")

        if reader.fieldnames is None:
            print("ERROR: Could not detect TSV header.")
            sys.exit(1)

        print("Detected columns:")
        print(reader.fieldnames)
        print()

        required_columns = {
            "Entry",
            "Sequence",
            "Gene Ontology IDs"
        }

        missing = required_columns - set(reader.fieldnames)

        if missing:
            print(
                "ERROR: Missing required columns:",
                ", ".join(sorted(missing))
            )
            sys.exit(1)

        for row_number, row in enumerate(reader, start=2):

            entry = (row.get("Entry") or "").strip()
            sequence = (row.get("Sequence") or "").strip()
            go_field = (row.get("Gene Ontology IDs") or "").strip()

            if not entry:
                continue

            # ----------------------------------------------------------
            # Protein node
            # ----------------------------------------------------------

            sequence_length = len(sequence)

            G.add_node(
                entry,
                node_type="protein",
                sequence_length=sequence_length
            )

            protein_count += 1

            # ----------------------------------------------------------
            # GO annotations
            # ----------------------------------------------------------

            if not go_field:
                proteins_without_go += 1
                continue

            # Expected format:
            # GO:0003953; GO:0007165; GO:0019677
            go_ids = [
                clean_go_id(x)
                for x in go_field.split(";")
            ]

            go_ids = [
                x for x in go_ids
                if x.startswith("GO:")
            ]

            # Remove duplicates within the same protein
            go_ids = sorted(set(go_ids))

            if not go_ids:
                proteins_without_go += 1
                continue

            proteins_with_go += 1

            for go_id in go_ids:

                unique_go_ids.add(go_id)

                # GO node
                G.add_node(
                    go_id,
                    node_type="go_term"
                )

                # Avoid duplicate relationships
                edge_key = (entry, go_id)

                if edge_key not in unique_edges:

                    G.add_edge(
                        entry,
                        go_id,
                        relation="HAS_GO_TERM",
                        source="swissprot_full.tsv"
                    )

                    unique_edges.add(edge_key)
                    edge_count += 1

            # Progress display
            if protein_count % 100000 == 0:
                print(
                    f"Processed {protein_count:,} proteins | "
                    f"GO nodes: {len(unique_go_ids):,} | "
                    f"edges: {edge_count:,}"
                )

    go_node_count = len(unique_go_ids)

    print()
    print("=" * 70)
    print("GRAPH BUILD COMPLETE")
    print("=" * 70)

    print(f"Proteins             : {protein_count:,}")
    print(f"Proteins with GO     : {proteins_with_go:,}")
    print(f"Proteins without GO  : {proteins_without_go:,}")
    print(f"Unique GO terms      : {go_node_count:,}")
    print(f"Protein-GO edges     : {edge_count:,}")
    print(f"Total graph nodes    : {G.number_of_nodes():,}")
    print(f"Total graph edges    : {G.number_of_edges():,}")
    print()

    # ------------------------------------------------------------------
    # Save GraphML
    # ------------------------------------------------------------------

    print("Saving GraphML...")

    nx.write_graphml(
        G,
        GRAPH_FILE
    )

    print(f"Saved: {GRAPH_FILE}")

    # ------------------------------------------------------------------
    # Save compact JSON node representation
    # ------------------------------------------------------------------

    print("Saving nodes.json...")

    nodes = []

    for node_id, attrs in G.nodes(data=True):

        nodes.append({
            "id": node_id,
            "node_type": attrs.get("node_type"),
            "sequence_length": attrs.get("sequence_length")
        })

    with open(
        NODES_FILE,
        "w",
        encoding="utf-8"
    ) as f:

        json.dump(
            nodes,
            f,
            indent=2
        )

    print(f"Saved: {NODES_FILE}")

    # ------------------------------------------------------------------
    # Save compact JSON edge representation
    # ------------------------------------------------------------------

    print("Saving edges.json...")

    edges = []

    for source, target, attrs in G.edges(data=True):

        edges.append({
            "source": source,
            "target": target,
            "relation": attrs.get("relation"),
            "source_database": attrs.get("source")
        })

    with open(
        EDGES_FILE,
        "w",
        encoding="utf-8"
    ) as f:

        json.dump(
            edges,
            f,
            indent=2
        )

    print(f"Saved: {EDGES_FILE}")

    # ------------------------------------------------------------------
    # Final summary
    # ------------------------------------------------------------------

    print()
    print("=" * 70)
    print("GLOBAL KNOWLEDGE GRAPH READY")
    print("=" * 70)

    print()
    print("Directory:")
    print(f"  {OUTPUT_DIR}/")

    print()
    print("Files:")
    print(f"  {GRAPH_FILE}")
    print(f"  {NODES_FILE}")
    print(f"  {EDGES_FILE}")

    print()
    print("Graph relationship:")
    print("  UniProt protein --HAS_GO_TERM--> GO term")

    print()
    print("This graph can now be queried using the FAISS-retrieved")
    print("UniProt IDs for a new peptide.")


if __name__ == "__main__":
    main()
