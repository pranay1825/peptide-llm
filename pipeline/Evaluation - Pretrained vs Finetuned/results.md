# Pretrained vs fine-tuned ESM-2: functional retrieval on held-out proteins

Database: 547,890 Swiss-Prot proteins present in both embedding matrices. Queries: 6,047 validation proteins (never seen in fine-tuning). k = 10.

## Neighbours exclude the query itself

### all queries (n = 6,047)

| Metric | Random | Pretrained | Fine-tuned | Difference (95% CI) | FT better / worse |
|---|---:|---:|---:|---:|---:|
| GO Jaccard, mean of top-10 | 0.020 | 0.729 | 0.755 | +0.026 (+0.024 to +0.029) | 2,126 / 1,241 |
| GO Jaccard, nearest neighbour | 0.019 | 0.828 | 0.830 | +0.002 (-0.003 to +0.007) | 518 / 508 |
| Informative-GO Jaccard, mean of top-10 | 0.002 | 0.703 | 0.730 | +0.027 (+0.023 to +0.030) | 1,673 / 1,010 |
| Neighbours sharing an informative GO term | 0.006 | 0.832 | 0.868 | +0.036 (+0.032 to +0.041) | 909 / 396 |
| Predicted GO (support vote) precision@1 | 0.151 | 0.913 | 0.931 | +0.018 (+0.013 to +0.024) | 215 / 105 |
| Predicted GO precision@5 | 0.093 | 0.794 | 0.813 | +0.020 (+0.016 to +0.024) | 802 / 476 |
| Query GO terms found among neighbours | 0.228 | 0.936 | 0.938 | +0.002 (-0.002 to +0.005) | 244 / 239 |
| Mean cosine of top-10 | 0.000 | 0.990 | 0.945 | -0.045 (-0.047 to -0.043) | 462 / 5,570 |

### peptides <= 50 aa (n = 1,138)

| Metric | Random | Pretrained | Fine-tuned | Difference (95% CI) | FT better / worse |
|---|---:|---:|---:|---:|---:|
| GO Jaccard, mean of top-10 | 0.018 | 0.674 | 0.698 | +0.024 (+0.017 to +0.031) | 398 / 258 |
| GO Jaccard, nearest neighbour | 0.019 | 0.772 | 0.772 | -0.000 (-0.013 to +0.012) | 96 / 97 |
| Informative-GO Jaccard, mean of top-10 | 0.002 | 0.595 | 0.611 | +0.017 (+0.008 to +0.026) | 250 / 196 |
| Neighbours sharing an informative GO term | 0.006 | 0.675 | 0.695 | +0.020 (+0.010 to +0.031) | 163 / 116 |
| Predicted GO (support vote) precision@1 | 0.058 | 0.866 | 0.889 | +0.024 (+0.011 to +0.036) | 42 / 15 |
| Predicted GO precision@5 | 0.053 | 0.674 | 0.695 | +0.021 (+0.011 to +0.031) | 182 / 113 |
| Query GO terms found among neighbours | 0.219 | 0.889 | 0.889 | +0.001 (-0.010 to +0.011) | 58 / 53 |
| Mean cosine of top-10 | 0.000 | 0.989 | 0.945 | -0.044 (-0.047 to -0.041) | 93 / 1,037 |

### proteins > 50 aa (n = 4,909)

| Metric | Random | Pretrained | Fine-tuned | Difference (95% CI) | FT better / worse |
|---|---:|---:|---:|---:|---:|
| GO Jaccard, mean of top-10 | 0.021 | 0.742 | 0.768 | +0.027 (+0.024 to +0.030) | 1,728 / 983 |
| GO Jaccard, nearest neighbour | 0.019 | 0.841 | 0.843 | +0.002 (-0.003 to +0.007) | 422 / 411 |
| Informative-GO Jaccard, mean of top-10 | 0.001 | 0.723 | 0.752 | +0.029 (+0.025 to +0.032) | 1,423 / 814 |
| Neighbours sharing an informative GO term | 0.006 | 0.860 | 0.900 | +0.039 (+0.034 to +0.044) | 746 / 280 |
| Predicted GO (support vote) precision@1 | 0.172 | 0.924 | 0.941 | +0.017 (+0.010 to +0.023) | 173 / 90 |
| Predicted GO precision@5 | 0.102 | 0.821 | 0.841 | +0.019 (+0.015 to +0.024) | 620 / 363 |
| Query GO terms found among neighbours | 0.230 | 0.947 | 0.949 | +0.002 (-0.001 to +0.006) | 186 / 186 |
| Mean cosine of top-10 | 0.000 | 0.991 | 0.946 | -0.045 (-0.047 to -0.043) | 369 / 4,533 |

## Neighbours also exclude identical sequences

### all queries (n = 6,047)

| Metric | Random | Pretrained | Fine-tuned | Difference (95% CI) | FT better / worse |
|---|---:|---:|---:|---:|---:|
| GO Jaccard, mean of top-10 | 0.020 | 0.722 | 0.751 | +0.029 (+0.026 to +0.032) | 2,198 / 1,264 |
| GO Jaccard, nearest neighbour | 0.019 | 0.823 | 0.826 | +0.003 (-0.002 to +0.008) | 542 / 519 |
| Informative-GO Jaccard, mean of top-10 | 0.002 | 0.696 | 0.726 | +0.029 (+0.026 to +0.033) | 1,736 / 1,034 |
| Neighbours sharing an informative GO term | 0.006 | 0.827 | 0.865 | +0.039 (+0.034 to +0.044) | 956 / 400 |
| Predicted GO (support vote) precision@1 | 0.151 | 0.910 | 0.930 | +0.020 (+0.014 to +0.025) | 225 / 106 |
| Predicted GO precision@5 | 0.093 | 0.786 | 0.810 | +0.023 (+0.019 to +0.028) | 862 / 479 |
| Query GO terms found among neighbours | 0.228 | 0.932 | 0.935 | +0.003 (-0.000 to +0.007) | 267 / 240 |
| Mean cosine of top-10 | 0.000 | 0.990 | 0.943 | -0.047 (-0.049 to -0.045) | 298 / 5,749 |

### peptides <= 50 aa (n = 1,138)

| Metric | Random | Pretrained | Fine-tuned | Difference (95% CI) | FT better / worse |
|---|---:|---:|---:|---:|---:|
| GO Jaccard, mean of top-10 | 0.018 | 0.659 | 0.689 | +0.030 (+0.023 to +0.037) | 424 / 267 |
| GO Jaccard, nearest neighbour | 0.019 | 0.760 | 0.761 | +0.001 (-0.012 to +0.014) | 110 / 102 |
| Informative-GO Jaccard, mean of top-10 | 0.002 | 0.575 | 0.598 | +0.023 (+0.013 to +0.033) | 271 / 205 |
| Neighbours sharing an informative GO term | 0.006 | 0.663 | 0.689 | +0.026 (+0.015 to +0.038) | 182 / 120 |
| Predicted GO (support vote) precision@1 | 0.058 | 0.861 | 0.887 | +0.025 (+0.012 to +0.039) | 45 / 16 |
| Predicted GO precision@5 | 0.053 | 0.651 | 0.679 | +0.028 (+0.018 to +0.038) | 202 / 115 |
| Query GO terms found among neighbours | 0.219 | 0.882 | 0.884 | +0.002 (-0.009 to +0.012) | 59 / 52 |
| Mean cosine of top-10 | 0.000 | 0.988 | 0.940 | -0.048 (-0.051 to -0.045) | 4 / 1,134 |

### proteins > 50 aa (n = 4,909)

| Metric | Random | Pretrained | Fine-tuned | Difference (95% CI) | FT better / worse |
|---|---:|---:|---:|---:|---:|
| GO Jaccard, mean of top-10 | 0.021 | 0.737 | 0.766 | +0.029 (+0.025 to +0.032) | 1,774 / 997 |
| GO Jaccard, nearest neighbour | 0.019 | 0.838 | 0.841 | +0.003 (-0.002 to +0.008) | 432 / 417 |
| Informative-GO Jaccard, mean of top-10 | 0.001 | 0.719 | 0.749 | +0.030 (+0.026 to +0.034) | 1,465 / 829 |
| Neighbours sharing an informative GO term | 0.006 | 0.857 | 0.898 | +0.041 (+0.036 to +0.046) | 774 / 280 |
| Predicted GO (support vote) precision@1 | 0.172 | 0.921 | 0.940 | +0.018 (+0.012 to +0.025) | 180 / 90 |
| Predicted GO precision@5 | 0.102 | 0.818 | 0.840 | +0.022 (+0.018 to +0.027) | 660 / 364 |
| Query GO terms found among neighbours | 0.230 | 0.944 | 0.947 | +0.004 (+0.000 to +0.007) | 208 / 188 |
| Mean cosine of top-10 | 0.000 | 0.990 | 0.943 | -0.047 (-0.049 to -0.045) | 294 / 4,615 |
