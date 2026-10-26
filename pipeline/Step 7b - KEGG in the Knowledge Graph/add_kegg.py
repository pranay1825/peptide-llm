#!/usr/bin/env python3
"""Add KEGG to the global knowledge graph: KEGG Orthology groups and reference pathways.

    (:Protein)-[:IN_ORTHOLOG]->(:KO {ko_id, name})-[:IN_PATHWAY]->(:Pathway {map_id, name, category, subcategory})
    (:Pathway)-[:ASSOCIATED_WITH {shared, jaccard}]->(:GOTerm)

A KO groups genes that do the same job in different species (P69905 haemoglobin alpha ->
hsa:3039 -> K13822), and KEGG's reference maps (map05143) are species neutral, so a human, mouse
and yeast protein reach the same Pathway node. KEGG maps nothing to GO; ASSOCIATED_WITH links a
pathway to the GO terms most shared by its proteins (Jaccard over proteins), the strongest
ASSOCIATIONS_PER_PATHWAY of each.

LOCAL USE ONLY. KEGG data is free for academic use through its REST API but may not be
redistributed, so the downloads, the CSVs (kegg_import/) and kegg.sqlite stay on this machine:
they are not part of the GitHub release or the Hugging Face Space.

Inputs, downloaded once into DATA (re-runs reuse them):
    swissprot_kegg.tsv.gz  Swiss-Prot accession -> KEGG gene IDs, from UniProt:
        curl -o swissprot_kegg.tsv.gz "https://rest.uniprot.org/uniprotkb/stream?query=reviewed:true%20AND%20database:kegg&fields=accession,xref_kegg&format=tsv&compressed=true"
    link_ko/<org>.tsv      KEGG gene -> KO, one KEGG REST call per organism (about 2,200; ~45 min, three
                           calls at a time to stay within KEGG's limit of 3 calls a second)
    ko_pathway.tsv, ko_list.tsv, pathway_list.tsv, br08901.keg   KO -> map, KO names, map names
                           and the pathway hierarchy (one call each)

Output (kegg_import/, read by load_kegg.cypher and peptide-rag-app/scripts/build_kegg_sqlite.py):
    kos.csv  pathways.csv  in_ortholog.csv  in_pathway.csv  associated_with.csv

    python add_kegg.py [DATA]        (DATA defaults to ~/peptide_models/kegg)
"""

import csv
import gzip
import sys
import time
import urllib.request
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE / "kegg_import"
REST = "https://rest.kegg.jp"
UNIPROT = ("https://rest.uniprot.org/uniprotkb/stream?query=reviewed:true%20AND%20database:kegg"
           "&fields=accession,xref_kegg&format=tsv&compressed=true")
ASSOCIATIONS_PER_PATHWAY = 25
MIN_SHARED = 3          # an association needs at least this many shared proteins


def fetch(url, path, pause=0.35):
    """Download url to path unless it is already there."""
    if path.is_file():
        return path
    for attempt in range(4):
        try:
            with urllib.request.urlopen(url, timeout=120) as r:
                body = r.read()
            break
        except Exception as e:
            if getattr(e, "code", None) == 404:      # KEGG answers 404 for an organism without KO links
                body = b""
                break
            if attempt == 3:
                raise
            time.sleep(5 * (attempt + 1))
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".part")
    tmp.write_bytes(body)
    tmp.replace(path)
    time.sleep(pause)
    return path


def tsv(path):
    with open(path, encoding="utf-8") as f:
        for line in f:
            if line.strip():
                yield line.rstrip("\n").split("\t")


def hierarchy(path):
    """br08901 (KEGG pathway maps) -> {map_id: (category, subcategory)}."""
    out, a, b = {}, "", ""
    for line in open(path, encoding="utf-8"):
        if line.startswith("A"):
            a = line[1:].strip().replace("<b>", "").replace("</b>", "")
        elif line.startswith("B"):
            b = line[1:].strip()
        elif line.startswith("C"):
            num = line[1:].split()[0]
            out["map" + num] = (a, b)
    return out


def main(data):
    t0 = time.time()
    data = Path(data)
    graph = {}
    with open(HERE / "neo4j_import/has_go_term.csv", newline="", encoding="utf-8") as f:
        r = csv.reader(f)
        next(r)
        for acc, go, *_ in r:
            graph.setdefault(acc, set()).add(go)
    print(f"graph: {len(graph):,} proteins", flush=True)

    # Swiss-Prot -> KEGG genes
    genes = defaultdict(set)        # KEGG gene -> accessions
    with gzip.open(fetch(UNIPROT, data / "swissprot_kegg.tsv.gz", 0), "rt", encoding="utf-8") as f:
        next(f)
        for line in f:
            acc, xrefs = (line.rstrip("\n").split("\t") + [""])[:2]
            if acc in graph:
                for g in filter(None, xrefs.split(";")):
                    genes[g.strip()].add(acc)
    orgs = sorted({g.split(":")[0] for g in genes})
    print(f"{len(genes):,} KEGG genes of {len({a for s in genes.values() for a in s}):,} graph proteins, in {len(orgs):,} organisms", flush=True)

    # KEGG gene -> KO, per organism. A call takes ~3 s on KEGG's side, so three run at once
    # (still within KEGG's limit of 3 calls a second)
    protein_ko = defaultdict(set)
    skipped = []

    def org_links(org):
        try:
            return fetch(f"{REST}/link/ko/{org}", data / "link_ko" / f"{org}.tsv")
        except Exception as e:          # an organism code KEGG rejects (HTTP 400): leave it out, say so
            skipped.append(f"{org} ({e})")
            return None

    with ThreadPoolExecutor(3) as pool:
        for i, path in enumerate(pool.map(org_links, orgs), 1):
            for gene, ko in tsv(path) if path else ():
                for acc in genes.get(gene, ()):
                    protein_ko[acc].add(ko.removeprefix("ko:"))
            if i % 200 == 0:
                print(f"  {i:,}/{len(orgs):,} organisms ({time.time() - t0:.0f}s)", flush=True)

    if skipped:
        print(f"skipped {len(skipped)} organisms KEGG would not serve: {', '.join(skipped)}", flush=True)
    ko_names = {k.removeprefix("ko:"): name for k, name in tsv(fetch(f"{REST}/list/ko", data / "ko_list.tsv"))}
    map_names = {m.removeprefix("path:"): name for m, name in tsv(fetch(f"{REST}/list/pathway", data / "pathway_list.tsv"))}
    classes = hierarchy(fetch(f"{REST}/get/br:br08901", data / "br08901.keg"))
    ko_maps = defaultdict(set)
    for ko, m in tsv(fetch(f"{REST}/link/pathway/ko", data / "ko_pathway.tsv")):
        m = m.removeprefix("path:")
        if m.startswith("map") and m in map_names:      # reference maps only (koNNNNN repeats them)
            ko_maps[ko.removeprefix("ko:")].add(m)

    kos = sorted({k for s in protein_ko.values() for k in s})
    used_maps = sorted({m for k in kos for m in ko_maps.get(k, ())})

    # pathway <-> GO term: proteins in the pathway (through their KOs) that carry the term
    pathway_proteins = defaultdict(set)
    for acc, ks in protein_ko.items():
        for k in ks:
            for m in ko_maps.get(k, ()):
                pathway_proteins[m].add(acc)
    go_count = Counter(go for terms in graph.values() for go in terms)
    associations = []
    for m in used_maps:
        prots = pathway_proteins[m]
        shared = Counter(go for acc in prots for go in graph[acc])
        scored = [(go, n, n / (len(prots) + go_count[go] - n)) for go, n in shared.items() if n >= MIN_SHARED]
        scored.sort(key=lambda x: (-x[2], x[0]))
        associations += [(m, go, n, j) for go, n, j in scored[:ASSOCIATIONS_PER_PATHWAY]]

    OUT.mkdir(exist_ok=True)

    def write(name, header, rows):
        with open(OUT / name, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(header)
            w.writerows(rows)

    ko_proteins = Counter(k for ks in protein_ko.values() for k in ks)
    write("kos.csv", ["ko_id:ID", "name", "protein_count:int", ":LABEL"],
          ((k, ko_names.get(k, ""), ko_proteins[k], "KO") for k in kos))
    write("pathways.csv", ["map_id:ID", "name", "category", "subcategory", "protein_count:int", ":LABEL"],
          ((m, map_names[m], *classes.get(m, ("", "")), len(pathway_proteins[m]), "Pathway") for m in used_maps))
    write("in_ortholog.csv", [":START_ID", ":END_ID", ":TYPE"],
          ((acc, k, "IN_ORTHOLOG") for acc in sorted(protein_ko) for k in sorted(protein_ko[acc])))
    write("in_pathway.csv", [":START_ID", ":END_ID", ":TYPE"],
          ((k, m, "IN_PATHWAY") for k in kos for m in sorted(ko_maps.get(k, ()))))
    write("associated_with.csv", [":START_ID", ":END_ID", ":TYPE", "shared:int", "jaccard:float"],
          ((m, go, "ASSOCIATED_WITH", n, f"{j:.5f}") for m, go, n, j in associations))

    n_edges = sum(map(len, protein_ko.values()))
    with_path = sum(1 for ks in protein_ko.values() if any(ko_maps.get(k) for k in ks))
    print(f"wrote {len(kos):,} KO nodes, {len(used_maps):,} Pathway nodes, {n_edges:,} IN_ORTHOLOG edges "
          f"({len(protein_ko):,} proteins, {with_path:,} of them in a pathway), "
          f"{sum(len(ko_maps.get(k, ())) for k in kos):,} IN_PATHWAY edges, {len(associations):,} ASSOCIATED_WITH edges "
          f"in {time.time() - t0:.0f}s")


if __name__ == "__main__":
    if len(sys.argv) > 2:
        sys.exit(__doc__)
    main(sys.argv[1] if len(sys.argv) == 2 else Path.home() / "peptide_models/kegg")
