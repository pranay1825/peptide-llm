# Pipeline: steps 1–9, the step 7 graph layers (7a–7d) and evaluations

The `peptide_llm` working directory from the HPC cluster, where steps 1–5 ran (PBS, Tesla V100 nodes), arranged by step. Steps 6–9 ran on Google Colab. Files over 10 MB (marked † below) are GitHub release assets: run `../download_data.sh` to put them in place.

## What's where

| Folder | Key files | Notes |
|---|---|---|
| **Step 1 - Data Download** | `step1_bulk_download_fixed.py`, `swissprot_full.tsv` (242 MB) † | 575,503 reviewed UniProt entries: accession, sequence, GO IDs |
| **Step 2 - GO Vocabulary and Labels** | `step2_go_vocab.py`, `step2b_build_labels_sparse.py`, `go_vocab.json`, `train_data.json` †, `val_data.json` † | 6,185 GO terms on ≥ 50 proteins; sparse labels; 90/10 split |
| **Step 3 - Pretrained Embeddings** | `step3_batch_embed_gpu.py`, `embeddings_pretrained.npy` (1.0 GB) †, `ids_pretrained.json`, `embed_checkpoint.json` | Baseline ESM-2 embeddings; pooling excludes CLS/EOS |
| **Step 4 - Finetuning** | `step4_finetune.py`, **`best_finetuned_encoder.pt`** †, `checkpoints/` (epochs 1–10) †, `training_log.json`, `finetune_resume_state.json` | Best = epoch 10 (val loss 0.001597; it fell every epoch, no early stop). The run used `MAX_SEQ_LEN = 512` and the local base model |
| **Step 5 - Vector DB (Finetuned Embeddings + FAISS)** | `step5_embed_finetuned.py`, `build_vector_db.py`, `search_vector_db.py`, `finetuned_embeddings/` †, **`vector_db/swissprot_finetuned.faiss`** † + `vector_db/ids.json` | 572,819 vectors × 480 (sequences with non-standard residues were skipped). Pooling = mean over **all** attended tokens, CLS/EOS included |
| Step 6 - Literature Retrieval | `step6_literature_retrieval.py` | Ran on Colab |
| Step 7 - Knowledge Graph Build | `step7_build_global_knowledge_graph.py`, `earlier versions/` | Ran on Colab; per-query graph and 10 Sep prototype kept as earlier versions |
| Step 7a - Literature in the Knowledge Graph | `add_literature.py` | Paper → GO term links from UniProt's GO evidence: 159,903 papers, 606,364 links, backing 527,566 protein–GO pairs. Input: `swissprot_go_evidence.json.gz` from the UniProt REST API (command in the script) |
| Step 7b - KEGG in the Knowledge Graph | `add_kegg.py`, `swissprot_kegg.tsv.gz` | Protein → KEGG gene (UniProt cross-references, in git) → KO → reference pathway, from the KEGG REST API: 24,195 KOs, 503 pathways. KEGG's own files are not in the repo (no redistribution); the script downloads them |
| Step 7c - GO Hierarchy in the Knowledge Graph | `add_go_hierarchy.py`, `go-basic.obo` † | is_a (46,313) and part_of (5,027) links, 2,620 ancestor-only terms, propagated counts and term definitions, from go-basic.obo (release 2026-07-26) |
| Step 7d - KEGG KO Prediction (KofamScan) | `README.txt`, `kofam_array.pbs`, `kofam_assign.py`, `add_kofam_predictions.py`, `kofam_summary.txt` | HMMER against KEGG's KOfam profiles for the 151,203 proteins with no KEGG KO (HPC job). 63,213 got a KO (67,201 links; 5,337 flagged low confidence, F-measure < 0.7); 96.9% agreed with KEGG on 10,000 proteins with known KOs. Profiles and predictions are KEGG data and stay out of the repo |
| Step 8 - Knowledge Graph Query | `step8_query_global_knowledge_graph.py`, `earlier versions/` | Ran on Colab |
| Step 9 - LLM Synthesis | `step9_llm_function_annotation.py` | Ran on Colab |
| Base model | `esm2_t12_35M_UR50D/` (weights †) | Local copy of `facebook/esm2_t12_35M_UR50D` used by steps 4–5 |
| Environment (HPC offline install) | `staged_wheels.txt` | The wheels staged for the cluster's offline install (Python 3.11, CUDA 11.8); the 1.9 GB of wheels and the venv are not in the repo |
| Evaluation - Pretrained vs Finetuned | `compare_embeddings.py`, `results.md`, `README.md` | Retrieval on 6,047 held-out proteins: fine-tuned neighbours share more GO terms (mean Jaccard 0.729 → 0.755; top voted term correct 91.3% → 93.1%) |
| Evaluation - GO Prediction Accuracy | `evaluate_go_prediction.py`, `results.md`, `README.md` | CAFA-style Fmax on 6,024 held-out proteins: fine-tuned k-NN (the app) is best (0.904 / 0.934 / 0.932 BP/MF/CC) vs DIAMOND 0.843 / 0.891 / 0.856; strongest where sequence search fails |

The PeptideScope app needs `Step 4 - Finetuning/best_finetuned_encoder.pt` and `Step 5 - Vector DB (Finetuned Embeddings + FAISS)/vector_db/`. `go-basic.obo` (†, in Step 7c) is the GO ontology used by Step 7c and by the GO accuracy evaluation.

## Pooling differs between steps 3 and 5

Step 3 masks out the CLS and EOS tokens before averaging; step 5 (the fine-tuned index) and `search_vector_db.py` average over every attended token. Any query against `swissprot_finetuned.faiss` must use step 5's pooling, otherwise cosine scores drift.

## Re-running a script

The scripts were written for one flat folder (`~/peptide_llm` on the cluster) and use relative paths such as `esm2_t12_35M_UR50D/` and `train_data.json`. To re-run one, either copy its inputs next to it or pass the paths as arguments where the script accepts them.
