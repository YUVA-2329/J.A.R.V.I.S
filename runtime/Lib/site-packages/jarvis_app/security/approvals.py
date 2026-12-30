"""Single-use approvals bound to the exact action they were shown for."""
from __future__ import annotations

import hashlib
import hmac
import json
import threading
import time
from dataclasses import dataclass, field
from typing import Any

from ..db import new_id
from ..errors import Denied, JarvisError

TTL = 300.0


def fingerprint(action: str, details: dict[str, Any]) -> str:
    body = json.dumps({"action": action, "details": details}, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(body.encode()).hexdigest()


@dataclass
class Approval:
    task_id: str
    action: str
    title: str
    details: dict[str, Any]          # what is fingerprinted
    disclosure: list[dict[str, str]]  # what the user reads
    needs_pin: bool
    id: str = field(default_factory=new_id)
    created: float = 0.0
    state: str = "pending"  # pending, checking, granted, refused, expired, used
    preview: str = ""        # exactly what would be sent, secrets already removed
    print: str = ""

    def public(self) -> dict:
        return {"id": self.id, "task_id": self.task_id, "title": self.title, "disclosure": self.disclosure,
                "needs_pin": self.needs_pin, "fingerprint": self.print, "expires": self.created + TTL, "state": self.state, "preview": self.preview}


class ApprovalStore:
    def __init__(self, pins, db, clock=time.time):
        self._items: dict[str, Approval] = {}
        self._lock = threading.Lock()
        self._pins, self._db, self._clock = pins, db, clock

    def request(self, task_id: str, action: str, title: str, details: dict, disclosure: list[dict], needs_pin: bool, preview: str = "") -> Approval:
        a = Approval(task_id, action, title, details, disclosure, needs_pin, created=self._clock(), preview=preview)
        a.print = fingerprint(action, details)
        with self._lock:
            self._items[a.id] = a
        self._db.audit("approval_created", f"{action} task={task_id}")
        return a

    def _live(self, approval_id: str) -> Approval:
        a = self._items.get(approval_id)
        if a is None:
            raise Denied("That approval no longer exists.", "APPROVAL_NOT_FOUND")
        if self._clock() - a.created > TTL and a.state in ("pending", "checking", "granted"):
            a.state = "expired"
            self._db.audit("approval_expired", f"{a.action} task={a.task_id}")
        if a.state == "expired":
            raise Denied("That approval expired. Ask again.", "APPROVAL_EXPIRED")
        return a

    def expire(self, approval_id: str) -> None:
        with self._lock:
            a = self._items.get(approval_id)
            if a and a.state in ("pending", "checking", "granted"):
                a.state, a.preview = "expired", ""
                self._db.audit("approval_expired", f"{a.action} task={a.task_id}")

    def grant(self, approval_id: str, shown_fingerprint: str, pin: str | None) -> Approval:
        with self._lock:
            a = self._live(approval_id)
            if a.state != "pending":
                raise Denied("That approval was already answered.", "APPROVAL_REPLAY_BLOCKED")
            if not hmac.compare_digest(a.print, shown_fingerprint or ""):
                raise Denied("The action changed after it was shown. Ask again.", "APPROVAL_CHANGED")
            a.state = "checking"  # a second click can't race the PIN check
        try:
            if a.needs_pin:
                self._pins.verify(pin or "")
        except JarvisError:
            with self._lock:
                if a.state == "checking":
                    a.state = "pending"
            raise
        with self._lock:
            self._live(approval_id)
            a.state = "granted"
        self._db.audit("approval_granted", f"{a.action} task={a.task_id}")
        return a

    def refuse(self, approval_id: str) -> Approval:
        with self._lock:
            a = self._live(approval_id)
            if a.state != "pending":
                raise Denied("That approval was already answered.", "APPROVAL_REPLAY_BLOCKED")
            a.state, a.preview = "refused", ""
        self._db.audit("approval_refused", f"{a.action} task={a.task_id}")
        return a

    def consume(self, approval_id: str, task_id: str, action: str, details: dict) -> None:
        """Called immediately before the action, with freshly recomputed details."""
        with self._lock:
            a = self._live(approval_id)
            if a.state != "granted" or a.task_id != task_id:
                raise Denied("This action isn't approved.", "APPROVAL_REPLAY_BLOCKED")
            a.state, a.preview = "used", ""  # the text isn't kept once it has served its purpose
            if not hmac.compare_digest(a.print, fingerprint(action, details)):
                raise Denied("Something changed after you approved this, so it was stopped.", "APPROVAL_CHANGED")

    def pending_for(self, task_id: str) -> Approval | None:
        with self._lock:
            return next((a for a in self._items.values() if a.task_id == task_id and a.state == "pending"), None)
