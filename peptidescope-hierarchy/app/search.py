"""Literature tab: search PubMed, bioRxiv/medRxiv, Semantic Scholar and OpenAlex for a run, independently of the
knowledge graph.

The default query names what the sequence is (the protein and gene names its closest neighbours share) and, when
the question is not the default one, what was asked (the question's keywords). Every source is searched at once;
results are merged (the same DOI, PMID or title is one paper, listed with each source that has it) in relevance
order, taking each source's first hit, then each one's second, and so on. Searches are cached for
SEARCH_CACHE_HOURS.
"""

import asyncio
import logging
import random
import re
from collections import Counter
from urllib.parse import quote

import httpx

from .config import settings
from .literature import HEADERS, cache, fetch_pubmed
from .pipeline import DEFAULT_QUESTION

log = logging.getLogger(__name__)

ESEARCH_URL = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi"
EPMC_URL = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"
S2_URL = "https://api.semanticscholar.org/graph/v1/paper/search"
OPENALEX_URL = "https://api.openalex.org/works"
# OpenAlex IDs of bioRxiv and medRxiv: the preprint search when Europe PMC is unavailable
PREPRINT_SERVERS = "S4306402567|S3005729997|S4306400573"
# OpenAlex covers every field; keep to its Life Sciences (1) and Health Sciences (4) domains
OPENALEX_DOMAINS = "primary_topic.domain.id:1|4"
ABSTRACT_CHARS = 1500

# key: (label, the same search on the source's own site)
SOURCES = {
    "pubmed": ("PubMed", "https://pubmed.ncbi.nlm.nih.gov/?term={}"),
    "preprints": ("bioRxiv / medRxiv", "https://europepmc.org/search?query=({})%20AND%20SRC%3APPR"),
    "s2": ("Semantic Scholar", "https://www.semanticscholar.org/search?q={}"),
    "openalex": ("OpenAlex", "https://openalex.org/works?filter=default.search:{}"),
}

STOP = set("""a an and are as at be been by can could do does for from has have how in into is it its of on or that
the this to was what when where which while who why will with would about any all also between both each more most
other some such than then these those through under via i me my we our you your""".split())
GENERIC = set("""peptide peptides protein proteins sequence sequences query function functions functional annotation
annotations annotate supported support strongly likely role roles evidence predict predicted prediction uncharacterized
putative probable""".split())
# instructions about the answer rather than its subject
INSTRUCTIONS = set("""give tell explain describe show list summarize summarise summary detail details detailed brief briefly
short long longer bigger big small smaller more less answer answers please write written include including mention
paragraph paragraphs point points table tables example examples simple simply clear clearly elaborate words response
reply""".split())


class SourceError(Exception):
    """A source answered but could not be used; the message is shown in the tab."""


# ---------- the query ----------

def clean_name(name):
    name = re.sub(r"\s*\(fragments?\)", "", name, flags=re.I)
    name = re.sub(r"^(putative|probable)\s+", "", name, flags=re.I)
    name = re.sub(r"\s+homolog$", "", name, flags=re.I)
    return re.sub(r"[-\s][A-Z]?\d+[a-z]?$", "", name).strip()     # Insulin-1, Insulin 2, Magainin-R1 -> Insulin, Magainin


def subject_terms(matches):
    """What the sequence is: the protein names most of its five closest neighbours share. Gene symbols only stand
    in when there is no usable name: short symbols are ambiguous outside biomedicine (INS: inertial navigation)."""
    top = sorted(matches, key=lambda m: -m.get("similarity", 0))[:5]
    names, shown = Counter(), {}
    for m in top:
        n = clean_name(m.get("protein_name") or "")
        if len(n) >= 3 and n.lower() not in GENERIC and not re.match(r"(uncharacterized|unknown|hypothetical)\b", n, re.I):
            names[n.lower()] += 1
            shown.setdefault(n.lower(), n)
    terms = [shown[n] for n, _ in names.most_common(2)]
    if not terms:
        genes = Counter(g.split()[0].upper() for m in top for g in (m.get("gene_names") or [])[:1])
        terms = [g for g, _ in genes.most_common(2) if len(g) >= 3]
    return terms


def topic_terms(question, subject):
    """What was asked: the question's own keywords. The default question, and words about the answer itself
    ("give a bigger answer"), add none."""
    question = (question or "").replace(DEFAULT_QUESTION, " ")
    known = {w for t in subject for w in t.lower().split()}
    words = re.findall(r"[a-z][a-z0-9\-]{2,}", question.lower())
    return list(dict.fromkeys(w for w in words if w not in STOP | GENERIC | INSTRUCTIONS and w not in known))[:5]


def build_query(subject, topic):
    quoted = lambda t: f'"{t}"' if re.search(r"[\s\-]", t) else t   # noqa: E731
    parts = []
    if subject:
        parts.append("(" + " OR ".join(map(quoted, subject)) + ")")
    if topic:
        parts.append("(" + " OR ".join(topic) + ")")
    return " AND ".join(parts)


def plain(query):
    """A boolean query as plain words, for Semantic Scholar's keyword search."""
    return " ".join(w for w in re.sub(r'[()"]', " ", query).split() if w not in ("AND", "OR", "NOT"))


# ---------- the sources: each returns (total hits, items) ----------

RETRY_ON = {429, 500, 502, 503, 504}


async def get_with_backoff(client, url, attempts=4, **kw):
    """GET with exponential backoff on rate limits and server errors: waits about 1, 2, then 4 s (plus random
    jitter), or the server's Retry-After when it asks for 10 s or less; returns the last response."""
    for attempt in range(attempts):
        r = await client.get(url, **kw)
        if r.status_code not in RETRY_ON or attempt == attempts - 1:
            return r
        retry_after = r.headers.get("retry-after", "")
        wait = float(retry_after) if retry_after.isdigit() and int(retry_after) <= 10 else 2 ** attempt
        await asyncio.sleep(wait + random.uniform(0, 0.5))
    return r

def _strip_tags(s):
    return re.sub(r"<[^>]+>", "", s or "").strip()


def _item(**kw):
    kw["abstract"] = _strip_tags(kw.get("abstract"))[:ABSTRACT_CHARS] or None
    kw["title"] = _strip_tags(kw.get("title")) or "(untitled)"
    kw["year"] = (re.search(r"\d{4}", str(kw.get("year") or "")) or [None])[0]
    kw["doi"] = (kw.get("doi") or "").lower().removeprefix("https://doi.org/") or None
    return kw


async def search_pubmed(client, q, n):
    params = {"db": "pubmed", "term": q, "retmode": "json", "retmax": n, "sort": "relevance", "tool": "peptide-rag-app"}
    if settings.ncbi_email:
        params["email"] = settings.ncbi_email
    if settings.ncbi_api_key:
        params["api_key"] = settings.ncbi_api_key
    r = await client.get(ESEARCH_URL, params=params)
    r.raise_for_status()
    res = r.json()["esearchresult"]
    recs = await fetch_pubmed(client, res.get("idlist", []))
    return int(res.get("count", 0)), [_item(
        title=x.get("title"), authors=x.get("authors") or [], n_authors=x.get("n_authors") or 0, venue=x.get("journal"),
        year=x.get("year"), doi=x.get("doi"), pmid=x["pmid"], url=f"https://pubmed.ncbi.nlm.nih.gov/{x['pmid']}/",
        abstract=x.get("abstract"), cited_by=None, preprint=False) for x in recs]


async def search_preprints(client, q, n):
    # title and abstract only: Europe PMC also searches preprint full text, where names turn up in passing
    query = f'TITLE_ABS:({q}) AND (PUBLISHER:"bioRxiv" OR PUBLISHER:"medRxiv")'
    # Europe PMC answers 503 now and then
    r = await get_with_backoff(client, EPMC_URL, params={"query": query, "format": "json", "pageSize": n, "resultType": "core"})
    if r.status_code != 200:
        log.warning("Europe PMC preprint search: HTTP %s; using OpenAlex", r.status_code)
        return await search_openalex(client, q, n, servers=PREPRINT_SERVERS)
    d = r.json()
    items = []
    for x in d.get("resultList", {}).get("result", []):
        authors = [a.strip() for a in (x.get("authorString") or "").rstrip(".").split(",") if a.strip()]
        doi = x.get("doi")
        items.append(_item(
            title=x.get("title"), authors=authors[:3], n_authors=len(authors),
            venue=(x.get("bookOrReportDetails") or {}).get("publisher") or "preprint", year=x.get("pubYear"),
            doi=doi, pmid=x.get("pmid"), url=f"https://doi.org/{doi}" if doi else f"https://europepmc.org/article/PPR/{x.get('id')}",
            abstract=x.get("abstractText"), cited_by=x.get("citedByCount"), preprint=True))
    return int(d.get("hitCount", 0)), items


async def search_s2(client, q, n):
    headers = {"x-api-key": settings.s2_api_key} if settings.s2_api_key else {}
    params = {"query": plain(q), "limit": n,
              "fields": "title,year,venue,journal,externalIds,citationCount,authors,abstract,url,publicationTypes"}
    r = await get_with_backoff(client, S2_URL, params=params, headers=headers)
    if r.status_code == 429:
        raise SourceError("Semantic Scholar is limiting requests" + (
            "." if settings.s2_api_key else "; a free API key (S2_API_KEY in .env) gives reliable access."))
    r.raise_for_status()
    d = r.json()
    items = []
    for p in d.get("data", []):
        ext = p.get("externalIds") or {}
        doi = ext.get("DOI")
        venue = p.get("venue") or (p.get("journal") or {}).get("name")
        items.append(_item(
            title=p.get("title"), authors=[a.get("name") for a in (p.get("authors") or [])[:3]],
            n_authors=len(p.get("authors") or []), venue=venue, year=p.get("year"), doi=doi,
            pmid=ext.get("PubMed"), url=f"https://doi.org/{doi}" if doi else p.get("url"), abstract=p.get("abstract"),
            cited_by=p.get("citationCount"), preprint=bool(re.search(r"rxiv", venue or "", re.I))))
    return int(d.get("total", 0)), items


def _openalex_abstract(inv):
    if not inv:
        return None
    words = sorted((i, w) for w, positions in inv.items() for i in positions)
    return " ".join(w for _, w in words)


async def search_openalex(client, q, n, servers=None):
    params = {"search": q, "per-page": n,
              "select": "id,doi,title,publication_year,cited_by_count,type,primary_location,authorships,ids,abstract_inverted_index"}
    params["filter"] = f"primary_location.source.id:{servers}" if servers else OPENALEX_DOMAINS
    if settings.ncbi_email:
        params["mailto"] = settings.ncbi_email
    r = await client.get(OPENALEX_URL, params=params)
    r.raise_for_status()
    d = r.json()
    items = []
    for w in d.get("results", []):
        src = (w.get("primary_location") or {}).get("source") or {}
        venue = re.sub(r"\s*\(Cold Spring Harbor Laboratory\)", "", src.get("display_name") or "") or None
        pmid = ((w.get("ids") or {}).get("pmid") or "").rsplit("/", 1)[-1] or None
        authors = [a["author"]["display_name"] for a in (w.get("authorships") or []) if a.get("author")]
        items.append(_item(
            title=w.get("title"), authors=authors[:3], n_authors=len(authors), venue=venue,
            year=w.get("publication_year"), doi=w.get("doi"), pmid=pmid, url=w.get("doi") or w.get("id"),
            abstract=_openalex_abstract(w.get("abstract_inverted_index")), cited_by=w.get("cited_by_count"),
            preprint=w.get("type") == "preprint" or bool(re.search(r"rxiv", venue or "", re.I))))
    return int((d.get("meta") or {}).get("count", 0)), items


RUNNERS = {"pubmed": search_pubmed, "preprints": search_preprints, "s2": search_s2, "openalex": search_openalex}


async def _cached(src, client, q, n):
    key = f"search3:{src}:{n}:{q}"
    if (hit := cache.get(key, max_age=settings.search_cache_hours * 3600)) is not None:
        return hit
    res = await RUNNERS[src](client, q, n)
    cache.put(key, list(res))
    return res


# ---------- merging ----------

def _keys(item):
    keys = {("title", re.sub(r"\W+", "", item["title"].lower())[:90])}
    if item.get("doi"):
        keys.add(("doi", item["doi"]))
    if item.get("pmid"):
        keys.add(("pmid", str(item["pmid"])))
    return keys


def merge(lists, first=None):
    """One entry per paper: the `first` items (the run's knowledge-graph papers) in their order, then the searches
    relevance-interleaved, each source's first hit, then each one's second, ...; a paper found again gains the
    source and any missing details."""
    merged, index = [], {}

    def add(item, src):
        hit = next((index[k] for k in _keys(item) if k in index), None)
        if hit is None:
            hit = {**item, "sources": [src], "rank": len(merged)}
            merged.append(hit)
        else:
            if src not in hit["sources"]:
                hit["sources"].append(src)
            for f in ("abstract", "doi", "pmid", "venue", "year", "kg_terms"):
                hit[f] = hit.get(f) or item.get(f)
            if item.get("cited_by") is not None:
                hit["cited_by"] = max(hit.get("cited_by") or 0, item["cited_by"])
            if not hit.get("authors"):
                hit["authors"], hit["n_authors"] = item.get("authors"), item.get("n_authors")
        for k in _keys(hit):
            index[k] = hit

    for src, items in (first or {}).items():
        for item in items:
            add(item, src)
    for i in range(max((len(v) for v in lists.values()), default=0)):
        for src, items in lists.items():
            if i < len(items):
                add(items[i], src)
    return merged


async def kg_papers(client, articles):
    """The run's knowledge-graph papers (those behind its top GO terms), with authors from PubMed and the GO terms
    each one supports."""
    recs = {x["pmid"]: x for x in await fetch_pubmed(client, [str(a["pmid"]) for a in articles])}
    items = []
    for a in articles:
        pmid = str(a["pmid"])
        rec = recs.get(pmid, {})
        terms = list(dict.fromkeys(s.get("name") or s.get("go_id") for s in a.get("supports") or [] if s.get("go_id")))
        items.append(_item(
            title=a.get("title") or rec.get("title"), authors=rec.get("authors") or [], n_authors=rec.get("n_authors") or 0,
            venue=a.get("journal") or rec.get("journal"), year=a.get("year") or rec.get("year"), doi=a.get("doi") or rec.get("doi"),
            pmid=pmid, url=f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/", abstract=a.get("abstract") or rec.get("abstract"),
            cited_by=None, preprint=False, kg_terms=terms[:4], kg_layer=min((s.get("layer", 1) for s in a.get("supports") or []), default=1)))
    return items


# ---------- entry point ----------

async def search(query, articles=()):
    n = settings.search_per_source
    async with httpx.AsyncClient(timeout=25, headers=HEADERS, follow_redirects=True) as client:
        kg, *results = await asyncio.gather(kg_papers(client, articles),
                                            *(_cached(src, client, query, n) for src in (RUNNERS if query else ())),
                                            return_exceptions=True)
    if isinstance(kg, Exception):                # PubMed down: the papers still list, without authors
        log.warning("knowledge-graph papers: %s", kg)
        kg = [_item(title=a.get("title"), authors=[], n_authors=0, venue=a.get("journal"), year=a.get("year"),
                    doi=a.get("doi"), pmid=str(a["pmid"]), url=f"https://pubmed.ncbi.nlm.nih.gov/{a['pmid']}/",
                    abstract=a.get("abstract"), cited_by=None, preprint=False) for a in articles]
    sources = [{"key": "kg", "label": "Knowledge graph", "total": len(kg), "url": None}] if articles else []
    lists = {}
    for (src, (label, url)), res in zip(SOURCES.items(), results):
        info = {"key": src, "label": label, "url": url.format(quote(plain(query) if src == "s2" else query))}
        if isinstance(res, Exception):
            log.warning("literature search, %s: %s", label, res)
            info["error"] = str(res) if isinstance(res, SourceError) else f"{label} did not answer ({type(res).__name__})."
            lists[src] = []
        else:
            info["total"], lists[src] = res[0], res[1]
        sources.append(info)
    return {"sources": sources, "items": merge(lists, first={"kg": kg})}


async def for_run(r, q=""):
    """Search for a saved run: its default query, or the one typed in the tab. The run's knowledge-graph papers
    (its KG papers tab) come first whatever the query."""
    ev = r["evidence"]
    subject = subject_terms(ev.get("matches") or [])
    if not subject and ev.get("terms"):
        subject = [ev["terms"][0].get("name") or ev["terms"][0]["go_id"]]
    default = build_query(subject, topic_terms(r.get("question"), subject))
    query = (q or "").strip() or default
    return {"query": query, "default_query": default, **await search(query, ev.get("articles") or [])}
