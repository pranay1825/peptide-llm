#!/usr/bin/env python3
"""Add the KofamScan-predicted KO groups to the KEGG layer of the global knowledge graph.

KEGG links a Swiss-Prot protein to a KO only through a KEGG gene (add_kegg.py), so 151,203 graph
proteins had none. KofamScan (Step 7d, peptide_models/kofam_job) scored them against KEGG's KOfam
profiles (HMMER) and assigned 63,213 of them a KO. Every assignment is loaded, marked as predicted:

    (:Protein)-[:IN_ORTHOLOG {source: 'kofam', score, threshold, f_measure, low_confidence}]->(:KO)

KEGG's own links keep no properties (source 'kegg' when read). f_measure is that of the KO's
profile (how well its threshold separated members from non-members when KEGG built it);
low_confidence marks profiles with F-measure below LOW_CONFIDENCE_F. On 10,000 proteins whose KEGG
KOs are known, 99.4% of assignments with F >= 0.9 agreed with KEGG, 92.9% with 0.7-0.9 and 59.1%
below 0.7 (kofam_summary.txt). Predictions for proteins that already have a KEGG KO (that validation
sample) are left out: KEGG's link is kept.

KO and Pathway nodes get protein_count = all graph proteins linked (KEGG + predicted), with
predicted_count = those linked only by prediction and low_confidence_count = those linked only by
low-confidence predictions. KOs and pathways that only predicted proteins reach are added. The
pathway <-> GO associations (ASSOCIATED_WITH) stay those of add_kegg.py, computed from KEGG's links.

LOCAL USE ONLY, like the rest of KEGG: the predictions are KEGG data.

Inputs: kofam_predicted.tsv (kofam_assign.py), kegg_import/ (add_kegg.py), the KEGG downloads in DATA
(ko_list.tsv, ko_pathway.tsv, pathway_list.tsv, br08901.keg) and neo4j_import/proteins.csv.

Output (kegg_import/, read by load_kofam_predictions.cypher and peptide-rag-app/scripts/build_kegg_sqlite.py):
    kofam_in_ortholog.csv  the predicted Protein -> KO links
    kofam_kos.csv          every KO node with its counts (replaces kos.csv's rows)
    kofam_pathways.csv     every Pathway node with its counts (replaces pathways.csv's rows)
    kofam_in_pathway.csv   KO -> Pathway links of the KOs that only predicted proteins reach

    python add_kofam_predictions.py [kofam_predicted.tsv] [DATA]
        (defaults: ~/peptide_models/kofam_job/kofam_predicted.tsv, ~/peptide_models/kegg)
"""

import csv
import sys
import time
from collections import defaultdict
from pathlib import Path

from add_kegg import hierarchy, tsv

HERE = Path(__file__).resolve().parent
OUT = HERE / "kegg_import"
LOW_CONFIDENCE_F = 0.7


def rows(path):
    with open(path, newline="", encoding="utf-8") as f:
        r = csv.reader(f)
        next(r)
        yield from r


def main(predicted, data):
    t0 = time.time()
    data = Path(data)
    graph = {r[0] for r in rows(HERE / "neo4j_import/proteins.csv")}
    kegg_ko = defaultdict(set)                      # KEGG's links: protein -> KOs
    for acc, ko, _ in rows(OUT / "in_ortholog.csv"):
        kegg_ko[acc].add(ko)
    ko_maps = defaultdict(set)
    for ko, m, _ in rows(OUT / "in_pathway.csv"):
        ko_maps[ko].add(m)
    ko_nodes = {k: name for k, name, _, _ in rows(OUT / "kos.csv")}
    map_nodes = {m: (name, a, b, int(n)) for m, name, a, b, n, _ in rows(OUT / "pathways.csv")}

    # the predictions, minus proteins KEGG already links to a KO
    links, skipped, outside = {}, set(), set()
    with open(predicted, encoding="utf-8") as f:
        next(f)
        for line in f:
            acc, ko, score, threshold, _type, fm, _e, definition = line.rstrip("\n").split("\t")
            if acc not in graph:
                outside.add(acc)
            elif acc in kegg_ko:
                skipped.add(acc)
            else:
                links[acc, ko] = (float(score), float(threshold), float(fm), definition)
    print(f"{len(links):,} predicted links for {len({a for a, _ in links}):,} proteins; left out "
          f"{len(skipped):,} proteins KEGG already links to a KO, {len(outside):,} not in the graph", flush=True)

    # KOs and pathways only predicted proteins reach: names and pathway links from the KEGG downloads
    new_kos = sorted({k for _, k in links} - set(ko_nodes))
    ko_names = {k.removeprefix("ko:"): name for k, name in tsv(data / "ko_list.tsv")}
    map_names = {m.removeprefix("path:"): name for m, name in tsv(data / "pathway_list.tsv")}
    classes = hierarchy(data / "br08901.keg")
    all_maps = defaultdict(set)
    for ko, m in tsv(data / "ko_pathway.tsv"):
        m = m.removeprefix("path:")
        if m.startswith("map") and m in map_names:
            all_maps[ko.removeprefix("ko:")].add(m)
    new_in_pathway = [(k, m) for k in new_kos for m in sorted(all_maps.get(k, ()))]
    for k, m in new_in_pathway:
        ko_maps[k].add(m)
    for k in new_kos:
        ko_nodes[k] = ko_names.get(k) or next(d for (_, kk), (*_, d) in links.items() if kk == k)
    new_maps = sorted({m for _, m in new_in_pathway} - set(map_nodes))
    for m in new_maps:
        map_nodes[m] = (map_names[m], *classes.get(m, ("", "")), 0)

    # counts: per protein, how it reaches each KO and pathway (KEGG beats predicted beats low confidence)
    LEVEL = {"kegg": 0, "predicted": 1, "low": 2}
    ko_level, map_level = defaultdict(dict), defaultdict(dict)

    def reach(table, key, acc, level):
        old = table[key].get(acc)
        if old is None or LEVEL[level] < LEVEL[old]:
            table[key][acc] = level

    for acc, kos in kegg_ko.items():
        for k in kos:
            reach(ko_level, k, acc, "kegg")
            for m in ko_maps.get(k, ()):
                reach(map_level, m, acc, "kegg")
    f_measure = {}
    for (acc, k), (_, _, fm, _) in links.items():
        f_measure[k] = fm
        level = "low" if fm < LOW_CONFIDENCE_F else "predicted"
        reach(ko_level, k, acc, level)
        for m in ko_maps.get(k, ()):
            reach(map_level, m, acc, level)

    kegg_only = {m: sum(1 for v in map_level[m].values() if v == "kegg") for m in map_nodes}
    wrong = [m for m, (*_, n) in map_nodes.items() if kegg_only[m] != n]
    if wrong:
        sys.exit(f"pathway counts differ from pathways.csv for {len(wrong)} maps (e.g. {wrong[:3]}): "
                 f"re-run add_kegg.py first")

    def counts(levels):
        v = list(levels.values())
        return len(v), v.count("predicted") + v.count("low"), v.count("low")

    def write(name, header, out):
        with open(OUT / name, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(header)
            w.writerows(out)

    write("kofam_in_ortholog.csv",
          [":START_ID", ":END_ID", ":TYPE", "source", "score:float", "threshold:float", "f_measure:float",
           "low_confidence:boolean"],
          ((acc, k, "IN_ORTHOLOG", "kofam", s, t, f"{fm:.3f}", str(fm < LOW_CONFIDENCE_F).lower())
           for (acc, k), (s, t, fm, _) in sorted(links.items())))
    write("kofam_kos.csv",
          ["ko_id:ID", "name", "protein_count:int", "predicted_count:int", "low_confidence_count:int",
           "f_measure:float", ":LABEL"],
          ((k, ko_nodes[k], *counts(ko_level[k]), f"{f_measure[k]:.3f}" if k in f_measure else "", "KO")
           for k in sorted(ko_nodes)))
    write("kofam_pathways.csv",
          ["map_id:ID", "name", "category", "subcategory", "protein_count:int", "predicted_count:int",
           "low_confidence_count:int", ":LABEL"],
          ((m, *map_nodes[m][:3], *counts(map_level[m]), "Pathway") for m in sorted(map_nodes)))
    write("kofam_in_pathway.csv", [":START_ID", ":END_ID", ":TYPE"],
          ((k, m, "IN_PATHWAY") for k, m in new_in_pathway))

    n_low = sum(1 for v in links.values() if v[2] < LOW_CONFIDENCE_F)
    only_low = {a for (a, _) in links} - {a for (a, _), v in links.items() if v[2] >= LOW_CONFIDENCE_F}
    in_pathway = {a for levels in map_level.values() for a, v in levels.items() if v != "kegg"}
    print(f"wrote {len(links):,} predicted IN_ORTHOLOG links ({n_low:,} low confidence, F < {LOW_CONFIDENCE_F}; "
          f"{len(only_low):,} proteins have only low-confidence KOs), {len(new_kos):,} new KO nodes, "
          f"{len(new_maps):,} new Pathway nodes, {len(new_in_pathway):,} new IN_PATHWAY links; "
          f"{len(in_pathway):,} of the predicted proteins reach a pathway (overview maps included), "
          f"in {time.time() - t0:.0f}s")


if __name__ == "__main__":
    if len(sys.argv) > 3:
        sys.exit(__doc__)
    main(sys.argv[1] if len(sys.argv) > 1 else Path.home() / "peptide_models/kofam_job/kofam_predicted.tsv",
         sys.argv[2] if len(sys.argv) > 2 else Path.home() / "peptide_models/kegg")
