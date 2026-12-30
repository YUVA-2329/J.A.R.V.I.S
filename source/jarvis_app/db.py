"""SQLite persistence. One connection, serialised by a lock."""
from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
import time
import uuid
from pathlib import Path
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS conversations (id TEXT PRIMARY KEY, title TEXT, context TEXT DEFAULT '{}', created REAL, updated REAL);
CREATE TABLE IF NOT EXISTS messages (id TEXT PRIMARY KEY, conversation_id TEXT, role TEXT, text TEXT, task_id TEXT, extra TEXT DEFAULT '{}', created REAL);
CREATE INDEX IF NOT EXISTS ix_msg ON messages(conversation_id, created);
CREATE TABLE IF NOT EXISTS tasks (id TEXT PRIMARY KEY, conversation_id TEXT, request TEXT, intent TEXT, mode TEXT, state TEXT,
  params TEXT DEFAULT '{}', plan TEXT DEFAULT '[]', scope TEXT DEFAULT '', approval TEXT DEFAULT 'not_required',
  verification TEXT DEFAULT '', error TEXT DEFAULT '', result TEXT DEFAULT '{}', created REAL, updated REAL);
CREATE TABLE IF NOT EXISTS task_events (seq INTEGER PRIMARY KEY AUTOINCREMENT, task_id TEXT, kind TEXT, text TEXT, created REAL);
CREATE INDEX IF NOT EXISTS ix_ev ON task_events(task_id, seq);
CREATE TABLE IF NOT EXISTS memory (id TEXT PRIMARY KEY, kind TEXT, text TEXT, source TEXT, category TEXT DEFAULT 'fact', last_accessed REAL DEFAULT 0, confidence REAL DEFAULT 1.0, access_count INTEGER DEFAULT 0, created REAL, updated REAL);
CREATE TABLE IF NOT EXISTS episodes (id TEXT PRIMARY KEY, task_id TEXT, conversation_id TEXT, request TEXT, intent TEXT, state TEXT, summary TEXT, completed_steps TEXT DEFAULT '[]', failed_steps TEXT DEFAULT '[]', pending_steps TEXT DEFAULT '[]', related_files TEXT DEFAULT '[]', related_projects TEXT DEFAULT '[]', related_apps TEXT DEFAULT '[]', result_text TEXT DEFAULT '', created REAL, updated REAL);
CREATE INDEX IF NOT EXISTS ix_ep_time ON episodes(updated DESC);
CREATE TABLE IF NOT EXISTS apps (id TEXT PRIMARY KEY, name TEXT, aliases TEXT, path TEXT, identity TEXT, args TEXT, policy TEXT, created REAL);
CREATE TABLE IF NOT EXISTS roots (id TEXT PRIMARY KEY, path TEXT UNIQUE, content_ok INTEGER DEFAULT 0, created REAL);
CREATE TABLE IF NOT EXISTS projects (id TEXT PRIMARY KEY, name TEXT, path TEXT, kind TEXT, profile TEXT, created REAL);
CREATE TABLE IF NOT EXISTS processes (id TEXT PRIMARY KEY, project_id TEXT, label TEXT, pid INTEGER, create_time REAL, exe TEXT, children TEXT DEFAULT '[]', url TEXT, log TEXT, state TEXT, created REAL);
CREATE TABLE IF NOT EXISTS research (id TEXT PRIMARY KEY, question TEXT, mode TEXT, answer TEXT, sources TEXT, notes TEXT, created REAL);
CREATE TABLE IF NOT EXISTS career_profile (id TEXT PRIMARY KEY, name TEXT DEFAULT '', email TEXT DEFAULT '', headline TEXT DEFAULT '', years REAL DEFAULT 0, skills TEXT DEFAULT '[]', education TEXT DEFAULT '[]', projects TEXT DEFAULT '[]', certifications TEXT DEFAULT '[]', experience TEXT DEFAULT '[]', resume_path TEXT DEFAULT '', resume_text TEXT DEFAULT '', updated REAL);
CREATE TABLE IF NOT EXISTS career_jobs (uid TEXT PRIMARY KEY, source TEXT, title TEXT, company TEXT, company_domain TEXT DEFAULT '', location TEXT DEFAULT '', url TEXT DEFAULT '', description TEXT DEFAULT '', posted_at TEXT DEFAULT '', expires_at TEXT DEFAULT '', expired INTEGER DEFAULT 0, category TEXT DEFAULT '', score REAL DEFAULT 0, fit TEXT DEFAULT '', matched_skills TEXT DEFAULT '[]', missing_skills TEXT DEFAULT '[]', match_reason TEXT DEFAULT '', company_info TEXT DEFAULT '{}', status TEXT DEFAULT 'new', created REAL);
CREATE TABLE IF NOT EXISTS career_contacts (id TEXT PRIMARY KEY, job_uid TEXT, name TEXT, designation TEXT DEFAULT '', company TEXT DEFAULT '', profile_url TEXT DEFAULT '', email TEXT DEFAULT '', email_status TEXT DEFAULT 'guessed_unverified', kind TEXT DEFAULT 'recruiter', confidence REAL DEFAULT 0.5, created REAL);
CREATE TABLE IF NOT EXISTS career_drafts (id TEXT PRIMARY KEY, job_uid TEXT, contact_id TEXT DEFAULT '', variant TEXT DEFAULT 'professional', subject TEXT, body TEXT, status TEXT DEFAULT 'draft', approved INTEGER DEFAULT 0, sent_at REAL DEFAULT 0, reply_status TEXT DEFAULT 'none', follow_up_count INTEGER DEFAULT 0, next_follow_up REAL DEFAULT 0, message_id TEXT DEFAULT '', created REAL, updated REAL);
CREATE TABLE IF NOT EXISTS career_searches (id TEXT PRIMARY KEY, query TEXT, filters TEXT DEFAULT '{}', state TEXT DEFAULT 'COMPLETED', found_count INTEGER DEFAULT 0, created REAL, updated REAL);
CREATE TABLE IF NOT EXISTS audit (seq INTEGER PRIMARY KEY AUTOINCREMENT, event TEXT, detail TEXT, created REAL);
"""


def new_id() -> str:
    return uuid.uuid4().hex


class Database:
    def __init__(self, path: Path | str):
        self._lock = threading.RLock()
        self._c = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self._c.row_factory = sqlite3.Row
        with self._lock:
            self._c.execute("PRAGMA journal_mode=WAL")
            self._c.execute("PRAGMA secure_delete=ON")
            self._c.executescript(SCHEMA)
            if "chain" not in [r["name"] for r in self._c.execute("PRAGMA table_info(audit)")]:
                self._c.execute("ALTER TABLE audit ADD COLUMN chain TEXT")
            mem_cols = {r["name"] for r in self._c.execute("PRAGMA table_info(memory)")}
            for col, ddl in (("category", "TEXT DEFAULT 'fact'"), ("last_accessed", "REAL DEFAULT 0"), ("confidence", "REAL DEFAULT 1.0"), ("access_count", "INTEGER DEFAULT 0")):
                if col not in mem_cols:
                    self._c.execute(f"ALTER TABLE memory ADD COLUMN {col} {ddl}")
            # Part 1 names for the same states
            for old, new in (("REJECTED", "BLOCKED_BY_POLICY"), ("AWAITING_APPROVAL", "NEEDS_APPROVAL"), ("AWAITING_PIN", "PIN_REQUIRED")):
                self._c.execute("UPDATE tasks SET state=? WHERE state=?", (new, old))

    def run(self, sql: str, *args: Any) -> int:
        with self._lock:
            return self._c.execute(sql, args).rowcount

    def all(self, sql: str, *args: Any) -> list[dict]:
        with self._lock:
            return [dict(r) for r in self._c.execute(sql, args).fetchall()]

    def one(self, sql: str, *args: Any) -> dict | None:
        rows = self.all(sql, *args)
        return rows[0] if rows else None

    def insert(self, table: str, **values: Any) -> None:
        cols = ",".join(values)
        marks = ",".join("?" * len(values))
        self.run(f"INSERT INTO {table} ({cols}) VALUES ({marks})", *values.values())

    def get(self, key: str, default: Any = None) -> Any:
        row = self.one("SELECT v FROM kv WHERE k=?", key)
        return json.loads(row["v"]) if row else default

    def set(self, key: str, value: Any) -> None:
        self.run("INSERT INTO kv(k,v) VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", key, json.dumps(value))

    @staticmethod
    def _link(prev: str, event: str, detail: str, created: float) -> str:
        return hashlib.sha256(f"{prev}|{event}|{detail}|{created!r}".encode()).hexdigest()

    def audit(self, event: str, detail: str = "") -> None:
        """Append to the security log. Each entry is chained to the one before, so edits show."""
        from .security.redact import redact

        detail, now = redact(detail)[:500], time.time()
        with self._lock:
            row = self._c.execute("SELECT chain FROM audit ORDER BY seq DESC LIMIT 1").fetchone()
            chain = self._link((row["chain"] if row else "") or "", event, detail, now)
            self._c.execute("INSERT INTO audit(event,detail,created,chain) VALUES(?,?,?,?)", (event, detail, now, chain))

    def audit_intact(self) -> bool:
        prev = ""
        for r in self.all("SELECT event,detail,created,chain FROM audit ORDER BY seq"):
            if r["chain"] and r["chain"] != self._link(prev, r["event"], r["detail"], r["created"]):
                return False
            prev = r["chain"] or ""
        return True

    def close(self) -> None:
        with self._lock:
            self._c.close()
