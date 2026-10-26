#!/usr/bin/env python3
"""
How accurate is GO function prediction? CAFA-style evaluation on held-out proteins.

Methods (all predict GO terms for a query sequence):
  naive        every query gets each GO term scored by its frequency in the database
  diamond      sequence-similarity baseline: best-hit identity transfer (DIAMOND blastp)
  knn_pre      the app's rule on PRETRAINED ESM-2 embeddings: support among top-10 / 10
  knn_ft       the app's rule on FINE-TUNED embeddings (step 5 index, as the app runs)
  classifier   the fine-tuned ESM-2 GO classifier head (epoch 10), sigmoid scores

Queries: 5,000 random validation proteins + every validation peptide <= 50 aa, selected as in
compare_embeddings.py (6,024 here: proteins whose only GO terms are now obsolete are dropped). Database: the 547,890 proteins present in both
embedding matrices; the query itself is always excluded.

Metrics, per GO aspect (BP, MF, CC), after propagating annotations and predictions up the
GO graph (is_a, part_of) and dropping the three root terms:
  Fmax      best protein-centric F1 over score thresholds 0.01..1.00 (CAFA's headline metric)
  AUPR      area under the micro-averaged precision-recall curve over (protein, term) pairs
  coverage  fraction of queries with at least one prediction
Reported for all queries, peptides <= 50 aa, and by homology bin: the query's highest
sequence identity to any other database protein (DIAMOND, e <= 1e-3, >= 50% query coverage).

Run from WSL (about 30-60 min the first time; cached stages make reruns fast):
    ~/.venvs/peptide-rag/bin/python evaluate_go_prediction.py
"""

import csv
import json
import os
import subprocess
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
CACHE = Path(os.environ.get("EVAL_CACHE", Path.home() / "peptide_models/eval_cache"))
PRE_NPY = ROOT / "Step 3 - Pretrained Embeddings/embeddings_pretrained.npy"
PRE_IDS = ROOT / "Step 3 - Pretrained Embeddings/ids_pretrained.json"
FT_NPY = ROOT / "Step 5 - Vector DB (Finetuned Embeddings + FAISS)/finetuned_embeddings/embeddings_finetuned.npy"
FT_IDS = ROOT / "Step 5 - Vector DB (Finetuned Embeddings + FAISS)/finetuned_embeddings/ids_finetuned.json"
CKPT = ROOT / "Step 4 - Finetuning/checkpoints/finetune_checkpoint_epoch10.pt"
BASE_MODEL = ROOT / "Base model/esm2_t12_35M_UR50D"
VOCAB = ROOT / "Step 2 - GO Vocabulary and Labels/go_vocab.json"
VAL = ROOT / "Step 2 - GO Vocabulary and Labels/val_data.json"
TSV = ROOT / "Step 1 - Data Download/swissprot_full.tsv"
# go-basic.obo: $GO_OBO, else the Step 7c copy (PC and GitHub release layout), else older layouts
GO_7C = ROOT / "Step 7c - GO Hierarchy in the Knowledge Graph/go-basic.obo"
OBO = Path(os.environ.get("GO_OBO") or next(
    (p for p in (GO_7C, ROOT / "go-basic.obo", ROOT.parent.parent / "knowledge_graph_global/go-basic.obo") if p.exists()),
    GO_7C))
DIAMOND = os.environ.get("DIAMOND", str(Path.home() / ".local/bin/diamond"))

K = 10
FETCH = 50
N_RANDOM_VAL = 5000
PEPTIDE_MAX = 50
SEED = 7
THREADS = int(os.environ.get("EVAL_THREADS", "6"))
TRAIN_MAX_TOKENS = 512            # step4_finetune.py MAX_SEQ_LEN
ROOTS = {"GO:0008150", "GO:0003674", "GO:0005575"}
ASPECT = {"biological_process": "BP", "molecular_function": "MF", "cellular_component": "CC"}
BINS = [("no detectable homolog", -1, 0), ("< 30%", 0, 30), ("30-50%", 30, 50), ("50-90%", 50, 90), (">= 90%", 90, 101)]


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


# ---------------------------------------------------------------- GO graph
def load_go_graph():
    parents, aspect, alt, obsolete = defaultdict(set), {}, {}, set()
    cur = None
    for line in open(OBO, encoding="utf-8"):
        line = line.rstrip("\n")
        if line == "[Term]":
            cur = {}
        elif line.startswith("[") and line.endswith("]"):
            cur = None
        elif cur is None:
            continue
        elif line.startswith("id: "):
            cur["id"] = line[4:]
        elif line.startswith("namespace: "):
            aspect[cur["id"]] = ASPECT[line[11:]]
        elif line.startswith("alt_id: "):
            alt[line[8:]] = cur["id"]
        elif line.startswith("is_obsolete: true"):
            obsolete.add(cur["id"])
        elif line.startswith("is_a: "):
            parents[cur["id"]].add(line[6:16])
        elif line.startswith("relationship: part_of "):
            parents[cur["id"]].add(line[22:32])
    anc_cache = {}

    def ancestors(t):          # t plus all ancestors (is_a, part_of)
        if t in anc_cache:
            return anc_cache[t]
        out = {t}
        for p in parents.get(t, ()):
            out |= ancestors(p)
        anc_cache[t] = out
        return out

    def canon(t):
        t = alt.get(t, t)
        return None if (t in obsolete or t not in aspect) else t

    sys.setrecursionlimit(10000)
    return ancestors, aspect, canon


def propagate(scores, ancestors):
    """{term: score} -> {term or ancestor: max score}, roots removed."""
    out = {}
    for t, s in scores.items():
        for a in ancestors(t):
            if s > out.get(a, 0.0):
                out[a] = s
    for r in ROOTS:
        out.pop(r, None)
    return out


# ---------------------------------------------------------------- data
def load_tsv(canon):
    """GO sets and sequences for all Swiss-Prot entries."""
    csv.field_size_limit(10 ** 9)
    go, seq = {}, {}
    with open(TSV, encoding="utf-8", errors="replace", newline="") as f:
        for r in csv.DictReader(f, delimiter="\t"):
            acc = r["Entry"].strip()
            terms = {canon(t.strip()) for t in (r.get("Gene Ontology IDs") or "").split(";") if t.strip().startswith("GO:")}
            go[acc] = {t for t in terms if t}
            seq[acc] = r["Sequence"].strip()
    return go, seq


def select_queries(shared_set, go):
    """Same selection as compare_embeddings.py (seed 7)."""
    val = json.load(open(VAL))
    val_ok = [(v["uniprot_id"], len(v["sequence"])) for v in val
              if v["uniprot_id"] in shared_set and len(go.get(v["uniprot_id"], ())) > 0]
    rng = np.random.default_rng(SEED)
    pick = rng.choice(len(val_ok), size=min(N_RANDOM_VAL, len(val_ok)), replace=False)
    q = {val_ok[i][0]: val_ok[i][1] for i in pick}
    q.update({a: L for a, L in val_ok if L <= PEPTIDE_MAX})
    return list(q)


# ---------------------------------------------------------------- kNN retrieval
def knn(npy_path, ids, shared_set, queries):
    cache = CACHE / f"knn_{Path(npy_path).stem}.json"
    if cache.exists():
        return json.loads(cache.read_text())
    E = np.load(npy_path, mmap_mode="r")
    ids = ids[:E.shape[0]]
    pos = {a: i for i, a in enumerate(ids)}
    in_db = np.array([a in shared_set for a in ids])
    q_rows = np.array([pos[a] for a in queries])
    Q = np.asarray(E[q_rows], dtype=np.float32)
    Q /= np.linalg.norm(Q, axis=1, keepdims=True) + 1e-12
    best_s = np.full((len(Q), FETCH), -np.inf, np.float32)
    best_i = np.full((len(Q), FETCH), -1, np.int64)
    for start in range(0, E.shape[0], 40000):
        stop = min(start + 40000, E.shape[0])
        rows = np.arange(start, stop)[in_db[start:stop]]
        C = np.asarray(E[start:stop], dtype=np.float32)[in_db[start:stop]]
        C /= np.linalg.norm(C, axis=1, keepdims=True) + 1e-12
        for qs in range(0, len(Q), 1024):
            S = Q[qs:qs + 1024] @ C.T
            part = np.argpartition(-S, FETCH - 1, axis=1)[:, :FETCH]
            cs = np.concatenate([best_s[qs:qs + 1024], np.take_along_axis(S, part, 1)], 1)
            ci = np.concatenate([best_i[qs:qs + 1024], rows[part]], 1)
            top = np.argsort(-cs, 1)[:, :FETCH]
            best_s[qs:qs + 1024] = np.take_along_axis(cs, top, 1)
            best_i[qs:qs + 1024] = np.take_along_axis(ci, top, 1)
    out = {}
    for qi, a in enumerate(queries):
        nb = [(ids[j], float(s)) for j, s in zip(best_i[qi], best_s[qi]) if ids[j] != a][:K]
        out[a] = nb
    cache.write_text(json.dumps(out))
    return out


# ---------------------------------------------------------------- classifier
def classifier_scores(queries, seq):
    cache = CACHE / "classifier_probs.npz"
    vocab = json.load(open(VOCAB))
    inv = [None] * len(vocab)
    for t, i in vocab.items():
        inv[i] = t
    if cache.exists():
        z = np.load(cache, allow_pickle=True)
        return list(z["ids"]), z["probs"], inv
    import torch
    from transformers import AutoModel, AutoTokenizer
    torch.set_num_threads(THREADS)
    tok = AutoTokenizer.from_pretrained(str(BASE_MODEL))
    model = AutoModel.from_pretrained(str(BASE_MODEL))
    sd = torch.load(CKPT, map_location="cpu", weights_only=False)
    enc = {k[len("encoder."):]: v for k, v in sd.items() if k.startswith("encoder.")}
    res = model.load_state_dict(enc, strict=False)
    missing = [k for k in res.missing_keys if not k.endswith(("inv_freq", "position_ids"))]
    assert not missing, f"missing encoder weights: {missing[:5]}"
    W, b = sd["classifier.weight"].float(), sd["classifier.bias"].float()
    assert W.shape[0] == len(vocab), "classifier size does not match go_vocab.json"
    model.eval()
    order = sorted(queries, key=lambda a: len(seq[a]))
    probs = np.zeros((len(order), len(vocab)), np.float16)
    t0 = time.time()
    with torch.no_grad():
        for i in range(0, len(order), 16):
            batch = [seq[a] for a in order[i:i + 16]]
            inp = tok(batch, return_tensors="pt", padding=True, truncation=True, max_length=TRAIN_MAX_TOKENS)
            h = model(**inp).last_hidden_state
            mask = inp["attention_mask"].clone()
            mask[:, 0] = 0                                   # step 4 mean_pool: CLS out
            for j, L in enumerate(inp["attention_mask"].sum(1)):
                mask[j, int(L) - 1] = 0                      # ... and EOS out
            m = mask.unsqueeze(-1).float()
            pooled = (h * m).sum(1) / m.sum(1).clamp(min=1e-9)
            probs[i:i + len(batch)] = torch.sigmoid(pooled @ W.T + b).numpy().astype(np.float16)
            if (i // 16) % 40 == 0:
                log(f"  classifier {i + len(batch):,}/{len(order):,} ({(i + len(batch)) / (time.time() - t0):.1f} seq/s)")
    np.savez_compressed(cache, ids=np.array(order), probs=probs)
    return order, probs, inv


# ---------------------------------------------------------------- DIAMOND
def diamond_hits(queries, shared, seq):
    out_tsv = CACHE / "diamond_hits.tsv"
    if not out_tsv.exists():
        db_fa, q_fa = CACHE / "db.fasta", CACHE / "queries.fasta"
        if not (CACHE / "db.dmnd").exists():
            with open(db_fa, "w") as f:
                for a in shared:
                    f.write(f">{a}\n{seq[a]}\n")
            subprocess.run([DIAMOND, "makedb", "--in", str(db_fa), "-d", str(CACHE / "db"), "--threads", str(THREADS)], check=True)
            db_fa.unlink()
        # Query chunks, each cached, so an interrupted run resumes where it stopped
        n_chunks = 4
        parts = []
        for c in range(n_chunks):
            part = CACHE / f"diamond_hits_{c}.tsv"
            parts.append(part)
            if part.exists():
                continue
            with open(q_fa, "w") as f:
                for a in queries[c::n_chunks]:
                    f.write(f">{a}\n{seq[a]}\n")
            log(f"  DIAMOND chunk {c + 1}/{n_chunks}")
            subprocess.run([DIAMOND, "blastp", "-d", str(CACHE / "db"), "-q", str(q_fa), "-o", str(part) + ".part",
                            "--ultra-sensitive", "--masking", "0", "--evalue", "1e-3", "--max-target-seqs", str(FETCH),
                            "--threads", str(THREADS), "--block-size", os.environ.get("DIAMOND_BLOCK", "0.4"),
                            "--quiet", "--outfmt", "6", "qseqid", "sseqid", "pident", "evalue", "bitscore", "qcovhsp"],
                           check=True)
            os.replace(str(part) + ".part", part)
        with open(out_tsv, "w") as out:
            for part in parts:
                out.write(part.read_text())
    hits = defaultdict(list)
    for line in open(out_tsv):
        q, s, pid, ev, bits, qcov = line.rstrip("\n").split("\t")
        if q != s:
            hits[q].append((s, float(pid), float(qcov)))
    return hits


# ---------------------------------------------------------------- metrics
def evaluate(pred, truth, aspect_of, queries):
    """pred/truth: {query: {term: score}} / {query: set(term)}, already propagated.
    Returns {aspect: {fmax, threshold, aupr, coverage, n}}."""
    out = {}
    for asp in ("BP", "MF", "CC"):
        qs = [q for q in queries if any(aspect_of.get(t) == asp for t in truth[q])]
        if not qs:
            continue
        qi, sc, tp_flag, n_true = [], [], [], []
        for i, q in enumerate(qs):
            true = {t for t in truth[q] if aspect_of.get(t) == asp}
            n_true.append(len(true))
            for t, s in pred.get(q, {}).items():
                if aspect_of.get(t) == asp and s > 0:
                    qi.append(i); sc.append(s); tp_flag.append(t in true)
        qi, sc, tp_flag, n_true = np.array(qi, int), np.array(sc, float), np.array(tp_flag, bool), np.array(n_true, float)
        best, best_t = 0.0, None
        for t in np.round(np.arange(0.01, 1.001, 0.01), 2):
            m = sc >= t
            if not m.any():
                continue
            npred = np.bincount(qi[m], minlength=len(qs))
            ntp = np.bincount(qi[m & tp_flag], minlength=len(qs))
            has = npred > 0
            prec = (ntp[has] / npred[has]).mean()
            rec = (ntp / n_true).mean()
            f = 2 * prec * rec / (prec + rec) if prec + rec > 0 else 0.0
            if f > best:
                best, best_t = f, float(t)
        order = np.argsort(-sc, kind="stable")
        hits = tp_flag[order]
        cum_tp = np.cumsum(hits)
        precision_at = cum_tp / np.arange(1, len(hits) + 1)
        aupr = float(precision_at[hits].sum() / n_true.sum()) if len(hits) else 0.0
        coverage = float(len(set(qi.tolist())) / len(qs))
        out[asp] = {"fmax": round(best, 4), "threshold": best_t, "aupr": round(aupr, 4),
                    "coverage": round(coverage, 4), "n": len(qs)}
    return out


THRESHOLDS = np.round(np.arange(0.01, 1.001, 0.01), 2)


def count_matrices(pred, truth, aspect_of, qs, asp):
    """Per query and threshold: number of predictions and true positives (for bootstrapping Fmax)."""
    npred = np.zeros((len(qs), len(THRESHOLDS)))
    ntp = np.zeros((len(qs), len(THRESHOLDS)))
    n_true = np.zeros(len(qs))
    for i, q in enumerate(qs):
        true = {t for t in truth[q] if aspect_of.get(t) == asp}
        n_true[i] = len(true)
        s = np.sort([v for t, v in pred.get(q, {}).items() if aspect_of.get(t) == asp and v > 0])
        st = np.sort([v for t, v in pred.get(q, {}).items() if aspect_of.get(t) == asp and v > 0 and t in true])
        npred[i] = len(s) - np.searchsorted(s, THRESHOLDS, side="left")
        ntp[i] = len(st) - np.searchsorted(st, THRESHOLDS, side="left")
    return npred, ntp, n_true


def fmax_from(npred, ntp, n_true):
    has = npred > 0
    with np.errstate(invalid="ignore", divide="ignore"):
        prec = np.where(has, ntp / np.where(has, npred, 1), 0).sum(0) / np.maximum(has.sum(0), 1)
        rec = (ntp / n_true[:, None]).mean(0)
        f = np.where(prec + rec > 0, 2 * prec * rec / (prec + rec), 0)
    f[has.sum(0) == 0] = 0
    return f.max()


def paired_bootstrap(pred_a, pred_b, truth, aspect_of, queries, n_boot=1000):
    """Fmax(a) - Fmax(b) per aspect with a 95% CI from resampling queries (same resample for both)."""
    out, rng = {}, np.random.default_rng(SEED)
    for asp in ("BP", "MF", "CC"):
        qs = [q for q in queries if any(aspect_of.get(t) == asp for t in truth[q])]
        if len(qs) < 20:
            continue
        A, B = count_matrices(pred_a, truth, aspect_of, qs, asp), count_matrices(pred_b, truth, aspect_of, qs, asp)
        diff = fmax_from(*A) - fmax_from(*B)
        boots = []
        for _ in range(n_boot):
            idx = rng.integers(0, len(qs), len(qs))
            boots.append(fmax_from(A[0][idx], A[1][idx], A[2][idx]) - fmax_from(B[0][idx], B[1][idx], B[2][idx]))
        lo, hi = np.percentile(boots, [2.5, 97.5])
        out[asp] = {"diff": round(float(diff), 4), "ci": [round(float(lo), 4), round(float(hi), 4)], "n": len(qs)}
    return out


def main():
    CACHE.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    log("Loading GO graph and Swiss-Prot annotations ...")
    ancestors, aspect_of, canon = load_go_graph()
    go, seq = load_tsv(canon)
    pre_ids, ft_ids = json.load(open(PRE_IDS)), json.load(open(FT_IDS))
    n_pre = np.load(PRE_NPY, mmap_mode="r").shape[0]
    ft_set = set(ft_ids)
    shared = [a for a in pre_ids[:n_pre] if a in ft_set]
    shared_set = set(shared)
    queries = select_queries(shared_set, go)
    qlen = {a: len(seq[a]) for a in queries}
    log(f"Database {len(shared):,} proteins | queries {len(queries):,} ({sum(L <= PEPTIDE_MAX for L in qlen.values()):,} peptides <= {PEPTIDE_MAX} aa)")

    truth = {q: set().union(*(ancestors(t) for t in go[q])) - ROOTS if go[q] else set() for q in queries}

    preds = {}
    # naive: term frequency in the database (propagated annotations)
    freq = Counter()
    for a in shared:
        freq.update(set().union(*(ancestors(t) for t in go[a])) if go[a] else ())
    naive = {t: c / len(shared) for t, c in freq.items() if t not in ROOTS and c / len(shared) >= 0.005}
    preds["naive"] = {q: naive for q in queries}
    log("naive ready")

    for name, npy, ids in (("knn_pre", PRE_NPY, pre_ids), ("knn_ft", FT_NPY, ft_ids)):
        log(f"Retrieval {name} ...")
        nb = knn(npy, ids, shared_set, queries)
        p = {}
        for q in queries:
            sup = Counter()
            for a, _ in nb[q]:
                sup.update(go[a])
            p[q] = propagate({t: c / K for t, c in sup.items()}, ancestors)
        preds[name] = p
        log(f"  {name} ready")

    log("Classifier ...")
    order, probs, inv = classifier_scores(queries, seq)
    row = {a: i for i, a in enumerate(order)}
    # Sanity check: BCE on these queries should be close to step 4's validation loss (0.0016)
    labels = {v["uniprot_id"]: v["label_indices"] for v in json.load(open(VAL))}
    P = np.clip(probs[[row[q] for q in queries]].astype(np.float64), 1e-7, 1 - 1e-7)
    Y = np.zeros_like(P)
    for i, q in enumerate(queries):
        Y[i, labels[q]] = 1
    bce = float(-(Y * np.log(P) + (1 - Y) * np.log(1 - P)).mean())
    log(f"  classifier BCE on queries = {bce:.5f} (step 4 validation loss 0.00160)")
    del P, Y
    p = {}
    for q in queries:
        pr = probs[row[q]].astype(np.float32)
        keep = np.nonzero(pr >= 0.01)[0]
        p[q] = propagate({canon(inv[j]): float(pr[j]) for j in keep if canon(inv[j])}, ancestors)
    preds["classifier"] = p
    log("  classifier ready")

    log("DIAMOND ...")
    hits = diamond_hits(queries, shared, seq)
    # DIAMOND misses identical matches for very short peptides (the e-value cannot reach 1e-3),
    # so an identical sequence elsewhere in the database counts as 100% identity for binning.
    seq_count = Counter(seq[a] for a in shared)
    p, max_id = {}, {}
    for q in queries:
        sc = {}
        for s, pid, qcov in hits.get(q, []):
            for t in go.get(s, ()):
                sc[t] = max(sc.get(t, 0.0), pid / 100)
        p[q] = propagate(sc, ancestors)
        ids_cov = [pid for s, pid, qcov in hits.get(q, []) if qcov >= 50]
        max_id[q] = max(ids_cov) if ids_cov else -1.0
        if seq_count[seq[q]] > 1:          # the query itself is in `shared`, so > 1 means a copy
            max_id[q] = 100.0
    preds["diamond"] = p
    log("  diamond ready")

    methods = ["naive", "diamond", "knn_pre", "knn_ft", "classifier"]
    subsets = {"all queries": queries,
               f"peptides <= {PEPTIDE_MAX} aa": [q for q in queries if qlen[q] <= PEPTIDE_MAX],
               f"proteins > {PEPTIDE_MAX} aa": [q for q in queries if qlen[q] > PEPTIDE_MAX]}
    for label, lo, hi in BINS:
        subsets[f"identity {label}"] = [q for q in queries if (max_id[q] < 0 if lo < 0 else lo <= max_id[q] < hi)]
        subsets[f"peptides, identity {label}"] = [q for q in queries if qlen[q] <= PEPTIDE_MAX and
                                                   (max_id[q] < 0 if lo < 0 else lo <= max_id[q] < hi)]
    results = {s: {m: evaluate(preds[m], truth, aspect_of, qs) for m in methods} for s, qs in subsets.items() if qs}
    results_n = {s: len(qs) for s, qs in subsets.items()}
    log("Paired bootstrap ...")
    comparisons = {"fine-tuned k-NN vs pretrained k-NN": ("knn_ft", "knn_pre"),
                   "fine-tuned k-NN vs DIAMOND": ("knn_ft", "diamond"),
                   "fine-tuned k-NN vs classifier head": ("knn_ft", "classifier")}
    boot = {s: {c: paired_bootstrap(preds[a], preds[b], truth, aspect_of, subsets[s]) for c, (a, b) in comparisons.items()}
            for s in subsets if len(subsets[s]) >= 20}
    (HERE / "results.json").write_text(json.dumps({"n": results_n, "results": results, "bootstrap": boot,
                                                   "runtime_s": round(time.time() - t0)}, indent=2))

    names = {"naive": "Naive (term frequency)", "diamond": "DIAMOND best-hit transfer",
             "knn_pre": "k-NN, pretrained ESM-2", "knn_ft": "k-NN, fine-tuned ESM-2 (app)",
             "classifier": "Fine-tuned classifier head"}
    L = ["# GO prediction accuracy on held-out Swiss-Prot proteins", "",
         f"Queries: {len(queries):,} validation proteins never used in fine-tuning. Database: {len(shared):,} proteins "
         "(query excluded). Annotations and predictions propagated up the GO graph; roots excluded. "
         "Fmax = best protein-centric F1 over thresholds; AUPR = micro-averaged area under precision-recall; "
         "Cov = share of queries with any prediction.", ""]
    for s, block in results.items():
        L += [f"## {s} (n = {results_n[s]:,})", "",
              "| Method | Fmax BP | Fmax MF | Fmax CC | AUPR BP | AUPR MF | AUPR CC | Cov BP | Cov MF | Cov CC |",
              "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
        for m in methods:
            r = block[m]
            cell = lambda a, k: f"{r[a][k]:.3f}" if a in r else "–"
            L.append(f"| {names[m]} | " + " | ".join(cell(a, "fmax") for a in ("BP", "MF", "CC")) + " | "
                     + " | ".join(cell(a, "aupr") for a in ("BP", "MF", "CC")) + " | "
                     + " | ".join(cell(a, "coverage") for a in ("BP", "MF", "CC")) + " |")
        L.append("")
    L += ["## Paired bootstrap: Fmax difference with 95% CI (1,000 resamples of queries)", "",
          "An interval that excludes 0 means the difference is unlikely to be chance. Bins with fewer than 20 queries are skipped.", "",
          "| Subset | Comparison | BP | MF | CC |", "|---|---|---:|---:|---:|"]
    for s, comps in boot.items():
        for c, r in comps.items():
            cell = lambda a: (f"{r[a]['diff']:+.3f} ({r[a]['ci'][0]:+.3f} to {r[a]['ci'][1]:+.3f})" if a in r else "–")
            L.append(f"| {s} (n={results_n[s]:,}) | {c} | {cell('BP')} | {cell('MF')} | {cell('CC')} |")
    (HERE / "results.md").write_text("\n".join(L))
    log(f"Done in {time.time() - t0:.0f}s -> results.md, results.json")


if __name__ == "__main__":
    main()
