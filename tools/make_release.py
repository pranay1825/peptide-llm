#!/usr/bin/env python3
"""Build release_manifest.tsv and upload the large files as GitHub release assets.

  python3 tools/make_release.py manifest        # list + checksum the large files
  python3 tools/make_release.py upload v1.0     # gzip text files, upload what is missing

Large = over 10 MB (sync_from_workspace.sh keeps everything smaller in git). Each asset
is named after its file (text files get .gz); download_data.sh puts them back in place.
"""

import gzip
import hashlib
import os
import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
LLM = Path(os.environ.get("LLM", "/mnt/c/Users/prana/Documents/LLM"))
STAGE = Path(os.environ.get("RELEASE_STAGE", "/tmp/peptide-llm-release"))
MANIFEST = REPO / "release_manifest.tsv"
LIMIT = 10 * 1024 * 1024
TEXT = (".tsv", ".json", ".obo")
SKIP_DIRS = ("Environment (HPC offline install)", "duplicates", "_duplicates")

# repo path -> source file on this PC (besides the pipeline folder)
EXTRA = {
    "peptidescope/data/kg.sqlite": Path.home() / "peptide_models/kg.sqlite",
    "pipeline/go-basic.obo": LLM / "knowledge_graph_global/go-basic.obo",
}


def sources():
    root = LLM / "Server_files/Peptide_llm"
    out = {}
    for f in sorted(root.rglob("*")):
        rel = f.relative_to(root)
        if f.is_file() and f.stat().st_size > LIMIT and not rel.parts[0].startswith(SKIP_DIRS):
            out[f"pipeline/{rel.as_posix()}"] = f
    out.update(EXTRA)
    return out


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1 << 22):
            h.update(chunk)
    return h.hexdigest()


def manifest():
    rows, names = [], set()
    for repo_path, src in sources().items():
        asset = Path(repo_path).name + (".gz" if repo_path.endswith(TEXT) else "")
        if asset in names:
            sys.exit(f"Duplicate asset name {asset}")
        names.add(asset)
        rows.append((asset, repo_path, str(src.stat().st_size), sha256(src)))
        print(f"{int(rows[-1][2]) / 1e6:8.0f} MB  {repo_path}")
    with open(MANIFEST, "w") as f:
        f.write("asset\tpath\tbytes\tsha256\n")
        f.writelines("\t".join(r) + "\n" for r in rows)
    print(f"{len(rows)} files, {sum(int(r[2]) for r in rows) / 1e9:.2f} GB -> {MANIFEST.name}")


def upload(tag):
    src = sources()
    have = set(subprocess.run(["gh", "release", "view", tag, "--json", "assets", "-q", ".assets[].name"],
                              cwd=REPO, capture_output=True, text=True, check=True).stdout.split())
    STAGE.mkdir(parents=True, exist_ok=True)
    rows = [line.split("\t") for line in MANIFEST.read_text().splitlines()[1:]]
    for asset, repo_path, size, _ in rows:
        if asset in have:
            print(f"already uploaded: {asset}")
            continue
        file = src[repo_path]
        if asset.endswith(".gz"):
            staged = STAGE / asset
            with open(file, "rb") as fi, gzip.open(staged, "wb", compresslevel=6) as fo:
                shutil.copyfileobj(fi, fo, 1 << 22)
            file = staged
        for attempt in range(1, 4):
            print(f"uploading {asset} ({file.stat().st_size / 1e6:.0f} MB), attempt {attempt}", flush=True)
            if subprocess.run(["gh", "release", "upload", tag, str(file), "--clobber"], cwd=REPO).returncode == 0:
                break
        else:
            sys.exit(f"Upload of {asset} failed three times; run the command again to resume.")
        if asset.endswith(".gz"):
            file.unlink()
    print("All assets uploaded.")


if __name__ == "__main__":
    if len(sys.argv) >= 2 and sys.argv[1] == "manifest":
        manifest()
    elif len(sys.argv) == 3 and sys.argv[1] == "upload":
        upload(sys.argv[2])
    else:
        sys.exit(__doc__)
