#!/usr/bin/env python3
"""Build the KofamScan input: the knowledge-graph proteins that have no KEGG KO, plus a validation sample.

  sequences.fasta          every graph protein without a KEGG KO (151,203 in Oct 2026), then 10,000 random
                           proteins whose KEGG KOs are known (seed 7), to measure agreement with KEGG
  validation_kegg_kos.tsv  those 10,000 proteins and their KEGG KOs (KEGG data: local use only)

Run on the PC, where the inputs live:
    python3 make_input.py [swissprot_full.tsv] [kg.sqlite] [kegg.sqlite]
"""

import csv
import random
import sqlite3
import sys
from collections import defaultdict
from pathlib import Path

TSV = sys.argv[1] if len(sys.argv) > 1 else \
    "/mnt/c/Users/prana/Documents/LLM/Server_files/Peptide_llm/Step 1 - Data Download/swissprot_full.tsv"
KG = sys.argv[2] if len(sys.argv) > 2 else str(Path.home() / "peptide_models/kg.sqlite")
KEGG = sys.argv[3] if len(sys.argv) > 3 else str(Path.home() / "peptide_models/kegg.sqlite")
VALIDATION = 10000


def main():
    kg = sqlite3.connect("file:{}?mode=ro".format(KG), uri=True)
    kk = sqlite3.connect("file:{}?mode=ro".format(KEGG), uri=True)
    graph = {a for (a,) in kg.execute("SELECT uniprot_id FROM proteins")}
    kos = defaultdict(set)
    for a, k in kk.execute("SELECT uniprot_id, ko FROM protein_ko"):
        kos[a].add(k)
    csv.field_size_limit(1 << 30)
    seqs = {}
    with open(TSV, newline="", encoding="utf-8") as f:
        r = csv.reader(f, delimiter="\t")
        h = next(r)
        ia, isq = h.index("Entry"), h.index("Sequence")
        for row in r:
            if row[ia] in graph:
                seqs[row[ia]] = row[isq]
    no_ko = sorted(a for a in graph if a not in kos and seqs.get(a))
    random.seed(7)
    val = sorted(random.sample(sorted(a for a in kos if seqs.get(a)), VALIDATION))
    with open("sequences.fasta", "w") as f:
        for a in no_ko + val:
            s = seqs[a]
            f.write(">{}\n{}\n".format(a, "\n".join(s[i:i + 80] for i in range(0, len(s), 80))))
    with open("validation_kegg_kos.tsv", "w") as f:
        f.write("uniprot_id\tkegg_kos\n")
        for a in val:
            f.write("{}\t{}\n".format(a, ",".join(sorted(kos[a]))))
    print("{:,} graph proteins; {:,} with a KEGG KO; wrote {:,} without a KO + {:,} validation".format(
        len(graph), len(kos), len(no_ko), len(val)))


if __name__ == "__main__":
    main()
