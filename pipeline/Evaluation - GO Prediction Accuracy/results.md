# GO prediction accuracy on held-out Swiss-Prot proteins

Queries: 6,024 validation proteins never used in fine-tuning. Database: 547,890 proteins (query excluded). Annotations and predictions propagated up the GO graph; roots excluded. Fmax = best protein-centric F1 over thresholds; AUPR = micro-averaged area under precision-recall; Cov = share of queries with any prediction.

## all queries (n = 6,024)

| Method | Fmax BP | Fmax MF | Fmax CC | AUPR BP | AUPR MF | AUPR CC | Cov BP | Cov MF | Cov CC |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Naive (term frequency) | 0.379 | 0.310 | 0.546 | 0.250 | 0.259 | 0.463 | 1.000 | 1.000 | 1.000 |
| DIAMOND best-hit transfer | 0.843 | 0.891 | 0.856 | 0.721 | 0.898 | 0.826 | 0.948 | 0.966 | 0.936 |
| k-NN, pretrained ESM-2 | 0.890 | 0.923 | 0.922 | 0.882 | 0.967 | 0.935 | 0.998 | 0.998 | 0.998 |
| k-NN, fine-tuned ESM-2 (app) | 0.904 | 0.934 | 0.932 | 0.892 | 0.971 | 0.940 | 0.997 | 0.998 | 0.998 |
| Fine-tuned classifier head | 0.855 | 0.892 | 0.907 | 0.798 | 0.937 | 0.906 | 0.998 | 1.000 | 1.000 |

## peptides <= 50 aa (n = 1,137)

| Method | Fmax BP | Fmax MF | Fmax CC | AUPR BP | AUPR MF | AUPR CC | Cov BP | Cov MF | Cov CC |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Naive (term frequency) | 0.379 | 0.120 | 0.488 | 0.247 | 0.054 | 0.412 | 1.000 | 1.000 | 1.000 |
| DIAMOND best-hit transfer | 0.805 | 0.796 | 0.795 | 0.489 | 0.604 | 0.851 | 0.761 | 0.778 | 0.741 |
| k-NN, pretrained ESM-2 | 0.890 | 0.824 | 0.918 | 0.858 | 0.755 | 0.951 | 0.997 | 0.991 | 0.996 |
| k-NN, fine-tuned ESM-2 (app) | 0.900 | 0.833 | 0.935 | 0.859 | 0.772 | 0.953 | 0.994 | 0.992 | 0.997 |
| Fine-tuned classifier head | 0.859 | 0.782 | 0.925 | 0.799 | 0.716 | 0.948 | 0.999 | 1.000 | 1.000 |

## proteins > 50 aa (n = 4,887)

| Method | Fmax BP | Fmax MF | Fmax CC | AUPR BP | AUPR MF | AUPR CC | Cov BP | Cov MF | Cov CC |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Naive (term frequency) | 0.376 | 0.337 | 0.574 | 0.255 | 0.285 | 0.479 | 1.000 | 1.000 | 1.000 |
| DIAMOND best-hit transfer | 0.850 | 0.904 | 0.871 | 0.742 | 0.916 | 0.814 | 0.988 | 0.993 | 0.985 |
| k-NN, pretrained ESM-2 | 0.890 | 0.937 | 0.922 | 0.884 | 0.977 | 0.930 | 0.998 | 0.999 | 0.998 |
| k-NN, fine-tuned ESM-2 (app) | 0.904 | 0.949 | 0.932 | 0.896 | 0.980 | 0.935 | 0.998 | 0.999 | 0.998 |
| Fine-tuned classifier head | 0.854 | 0.908 | 0.904 | 0.798 | 0.947 | 0.893 | 0.998 | 1.000 | 1.000 |

## identity no detectable homolog (n = 327)

| Method | Fmax BP | Fmax MF | Fmax CC | AUPR BP | AUPR MF | AUPR CC | Cov BP | Cov MF | Cov CC |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Naive (term frequency) | 0.241 | 0.194 | 0.507 | 0.116 | 0.116 | 0.398 | 1.000 | 1.000 | 1.000 |
| DIAMOND best-hit transfer | 0.150 | 0.172 | 0.131 | 0.061 | 0.100 | 0.070 | 0.115 | 0.120 | 0.084 |
| k-NN, pretrained ESM-2 | 0.530 | 0.439 | 0.780 | 0.384 | 0.295 | 0.550 | 0.990 | 0.976 | 0.996 |
| k-NN, fine-tuned ESM-2 (app) | 0.563 | 0.510 | 0.793 | 0.409 | 0.333 | 0.602 | 0.969 | 0.970 | 0.989 |
| Fine-tuned classifier head | 0.498 | 0.461 | 0.805 | 0.386 | 0.318 | 0.633 | 0.984 | 1.000 | 1.000 |

## peptides, identity no detectable homolog (n = 229)

| Method | Fmax BP | Fmax MF | Fmax CC | AUPR BP | AUPR MF | AUPR CC | Cov BP | Cov MF | Cov CC |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Naive (term frequency) | 0.223 | 0.185 | 0.575 | 0.102 | 0.089 | 0.394 | 1.000 | 1.000 | 1.000 |
| DIAMOND best-hit transfer | 0.000 | 0.016 | 0.000 | 0.000 | 0.002 | 0.000 | 0.000 | 0.008 | 0.000 |
| k-NN, pretrained ESM-2 | 0.608 | 0.442 | 0.818 | 0.483 | 0.236 | 0.564 | 0.992 | 0.967 | 0.995 |
| k-NN, fine-tuned ESM-2 (app) | 0.637 | 0.471 | 0.843 | 0.519 | 0.220 | 0.631 | 0.985 | 0.975 | 0.989 |
| Fine-tuned classifier head | 0.557 | 0.439 | 0.843 | 0.473 | 0.238 | 0.644 | 0.992 | 1.000 | 1.000 |

## identity < 30% (n = 29)

| Method | Fmax BP | Fmax MF | Fmax CC | AUPR BP | AUPR MF | AUPR CC | Cov BP | Cov MF | Cov CC |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Naive (term frequency) | 0.250 | 0.260 | 0.537 | 0.191 | 0.171 | 0.401 | 1.000 | 1.000 | 1.000 |
| DIAMOND best-hit transfer | 0.576 | 0.794 | 0.720 | 0.308 | 0.539 | 0.550 | 0.926 | 0.952 | 1.000 |
| k-NN, pretrained ESM-2 | 0.488 | 0.687 | 0.731 | 0.295 | 0.554 | 0.666 | 1.000 | 1.000 | 1.000 |
| k-NN, fine-tuned ESM-2 (app) | 0.559 | 0.692 | 0.849 | 0.404 | 0.666 | 0.734 | 1.000 | 1.000 | 1.000 |
| Fine-tuned classifier head | 0.518 | 0.597 | 0.802 | 0.430 | 0.763 | 0.726 | 1.000 | 1.000 | 1.000 |

## identity 30-50% (n = 332)

| Method | Fmax BP | Fmax MF | Fmax CC | AUPR BP | AUPR MF | AUPR CC | Cov BP | Cov MF | Cov CC |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Naive (term frequency) | 0.316 | 0.325 | 0.547 | 0.213 | 0.270 | 0.449 | 1.000 | 1.000 | 1.000 |
| DIAMOND best-hit transfer | 0.745 | 0.823 | 0.788 | 0.477 | 0.758 | 0.638 | 1.000 | 1.000 | 0.996 |
| k-NN, pretrained ESM-2 | 0.716 | 0.807 | 0.795 | 0.647 | 0.862 | 0.731 | 0.996 | 0.996 | 0.989 |
| k-NN, fine-tuned ESM-2 (app) | 0.771 | 0.868 | 0.826 | 0.727 | 0.914 | 0.797 | 0.993 | 0.996 | 0.992 |
| Fine-tuned classifier head | 0.691 | 0.789 | 0.790 | 0.617 | 0.842 | 0.720 | 0.993 | 1.000 | 1.000 |

## peptides, identity 30-50% (n = 6)

| Method | Fmax BP | Fmax MF | Fmax CC | AUPR BP | AUPR MF | AUPR CC | Cov BP | Cov MF | Cov CC |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Naive (term frequency) | 0.105 | 0.500 | 0.373 | 0.055 | 0.373 | 0.290 | 1.000 | 1.000 | 1.000 |
| DIAMOND best-hit transfer | 0.849 | 0.235 | 0.842 | 0.990 | 0.108 | 0.546 | 1.000 | 1.000 | 0.833 |
| k-NN, pretrained ESM-2 | 0.875 | 0.235 | 0.541 | 0.896 | 0.333 | 0.279 | 1.000 | 1.000 | 1.000 |
| k-NN, fine-tuned ESM-2 (app) | 0.842 | 0.000 | 0.702 | 0.927 | 0.000 | 0.573 | 1.000 | 1.000 | 1.000 |
| Fine-tuned classifier head | 0.957 | 0.074 | 0.669 | 0.953 | 0.017 | 0.549 | 1.000 | 1.000 | 1.000 |

## identity 50-90% (n = 1,884)

| Method | Fmax BP | Fmax MF | Fmax CC | AUPR BP | AUPR MF | AUPR CC | Cov BP | Cov MF | Cov CC |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Naive (term frequency) | 0.383 | 0.327 | 0.568 | 0.264 | 0.273 | 0.487 | 1.000 | 1.000 | 1.000 |
| DIAMOND best-hit transfer | 0.881 | 0.929 | 0.899 | 0.709 | 0.900 | 0.804 | 0.998 | 0.999 | 0.998 |
| k-NN, pretrained ESM-2 | 0.875 | 0.918 | 0.903 | 0.873 | 0.968 | 0.912 | 0.999 | 0.999 | 0.997 |
| k-NN, fine-tuned ESM-2 (app) | 0.894 | 0.930 | 0.914 | 0.892 | 0.973 | 0.918 | 0.999 | 0.999 | 0.997 |
| Fine-tuned classifier head | 0.839 | 0.884 | 0.885 | 0.800 | 0.935 | 0.871 | 0.999 | 1.000 | 1.000 |

## peptides, identity 50-90% (n = 215)

| Method | Fmax BP | Fmax MF | Fmax CC | AUPR BP | AUPR MF | AUPR CC | Cov BP | Cov MF | Cov CC |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Naive (term frequency) | 0.433 | 0.114 | 0.499 | 0.275 | 0.041 | 0.438 | 1.000 | 1.000 | 1.000 |
| DIAMOND best-hit transfer | 0.915 | 0.876 | 0.915 | 0.699 | 0.781 | 0.899 | 1.000 | 1.000 | 1.000 |
| k-NN, pretrained ESM-2 | 0.875 | 0.826 | 0.883 | 0.845 | 0.823 | 0.908 | 0.993 | 1.000 | 0.995 |
| k-NN, fine-tuned ESM-2 (app) | 0.887 | 0.854 | 0.898 | 0.853 | 0.881 | 0.918 | 0.993 | 1.000 | 1.000 |
| Fine-tuned classifier head | 0.840 | 0.793 | 0.897 | 0.762 | 0.761 | 0.888 | 1.000 | 1.000 | 1.000 |

## identity >= 90% (n = 3,452)

| Method | Fmax BP | Fmax MF | Fmax CC | AUPR BP | AUPR MF | AUPR CC | Cov BP | Cov MF | Cov CC |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Naive (term frequency) | 0.399 | 0.311 | 0.547 | 0.256 | 0.258 | 0.461 | 1.000 | 1.000 | 1.000 |
| DIAMOND best-hit transfer | 0.934 | 0.963 | 0.950 | 0.820 | 0.940 | 0.901 | 0.972 | 0.992 | 0.973 |
| k-NN, pretrained ESM-2 | 0.939 | 0.960 | 0.956 | 0.934 | 0.987 | 0.972 | 0.998 | 0.999 | 0.999 |
| k-NN, fine-tuned ESM-2 (app) | 0.945 | 0.966 | 0.964 | 0.934 | 0.989 | 0.972 | 0.998 | 0.999 | 0.999 |
| Fine-tuned classifier head | 0.902 | 0.931 | 0.941 | 0.833 | 0.958 | 0.945 | 0.999 | 0.999 | 1.000 |

## peptides, identity >= 90% (n = 687)

| Method | Fmax BP | Fmax MF | Fmax CC | AUPR BP | AUPR MF | AUPR CC | Cov BP | Cov MF | Cov CC |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Naive (term frequency) | 0.418 | 0.125 | 0.517 | 0.298 | 0.051 | 0.436 | 1.000 | 1.000 | 1.000 |
| DIAMOND best-hit transfer | 0.887 | 0.929 | 0.908 | 0.623 | 0.776 | 0.928 | 0.867 | 0.939 | 0.875 |
| k-NN, pretrained ESM-2 | 0.953 | 0.925 | 0.961 | 0.958 | 0.882 | 0.983 | 0.998 | 0.995 | 0.997 |
| k-NN, fine-tuned ESM-2 (app) | 0.957 | 0.934 | 0.973 | 0.954 | 0.902 | 0.983 | 0.997 | 0.995 | 0.998 |
| Fine-tuned classifier head | 0.929 | 0.885 | 0.960 | 0.893 | 0.855 | 0.983 | 1.000 | 1.000 | 1.000 |

## Paired bootstrap: Fmax difference with 95% CI (1,000 resamples of queries)

An interval that excludes 0 means the difference is unlikely to be chance. Bins with fewer than 20 queries are skipped.

| Subset | Comparison | BP | MF | CC |
|---|---|---:|---:|---:|
| all queries (n=6,024) | fine-tuned k-NN vs pretrained k-NN | +0.014 (+0.010 to +0.018) | +0.012 (+0.008 to +0.015) | +0.011 (+0.008 to +0.014) |
| all queries (n=6,024) | fine-tuned k-NN vs DIAMOND | +0.061 (+0.054 to +0.067) | +0.043 (+0.038 to +0.049) | +0.076 (+0.070 to +0.082) |
| all queries (n=6,024) | fine-tuned k-NN vs classifier head | +0.049 (+0.044 to +0.054) | +0.042 (+0.038 to +0.047) | +0.025 (+0.022 to +0.029) |
| peptides <= 50 aa (n=1,137) | fine-tuned k-NN vs pretrained k-NN | +0.010 (+0.001 to +0.018) | +0.009 (-0.004 to +0.025) | +0.016 (+0.008 to +0.025) |
| peptides <= 50 aa (n=1,137) | fine-tuned k-NN vs DIAMOND | +0.095 (+0.077 to +0.115) | +0.037 (+0.018 to +0.059) | +0.140 (+0.122 to +0.158) |
| peptides <= 50 aa (n=1,137) | fine-tuned k-NN vs classifier head | +0.041 (+0.030 to +0.051) | +0.051 (+0.035 to +0.068) | +0.010 (+0.003 to +0.017) |
| proteins > 50 aa (n=4,887) | fine-tuned k-NN vs pretrained k-NN | +0.015 (+0.011 to +0.019) | +0.012 (+0.009 to +0.015) | +0.010 (+0.006 to +0.013) |
| proteins > 50 aa (n=4,887) | fine-tuned k-NN vs DIAMOND | +0.055 (+0.048 to +0.060) | +0.044 (+0.039 to +0.050) | +0.062 (+0.055 to +0.067) |
| proteins > 50 aa (n=4,887) | fine-tuned k-NN vs classifier head | +0.051 (+0.046 to +0.056) | +0.041 (+0.037 to +0.045) | +0.029 (+0.025 to +0.032) |
| identity no detectable homolog (n=327) | fine-tuned k-NN vs pretrained k-NN | +0.033 (-0.012 to +0.069) | +0.071 (+0.017 to +0.113) | +0.013 (-0.012 to +0.042) |
| identity no detectable homolog (n=327) | fine-tuned k-NN vs DIAMOND | +0.413 (+0.341 to +0.487) | +0.338 (+0.259 to +0.419) | +0.662 (+0.606 to +0.724) |
| identity no detectable homolog (n=327) | fine-tuned k-NN vs classifier head | +0.065 (+0.026 to +0.103) | +0.050 (-0.004 to +0.089) | -0.012 (-0.034 to +0.007) |
| peptides, identity no detectable homolog (n=229) | fine-tuned k-NN vs pretrained k-NN | +0.030 (-0.022 to +0.082) | +0.030 (-0.033 to +0.083) | +0.025 (-0.005 to +0.056) |
| peptides, identity no detectable homolog (n=229) | fine-tuned k-NN vs DIAMOND | +0.637 (+0.578 to +0.708) | +0.455 (+0.369 to +0.534) | +0.843 (+0.808 to +0.882) |
| peptides, identity no detectable homolog (n=229) | fine-tuned k-NN vs classifier head | +0.080 (+0.031 to +0.126) | +0.032 (-0.034 to +0.074) | -0.000 (-0.030 to +0.022) |
| identity < 30% (n=29) | fine-tuned k-NN vs pretrained k-NN | +0.071 (-0.013 to +0.154) | +0.005 (-0.098 to +0.111) | +0.117 (+0.047 to +0.202) |
| identity < 30% (n=29) | fine-tuned k-NN vs DIAMOND | -0.017 (-0.120 to +0.070) | -0.103 (-0.243 to +0.003) | +0.128 (+0.023 to +0.211) |
| identity < 30% (n=29) | fine-tuned k-NN vs classifier head | +0.041 (-0.031 to +0.127) | +0.095 (-0.071 to +0.223) | +0.046 (-0.009 to +0.099) |
| identity 30-50% (n=332) | fine-tuned k-NN vs pretrained k-NN | +0.055 (+0.028 to +0.089) | +0.061 (+0.037 to +0.086) | +0.030 (+0.008 to +0.059) |
| identity 30-50% (n=332) | fine-tuned k-NN vs DIAMOND | +0.026 (-0.012 to +0.058) | +0.044 (+0.015 to +0.077) | +0.037 (+0.005 to +0.063) |
| identity 30-50% (n=332) | fine-tuned k-NN vs classifier head | +0.080 (+0.050 to +0.112) | +0.078 (+0.053 to +0.106) | +0.036 (+0.016 to +0.057) |
| identity 50-90% (n=1,884) | fine-tuned k-NN vs pretrained k-NN | +0.019 (+0.012 to +0.028) | +0.013 (+0.007 to +0.020) | +0.010 (+0.004 to +0.017) |
| identity 50-90% (n=1,884) | fine-tuned k-NN vs DIAMOND | +0.013 (+0.002 to +0.026) | +0.001 (-0.008 to +0.010) | +0.014 (+0.005 to +0.025) |
| identity 50-90% (n=1,884) | fine-tuned k-NN vs classifier head | +0.055 (+0.046 to +0.065) | +0.046 (+0.039 to +0.054) | +0.029 (+0.022 to +0.036) |
| peptides, identity 50-90% (n=215) | fine-tuned k-NN vs pretrained k-NN | +0.012 (-0.010 to +0.041) | +0.028 (-0.000 to +0.055) | +0.015 (-0.002 to +0.036) |
| peptides, identity 50-90% (n=215) | fine-tuned k-NN vs DIAMOND | -0.029 (-0.064 to +0.013) | -0.023 (-0.068 to +0.023) | -0.018 (-0.046 to +0.015) |
| peptides, identity 50-90% (n=215) | fine-tuned k-NN vs classifier head | +0.047 (+0.017 to +0.079) | +0.060 (+0.028 to +0.090) | +0.000 (-0.017 to +0.021) |
| identity >= 90% (n=3,452) | fine-tuned k-NN vs pretrained k-NN | +0.005 (+0.002 to +0.008) | +0.005 (+0.003 to +0.009) | +0.008 (+0.005 to +0.011) |
| identity >= 90% (n=3,452) | fine-tuned k-NN vs DIAMOND | +0.011 (+0.005 to +0.016) | +0.003 (-0.002 to +0.007) | +0.014 (+0.009 to +0.020) |
| identity >= 90% (n=3,452) | fine-tuned k-NN vs classifier head | +0.042 (+0.037 to +0.047) | +0.035 (+0.030 to +0.040) | +0.023 (+0.019 to +0.026) |
| peptides, identity >= 90% (n=687) | fine-tuned k-NN vs pretrained k-NN | +0.004 (-0.003 to +0.010) | +0.009 (-0.005 to +0.025) | +0.012 (+0.005 to +0.020) |
| peptides, identity >= 90% (n=687) | fine-tuned k-NN vs DIAMOND | +0.070 (+0.053 to +0.088) | +0.005 (-0.014 to +0.028) | +0.065 (+0.049 to +0.084) |
| peptides, identity >= 90% (n=687) | fine-tuned k-NN vs classifier head | +0.028 (+0.019 to +0.039) | +0.049 (+0.027 to +0.067) | +0.013 (+0.007 to +0.020) |