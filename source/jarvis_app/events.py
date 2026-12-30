"""Typed in-process event bus feeding the /api/events stream."""
from __future__ import annotations

import asyncio
import json
import threading
from typing import Any


class EventBus:
    def __init__(self) -> None:
        self._subs: set[asyncio.Queue] = set()
        self._lock = threading.Lock()
        self.loop: asyncio.AbstractEventLoop | None = None

    def publish(self, type_: str, **data: Any) -> None:
        """Safe to call from any thread."""
        payload = json.dumps({"type": type_, **data}, default=str)
        with self._lock:
            subs = list(self._subs)
        loop = self.loop
        if not subs or loop is None or loop.is_closed():
            return

        def push() -> None:
            for q in subs:
                if q.full():
                    q.get_nowait()  # a stalled window loses old events, never blocks work
                q.put_nowait(payload)

        try:
            loop.call_soon_threadsafe(push)
        except RuntimeError:
            pass

    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=1000)
        with self._lock:
            self._subs.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        with self._lock:
            self._subs.discard(q)
