"""Three-layer memory (short-term, long-term, episodic). Informs answers and never grants permission."""
from __future__ import annotations

import json
import time

from .capabilities.documents import terms
from .db import Database, new_id
from .errors import Denied, JarvisError, NotFound
from .security.redact import MASK, has_secret, redact

KINDS = ("fact", "preference", "project", "instruction")


class ShortTermMemory:
    """Layer A: per-conversation working state (recent turns, active entities, unfinished task)."""

    def __init__(self, db: Database):
        self._db = db

    def get(self, cid: str) -> dict:
        row = self._db.one("SELECT context FROM conversations WHERE id=?", cid)
        try:
            return json.loads(row["context"]) if row and row["context"] else {}
        except ValueError:
            return {}

    def update(self, cid: str, **kv) -> dict:
        cur = self.get(cid)
        merged = {**cur, **kv}
        self._db.run("UPDATE conversations SET context=? WHERE id=?", json.dumps(merged, default=str), cid)
        return merged

    def push_turn(self, cid: str, role: str, text: str, intent: str = "") -> None:
        cur = self.get(cid)
        turns = list(cur.get("recent_turns", []))
        turns.append({"role": role, "text": redact(text)[:400], "intent": intent, "at": time.time()})
        self.update(cid, recent_turns=turns[-6:])


class Memory:
    """Layer B: long-term persistent memory with metadata, relevance scoring and access tracking."""

    def __init__(self, db: Database):
        self._db = db

    @staticmethod
    def _check(text: str) -> str:
        text = " ".join(text.split())[:600]
        if len(text) < 3:
            raise JarvisError("Tell me what to remember.")
        if has_secret(text) or MASK in text:
            raise Denied("I don't store PINs, passwords, card numbers or keys in memory.")
        return text

    def add(self, text: str, kind: str, source: str, category: str = "", confidence: float = 1.0) -> dict:
        text = self._check(text)
        if kind not in KINDS:
            raise JarvisError("Unknown memory type.")
        if old := self._db.one("SELECT * FROM memory WHERE lower(text)=lower(?)", text):
            self.touch(old["id"])
            return old
        now = time.time()
        row = {
            "id": new_id(),
            "kind": kind,
            "text": text,
            "source": source,
            "category": category or kind,
            "last_accessed": now,
            "confidence": max(0.0, min(1.0, float(confidence))),
            "access_count": 0,
            "created": now,
            "updated": now,
        }
        self._db.insert("memory", **row)
        return row

    def remember_entity(self, kind: str, text: str, source: str, category: str = "", confidence: float = 0.9) -> dict | None:
        """Safely record verified project/app/workflow metadata without failing if secret-like."""
        try:
            return self.add(text, kind, source, category=category or kind, confidence=confidence)
        except JarvisError:
            return None

    def list(self) -> list[dict]:
        return self._db.all("SELECT * FROM memory ORDER BY updated DESC")

    def touch(self, mid: str) -> None:
        self._db.run("UPDATE memory SET last_accessed=?, access_count=COALESCE(access_count,0)+1 WHERE id=?", time.time(), mid)

    def edit(self, mid: str, text: str, kind: str) -> None:
        if kind not in KINDS:
            raise JarvisError("Unknown memory type.")
        if not self._db.run("UPDATE memory SET text=?, kind=?, updated=? WHERE id=?", self._check(text), kind, time.time(), mid):
            raise NotFound("That memory is gone.")

    def forget(self, mid: str) -> None:
        self._db.run("DELETE FROM memory WHERE id=?", mid)

    def clear(self) -> int:
        return self._db.run("DELETE FROM memory")

    def search(self, query: str) -> list[dict]:
        q = set(terms(query))
        rows = self.list()
        if not q:
            return rows[:30]
        now = time.time()
        scored: list[tuple[float, dict]] = []
        for r in rows:
            overlap = len(q & set(terms(r["text"])))
            if not overlap:
                continue
            age_days = max(0.0, (now - (r.get("updated") or now)) / 86400)
            conf = float(r.get("confidence") if r.get("confidence") is not None else 1.0)
            kind_w = 1.25 if r["kind"] in ("preference", "instruction", "project") else 1.0
            score = (overlap * 10.0 * kind_w * conf) + (2.0 / (1.0 + age_days / 30.0))
            scored.append((score, r))
        top = [r for _, r in sorted(scored, key=lambda x: -x[0])[:12]]
        for r in top:
            self.touch(r["id"])
            r["access_count"] = (r.get("access_count") or 0) + 1
        return top

    def relevant(self, request: str) -> list[dict]:
        """Standing preferences and instructions, plus facts/projects that share words with the request."""
        rows = self.list()
        always = [r for r in rows if r["kind"] in ("preference", "instruction")][:8]
        return always + [r for r in self.search(request) if r not in always][:6]


class EpisodicMemory:
    """Layer C: structured task/interaction history for recall and continuation."""

    def __init__(self, db: Database):
        self._db = db

    def record(
        self,
        *,
        task_id: str,
        conversation_id: str,
        request: str,
        intent: str,
        state: str,
        summary: str,
        plan: list[dict] | None = None,
        related_files: list[str] | None = None,
        related_projects: list[str] | None = None,
        related_apps: list[str] | None = None,
        result_text: str = "",
    ) -> dict:
        plan = plan or []
        completed = [p["title"] for p in plan if p.get("state") == "done"]
        failed = [p["title"] for p in plan if p.get("state") in ("failed", "not allowed", "stopped")]
        pending = [p["title"] for p in plan if p.get("state") in ("waiting", "running", "not run")]
        now = time.time()
        row = {
            "id": new_id(),
            "task_id": task_id,
            "conversation_id": conversation_id,
            "request": redact(request)[:600],
            "intent": intent,
            "state": state,
            "summary": redact(summary)[:600],
            "completed_steps": json.dumps(completed, default=str),
            "failed_steps": json.dumps(failed, default=str),
            "pending_steps": json.dumps(pending, default=str),
            "related_files": json.dumps(list(dict.fromkeys(related_files or []))[:20], default=str),
            "related_projects": json.dumps(list(dict.fromkeys(related_projects or []))[:10], default=str),
            "related_apps": json.dumps(list(dict.fromkeys(related_apps or []))[:10], default=str),
            "result_text": redact(result_text)[:1200],
            "created": now,
            "updated": now,
        }
        self._db.insert("episodes", **row)
        return row

    @staticmethod
    def _decode(r: dict) -> dict:
        out = dict(r)
        for k in ("completed_steps", "failed_steps", "pending_steps", "related_files", "related_projects", "related_apps"):
            try:
                out[k] = json.loads(r.get(k) or "[]")
            except ValueError:
                out[k] = []
        return out

    def recent(self, limit: int = 12) -> list[dict]:
        return [self._decode(r) for r in self._db.all("SELECT * FROM episodes ORDER BY updated DESC LIMIT ?", limit)]

    def search(self, query: str, limit: int = 8) -> list[dict]:
        q = set(terms(query))
        rows = self.recent(80)
        if not q:
            return rows[:limit]
        scored = []
        for r in rows:
            blob = " ".join([r["request"], r["summary"], r["result_text"], *r["related_projects"], *r["related_files"], *r["related_apps"]])
            overlap = len(q & set(terms(blob)))
            if overlap:
                scored.append((overlap, r["updated"], r))
        return [r for _, _, r in sorted(scored, key=lambda x: (-x[0], -x[1]))[:limit]]

    def last_unfinished(self) -> dict | None:
        for r in self.recent(25):
            if r["state"] in ("CANCELLED", "FAILED", "TIMED_OUT", "PARTIALLY_COMPLETED") and "RESUME_TASK" not in r["intent"]:
                return r
        return None
