"""
Step 1 (FIXED): Bulk UniProt Downloader (Full Reviewed Swiss-Prot)
---------------------------------------------------------------------
Fix vs. previous version: downloads the full response first, then
explicitly checks for the gzip magic bytes before deciding whether to
decompress. This avoids the streaming-decompression bug where the file
ended up still gzip-compressed despite the .tsv extension.

Colab setup (run first, in its own cell):
    from google.colab import drive
    drive.mount('/content/drive')
"""

import requests
import gzip
import csv
import os
import time

DRIVE_DIR = os.path.expanduser("~/peptide_llm")
OUTPUT_FILE = os.path.join(DRIVE_DIR, "swissprot_full.tsv")

STREAM_URL = "https://rest.uniprot.org/uniprotkb/stream"
QUERY = "reviewed:true"
FIELDS = "accession,sequence,go_id"

GZIP_MAGIC = b"\x1f\x8b"


def ensure_drive_dir():
    os.makedirs(DRIVE_DIR, exist_ok=True)
    print(f"Output will be saved to: {OUTPUT_FILE}")


def download_full_dataset():
    params = {
        "query": QUERY,
        "fields": FIELDS,
        "format": "tsv",
        "compressed": "true",
    }

    print("Downloading from UniProt (this can take several minutes)...")
    start = time.time()

    # Download fully into memory as raw bytes.
    # requests automatically handles standard HTTP Content-Encoding decompression;
    # what's left in .content is exactly what the server's body actually was.
    resp = requests.get(STREAM_URL, params=params)
    resp.raise_for_status()
    raw_bytes = resp.content

    elapsed = time.time() - start
    print(f"Downloaded {len(raw_bytes) / (1024*1024):.1f} MB in {elapsed/60:.1f} min")

    # Explicitly check whether the body is gzip-compressed (magic bytes 1f 8b)
    if raw_bytes[:2] == GZIP_MAGIC:
        print("Detected gzip-compressed body — decompressing...")
        decompressed = gzip.decompress(raw_bytes)
    else:
        print("Body is not gzip-compressed — using as-is.")
        decompressed = raw_bytes

    with open(OUTPUT_FILE, "wb") as f:
        f.write(decompressed)

    print(f"Saved decompressed TSV to {OUTPUT_FILE}")


def quick_sanity_check(n_lines: int = 5):
    print("\n--- Sanity check: first few rows ---")
    with open(OUTPUT_FILE, "r", encoding="utf-8") as f:
        reader = csv.reader(f, delimiter="\t")
        for i, row in enumerate(reader):
            print(row)
            if i >= n_lines:
                break


def count_entries():
    with open(OUTPUT_FILE, "r", encoding="utf-8") as f:
        count = sum(1 for _ in f) - 1
    print(f"\nTotal entries downloaded: {count}")
    return count


if __name__ == "__main__":
    ensure_drive_dir()

    if os.path.exists(OUTPUT_FILE):
        # Verify the existing file is actually valid text, not leftover corrupted gzip
        with open(OUTPUT_FILE, "rb") as f:
            head = f.read(2)
        if head == GZIP_MAGIC:
            print("Existing file is corrupted (still gzip-compressed). Re-downloading...")
            os.remove(OUTPUT_FILE)
            download_full_dataset()
        else:
            print(f"Valid file already exists at {OUTPUT_FILE} — skipping download.")
    else:
        download_full_dataset()

    quick_sanity_check()
    count_entries()
