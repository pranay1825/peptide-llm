# Peptide LLM: evidence-grounded peptide function annotation

Predicts what a peptide or protein does and shows the evidence for every claim. A fine-tuned ESM-2 encoder finds the most similar Swiss-Prot proteins; a Protein → GO knowledge graph ranks their Gene Ontology terms; UniProt records and PubMed abstracts supply the literature; an LLM writes an annotation that may only use that evidence.

This repo holds the whole workflow: the nine pipeline steps, the four layers later added to the step 7 knowledge graph (7a literature, 7b KEGG, 7c GO hierarchy, 7d KofamScan-predicted KEGG KOs), two evaluations, and **PeptideScope**, the web app that runs the query-time half of the pipeline. Large files (models, embeddings, index, datasets; 5.6 GB) are assets of the [v1.0 release](../../releases/tag/v1.0) and are fetched with `download_data.sh`.

```mermaid
flowchart LR
  subgraph HPC["HPC cluster (PBS, Tesla V100) · built once"]
    S1["1 · Swiss-Prot download<br/>575,503 proteins"] --> S2["2 · GO vocabulary + labels<br/>6,185 terms, 90/10 split"]
    S2 --> S3["3 · Pretrained ESM-2 embeddings<br/>(baseline)"]
    S2 --> S4["4 · Fine-tune ESM-2 on GO<br/>layers 10–12 + head"]
    S4 --> S5["5 · Re-embed + FAISS index<br/>572,819 × 480"]
  end
  subgraph COLAB["Google Colab · per query"]
    S6["6 · Literature<br/>UniProt + PubMed"]
    S7["7 · Global knowledge graph<br/>3.37M Protein→GO edges<br/>+ 7a–7d: papers, GO hierarchy, KEGG"] --> S8["8 · Rank GO terms<br/>of the neighbours"]
    S8 --> S9["9 · LLM synthesis<br/>six-part annotation"]
    S6 --> S9
  end
  S5 -- "top-k neighbours" --> S6
  S5 -- "top-k neighbours" --> S8
  S1 --> S7
  S5 -. "same steps, one web app" .-> APP["PeptideScope"]
```

## Results

Held-out Swiss-Prot proteins (the step 2 validation split), GO terms propagated to ancestors, CAFA-style protein-centric Fmax. Details: [`pipeline/Evaluation - GO Prediction Accuracy`](pipeline/Evaluation%20-%20GO%20Prediction%20Accuracy/results.md).

| Method | Fmax BP | Fmax MF | Fmax CC |
|---|---|---|---|
| **Fine-tuned ESM-2 k-NN (the app)** | **0.904** | **0.934** | **0.932** |
| Pretrained ESM-2 k-NN | 0.890 | 0.923 | 0.922 |
| Fine-tuned classifier head | 0.855 | 0.892 | 0.907 |
| DIAMOND (sequence similarity) | 0.843 | 0.891 | 0.856 |
| Naive (term frequency) | 0.379 | 0.310 | 0.546 |

On the 229 peptides with no detectable homolog, where DIAMOND finds nothing, fine-tuned k-NN still reaches Fmax 0.637 / 0.471 / 0.843. Fine-tuning's gain over the pretrained encoder is largest at 30–50% sequence identity (+0.055 / +0.061 / +0.030, significant by paired bootstrap). A retrieval comparison of the two embedding spaces is in [`pipeline/Evaluation - Pretrained vs Finetuned`](pipeline/Evaluation%20-%20Pretrained%20vs%20Finetuned/results.md).

## What's where

| Path | Contents |
|---|---|
| [`pipeline/`](pipeline/) | Steps 1–9, the graph layers 7a–7d and both evaluations, one folder per step, as they ran ([details](pipeline/README.md)) |
| [`peptidescope/`](peptidescope/) | The web app: FastAPI + streaming UI, sign-in, local or hosted LLM, Hugging Face deployment ([README](peptidescope/README.md)) |
| [`peptidescope-hierarchy/`](peptidescope-hierarchy/) | A copy of the web app with graph layers: GO terms scored over protein → GO → protein → GO, four layers weighted 1, 0.5, 0.25, 0.125, with the added terms' papers and a layered evidence graph; runs on port 8001 beside the main app ([README](peptidescope-hierarchy/README.md), section "Graph layers") |
| [`docs/`](docs/) | Pipeline documentation (PDF, Word) and the architecture figure |
| `release_manifest.tsv` | Every large file: release asset name, where it goes, size, SHA-256 |
| `download_data.sh` | Fetches release assets into place and verifies their checksums |
| `sync_from_workspace.sh`, `tools/make_release.py` | Maintenance: refresh the repo from the working folders on the author's PC; upload release assets |

The related [global-knowledge-graph](https://github.com/pranay1825/global-knowledge-graph) repo has the Neo4j version of the step 7 graph, its Docker tooling and visualisation.

## Getting started

```bash
git clone https://github.com/pranay1825/peptide-llm.git && cd peptide-llm
./download_data.sh app      # encoder, FAISS index, knowledge graph: ~1.3 GB
./download_data.sh          # or everything: ~5.6 GB
```

Then see [`peptidescope/README.md`](peptidescope/README.md) to run the app (point `ENCODER_CHECKPOINT`, `FAISS_INDEX`, `FAISS_IDS` in its `.env` at the downloaded files and set `KG_BACKEND=sqlite`), or run a step's script from its folder.

## Not included

- `Environment (HPC offline install)`: the cluster's offline wheels (1.9 GB, public PyPI/PyTorch downloads) and its Linux venv. `staged_wheels.txt` lists what was installed.
- Secrets and personal data: `.env`, Hugging Face `space.env`, account files, the app's saved runs and literature cache.
- KEGG data: the KO and pathway files, the KOfam profiles and the KofamScan predictions. KEGG's licence does not allow redistribution; `add_kegg.py` and the Step 7d job rebuild them, and the app runs without them (no KEGG tab).
- Byte-identical duplicate scripts.
