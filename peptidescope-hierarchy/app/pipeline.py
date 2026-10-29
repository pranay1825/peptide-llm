"""Query-time RAG chain: sequence -> FAISS -> knowledge graph (GO terms + their papers, the GO hierarchy
applied to them, KEGG KOs and pathways when the local KEGG layer is present) -> LLM.

`annotate` is an async generator of (event, data) pairs that the API streams to the
browser as Server-Sent Events, so each stage appears as soon as it finishes.
"""

import asyncio
import json
import logging
import re
import sqlite3
import threading
import time
import uuid

from . import layers as graph_layers
from . import literature, llm
from .config import settings
from .kg import definition, kg
from .prompt import CONTINUE_RULES, DEFAULT_QUESTION, FOLLOWUP_RULES, MAX_GO_TERMS, SYSTEM, build_prompt
from .retrieval import clean_sequence, retriever

log = logging.getLogger(__name__)

KEGG_SHOWN = 20     # KO groups and pathways sent to the browser (the prompt takes fewer)
CHARS_PER_TOKEN = 3.3           # conservative: evidence prompts are dense with IDs (insulin measured 3.6 on Groq)
# (abstract characters, GO terms) tried in turn until the prompt fits; then papers are dropped from the end
SHORTER = ((800, 25), (500, 25), (300, 25), (300, 18), (150, 18), (150, 12))
CONTINUE_MIN_TAIL = 1500        # characters of a cut-off answer always sent back, so the model sees where it stopped
CONTINUE_TOKENS = 1000          # reply room kept for each continuation; the rest of the budget shows the answer so far
CONTINUE_MIN_TOKENS = 200       # a continuation with less room than this is not worth asking for
FOLLOWUP_TOKENS = 700           # reply room for a follow-up question
FOLLOWUP_MIN_TOKENS = 300       # a follow-up with less room than this is not sent
FOLLOWUP_MIN_ANSWER = 1500      # characters of the annotation always sent with a follow-up, so the model sees what it said
TEMPLATE_CHARS = 300            # the chat template's tokens around the messages (gpt-oss: about 80), as characters
HEADING = re.compile(r"^(#{1,6}\s+.+|\*\*[^*]+\*\*)\s*$")    # a markdown heading, or a bold line used as one

# Similarity warning, from the held-out evaluation (Evaluation - GO Prediction Accuracy: 6,024 Swiss-Prot
# proteins and their 10 fine-tuned neighbours, query excluded). The top-ranked GO term was right for 53% of
# queries whose closest neighbour had cosine < 0.85 (4% of queries), 76% at 0.85-0.90 (4%) and 98% at
# >= 0.90 (92%). The messages quote these numbers, so change them together with the thresholds.
WEAK_SIMILARITY, MODERATE_SIMILARITY = 0.85, 0.90


def closeness(matches):
    """None when the closest neighbour is close; otherwise a warning for the banner and the prompt."""
    top = max((m["similarity"] for m in matches), default=0.0)
    if top >= MODERATE_SIMILARITY:
        return None
    if top < WEAK_SIMILARITY:
        return {"level": "weak", "top": top, "message":
                f"Distant neighbours: the closest has cosine {top:.3f}, below {WEAK_SIMILARITY}. In the held-out "
                f"evaluation the top GO term was right for only about half of such queries (53%), so treat this "
                f"annotation as tentative."}
    return {"level": "moderate", "top": top, "message":
            f"Moderately distant neighbours: the closest has cosine {top:.3f} ({WEAK_SIMILARITY}-{MODERATE_SIMILARITY}). "
            f"In the held-out evaluation the top GO term was right for about three in four such queries (76%)."}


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

    def update_answer(self, rid, answer, evidence):
        with self.lock:
            self.db.execute("UPDATE results SET answer = ?, evidence = ? WHERE id = ?",
                            (answer, json.dumps(evidence), rid))
            self.db.commit()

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


def wait_event(w):
    """What the browser shows while llm.stream_chat waits out the provider's rate limit (an llm.Waiting)."""
    return {"seconds": round(w.seconds), "provider": settings.llm["provider"]}


def shown_terms(ranked, n=40, papers=12):
    """The top terms for the browser: each keeps its first few linked papers plus the total count, and its
    GO definition."""
    return [{**t, "papers": t["papers"][:papers], "paper_count": len({p["pmid"] for p in t["papers"]}),
             "definition": definition(t["go_id"])} for t in ranked[:n]]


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
    near = closeness(matches)
    yield "matches", {"matches": matches, "skipped": skipped, "closeness": near,
                      "ms": round((time.perf_counter() - t0) * 1000)}

    # 3. Knowledge graph
    if not kg.ready:
        kg.connect()
    if not kg.ready:
        yield "error", {"message": f"Knowledge graph ({kg.name}) is not reachable: {kg.error}"}
        return
    found, missing, ranked = await asyncio.to_thread(kg.query, matches)
    # GO hierarchy: propagated support per term and the most specific majority (consensus) terms
    hierarchy = kg.hierarchy.apply(ranked, found) if kg.hierarchy else None
    # Graph layers (app/layers.py): protein -> GO -> protein -> GO; every term re-ranked by weighted support
    layers = None
    if settings.max_layers >= 2 and found:
        ranked, layers = await asyncio.to_thread(graph_layers.expand, kg, found, ranked)
        # UniProt names for the layers' strongest proteins (one cached request), for the GO tab and the graph
        names = await literature.protein_names([p["uniprot_id"] for L in layers["layers"] for p in L["top"]])
        for L in layers["layers"]:
            for p in L["top"]:
                p.update(names.get(p["uniprot_id"], {}))
    kos, pathways = await asyncio.to_thread(kg.query_kegg, matches)
    kegg = {"kos": kos[:KEGG_SHOWN], "pathways": pathways[:KEGG_SHOWN],
            "total_kos": len(kos), "total_pathways": len(pathways)} if kg.kegg else None
    yield "go_terms", {"found": len(found), "missing": [m["uniprot_id"] for m in missing],
                       "terms": shown_terms(ranked), "total_terms": len(ranked), "kegg": kegg,
                       "hierarchy": hierarchy, "layers": layers}

    # 4. UniProt records + the abstracts of the papers linked to the top GO terms in the graph
    proteins, articles = await literature.gather([m["uniprot_id"] for m in matches], ranked)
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
        "terms": shown_terms(ranked),
        "articles": [{k: a.get(k) for k in ("pmid", "title", "journal", "year", "doi", "proteins", "supports", "in_prompt")}
                     for a in articles],
    }

    # 5. LLM synthesis
    # the papers the LLM reads; the hierarchy app lists more for the added terms (in_prompt False)
    prompt_articles = [a for a in articles if a.get("in_prompt", True)]
    prompt = fit_prompt(lambda chars, terms, arts: build_prompt(sequence, question, matches, found, ranked, proteins,
                                                                arts, chars, kegg, hierarchy, near, terms), prompt_articles)
    evidence = {"sequence": sequence, "question": question, "prompt": prompt, "matches": protein_rows,
                "terms": shown_terms(ranked), "articles": articles, "finetuned": retriever.finetuned,
                "skipped": skipped, "kegg": kegg, "hierarchy": hierarchy, "closeness": near, "layers": layers}
    yield "llm_start", {"model": settings.llm["model"], "provider": settings.llm["provider"]}
    answer, info = "", {}
    try:
        async for text in llm.stream_chat([{"role": "system", "content": SYSTEM},
                                           {"role": "user", "content": prompt}], info=info):
            if isinstance(text, llm.Waiting):
                yield "wait", wait_event(text)
                continue
            answer += text
            yield "token", {"text": text}
    except Exception as e:
        log.exception("LLM failed")
        yield "error", {"message": f"The language model did not respond ({settings.llm['provider']}): {e}"}
    # Cut off by LLM_MAX_TOKENS: the browser offers "Continue answer" (continue_answer)
    evidence["truncated"] = info.get("finish_reason") == "length" and bool(answer)
    store.save(rid, user, sequence, question, evidence, answer)
    yield "done", {"id": rid, "seconds": round(time.perf_counter() - t0, 1), "truncated": evidence["truncated"]}


def resume_point(answer):
    """The cut-off answer up to its last complete line, so the continuation starts on a fresh line instead of
    mid-word or mid-table-row; or up to its last complete sentence when that line is long."""
    line = answer.rfind("\n")
    sentence = max(answer.rfind(". "), answer.rfind(".\n"))
    if line >= 0 and len(answer) - line <= 600:
        return answer[:line + 1]
    if sentence >= 0:
        return answer[:sentence + 2]
    return answer


def strip_overlap(answer, text):
    """Drop a continuation's opening words when they only repeat the end of the answer."""
    body = text.lstrip()
    for k in range(min(len(body), 200), 11, -1):
        if answer.rstrip().endswith(body[:k]):
            return body[k:].lstrip() if answer[-1:].isspace() else body[k:]
    return body if answer[-1:].isspace() else text


def rejoin(answer, text):
    """(answer, continuation) to append. A continuation that opens with the answer's last heading restarts
    that section, so its rewrite replaces the cut-off section; otherwise repeated words are dropped."""
    first = text.lstrip().split("\n", 1)[0].strip()
    if HEADING.match(first):
        heads = [m for m in re.finditer(r"^.*$", answer, re.M) if HEADING.match(m.group().strip())]
        if heads and heads[-1].group().strip("#* ") == first.strip("#* "):
            return answer[:heads[-1].start()], text.lstrip()
    return answer, strip_overlap(answer, text)


async def continue_answer(rid, user):
    """Resume an annotation that ran into LLM_MAX_TOKENS: the evidence prompt, the answer so far (only its
    end when everything would not fit LLM_TOKEN_LIMIT) and CONTINUE_RULES go back to the model, and its reply
    is appended to the saved answer."""
    r = store.get(rid)
    if not r:
        yield "error", {"message": "That result no longer exists."}
        return
    evidence = r["evidence"]
    answer = resume_point(r["answer"])
    room = (settings.llm_token_limit * CHARS_PER_TOKEN - len(SYSTEM) - len(evidence["prompt"])
            - len(CONTINUE_RULES) - 100)
    shown, tail = answer, ""
    keep = int(max(room - CONTINUE_TOKENS * CHARS_PER_TOKEN, CONTINUE_MIN_TAIL))
    if len(answer) > keep:
        # Only the end fits: list the headings written before it, so finished sections are not written again
        shown = answer[-keep:]
        cut = shown.find("\n")
        shown = shown[cut + 1:] if 0 <= cut < len(shown) // 2 else shown
        headings = [h.strip("#* ") for h in answer[:len(answer) - len(shown)].splitlines() if HEADING.match(h.strip())]
        tail = (" (only its last part is shown above; the part before it is already written"
                + (f", with the sections: {'; '.join(headings)}" if headings else "") + ")")
    max_tokens = min(settings.llm_max_tokens, int((room - len(shown)) / CHARS_PER_TOKEN))
    if max_tokens < CONTINUE_MIN_TOKENS:
        yield "error", {"message": "The evidence prompt leaves no room to continue within LLM_TOKEN_LIMIT."}
        return
    messages = [{"role": "system", "content": SYSTEM},
                {"role": "user", "content": evidence["prompt"]},
                {"role": "assistant", "content": shown},
                {"role": "user", "content": CONTINUE_RULES.format(tail=tail)}]
    yield "resume", {"answer": answer}
    added, head, info = "", "", {}
    try:
        async for text in llm.stream_chat(messages, max_tokens=max_tokens, info=info):
            if isinstance(text, llm.Waiting):
                yield "wait", wait_event(text)
                continue
            if head is not None:        # hold the opening back until any repeat can be dropped (rejoin)
                head += text
                if len(head) < 80:
                    continue
                (answer, text), head = rejoin(answer, head), None
                yield "resume", {"answer": answer}
            added += text
            yield "token", {"text": text}
        if head:
            answer, added = rejoin(answer, head)
            yield "resume", {"answer": answer}
            yield "token", {"text": added}
    except Exception as e:
        log.exception("LLM continuation failed")
        yield "error", {"message": f"The language model did not respond ({settings.llm['provider']}): {e}"}
    if not added:
        return
    evidence["truncated"] = info.get("finish_reason") == "length"
    store.update_answer(rid, answer + added, evidence)
    yield "done", {"truncated": evidence["truncated"]}


def fit_prompt(build, articles):
    """The evidence prompt, shortened until it and the answer fit settings.llm_token_limit: abstracts are
    cut shorter and fewer GO terms listed step by step (SHORTER), then the last papers (chosen last, so lowest
    priority) are left out. Rich queries (insulin: 25 GO terms, 12 papers, KEGG) otherwise exceed a free
    tier's request limit and get no answer."""
    budget = (settings.llm_token_limit - settings.llm_max_tokens) * CHARS_PER_TOKEN - len(SYSTEM)
    steps = [(settings.max_abstract_chars, MAX_GO_TERMS)] + [s for s in SHORTER if s[0] < settings.max_abstract_chars]
    for chars, terms in steps:
        prompt = build(chars, terms, articles)
        if len(prompt) <= budget:
            break
    while len(prompt) > budget and articles:
        articles = articles[:-1]
        prompt = build(chars, terms, articles)
    if (chars, terms) != steps[0] or len(prompt) > budget:
        log.info("evidence prompt shortened to %d characters (abstracts %d, %d GO terms, %d papers; budget %d)",
                 len(prompt), chars, terms, len(articles), budget)
    return prompt


def shorten(answer, limit):
    """The answer within limit characters: its opening and its end (where the conclusions are), cut at line
    boundaries, with a note in between naming the sections left out. A follow-up sends the evidence prompt whole,
    so what the left-out middle drew on is still there."""
    if len(answer) <= limit:
        return answer

    def note(middle):
        left = [h.strip("#* ") for h in middle.splitlines() if HEADING.match(h.strip())]
        return ("\n[Part of this answer is left out here to fit the request limit"
                + (f", including: {'; '.join(left)}" if left else "") + ".]\n\n")

    keep = max(limit - len(note(answer)), 0) // 2       # a note never names more headings than the whole answer has
    head, tail = answer[:keep], (answer[len(answer) - keep:] if keep else "")
    i, j = head.rfind("\n"), tail.find("\n")
    head = head[:i + 1] if i >= keep // 2 else head
    tail = tail[j + 1:] if 0 <= j <= keep // 2 else tail
    return head + note(answer[len(head):len(answer) - len(tail)]) + tail


def fit_follow_up(prompt, answer, turns, sent):
    """(answer, earlier turns, reply max_tokens) for a follow-up request within settings.llm_token_limit (Groq's free
    tier: 8,000 tokens a request, prompt + reply; a long annotation plus the evidence prompt otherwise goes over).
    The evidence prompt and the new question always go whole, and the reply keeps FOLLOWUP_TOKENS. When the rest
    does not fit, the older earlier exchange goes first, then the answer is shortened (shorten); the last exchange
    goes too when even FOLLOWUP_MIN_ANSWER characters of the answer would not fit beside it. Below that, the reply's
    room shrinks."""
    room = settings.llm_token_limit * CHARS_PER_TOKEN - len(SYSTEM) - len(prompt) - len(sent) - TEMPLATE_CHARS

    def size(ts):
        return sum(len(t.get("sent", t["content"])) for t in ts)

    def free(ts):           # characters left for the answer beside these turns and the reply
        return room - FOLLOWUP_TOKENS * CHARS_PER_TOKEN - size(ts)

    while len(turns) > 2 and free(turns) < len(answer):
        turns = turns[2:]
    if turns and free(turns) < min(len(answer), FOLLOWUP_MIN_ANSWER):
        turns = []
    answer = shorten(answer, int(max(free(turns), FOLLOWUP_MIN_ANSWER)))
    return answer, turns, min(FOLLOWUP_TOKENS, int((room - size(turns) - len(answer)) / CHARS_PER_TOKEN))


async def follow_up(rid, message, user):
    r = store.get(rid)
    if not r:
        yield "error", {"message": "That result no longer exists."}
        return
    # Keep the system message and evidence prompt byte-identical to the original run, so a
    # local llama.cpp server can reuse its cached prompt instead of re-reading ~4k tokens.
    # The follow-up rules travel with each question instead.
    sent = f"{FOLLOWUP_RULES}\n\nFollow-up question: {message}"
    # The last two exchanges at most, and everything within LLM_TOKEN_LIMIT
    earlier = r["chat"][-4:]
    answer, turns, max_tokens = fit_follow_up(r["evidence"]["prompt"], r["answer"], earlier, sent)
    if max_tokens < FOLLOWUP_MIN_TOKENS:
        yield "error", {"message": "The evidence prompt leaves no room for a follow-up within LLM_TOKEN_LIMIT."}
        return
    if answer != r["answer"] or len(turns) < len(earlier):
        log.info("follow-up shortened to fit LLM_TOKEN_LIMIT: answer %d of %d characters, %d of %d earlier turns, "
                 "reply %d tokens", len(answer), len(r["answer"]), len(turns), len(earlier), max_tokens)
    messages = [{"role": "system", "content": SYSTEM},
                {"role": "user", "content": r["evidence"]["prompt"]},
                {"role": "assistant", "content": answer}]
    for turn in turns:
        messages.append({"role": turn["role"], "content": turn.get("sent", turn["content"])})
    messages.append({"role": "user", "content": sent})
    reply = ""
    try:
        async for text in llm.stream_chat(messages, max_tokens=max_tokens):
            if isinstance(text, llm.Waiting):
                yield "wait", wait_event(text)
                continue
            reply += text
            yield "token", {"text": text}
    except Exception as e:
        yield "error", {"message": f"The language model did not respond: {e}"}
        return
    r["chat"] += [{"role": "user", "content": message, "sent": sent, "by": user},
                  {"role": "assistant", "content": reply}]
    store.update_chat(rid, r["chat"])
    yield "done", {}
