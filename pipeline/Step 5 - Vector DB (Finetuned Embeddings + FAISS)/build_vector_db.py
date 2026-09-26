import os
import json
import numpy as np
import faiss

EMBEDDINGS = "finetuned_embeddings/embeddings_finetuned.npy"
IDS = "finetuned_embeddings/ids_finetuned.json"
OUTPUT_DIR = "vector_db"

os.makedirs(OUTPUT_DIR, exist_ok=True)

print("Loading embeddings...")
embeddings = np.load(EMBEDDINGS)
print("Embedding shape:", embeddings.shape)

print("Loading UniProt IDs...")
with open(IDS, "r") as f:
    ids = json.load(f)

print("Number of IDs:", len(ids))

if embeddings.shape[0] != len(ids):
    raise ValueError(
        "Mismatch: number of embeddings does not equal number of UniProt IDs"
    )

embeddings = embeddings.astype("float32")

# Normalize so inner product is equivalent to cosine similarity.
faiss.normalize_L2(embeddings)

dimension = embeddings.shape[1]

print("Embedding dimension:", dimension)
print("Building FAISS index...")

index = faiss.IndexFlatIP(dimension)
index.add(embeddings)

print("Number of vectors in index:", index.ntotal)

index_path = os.path.join(OUTPUT_DIR, "swissprot_finetuned.faiss")
ids_path = os.path.join(OUTPUT_DIR, "ids.json")

print("Saving FAISS index...")
faiss.write_index(index, index_path)

print("Saving UniProt ID mapping...")
with open(ids_path, "w") as f:
    json.dump(ids, f)

print("\nVector database created successfully!")
print("FAISS index:", index_path)
print("ID mapping:", ids_path)
