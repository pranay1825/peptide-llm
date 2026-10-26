#!/usr/bin/env bash
# One-time setup on the cluster (login node is fine; a few minutes; needs about 16 GB of free disk while it runs):
# check HMMER, unpack the KOfam profiles and split them into chunks for the array job.
#   bash prepare.sh [N]      N = number of chunks (default 64; must match "#PBS -J 0-(N-1)" in kofam_array.pbs)
set -euo pipefail
cd "$(dirname "$0")"
N=${1:-64}

# 1. HMMER: the bundled Linux build needs only glibc >= 2.17; if it does not run, build 3.4 from source
if ! hmmer/bin/hmmsearch -h >/dev/null 2>&1; then
  echo "The bundled hmmsearch does not run here; building HMMER 3.4 from source (needs gcc and make) ..."
  tar -xzf hmmer/hmmer-3.4.tar.gz -C hmmer
  (cd hmmer/hmmer-3.4 && ./configure --prefix="$(pwd)/../build" > ../build.log && make -j4 >> ../build.log && make install >> ../build.log)
  cp hmmer/build/bin/hmmsearch hmmer/bin/hmmsearch
fi
hmmer/bin/hmmsearch -h | sed -n 2p

# 2. KOfam profiles (one .hmm file per KO)
[ -d db/profiles ] || tar -xzf db/profiles.tar.gz -C db

# 3. chunks, then drop the unpacked profiles (7 GB; the .tar.gz still has them)
python3 make_chunks.py "$N"
rm -rf db/profiles
mkdir -p results logs
echo "Ready: $(grep -c '>' sequences.fasta) sequences, $N chunks. Submit with:  qsub kofam_array.pbs"
