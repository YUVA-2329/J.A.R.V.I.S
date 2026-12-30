"""The only way to reach a language model.

Every request is a list of `Segment`s, each labelled with where its text came
from. The gateway removes secrets from all of them, refuses private sources
that weren't approved for this exact task and text, records what category was
sent, and treats the reply as untrusted text. Nothing else in the program
imports a provider.
"""
from __future__ import annotations

import hashlib
import logging
import threading
import time
from dataclasses import dataclass, field
from typing import AsyncIterator, Literal

from ..db import Database, new_id
from ..errors import Denied, JarvisError
from .policy import OPEN_SOURCES, PRIVATE_SOURCES
from .redact import MASK, redact, redact_parts

log = logging.getLogger("jarvis")


@dataclass(frozen=True)
class Segment:
    source: str
    text: str
    role: Literal["system", "user", "assistant"] = "user"


@dataclass
class Consent:
    """What the user agreed to send, for one task. Each piece of text is spent when sent."""

    task_id: str
    hashes: dict[str, int]
    expires: float
    to: tuple[str, str] = ("", "")  # address and model the user was shown
    derived: bool = False  # set once used, so notes made from the approved text can be summarised


def digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


@dataclass
class Request:
    task_id: str
    purpose: str
    segments: list[Segment]
    schema: dict | None = None
    max_tokens: int | None = None
    temperature: float | None = None
    planner: bool = False
    id: str = field(default_factory=new_id)


class Gateway:
    def __init__(self, provider, db: Database, clock=time.time):
        self.__provider, self._db, self._clock = provider, db, clock
        self._consents: dict[str, Consent] = {}
        self._lock = threading.Lock()

    # ---- consent ----
    def _to(self) -> tuple[str, str]:
        i = self.__provider.info
        return i["host"], i["model"]

    def allow(self, task_id: str, texts: list[str], shown: dict | None = None, minutes: float = 10) -> None:
        """Record consent. Called only after an approval has been consumed. The time covers a long document sent in parts."""
        hashes: dict[str, int] = {}
        for t in texts:
            hashes[digest(redact(t))] = hashes.get(digest(redact(t)), 0) + 1
        with self._lock:
            self._consents[task_id] = Consent(task_id, hashes, self._clock() + minutes * 60, (shown["host"], shown["model"]) if shown else self._to())
        self._db.audit("transfer_consent", f"task={task_id} pieces={len(texts)}")

    def end(self, task_id: str) -> None:
        """Consent never outlives its task."""
        with self._lock:
            self._consents.pop(task_id, None)

    def _consent(self, task_id: str) -> Consent:
        c = self._consents.get(task_id)
        if c is None or self._clock() > c.expires:
            raise Denied("That would send private content without your approval, so I stopped.", "POLICY_EXTERNAL_TRANSFER_DENIED")
        if c.to != self._to():
            raise Denied("The AI model changed after you approved this, so nothing was sent.", "POLICY_EXTERNAL_TRANSFER_DENIED")
        return c

    def _spend(self, req: Request, private: list[Segment]) -> None:
        with self._lock:
            c = self._consent(req.task_id)
            need = [digest(s.text) for s in private]
            for h in need:
                if c.hashes.get(h, 0) < need.count(h):
                    raise Denied("The content isn't what you approved, so nothing was sent.", "POLICY_EXTERNAL_TRANSFER_DENIED")
            for h in need:
                c.hashes[h] -= 1
            c.derived = True

    # ---- requests ----
    async def stream(self, req: Request) -> AsyncIterator[str]:
        clean, private = [], []
        joined = redact_parts([redact(s.text) for s in req.segments])  # also catches a secret split between two pieces
        for s, text in zip(req.segments, joined):
            if s.source not in OPEN_SOURCES | PRIVATE_SOURCES | {"derived"}:
                raise JarvisError("Unlabelled text can't be sent to the model.", "POLICY_EXTERNAL_TRANSFER_DENIED")
            # Private text is sent exactly as it was shown. Its own secrets were removed before that.
            seg = Segment(s.source, redact(s.text) if s.source in PRIVATE_SOURCES else text, s.role)
            clean.append(seg)
            if s.source in PRIVATE_SOURCES:
                private.append(seg)
        cats = sorted({s.source for s in clean})
        masked = sum(s.text.count(MASK) for s in clean)
        try:
            if any(s.source == "derived" for s in clean):
                with self._lock:
                    c = self._consent(req.task_id)
                    if not c.derived:
                        raise Denied("That would send private content without your approval, so I stopped.", "POLICY_EXTERNAL_TRANSFER_DENIED")
            if private:
                self._spend(req, private)
        except Denied:
            self._db.audit("transfer_denied", f"request={req.id} task={req.task_id} purpose={req.purpose} categories={','.join(cats)}")
            raise
        self._db.audit("model_request", f"request={req.id} task={req.task_id} purpose={req.purpose} categories={','.join(cats)} masked={masked} chars={sum(len(s.text) for s in clean)}")
        try:
            async for piece in self.__provider.stream(clean, schema=req.schema, max_tokens=req.max_tokens, temperature=req.temperature, planner=req.planner):
                yield piece
        except JarvisError as e:
            self._db.audit("model_failed", f"request={req.id} code={e.code}")
            raise
        self._db.audit("model_ok", f"request={req.id}")

    async def complete(self, req: Request) -> str:
        from ..brain.text import strip_thinking

        return strip_thinking("".join([p async for p in self.stream(req)]))

    # ---- provider facts, none of which carry user content ----
    async def health(self, live: bool = False) -> dict:
        return await self.__provider.health(live)

    async def check(self) -> dict:
        out = await self.__provider.check()
        self._db.audit("provider_check", f"result={out['status']} model={out['model']}")
        return out

    def budget_chars(self, reserve_tokens: int = 0) -> int:
        return self.__provider.budget_chars(reserve_tokens)

    @property
    def last(self) -> dict:
        return self.__provider.last

    @property
    def info(self) -> dict:
        return self.__provider.info
