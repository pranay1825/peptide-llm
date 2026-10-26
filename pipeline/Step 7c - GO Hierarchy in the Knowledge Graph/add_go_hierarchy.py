#!/usr/bin/env python3
"""Add the GO hierarchy to the global knowledge graph: parent links between GO terms.

The graph holds each protein's direct GO annotations only. GO itself is a hierarchy: a term is a
kind of (is_a) or a part of (part_of) broader terms, up to the three roots, e.g.

    GO:0050830 defense response to Gram-positive bacterium
      -is_a-> GO:0042742 defense response to bacterium -is_a-> GO:0006952 defense response -> ...

This script turns go-basic.obo into graph data:

    (:GOTerm)-[:IS_A]->(:GOTerm)      (:GOTerm)-[:PART_OF]->(:GOTerm)        child -> parent

go-basic is the GO edition meant for propagating annotations: its is_a and part_of links never cross
the three aspects. These are the same two relations the evaluation (Evaluation - GO Prediction
Accuracy) propagates over, as CAFA does. The regulates relations are left out: a protein that
regulates a process does not take part in it.

Some annotated terms are obsolete in this GO release (the annotations are older than the ontology).
When GO names a single replacement (replaced_by), annotations to the obsolete term may be moved to
it, so the term gets a link to its replacement:

    (:GOTerm {obsolete: true})-[:REPLACED_BY]->(:GOTerm)

e.g. GO:0005615 obsolete extracellular space -> GO:0005576 extracellular region. Obsolete terms that
only list "consider" alternatives keep their annotations but have no parents.

Ancestors that no Swiss-Prot protein is annotated with directly become GOTerm nodes too (with
protein_count 0), so every term has its full path to the root. Each term also gets
propagated_count: the proteins annotated with the term or any more specific term below it (the
true path rule, following REPLACED_BY too).

Output (next to the other neo4j_import CSVs, read by setup_neo4j.sh, load_go_hierarchy.cypher and
peptide-rag-app/scripts/build_kg_sqlite.py):
    neo4j_import/go_ancestor_terms.csv  go_id:ID,name,namespace,protein_count:int,:LABEL
    neo4j_import/go_parents.csv         :START_ID,:END_ID,:TYPE
    neo4j_import/go_term_stats.csv      go_id,propagated_count,obsolete

    python add_go_hierarchy.py [go-basic.obo]
"""

import csv
import sys
import time
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE / "neo4j_import"
ASPECT = {"biological_process": "BP", "molecular_function": "MF", "cellular_component": "CC"}
RELATIONS = {"is_a": "IS_A", "part_of": "PART_OF"}


def read_obo(path):
    """{go_id: {name, ns, obsolete, parents: [(TYPE, parent_id)]}} for every [Term] stanza."""
    terms, cur = {}, None
    for line in open(path, encoding="utf-8"):
        line = line.rstrip("\n")
        if line == "[Term]":
            cur = {"parents": [], "obsolete": False}
        elif line.startswith("[") and line.endswith("]"):
            cur = None
        elif cur is None:
            continue
        elif line.startswith("id: "):
            terms[line[4:]] = cur
        elif line.startswith("name: "):
            cur["name"] = line[6:]
        elif line.startswith("namespace: "):
            cur["ns"] = ASPECT[line[11:]]
        elif line.startswith("is_obsolete: true"):
            cur["obsolete"] = True
        elif line.startswith("replaced_by: "):
            cur.setdefault("replaced_by", []).append(line[13:])
        elif line.startswith("is_a: "):
            cur["parents"].append(("IS_A", line[6:16]))
        elif line.startswith("relationship: "):
            rel, target = line[14:].split()[:2]
            if rel in RELATIONS:
                cur["parents"].append((RELATIONS[rel], target))
    return terms


def main(obo):
    t0 = time.time()
    terms = read_obo(obo)
    with open(OUT / "go_terms.csv", newline="", encoding="utf-8") as f:
        graph_terms = [row[0] for row in list(csv.reader(f))[1:]]
    missing = [t for t in graph_terms if t not in terms]
    if missing:
        sys.exit(f"{len(missing)} graph GO terms are not in {obo}, e.g. {missing[:3]}; use the go-basic.obo the graph was built with")
    # an obsolete term with exactly one (current) replacement links to it
    for t in graph_terms:
        rep = terms[t].get("replaced_by", [])
        if terms[t]["obsolete"] and len(rep) == 1 and rep[0] in terms and not terms[rep[0]]["obsolete"]:
            terms[t]["parents"].append(("REPLACED_BY", rep[0]))

    ancestors = {}

    def up(t):
        """t and all its ancestors (iterative: GO paths are up to ~20 levels deep)."""
        if t not in ancestors:
            seen, stack = {t}, [t]
            while stack:
                for _, p in terms[stack.pop()]["parents"]:
                    if p not in seen:
                        seen.add(p)
                        stack.append(p)
            ancestors[t] = frozenset(seen)
        return ancestors[t]

    nodes = set().union(*(up(t) for t in graph_terms))
    extra = sorted(nodes - set(graph_terms))
    edges = sorted((c, p, rel) for c in nodes for rel, p in terms[c]["parents"])

    # propagated_count: proteins annotated with the term or any of its descendants
    direct = {}
    with open(OUT / "has_go_term.csv", newline="", encoding="utf-8") as f:
        r = csv.reader(f)
        next(r)
        for acc, go, *_ in r:
            direct.setdefault(acc, []).append(go)
    propagated = Counter()
    for gos in direct.values():
        propagated.update(set().union(*(up(g) for g in gos)))

    with open(OUT / "go_ancestor_terms.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["go_id:ID", "name", "namespace", "protein_count:int", ":LABEL"])
        w.writerows((t, terms[t]["name"], terms[t]["ns"], 0, "GOTerm") for t in extra)
    with open(OUT / "go_parents.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow([":START_ID", ":END_ID", ":TYPE"])
        w.writerows(edges)
    with open(OUT / "go_term_stats.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["go_id", "propagated_count", "obsolete"])
        w.writerows((t, propagated[t], "true" if terms[t]["obsolete"] else "false") for t in sorted(nodes))

    kinds = Counter(rel for *_, rel in edges)
    obsolete = sum(terms[t]["obsolete"] for t in graph_terms)
    print(f"{len(graph_terms):,} annotated GO terms ({obsolete} obsolete in this GO release, {kinds['REPLACED_BY']} of them "
          f"with a replacement) + {len(extra):,} ancestor-only terms; {kinds['IS_A']:,} IS_A, {kinds['PART_OF']:,} PART_OF "
          f"and {kinds['REPLACED_BY']} REPLACED_BY edges; "
          f"propagated counts over {len(direct):,} annotated proteins, in {time.time() - t0:.0f}s")


if __name__ == "__main__":
    if len(sys.argv) > 2:
        sys.exit(__doc__)
    main(sys.argv[1] if len(sys.argv) == 2 else HERE / "go-basic.obo")
