# PeptideScope

A web app that annotates the likely function of a peptide sequence and shows the evidence behind every claim. It runs the query-time half of the peptide RAG pipeline:

```
sequence ─► fine-tuned ESM-2 embedding ─► FAISS top-k Swiss-Prot neighbours
        ─► knowledge graph (Neo4j or SQLite): GO terms ranked by support
        ─► UniProt records + PubMed abstracts (curated citations)
        ─► LLM writes the six-part, evidence-only annotation (streamed)
```

The prompt, the ranking rule (support = number of neighbours carrying the term, ties broken by max cosine, then GO ID) and the six-part answer structure are the same as steps 8–9 of the pipeline. Follow-up questions are answered only from the same evidence.

## Components

| Part | Default | Notes |
|---|---|---|
| Encoder | `facebook/esm2_t12_35M_UR50D` + `best_finetuned_encoder.pt` | Step 4 on the HPC cluster (epoch 10, val loss 0.00160) |
| Vector index | `swissprot_finetuned.faiss` + `ids.json` | Step 5; 572,819 × 480 IndexFlatIP over L2-normalised embeddings |
| Knowledge graph | Neo4j 5 (or the same graph as one 58 MB SQLite file), 575,503 proteins, 28,507 GO terms, 3.37M edges | See the `global-knowledge-graph` repo |
| LLM | Qwen3 4B (Q4_K_M) served by llama.cpp on the CPU | Free and local; switchable to free APIs |

### Pooling must match the index

`POOLING=all_tokens` (default) averages over every attended token, CLS/EOS included, exactly as `step5_embed_finetuned.py` did when it built the fine-tuned index (and as `search_vector_db.py` queries it). `POOLING=exclude_special` masks CLS/EOS out, as step 3 did; use it only with the pretrained stand-in index from `scripts/build_dev_index.py`.

## Run on this PC

**Windows:** double-click `Start PeptideScope.bat` (only on this PC) or `Start PeptideScope online.bat` (also at the public link, see below). It starts the web app, plus Neo4j and the local LLM when `.env` uses them (`KG_BACKEND=neo4j`, `LLM_PROVIDER=local`; currently it uses SQLite and Groq), and opens http://localhost:8000 when ready (the encoder and 1.1 GB index take about 30 s to load). Keep its window open while you use the app. `Stop PeptideScope.bat` stops the app and the LLM; Neo4j keeps running until you use `neo4j_docker\2_stop.bat`.

**WSL:**

```bash
cd /mnt/c/Users/prana/Documents/LLM/peptide-rag-app
./run_local.sh     # start (prints "already running" if it is)
./stop_local.sh    # stop the web app and LLM
```

`.env` already points at the fine-tuned files in `Server_files/Peptide_llm`. The first start created an `admin` account.

## Accounts

Accounts live in `data/users.json` as bcrypt hashes. Don't edit that file by hand; use the launchers or the script. Double-click `Add user.bat` to create an account (it prints a random password once) or `Change password.bat` to set a new one (type it twice, or press Enter for a random one). From WSL:

```bash
export UV_PROJECT_ENVIRONMENT=~/.venvs/peptide-rag
uv run python scripts/manage_users.py add alice --name "Alice Smith"      # prints a password once
uv run python scripts/manage_users.py add bob --admin
uv run python scripts/manage_users.py passwd admin                        # change a password
uv run python scripts/manage_users.py list
uv run python scripts/manage_users.py remove alice
```

Members see their own saved runs; admins see all. Each member can run `QUERIES_PER_HOUR` annotations per hour (default 30).

There is no rename command: to use your own username, add yourself with `--admin`, sign in with the new account, then `remove admin`. If `data/users.json` is ever empty, the next start creates a fresh `admin` and prints its password. `AUTH_ENABLED=false` in `.env` turns sign-in off entirely (only sensible while the app is private to this PC).

## Choosing the LLM (all free options)

Set `LLM_PROVIDER` in `.env`:

| Provider | Setup | Trade-off |
|---|---|---|
| `local` (default) | nothing, `run_local.sh` starts llama.cpp | Private, unlimited, one request at a time; 3–4 min per full annotation on this CPU, about 1 min per follow-up |
| `ollama` | `ollama pull qwen3:4b` | Same as above if you prefer Ollama |
| `groq` | free key at console.groq.com → `LLM_API_KEY` | Seconds per answer; default model `openai/gpt-oss-120b`. Free tier: 8k tokens/min (about one annotation a minute) and 200k tokens/day (about 35 annotations); sequences leave the machine |
| `gemini` | free key at aistudio.google.com → `LLM_API_KEY` | Fast; free-tier data may be used by Google |
| `openrouter` | free key at openrouter.ai → `LLM_API_KEY` | Several `:free` models; rate-limited |

Override the model with `LLM_MODEL=` if a provider renames or retires its free models.

## Performance on this PC (Core Ultra 5 225H, WSL)

- Retrieval, knowledge graph and literature: about 4 s per query.
- LLM (Qwen3 4B, 8 threads): reads the ~3.5–4k-token evidence prompt at 30–57 tokens/s and writes at 8–9 tokens/s. Follow-ups reuse the cached prompt.
- Threads: 8 is fastest (benchmark: 15 tokens/s at 8 threads, 8 at 12, under 1 at 14). The 225H mixes 4 performance, 8 efficiency and 2 low-power cores, and using all 14 stalls every token. Override with `LLAMA_THREADS`.
- Memory is the limit. WSL gets half of the 16 GB by default (7.7 GB); the LLM (~4 GB), the FAISS index and encoder (~1.5 GB) and Neo4j fit, but only just. When WSL runs out, generation collapses to under 1 token/s. More headroom: create `C:\Users\prana\.wslconfig` with

  ```ini
  [wsl2]
  memory=10GB
  swap=8GB
  ```

  then run `wsl --shutdown` from PowerShell and start again.

## Knowledge graph without Neo4j

`scripts/build_kg_sqlite.py` turns the Neo4j import CSVs into one read-only SQLite file (105 MB with the term index the explorer uses, built in about 15 s). Set `KG_BACKEND=sqlite` and `KG_SQLITE=<path>` to use it instead of the Neo4j server. On 300 random 10-protein queries it returned the same GO terms, supports and order as Neo4j, in 0.5 ms instead of 4 ms.

```bash
uv run python scripts/build_kg_sqlite.py ../knowledge_graph_global/neo4j_import ~/peptide_models/kg.sqlite
```

## Knowledge-graph explorer

**Knowledge graph** in the top bar browses the whole global graph the annotations use (575,503 proteins, 28,507 GO terms, 3.37M links), on either backend and without Neo4j Browser:

- **Overview:** graph-wide counts and the most used terms per aspect.
- **Search:** UniProt accession (prefix), GO ID, or words from a GO term name. Protein names are not in the graph, so they cannot be searched.
- **Protein page:** its GO terms, most specific first, and the proteins sharing the most of its specific terms (terms on at most 5,000 proteins), with the UniProt name, organism and function.
- **GO term page:** its proteins, 50 per page with UniProt names, and the terms most often annotated together with it, ranked by Jaccard overlap. For terms on more than 5,000 proteins the overlap is estimated from the first 5,000 by accession.
- Each page draws the one-hop neighbourhood; clicking a node moves there. Pages have their own links (`#kg/protein/P69905`, `#kg/go/GO:0042742`), and the GO and Neighbours tables of an annotation link into the explorer ("graph").

Queries take under 0.1 s on SQLite; UniProt names add 1–4 s the first time a page is opened, then come from the cache. Both backends return identical results on the test set of searches, proteins and terms. The SQLite file needs the `has_go_term_by_term` index, which `build_kg_sqlite.py` now creates; with an older `kg.sqlite`, rebuild it.

## Skip exact matches

A query that is already in Swiss-Prot finds its own entry (and any entries with the identical sequence) at cosine 1.0, so its own curated GO terms get a vote. Tick **Skip exact matches** (API: `skip_exact: true`) to leave those entries out and see what the neighbours alone predict, e.g. when testing the method on known proteins. Only identical sequences are skipped; close homologs (cosine 0.99+) stay. The banner lists the skipped accessions, and saved runs remember the setting.

The check uses `seq_hashes.npy`, one 64-bit sequence fingerprint per FAISS row, next to `ids.json` (or `SEQ_HASHES=<path>`). Build it once from the step 1 download (about 15 s, 4.6 MB):

```bash
V="../Server_files/Peptide_llm/Step 5 - Vector DB (Finetuned Embeddings + FAISS)/vector_db"
uv run python scripts/build_seq_hashes.py "../Server_files/Peptide_llm/Step 1 - Data Download/swissprot_full.tsv" "$V/ids.json"
```

Without the file the app still runs, and the option reports that nothing was skipped. 88,236 of the 572,819 indexed entries share their sequence with another entry (e.g. human, chimpanzee and pygmy chimpanzee haemoglobin alpha, P69905/P69907/P69906), so one query can skip several.

## Deploying on Hugging Face Spaces (needs PRO, $9/month)

Since 2026, Docker and Gradio Spaces on the free CPU hardware require a PRO subscription (the API answers `402 Payment Required`; static Spaces stay free). Everything below is built and tested for when that is worth it.

Everything is in `deploy/huggingface/`. It uses two Hugging Face repos:

| Repo | Visibility | Contents |
|---|---|---|
| `<you>/peptidescope-private` (model repo) | private | `models/` (encoder, FAISS index + ids, `kg.sqlite`, ~1.3 GB) and `code/` (this app) |
| `<you>/peptidescope` (Docker Space) | public by default | only `Dockerfile` and `README.md`; the build downloads the private repo with the `HF_TOKEN` secret |

So anyone with the link reaches the sign-in page, but nobody can browse the code or model files. The Space runs on free CPU hardware (2 vCPU, 16 GB RAM; the app uses about 2.3 GB) with Hugging Face inference (or Groq, if you add a key) as the LLM, the SQLite knowledge graph, and `COOKIE_CROSS_SITE=true` so sign-in also works inside the huggingface.co page.

**First deployment**

1. Create a Hugging Face account (huggingface.co/join) and a token with **Write** access (huggingface.co/settings/tokens). A Groq key (console.groq.com/keys) is optional: without one, answers use the HF account's free inference credit.
2. Paste the token into `deploy/huggingface/space.env` after `HF_TOKEN=` (a Groq key after `LLM_API_KEY=` is optional) (the file is a copy of `space.env.example`; Notepad is fine).
3. `uv run python deploy/huggingface/push_space.py all`: uploads models and code, creates the Space, sets its secrets and variables, and creates an `admin` account (password printed once).
4. The first build takes about 10 minutes. `push_space.py status` prints the stage and the app URL (`https://<you>-peptidescope.hf.space`).

**Later**

| Change | Command |
|---|---|
| App code | `push_space.py code` (rebuild reuses the cached model layer) |
| Accounts | `USERS_FILE=deploy/huggingface/space_users.json uv run python scripts/manage_users.py add alice`, then `push_space.py users` |
| Settings in `space.env` | `push_space.py settings` |
| Model files | `push_space.py models` |

Accounts live in the `USERS_JSON` secret (bcrypt hashes from `space_users.json`), so they survive restarts. Saved runs and the literature cache are kept in the container and are lost when the Space restarts or wakes from sleep (free Spaces sleep after 48 h without visitors; the first visit then takes about a minute). Attach a storage bucket mounted at `/data` in the Space settings to keep them. `space.env` and `space_users.json` hold secrets and are git-ignored.

**Test the Space image on this PC.** Stage the private-repo layout (`bundle/models`, `bundle/code`) and build a copy of `deploy/huggingface/space/Dockerfile` with the two download steps replaced by `COPY --chown=user bundle/... ./...`; run it with `--user 1000 -p 7860:7860` and `USERS_JSON`, `SECRET_KEY`, `LLM_API_KEY` set. This was done before the first deployment: the worked example gave the same neighbours, GO terms and papers as the local app.

## Other ways to share

**Public link from this PC (in use).** Double-click `Start PeptideScope online.bat`: it starts the app and hosts it through a Microsoft dev tunnel at **https://46x5l94n-8000.inc1.devtunnels.ms**. The link stays the same every time, and works through this network's HTTP proxy, where Cloudflare's quick tunnels cannot connect. It only works while this PC is on with both windows open; `Stop PeptideScope.bat` ends both. Visitors see a one-time Microsoft "dev tunnel" notice (click Continue), then the sign-in page. `tools/devtunnel.exe` (not in git; download from https://aka.ms/TunnelsCliDownload/win-x64) is signed in with the pranay1825 GitHub account; the tunnel (`peptidescope`, anonymous connect) expires after 30 days without use. Recreate it with:

```bat
tools\devtunnel.exe user login -g -d
tools\devtunnel.exe create peptidescope --allow-anonymous
tools\devtunnel.exe port create peptidescope -p 8000 --protocol http
```

With `LLM_PROVIDER=groq` and `KG_BACKEND=sqlite` the PC runs only the web app (~2.3 GB); a full annotation takes about 5-30 s.

**A server with Docker Compose.** Not yet tested. A VM with about 4 cores and 12 GB RAM should run everything including the local LLM (for example an Oracle Cloud Always Free Ampere instance). Copy the model files into `./models` (see the header of `docker-compose.yml`), create `.env`, then:

```bash
docker compose --profile local-llm up -d      # or without the profile when using a hosted LLM
docker compose exec app python scripts/manage_users.py add admin --admin
```

## API

| Method | Path | |
|---|---|---|
| POST | `/api/annotate` | `{sequence, question?, top_k?, skip_exact?}` → Server-Sent Events: `start`, `matches`, `go_terms`, `evidence`, `llm_start`, `token`…, `done` |
| POST | `/api/results/{id}/chat` | `{message}` → SSE follow-up answer |
| GET | `/api/results`, `/api/results/{id}`, `/api/results/{id}/prompt` | Saved runs and the exact prompt |
| GET | `/api/health` | Encoder, knowledge graph and LLM status |
| GET | `/api/kg/stats`, `/api/kg/search?q=`, `/api/kg/protein/{accession}`, `/api/kg/go/{go_id}?offset=` | Knowledge-graph explorer |

## Verified

- The worked example `MKTLLLTLVVVTIVCLDLGY` reproduces the documented step 5–8 results: the same 10 neighbours at cosine 0.900 → 0.755, GO:0012501 with support 3 (IMP:EcoCyc), and the same three E. coli K-12 papers.
- Magainin 2 (`GIGKFLHSAKKFGKAFVGEIMNS`) retrieves ten magainins (top cosine 1.000); leading terms are extracellular region (EXP) and defense response.
- A headless browser test renders every panel (stages, GO table with evidence chips, neighbours, literature, streamed answer, graph).

## Limits of the evidence and of the model

Support counts how many retrieved neighbours carry a GO term; it is not a probability. Evidence codes matter: IMP/IDA/EXP are experimental, IEA is electronic, and "not provided" means the term is in the Swiss-Prot TSV (often keyword-derived) but has no GO cross-reference with an evidence code in the current UniProt entry.

The local 4B model stays within the supplied evidence for the main annotation but is weak at fine detail. In testing it skipped the PubMed abstracts in the six-part answer and, in one follow-up, called two keyword-derived terms experimental. Check claims against the GO and Literature tabs, or switch `LLM_PROVIDER` to a larger free model (Groq's gpt-oss-120b) for answers you will quote.
