"""FastAPI server: JSON + Server-Sent-Events API and the static web UI."""

import asyncio
import json
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import auth, llm, pipeline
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
    yield
    kg.close()


app = FastAPI(title="Peptide function annotator", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=STATIC), name="static")


def sse(gen):
    async def body():
        async for event, data in gen:
            yield f"event: {event}\ndata: {json.dumps(data)}\n\n"
    return StreamingResponse(body(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


class Login(BaseModel):
    username: str
    password: str


class AnnotateRequest(BaseModel):
    sequence: str = Field(max_length=5000)
    question: str | None = Field(default=None, max_length=1000)
    top_k: int | None = None
    skip_exact: bool = False


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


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
def login(body: Login):
    # Strip stray spaces picked up when copying a password from a terminal or email.
    user = auth.check_login(body.username.strip(), body.password.strip())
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
        "knowledge_graph": {"backend": kg.name, "ready": kg.ready, "error": kg.error},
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


@app.post("/api/results/{rid}/chat")
async def chat(rid: str, body: ChatRequest, user=Depends(auth.current_user)):
    _visible(rid, user)
    return sse(pipeline.follow_up(rid, body.message.strip(), user["username"]))
