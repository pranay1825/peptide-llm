#!/usr/bin/env python3
"""
Does GO fine-tuning improve functional retrieval? Pretrained vs fine-tuned ESM-2 embeddings.

For held-out validation proteins (never seen during fine-tuning), retrieve the top-k
nearest Swiss-Prot neighbours by cosine similarity in each embedding space and measure
how well the neighbours' GO annotations match the query's own GO annotations.

Fairness:
  * Both spaces search exactly the same database: proteins present in BOTH matrices
    (embeddings_pretrained.npy stops after 550,400 length-sorted rows; step 5 skipped
    sequences with non-standard residues).
  * Queries come from val_data.json (the 10% split held out from fine-tuning).
  * The query itself is excluded from its own neighbours.
  * Each space uses its own pooling (step 3: CLS/EOS masked; step 5: all tokens),
    i.e. each is evaluated exactly as it would be used.

GO annotations are the full sets from swissprot_full.tsv (the knowledge graph), not only
the 6,185-term training vocabulary. "Informative" terms are those on < 1% of proteins.

Run from WSL:  ~/.venvs/peptide-rag/bin/python compare_embeddings.py
"""

import csv
import json
import os
import time
from collections import Counter
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
PRE_NPY = ROOT / "Step 3 - Pretrained Embeddings/embeddings_pretrained.npy"
PRE_IDS = ROOT / "Step 3 - Pretrained Embeddings/ids_pretrained.json"
FT_NPY = ROOT / "Step 5 - Vector DB (Finetuned Embeddings + FAISS)/finetuned_embeddings/embeddings_finetuned.npy"
FT_IDS = ROOT / "Step 5 - Vector DB (Finetuned Embeddings + FAISS)/finetuned_embeddings/ids_finetuned.json"
VAL = ROOT / "Step 2 - GO Vocabulary and Labels/val_data.json"
TSV = ROOT / "Step 1 - Data Download/swissprot_full.tsv"

K = 10               # neighbours scored
FETCH = 200          # neighbours fetched (room to drop self / identical sequences)
N_RANDOM_VAL = 5000  # random validation queries
PEPTIDE_MAX = 50     # every validation peptide up to this length is added as a query
INFORMATIVE_MAX_FRAC = 0.01
SEED = 7
CHUNK = 40000        # database rows per matrix multiply
QBATCH = 1024        # queries per matrix multiply


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def load_go_and_seqhash(wanted):
    """GO sets (as int arrays) and a sequence hash for every protein in `wanted`."""
    csv.field_size_limit(10 ** 9)
    go_index, go_sets, seq_hash, go_freq = {}, {}, {}, Counter()
    with open(TSV, encoding="utf-8", errors="replace", newline="") as f:
        for r in csv.DictReader(f, delimiter="\t"):
            acc = r["Entry"].strip()
            terms = {t.strip() for t in (r.get("Gene Ontology IDs") or "").split(";") if t.strip().startswith("GO:")}
            go_freq.update(terms)
            if acc in wanted:
                go_sets[acc] = np.array(sorted(go_index.setdefault(t, len(go_index)) for t in terms), dtype=np.int32)
                seq_hash[acc] = hash(r["Sequence"].strip())
    return go_index, go_sets, seq_hash, go_freq


def search(npy_path, db_rows, row_to_pos, q_rows, fetch):
    """Exact cosine top-`fetch` for query rows against database rows of one matrix.

    db_rows: sorted matrix rows that form the shared database.
    Returns (positions into db_rows [nq, fetch], scores [nq, fetch]).
    """
    E = np.load(npy_path, mmap_mode="r")
    Q = np.asarray(E[np.sort(q_rows)], dtype=np.float32)
    order = np.argsort(np.argsort(q_rows))          # restore original query order
    Q = Q[order]
    Q /= np.linalg.norm(Q, axis=1, keepdims=True) + 1e-12
    nq = len(Q)
    best_s = np.full((nq, fetch), -np.inf, dtype=np.float32)
    best_i = np.full((nq, fetch), -1, dtype=np.int64)
    in_db = np.zeros(E.shape[0], dtype=bool)
    in_db[db_rows] = True
    for start in range(0, E.shape[0], CHUNK):
        stop = min(start + CHUNK, E.shape[0])
        keep = in_db[start:stop]
        if not keep.any():
            continue
        C = np.asarray(E[start:stop], dtype=np.float32)[keep]
        C /= np.linalg.norm(C, axis=1, keepdims=True) + 1e-12
        pos = row_to_pos[np.arange(start, stop)[keep]]
        for qs in range(0, nq, QBATCH):
            S = Q[qs:qs + QBATCH] @ C.T
            k = min(fetch, S.shape[1])
            part = np.argpartition(-S, k - 1, axis=1)[:, :k]
            cand_s = np.concatenate([best_s[qs:qs + QBATCH], np.take_along_axis(S, part, 1)], 1)
            cand_i = np.concatenate([best_i[qs:qs + QBATCH], pos[part]], 1)
            top = np.argsort(-cand_s, axis=1)[:, :fetch]
            best_s[qs:qs + QBATCH] = np.take_along_axis(cand_s, top, 1)
            best_i[qs:qs + QBATCH] = np.take_along_axis(cand_i, top, 1)
        log(f"  {os.path.basename(npy_path)}: rows {stop:,}/{E.shape[0]:,}")
    return best_i, best_s


def jaccard(a, b):
    if len(a) == 0 and len(b) == 0:
        return np.nan
    inter = len(np.intersect1d(a, b, assume_unique=True))
    return inter / (len(a) + len(b) - inter)


METRICS = ("mean_jaccard", "top1_jaccard", "mean_jaccard_informative", "hit_rate_informative",
           "go_precision_at_1", "go_precision_at_5", "go_recall", "mean_cosine")


def score_query(q_go, q_inf, neigh, sims, go_of, inf_of):
    """Metrics for one query given its K neighbour accessions and similarities."""
    if not neigh:   # every fetched candidate was the query or an identical sequence
        return {m: np.nan for m in METRICS}
    jac = [jaccard(q_go, go_of[n]) for n in neigh]
    jac_inf = [jaccard(q_inf, inf_of[n]) for n in neigh] if len(q_inf) else [np.nan]
    hit_inf = [len(np.intersect1d(q_inf, inf_of[n])) > 0 for n in neigh] if len(q_inf) else [np.nan]
    # app rule: rank terms by support, tie-break by max cosine
    support, best = Counter(), {}
    for n, s in zip(neigh, sims):
        for t in go_of[n]:
            support[t] += 1
            best[t] = max(best.get(t, -1), s)
    ranked = sorted(support, key=lambda t: (-support[t], -best[t]))
    qset = set(q_go.tolist())
    p1 = float(ranked[0] in qset) if ranked else 0.0
    p5 = float(np.mean([t in qset for t in ranked[:5]])) if ranked else 0.0
    recall = len(qset & set(ranked)) / len(qset)
    return {
        "mean_jaccard": np.nanmean(jac),
        "top1_jaccard": jac[0],
        "mean_jaccard_informative": np.nanmean(jac_inf),
        "hit_rate_informative": np.nanmean(hit_inf),
        "go_precision_at_1": p1,
        "go_precision_at_5": p5,
        "go_recall": recall,
        "mean_cosine": float(np.mean(sims)),
    }


def boot_ci(diff, n=2000, seed=SEED):
    rng = np.random.default_rng(seed)
    d = diff[~np.isnan(diff)]
    means = [d[rng.integers(0, len(d), len(d))].mean() for _ in range(n)]
    return float(np.percentile(means, 2.5)), float(np.percentile(means, 97.5))


def main():
    t0 = time.time()
    pre_ids = json.load(open(PRE_IDS))
    ft_ids = json.load(open(FT_IDS))
    n_pre_rows = np.load(PRE_NPY, mmap_mode="r").shape[0]
    pre_ids = pre_ids[:n_pre_rows]                 # rows exist only for the first 550,400 ids
    ft_pos = {a: i for i, a in enumerate(ft_ids)}
    shared = [a for a in pre_ids if a in ft_pos]   # database = proteins in both matrices
    shared_set = set(shared)
    log(f"pretrained rows {n_pre_rows:,} | fine-tuned rows {len(ft_ids):,} | shared database {len(shared):,}")

    pre_pos = {a: i for i, a in enumerate(pre_ids)}
    db_pre_rows = np.array(sorted(pre_pos[a] for a in shared))
    db_ft_rows = np.array(sorted(ft_pos[a] for a in shared))
    # position in `shared` list for each matrix row
    shared_idx = {a: i for i, a in enumerate(shared)}
    pre_row_to_pos = np.full(n_pre_rows, -1, dtype=np.int64)
    for a in shared:
        pre_row_to_pos[pre_pos[a]] = shared_idx[a]
    ft_row_to_pos = np.full(len(ft_ids), -1, dtype=np.int64)
    for a in shared:
        ft_row_to_pos[ft_pos[a]] = shared_idx[a]

    log("Loading GO annotations and sequences ...")
    go_index, go_sets, seq_hash, go_freq = load_go_and_seqhash(shared_set)
    cutoff = INFORMATIVE_MAX_FRAC * 575503
    common = np.array(sorted(go_index[t] for t, c in go_freq.items() if c > cutoff and t in go_index), dtype=np.int32)
    inf_sets = {a: s[~np.isin(s, common, assume_unique=True)] for a, s in go_sets.items()}
    log(f"GO terms: {len(go_index):,}; {len(common)} generic terms (> {INFORMATIVE_MAX_FRAC:.0%} of proteins) excluded from 'informative'")

    # Queries: validation proteins in the shared database that have GO annotations
    val = json.load(open(VAL))
    val_ok = [(v["uniprot_id"], len(v["sequence"])) for v in val
              if v["uniprot_id"] in shared_set and len(go_sets.get(v["uniprot_id"], [])) > 0]
    rng = np.random.default_rng(SEED)
    pick = rng.choice(len(val_ok), size=min(N_RANDOM_VAL, len(val_ok)), replace=False)
    queries = {val_ok[i][0]: val_ok[i][1] for i in pick}
    peptides = {a: L for a, L in val_ok if L <= PEPTIDE_MAX}
    queries.update(peptides)
    q_acc = list(queries)
    q_len = np.array([queries[a] for a in q_acc])
    log(f"Queries: {len(q_acc):,} ({len(pick):,} random validation + {len(peptides):,} validation peptides <= {PEPTIDE_MAX} aa, overlap merged)")

    results, raw = {}, {}
    for name, npy, rows_db, row_to_pos, pos_of in [
        ("pretrained", PRE_NPY, db_pre_rows, pre_row_to_pos, pre_pos),
        ("finetuned", FT_NPY, db_ft_rows, ft_row_to_pos, ft_pos),
    ]:
        log(f"Searching {name} space ...")
        q_rows = np.array([pos_of[a] for a in q_acc])
        idx, sims = search(npy, rows_db, row_to_pos, q_rows, FETCH)
        for variant in ("exclude_self", "exclude_identical_sequences"):
            per_q, short = [], 0
            for qi, a in enumerate(q_acc):
                neigh, ns = [], []
                for j, s in zip(idx[qi], sims[qi]):
                    n = shared[j]
                    if n == a or (variant == "exclude_identical_sequences" and seq_hash[n] == seq_hash[a]):
                        continue
                    neigh.append(n); ns.append(float(s))
                    if len(neigh) == K:
                        break
                short += len(neigh) < K
                per_q.append(score_query(go_sets[a], inf_sets[a], neigh, ns, go_sets, inf_sets))
            raw[(name, variant)] = per_q
            log(f"  {name} / {variant}: {short} queries had fewer than {K} usable neighbours")
        log(f"  {name} done")

    # Random baseline: K random database proteins per query
    per_q = []
    for a in q_acc:
        neigh = [shared[i] for i in rng.choice(len(shared), size=K, replace=False)]
        per_q.append(score_query(go_sets[a], inf_sets[a], neigh, [0.0] * K, go_sets, inf_sets))
    raw[("random", "baseline")] = per_q

    metrics = list(METRICS)
    subsets = {"all queries": np.ones(len(q_acc), bool), f"peptides <= {PEPTIDE_MAX} aa": q_len <= PEPTIDE_MAX,
               "proteins > 50 aa": q_len > PEPTIDE_MAX}
    for variant in ("exclude_self", "exclude_identical_sequences"):
        for sname, mask in subsets.items():
            block = {"n_queries": int(mask.sum())}
            for m in metrics:
                pre = np.array([r[m] for r in raw[("pretrained", variant)]], float)[mask]
                ft = np.array([r[m] for r in raw[("finetuned", variant)]], float)[mask]
                rnd = np.array([r[m] for r in raw[("random", "baseline")]], float)[mask]
                d = ft - pre
                lo, hi = boot_ci(d)
                block[m] = {"random": float(np.nanmean(rnd)), "pretrained": float(np.nanmean(pre)),
                            "finetuned": float(np.nanmean(ft)), "diff": float(np.nanmean(d)),
                            "diff_95ci": [lo, hi],
                            "ft_better": int(np.nansum(d > 1e-9)), "pre_better": int(np.nansum(d < -1e-9))}
            results.setdefault(variant, {})[sname] = block

    out = {"settings": {"k": K, "queries": len(q_acc), "database": len(shared), "seed": SEED,
                        "informative_max_fraction": INFORMATIVE_MAX_FRAC},
           "results": results, "runtime_s": round(time.time() - t0)}
    (HERE / "results.json").write_text(json.dumps(out, indent=2))

    labels = {"mean_jaccard": "GO Jaccard, mean of top-10", "top1_jaccard": "GO Jaccard, nearest neighbour",
              "mean_jaccard_informative": "Informative-GO Jaccard, mean of top-10",
              "hit_rate_informative": "Neighbours sharing an informative GO term",
              "go_precision_at_1": "Predicted GO (support vote) precision@1",
              "go_precision_at_5": "Predicted GO precision@5", "go_recall": "Query GO terms found among neighbours",
              "mean_cosine": "Mean cosine of top-10"}
    lines = ["# Pretrained vs fine-tuned ESM-2: functional retrieval on held-out proteins", "",
             f"Database: {len(shared):,} Swiss-Prot proteins present in both embedding matrices. "
             f"Queries: {len(q_acc):,} validation proteins (never seen in fine-tuning). k = {K}.", ""]
    for variant, vtitle in (("exclude_self", "Neighbours exclude the query itself"),
                            ("exclude_identical_sequences", "Neighbours also exclude identical sequences")):
        lines += [f"## {vtitle}", ""]
        for sname, block in results[variant].items():
            lines += [f"### {sname} (n = {block['n_queries']:,})", "",
                      "| Metric | Random | Pretrained | Fine-tuned | Difference (95% CI) | FT better / worse |",
                      "|---|---:|---:|---:|---:|---:|"]
            for m in metrics:
                b = block[m]
                lines.append(f"| {labels[m]} | {b['random']:.3f} | {b['pretrained']:.3f} | {b['finetuned']:.3f} | "
                             f"{b['diff']:+.3f} ({b['diff_95ci'][0]:+.3f} to {b['diff_95ci'][1]:+.3f}) | "
                             f"{b['ft_better']:,} / {b['pre_better']:,} |")
            lines.append("")
    (HERE / "results.md").write_text("\n".join(lines))
    log(f"Done in {time.time() - t0:.0f}s -> results.json, results.md")


if __name__ == "__main__":
    main()
