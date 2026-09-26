#!/usr/bin/env python3
"""Build a SMALL stand-in FAISS index with the PRETRAINED ESM-2, so the app runs
end to end before the fine-tuned index arrives from the HPC cluster.

It embeds a subset of Swiss-Prot (all proteins up to --max-len residues, which covers
peptides, capped at --limit) with step3 pooling (CLS/EOS masked out; run the app with
POOLING=exclude_special against this index), L2-normalises, and writes an IndexFlatIP +
ids.json in the step-5 layout.

  python scripts/build_dev_index.py --tsv ../swissprot_full.tsv --out data/dev_vector_db
"""

import argparse
import csv
import json
import random
import time
from pathlib import Path

import faiss
import numpy as np
import torch
from transformers import AutoModel, AutoTokenizer


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--tsv", required=True)
    p.add_argument("--out", default="data/dev_vector_db")
    p.add_argument("--model", default="facebook/esm2_t12_35M_UR50D")
    p.add_argument("--max-len", type=int, default=120)
    p.add_argument("--limit", type=int, default=23000)
    p.add_argument("--all-under", type=int, default=50, help="always include every sequence up to this length")
    p.add_argument("--batch", type=int, default=64)
    p.add_argument("--seed", type=int, default=7)
    a = p.parse_args()

    csv.field_size_limit(10 ** 9)
    rows = []
    with open(a.tsv, encoding="utf-8", errors="replace", newline="") as f:
        for r in csv.DictReader(f, delimiter="\t"):
            s = (r.get("Sequence") or "").strip()
            if r.get("Entry") and 2 <= len(s) <= a.max_len:
                rows.append((r["Entry"].strip(), s))
    # every peptide <= --all-under residues, then random longer ones up to --limit
    short = [r for r in rows if len(r[1]) <= a.all_under]
    longer = [r for r in rows if len(r[1]) > a.all_under]
    random.Random(a.seed).shuffle(longer)
    rows = short + longer[: max(0, a.limit - len(short))]
    rows = sorted(rows, key=lambda x: len(x[1]))   # length-sorted batching (step3)
    print(f"Embedding {len(rows):,} sequences <= {a.max_len} aa with {a.model}")

    tok = AutoTokenizer.from_pretrained(a.model)
    model = AutoModel.from_pretrained(a.model).eval()
    out, t0 = [], time.time()
    with torch.no_grad():
        for i in range(0, len(rows), a.batch):
            seqs = [s for _, s in rows[i:i + a.batch]]
            inp = tok(seqs, return_tensors="pt", padding=True, truncation=True, max_length=1024)
            h = model(**inp).last_hidden_state
            mask = inp["attention_mask"].clone()
            mask[:, 0] = 0
            lengths = inp["attention_mask"].sum(1)
            for j, L in enumerate(lengths):
                mask[j, int(L) - 1] = 0
            m = mask.unsqueeze(-1).float()
            out.append(((h * m).sum(1) / m.sum(1).clamp(min=1e-9)).numpy())
            if (i // a.batch) % 50 == 0:
                done = i + len(seqs)
                print(f"  {done:,}/{len(rows):,}  {done / (time.time() - t0):.0f} seq/s", flush=True)

    emb = np.concatenate(out).astype("float32")
    faiss.normalize_L2(emb)
    index = faiss.IndexFlatIP(emb.shape[1])
    index.add(emb)
    outdir = Path(a.out)
    outdir.mkdir(parents=True, exist_ok=True)
    faiss.write_index(index, str(outdir / "swissprot_finetuned.faiss"))
    (outdir / "ids.json").write_text(json.dumps([e for e, _ in rows]))
    print(f"Done: {index.ntotal:,} vectors, dim {index.d}, {time.time() - t0:.0f}s -> {outdir}")


if __name__ == "__main__":
    main()
