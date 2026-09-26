import os
import json
import argparse
import numpy as np
import torch
import faiss
from transformers import AutoTokenizer, AutoModel

DEFAULT_MODEL_DIR = "esm2_t12_35M_UR50D"
DEFAULT_CHECKPOINT = "best_finetuned_encoder.pt"
DEFAULT_INDEX = "vector_db/swissprot_finetuned.faiss"
DEFAULT_IDS = "vector_db/ids.json"


def load_finetuned_model(model_dir, checkpoint, device):
    print("Loading tokenizer and ESM-2 model...")

    tokenizer = AutoTokenizer.from_pretrained(
        model_dir,
        local_files_only=True
    )

    model = AutoModel.from_pretrained(
        model_dir,
        local_files_only=True
    )

    checkpoint_data = torch.load(
        checkpoint,
        map_location="cpu"
    )

    if isinstance(checkpoint_data, dict):
        state_dict = None

        for key in [
            "model_state_dict",
            "state_dict",
            "encoder_state_dict",
            "model",
            "encoder"
        ]:
            if key in checkpoint_data and isinstance(
                checkpoint_data[key], dict
            ):
                state_dict = checkpoint_data[key]
                break

        if state_dict is None:
            state_dict = checkpoint_data
    else:
        state_dict = checkpoint_data

    # Remove DataParallel prefix if present.
    cleaned_state_dict = {}
    for key, value in state_dict.items():
        if key.startswith("module."):
            key = key[len("module."):]
        cleaned_state_dict[key] = value

    result = model.load_state_dict(
        cleaned_state_dict,
        strict=False
    )

    if result.missing_keys:
        print("Warning: missing keys:", result.missing_keys)

    if result.unexpected_keys:
        print("Warning: unexpected keys:", result.unexpected_keys)

    model.to(device)
    model.eval()

    return tokenizer, model


def mean_pool(last_hidden_state, attention_mask):
    mask = attention_mask.unsqueeze(-1).expand(
        last_hidden_state.size()
    ).float()

    masked_embeddings = last_hidden_state * mask

    summed = torch.sum(masked_embeddings, dim=1)
    counts = torch.clamp(mask.sum(dim=1), min=1e-9)

    return summed / counts


def get_embedding(sequence, tokenizer, model, device, max_length):
    sequence = sequence.strip().upper()

    if not sequence:
        raise ValueError("Empty peptide sequence.")

    inputs = tokenizer(
        sequence,
        return_tensors="pt",
        truncation=True,
        max_length=max_length,
        padding=True
    )

    inputs = {
        key: value.to(device)
        for key, value in inputs.items()
    }

    with torch.no_grad():
        outputs = model(**inputs)

        embedding = mean_pool(
            outputs.last_hidden_state,
            inputs["attention_mask"]
        )

    embedding = embedding.cpu().numpy().astype("float32")

    # Must match the normalization used when building the FAISS index.
    faiss.normalize_L2(embedding)

    return embedding


def main():
    parser = argparse.ArgumentParser(
        description="Search Swiss-Prot using fine-tuned ESM-2 embeddings."
    )

    parser.add_argument(
        "--sequence",
        required=True,
        help="Peptide/protein sequence to search."
    )

    parser.add_argument(
        "--top_k",
        type=int,
        default=10,
        help="Number of nearest UniProt entries to return."
    )

    parser.add_argument(
        "--model_dir",
        default=DEFAULT_MODEL_DIR
    )

    parser.add_argument(
        "--checkpoint",
        default=DEFAULT_CHECKPOINT
    )

    parser.add_argument(
        "--index",
        default=DEFAULT_INDEX
    )

    parser.add_argument(
        "--ids",
        default=DEFAULT_IDS
    )

    parser.add_argument(
        "--max_length",
        type=int,
        default=1024
    )

    parser.add_argument(
        "--device",
        default=None,
        help="cuda or cpu. Defaults to CUDA when available."
    )

    args = parser.parse_args()

    if args.device is None:
        device = torch.device(
            "cuda" if torch.cuda.is_available() else "cpu"
        )
    else:
        device = torch.device(args.device)

    print("Device:", device)

    if not os.path.exists(args.index):
        raise FileNotFoundError(
            "FAISS index not found: " + args.index
        )

    if not os.path.exists(args.ids):
        raise FileNotFoundError(
            "UniProt ID mapping not found: " + args.ids
        )

    print("Loading FAISS index...")
    index = faiss.read_index(args.index)

    print("Loading UniProt IDs...")
    with open(args.ids, "r") as f:
        ids = json.load(f)

    if index.ntotal != len(ids):
        raise ValueError(
            "FAISS index and UniProt ID mapping have different sizes."
        )

    print("Vectors in database:", index.ntotal)
    print("Embedding dimension:", index.d)

    tokenizer, model = load_finetuned_model(
        args.model_dir,
        args.checkpoint,
        device
    )

    print("\nGenerating query embedding...")
    query_embedding = get_embedding(
        args.sequence,
        tokenizer,
        model,
        device,
        args.max_length
    )

    if query_embedding.shape[1] != index.d:
        raise ValueError(
            "Query embedding dimension does not match FAISS index."
        )

    print("Searching FAISS...")
    scores, indices = index.search(
        query_embedding,
        args.top_k
    )

    print("\nQuery sequence:")
    print(args.sequence)

    print("\nTop matches:")
    print("-" * 55)
    print(f"{'Rank':<8}{'UniProt ID':<20}{'Cosine Similarity':>20}")
    print("-" * 55)

    for rank, (idx, score) in enumerate(
        zip(indices[0], scores[0]),
        start=1
    ):
        if idx < 0:
            continue

        print(
            f"{rank:<8}{ids[idx]:<20}{score:>20.6f}"
        )

    print("-" * 55)


if __name__ == "__main__":
    main()
