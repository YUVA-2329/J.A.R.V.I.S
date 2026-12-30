"""Task records and the lifecycle state machine."""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from enum import StrEnum

from .db import Database, new_id
from .errors import Cancelled, JarvisError
from .events import EventBus
from .security.redact import redact, redact_tree


class S(StrEnum):
    RECEIVED = "RECEIVED"
    CLASSIFYING = "CLASSIFYING"
    PLANNING = "PLANNING"
    VALIDATING = "VALIDATING"
    NEEDS_CLARIFICATION = "NEEDS_CLARIFICATION"
    NEEDS_APPROVAL = "NEEDS_APPROVAL"
    PIN_REQUIRED = "PIN_REQUIRED"
    APPROVED = "APPROVED"
    EXECUTING = "EXECUTING"
    VERIFYING = "VERIFYING"
    COMPLETED = "COMPLETED"
    PARTIALLY_COMPLETED = "PARTIALLY_COMPLETED"
    FAILED = "FAILED"
    BLOCKED_BY_POLICY = "BLOCKED_BY_POLICY"
    CANCEL_REQUESTED = "CANCEL_REQUESTED"
    CANCELLED = "CANCELLED"
    TIMED_OUT = "TIMED_OUT"


FINAL = {S.COMPLETED, S.PARTIALLY_COMPLETED, S.FAILED, S.BLOCKED_BY_POLICY, S.CANCELLED, S.TIMED_OUT}
_STOP = {S.FAILED, S.BLOCKED_BY_POLICY, S.CANCEL_REQUESTED, S.CANCELLED, S.TIMED_OUT}
NEXT: dict[S, set[S]] = {
    S.RECEIVED: {S.CLASSIFYING} | _STOP,
    S.CLASSIFYING: {S.PLANNING} | _STOP,
    S.PLANNING: {S.VALIDATING, S.NEEDS_CLARIFICATION} | _STOP,
    S.NEEDS_CLARIFICATION: {S.PLANNING, S.VALIDATING} | _STOP,
    S.VALIDATING: {S.NEEDS_APPROVAL, S.PIN_REQUIRED, S.EXECUTING, S.COMPLETED} | _STOP,
    S.NEEDS_APPROVAL: {S.APPROVED, S.VALIDATING} | _STOP,  # back to VALIDATING: declined, carry on locally
    S.PIN_REQUIRED: {S.APPROVED, S.VALIDATING} | _STOP,
    S.APPROVED: {S.EXECUTING} | _STOP,
    S.EXECUTING: {S.VERIFYING, S.VALIDATING, S.NEEDS_CLARIFICATION} | _STOP,
    S.VERIFYING: {S.COMPLETED, S.PARTIALLY_COMPLETED} | _STOP,
    S.CANCEL_REQUESTED: {S.CANCELLED, S.COMPLETED, S.PARTIALLY_COMPLETED, S.FAILED},
    **{f: set() for f in FINAL},
}


class Task:
    """Live handle for one running task."""

    def __init__(self, db: Database, bus: EventBus, conversation_id: str, request: str, mode: str):
        self.db, self.bus = db, bus
        self.id = new_id()
        self.conversation_id, self.request, self.mode = conversation_id, redact(request), mode
        self.state = S.RECEIVED
        self.cancel_event = threading.Event()
        self.on_state = None  # the voice lifecycle follows tasks that were spoken
        self._lock = threading.RLock()
        now = time.time()
        db.insert("tasks", id=self.id, conversation_id=conversation_id, request=self.request, intent="", mode=mode,
                  state=self.state, created=now, updated=now)
        self._emit()

    def to(self, state: S) -> None:
        with self._lock:
            if self.state == S.CANCEL_REQUESTED and state not in NEXT[S.CANCEL_REQUESTED]:
                raise Cancelled("Stopped.")
            if state not in NEXT[self.state]:
                raise RuntimeError(f"illegal transition {self.state} -> {state}")
            self._write(state)
            self.state = state
            self._emit()
        if self.on_state:
            self.on_state(state)

    def _write(self, state: S) -> None:
        """Record the state before showing it. A busy database gets a few more tries."""
        for left in (2, 1, 0):
            try:
                self.db.run("UPDATE tasks SET state=?, updated=? WHERE id=?", state, time.time(), self.id)
                return
            except sqlite3.Error:
                if not left:
                    raise
                time.sleep(0.15)

    def save(self, **fields) -> None:
        fields = {k: v if k in ("state", "intent", "scope", "approval") else redact_tree(v) for k, v in fields.items()}
        enc = {k: (json.dumps(v, default=str) if isinstance(v, (dict, list)) else v) for k, v in fields.items()}
        sets = ",".join(f"{k}=?" for k in enc)
        self.db.run(f"UPDATE tasks SET {sets}, updated=? WHERE id=?", *enc.values(), time.time(), self.id)
        self._emit()

    def step(self, text: str, kind: str = "progress") -> None:
        text = redact(text)
        self.db.insert("task_events", task_id=self.id, kind=kind, text=text, created=time.time())
        self.bus.publish("task_event", task_id=self.id, kind=kind, text=text, created=time.time())

    def request_cancel(self) -> bool:
        with self._lock:
            if self.state in FINAL:
                return False
            self.cancel_event.set()
            if self.state != S.CANCEL_REQUESTED:
                self.to(S.CANCEL_REQUESTED)
            return True

    @property
    def cancelled(self) -> bool:
        return self.cancel_event.is_set()

    def check(self) -> None:
        if self.cancelled:
            raise Cancelled("Stopped.")

    def _emit(self) -> None:
        self.bus.publish("task", task=load_task(self.db, self.id, events=False))


def load_task(db: Database, task_id: str, *, events: bool = True) -> dict:
    row = db.one("SELECT * FROM tasks WHERE id=?", task_id)
    if row is None:
        raise JarvisError("That task doesn't exist.")
    for k in ("params", "plan", "result"):
        row[k] = json.loads(row[k])
    if events:
        row["events"] = db.all("SELECT kind,text,created FROM task_events WHERE task_id=? ORDER BY seq", task_id)
    return row


def recover_interrupted(db: Database) -> int:
    """Tasks that were running when the app closed did not finish. Say so."""
    marks = ",".join("?" * len(FINAL))
    return db.run(f"UPDATE tasks SET state='FAILED', error='JARVIS closed before this finished.' WHERE state NOT IN ({marks})", *FINAL)
