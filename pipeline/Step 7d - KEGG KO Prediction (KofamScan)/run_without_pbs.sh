#!/usr/bin/env bash
# Run every chunk on this machine (a compute node you are allowed to use, or a workstation), several
# searches at a time: JOBS searches x THREADS cores each (default: 4 cores each, as many searches as the
# cores allow). Finished chunks are skipped, so after an interruption just run it again.
#   bash run_without_pbs.sh                    use all cores
#   CORES=32 bash run_without_pbs.sh           use 32 cores
set -uo pipefail
cd "$(dirname "$0")"
CORES=${CORES:-$(nproc)}
export THREADS=${THREADS:-4}
JOBS=${JOBS:-$(( CORES / THREADS > 0 ? CORES / THREADS : 1 ))}
mkdir -p results

run_chunk() {
  local h=$1 C
  C=$(basename "$h" .hmm)
  [ -f "results/$C.done" ] && return 0
  echo "$C started  $(date +%H:%M:%S)"
  if hmmer/bin/hmmsearch --cpu "$THREADS" --noali -o /dev/null -T "$(cat "chunks/$C.T")" \
       --tblout "results/$C.tbl.part" "$h" sequences.fasta; then
    mv "results/$C.tbl.part" "results/$C.tbl" && touch "results/$C.done"
    echo "$C finished $(date +%H:%M:%S)"
  else
    echo "$C FAILED (run this script again to retry)"
  fi
}
export -f run_chunk

echo "$(ls chunks/chunk_*.hmm | wc -l) chunks, $JOBS at a time with $THREADS cores each"
ls chunks/chunk_*.hmm | xargs -P "$JOBS" -I{} bash -c 'run_chunk "$1"' _ {}
bash check_progress.sh
if [ "$(ls results/chunk_*.done 2>/dev/null | wc -l)" -eq "$(ls chunks/chunk_*.hmm | wc -l)" ]; then
  if command -v python3 >/dev/null; then python3 kofam_assign.py
  else echo "All chunks done. Load Python (module load libs/python-3.11.4) and run: python3 kofam_assign.py"; fi
fi
