"""
Knowledge Graph Builder (Trial / Small-Scale Model)
-------------------------------------------------------
Builds a knowledge graph for your existing small-scale peptide dataset
(peptides.json, ~500 entries from Phase 1) using data ALREADY present in
each UniProt entry -- no separate KEGG/STRING/DisGeNET integration needed
for the prototype:

    - GO terms          -> from peptides.json (already have these)
    - Diseases          -> UniProt's DISEASE comments
    - Pathways          -> UniProt's Reactome cross-references
    - Interactions      -> UniProt's INTERACTION comments (partner UniProt IDs)

Graph structure (networkx MultiDiGraph):
    Peptide --[has_go_term]--> GO term
    Peptide --[associated_with]--> Disease
    Peptide --[participates_in]--> Pathway
    Peptide --[interacts_with]--> Peptide (or external interactor)

Output:
    knowledge_graph.graphml  -> open in Cytoscape / Gephi for visualization
    knowledge_graph.gpickle  -> reload directly in Python via networkx
    kg_summary.json          -> node/edge counts by type, for a quick sanity check
"""

import json
import time
import requests
import networkx as nx

PEPTIDES_FILE = "peptides.json"
GRAPHML_OUT = "knowledge_graph.graphml"
PICKLE_OUT = "knowledge_graph.gpickle"
SUMMARY_OUT = "kg_summary.json"

UNIPROT_ENTRY_URL = "https://rest.uniprot.org/uniprotkb/{}.json"


def fetch_full_entry(uniprot_id: str) -> dict:
    """Fetch the full UniProt JSON entry (comments + cross-references included)."""
    url = UNIPROT_ENTRY_URL.format(uniprot_id)
    resp = requests.get(url)
    if resp.status_code != 200:
        return {}
    return resp.json()


def extract_diseases(entry: dict) -> list:
    """Pulls disease names from DISEASE-type comments."""
    diseases = []
    for comment in entry.get("comments", []):
        if comment.get("commentType") == "DISEASE":
            disease = comment.get("disease", {})
            name = disease.get("diseaseId")
            if name:
                diseases.append(name)
    return diseases


def extract_pathways(entry: dict) -> list:
    """Pulls Reactome pathway IDs + names from cross-references."""
    pathways = []
    for xref in entry.get("uniProtKBCrossReferences", []):
        if xref.get("database") == "Reactome":
            pathway_id = xref.get("id")
            name = None
            for prop in xref.get("properties", []):
                if prop.get("key") == "PathwayName":
                    name = prop.get("value")
            pathways.append({"id": pathway_id, "name": name or pathway_id})
    return pathways


def extract_interactions(entry: dict) -> list:
    """Pulls interacting UniProt accessions from INTERACTION-type comments."""
    partners = []
    for comment in entry.get("comments", []):
        if comment.get("commentType") == "INTERACTION":
            for interaction in comment.get("interactions", []):
                partner = interaction.get("interactantTwo", {})
                acc = partner.get("uniProtKBAccession")
                if acc:
                    partners.append(acc)
    return partners


def build_graph(peptides: list) -> nx.MultiDiGraph:
    G = nx.MultiDiGraph()

    for i, entry in enumerate(peptides):
        uniprot_id = entry["uniprot_id"]
        print(f"[{i+1}/{len(peptides)}] Fetching KG data for {uniprot_id} ...")

        # Peptide node
        G.add_node(uniprot_id, node_type="peptide")

        # GO term edges (already have these locally, no API call needed)
        for go_term in entry.get("go_terms", []):
            G.add_node(go_term, node_type="go_term")
            G.add_edge(uniprot_id, go_term, relation="has_go_term")

        # Fetch the rest from UniProt's full entry
        full_entry = fetch_full_entry(uniprot_id)
        if not full_entry:
            continue

        for disease in extract_diseases(full_entry):
            G.add_node(disease, node_type="disease")
            G.add_edge(uniprot_id, disease, relation="associated_with")

        for pathway in extract_pathways(full_entry):
            G.add_node(pathway["id"], node_type="pathway", name=pathway["name"])
            G.add_edge(uniprot_id, pathway["id"], relation="participates_in")

        for partner in extract_interactions(full_entry):
            G.add_node(partner, node_type="peptide")  # may or may not be in our own set
            G.add_edge(uniprot_id, partner, relation="interacts_with")

        time.sleep(0.3)  # be polite to UniProt's API

    return G


def summarize(G: nx.MultiDiGraph) -> dict:
    node_type_counts = {}
    for _, data in G.nodes(data=True):
        t = data.get("node_type", "unknown")
        node_type_counts[t] = node_type_counts.get(t, 0) + 1

    edge_relation_counts = {}
    for _, _, data in G.edges(data=True):
        r = data.get("relation", "unknown")
        edge_relation_counts[r] = edge_relation_counts.get(r, 0) + 1

    return {
        "total_nodes": G.number_of_nodes(),
        "total_edges": G.number_of_edges(),
        "nodes_by_type": node_type_counts,
        "edges_by_relation": edge_relation_counts,
    }


if __name__ == "__main__":
    with open(PEPTIDES_FILE, "r") as f:
        peptides = json.load(f)

    print(f"Building knowledge graph for {len(peptides)} peptides...")
    G = build_graph(peptides)

    nx.write_graphml(G, GRAPHML_OUT)
    nx.write_gpickle(G, PICKLE_OUT) if hasattr(nx, "write_gpickle") else None
    if not hasattr(nx, "write_gpickle"):
        import pickle
        with open(PICKLE_OUT, "wb") as f:
            pickle.dump(G, f)

    summary = summarize(G)
    with open(SUMMARY_OUT, "w") as f:
        json.dump(summary, f, indent=2)

    print("\nKnowledge graph built.")
    print(json.dumps(summary, indent=2))
    print(f"\nSaved: {GRAPHML_OUT}, {PICKLE_OUT}, {SUMMARY_OUT}")
