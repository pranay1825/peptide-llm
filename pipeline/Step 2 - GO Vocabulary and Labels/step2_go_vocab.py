"""
Step 2: GO Vocabulary + Multi-Hot Label Dataset
--------------------------------------------------
Reads swissprot_full.tsv (from Step 1), and:
    1. Builds a vocabulary of GO terms, filtered by minimum frequency
       (drops rare terms that are unlearnable noise)
    2. Converts each peptide's GO terms into a multi-hot label vector
    3. Splits into train/val sets
    4. Saves everything to Google Drive for use in later steps

Output files (all saved to DRIVE_DIR):
    go_vocab.json          -> {go_id: index} mapping, filtered vocabulary
    train_data.json        -> list of {uniprot_id, sequence, labels: [0/1,...]}
    val_data.json           -> same structure, held-out validation set
"""

import csv
import json
import os
import random
from collections import Counter

DRIVE_DIR = os.path.expanduser("~/peptide_llm")
INPUT_FILE = os.path.join(DRIVE_DIR, "swissprot_full.tsv")

GO_VOCAB_FILE = os.path.join(DRIVE_DIR, "go_vocab.json")
TRAIN_FILE = os.path.join(DRIVE_DIR, "train_data.json")
VAL_FILE = os.path.join(DRIVE_DIR, "val_data.json")

MIN_GO_TERM_FREQUENCY = 50   # drop GO terms appearing in fewer than this many proteins
VAL_FRACTION = 0.1           # 10% held out for validation
MAX_SEQ_LEN = 1022           # consistent with ESM-2's practical limit
RANDOM_SEED = 42


def load_raw_entries():
    """
    Reads the TSV from Step 1. Expected columns: Entry, Sequence, Gene Ontology IDs
    (UniProt's stream API returns headers matching the requested `fields`).
    """
    entries = []
    with open(INPUT_FILE, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f, delimiter="\t")
        for row in reader:
            uniprot_id = row.get("Entry")
            sequence = row.get("Sequence")
            go_raw = row.get("Gene Ontology IDs", "") or ""

            if not uniprot_id or not sequence:
                continue

            # GO IDs come semicolon-separated, e.g. "GO:0005179; GO:0008083"
            go_terms = [g.strip() for g in go_raw.split(";") if g.strip()]

            entries.append({
                "uniprot_id": uniprot_id,
                "sequence": sequence[:MAX_SEQ_LEN],
                "go_terms": go_terms,
            })

    print(f"Loaded {len(entries)} raw entries from {INPUT_FILE}")
    return entries


def build_filtered_vocab(entries, min_freq: int):
    """
    Counts GO term frequency across all entries, keeps only terms
    appearing in at least `min_freq` proteins.
    """
    counter = Counter()
    for e in entries:
        counter.update(set(e["go_terms"]))  # set() avoids double-counting dupes per entry

    filtered_terms = [term for term, count in counter.items() if count >= min_freq]
    filtered_terms.sort()  # deterministic ordering

    vocab = {term: idx for idx, term in enumerate(filtered_terms)}

    print(f"Total unique GO terms seen: {len(counter)}")
    print(f"GO terms kept after min_freq={min_freq} filter: {len(vocab)}")

    return vocab


def build_labeled_dataset(entries, vocab):
    """
    Converts each entry's go_terms into a multi-hot vector against `vocab`.
    Entries with zero surviving GO terms (all filtered out) are dropped —
    they'd contribute no learning signal.
    """
    labeled = []
    dropped = 0

    for e in entries:
        indices = [vocab[g] for g in e["go_terms"] if g in vocab]
        if not indices:
            dropped += 1
            continue

        label_vector = [0] * len(vocab)
        for idx in indices:
            label_vector[idx] = 1

        labeled.append({
            "uniprot_id": e["uniprot_id"],
            "sequence": e["sequence"],
            "labels": label_vector,
        })

    print(f"Entries with at least one valid GO label: {len(labeled)}")
    print(f"Entries dropped (no surviving GO terms): {dropped}")

    return labeled


def train_val_split(labeled, val_fraction: float, seed: int):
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
    entries = load_raw_entries()

    vocab = build_filtered_vocab(entries, MIN_GO_TERM_FREQUENCY)
    save_json(vocab, GO_VOCAB_FILE)

    labeled = build_labeled_dataset(entries, vocab)
    train_set, val_set = train_val_split(labeled, VAL_FRACTION, RANDOM_SEED)

    save_json(train_set, TRAIN_FILE)
    save_json(val_set, VAL_FILE)

    print("\nStep 2 complete.")
    print(f"Vocabulary size (num_go_terms): {len(vocab)}")
    print(f"This number is your classification head's output dimension in Step 5.")
