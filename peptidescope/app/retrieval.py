"""Step 5 at query time: embed the peptide with (fine-tuned) ESM-2 and search FAISS.

Pooling must match how the index was built, otherwise cosine scores are meaningless:
  all_tokens      - mean over every attended token, CLS/EOS included
                    (step5_embed_finetuned.py, which built the fine-tuned index; search_vector_db.py)
  exclude_special - mean over residues only (step3_batch_embed_gpu.py, stand-in index)
"""

import hashlib
import json
import logging
import re
import threading
from pathlib import Path

import faiss
import numpy as np
import torch
from transformers import AutoModel, AutoTokenizer

from .config import settings

log = logging.getLogger(__name__)

VALID_AA = re.compile(r"^[ACDEFGHIKLMNPQRSTVWYXBZUO]+$")


def clean_sequence(raw: str) -> str:
    """Accept plain or FASTA input; return an upper-case residue string."""
    lines = [ln.strip() for ln in raw.strip().splitlines() if ln.strip()]
    if lines and lines[0].startswith(">"):
        lines = lines[1:]
    seq = re.sub(r"[\s\d*]", "", "".join(lines)).upper()
    if not seq:
        raise ValueError("The sequence is empty.")
    if not VALID_AA.match(seq):
        bad = sorted(set(re.sub(r"[ACDEFGHIKLMNPQRSTVWYXBZUO]", "", seq)))
        raise ValueError(f"Not an amino-acid sequence: unexpected characters {' '.join(bad)}")
    return seq


def seq_hash(seq: str) -> int:
    """64-bit fingerprint of a sequence (scripts/build_seq_hashes.py stores one per FAISS row)."""
    return int.from_bytes(hashlib.blake2b(seq.encode(), digest_size=8).digest(), "little", signed=True)


class Retriever:
    def __init__(self):
        self._lock = threading.Lock()
        self.ready = False
        self.error = None
        self.finetuned = False
        self.seq_hashes = None

    def load(self):
        try:
            log.info("Loading FAISS index %s", settings.faiss_index)
            self.index = faiss.read_index(settings.faiss_index)
            with open(settings.faiss_ids, encoding="utf-8") as f:
                self.ids = json.load(f)
            if self.index.ntotal != len(self.ids):
                raise ValueError(
                    f"FAISS index has {self.index.ntotal} vectors but ids.json has {len(self.ids)} IDs")

            log.info("Loading encoder %s", settings.esm_model)
            self.tokenizer = AutoTokenizer.from_pretrained(settings.esm_model)
            self.model = AutoModel.from_pretrained(settings.esm_model)
            if settings.encoder_checkpoint:
                self._load_checkpoint(settings.encoder_checkpoint)
                self.finetuned = True
            else:
                log.warning("ENCODER_CHECKPOINT not set: using the PRETRAINED encoder")
            self.model.eval()
            torch.set_num_threads(max(1, torch.get_num_threads()))

            dim = self.model.config.hidden_size
            if dim != self.index.d:
                raise ValueError(f"Encoder dimension {dim} does not match FAISS index dimension {self.index.d}")
            self._load_seq_hashes()
            self.ready = True
        except Exception as e:  # surfaced on /api/health and in the UI
            self.error = f"{type(e).__name__}: {e}"
            log.exception("Retriever failed to load")

    def _load_seq_hashes(self):
        """Optional: without the file, "Skip exact matches" is unavailable but search still works."""
        path = Path(settings.seq_hashes or Path(settings.faiss_ids).with_name("seq_hashes.npy"))
        if not path.is_file():
            log.warning("No %s: run scripts/build_seq_hashes.py to enable 'Skip exact matches'", path)
            return
        hashes = np.load(path)
        if len(hashes) != len(self.ids):
            log.warning("%s has %d rows but ids.json has %d IDs; ignoring it", path, len(hashes), len(self.ids))
            return
        self.seq_hashes = hashes

    def identical(self, seq: str) -> set[int] | None:
        """FAISS rows whose Swiss-Prot sequence is identical to seq (None if unknown)."""
        if self.seq_hashes is None:
            return None
        return set(np.flatnonzero(self.seq_hashes == seq_hash(seq)).tolist())

    def _load_checkpoint(self, path):
        """Same key handling as search_vector_db.load_finetuned_model."""
        data = torch.load(path, map_location="cpu", weights_only=False)
        state = data
        if isinstance(data, dict):
            for key in ("model_state_dict", "state_dict", "encoder_state_dict", "model", "encoder"):
                if isinstance(data.get(key), dict):
                    state = data[key]
                    break
        state = {k.removeprefix("module."): v for k, v in state.items()}
        # Checkpoints saved from a wrapper module may prefix encoder keys (e.g. "encoder.")
        own = set(self.model.state_dict())
        if not own & set(state):
            for prefix in ("encoder.", "esm.", "model.", "base_model."):
                stripped = {k.removeprefix(prefix): v for k, v in state.items() if k.startswith(prefix)}
                if own & set(stripped):
                    state = stripped
                    break
        result = self.model.load_state_dict(state, strict=False)
        # Fixed buffers recomputed from the config (older checkpoints store rotary inv_freq per layer)
        fixed = ("inv_freq", "position_ids")
        missing = [k for k in result.missing_keys if not k.endswith(fixed)]
        matched = len(own & set(state))
        log.info("Checkpoint: %d/%d encoder tensors loaded; missing learned tensors: %s",
                 matched, len(own), missing or "none")
        if missing:
            raise ValueError(
                f"Checkpoint is missing {len(missing)} learned encoder tensors - wrong file or model size? "
                f"e.g. {missing[:3]}")

    @torch.no_grad()
    def embed(self, seq: str) -> np.ndarray:
        inputs = self.tokenizer(seq, return_tensors="pt", truncation=True, max_length=settings.max_length)
        hidden = self.model(**inputs).last_hidden_state            # [1, L, H]
        mask = inputs["attention_mask"].clone()
        if settings.pooling == "exclude_special":
            mask[:, 0] = 0
            mask[0, int(inputs["attention_mask"].sum()) - 1] = 0
        m = mask.unsqueeze(-1).float()
        emb = ((hidden * m).sum(1) / m.sum(1).clamp(min=1e-9)).numpy().astype("float32")
        faiss.normalize_L2(emb)
        return emb

    def search(self, seq: str, k: int, skip: set[int] = frozenset()):
        """Top-k neighbours, leaving out the FAISS rows in skip (ranks count the kept ones)."""
        with self._lock:   # torch + faiss are fine single-threaded per request on CPU
            emb = self.embed(seq)
            scores, idx = self.index.search(emb, k + len(skip))
        kept = [(i, s) for i, s in zip(idx[0], scores[0]) if i >= 0 and i not in skip][:k]
        return [
            {"rank": r, "uniprot_id": self.ids[i], "similarity": round(float(s), 4)}
            for r, (i, s) in enumerate(kept, start=1)
        ]


retriever = Retriever()
