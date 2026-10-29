"""FastAPI server: JSON + Server-Sent-Events API and the static web UI."""

import asyncio
import json
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import auth, explore, literature, llm, pipeline, search
from .config import settings
from .kg import kg
from .retrieval import retriever

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
STATIC = Path(__file__).parent / "static"


@asynccontextmanager
async def lifespan(app):
    # Load the encoder + index in the background so the UI is reachable immediately.
    asyncio.get_running_loop().run_in_executor(None, retriever.load)
    kg.connect()
    if kg.ready:   # the knowledge-graph page opens on this map; build it before the first visit
        asyncio.get_running_loop().run_in_executor(None, explore.term_map)
    yield
    kg.close()


class UIFiles(StaticFiles):
    """The UI files change without a version in their URLs: browsers must check for a newer copy on every
    load (a 304 when unchanged), or an open page keeps running the old app.js after an update."""

    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        response.headers["Cache-Control"] = "no-cache"
        return response


app = FastAPI(title="Peptide function annotator", lifespan=lifespan)
app.mount("/static", UIFiles(directory=STATIC), name="static")


def sse(gen):
    async def body():
        async for event, data in gen:
            yield f"event: {event}\ndata: {json.dumps(data)}\n\n"
    return StreamingResponse(body(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


class Login(BaseModel):
    username: str = Field(max_length=100)
    password: str = Field(max_length=200)


class AnnotateRequest(BaseModel):
    sequence: str = Field(max_length=5000)
    question: str | None = Field(default=None, max_length=1000)
    top_k: int | None = None
    skip_exact: bool = False


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})


def set_session_cookie(resp, value, max_age):
    if not settings.cookie_cross_site:
        resp.set_cookie(auth.COOKIE, value, max_age=max_age, httponly=True, samesite="lax")
        return
    # Behind HTTPS inside another site's iframe (a Hugging Face Space page), the browser only sends
    # the session cookie if it is SameSite=None; Secure, plus Partitioned for Chrome's third-party
    # cookie rules. Starlette only writes Partitioned on Python 3.14+, so it is appended here.
    resp.set_cookie(auth.COOKIE, value, max_age=max_age, httponly=True, samesite="none", secure=True)
    name, header = resp.raw_headers[-1]
    resp.raw_headers[-1] = (name, header + b"; Partitioned")


@app.post("/api/login")
def login(body: Login, request: Request):
    # Strip stray spaces picked up when copying a password from a terminal or email. Behind the dev tunnel the
    # address is the visitor's when the tunnel forwards it (X-Forwarded-For), else the tunnel's own.
    user = auth.login(body.username.strip(), body.password.strip(), request.client.host if request.client else "?")
    if not user:
        raise HTTPException(401, "Wrong username or password.")
    resp = JSONResponse(user)
    set_session_cookie(resp, auth.make_cookie(user["username"]), settings.session_hours * 3600)
    return resp


@app.post("/api/logout")
def logout():
    resp = JSONResponse({"ok": True})
    set_session_cookie(resp, "", 0)
    return resp


@app.get("/api/me")
def me(user=Depends(auth.current_user)):
    return {**user, "auth_enabled": settings.auth_enabled}


@app.get("/api/health")
async def health():
    if not kg.ready:
        kg.connect()
    return {
        "retriever": {"ready": retriever.ready, "error": retriever.error, "finetuned": retriever.finetuned,
                      "vectors": retriever.index.ntotal if retriever.ready else None,
                      "pooling": settings.pooling},
        "knowledge_graph": {"backend": kg.name, "ready": kg.ready, "error": kg.error, "kegg": kg.kegg},
        "llm": await llm.health(),
    }


@app.post("/api/annotate")
async def annotate(body: AnnotateRequest, user=Depends(auth.current_user)):
    auth.check_rate(user)
    return sse(pipeline.annotate(body.sequence, body.question, body.top_k, user["username"],
                                  body.skip_exact))


def _visible(rid, user):
    r = pipeline.store.get(rid)
    if not r or (user["role"] != "admin" and r["user"] != user["username"]):
        raise HTTPException(404, "Result not found.")
    return r


@app.get("/api/results")
def results(user=Depends(auth.current_user)):
    return pipeline.store.recent(user["username"])


@app.get("/api/results/{rid}")
def result(rid: str, user=Depends(auth.current_user)):
    r = _visible(rid, user)
    r["evidence"].pop("prompt", None)
    return r


@app.get("/api/results/{rid}/prompt")
def result_prompt(rid: str, user=Depends(auth.current_user)):
    return {"prompt": _visible(rid, user)["evidence"]["prompt"]}


@app.get("/api/papers")
async def papers(pmids: str = Query("", max_length=2000), user=Depends(auth.current_user)):
    """Title, journal and year of the papers behind one GO term (the GO table's paper lists), from PubMed, cached."""
    ids = [p for p in dict.fromkeys(x.strip() for x in pmids.split(",")) if p.isdigit()][:60]
    recs = await literature.paper_records(ids) if ids else {}
    return {p: {k: r.get(k) for k in ("title", "journal", "year", "doi")} for p, r in recs.items()}


@app.get("/api/results/{rid}/literature")
async def result_literature(rid: str, q: str = Query("", max_length=500), user=Depends(auth.current_user)):
    """Literature tab: PubMed, bioRxiv/medRxiv, Semantic Scholar and OpenAlex, independent of the knowledge graph."""
    return await search.for_run(_visible(rid, user), q)


# ---------- knowledge-graph explorer ----------

async def _graph(fn, *args):
    if not kg.ready:
        kg.connect()
    if not kg.ready:
        raise HTTPException(503, f"Knowledge graph ({kg.name}) is not reachable: {kg.error}")
    return await asyncio.to_thread(fn, *args)


async def _with_names(proteins):
    names = await literature.protein_names([p["uniprot_id"] for p in proteins])
    for p in proteins:
        p.update(names.get(p["uniprot_id"], {}))


@app.get("/api/kg/stats")
async def kg_stats(user=Depends(auth.current_user)):
    return await _graph(explore.stats)


@app.get("/api/kg/map")
async def kg_map(aspect: str | None = Query(None, pattern="^(BP|MF|CC)$"), size: int = 150,
                 user=Depends(auth.current_user)):
    if size not in explore.MAP_SIZES:
        raise HTTPException(422, f"size must be one of {explore.MAP_SIZES}")
    return await _graph(explore.term_map, aspect, size)


@app.get("/api/kg/search")
async def kg_search(q: str = Query("", max_length=100), user=Depends(auth.current_user)):
    r = await _graph(explore.search, q)
    await _with_names(r["proteins"])
    return r


@app.get("/api/kg/protein/{acc}")
async def kg_protein(acc: str, user=Depends(auth.current_user)):
    r = await _graph(explore.protein, acc.strip().upper())
    if not r:
        raise HTTPException(404, f"{acc} is not in the knowledge graph.")
    rec, _ = await asyncio.gather(literature.protein_record(r["protein"]["uniprot_id"]), _with_names(r["similar"]))
    r["uniprot"] = {k: rec.get(k) for k in ("protein_name", "gene_names", "organism", "function")}
    return r


@app.get("/api/kg/go/{go_id}")
async def kg_go(go_id: str, offset: int = Query(0, ge=0), user=Depends(auth.current_user)):
    r = await _graph(explore.go_term, go_id.strip().upper(), offset)
    if not r:
        raise HTTPException(404, f"{go_id} is not in the knowledge graph.")
    recs, _ = await asyncio.gather(literature.paper_records([p["pmid"] for p in r["papers"]]), _with_names(r["proteins"]))
    for p in r["papers"]:
        p.update({k: recs.get(p["pmid"], {}).get(k) for k in ("title", "journal", "year")})
    return r


@app.get("/api/kg/paper/{pmid}")
async def kg_paper(pmid: int, user=Depends(auth.current_user)):
    r = await _graph(explore.paper, pmid)
    if not r:
        raise HTTPException(404, f"PMID {pmid} supports no GO annotation in the knowledge graph.")
    accs = list(dict.fromkeys(p["uniprot_id"] for t in r["terms"] for p in t["proteins"]))
    recs, names = await asyncio.gather(literature.paper_records([pmid]), literature.protein_names(accs[:100]))
    r["record"] = recs.get(str(pmid), {})
    r["names"] = names
    return r


@app.get("/api/kg/ko/{ko}")
async def kg_ko(ko: str, offset: int = Query(0, ge=0), user=Depends(auth.current_user)):
    r = await _graph(explore.ko, ko.strip().upper(), offset)
    if not r:
        raise HTTPException(404, f"{ko} is not in the knowledge graph (KEGG is a local-only layer).")
    await _with_names(r["proteins"])
    return r


@app.get("/api/kg/pathway/{map_id}")
async def kg_pathway(map_id: str, offset: int = Query(0, ge=0), user=Depends(auth.current_user)):
    map_id = map_id.strip().lower()
    r = await _graph(explore.pathway, map_id if map_id.startswith("map") else "map" + map_id, offset)
    if not r:
        raise HTTPException(404, f"{map_id} is not in the knowledge graph (KEGG is a local-only layer).")
    await _with_names(r["proteins"])
    return r


@app.post("/api/results/{rid}/chat")
async def chat(rid: str, body: ChatRequest, user=Depends(auth.current_user)):
    _visible(rid, user)
    auth.check_rate(user)
    return sse(pipeline.follow_up(rid, body.message.strip(), user["username"]))


@app.post("/api/results/{rid}/continue")
async def continue_answer(rid: str, user=Depends(auth.current_user)):
    if not _visible(rid, user)["evidence"].get("truncated"):
        raise HTTPException(409, "That answer is complete.")
    auth.check_rate(user)
    return sse(pipeline.continue_answer(rid, user["username"]))
