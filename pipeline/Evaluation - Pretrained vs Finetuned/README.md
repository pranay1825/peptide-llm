# Pretrained vs fine-tuned ESM-2 embeddings

`compare_embeddings.py` asks whether GO fine-tuning (step 4) makes nearest-neighbour retrieval more functional.
Full tables: `results.md` (and `results.json`). Run log: `run.log`. Runtime about 2 minutes on the laptop CPU.

## Setup
- Database: 547,890 Swiss-Prot proteins present in both matrices. `embeddings_pretrained.npy` holds only the first 550,400 length-sorted proteins (up to about 918 aa); step 5 skipped sequences with non-standard residues. Row/ID alignment was checked by re-embedding 6 proteins (cosine 1.0000).
- Queries: 6,047 validation proteins never seen in fine-tuning: 5,000 random + all 1,138 validation peptides of 50 aa or fewer (91 overlap).
- For each query: exact cosine top-10 in each space, excluding the query itself (and, in a second variant, identical sequences). Each space uses its own pooling, exactly as built.
- Scores use the full GO sets from `swissprot_full.tsv`. "Informative" GO excludes the 55 terms found on more than 1% of proteins (such as cytoplasm). 95% CIs are paired bootstrap.

## Main results (all 6,047 queries, query excluded)

| Metric | Random | Pretrained | Fine-tuned | Difference (95% CI) |
|---|---:|---:|---:|---:|
| GO Jaccard, mean of top-10 | 0.020 | 0.729 | 0.755 | +0.026 (+0.024 to +0.029) |
| Neighbours sharing an informative GO term | 0.006 | 0.832 | 0.868 | +0.036 (+0.032 to +0.041) |
| Top support-voted GO term correct (precision@1) | 0.151 | 0.913 | 0.931 | +0.018 (+0.013 to +0.024) |
| Top-5 support-voted GO terms correct (precision@5) | 0.093 | 0.794 | 0.813 | +0.020 (+0.016 to +0.024) |
| GO Jaccard, nearest neighbour only | 0.019 | 0.828 | 0.830 | +0.002 (not significant) |
| Mean cosine of top-10 | 0.000 | 0.990 | 0.945 | -0.045 |

Peptides of 50 aa or fewer (n = 1,138) show the same pattern at lower absolute levels: mean Jaccard 0.674 → 0.698, precision@1 0.866 → 0.889. Excluding identical sequences changes nothing material.

## Reading
- Fine-tuning improves the neighbourhood as a whole. The 10 neighbours share more GO terms with the query, and the support vote the app uses picks a correct top term more often (wrong top terms drop from 8.7% to 6.9% of queries, about a fifth fewer).
- The single nearest neighbour is equally good in both spaces: it is usually a close homolog, which pretrained ESM-2 already finds.
- The pretrained baseline is strong because the train/validation split was random, so most validation proteins have close homologs in the database. The gain from fine-tuning is expected to be larger for remote homologs and novel peptides; testing that needs a homology-reduced split (exclude neighbours above a sequence-identity threshold).
- Cosines are not comparable across spaces: pretrained scores are compressed near 0.99, fine-tuned ones are spread out, which makes thresholds more meaningful.
