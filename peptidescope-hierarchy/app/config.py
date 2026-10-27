"""Runtime settings, read from environment variables (and a .env file if present)."""

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

APP_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(APP_ROOT / ".env")


def _env(name, default=None):
    value = os.environ.get(name)
    return default if value in (None, "") else value


# OpenAI-compatible endpoints for the supported free LLM options.
# "local" is a llama.cpp or Ollama server running on this machine.
LLM_PRESETS = {
    "local": {"base_url": "http://localhost:8080/v1", "model": "qwen3-4b"},
    "ollama": {"base_url": "http://localhost:11434/v1", "model": "qwen3:4b"},
    "groq": {"base_url": "https://api.groq.com/openai/v1", "model": "openai/gpt-oss-120b"},
    "gemini": {"base_url": "https://generativelanguage.googleapis.com/v1beta/openai/", "model": "gemini-2.5-flash"},
    "openrouter": {"base_url": "https://openrouter.ai/api/v1", "model": "meta-llama/llama-3.3-70b-instruct:free"},
    "openai": {"base_url": "https://api.openai.com/v1", "model": "gpt-5.6-luna"},
    # Hugging Face Inference Providers: billed to the HF account's monthly free credit;
    # ":cheapest" routes to the lowest-priced provider serving the model.
    "huggingface": {"base_url": "https://router.huggingface.co/v1", "model": "openai/gpt-oss-120b:cheapest"},
}


@dataclass
class Settings:
    # --- Encoder + vector index (step 5 outputs from the HPC cluster) ---
    esm_model: str = _env("ESM_MODEL", "facebook/esm2_t12_35M_UR50D")
    encoder_checkpoint: str | None = _env("ENCODER_CHECKPOINT")          # best_finetuned_encoder.pt
    faiss_index: str = _env("FAISS_INDEX", str(APP_ROOT / "data/vector_db/swissprot_finetuned.faiss"))
    faiss_ids: str = _env("FAISS_IDS", str(APP_ROOT / "data/vector_db/ids.json"))
    # Sequence fingerprints aligned with ids.json (scripts/build_seq_hashes.py), used by
    # "Skip exact matches"; default: seq_hashes.npy next to FAISS_IDS
    seq_hashes: str | None = _env("SEQ_HASHES")
    # "all_tokens" matches step5_embed_finetuned.py, which built the fine-tuned index (CLS/EOS included);
    # "exclude_special" matches step3 and the pretrained stand-in index (scripts/build_dev_index.py)
    pooling: str = _env("POOLING", "all_tokens")
    max_length: int = int(_env("MAX_LENGTH", "1024"))
    top_k: int = int(_env("TOP_K", "10"))

    # --- Knowledge graph: "neo4j" (server) or "sqlite" (one file, scripts/build_kg_sqlite.py) ---
    kg_backend: str = _env("KG_BACKEND", "neo4j")
    kg_sqlite: str = _env("KG_SQLITE", str(APP_ROOT / "data/kg.sqlite"))
    # Graph layers (app/layers.py): protein -> GO -> protein -> GO outward from the neighbours. MAX_LAYERS counts the
    # GO layers (1 = the neighbours' own terms only); each layer counts LAYER_DECAY times the one before; terms on
    # more than LAYER_TERM_CAP proteins are too vague to follow; each layer follows its LAYER_FOLLOW strongest terms
    # and keeps LAYER_PROTEINS proteins
    max_layers: int = int(_env("MAX_LAYERS", "4"))
    layer_decay: float = float(_env("LAYER_DECAY", "0.5"))
    layer_term_cap: int = int(_env("LAYER_TERM_CAP", "5000"))
    layer_follow: int = int(_env("LAYER_FOLLOW", "100"))
    layer_proteins: int = int(_env("LAYER_PROTEINS", "300"))
    # of the MAX_PUBMED_RECORDS papers, up to LAYER_PAPERS go to the GO terms the layers add (first reached beyond layer 1)
    layer_papers: int = int(_env("LAYER_PAPERS", "4"))
    # and, for each layer beyond the first, up to LAYER_EXTRA_PAPERS more papers for the terms it adds are listed
    # (KG papers and Literature tabs), not sent to the LLM
    layer_extra_papers: int = int(_env("LAYER_EXTRA_PAPERS", "6"))
    # KEGG layer (KO groups + pathways), local use only: KEGG data may not be redistributed, so it is a
    # separate file (scripts/build_kegg_sqlite.py) that the SQLite backend attaches when present
    kegg_sqlite: str = _env("KEGG_SQLITE", str(APP_ROOT / "data/kegg.sqlite"))
    neo4j_uri: str = _env("NEO4J_URI", "neo4j://localhost:7687")
    neo4j_user: str = _env("NEO4J_USER", "neo4j")
    neo4j_password: str = _env("NEO4J_PASSWORD", "kgpassword123")

    # --- Literature (step 6) ---
    ncbi_email: str = _env("NCBI_EMAIL", "")
    ncbi_api_key: str | None = _env("NCBI_API_KEY")
    max_pubmed_records: int = int(_env("MAX_PUBMED_RECORDS", "12"))
    max_abstract_chars: int = int(_env("MAX_ABSTRACT_CHARS", "3500"))
    cache_db: str = _env("CACHE_DB", str(APP_ROOT / "data/cache.sqlite"))
    # Literature tab (app/search.py): Semantic Scholar rate-limits requests without a key (free, from
    # semanticscholar.org/product/api); results per source, and how long a search stays cached
    s2_api_key: str | None = _env("S2_API_KEY")
    search_per_source: int = int(_env("SEARCH_PER_SOURCE", "15"))
    search_cache_hours: float = float(_env("SEARCH_CACHE_HOURS", "24"))

    # --- LLM (step 9) ---
    llm_provider: str = _env("LLM_PROVIDER", "local")
    llm_base_url: str | None = _env("LLM_BASE_URL")
    llm_model: str | None = _env("LLM_MODEL")
    # the huggingface provider falls back to HF_TOKEN (a Space secret) when no separate key is set
    llm_api_key: str = _env("LLM_API_KEY") or (_env("HF_TOKEN") if _env("LLM_PROVIDER") == "huggingface"
                                                else None) or "not-needed"
    llm_max_tokens: int = int(_env("LLM_MAX_TOKENS", "1800"))
    # largest request the provider accepts, prompt + answer (Groq's free tier: 8,000 tokens a minute; a local
    # llama.cpp server: its context, 8,192); a longer evidence prompt gets shorter abstracts (pipeline.fit_prompt)
    llm_token_limit: int = int(_env("LLM_TOKEN_LIMIT", "8000"))
    llm_temperature: float = float(_env("LLM_TEMPERATURE", "0.2"))

    # --- Access control ---
    auth_enabled: bool = _env("AUTH_ENABLED", "true").lower() == "true"
    users_file: str = _env("USERS_FILE", str(APP_ROOT / "data/users.json"))
    secret_key: str = _env("SECRET_KEY", "change-me-in-.env")
    session_hours: int = int(_env("SESSION_HOURS", "72"))
    queries_per_hour: int = int(_env("QUERIES_PER_HOUR", "30"))
    # true when served over HTTPS inside an iframe (Hugging Face Spaces); needs HTTPS
    cookie_cross_site: bool = _env("COOKIE_CROSS_SITE", "false").lower() == "true"

    extra: dict = field(default_factory=dict)

    @property
    def llm(self):
        preset = LLM_PRESETS.get(self.llm_provider, LLM_PRESETS["local"])
        return {
            "provider": self.llm_provider,
            "base_url": self.llm_base_url or preset["base_url"],
            "model": self.llm_model or preset["model"],
        }


settings = Settings()
