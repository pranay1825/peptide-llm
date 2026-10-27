#!/usr/bin/env bash
# Refresh this repo from the working folders on this PC, then review and commit:
#   ./sync_from_workspace.sh && git status
#
#   pipeline/     <- Server_files/Peptide_llm   (steps 1-9, evaluations; folder names unchanged,
#                                                because the scripts find each other's files by them)
#   peptidescope/ <- peptide-rag-app            (the web app)
#   peptidescope-hierarchy/ <- peptide-rag-app-hierarchy  (the web app with graph layers, port 8001)
#
# Files over 10 MB are not copied: they are assets of the GitHub release (see release_manifest.tsv
# and download_data.sh). Secrets (.env, space.env, accounts), caches, the HPC offline install
# (public wheels + a Linux venv) and the byte-identical duplicates folder are left out.
set -euo pipefail
cd "$(dirname "$0")"
LLM=${LLM:-/mnt/c/Users/prana/Documents/LLM}

rsync -rt --delete --max-size=10M \
  --exclude '/README.md' --exclude '/_arrangement_log.tsv' \
  --exclude '/duplicates/' --exclude '/_duplicates*/' \
  --exclude '/Environment (HPC offline install)/' \
  --exclude '__pycache__/' --exclude '*.pyc' \
  --exclude 'br08901.keg' --exclude 'ko_pathway.tsv' --exclude 'pathway_list.tsv' --exclude 'kegg_gene_ko.tsv.gz' \
  --exclude 'kofam_predicted.tsv' --exclude 'validation_kegg_kos.tsv' \
  "$LLM/Server_files/Peptide_llm/" pipeline/
# (KEGG data, Steps 7b and 7d, stays out: KEGG may not be redistributed. The scripts that make it are synced.)

# HPC offline install: record what was staged instead of copying 1.9 GB of public wheels + a venv
env_dir="pipeline/Environment (HPC offline install)"
mkdir -p "$env_dir"
( cd "$LLM/Server_files/Peptide_llm/Environment (HPC offline install)" && ls torch_offline/*.whl ./*.whl ) \
  | sed 's#^\./##' > "$env_dir/staged_wheels.txt"

rsync -rt --delete \
  --exclude '/.env' --exclude '/data/' --exclude '/.venv/' \
  --exclude '/deploy/huggingface/space.env' --exclude '/deploy/huggingface/space_users.json' \
  --exclude '/tools/devtunnel.exe' --exclude '/*.zip' \
  --exclude '__pycache__/' --exclude '*.pyc' \
  "$LLM/peptide-rag-app/" peptidescope/

# the copy of the app with graph layers (protein -> GO -> protein -> GO), same exclusions
rsync -rt --delete \
  --exclude '/.env' --exclude '/data/' --exclude '/.venv/' \
  --exclude '/deploy/huggingface/space.env' --exclude '/deploy/huggingface/space_users.json' \
  --exclude '/tools/devtunnel.exe' --exclude '/*.zip' \
  --exclude '__pycache__/' --exclude '*.pyc' \
  "$LLM/peptide-rag-app-hierarchy/" peptidescope-hierarchy/

mkdir -p docs
cp -p "$LLM/Documents/peptide_rag_pipeline_complete_documentation.pdf" "$LLM/Documents/pipeline_documentation.docx" \
      "$LLM/Documents/rag_based_llm_pipeline.webp" docs/
echo "Synced. Review with: git status"
