"""
Step 2b: Build Train/Val Label Data (Memory-Efficient Version)
------------------------------------------------------------------
Fix vs. original step2_go_vocab.py: stores each entry's GO labels as a
SPARSE list of active indices (e.g. [45, 892, 1301]) instead of a dense
[0,0,1,0,...] vector of length len(vocab). At 570K entries x a few
thousand GO terms, dense vectors can exhaust Colab's RAM before the
script ever reaches the save step -- this is why train_data.json and
val_data.json never got created.

Dense vectors are expanded on the fly per-batch during training
(Step 4's Dataset class needs a small update to match -- see note below).

Assumes go_vocab.json already exists (it did save successfully last time).

Output (saved to Drive):
    train_data.json   -> [{uniprot_id, sequence, label_indices: [int,...]}, ...]
    val_data.json      -> same structure, held-out set
"""

import csv
import json
import os
import random

DRIVE_DIR = os.path.expanduser("~/peptide_llm")
INPUT_FILE = os.path.join(DRIVE_DIR, "swissprot_full.tsv")
GO_VOCAB_FILE = os.path.join(DRIVE_DIR, "go_vocab.json")

TRAIN_FILE = os.path.join(DRIVE_DIR, "train_data.json")
VAL_FILE = os.path.join(DRIVE_DIR, "val_data.json")

VAL_FRACTION = 0.1
MAX_SEQ_LEN = 1022
RANDOM_SEED = 42


def load_vocab():
    with open(GO_VOCAB_FILE, "r") as f:
        vocab = json.load(f)
    print(f"Loaded GO vocabulary: {len(vocab)} terms")
    return vocab


def load_raw_entries():
    entries = []
    with open(INPUT_FILE, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f, delimiter="\t")
        for row in reader:
            uniprot_id = row.get("Entry")
            sequence = row.get("Sequence")
            go_raw = row.get("Gene Ontology IDs", "") or ""

            if not uniprot_id or not sequence:
                continue

            go_terms = [g.strip() for g in go_raw.split(";") if g.strip()]

            entries.append({
                "uniprot_id": uniprot_id,
                "sequence": sequence[:MAX_SEQ_LEN],
                "go_terms": go_terms,
            })

    print(f"Loaded {len(entries)} raw entries")
    return entries


def build_labeled_dataset_sparse(entries, vocab):
    """
    Stores label_indices (sparse) instead of a full dense vector per entry.
    Massively cheaper on memory at full-dataset scale.
    """
    labeled = []
    dropped = 0

    for e in entries:
        indices = sorted(vocab[g] for g in e["go_terms"] if g in vocab)
        if not indices:
            dropped += 1
            continue

        labeled.append({
            "uniprot_id": e["uniprot_id"],
            "sequence": e["sequence"],
            "label_indices": indices,   # sparse: just the active GO term indices
        })

    print(f"Entries with at least one valid GO label: {len(labeled)}")
    print(f"Entries dropped (no surviving GO terms): {dropped}")
    return labeled


def train_val_split(labeled, val_fraction, seed):
    random.seed(seed)
    shuffled = labeled[:]
    random.shuffle(shuffled)

    val_size = int(len(shuffled) * val_fraction)
    val_set = shuffled[:val_size]
    train_set = shuffled[val_size:]

    print(f"Train set: {len(train_set)} | Val set: {len(val_set)}")
    return train_set, val_set


def save_json(obj, path):
    with open(path, "w") as f:
        json.dump(obj, f)
    print(f"Saved: {path}")


if __name__ == "__main__":
    vocab = load_vocab()
    entries = load_raw_entries()

    labeled = build_labeled_dataset_sparse(entries, vocab)
    train_set, val_set = train_val_split(labeled, VAL_FRACTION, RANDOM_SEED)

    save_json(train_set, TRAIN_FILE)
    save_json(val_set, VAL_FILE)

    print("\nStep 2b complete.")
    print(f"num_go_terms (classification head output size) = {len(vocab)}")
