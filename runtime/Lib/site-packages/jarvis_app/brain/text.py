"""Cleaning model output before anyone sees it."""
from __future__ import annotations

import re

_OPEN = ("<think>", "<thinking>", "<thought>", "<reasoning>")
_CLOSE = ("</think>", "</thinking>", "</thought>", "</reasoning>")
_NAMES = "think|thinking|thought|reasoning"


def strip_thinking(text: str) -> str:
    """Remove hidden reasoning, including blocks that were cut off before they closed."""
    text = re.sub(rf"<({_NAMES})>.*?</\1>", "", text, flags=re.S)
    text = re.sub(rf"^.*?</(?:{_NAMES})>", "", text, flags=re.S)       # opened before the text began
    text = re.sub(rf"<(?:{_NAMES})>.*\Z", "", text, flags=re.S)        # never closed
    text = re.sub(r"</?(?:t(?:h(?:i(?:n(?:k(?:i(?:n(?:g)?)?)?)?)?)?)?|r(?:easoning?)?)?\Z", "", text)  # half a tag
    return text.strip()


class ThinkFilter:
    """The same for a live stream, with tags split across pieces."""

    def __init__(self) -> None:
        self._buf, self._in = "", False

    def feed(self, piece: str) -> str:
        self._buf += piece
        out = ""
        while True:
            tags = _CLOSE if self._in else _OPEN
            hits = [(i, t) for t in tags if (i := self._buf.find(t)) >= 0]
            if hits:
                i, t = min(hits)
                if not self._in:
                    out += self._buf[:i]
                self._buf, self._in = self._buf[i + len(t):], not self._in
                continue
            longest = max(map(len, tags)) - 1
            keep = next((k for k in range(min(longest, len(self._buf)), 0, -1) if any(t.startswith(self._buf[-k:]) for t in tags)), 0)
            if not self._in:
                out += self._buf[: len(self._buf) - keep]
            self._buf = self._buf[len(self._buf) - keep:]
            return out

    def flush(self) -> str:
        """What's left at the end. Half a tag, or an unclosed block, is dropped."""
        out = "" if self._in or any(t.startswith(self._buf) for t in _OPEN) else self._buf
        self._buf = ""
        return out
