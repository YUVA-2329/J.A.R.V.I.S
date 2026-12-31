"""Google Gemini, the only active model provider. Reached only through security/gateway.py."""
from __future__ import annotations

import asyncio
import json
import random
import re
import time
from typing import AsyncIterator

import httpx

from ..db import Database
from ..errors import JarvisError, TimedOut, Unavailable
from ..security import keystore
from ..settings import SettingsStore

BASE = "https://generativelanguage.googleapis.com/v1beta"  # fixed on purpose: there is no setting for it
OLLAMA_BASE = "http://127.0.0.1:11434"
API_VERSION = "v1beta REST"
MAX_CHARS = 60_000      # most text in one request
ATTEMPTS = 3
MAX_WAIT = 8.0
BLOCKED = {"SAFETY", "RECITATION", "BLOCKLIST", "PROHIBITED_CONTENT", "SPII", "LANGUAGE"}
CHECK = "Reply with exactly: JARVIS_GEMINI_OK"


class Retry(Exception):
    def __init__(self, error: JarvisError, wait: float = 0):
        self.error, self.wait = error, wait


def classify(status: int, body: str) -> Exception:
    """Google's reply as a safe error. Its text is never passed on, since it can echo the request."""
    try:
        err = json.loads(body)
        err = (err[0] if isinstance(err, list) else err).get("error", {})
    except (ValueError, AttributeError, IndexError):
        err = {}
    blob = json.dumps(err)
    if "API_KEY_INVALID" in blob or status == 401 or (status == 400 and "api key" in blob.lower()):
        return JarvisError("Google didn't accept the Gemini key. Create a new one in Google AI Studio and save it in AI model.", "PROVIDER_KEY_INVALID")
    if status == 403:
        return JarvisError("This Gemini key isn't allowed to use that model, or it was blocked. Check it in Google AI Studio.", "PROVIDER_PERMISSION_DENIED")
    if status == 404:
        return JarvisError("Google doesn't offer that Gemini model any more. Pick another in AI model.", "PROVIDER_MODEL_UNAVAILABLE")
    if status == 429:
        if re.search(r"PerDay|per day", blob):
            return Unavailable("You've used today's Gemini allowance. It resets tomorrow, or you can add billing in Google AI Studio.", "PROVIDER_QUOTA_EXCEEDED")
        m = re.search(r'"retryDelay":\s*"([\d.]+)s"', blob)
        return Retry(Unavailable("Gemini is getting requests too quickly. Wait a minute, then try again.", "PROVIDER_RATE_LIMITED"), float(m[1]) if m else 0)
    if status >= 500:
        return Retry(Unavailable("Gemini is having trouble right now. Try again in a minute.", "PROVIDER_UNAVAILABLE"))
    return JarvisError("Gemini refused that request.", "PROVIDER_BAD_REQUEST")


class Gemini:
    def __init__(self, settings: SettingsStore, db: Database, transport: httpx.AsyncBaseTransport | None = None, sleep=asyncio.sleep):
        self._settings, self._db, self._transport, self._sleep = settings, db, transport, sleep
        self._thinking = True
        self.last: dict = {}

    @property
    def info(self) -> dict:
        m = self._settings.get().model
        if m.startswith("ollama:"):
            return {"name": "Ollama (Local)", "host": "127.0.0.1:11434", "model": m.removeprefix("ollama:"), "api": "Ollama REST"}
        return {"name": "Google Gemini", "host": "generativelanguage.googleapis.com", "model": m, "api": API_VERSION}

    def budget_chars(self, reserve_tokens: int = 0) -> int:
        return MAX_CHARS - reserve_tokens * 4

    def _client(self, key: str, timeout: float) -> httpx.AsyncClient:
        return httpx.AsyncClient(timeout=httpx.Timeout(timeout, connect=10), headers={"x-goog-api-key": key}, transport=self._transport, follow_redirects=False)

    @staticmethod
    def _key() -> str:
        key, _ = keystore.load()
        if not key:
            raise Unavailable("Gemini isn't set up yet. Add your key in AI model.", "PROVIDER_KEY_MISSING")
        return key

    def _body(self, segments, schema, max_tokens, temperature) -> dict:
        s = self._settings.get()
        if sum(len(x.text) for x in segments) > MAX_CHARS + 20_000:
            raise JarvisError("That's too much text for one request.", "PROVIDER_REQUEST_TOO_LARGE")
        contents: list[dict] = []
        for x in segments:
            if x.role == "system" or not x.text.strip():
                continue
            role = "model" if x.role == "assistant" else "user"
            if contents and contents[-1]["role"] == role:
                contents[-1]["parts"].append({"text": x.text})
            else:
                contents.append({"role": role, "parts": [{"text": x.text}]})
        while contents and contents[0]["role"] != "user":
            contents.pop(0)
        conf = {"temperature": s.temperature if temperature is None else temperature, "maxOutputTokens": (max_tokens or s.max_tokens) + 2048}  # room for hidden reasoning
        if self._thinking:
            conf["thinkingConfig"] = {"thinkingLevel": "low"}
        if schema:
            conf.update(responseMimeType="application/json", responseSchema=schema)
        body = {"contents": contents, "generationConfig": conf}
        if sys_ := "\n\n".join(x.text for x in segments if x.role == "system"):
            body["systemInstruction"] = {"parts": [{"text": sys_}]}
        return body

    async def _once(self, key: str, model: str, body: dict, timeout: float, schema) -> AsyncIterator[str]:
        finish, seen = "", False
        async with self._client(key, timeout) as c:
            async with c.stream("POST", f"{BASE}/models/{model}:streamGenerateContent", params={"alt": "sse"}, json=body) as r:
                if r.status_code != 200:
                    text = (await r.aread())[:20_000].decode("utf-8", "replace")
                    if r.status_code == 400 and self._thinking and re.search(r"(?i)thinking", text):
                        self._thinking = False  # an older model without that option
                        raise Retry(JarvisError("Gemini refused that request.", "PROVIDER_BAD_REQUEST"))
                    raise classify(r.status_code, text)
                async for line in r.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    try:
                        d = json.loads(line[5:])
                        if (d.get("promptFeedback") or {}).get("blockReason"):
                            raise JarvisError("Google declined to answer that.", "PROVIDER_BLOCKED")
                        cand = (d.get("candidates") or [{}])[0]
                        parts = (cand.get("content") or {}).get("parts") or []
                        finish = cand.get("finishReason") or finish
                        for p in parts:
                            if not p.get("thought") and isinstance(p.get("text"), str) and p["text"]:
                                seen = True
                                yield p["text"]
                    except (ValueError, AttributeError, TypeError, IndexError) as e:
                        raise JarvisError("Gemini sent a reply JARVIS couldn't read. Try again.", "PROVIDER_BAD_RESPONSE") from e
        if finish in BLOCKED:
            raise JarvisError("Google declined to answer that.", "PROVIDER_BLOCKED")
        if finish == "MAX_TOKENS" and seen and not schema:
            yield "\n\n(The answer was cut off at the length limit.)"
        if not seen:
            raise JarvisError("Gemini returned an empty answer. Try again.", "PROVIDER_BAD_RESPONSE")

    async def _ollama_once(self, model: str, segments, schema, max_tokens, temperature, timeout: float) -> AsyncIterator[str]:
        s = self._settings.get()
        messages = [{"role": x.role if x.role in ("system", "assistant") else "user", "content": x.text} for x in segments if x.text.strip()]
        payload: dict = {
            "model": model,
            "messages": messages,
            "stream": True,
            "options": {
                "temperature": s.temperature if temperature is None else temperature,
                "num_predict": max_tokens or s.max_tokens,
            },
        }
        if schema:
            payload["format"] = "json"
        seen = False
        async with httpx.AsyncClient(timeout=httpx.Timeout(max(float(timeout), 90.0), connect=5), transport=self._transport, follow_redirects=False) as c:
            async with c.stream("POST", f"{OLLAMA_BASE}/api/chat", json=payload) as r:
                if r.status_code != 200:
                    text = (await r.aread())[:2000].decode("utf-8", "replace")
                    if r.status_code == 404:
                        raise JarvisError(f"Ollama model '{model}' isn't pulled yet. Run: ollama pull {model}", "PROVIDER_MODEL_UNAVAILABLE")
                    raise JarvisError(f"Ollama returned HTTP {r.status_code}: {text}", "PROVIDER_BAD_REQUEST")
                async for line in r.aiter_lines():
                    if not line.strip():
                        continue
                    try:
                        d = json.loads(line)
                        if d.get("error"):
                            raise JarvisError(f"Ollama error: {d['error']}", "PROVIDER_BAD_REQUEST")
                        piece = (d.get("message") or {}).get("content") or ""
                        if piece:
                            seen = True
                            yield piece
                    except (ValueError, AttributeError, TypeError) as e:
                        raise JarvisError("Ollama sent a reply JARVIS couldn't read. Try again.", "PROVIDER_BAD_RESPONSE") from e
        if not seen:
            raise JarvisError("Ollama returned an empty answer. Try again.", "PROVIDER_BAD_RESPONSE")

    async def _ollama_tags(self) -> tuple[bool, list[str]]:
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(1.5, connect=1.0), transport=self._transport, follow_redirects=False) as c:
                r = await c.get(f"{OLLAMA_BASE}/api/tags")
            if r.status_code != 200:
                return False, []
            return True, [m["name"] for m in r.json().get("models", []) if isinstance(m.get("name"), str)]
        except (httpx.HTTPError, ValueError, TypeError, AttributeError):
            return False, []

    async def stream(self, segments, *, schema=None, max_tokens=None, temperature=None, planner=False) -> AsyncIterator[str]:
        s = self._settings.get()
        model = (s.planner_model if planner else "") or s.model
        if model.startswith("ollama:"):
            local_name = model.removeprefix("ollama:")
            t0, first = time.perf_counter(), None
            try:
                async for piece in self._ollama_once(local_name, segments, schema, max_tokens, temperature, s.timeout):
                    first = first or time.perf_counter()
                    yield piece
                end = time.perf_counter()
                self.last = {"model": model, "first_token_ms": round(((first or end) - t0) * 1000), "total_ms": round((end - t0) * 1000), "attempts": 1}
                self._note("connected")
                return
            except httpx.TimeoutException as e:
                err = TimedOut(f"Ollama took longer than {s.timeout} seconds.", "PROVIDER_TIMEOUT")
                self._note(err.code)
                raise err from e
            except httpx.HTTPError as e:
                err = Unavailable("JARVIS can't reach Ollama at http://127.0.0.1:11434. Start Ollama and try again.", "PROVIDER_OFFLINE")
                self._note(err.code)
                raise err from e
            except JarvisError as e:
                self._note(e.code)
                raise
        key = self._key()
        t0, first, n = time.perf_counter(), None, 0
        for attempt in range(1, ATTEMPTS + 1):
            wait = 0.0
            try:
                async for piece in self._once(key, model, self._body(segments, schema, max_tokens, temperature), s.timeout, schema):
                    first = first or time.perf_counter()
                    n += len(piece)
                    yield piece
                end = time.perf_counter()
                self.last = {"model": model, "first_token_ms": round(((first or end) - t0) * 1000), "total_ms": round((end - t0) * 1000), "attempts": attempt}
                self._note("connected")
                return
            except Retry as e:
                error, wait = e.error, e.wait
            except httpx.TimeoutException as e:
                error = TimedOut(f"Gemini took longer than {s.timeout} seconds.", "PROVIDER_TIMEOUT")
                error.__cause__ = e
                if not isinstance(e, httpx.ConnectTimeout):
                    raise error from e  # already waited the full time once
            except httpx.HTTPError as e:
                error = Unavailable("JARVIS can't reach Gemini. Check your internet connection.", "PROVIDER_OFFLINE")
                error.__cause__ = e
            except JarvisError as e:
                self._note(e.code)
                raise
            # Never repeat a request once part of the answer has been shown, or for longer than is useful.
            pause = max(wait, 0.6 * 2 ** (attempt - 1) + random.random() * 0.3)
            if first is not None or attempt == ATTEMPTS or pause > MAX_WAIT:
                self._note(error.code)
                raise error
            await self._sleep(pause)

    # ---- status ----
    def _note(self, status: str) -> None:
        self._db.set("provider_status", {"status": status, "at": time.time(), "model": self._settings.get().model})

    async def embed(self, text: str) -> list[float]:
        """Generate a local embedding vector using the configured Ollama embedding model."""
        m = self._settings.get().embedding_model or "ollama:qwen3-embedding:0.6b"
        local_name = m.removeprefix("ollama:")
        async with httpx.AsyncClient(timeout=httpx.Timeout(90.0, connect=5), transport=self._transport, follow_redirects=False) as c:
            r = await c.post(f"{OLLAMA_BASE}/api/embed", json={"model": local_name, "input": text})
            r.raise_for_status()
            d = r.json()
            embs = d.get("embeddings") or []
            return list(embs[0]) if embs else list(d.get("embedding") or [])

    async def health(self, live: bool = False) -> dict:
        s = self._settings.get()
        local_models: list[str] = []
        if s.model.startswith("ollama:") or self._transport is None:
            ollama_ok, local_models = await self._ollama_tags()
        else:
            ollama_ok = False
        if s.model.startswith("ollama:"):
            local_name = s.model.removeprefix("ollama:")
            has_model = ollama_ok and (local_name in local_models or f"{local_name}:latest" in local_models)
            st = "connected" if has_model else ("PROVIDER_MODEL_UNAVAILABLE" if ollama_ok else "PROVIDER_OFFLINE")
            msg = "" if has_model else (f"Ollama is running, but '{local_name}' isn't pulled yet." if ollama_ok else "Ollama isn't running on http://127.0.0.1:11434.")
            return {"provider": "Ollama (Local)", "model": s.model, "configured": True, "key_source": "local Ollama", "status": st,
                    "checked_at": time.time() if has_model else None, "ready": has_model, "message": msg, "local_models": local_models}
        key, source = keystore.load()
        note = self._db.get("provider_status") or {}
        st = "no_key" if not key else note.get("status", "unchecked")
        bad = {"no_key": "Add your Gemini key to start using the AI.", "PROVIDER_KEY_INVALID": "Google didn't accept the saved key.", "PROVIDER_PERMISSION_DENIED": "The saved key isn't allowed to use this model.",
               "PROVIDER_MODEL_UNAVAILABLE": "Google doesn't offer this model any more.", "PROVIDER_QUOTA_EXCEEDED": "Today's Gemini allowance is used up.", "PROVIDER_OFFLINE": "The last request couldn't reach Google."}
        out = {"provider": "Google Gemini", "model": s.model, "configured": bool(key), "key_source": source, "status": st, "checked_at": note.get("at") if key else None,
               "ready": bool(key) and st not in ("PROVIDER_KEY_INVALID", "PROVIDER_PERMISSION_DENIED", "PROVIDER_MODEL_UNAVAILABLE"), "message": bad.get(st, ""), "local_models": local_models}
        if live and key:
            out["models"] = await self.models()
        return out

    async def models(self) -> list[str]:
        try:
            async with self._client(self._key(), 15) as c:
                r = await c.get(f"{BASE}/models", params={"pageSize": 200})
            if r.status_code != 200:
                e = classify(r.status_code, r.text[:20_000])
                raise e.error if isinstance(e, Retry) else e
            rows = r.json().get("models", [])
            names = [m["name"].removeprefix("models/") for m in rows if "generateContent" in m.get("supportedGenerationMethods", [])]
        except httpx.HTTPError as e:
            raise Unavailable("JARVIS can't reach Gemini. Check your internet connection.", "PROVIDER_OFFLINE") from e
        except (ValueError, KeyError, AttributeError, TypeError) as e:
            raise JarvisError("Gemini sent a reply JARVIS couldn't read. Try again.", "PROVIDER_BAD_RESPONSE") from e
        return [n for n in names if re.match(r"gemini-", n) and not re.search(r"tts|image|live|audio|embed|robotics|computer|omni", n)]

    async def check(self) -> dict:
        """One small real request. Only the model's own answer counts as success."""
        from ..security.gateway import Segment

        t, model = time.time(), self._settings.get().model
        pname = "Ollama (Local)" if model.startswith("ollama:") else "Google Gemini"
        out = {"provider": pname, "model": model, "at": t, "status": "", "latency_ms": None, "message": ""}
        try:
            text = "".join([p async for p in self.stream([Segment("instructions", CHECK)], max_tokens=64, temperature=0)])
            ok = "JARVIS_GEMINI_OK" in text
            out.update(status="connected" if ok else "PROVIDER_BAD_RESPONSE", latency_ms=round((time.time() - t) * 1000), message=f"{pname} answered correctly." if ok else f"{pname} answered, but not as expected. Try again.")
        except JarvisError as e:
            out.update(status=e.code, message=e.message)
        self._note(out["status"])
        return out
