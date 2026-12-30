# FUTURE PROVIDER — LOCAL LLM
# This adapter is intentionally inactive in Part 2.
# Future implementation may connect to the user's local LM Studio
# endpoint and Qwen model after separate hardware and quality testing.
# Do not initialize this adapter in the current Gemini-only release.
"""OpenAI-compatible client for LM Studio (http://localhost:1234/v1), Ollama and similar servers.

Kept from Part 1. Nothing imports this file, and `LLM()` refuses to start while
ACTIVE is False. To bring it back: give it the same `stream(segments, ...)`,
`health`, `check` and `budget_chars` methods as `gemini.Gemini`, pass it to
`Gateway`, and add its settings. The gateway's redaction then still applies.
"""
from __future__ import annotations

import json
import os
import time
from typing import AsyncIterator

import httpx

from ..errors import JarvisError, Unavailable
from ..settings import Settings, SettingsStore
from .text import strip_thinking

ACTIVE = False
CHARS_PER_TOKEN = 3.4  # deliberately low, so prompts fit


class LLM:
    def __init__(self, settings: SettingsStore, transport: httpx.AsyncBaseTransport | None = None):
        if not ACTIVE:
            raise RuntimeError("The local model adapter is switched off in this release.")
        self._settings, self._transport = settings, transport
        self.last: dict = {}  # real measurements from the last generation

    def _client(self, s: Settings, timeout: float) -> httpx.AsyncClient:
        headers = {}
        key = os.environ.get("JARVIS_MODEL_API_KEY")
        if key and not s.is_local:
            headers["Authorization"] = f"Bearer {key}"
        return httpx.AsyncClient(timeout=httpx.Timeout(timeout, connect=5), headers=headers, transport=self._transport,
                                 trust_env=not s.is_local, follow_redirects=False)

    async def models(self) -> list[str]:
        s = self._settings.get()
        try:
            async with self._client(s, 6) as c:
                r = await c.get(f"{s.endpoint}/models")
                r.raise_for_status()
                return [m["id"] for m in r.json().get("data", []) if isinstance(m.get("id"), str)]
        except (httpx.HTTPError, ValueError, AttributeError, TypeError) as e:
            raise Unavailable(f"No model server is answering at {s.endpoint}. Start it, then try again.") from e

    async def health(self) -> dict:
        s = self._settings.get()
        t = time.perf_counter()
        out = {"endpoint": s.endpoint, "local": s.is_local, "model": s.model, "models": [], "online": False, "ready": False}
        try:
            out["models"] = await self.models()
        except Unavailable as e:
            return {**out, "message": e.message}
        out.update(online=True, latency_ms=round((time.perf_counter() - t) * 1000))
        chat = [m for m in out["models"] if "embed" not in m.lower()]
        if not out["model"] and chat:
            out["model"] = chat[0]
        out["ready"] = out["model"] in out["models"]
        if not out["models"]:
            out["message"] = "The server is running but has no model loaded."
        elif not out["ready"]:
            out["message"] = f"{out['model']} isn't available on this server."
        return out

    async def _model(self, planner: bool) -> str:
        s = self._settings.get()
        if planner and s.planner_model:
            return s.planner_model
        if s.model:
            return s.model
        chat = [m for m in await self.models() if "embed" not in m.lower()]
        if not chat:
            raise Unavailable("The model server has no model loaded.")
        return chat[0]

    def budget_chars(self, reserve_tokens: int = 0) -> int:
        s = self._settings.get()
        return int(max(600, s.context_length - s.max_tokens - reserve_tokens - 200) * CHARS_PER_TOKEN)

    def fit(self, messages: list[dict]) -> list[dict]:
        """Keep the system prompt and the newest turns that fit."""
        room = self.budget_chars()
        head = [m for m in messages if m["role"] == "system"]
        room -= sum(len(m["content"]) for m in head)
        kept: list[dict] = []
        for m in reversed([m for m in messages if m["role"] != "system"]):
            if len(m["content"]) > room:
                if not kept:
                    kept.append({**m, "content": m["content"][: max(200, room)]})
                break
            kept.append(m)
            room -= len(m["content"])
        return head + kept[::-1]

    async def stream(self, messages: list[dict], *, planner: bool = False, max_tokens: int | None = None,
                     temperature: float | None = None, schema: dict | None = None) -> AsyncIterator[str]:
        s = self._settings.get()
        body = {"model": await self._model(planner), "messages": self.fit(messages), "stream": True,
                "temperature": s.temperature if temperature is None else temperature, "max_tokens": max_tokens or s.max_tokens}
        if schema:
            body["response_format"] = {"type": "json_schema", "json_schema": {"name": "proposal", "strict": True, "schema": schema}}
        t0, first, n = time.perf_counter(), None, 0
        try:
            async with self._client(s, s.timeout) as c:
                async with c.stream("POST", f"{s.endpoint}/chat/completions", json=body) as r:
                    if r.status_code in (400, 422, 500, 501) and schema:  # server without structured output
                        await r.aread()
                        async for part in self.stream(messages, planner=planner, max_tokens=max_tokens, temperature=temperature):
                            yield part
                        return
                    if r.status_code >= 400:
                        await r.aread()
                        raise JarvisError(f"The model server refused the request ({r.status_code}). Check the model and context length in Settings.")
                    async for line in r.aiter_lines():
                        if not line.startswith("data:"):
                            continue
                        data = line[5:].strip()
                        if data == "[DONE]":
                            break
                        try:
                            choice = (json.loads(data).get("choices") or [{}])[0]
                        except ValueError:
                            continue
                        piece = (choice.get("delta") or {}).get("content") or ""
                        if piece:
                            first = first or time.perf_counter()
                            n += 1
                            yield piece
        except httpx.TimeoutException as e:
            raise Unavailable(f"The model took longer than {s.timeout} seconds.") from e
        except httpx.HTTPError as e:
            raise Unavailable(f"Lost the connection to the model at {s.endpoint}.") from e
        end = time.perf_counter()
        if first:
            self.last = {"model": body["model"], "first_token_ms": round((first - t0) * 1000), "total_ms": round((end - t0) * 1000),
                         "chunks_per_second": round(n / max(end - first, 1e-3), 1)}

    async def complete(self, messages: list[dict], **kw) -> str:
        return strip_thinking("".join([p async for p in self.stream(messages, **kw)]))
