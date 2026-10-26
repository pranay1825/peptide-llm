#!/usr/bin/env python3
"""Turn the hmmsearch results into KO assignments, the KofamScan way (Python 3.6+, standard library only).

KofamScan assigns a KO to a protein when the protein's HMMER score against that KO's profile reaches
the KO's own threshold (ko_list.gz). Depending on the KO, the score is the full-sequence score or the
best single-domain score (the score_type column). These are the hits KofamScan marks with "*".

f_measure is how cleanly KEGG's threshold separated the KO's members from other proteins when it was
set (ko_list.gz): close to 1 means a reliable KO; low values (e.g. haemoglobin beta, 0.54) mean the KO
overlaps with related families, so its assignments are less certain.

Inputs:  results/chunk_*.tbl (hmmsearch --tblout), db/ko_list.gz, validation_kegg_kos.tsv
Outputs: kofam_predicted.tsv   every assignment: uniprot_id, ko, score, threshold, score_type, f_measure,
                               evalue, definition (a protein can get more than one KO, e.g. several domains)
         kofam_summary.txt     coverage, and agreement with KEGG on the validation proteins

    python3 kofam_assign.py
"""

import glob
import gzip
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent


def main():
    ko = {}
    with gzip.open(str(HERE / "db" / "ko_list.gz"), "rt") as f:
        next(f)
        for line in f:
            c = line.rstrip("\n").split("\t")
            if c[1] != "-":
                ko[c[0]] = (float(c[1]), c[2], c[11], float(c[4]))
    tables = sorted(glob.glob(str(HERE / "results" / "chunk_*.tbl")))
    done = {Path(p).stem for p in glob.glob(str(HERE / "results" / "chunk_*.done"))}
    chunks = sorted(Path(p).stem for p in glob.glob(str(HERE / "chunks" / "chunk_*.hmm")))
    unfinished = [c for c in chunks if c not in done]

    hits = defaultdict(dict)        # protein -> ko -> (score, threshold, score_type, evalue)
    for t in tables:
        for line in open(t):
            if line.startswith("#"):
                continue
            c = line.split()
            protein, k = c[0], c[2]
            if k not in ko:
                continue
            threshold, score_type = ko[k][:2]
            score, evalue = (float(c[8]), c[7]) if score_type == "domain" else (float(c[5]), c[4])
            if score >= threshold:
                hits[protein][k] = (score, threshold, score_type, evalue)

    with open(str(HERE / "kofam_predicted.tsv"), "w") as out:
        out.write("uniprot_id\tko\tscore\tthreshold\tscore_type\tf_measure\tevalue\tdefinition\n")
        for p in sorted(hits):
            for k, (s, t, st, e) in sorted(hits[p].items(), key=lambda kv: -kv[1][0]):
                out.write("{}\t{}\t{:.1f}\t{:.2f}\t{}\t{:.3f}\t{}\t{}\n".format(p, k, s, t, st, ko[k][3], e, ko[k][2]))

    # validation: proteins whose KEGG KOs are known
    ids = {line[1:].split()[0] for line in open(str(HERE / "sequences.fasta")) if line.startswith(">")}
    truth = {}
    with open(str(HERE / "validation_kegg_kos.tsv")) as f:
        next(f)
        for line in f:
            p, ks = line.rstrip("\n").split("\t")
            if p in ids:                    # only proteins that were actually searched
                truth[p] = set(ks.split(","))
    total = len(ids)
    target = total - len(truth)
    assigned = sum(1 for p in hits if p not in truth)
    vp = [p for p in truth if p in hits]
    exact = sum(1 for p in vp if set(hits[p]) == truth[p])
    some = sum(1 for p in vp if set(hits[p]) & truth[p])
    pred = sum(len(hits[p]) for p in vp)
    correct = sum(len(set(hits[p]) & truth[p]) for p in vp)
    lines = [
        "chunks finished: {} of {}{}".format(len(chunks) - len(unfinished), len(chunks),
                                             " (unfinished: {})".format(", ".join(unfinished[:10])) if unfinished else ""),
        "proteins without a KEGG KO: {:,}; KofamScan assigns a KO to {:,} ({:.1%})".format(target, assigned, assigned / max(target, 1)),
        "validation ({:,} proteins whose KEGG KOs are known):".format(len(truth)),
        "  given any KO: {:,} ({:.1%})".format(len(vp), len(vp) / max(len(truth), 1)),
        "  of those, at least one KO matches KEGG: {:.1%}; exactly KEGG's set: {:.1%}".format(some / max(len(vp), 1), exact / max(len(vp), 1)),
        "  precision of single assignments: {:.1%} ({:,} of {:,})".format(correct / max(pred, 1), correct, pred),
        "assignments to proteins without a KEGG KO, by the KO's F-measure:",
    ]
    bands = [(0.9, 1.01, ">= 0.9 (reliable KO)"), (0.7, 0.9, "0.7-0.9"), (0.0, 0.7, "< 0.7 (KO overlaps related families)")]
    new = [ko[k][3] for p in hits if p not in truth for k in hits[p]]
    for lo, hi, label in bands:
        n = sum(lo <= f < hi for f in new)
        lines.append("  {:<40} {:>8,} ({:.1%})".format(label, n, n / max(len(new), 1)))
    for lo, hi, label in bands:            # agreement with KEGG in each band, on the validation proteins
        pv = [(p, k) for p in vp for k in hits[p] if lo <= ko[k][3] < hi]
        if pv:
            ok = sum(k in truth[p] for p, k in pv)
            lines.append("  validation precision for F {:<26} {:.1%} ({:,} of {:,})".format(label, ok / len(pv), ok, len(pv)))
    (HERE / "kofam_summary.txt").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
