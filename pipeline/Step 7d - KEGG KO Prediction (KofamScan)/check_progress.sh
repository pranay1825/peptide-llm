#!/usr/bin/env bash
# How many chunks are done; which are missing (resubmitting kofam_array.pbs only reruns those).
cd "$(dirname "$0")"
n=$(ls chunks/chunk_*.hmm 2>/dev/null | wc -l); d=$(ls results/chunk_*.done 2>/dev/null | wc -l)
echo "$d of $n chunks done"
for h in chunks/chunk_*.hmm; do C=$(basename "$h" .hmm); [ -f "results/$C.done" ] || printf "%s " "$C"; done; echo
