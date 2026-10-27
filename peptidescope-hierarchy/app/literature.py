"""Step 6: UniProt records for retrieved proteins + PubMed abstracts, with a SQLite cache.

Papers are chosen per GO term from the knowledge graph: each ranked term carries the papers its
supporting proteins' annotations rest on ((:Paper)-[:SUPPORTS]->(:GOTerm), see app/kg.py), so a
retrieved abstract is tied to the function it supports instead of to a protein as a whole.
The graph holds only PMIDs; titles and abstracts come from PubMed and are cached here.
"""

import asyncio
import json
import logging
import sqlite3
import threading
import time
import xml.etree.ElementTree as ET
from pathlib import Path

import httpx

from .config import settings

log = logging.getLogger(__name__)

UNIPROT_URL = "https://rest.uniprot.org/uniprotkb/{}.json"
UNIPROT_BATCH_URL = "https://rest.uniprot.org/uniprotkb/accessions"
EFETCH_URL = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi"
HEADERS = {"User-Agent": "peptide-rag-app/0.1 (+https://github.com/pranay1825)"}
CACHE_TTL = 30 * 24 * 3600

TERMS_WITH_PAPERS = 25      # papers are picked for the top-ranked GO terms (the ones the prompt shows)
# GO evidence codes, strongest first: experimental, high-throughput experimental, curator/author
# statements; anything else (e.g. ISS, sequence similarity) comes last
EVIDENCE_TIERS = ({"EXP", "IDA", "IPI", "IMP", "IGI", "IEP"}, {"HTP", "HDA", "HMP", "HGI", "HEP"},
                  {"TAS", "NAS", "IC"})


def evidence_tier(code):
    return next((i for i, codes in enumerate(EVIDENCE_TIERS) if code in codes), len(EVIDENCE_TIERS))


class Cache:
    def __init__(self, path):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.execute("CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT, t REAL)")
        self.lock = threading.Lock()

    def get(self, key, max_age=CACHE_TTL):
        with self.lock:
            row = self.db.execute("SELECT v, t FROM kv WHERE k = ?", (key,)).fetchone()
        if row and time.time() - row[1] < max_age:
            return json.loads(row[0])
        return None

    def put(self, key, value):
        with self.lock:
            self.db.execute("REPLACE INTO kv VALUES (?, ?, ?)", (key, json.dumps(value), time.time()))
            self.db.commit()


cache = Cache(settings.cache_db)


def protein_name(d):
    desc = d.get("proteinDescription", {})
    name = (desc.get("recommendedName") or {}).get("fullName", {}).get("value")
    if not name:
        sub = desc.get("submissionNames") or [{}]
        name = sub[0].get("fullName", {}).get("value")
    return name


def parse_uniprot(acc, d):
    go = []
    for x in d.get("uniProtKBCrossReferences", []):
        if x.get("database") == "GO":
            p = {z.get("key"): z.get("value") for z in x.get("properties", [])}
            go.append({"go_id": x.get("id"), "term": p.get("GoTerm"),
                       "evidence": p.get("GoEvidenceType")})
    pmids = []
    for ref in d.get("references", []):
        for x in ref.get("citation", {}).get("citationCrossReferences", []):
            if x.get("database") == "PubMed" and x.get("id"):
                pmids.append(str(x["id"]))
    genes = []
    for g in d.get("genes", []):
        for k in ("geneName", "orderedLocusNames", "orfNames"):
            v = g.get(k)
            if isinstance(v, dict) and v.get("value"):
                genes.append(v["value"])
            elif isinstance(v, list):
                genes += [z["value"] for z in v if isinstance(z, dict) and z.get("value")]
    functions, pathways = [], []
    for c in d.get("comments", []):
        vals = [x.get("value") for x in c.get("texts", []) if x.get("value")]
        if c.get("commentType") == "FUNCTION":
            functions += vals
        if c.get("commentType") == "PATHWAY":
            pathways += vals
    return {
        "uniprot_id": acc,
        "protein_name": protein_name(d),
        "gene_names": list(dict.fromkeys(genes)),
        "organism": d.get("organism", {}).get("scientificName"),
        "function": functions,
        "pathways": list(dict.fromkeys(pathways)),
        "go_terms": go,
        "pubmed_ids": list(dict.fromkeys(pmids)),
    }


async def fetch_uniprot(client, acc, sem):
    key = f"uniprot:{acc}"
    if (hit := cache.get(key)) is not None:
        return hit
    async with sem:
        try:
            r = await client.get(UNIPROT_URL.format(acc))
            r.raise_for_status()
            rec = parse_uniprot(acc, r.json())
            cache.put(key, rec)
            return rec
        except Exception as e:
            log.warning("UniProt %s failed: %s", acc, e)
            return {"uniprot_id": acc, "error": str(e), "go_terms": [], "pubmed_ids": []}


def parse_pubmed(xml_text):
    out = []
    for a in ET.fromstring(xml_text).findall(".//PubmedArticle"):
        # the article's own IDs only (the reference list carries the cited papers' DOIs too)
        doi = next((x.text for x in a.findall("./PubmedData/ArticleIdList/ArticleId") if x.attrib.get("IdType") == "doi"), None)
        authors = [f"{x.findtext('LastName')} {x.findtext('Initials') or ''}".strip()
                   for x in a.findall(".//AuthorList/Author") if x.findtext("LastName")]
        out.append({
            "pmid": a.findtext(".//PMID"),
            "title": "".join(a.find(".//ArticleTitle").itertext()) if a.find(".//ArticleTitle") is not None else "",
            "abstract": " ".join("".join(x.itertext()).strip() for x in a.findall(".//AbstractText")) or None,
            "journal": a.findtext(".//Journal/Title"),
            "year": a.findtext(".//PubDate/Year") or a.findtext(".//PubDate/MedlineDate"),
            "doi": doi,
            "authors": authors[:3], "n_authors": len(authors),
        })
    return out


async def fetch_pubmed(client, pmids):
    records, todo = {}, []
    for p in pmids:
        hit = cache.get(f"pubmed:{p}")
        if hit is not None and "authors" in hit:   # older entries: no authors, DOI possibly a cited paper's
            records[p] = hit
        else:
            todo.append(p)
    for i in range(0, len(todo), 100):
        params = {"db": "pubmed", "id": ",".join(todo[i:i + 100]), "retmode": "xml",
                  "tool": "peptide-rag-app"}
        if settings.ncbi_email:
            params["email"] = settings.ncbi_email
        if settings.ncbi_api_key:
            params["api_key"] = settings.ncbi_api_key
        try:
            r = await client.get(EFETCH_URL, params=params)
            r.raise_for_status()
            for rec in parse_pubmed(r.text):
                records[rec["pmid"]] = rec
                cache.put(f"pubmed:{rec['pmid']}", rec)
        except Exception as e:
            log.warning("PubMed efetch failed: %s", e)
        await asyncio.sleep(0.34)   # NCBI: max 3 requests/s without an API key
    return [records[p] for p in pmids if p in records]


def choose_papers(ranked, limit, reserve=0):
    """PMIDs for the top-ranked GO terms, taken in turns (each term's best paper, then each term's
    second best, ...) so the papers spread over many functions instead of piling up on one.
    A term's papers are ordered by evidence strength, then by how many of its supporting proteins
    the paper backs, then newest first. With graph layers, up to `reserve` papers go to the terms the
    layers add (first reached beyond layer 1; their papers concern those layers' proteins), so the
    neighbours' terms cannot crowd them out; they come after the others. Returns (chosen PMIDs,
    {pmid: [support edges]})."""
    near, far, links = [], [], {}
    for t in ranked:
        by_pmid = {}
        for e in t.get("papers", []):
            by_pmid.setdefault(e["pmid"], []).append(e)
            links.setdefault(e["pmid"], []).append({"go_id": t["go_id"], "name": t.get("name"), "uniprot_id": e["uniprot_id"],
                                                    "evidence": e["evidence"], "layer": e.get("layer", 1)})
        queues = far if t.get("layer", 1) > 1 else near
        if by_pmid and len(queues) < TERMS_WITH_PAPERS:     # terms without papers take no slot
            queues.append(sorted(by_pmid, key=lambda p: (min(evidence_tier(e["evidence"]) for e in by_pmid[p]),
                                                         -len(by_pmid[p]), -int(p))))
    chosen = []

    def take(queues, upto):
        start = len(chosen)
        while len(chosen) < upto and any(queues):
            for q in queues:
                while q and q[0] in chosen:
                    q.pop(0)
                if q and len(chosen) < upto:
                    chosen.append(q.pop(0))
        return chosen[start:]

    added = take(far, min(reserve, limit))
    near_picked = take(near, limit)
    extra = take(far, limit)            # more for the added terms when the neighbours' terms run out
    return near_picked + added + extra, links


async def gather(uniprot_ids, ranked):
    """Return (protein records by id, PubMed records with the GO terms each one supports)."""
    sem = asyncio.Semaphore(4)
    # graph layers: up to LAYER_PAPERS, and at most a third, of the papers go to the GO terms the layers add
    limit = settings.max_pubmed_records
    layered = any(t.get("layer", 1) > 1 for t in ranked)
    reserve = min(settings.layer_papers, max(1, limit // 3)) if layered else 0
    chosen, links = choose_papers(ranked, limit, reserve)
    # and more papers for the terms the layers add, for the KG papers tab only (in_prompt False): the prompt is
    # already full, more papers there would only shorten every abstract
    # every layer gets its own: up to LAYER_EXTRA_PAPERS for the terms first reached in each layer (2, 3, 4)
    extra = []
    if layered and settings.layer_extra_papers:
        for k in sorted({t.get("layer", 1) for t in ranked} - {1}):
            pool = [t for t in ranked if t.get("layer", 1) == k]
            more, more_links = choose_papers(pool, len(chosen) + len(extra) + 3 * settings.layer_extra_papers)
            new = [p for p in more if p not in chosen and p not in extra][:settings.layer_extra_papers]
            for p in new:
                links[p] = links.get(p, []) + [e for e in more_links.get(p, []) if e not in links.get(p, [])]
            extra += new
    async with httpx.AsyncClient(timeout=30, headers=HEADERS, follow_redirects=True) as client:
        recs, articles = await asyncio.gather(
            asyncio.gather(*(fetch_uniprot(client, a, sem) for a in uniprot_ids)), fetch_pubmed(client, chosen + extra))
    proteins = {r["uniprot_id"]: r for r in recs}
    for a in articles:
        a["supports"] = links.get(a["pmid"], [])
        a["proteins"] = list(dict.fromkeys(s["uniprot_id"] for s in a["supports"]))
        a["in_prompt"] = a["pmid"] in chosen
    return proteins, articles


# ---------- knowledge-graph explorer ----------

async def paper_records(pmids):
    """PubMed title/journal/year (and abstract) for papers shown in the explorer, cached."""
    async with httpx.AsyncClient(timeout=30, headers=HEADERS, follow_redirects=True) as client:
        return {a["pmid"]: a for a in await fetch_pubmed(client, [str(p) for p in pmids])}


async def protein_record(acc):
    """One protein's UniProt record (same cache as the annotation evidence)."""
    async with httpx.AsyncClient(timeout=30, headers=HEADERS, follow_redirects=True) as client:
        return await fetch_uniprot(client, acc, asyncio.Semaphore(1))


async def protein_names(accs):
    """{accession: {protein_name, organism}} for a page of proteins, in one UniProt request."""
    out, todo = {}, []
    for a in dict.fromkeys(accs):
        if (hit := cache.get(f"name:{a}")) is not None:
            out[a] = hit
        else:
            todo.append(a)
    if todo:
        try:
            async with httpx.AsyncClient(timeout=20, headers=HEADERS, follow_redirects=True) as client:
                r = await client.get(UNIPROT_BATCH_URL, params={
                    "accessions": ",".join(todo), "fields": "accession,protein_name,organism_name",
                    "format": "json", "size": len(todo)})
                r.raise_for_status()
            for d in r.json().get("results", []):
                rec = {"protein_name": protein_name(d), "organism": d.get("organism", {}).get("scientificName")}
                out[d["primaryAccession"]] = rec
                cache.put(f"name:{d['primaryAccession']}", rec)
        except Exception as e:  # names are a nicety: the graph still shows accessions
            log.warning("UniProt names failed: %s", e)
    return out
