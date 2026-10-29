"""Streaming chat against any OpenAI-compatible endpoint (llama.cpp, Ollama, Groq,
Gemini, OpenRouter, OpenAI). Provider is chosen with LLM_PROVIDER in .env."""

import asyncio
import logging
from dataclasses import dataclass
from urllib.parse import urlparse

import httpx
from openai import AsyncOpenAI, RateLimitError

from .config import settings

log = logging.getLogger(__name__)

_client = None


def client():
    global _client
    if _client is None:
        cfg = settings.llm
        host = urlparse(cfg["base_url"]).hostname or ""
        # A local server (or a docker-compose service name) must never go through an HTTP proxy.
        local = host in ("localhost", "127.0.0.1", "::1") or "." not in host
        http_client = httpx.AsyncClient(trust_env=False, timeout=600) if local else None
        _client = AsyncOpenAI(base_url=cfg["base_url"], api_key=settings.llm_api_key, timeout=600,
                              http_client=http_client)
    return _client


class ThinkFilter:
    """Qwen3-style models may emit <think>...</think> before the answer; hide it."""

    def __init__(self):
        self.buf = ""
        self.inside = False

    def feed(self, text):
        self.buf += text
        out = ""
        while self.buf:
            if self.inside:
                end = self.buf.find("</think>")
                if end < 0:
                    self.buf = self.buf[-8:]
                    return out
                self.buf = self.buf[end + 8:]
                self.inside = False
            else:
                start = self.buf.find("<think>")
                if start < 0:
                    # hold back a possible partial "<think" at the end of the chunk
                    keep = next((i for i in range(6, 0, -1) if self.buf.endswith("<think>"[:i])), 0)
                    out += self.buf[: len(self.buf) - keep]
                    self.buf = self.buf[len(self.buf) - keep:]
                    return out
                out += self.buf[:start]
                self.buf = self.buf[start + 7:]
                self.inside = True
        return out


def _extra(cfg):
    if cfg["provider"] in ("local", "ollama"):
        # Qwen3: answer directly instead of spending minutes "thinking" on CPU.
        return {"chat_template_kwargs": {"enable_thinking": False}}
    if "gpt-oss" in cfg["model"]:
        # Reasoning model: think briefly. The reasoning arrives in a separate field, never in the reply;
        # Groq can also leave it out of the response entirely.
        extra = {"reasoning_effort": "low"}
        if cfg["provider"] == "groq":
            extra["include_reasoning"] = False
        return extra
    return {}


@dataclass
class Waiting:
    """Yielded by stream_chat instead of text while it waits out the provider's rate limit, so the browser can say so."""
    seconds: float


async def stream_chat(messages, max_tokens=None, info=None):
    """Yield the reply's text, and a Waiting before each wait for a rate limit. If `info` is a dict, it gets the
    stream's finish_reason ("length" when the reply ran into max_tokens and was cut off)."""
    cfg = settings.llm
    for attempt in range(3):
        try:
            stream = await client().chat.completions.create(
                model=cfg["model"],
                messages=messages,
                stream=True,
                max_tokens=max_tokens or settings.llm_max_tokens,
                temperature=settings.llm_temperature,
                extra_body=_extra(cfg),
            )
            break
        except RateLimitError as e:
            # Free API tiers allow a few requests per minute; wait once or twice before giving up.
            wait = float(e.response.headers.get("retry-after") or 20)
            if attempt == 2 or wait > 60:
                raise RuntimeError(f"the free {cfg['provider']} quota is used up for now "
                                   f"(retry in about {wait:.0f} s)") from e
            log.warning("LLM rate limited; retrying in %.0f s", wait)
            yield Waiting(wait)
            await asyncio.sleep(wait)
    think = ThinkFilter()
    async for chunk in stream:
        if not chunk.choices:
            continue
        if info is not None and chunk.choices[0].finish_reason:
            info["finish_reason"] = chunk.choices[0].finish_reason
        delta = chunk.choices[0].delta.content or ""
        if delta and (text := think.feed(delta)):
            yield text


async def health():
    cfg = settings.llm
    try:
        models = await client().models.list()
        return {"ok": True, **cfg, "available": [m.id for m in models.data][:5]}
    except Exception as e:
        return {"ok": False, **cfg, "error": f"{type(e).__name__}: {e}"}
