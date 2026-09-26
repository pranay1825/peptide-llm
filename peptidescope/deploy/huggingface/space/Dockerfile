# PeptideScope on a Hugging Face Space (Docker SDK, free CPU hardware).
#
# This public Space holds only this Dockerfile and README.md. The app code and the model
# files come from a private Hugging Face repo (PRIVATE_REPO), downloaded at build time
# with the HF_TOKEN secret, so neither is visible on the Space's Files tab.
# deploy/huggingface/push_space.py uploads everything and sets the variables and secrets.
FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.12 /uv /usr/local/bin/uv

RUN useradd -m -u 1000 user
USER user
ENV HOME=/home/user \
    PATH=/home/user/venv/bin:/home/user/.local/bin:$PATH \
    UV_PROJECT_ENVIRONMENT=/home/user/venv UV_LINK_MODE=copy UV_COMPILE_BYTECODE=1 \
    HF_HOME=/home/user/hf PYTHONUNBUFFERED=1
WORKDIR /home/user/bundle
RUN pip install --user --no-cache-dir "huggingface_hub>=1.0"

# Space variables (build args). *_REV changes whenever push_space.py uploads new files,
# which also makes Docker re-run the download step below it instead of reusing its cache.
# CODE_REV is declared after the model download, so a code-only change reuses the cached models layer.
ARG PRIVATE_REPO
ARG MODELS_REV=main

# 1. Models: fine-tuned encoder, FAISS index + ids, knowledge graph (SQLite), ~1.3 GB
RUN --mount=type=secret,id=HF_TOKEN,mode=0444,required=true \
    HF_TOKEN=$(cat /run/secrets/HF_TOKEN) python -c "from huggingface_hub import snapshot_download as d; \
d('$PRIVATE_REPO', revision='$MODELS_REV', allow_patterns=['models/*'], local_dir='.')"

ARG CODE_REV=main
# 2. App code, its locked dependencies, and the public ESM-2 base model
RUN --mount=type=secret,id=HF_TOKEN,mode=0444,required=true \
    HF_TOKEN=$(cat /run/secrets/HF_TOKEN) python -c "from huggingface_hub import snapshot_download as d; \
d('$PRIVATE_REPO', revision='$CODE_REV', allow_patterns=['code/*'], local_dir='.')" \
 && cd code && uv sync --frozen --no-install-project --no-dev \
 && python -c "from transformers import AutoModel, AutoTokenizer as T; \
m = 'facebook/esm2_t12_35M_UR50D'; T.from_pretrained(m); AutoModel.from_pretrained(m)"

WORKDIR /home/user/bundle/code
ENV KG_BACKEND=sqlite \
    KG_SQLITE=/home/user/bundle/models/kg.sqlite \
    ENCODER_CHECKPOINT=/home/user/bundle/models/best_finetuned_encoder.pt \
    FAISS_INDEX=/home/user/bundle/models/vector_db/swissprot_finetuned.faiss \
    FAISS_IDS=/home/user/bundle/models/vector_db/ids.json \
    POOLING=all_tokens \
    LLM_PROVIDER=groq \
    COOKIE_CROSS_SITE=true \
    MAX_PUBMED_RECORDS=6 MAX_ABSTRACT_CHARS=1200 \
    PORT=7860
EXPOSE 7860
CMD ["sh", "start.sh"]
