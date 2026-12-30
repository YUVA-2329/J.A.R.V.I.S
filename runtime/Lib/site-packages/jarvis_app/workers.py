"""Bounded threads for blocking work, so the window never freezes and work never piles up without limit."""
from __future__ import annotations

import asyncio
import functools
import os
import threading
from concurrent.futures import ThreadPoolExecutor

from .errors import Busy, TimedOut


class Workers:
    """`run` for ordinary work, `quick` for small things that must not wait behind a long scan."""

    def __init__(self, size: int | None = None, queue: int = 16):
        self.size = size or min(6, max(2, (os.cpu_count() or 4) // 2))
        self.queue = queue
        self._main = ThreadPoolExecutor(self.size, thread_name_prefix="work")
        self._quick = ThreadPoolExecutor(2, thread_name_prefix="quick")
        self._lock = threading.Lock()
        self._used = self._peak = 0

    async def run(self, fn, *args, timeout: float = 120, **kw):
        with self._lock:
            if self._used >= self.size + self.queue:
                raise Busy("JARVIS is busy with other work. Try again in a moment.")
            self._used += 1
            self._peak = max(self._peak, self._used)
        try:
            fut = self._main.submit(functools.partial(fn, *args, **kw))
        except RuntimeError as e:
            self._free()
            raise Busy("JARVIS is closing.") from e
        fut.add_done_callback(lambda _: self._free())  # a slot stays taken until the thread really ends
        try:
            return await asyncio.wait_for(asyncio.shield(asyncio.wrap_future(fut)), timeout)
        except asyncio.TimeoutError as e:
            if fut.done():
                raise
            fut.cancel()
            raise TimedOut("That took too long, so I stopped waiting.") from e
        except asyncio.CancelledError:
            fut.cancel()  # if it already started, its own cancel check ends it
            raise

    def _free(self) -> None:
        with self._lock:
            self._used -= 1

    async def quick(self, fn, *args, **kw):
        return await asyncio.get_running_loop().run_in_executor(self._quick, functools.partial(fn, *args, **kw))

    def status(self) -> dict:
        with self._lock:
            return {"threads": self.size, "queue": self.queue, "in_use": self._used, "most_used": self._peak}

    def close(self) -> None:
        self._main.shutdown(wait=False, cancel_futures=True)
        self._quick.shutdown(wait=False, cancel_futures=True)
