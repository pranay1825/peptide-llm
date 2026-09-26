"""
Step 3: Batched Embedding Generation (Pretrained Baseline)
---------------------------------------------------------------
Generates ESM-2 embeddings for the FULL Swiss-Prot dataset (~570K entries),
using GPU batching instead of one-sequence-at-a-time inference.

Key differences from the earlier batch_embed.py:
    - Sequences are BATCHED (multiple per forward pass), not looped one by one
    - Sequences are SORTED BY LENGTH before batching, so each batch has
      similar-length sequences -> less wasted padding -> faster
    - Progress is CHECKPOINTED to Drive every N batches, so a Colab
      disconnect only costs you a few minutes, not hours

Output (saved to Drive):
    embeddings_pretrained.npy  -> [N, hidden_dim] float32 matrix
    ids_pretrained.json        -> [N] list of UniProt IDs, same row order

Run on Colab with a GPU runtime (Runtime -> Change runtime type -> T4 GPU).
"""

import csv
import json
import os
import time
import numpy as np
import torch
from transformers import AutoTokenizer, AutoModel

DRIVE_DIR = os.path.expanduser("~/peptide_llm")
INPUT_FILE = os.path.join(DRIVE_DIR, "swissprot_full.tsv")

EMBEDDINGS_OUT = os.path.join(DRIVE_DIR, "embeddings_pretrained.npy")
IDS_OUT = os.path.join(DRIVE_DIR, "ids_pretrained.json")
CHECKPOINT_FILE = os.path.join(DRIVE_DIR, "embed_checkpoint.json")  # tracks progress

MODEL_NAME = "facebook/esm2_t12_35M_UR50D"
MAX_SEQ_LEN = 1022
BATCH_SIZE = 32          # sequences per forward pass; lower if you hit GPU OOM
CHECKPOINT_EVERY = 200   # save progress every N batches


def load_entries():
    entries = []
    with open(INPUT_FILE, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f, delimiter="\t")
        for row in reader:
            uniprot_id = row.get("Entry")
            sequence = row.get("Sequence")
            if uniprot_id and sequence:
                entries.append((uniprot_id, sequence[:MAX_SEQ_LEN]))
    print(f"Loaded {len(entries)} entries")
    return entries


def load_model():
    print(f"Loading {MODEL_NAME} ...")
    tokenizer = AutoTokenizer.from_pretrained(MODEL_NAME)
    model = AutoModel.from_pretrained(MODEL_NAME)
    model.eval()

    device = "cuda" if torch.cuda.is_available() else "cpu"
    if device == "cpu":
        print("WARNING: No GPU detected. This will be very slow at full scale. "
              "In Colab: Runtime -> Change runtime type -> select a GPU.")
    model.to(device)
    print(f"Model loaded on {device}")
    return tokenizer, model, device


def embed_batch(sequences, tokenizer, model, device):
    """
    Runs a batch of sequences through ESM-2 in one forward pass and returns
    mean-pooled embeddings for each (CLS/EOS tokens masked out per-sequence,
    respecting each sequence's own true length within the padded batch).
    """
    inputs = tokenizer(
        sequences, return_tensors="pt", padding=True, truncation=True, max_length=MAX_SEQ_LEN
    ).to(device)

    with torch.no_grad():
        outputs = model(**inputs)

    token_embeddings = outputs.last_hidden_state       # [B, L, H]
    attention_mask = inputs["attention_mask"]           # [B, L], 1 = real token, 0 = padding

    mask = attention_mask.clone()
    # Zero out CLS (position 0) for every sequence in the batch
    mask[:, 0] = 0
    # Zero out EOS (last real token) per-sequence, since real lengths differ within a padded batch
    seq_lengths = attention_mask.sum(dim=1)  # [B]
    for i, length in enumerate(seq_lengths):
        mask[i, length - 1] = 0

    mask = mask.unsqueeze(-1).expand(token_embeddings.size()).float()
    summed = torch.sum(token_embeddings * mask, dim=1)
    counts = torch.clamp(mask.sum(dim=1), min=1e-9)
    mean_pooled = summed / counts

    return mean_pooled.cpu().numpy()


def load_checkpoint():
    if os.path.exists(CHECKPOINT_FILE):
        with open(CHECKPOINT_FILE, "r") as f:
            return json.load(f)
    return {"completed_batches": 0}


def save_checkpoint(completed_batches):
    with open(CHECKPOINT_FILE, "w") as f:
        json.dump({"completed_batches": completed_batches}, f)


def main():
    entries = load_entries()

    # Sort by sequence length -> batches contain similar-length sequences ->
    # far less wasted compute on padding tokens than random order would cause
    entries.sort(key=lambda e: len(e[1]))

    tokenizer, model, device = load_model()

    checkpoint = load_checkpoint()
    start_batch = checkpoint["completed_batches"]

    num_batches = (len(entries) + BATCH_SIZE - 1) // BATCH_SIZE
    print(f"Total batches: {num_batches} | Resuming from batch {start_batch}")

    # If resuming, load previously saved partial results; otherwise start fresh
    if start_batch > 0 and os.path.exists(EMBEDDINGS_OUT) and os.path.exists(IDS_OUT):
        all_embeddings = list(np.load(EMBEDDINGS_OUT))
        with open(IDS_OUT, "r") as f:
            all_ids = json.load(f)
        print(f"Resumed with {len(all_ids)} already-embedded entries")
    else:
        all_embeddings = []
        all_ids = []

    start = time.time()

    for batch_idx in range(start_batch, num_batches):
        batch = entries[batch_idx * BATCH_SIZE: (batch_idx + 1) * BATCH_SIZE]
        batch_ids = [e[0] for e in batch]
        batch_sequences = [e[1] for e in batch]

        embeddings = embed_batch(batch_sequences, tokenizer, model, device)

        all_embeddings.extend(embeddings)
        all_ids.extend(batch_ids)

        if (batch_idx + 1) % CHECKPOINT_EVERY == 0 or batch_idx == num_batches - 1:
            np.save(EMBEDDINGS_OUT, np.stack(all_embeddings))
            with open(IDS_OUT, "w") as f:
                json.dump(all_ids, f)
            save_checkpoint(batch_idx + 1)

            elapsed = time.time() - start
            done = batch_idx + 1 - start_batch
            rate = done / elapsed if elapsed > 0 else 0
            remaining = (num_batches - (batch_idx + 1)) / rate if rate > 0 else float("inf")
            print(f"Batch {batch_idx+1}/{num_batches} | "
                  f"{len(all_ids)} embedded | "
                  f"~{remaining/60:.1f} min remaining")

    print(f"\nDone. Final embeddings shape: {np.stack(all_embeddings).shape}")
    print(f"Saved to {EMBEDDINGS_OUT} and {IDS_OUT}")


if __name__ == "__main__":
    main()
