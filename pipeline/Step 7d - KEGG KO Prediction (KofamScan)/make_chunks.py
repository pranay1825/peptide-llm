#!/usr/bin/env python3
"""Split the KOfam profiles into chunks for a PBS array job (Python 3.6+, standard library only).

Reads db/ko_list.gz, skips the KOs without a score threshold (KofamScan never assigns those), and
deals the remaining profiles round-robin into N chunk files, so every chunk gets a similar mix of
small and large profiles:

    chunks/chunk_000.hmm ...    concatenated profile HMMs
    chunks/chunk_000.T  ...     lowest threshold in the chunk (hmmsearch -T: report nothing below it)

    python3 make_chunks.py [N]          (default 64; must match the array range in kofam_array.pbs)
"""

import gzip
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
N = int(sys.argv[1]) if len(sys.argv) > 1 else 64
PROFILES = HERE / "db" / "profiles"
OUT = HERE / "chunks"


def main():
    thresholds = {}
    with gzip.open(str(HERE / "db" / "ko_list.gz"), "rt") as f:
        next(f)
        for line in f:
            knum, threshold = line.split("\t")[:2]
            if threshold != "-":
                thresholds[knum] = float(threshold)
    kos = sorted(k for k in thresholds if (PROFILES / (k + ".hmm")).is_file())
    missing = len(thresholds) - len(kos)
    OUT.mkdir(exist_ok=True)
    for i in range(N):
        part = kos[i::N]
        with open(str(OUT / "chunk_{:03d}.hmm".format(i)), "w") as out:
            for k in part:
                out.write((PROFILES / (k + ".hmm")).read_text())
        (OUT / "chunk_{:03d}.T".format(i)).write_text("{:.2f}\n".format(min(thresholds[k] for k in part) - 0.01))
    print("{} KO profiles with a threshold in {} chunks of about {}; {} listed in ko_list but without a profile file"
          .format(len(kos), N, len(kos) // N, missing))


if __name__ == "__main__":
    main()
