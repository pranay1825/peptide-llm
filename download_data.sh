#!/usr/bin/env bash
# Download the large files (models, embeddings, index, datasets) from the GitHub release and put
# each one where the scripts expect it. Needs the GitHub CLI (gh), signed in to an account that
# can read this private repo.
#
#   ./download_data.sh            # everything (~5.6 GB)
#   ./download_data.sh app        # only what PeptideScope needs (~1.3 GB)
#   ./download_data.sh <pattern>  # assets whose repo path matches a grep pattern, e.g. "Step 4"
set -euo pipefail
cd "$(dirname "$0")"
TAG=${TAG:-v1.0}
case "${1:-}" in
  "")  pattern='.' ;;
  app) pattern='best_finetuned_encoder\.pt|swissprot_finetuned\.faiss|kg\.sqlite' ;;
  *)   pattern=$1 ;;
esac

tail -n +2 release_manifest.tsv | grep -E -- "$pattern" | while IFS=$'\t' read -r asset path bytes sha; do
  if [ -f "$path" ] && [ "$(stat -c %s "$path")" = "$bytes" ]; then
    echo "have     $path"; continue
  fi
  echo "download $path"
  mkdir -p "$(dirname "$path")"
  tmp=$(mktemp -d)
  gh release download "$TAG" -p "$asset" -D "$tmp"
  if [[ $asset == *.gz ]]; then gunzip -c "$tmp/$asset" > "$path"; else mv "$tmp/$asset" "$path"; fi
  rm -rf "$tmp"
  echo "$sha  $path" | sha256sum -c --quiet || { echo "Checksum mismatch: $path"; exit 1; }
done
echo "Done."
