"""Query-time RAG chain: sequence -> FAISS -> knowledge graph -> literature -> LLM.

`annotate` is an async generator of (event, data) pairs that the API streams to the
browser as Server-Sent Events, so each stage appears as soon as it finishes.
"""

import asyncio
import json
import logging
import sqlite3
import threading
import time
import uuid

from . import literature, llm
from .config import settings
from .kg import kg
from .prompt import FOLLOWUP_RULES, SYSTEM, build_prompt
from .retrieval import clean_sequence, retriever

log = logging.getLogger(__name__)

DEFAULT_QUESTION = "What functional annotation is most strongly supported for this peptide?"


class ResultStore:
    """Saved runs: evidence + answer + follow-up chat, per user."""

    def __init__(self, path):
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.execute("""CREATE TABLE IF NOT EXISTS results (
            id TEXT PRIMARY KEY, user TEXT, created REAL, sequence TEXT, question TEXT,
            evidence TEXT, answer TEXT, chat TEXT)""")
        self.lock = threading.Lock()

    def save(self, rid, user, sequence, question, evidence, answer, chat=None):
        with self.lock:
            self.db.execute("REPLACE INTO results VALUES (?,?,?,?,?,?,?,?)", (
                rid, user, time.time(), sequence, question, json.dumps(evidence), answer,
                json.dumps(chat or [])))
            self.db.commit()

    def get(self, rid):
        with self.lock:
            row = self.db.execute("SELECT * FROM results WHERE id = ?", (rid,)).fetchone()
        if not row:
            return None
        keys = ("id", "user", "created", "sequence", "question", "evidence", "answer", "chat")
        r = dict(zip(keys, row))
        r["evidence"], r["chat"] = json.loads(r["evidence"]), json.loads(r["chat"])
        return r

    def update_chat(self, rid, chat):
        with self.lock:
            self.db.execute("UPDATE results SET chat = ? WHERE id = ?", (json.dumps(chat), rid))
            self.db.commit()

    def recent(self, user, limit=30):
        with self.lock:
            rows = self.db.execute(
                "SELECT id, created, sequence, question FROM results WHERE user = ? "
                "ORDER BY created DESC LIMIT ?", (user, limit)).fetchall()
        return [{"id": r[0], "created": r[1], "sequence": r[2], "question": r[3]} for r in rows]


store = ResultStore(settings.cache_db)


async def annotate(raw_sequence, question, top_k, user, skip_exact=False):
    rid = uuid.uuid4().hex[:12]
    t0 = time.perf_counter()
    try:
        sequence = clean_sequence(raw_sequence)
    except ValueError as e:
        yield "error", {"message": str(e)}
        return
    question = (question or "").strip() or DEFAULT_QUESTION
    top_k = max(1, min(int(top_k or settings.top_k), 50))
    yield "start", {"id": rid, "sequence": sequence, "length": len(sequence), "question": question,
                    "finetuned": retriever.finetuned, "llm": settings.llm}

    # 1-2. Embed + FAISS
    if not retriever.ready:
        yield "error", {"message": f"Vector search is not available: {retriever.error or 'still loading'}"}
        return
    # "Skip exact matches": leave out Swiss-Prot entries with the query's exact sequence (usually the
    # query's own entry), so the prediction is not just its existing annotation read back.
    skip = retriever.identical(sequence) if skip_exact else set()
    matches = await asyncio.to_thread(retriever.search, sequence, top_k, skip or set())
    skipped = {"requested": bool(skip_exact), "available": skip is not None,
               "ids": sorted(retriever.ids[i] for i in skip or ())}
    yield "matches", {"matches": matches, "skipped": skipped, "ms": round((time.perf_counter() - t0) * 1000)}

    # 3. Knowledge graph
    if not kg.ready:
        kg.connect()
    if not kg.ready:
        yield "error", {"message": f"Knowledge graph ({kg.name}) is not reachable: {kg.error}"}
        return
    found, missing, ranked = await asyncio.to_thread(kg.query, matches)
    yield "go_terms", {"found": len(found), "missing": [m["uniprot_id"] for m in missing],
                       "terms": ranked[:40], "total_terms": len(ranked)}

    # 4. UniProt records + PubMed
    proteins, articles = await literature.gather([m["uniprot_id"] for m in matches])
    # attach UniProt evidence codes to each ranked GO term for display
    for t in ranked:
        codes = {}
        for sp in t["supporting_proteins"]:
            for g in proteins.get(sp["uniprot_id"], {}).get("go_terms", []):
                if g.get("go_id") == t["go_id"] and g.get("evidence"):
                    codes[sp["uniprot_id"]] = g["evidence"]
        t["evidence"] = codes
    protein_rows = [{**m, **{k: proteins.get(m["uniprot_id"], {}).get(k) for k in
                             ("protein_name", "organism", "gene_names", "function")}} for m in matches]
    yield "evidence", {
        "proteins": protein_rows,
        "terms": ranked[:40],
        "articles": [{k: a.get(k) for k in ("pmid", "title", "journal", "year", "doi", "proteins")}
                     for a in articles],
    }

    # 5. LLM synthesis
    prompt = build_prompt(sequence, question, matches, found, ranked, proteins, articles,
                          settings.max_abstract_chars)
    evidence = {"sequence": sequence, "question": question, "prompt": prompt, "matches": protein_rows,
                "terms": ranked[:40], "articles": articles, "finetuned": retriever.finetuned,
                "skipped": skipped}
    yield "llm_start", {"model": settings.llm["model"], "provider": settings.llm["provider"]}
    answer = ""
    try:
        async for text in llm.stream_chat([{"role": "system", "content": SYSTEM},
                                           {"role": "user", "content": prompt}]):
            answer += text
            yield "token", {"text": text}
    except Exception as e:
        log.exception("LLM failed")
        yield "error", {"message": f"The language model did not respond ({settings.llm['provider']}): {e}"}
    store.save(rid, user, sequence, question, evidence, answer)
    yield "done", {"id": rid, "seconds": round(time.perf_counter() - t0, 1)}


async def follow_up(rid, message, user):
    r = store.get(rid)
    if not r:
        yield "error", {"message": "That result no longer exists."}
        return
    # Keep the system message and evidence prompt byte-identical to the original run, so a
    # local llama.cpp server can reuse its cached prompt instead of re-reading ~4k tokens.
    # The follow-up rules travel with each question instead.
    messages = [{"role": "system", "content": SYSTEM},
                {"role": "user", "content": r["evidence"]["prompt"]},
                {"role": "assistant", "content": r["answer"]}]
    # Last two exchanges only: evidence (~4k tokens) + answer + history must fit an 8k local context.
    for turn in r["chat"][-4:]:
        messages.append({"role": turn["role"], "content": turn.get("sent", turn["content"])})
    sent = f"{FOLLOWUP_RULES}\n\nFollow-up question: {message}"
    messages.append({"role": "user", "content": sent})
    reply = ""
    try:
        async for text in llm.stream_chat(messages, max_tokens=700):
            reply += text
            yield "token", {"text": text}
    except Exception as e:
        yield "error", {"message": f"The language model did not respond: {e}"}
        return
    r["chat"] += [{"role": "user", "content": message, "sent": sent, "by": user},
                  {"role": "assistant", "content": reply}]
    store.update_chat(rid, r["chat"])
    yield "done", {}
