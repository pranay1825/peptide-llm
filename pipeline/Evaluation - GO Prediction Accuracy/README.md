# GO prediction accuracy (CAFA-style)

`evaluate_go_prediction.py` measures how accurately each method predicts GO terms for held-out Swiss-Prot proteins.
Full tables with bootstrap CIs: `results.md` (data in `results.json`). About 12 min for a cold run; cached stages live in `~/peptide_models/eval_cache` (WSL).

## Setup
- **Queries:** 6,024 validation proteins never used in fine-tuning (5,000 random + all 1,137 validation peptides of 50 aa or fewer). **Database:** 547,890 proteins present in both embedding matrices; the query is always excluded.
- **Methods:**
  - naive term frequency
  - **DIAMOND** best-hit transfer (`--ultra-sensitive`, e ≤ 1e-3; the BLAST-style baseline)
  - **k-NN** support vote over the top-10 neighbours (the app's rule), with pretrained and with fine-tuned ESM-2
  - the fine-tuned **classifier head** (epoch 10, step 4 pooling, 512 tokens). Its BCE on these queries is 0.00131 vs the step 4 validation loss of 0.00160, which confirms the wiring.
- **Scoring:** annotations and predictions propagated up the GO graph (is_a, part_of), roots removed; scored per aspect with **Fmax** (protein-centric, thresholds 0.01–1.00), micro-**AUPR** and **coverage**.
- **Homology bins:** the query's highest identity to any other database protein (DIAMOND, ≥ 50% query coverage). An identical sequence counts as 100%, because DIAMOND misses identical matches for very short peptides.

## Fmax, all queries (n = 6,024)

| Method | BP | MF | CC |
|---|---:|---:|---:|
| Naive | 0.379 | 0.310 | 0.546 |
| DIAMOND | 0.843 | 0.891 | 0.856 |
| k-NN, pretrained ESM-2 | 0.890 | 0.923 | 0.922 |
| **k-NN, fine-tuned ESM-2 (app)** | **0.904** | **0.934** | **0.932** |
| Fine-tuned classifier head | 0.855 | 0.892 | 0.907 |

## Fmax where it matters

| Subset | n | DIAMOND (coverage) | k-NN pretrained | k-NN fine-tuned | Naive |
|---|---:|---|---|---|---|
| Peptides ≤ 50 aa | 1,137 | 0.805 / 0.796 / 0.795 (≈ 76%) | 0.890 / 0.824 / 0.918 | **0.900 / 0.833 / 0.935** | 0.379 / 0.120 / 0.488 |
| Identity 30–50% | 332 | 0.745 / 0.823 / 0.788 | 0.716 / 0.807 / 0.795 | **0.771 / 0.868 / 0.826** | 0.316 / 0.325 / 0.547 |
| No detectable homolog | 327 | 0.150 / 0.172 / 0.131 (≈ 12%) | 0.530 / 0.439 / 0.780 | **0.563 / 0.510 / 0.793** | 0.241 / 0.194 / 0.507 |
| … of which peptides | 229 | 0.000 / 0.016 / 0.000 (≈ 0%) | 0.608 / 0.442 / 0.818 | **0.637 / 0.471 / 0.843** | 0.223 / 0.185 / 0.575 |

Values are BP / MF / CC.

## What the evidence supports
1. **The app's method is the most accurate one tested.** Fine-tuned k-NN beats every alternative overall. The paired 95% CIs exclude 0: +0.011 to +0.014 over pretrained k-NN, +0.04 to +0.08 over DIAMOND, and +0.03 to +0.05 over the classifier head.
2. **Fine-tuning helps most at moderate homology.** At 30–50% identity the gain over pretrained is +0.055 BP, +0.061 MF and +0.030 CC, all significant. Above 90% identity it is small (+0.005 to +0.008), because near-identical neighbours already share the answer.
3. **Embeddings work where sequence search fails.** For peptides, DIAMOND finds a hit for only about three quarters of them; with no detectable homolog it predicts almost nothing. Embedding k-NN still reaches Fmax 0.64 (BP) and 0.84 (CC), well above the naive baseline.
4. **Fine-tuned vs pretrained in the hardest bins is not yet conclusive.** The point estimates favour fine-tuning, but only MF in the no-homolog bin is significant (+0.071). The bins are small (229–327 queries; < 30% identity has only 29).
5. **k-NN beats the classifier head** almost everywhere. The head can only output the 6,185 training terms, while neighbours transfer complete annotations. They tie on CC in the no-homolog bin.

## Caveats
- The 90/10 split was random, so 57% of queries have a ≥ 90%-identity relative in the database. The overall numbers are optimistic for truly novel peptides; the homology bins are the honest view.
- Ground truth is every Swiss-Prot GO annotation, including electronic (IEA) ones that were themselves inferred from similarity. This favours all similarity-based methods. A stricter test would use experimental evidence codes only.
- CC is easy (naive 0.55): generic locations such as "extracellular region" dominate.
- The fine-tuned index (step 5) averages over all tokens, whereas the model was trained (step 4) with CLS/EOS excluded and 512 tokens. Re-embedding with the training pooling might improve k-NN further; this is untested and needs a GPU or several CPU hours.
