#!/usr/bin/env python3
"""Build seq_hashes.npy: a 64-bit fingerprint of each FAISS protein's sequence.

Row i belongs to ids.json[i], so the app can find Swiss-Prot entries whose
sequence is identical to the query and leave them out of the neighbours
("Skip exact matches"). Sequences come from the step 1 download.

  python scripts/build_seq_hashes.py <swissprot_full.tsv> <ids.json> [out.npy]

The output defaults to seq_hashes.npy next to ids.json, where the app looks for it
(SEQ_HASHES in .env overrides that).
"""

import csv
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.retrieval import seq_hash  # noqa: E402


def main(tsv, ids_path, out=None):
    ids_path = Path(ids_path)
    out = Path(out) if out else ids_path.with_name("seq_hashes.npy")
    with open(ids_path, encoding="utf-8") as f:
        ids = json.load(f)
    csv.field_size_limit(1 << 26)
    seqs = {}
    with open(tsv, newline="", encoding="utf-8") as f:
        r = csv.reader(f, delimiter="\t")
        header = next(r)
        acc, seq = header.index("Entry"), header.index("Sequence")
        for row in r:
            seqs[row[acc]] = row[seq]
    missing = [i for i in ids if i not in seqs]
    if missing:
        sys.exit(f"{len(missing)} FAISS IDs have no sequence in {tsv}, e.g. {missing[:3]}")
    hashes = np.array([seq_hash(seqs[i]) for i in ids], dtype=np.int64)
    np.save(out, hashes)
    dup = len(hashes) - len(np.unique(hashes))
    print(f"{out}: {len(hashes)} sequences, {dup} share their sequence with an earlier entry")


if __name__ == "__main__":
    if len(sys.argv) not in (3, 4):
        sys.exit(__doc__)
    main(*sys.argv[1:])
