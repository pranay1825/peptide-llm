"""Step 5 at query time: embed the peptide with (fine-tuned) ESM-2 and search FAISS.

Pooling must match how the index was built, otherwise cosine scores are meaningless:
  all_tokens      - mean over every attended token, CLS/EOS included
                    (step5_embed_finetuned.py, which built the fine-tuned index; search_vector_db.py)
  exclude_special - mean over residues only (step3_batch_embed_gpu.py, stand-in index)
"""

import json
import logging
import re
import threading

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


class Retriever:
    def __init__(self):
        self._lock = threading.Lock()
        self.ready = False
        self.error = None
        self.finetuned = False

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
            self.ready = True
        except Exception as e:  # surfaced on /api/health and in the UI
            self.error = f"{type(e).__name__}: {e}"
            log.exception("Retriever failed to load")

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

    def search(self, seq: str, k: int):
        with self._lock:   # torch + faiss are fine single-threaded per request on CPU
            emb = self.embed(seq)
            scores, idx = self.index.search(emb, k)
        return [
            {"rank": r, "uniprot_id": self.ids[i], "similarity": round(float(s), 4)}
            for r, (i, s) in enumerate(zip(idx[0], scores[0]), start=1) if i >= 0
        ]


retriever = Retriever()
