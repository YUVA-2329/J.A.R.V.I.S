"""PIN storage and verification.

The PIN is chosen by the user at first start and typed only into JARVIS. It is
stored as an Argon2id hash. No starting value exists in this program.
"""
from __future__ import annotations

import re
import threading
import time

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from ..db import Database
from ..errors import Denied, JarvisError
from .redact import set_pin

MAX_ATTEMPTS = 5
BASE_LOCK = 300.0
MAX_LOCK = 86400.0
EMPTY = {"hash": "", "weak": False, "fails": 0, "locks": 0, "until": 0}


def is_weak(pin: str) -> bool:
    return len(pin) < 6 or len(set(pin)) < 3


class PinManager:
    def __init__(self, db: Database, clock=time.time):
        self._db, self._clock, self._lock = db, clock, threading.Lock()
        self._ph = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=2)
        old = db.get("pin")
        if old is None:
            db.set("pin", EMPTY)
        elif "initial" in old:  # from Part 1: a PIN the user chose is kept, the shared starting one isn't
            db.set("pin", {**EMPTY, **{k: old[k] for k in ("fails", "locks", "until")}, "hash": "" if old["initial"] else old["hash"]})

    def status(self) -> dict:
        s = self._db.get("pin")
        wait = max(0, s["until"] - self._clock())
        return {"needs_setup": not s["hash"], "weak": s["weak"], "locked_for": round(wait), "attempts_left": MAX_ATTEMPTS - s["fails"]}

    def verify(self, pin: str) -> None:
        """Return quietly when correct, raise Denied otherwise."""
        with self._lock:
            s = self._db.get("pin")
            if not s["hash"]:
                raise Denied("Choose a PIN first, on the PIN screen.", "AUTH_PIN_NOT_SET", needs_setup=True)
            wait = s["until"] - self._clock()
            if wait > 0:
                raise Denied(f"Too many wrong PINs. Try again in {int(wait // 60) + 1} min.", "AUTH_PIN_LOCKED", locked_for=round(wait))
            # Count the attempt before checking it, so killing the app mid-check gains nothing.
            s["fails"] += 1
            if s["fails"] >= MAX_ATTEMPTS:
                s["until"] = self._clock() + min(MAX_LOCK, BASE_LOCK * 2 ** s["locks"])
                s["locks"] += 1
                s["fails"] = 0
            self._db.set("pin", s)
            try:
                ok = isinstance(pin, str) and 0 < len(pin) <= 64 and self._ph.verify(s["hash"], pin)
            except (VerificationError, InvalidHashError):
                ok = False
            if not ok:
                self._db.audit("pin_failed")
                if s["until"] > self._clock():
                    self._db.audit("pin_locked")
                    raise Denied("Too many wrong PINs. PIN entry is locked for now.", "AUTH_PIN_LOCKED", locked_for=round(s["until"] - self._clock()))
                left = MAX_ATTEMPTS - s["fails"]
                raise Denied(f"That PIN isn't right. {left} {'try' if left == 1 else 'tries'} left.", "AUTH_PIN_INVALID")
            s.update(fails=0, locks=0, until=0)
            self._db.set("pin", s)
        set_pin(pin)
        self._db.audit("pin_ok")

    @staticmethod
    def _check_new(new: str) -> None:
        if not re.fullmatch(r"\d{4,12}", new or ""):
            raise JarvisError("Use 4 to 12 digits for the PIN.", "AUTH_PIN_FORMAT")
        if len(set(new)) == 1 or new in "01234567890123456789" or new in "98765432109876543210":
            raise JarvisError("That PIN is too easy to guess. Pick another.", "AUTH_PIN_FORMAT")

    def setup(self, new: str) -> None:
        """First start only."""
        self._check_new(new)
        with self._lock:
            if self._db.get("pin")["hash"]:
                raise Denied("A PIN is already set. Change it on the PIN screen.", "AUTH_PIN_ALREADY_SET")
            self._db.set("pin", {**EMPTY, "hash": self._ph.hash(new), "weak": is_weak(new)})
        set_pin(new)
        self._db.audit("pin_set")

    def change(self, current: str, new: str) -> None:
        self._check_new(new)
        self.verify(current)
        with self._lock:
            self._db.set("pin", {**EMPTY, "hash": self._ph.hash(new), "weak": is_weak(new)})
        set_pin(new)
        self._db.audit("pin_changed")

    def forget(self) -> None:
        """Recovery, reachable only from `--reset-pin`. The caller withdraws every permission as well."""
        with self._lock:
            self._db.set("pin", EMPTY)
        set_pin("")
        self._db.audit("pin_reset")
