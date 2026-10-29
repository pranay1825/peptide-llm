# PeptideScope

> **This is the hierarchy copy** (`peptide-rag-app-hierarchy`, made 2026-10-27 from `peptide-rag-app` for GO-hierarchy work). It runs on **http://localhost:8001** (`PORT=8001` in `.env`) beside the main app on 8000: start it with `Start PeptideScope hierarchy.bat` and stop it with `Stop PeptideScope hierarchy.bat`, which stops only this copy. It shares the models, index and knowledge graph in `~/peptide_models` (read-only) and the Python environment `~/.venvs/peptide-rag` with the main app; its saved runs and caches (`data/`) are its own. Its public link is https://46x5l94n-8001.inc1.devtunnels.ms, port 8001 of the main app's `peptidescope` dev tunnel, so it works while the main app's "PeptideScope public link" window is open; it is in git as `peptidescope-hierarchy/` (`peptide-llm/sync_from_workspace.sh`).

A web app that annotates the likely function of a peptide sequence and shows the evidence behind every claim. It runs the query-time half of the peptide RAG pipeline:

```
sequence ─► fine-tuned ESM-2 embedding ─► FAISS top-k Swiss-Prot neighbours
        ─► knowledge graph (Neo4j or SQLite): GO terms ranked by support,
            each with the papers its annotations cite (Paper ─SUPPORTS─► GO term);
            the GO hierarchy (is_a / part_of) adds propagated support and the consensus terms
        ─► PubMed abstracts of those papers, chosen per GO term; UniProt records for names/function
        ─► LLM writes the six-part, evidence-only annotation (streamed)
```

The prompt, the ranking rule (support = number of neighbours carrying the term, ties broken by max cosine, then GO ID) and the six-part answer structure are the same as steps 8–9 of the pipeline. Follow-up questions are answered only from the same evidence.

## Components

| Part | Default | Notes |
|---|---|---|
| Encoder | `facebook/esm2_t12_35M_UR50D` + `best_finetuned_encoder.pt` | Step 4 on the HPC cluster (epoch 10, val loss 0.00160) |
| Vector index | `swissprot_finetuned.faiss` + `ids.json` | Step 5; 572,819 × 480 IndexFlatIP over L2-normalised embeddings |
| Knowledge graph | Neo4j 5 (or the same graph as one 144 MB SQLite file), 575,503 proteins, 28,507 GO terms, 3.37M edges, 159,903 papers linked to the GO terms they support, and the GO hierarchy (51,558 parent links) | See the `global-knowledge-graph` repo |
| LLM | Qwen3 4B (Q4_K_M) served by llama.cpp on the CPU | Free and local; switchable to free APIs |

### Pooling must match the index

`POOLING=all_tokens` (default) averages over every attended token, CLS/EOS included, exactly as `step5_embed_finetuned.py` did when it built the fine-tuned index (and as `search_vector_db.py` queries it). `POOLING=exclude_special` masks CLS/EOS out, as step 3 did; use it only with the pretrained stand-in index from `scripts/build_dev_index.py`.

## Run on this PC

**Windows:** double-click `Start PeptideScope.bat` (only on this PC) or `Start PeptideScope online.bat` (also at the public link, see below). It starts the web app, plus Neo4j and the local LLM when `.env` uses them (`KG_BACKEND=neo4j`, `LLM_PROVIDER=local`; currently it uses SQLite and Groq), and opens http://localhost:8000 when ready (the encoder and 1.1 GB index take about 30 s to load). Keep its window open while you use the app. `Stop PeptideScope.bat` stops the app and the LLM; Neo4j keeps running until you use `knowledge_graph_global\neo4j_docker\2_stop.bat`.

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

Members see their own saved runs; admins see all. Each member can make `QUERIES_PER_HOUR` model requests per hour (default 30): annotations, continued answers and follow-up questions together, since each one sends the whole evidence prompt to the LLM. Admins have no limit. Sign-in is throttled: after 5 wrong passwords for one username within 15 minutes, or 30 from one address, sign-in is refused until the oldest of those failures is 15 minutes old (visitors coming through the dev tunnel may share one address).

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

## Literature in the knowledge graph

Papers are part of the graph, linked to the GO term they support: `(:Paper {pmid})-[:SUPPORTS {uniprot_id, evidence}]->(:GOTerm)`. UniProt records, for each GO annotation of a protein, the PubMed papers it rests on; `knowledge_graph_global/add_literature.py` turns those into `papers.csv` and `supports.csv` next to the other import CSVs. Only annotations that are already HAS_GO_TERM edges are kept. From UniProt release 2026_03: 159,903 papers and 606,364 SUPPORTS edges, which back 527,566 of the 3.37M protein–GO pairs. The other pairs rest on electronic (IEA) or curator inferences that cite no paper, so many GO terms have no papers.

At query time each ranked GO term carries the papers behind its supporting neighbours' annotations. The literature step takes them in turns, the best paper of each top term, then the second best, and so on, up to `MAX_PUBMED_RECORDS`. Within a term, experimental evidence (EXP, IDA, IPI, IMP, IGI, IEP) comes first, then high-throughput, then curator statements. Each abstract therefore arrives tied to the function it supports, and the prompt lists the linked papers under each GO term. Previously the app took the papers a neighbour's whole UniProt entry cited, which might not concern any predicted function. The graph stores only PMIDs; titles and abstracts come from PubMed and are cached for 30 days.

To rebuild the literature (about 1 minute plus a 45 MB download):

```bash
curl -o swissprot_go_evidence.json.gz \
  "https://rest.uniprot.org/uniprotkb/stream?query=reviewed:true&fields=accession,go&format=json&compressed=true"
uv run --with ijson python ../knowledge_graph_global/add_literature.py swissprot_go_evidence.json.gz
uv run python scripts/build_kg_sqlite.py ../knowledge_graph_global/neo4j_import ~/peptide_models/kg.sqlite
# Neo4j: setup_neo4j.sh imports them in a full rebuild; load_literature.cypher adds them to a running server
```

## GO hierarchy

The graph stores each protein's direct GO annotations. GO is a hierarchy, though: a protein annotated with "defense response to Gram-positive bacterium" also has "defense response to bacterium", "defense response" and every term up to the root (the true path rule). `knowledge_graph_global/add_go_hierarchy.py` turns `go-basic.obo` into graph data:

```
(:GOTerm)-[:IS_A]->(:GOTerm)   (:GOTerm)-[:PART_OF]->(:GOTerm)   (obsolete :GOTerm)-[:REPLACED_BY]->(:GOTerm)
```

That is 46,313 is_a and 5,027 part_of links, the same two relations the CAFA-style evaluation propagates over. It adds 2,620 broader terms that no protein is annotated with directly, so every term reaches its root, and each term's `propagated_count` (proteins annotated with it or a more specific term). The regulates links are left out, because regulating a process is not taking part in it. 402 annotated terms are obsolete in the GO release used, because the annotations are older than the ontology. The 218 of them that GO gives a single replacement link to it: for example, GO:0005615 obsolete extracellular space (9,731 proteins) → GO:0005576 extracellular region. The rest list only "consider" alternatives (such as obsolete unfolded protein binding) and stay unlinked.

The app loads the hierarchy into memory once (31,127 terms and 51,558 links; 0.1 s from SQLite, 2 s from Neo4j), so both backends return identical results; the step adds under 1 ms to an annotation. A graph built without the hierarchy still works, and the new columns, boxes and prompt lines then don't appear.

In an annotation:

- **The ranking is unchanged.** GO terms are still ranked by direct support, then max cosine, then GO ID, as in steps 8–9, so earlier results reproduce. Ranking by propagated support would put the broadest terms first.
- **"With more specific"** (a GO tab column; in the prompt, "Support count: 8 (10 incl. more specific terms)"): the neighbours carrying the term or any more specific term below it. For magainin 2, "defense response" goes from 8 to 10 of 10, because the other two neighbours carry "defense response to bacterium" and "defense response to fungus".
- **Consensus through the GO hierarchy** (a box above the GO table, and a short section in the prompt): the most specific terms that more than half of the neighbours found in the graph carry this way, each with its path from the root. A qualifying term is left out when a more specific qualifying term lies below it, and obsolete terms give way to their replacement. Up to 6 per aspect are shown. For insulin: positive regulation of protein secretion, glucose homeostasis, glucose metabolic process, cellular response to oxygen-containing compound (6 neighbours directly, 10 counting more specific terms), hormone activity, insulin receptor binding (6/10) and extracellular region (10/10: one neighbour directly, nine through obsolete extracellular space).
- **Evidence graph:** dashed arrows join a shown GO term to a broader term that is also shown.
- **Explorer:** a GO term page shows its path from the root, its parents and children (with the link type and protein counts) and "N proteins including more specific terms", and draws parents and children in the neighbourhood. Broader terms with no direct annotation have pages too (GO:0008150 biological_process: 470,469 proteins including more specific terms).

Caveats:

- The consensus measures agreement, not confidence. When the neighbours are unrelated it falls back to broad terms: across 300 sets of 10 random Swiss-Prot proteins it found 3.5 consensus terms on average, mostly generic ones. The path shows how general a term is.
- The evaluation propagates over the same links, but it scores a broader term by the highest support among its descendants. The app counts the distinct neighbours carrying the term or a descendant, which is never lower.
- The prompt section is kept short (about 1,300 characters for insulin). Groq's free tier caps a request at 8,000 tokens, including the 1,800 reserved for the answer. A first, longer version pushed insulin (with KEGG) to 8,171 tokens; the current one keeps it under the limit. Since the KofamScan predictions, rich queries can still run over, so the pipeline now checks the size (`fit_prompt`): when the prompt plus `LLM_MAX_TOKENS` would exceed `LLM_TOKEN_LIMIT` (default 8000, at about 3.3 characters a token), abstracts are cut shorter, then fewer GO terms are listed (down to 12), then the lowest-priority papers are left out. The KEGG section lists each pathway's supporting proteins only through its KO groups. Insulin now fits (abstracts 300 characters, 18 GO terms). Raise `LLM_TOKEN_LIMIT` for a provider with a larger limit.
- An answer that runs into `LLM_MAX_TOKENS` is saved as cut off, and the app shows **Continue answer** under it (also when the run is reopened from history). Continuing sends the evidence prompt, the answer so far and an instruction to carry on (`CONTINUE_RULES`) within the same `LLM_TOKEN_LIMIT`. The answer is first trimmed back to its last complete line, so the model restarts on a clean line or table row. Each continuation keeps 1,000 tokens for its reply. When the whole answer no longer fits, only its end is sent, with the headings already written, so finished sections are not repeated. A continuation that restarts the current section from its heading replaces the cut-off part. The result is appended to the saved answer and can be continued again if it is cut off too. Tested on insulin and IL-6, with the first answer capped at 500–700 tokens: one continuation completed all six sections, each exactly once.
- Follow-up questions go to the model with the evidence prompt, the annotation, the last two exchanges and the question, within the same `LLM_TOKEN_LIMIT`, keeping 700 tokens for the reply. A full evidence prompt (about 5,500 tokens) beside a long annotation (about 1,700) left too little room: counted with the gpt-oss tokenizer, the follow-ups of about one run in five went over Groq's 8,000 and were refused. Now, when it would not fit, the older exchange is left out first, then the middle of the annotation: its opening and its end (where the conclusions are) stay, joined by a note naming the sections left out, while the evidence prompt still goes whole. The last exchange is left out too only when even 1,500 characters of the annotation would not fit beside it. Across the saved runs, the largest follow-up request is now 7,780 tokens; the few runs saved before `fit_prompt`, whose evidence prompt alone nearly fills the limit, get a message instead.
- When the provider answers "rate limited" (Groq's free tier allows 8,000 tokens a minute, so a follow-up asked right after an annotation often has to wait), the app waits as long as the provider asks, up to 60 s and at most twice, and says so in the annotation, the follow-up or the **Continue answer** button meanwhile.

To rebuild (about 20 s):

```bash
python3 ../knowledge_graph_global/add_go_hierarchy.py          # writes neo4j_import/go_*.csv
uv run python scripts/build_kg_sqlite.py ../knowledge_graph_global/neo4j_import ~/peptide_models/kg.sqlite
# Neo4j: setup_neo4j.sh imports them in a full rebuild; load_go_hierarchy.cypher adds them to a running server
```

## GO definitions

Every GO term carries its definition from `go-basic.obo` (the release the graph uses, 2026-07-26): `add_go_hierarchy.py` writes it to `go_term_stats.csv`, `build_kg_sqlite.py` stores it in `go_terms.definition` and Neo4j in `GOTerm.definition`. The app loads the definitions with the GO hierarchy and shows them under each term in the GO tab (two lines, the rest on hover), under each consensus term, and in full on the explorer's GO term pages. They are not added to the LLM prompt, which has no room for them on the free Groq tier. Results saved before October 25 have none.

## KEGG pathways (on this machine only)

KEGG is linked into the graph as two more node types, reached from the proteins:

```
(:Protein)-[:IN_ORTHOLOG]->(:KO)-[:IN_PATHWAY]->(:Pathway)-[:ASSOCIATED_WITH {shared, jaccard}]->(:GOTerm)
```

A KO (KEGG Orthology group) collects genes that do the same job in different species, e.g. haemoglobin alpha P69905 → `hsa:3039` → K13822. Pathways are KEGG's species-neutral reference maps (map00010 Glycolysis / Gluconeogenesis), so proteins from any organism meet at the same node. KEGG maps nothing to GO; `ASSOCIATED_WITH` links each pathway to the 25 GO terms its proteins share most (Jaccard over proteins, at least 3 shared).

Built in October 2026: 424,300 of the 575,503 proteins (74%) have a KO, and 295,428 of them reach at least one pathway. That gives 24,195 KO nodes, 503 pathways, 424,395 Protein→KO, 44,605 KO→pathway and 12,122 pathway→GO links. Two organism codes that KEGG rejected (ebe, edh) are left out. Coverage is uneven: KEGG only holds genes of sequenced genomes, so a peptide whose neighbours come from organisms without a KEGG genome (many amphibian peptides, for example) gets little or no KEGG evidence.

**Predicted KOs.** To fill that gap, KofamScan (Step 7d: HMMER against KEGG's KOfam profiles, each with a score threshold) predicted a KO for 63,213 of the 151,203 proteins without one. All 67,201 predictions are in the graph as `IN_ORTHOLOG` links with `source: 'kofam'`, the score, the KO's threshold and the F-measure of its profile; KEGG's links stay as they were and win wherever a protein has both. 5,337 predictions come from profiles with an F-measure below 0.7 and are flagged `low_confidence`: on 10,000 proteins with known KEGG KOs, 99.4% of predictions with F ≥ 0.9 agreed with KEGG, 92.9% with 0.7–0.9 but only 59.1% below 0.7. The haemoglobins show why: the HBE profile (K13825, F 0.44) also catches β-globins, so 368 of them are predicted as HBE, all flagged. With the predictions, 487,513 proteins have a KO (85%) and 24,993 KO nodes, 45,534 KO→pathway and 491,596 Protein→KO links exist. `kegg.sqlite` is 28 MB (the one before predictions is kept as `kegg_before_kofam.sqlite`). SQLite and Neo4j return the same results on every KEGG query, predictions included.

Predicted links count towards support like KEGG's, and are marked wherever they appear: each supporting protein carries `link` (`kegg`, `predicted` or `low`), each KO and pathway how many supporting proteins reach it only through predictions (`predicted`) and only through low-confidence ones (`low_confidence`). In the **KEGG pathways** tab, predicted neighbours are dashed chips and low-confidence ones red, with *predicted* / *low confidence* tags on the KO or pathway; the prompt marks them "KOfam-predicted" and "LOW CONFIDENCE" and tells the model to treat the latter as tentative. The explorer labels them on protein, KO and pathway pages (score, threshold and F-measure on the protein page; dashed, red graph edges). Pathway → GO associations are still computed from KEGG's own links.

- **Annotations:** the neighbours' KOs and pathways are ranked by support, like GO terms (support = neighbours in the KO or pathway). A KO often sits in dozens of pathways, so ties go to the smaller, more specific pathway: for insulin, MODY, type II diabetes and insulin secretion rank above generic maps such as MAPK signalling. They appear in a **KEGG pathways** tab, and the prompt gets a KEGG section, marked as orthology-based context rather than direct evidence. Global overview maps (map01100 Metabolic pathways and the like) are left out of the ranking because they contain thousands of KOs.
- **Explorer:** KO and pathway pages (`#kg/ko/K13822`, `#kg/pathway/map00010`) with their proteins, KOs, pathways and associated GO terms; a KEGG section on protein pages; associated pathways on GO term pages; search by KO, map ID or pathway name; and a **Pathways** overlay on the map (purple diamonds).

**Local use only.** KEGG data is free for academic use through its REST API but may not be redistributed. The downloads (`~/peptide_models/kegg/`), the CSVs (`knowledge_graph_global/kegg_import/`) and `kegg.sqlite` stay on this PC: they are kept out of `kg.sqlite` (a public release asset), the GitHub repository and the Hugging Face Space. The SQLite backend attaches `KEGG_SQLITE` (default `data/kegg.sqlite`) when the file exists; without it the app works as before and the KEGG tab, sections and overlay do not appear.

To rebuild (about 45 minutes, almost all of it one KEGG REST call per organism, three at a time; re-runs reuse the downloads):

```bash
python3 ../knowledge_graph_global/add_kegg.py            # downloads into ~/peptide_models/kegg, writes kegg_import/
python3 ../knowledge_graph_global/add_kofam_predictions.py   # the KofamScan predictions (Step 7d), writes kegg_import/kofam_*.csv
uv run python scripts/build_kegg_sqlite.py ../knowledge_graph_global/kegg_import ~/peptide_models/kegg.sqlite
# .env: KEGG_SQLITE=/home/<you>/peptide_models/kegg.sqlite
# Neo4j: setup_neo4j.sh imports kegg_import/ in a full rebuild; load_kegg.cypher, then load_kofam_predictions.cypher,
#        add it to a running server
```

## Knowledge graph without Neo4j

`scripts/build_kg_sqlite.py` turns the Neo4j import CSVs into one read-only SQLite file (144 MB with the literature, the GO hierarchy and the explorer's indexes, built in about 15 s). Set `KG_BACKEND=sqlite` and `KG_SQLITE=<path>` to use it instead of the Neo4j server. On 300 random 10-protein queries it returned the same GO terms, supports and order as Neo4j, in 0.5 ms instead of 4 ms.

```bash
uv run python scripts/build_kg_sqlite.py ../knowledge_graph_global/neo4j_import ~/peptide_models/kg.sqlite
```

## Knowledge-graph explorer

**Knowledge graph** in the top bar browses the whole global graph the annotations use (575,503 proteins, 28,507 GO terms, 3.37M links), on either backend and without Neo4j Browser:

- **Overview:** graph-wide counts, the most used terms per aspect, and a **map of the whole graph**: the 100, 150 or 300 most used GO terms (all aspects or one), sized by protein count and joined by shared proteins. Links are ranked by Jaccard overlap and the strongest (about three per term) are drawn, so functional neighbourhoods such as translation/ribosome or transcription/DNA binding form visible clusters. The 150 most used terms carry 45% of all protein → GO links. Zoom, pan, and click a term to open it. Each map is computed once (1–6 s) and cached; the default one is built when the app starts.
- **Search:** UniProt accession (prefix), GO ID, words from a GO term name, a paper as PMID 123, and (with KEGG) a KO, map ID or pathway name. Protein names are not in the graph, so they cannot be searched.
- **Protein page:** its GO terms, most specific first, with the papers behind each annotation, and the proteins sharing the most of its specific terms (terms on at most 5,000 proteins), with the UniProt name, organism and function.
- **GO term page:** its path from the root, its parents and children in the GO hierarchy, its proteins (50 per page with UniProt names), the papers supporting it (the 50 newest, with titles), and the terms most often annotated together with it, ranked by Jaccard overlap. For terms on more than 5,000 proteins the overlap is estimated from the first 5,000 by accession.
- **Paper page** (search `PMID 19740759`): the paper's title and abstract and the GO annotations it supports, by term and protein.
- Each page draws the one-hop neighbourhood; clicking a node moves there. Pages have their own links (`#kg/protein/P69905`, `#kg/go/GO:0042742`, `#kg/paper/19740759`), and the GO and Neighbours tables of an annotation link into the explorer ("graph").

Queries take under 0.1 s on SQLite; UniProt names add 1–4 s the first time a page is opened, then come from the cache. Both backends return identical results on the test set of searches, proteins and terms. The SQLite file needs the `has_go_term_by_term` index, which `build_kg_sqlite.py` now creates; with an older `kg.sqlite`, rebuild it.

## Graph layers (this copy): protein → GO → protein → GO → protein → GO → protein → GO

GO terms are scored over four layers of the knowledge graph, walking outward from the query's FAISS neighbours (`app/layers.py`, run after the knowledge-graph query in `pipeline.annotate`):

- **Layer 1**: the neighbours' own GO terms, each counted once per neighbour carrying it (the support the main app ranks by).
- **Layers 2, 3, 4**: each layer follows the previous layer's `LAYER_FOLLOW` (100) strongest terms to the *other* Swiss-Prot proteins annotated with them, the term's score split evenly over those proteins (score ÷ the term's protein count), so a term on 20 proteins passes a lot to each and one on 50,000 almost nothing; terms on more than `LAYER_TERM_CAP` (5,000) proteins are not followed. The `LAYER_PROTEINS` (300) proteins with the largest shares make up the layer (proteins of earlier layers are not counted again), their weights scaled to add up to the number of neighbours, and their GO terms are counted with those weights. Beyond layer 1 a term's support is also scaled by its specificity: in full up to 100 proteins, falling with the logarithm of the protein count to nothing at `LAYER_TERM_CAP`, so vague terms (plasma membrane, extracellular space) gain nothing there.
- **Weights per layer**: `LAYER_DECAY` (0.5): 1, 0.5, 0.25, 0.125. `MAX_LAYERS` (4) counts the GO layers.
- **Weighted support** = Σ `LAYER_DECAY`^(layer − 1) × the term's support in that layer. All terms, including ones first reached in a later layer, are ranked by it in the GO tab, the prompt and the evidence graph.

On two saved runs the four layers take about 0.5 s per annotation on SQLite. For insulin the layer-2 proteins are other insulins (Insulin-2 of rat, P01323, …); specific terms gain (insulin receptor binding, 124 proteins: +3.3 at layer 2) while vague ones gain nothing (extracellular space, 9,731 proteins), and positive regulation of protein secretion moves to the top. Layers 3 and 4 drift toward broader biology (neuron projection maintenance, behaviour) but count ×0.25 and ×0.125, so the top of the ranking stays with layers 1 and 2. For the 30-residue peptide with distant neighbours, secretory granule lumen rises to second (2 neighbours + 4.9 at layer 2) and terms first reached at layer 2 (mast cell degranulation, positive regulation of cAMP/PKA signalling) appear lower down. The prompt gives each term's support per layer and tells the model to treat terms supported only beyond layer 1 as hypotheses.

**Literature for the added terms.** A term first reached at layer k gets the papers the knowledge graph links to its annotation on that layer's proteins (Paper → SUPPORTS → GO term, for that protein), marked with the layer. Of the `MAX_PUBMED_RECORDS` papers, up to `LAYER_PAPERS` (4), and at most a third, go to these added terms, after the neighbours' papers, so they are not crowded out (insulin with 6 papers: 4 for the neighbours' terms, 2 for added terms, e.g. an IGF-2 paper behind *insulin-like growth factor receptor signalling* on P09535). Each further layer then gets up to `LAYER_EXTRA_PAPERS` (6) more papers of its own, chosen from the terms it first reaches, listed in the KG papers and Literature tabs and tagged "not sent to the model" (the prompt is already full under Groq's 8,000-token cap). With 4 layers the hierarchy app shows up to 24 knowledge-graph papers where the main app shows 6 (insulin: 4 for the neighbours' terms, then 9, 5 and 6 under layers 2-4). The KG papers tab groups them by layer. In the GO tab, a term's "N papers" opens every paper the knowledge graph links to that term (up to 12, with title, PMID and the protein and evidence code behind it; titles come from `GET /api/papers?pmids=`). The prompt names such a paper's protein as "a layer-k protein, not a neighbour"; the KG papers tab tags the paper "layer 2" and the protein "layer-2 protein"; the Literature tab says the paper is behind a GO term the layers add.

In the app: a **Graph layers** panel above the GO table (each layer's strongest proteins with their weights), **Weighted support** and **Layer 1–4** columns, a "layer k" tag on terms no neighbour carries (their chips are the layer proteins, dashed). The **evidence graph** draws the layers as columns, left to right: query, neighbours, layer-1 GO terms, then for each further layer its strongest proteins (reached through the previous column's terms) and the GO terms they add; each layer lighter, its links dashed, the column titles above. The graph keeps about 190 px a column and scrolls sideways for layers 3 and 4. Runs saved before the layers show plain support and the old force-directed graph.

## Literature tab (live search, outside the knowledge graph)

The **Literature** tab, after Prompt, lists the run's knowledge-graph papers (the **KG papers** tab: the papers behind its top GO terms, tagged "Knowledge graph" with the terms each supports) first, then searches the published literature directly. It runs when the tab is opened for a finished run (`app/search.py`, `GET /api/results/{id}/literature?q=`). A keyword search rarely finds the KG papers by itself (none of insulin's six were in its top results), which is why they are added:

| Source | How it is searched |
|---|---|
| PubMed | NCBI E-utilities, best-match order; titles, authors and abstracts from the same cached efetch as the evidence |
| bioRxiv and medRxiv | Europe PMC, titles and abstracts of the two servers' preprints (their own API has no keyword search); OpenAlex, filtered to the two servers, when Europe PMC is unavailable |
| Semantic Scholar | Graph API keyword search (`/graph/v1/paper/search`). It limits requests without a key: set `S2_API_KEY` (free) for reliable results; without one the tab says when it is busy and shows the other sources |
| OpenAlex | Works in its Life Sciences and Health Sciences domains: journals outside PubMed, conference papers, arXiv |

- **Default query:** what the sequence is, from the protein names its five closest neighbours share (`Insulin`, `"Magainin"`), with gene symbols only when no name is usable (short symbols are ambiguous elsewhere: `INS` also means inertial navigation), plus the question's own keywords. The default question and words about the answer itself ("give a bigger answer") add none. The query is built automatically; the tab has no search box.
- **Results:** up to `SEARCH_PER_SOURCE` (15) per source, merged into one list: the same DOI, PMID or title is one paper, tagged with every source that has it, in relevance order (each source's first hit, then each one's second). Filter by source, sort by relevance, year or citations, open abstracts, and follow the link to the full search on each site. A search takes about 5 s and is cached for `SEARCH_CACHE_HOURS` (24). Rate limits and server errors (429, 5xx) are retried with exponential backoff: about 1, 2 and 4 s plus random jitter, or the server's Retry-After, at most 4 tries.
- The annotation does not use these papers; the LLM sees only the knowledge-graph evidence.

## Skip exact matches

A query that is already in Swiss-Prot finds its own entry (and any entries with the identical sequence) at cosine 1.0, so its own curated GO terms get a vote. Tick **Skip exact matches** (API: `skip_exact: true`) to leave those entries out and see what the neighbours alone predict, e.g. when testing the method on known proteins. Only identical sequences are skipped; close homologs (cosine 0.99+) stay. The banner lists the skipped accessions, and saved runs remember the setting.

The check uses `seq_hashes.npy`, one 64-bit sequence fingerprint per FAISS row, next to `ids.json` (or `SEQ_HASHES=<path>`). Build it once from the step 1 download (about 15 s, 4.6 MB):

```bash
V="../Server_files/Peptide_llm/Step 5 - Vector DB (Finetuned Embeddings + FAISS)/vector_db"
uv run python scripts/build_seq_hashes.py "../Server_files/Peptide_llm/Step 1 - Data Download/swissprot_full.tsv" "$V/ids.json"
```

Without the file the app still runs, and the option reports that nothing was skipped. 88,236 of the 572,819 indexed entries share their sequence with another entry (e.g. human, chimpanzee and pygmy chimpanzee haemoglobin alpha, P69905/P69907/P69906), so one query can skip several.

## Distant-neighbour warning

How far the closest neighbour is predicts how reliable the annotation is. In the held-out evaluation (6,024 Swiss-Prot proteins, query excluded), the top-ranked GO term was right for:

| Closest neighbour (cosine) | Share of queries | Top GO term correct |
|---|---:|---:|
| < 0.85 | 4% | 53% |
| 0.85–0.90 | 4% | 76% |
| ≥ 0.90 | 92% | 98% |

Below 0.90 the run banner shows a warning quoting these numbers ("distant" below 0.85, "moderately distant" up to 0.90). The prompt gets the same warning, with an instruction not to present the annotation as established. The thresholds and numbers are `WEAK_SIMILARITY` and `MODERATE_SIMILARITY` in `app/pipeline.py`; change them together. Runs saved before the warning open without it.

Example: a 147-aa bacterial globin (closest neighbour 0.753) retrieved ferritin-like proteins, and the answer called it ferritin-like. A DIAMOND search finds flavohemoproteins and bacterial haemoglobins at about 50% identity (E ≈ 10⁻⁴⁰), so the warning was deserved. With it, the answer gives the 0.753 and 53% figures in its limitations and calls the assignment tentative. The model does not always put the warning where the prompt asks (the start of section 5); the banner shows it regardless.

The prompt also states the sequence length, and section 1 of the answer is limited to the sequence and its length. Before, the model added its own guesses there, such as "≈200 aa; typical size of ferritin-like proteins" for this 147-aa sequence.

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

**Public link from this PC (in use).** Double-click `Start PeptideScope online.bat`: it starts the app and hosts it through a Microsoft dev tunnel at **https://46x5l94n-8000.inc1.devtunnels.ms**. The link stays the same every time, and works through this network's HTTP proxy, where Cloudflare's quick tunnels cannot connect. It only works while this PC is on with both windows open; `Stop PeptideScope.bat` ends both. Visitors see a one-time Microsoft "dev tunnel" notice (click Continue), then the sign-in page. The tunnel runs in WSL through `tools/devtunnel.sh`, because Windows Smart App Control blocks `tools/devtunnel.exe` (it crashes with `FileLoadException` on `System.Diagnostics.TraceSource.dll`). The wrapper runs the Linux CLI at `~/.local/bin/devtunnel` (https://aka.ms/TunnelsCliDownload/linux-x64), with libicu unpacked into `~/.local/lib/icu`. It is signed in with the pranay1825 GitHub account; the tunnel (`peptidescope`, anonymous connect) expires after 30 days without use. Sign in again or recreate it from a WSL shell in this folder:

```bash
tools/devtunnel.sh user login -g -d
tools/devtunnel.sh create peptidescope --allow-anonymous
tools/devtunnel.sh port create peptidescope -p 8000 --protocol http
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
| POST | `/api/results/{id}/continue` | SSE continuation of an answer cut off by `LLM_MAX_TOKENS` (`done` of `/api/annotate` says `truncated`): `resume` (the answer it continues from), `token`…, `done {truncated}`. 409 if the answer is complete |
| GET | `/api/results`, `/api/results/{id}`, `/api/results/{id}/prompt` | Saved runs and the exact prompt |
| GET | `/api/results/{id}/literature?q=` | Literature tab: PubMed, bioRxiv/medRxiv, Semantic Scholar and OpenAlex for the run (default query when `q` is empty); `{query, default_query, sources[{key, label, total, url, error}], items[]}` |
| GET | `/api/health` | Encoder, knowledge graph and LLM status |
| GET | `/api/kg/stats`, `/api/kg/map?aspect=&size=`, `/api/kg/search?q=`, `/api/kg/protein/{accession}`, `/api/kg/go/{go_id}?offset=` | Knowledge-graph explorer |

## Verified

- The worked example `MKTLLLTLVVVTIVCLDLGY` reproduces the documented step 5–8 results: the same 10 neighbours at cosine 0.900 → 0.755, GO:0012501 with support 3 (IMP:EcoCyc), and the same three E. coli K-12 papers.
- Magainin 2 (`GIGKFLHSAKKFGKAFVGEIMNS`) retrieves ten magainins (top cosine 1.000); leading terms are extracellular region (EXP) and defense response.
- GO hierarchy: Neo4j and SQLite return identical propagated support, consensus terms and explorer hierarchy data on 300 random sets of 10 neighbours. A headless browser shows the consensus box, the "with more specific" column, the dashed hierarchy links and the explorer's hierarchy panel, and runs saved before the hierarchy still open without them.
- A headless browser test renders every panel (stages, GO table with evidence chips, neighbours, literature, streamed answer, graph).

## Limits of the evidence and of the model

Support counts how many retrieved neighbours carry a GO term; it is not a probability. Evidence codes matter: IMP/IDA/EXP are experimental, IEA is electronic, and "not provided" means the term is in the Swiss-Prot TSV (often keyword-derived) but has no GO cross-reference with an evidence code in the current UniProt entry.

The local 4B model stays within the supplied evidence for the main annotation but is weak at fine detail. In testing it skipped the PubMed abstracts in the six-part answer and, in one follow-up, called two keyword-derived terms experimental. Check claims against the GO and Literature tabs, or switch `LLM_PROVIDER` to a larger free model (Groq's gpt-oss-120b) for answers you will quote.
