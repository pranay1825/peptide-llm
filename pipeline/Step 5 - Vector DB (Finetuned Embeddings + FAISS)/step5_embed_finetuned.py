
import os
import json
import csv
import argparse
from pathlib import Path

import numpy as np
import torch
from tqdm import tqdm
from transformers import AutoTokenizer, AutoModel


# ============================================================
# 1. ARGUMENTS
# ============================================================

parser = argparse.ArgumentParser(
    description="Generate Swiss-Prot embeddings using fine-tuned ESM-2"
)

parser.add_argument(
    "--database",
    type=str,
    default="swissprot_full.tsv",
    help="Path to Swiss-Prot TSV file"
)

parser.add_argument(
    "--model_dir",
    type=str,
    default="esm2_t12_35M_UR50D",
    help="Path to the original ESM-2 model directory"
)

parser.add_argument(
    "--checkpoint",
    type=str,
    default="best_finetuned_encoder.pt",
    help="Path to fine-tuned ESM-2 checkpoint"
)

parser.add_argument(
    "--output_dir",
    type=str,
    default="finetuned_embeddings",
    help="Directory for generated embeddings"
)

parser.add_argument(
    "--id_col",
    type=str,
    default=None,
    help="UniProt ID column name in the TSV"
)

parser.add_argument(
    "--seq_col",
    type=str,
    default=None,
    help="Protein sequence column name in the TSV"
)

parser.add_argument(
    "--batch_size",
    type=int,
    default=8,
    help="Number of sequences per batch"
)

parser.add_argument(
    "--max_length",
    type=int,
    default=1024,
    help="Maximum tokenized sequence length"
)

parser.add_argument(
    "--device",
    type=str,
    default="auto",
    choices=["auto", "cuda", "cpu"],
    help="Device to use"
)

args = parser.parse_args()


# ============================================================
# 2. DEVICE
# ============================================================

if args.device == "cuda":
    if not torch.cuda.is_available():
        raise RuntimeError("CUDA requested, but no GPU is available.")

    device = torch.device("cuda")

elif args.device == "cpu":
    device = torch.device("cpu")

else:
    device = torch.device(
        "cuda" if torch.cuda.is_available() else "cpu"
    )

print("Using device:", device)

if device.type == "cuda":
    print("GPU:", torch.cuda.get_device_name(0))


# ============================================================
# 3. LOAD TOKENIZER AND BASE ESM-2 MODEL
# ============================================================

print("\nLoading ESM-2 model...")

tokenizer = AutoTokenizer.from_pretrained(
    args.model_dir,
    local_files_only=True
)

model = AutoModel.from_pretrained(
    args.model_dir,
    local_files_only=True
)


# ============================================================
# 4. LOAD FINE-TUNED CHECKPOINT
# ============================================================

print("Loading fine-tuned checkpoint:", args.checkpoint)

checkpoint = torch.load(
    args.checkpoint,
    map_location="cpu",
)


def extract_state_dict(checkpoint):
    """
    Extract a model state dictionary from common checkpoint formats.
    """

    if isinstance(checkpoint, dict):

        # Common checkpoint keys
        for key in [
            "model_state_dict",
            "state_dict",
            "model",
            "encoder_state_dict",
            "encoder"
        ]:
            if key in checkpoint:
                candidate = checkpoint[key]

                if isinstance(candidate, dict):
                    return candidate

        # The checkpoint itself may be a state_dict
        if all(isinstance(k, str) for k in checkpoint.keys()):
            if any(
                isinstance(v, torch.Tensor)
                for v in checkpoint.values()
            ):
                return checkpoint

    raise ValueError(
        "Could not find a model state_dict in the checkpoint. "
        "Inspect the saving code in step4_finetune.py."
    )


state_dict = extract_state_dict(checkpoint)


# Remove common wrappers from parameter names.
# This is useful if the model was trained using DataParallel
# or stored under an 'encoder.' prefix.
clean_state_dict = {}

for key, value in state_dict.items():

    new_key = key

    if new_key.startswith("module."):
        new_key = new_key[len("module."):]

    # Uncomment this only if your fine-tuning code saved
    # the ESM-2 model under an explicit encoder prefix.
    #
    # if new_key.startswith("encoder."):
    #     new_key = new_key[len("encoder."):]

    clean_state_dict[new_key] = value


# Load the fine-tuned weights.
# strict=True is safest: it prevents silent architecture mismatch.
missing_keys, unexpected_keys = model.load_state_dict(
    clean_state_dict,
    strict=False
)

if missing_keys:
    print("\nWARNING: Missing model keys:")
    print(missing_keys[:20])

if unexpected_keys:
    print("\nWARNING: Unexpected checkpoint keys:")
    print(unexpected_keys[:20])

if missing_keys or unexpected_keys:
    raise RuntimeError(
        "Checkpoint does not match the base ESM-2 architecture. "
        "Inspect step4_finetune.py and correct the checkpoint loading."
    )

print("Fine-tuned ESM-2 weights loaded successfully.")


model.to(device)
model.eval()


# ============================================================
# 5. READ SWISS-PROT TSV
# ============================================================

print("\nReading database:", args.database)

records = []

with open(args.database, "r", encoding="utf-8", newline="") as f:

    reader = csv.DictReader(f, delimiter="\t")

    if reader.fieldnames is None:
        raise ValueError("The TSV file does not contain a header.")

    columns = reader.fieldnames

    print("Detected columns:")
    print(columns)


    # Try to identify the UniProt ID column.
    if args.id_col is not None:
        id_col = args.id_col

    else:
        id_candidates = [
            "uniprot_id",
            "UniProtID",
            "uniprot",
            "accession",
            "Entry",
            "entry",
            "protein_id",
            "id"
        ]

        id_col = next(
            (c for c in id_candidates if c in columns),
            None
        )


    # Try to identify the sequence column.
    if args.seq_col is not None:
        seq_col = args.seq_col

    else:
        seq_candidates = [
            "sequence",
            "Sequence",
            "seq",
            "protein_sequence",
            "peptide_sequence"
        ]

        seq_col = next(
            (c for c in seq_candidates if c in columns),
            None
        )


    if id_col is None or seq_col is None:
        raise ValueError(
            "\nCould not automatically identify the ID or sequence column.\n"
            f"Available columns: {columns}\n"
            "Run the script with --id_col and --seq_col."
        )

    print("ID column:", id_col)
    print("Sequence column:", seq_col)


    for row in reader:

        protein_id = row[id_col].strip()
        sequence = row[seq_col].strip().upper()

        if not protein_id or not sequence:
            continue

        # Basic sequence validation.
        # ESM-2 accepts standard amino-acid sequences.
        valid = all(
            aa in "ACDEFGHIKLMNPQRSTVWY"
            for aa in sequence
        )

        if not valid:
            continue

        records.append(
            {
                "uniprot_id": protein_id,
                "sequence": sequence
            }
        )


print("Valid sequences:", len(records))


# ============================================================
# 6. OUTPUT DIRECTORY
# ============================================================

output_dir = Path(args.output_dir)
output_dir.mkdir(parents=True, exist_ok=True)

embedding_path = output_dir / "embeddings_finetuned.npy"
ids_path = output_dir / "ids_finetuned.json"


# ============================================================
# 7. GENERATE EMBEDDINGS
# ============================================================

all_embeddings = []
all_ids = []

print("\nGenerating embeddings...")

with torch.no_grad():

    for start in tqdm(
        range(0, len(records), args.batch_size),
        desc="Embedding Swiss-Prot"
    ):

        batch_records = records[
            start:start + args.batch_size
        ]

        batch_ids = [
            record["uniprot_id"]
            for record in batch_records
        ]

        batch_sequences = [
            record["sequence"]
            for record in batch_records
        ]


        # Tokenize sequences.
        #
        # The exact tokenizer and truncation behavior must
        # match your fine-tuning pipeline.
        inputs = tokenizer(
            batch_sequences,
            return_tensors="pt",
            padding=True,
            truncation=True,
            max_length=args.max_length
        )

        inputs = {
            key: value.to(device)
            for key, value in inputs.items()
        }


        # Forward pass through the fine-tuned ESM-2.
        outputs = model(**inputs)

        hidden_states = outputs.last_hidden_state

        attention_mask = inputs["attention_mask"]


        # Mean pooling over valid tokens.
        #
        # This excludes padding tokens.
        #
        # If your fine-tuning used residue-only pooling
        # or a different pooling strategy, reproduce that
        # strategy here instead.
        mask = attention_mask.unsqueeze(-1).float()

        summed = torch.sum(
            hidden_states * mask,
            dim=1
        )

        counts = torch.clamp(
            mask.sum(dim=1),
            min=1e-9
        )

        batch_embeddings = summed / counts


        # Move embeddings from GPU to CPU.
        batch_embeddings = batch_embeddings.cpu().numpy()

        all_embeddings.append(batch_embeddings)
        all_ids.extend(batch_ids)


# ============================================================
# 8. SAVE RESULTS
# ============================================================

if not all_embeddings:
    raise RuntimeError("No embeddings were generated.")

embedding_matrix = np.concatenate(
    all_embeddings,
    axis=0
).astype(np.float32)


np.save(
    embedding_path,
    embedding_matrix
)

with open(ids_path, "w", encoding="utf-8") as f:
    json.dump(all_ids, f)


print("\nEmbedding generation complete.")

print("Embedding shape:", embedding_matrix.shape)
print("Embeddings saved to:", embedding_path)
print("IDs saved to:", ids_path)

print("\nMapping example:")

for i in range(min(5, len(all_ids))):
    print(
        i,
        all_ids[i],
        embedding_matrix[i].shape
    )