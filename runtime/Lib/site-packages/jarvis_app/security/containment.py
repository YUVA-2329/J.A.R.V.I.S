"""Approved-folder containment. Every file access goes through `Roots.resolve`."""
from __future__ import annotations

import fnmatch
import os
import re
import stat
import sys
import time
from pathlib import Path

from ..db import Database, new_id
from ..errors import Denied, JarvisError, NotFound
from .policy import DEVICE_NAMES, PROHIBITED_DIRS, SECRET_NAMES, SENSITIVE_PARENTS

def is_link(path: str | Path) -> bool:
    """Symlink, junction or any other reparse point that redirects."""
    try:
        st = os.lstat(path)
    except OSError:
        return False
    if stat.S_ISLNK(st.st_mode):
        return True
    tag = getattr(st, "st_reparse_tag", 0)
    return tag in (0xA0000003, 0xA000000C)  # mount point / junction, symlink


def is_secret(path: Path) -> bool:
    name = path.name.lower()
    return any(fnmatch.fnmatchcase(name, pat) for pat in SECRET_NAMES)


def is_prohibited(path: Path, root: Path) -> bool:
    """True if any folder between the approved root and the target is closed by policy."""
    rel = os.path.relpath(os.path.normcase(str(path)), os.path.normcase(str(root)))
    return any(part.lower().rstrip(" .") in PROHIBITED_DIRS for part in Path(rel).parts)


def canonical(raw: str | Path) -> Path:
    text = os.path.expandvars(os.path.expanduser(str(raw))) if str(raw).startswith("~") else str(raw)
    if not text or "\x00" in text:
        raise Denied("That path isn't valid.", "POLICY_PATH_DENIED")
    if text.startswith(("\\\\", "//")):
        raise Denied("Network and device paths aren't supported.", "POLICY_PATH_DENIED")
    if sys.platform == "win32" and ":" in text[2:]:
        raise Denied("That path isn't valid.", "POLICY_PATH_DENIED")  # alternate data streams
    if not os.path.isabs(text):
        raise Denied("A full path is needed.", "POLICY_PATH_DENIED")
    parts = [x for x in re.split(r"[\\/]" if sys.platform == "win32" else "/", text)[1:] if x not in ("", ".", "..")]
    if any(x.split(".")[0].strip().lower() in DEVICE_NAMES for x in parts) or any(x != x.rstrip(" .") for x in parts):
        raise Denied("That path isn't valid.", "POLICY_PATH_DENIED")  # device names, and names Windows would quietly change
    real = os.path.realpath(text)
    if real.startswith("\\\\?\\") and not real.startswith("\\\\?\\UNC"):
        real = real[4:]
    if real.startswith("\\\\"):
        raise Denied("Network and device paths aren't supported.", "POLICY_PATH_DENIED")
    return Path(real)


def inside(child: Path, root: Path) -> bool:
    c, r = os.path.normcase(str(child)), os.path.normcase(str(root))
    try:
        return os.path.commonpath([c, r]) == r
    except ValueError:
        return False


def _forbidden_roots() -> list[Path]:
    names = ["SystemRoot", "ProgramFiles", "ProgramFiles(x86)", "ProgramData", "APPDATA", "LOCALAPPDATA"]
    out = [Path(os.path.realpath(os.environ[n])) for n in names if os.environ.get(n)]
    if sys.platform != "win32":
        out += [Path(p) for p in ("/etc", "/usr", "/bin", "/var", "/proc", "/sys", "/dev", "/boot", "/lib")]
    return out


def handle_path(f) -> Path | None:
    """The real location behind an open file, or None where the system can't say."""
    try:
        if sys.platform == "win32":
            import msvcrt

            from ..capabilities.win import final_path

            return final_path(msvcrt.get_osfhandle(f.fileno()))
        if sys.platform == "darwin":
            import fcntl

            return Path(fcntl.fcntl(f.fileno(), fcntl.F_GETPATH, b"\0" * 1024).rstrip(b"\0").decode())
        return Path(os.readlink(f"/proc/self/fd/{f.fileno()}"))
    except (OSError, ValueError, AttributeError):
        return None


class Roots:
    def __init__(self, db: Database):
        self._db = db

    def list(self) -> list[dict]:
        rows = self._db.all("SELECT * FROM roots ORDER BY path")
        for r in rows:
            r["content_ok"] = bool(r["content_ok"])
            r["exists"] = os.path.isdir(r["path"])
        return rows

    def add(self, raw: str) -> dict:
        p = canonical(raw)
        if not p.is_dir():
            raise NotFound("That folder doesn't exist.")
        if p == Path(p.anchor):
            raise Denied("A whole drive can't be approved. Pick a folder inside it.")
        if p == Path(os.path.realpath(Path.home())):
            raise Denied("Your whole user folder is too broad. Pick a folder inside it, such as Documents.")
        for bad in _forbidden_roots():
            if inside(p, bad) or inside(bad, p):
                raise Denied("Windows and application folders can't be approved.")
        closed = p.name if is_secret(p) or p.name.lower() in PROHIBITED_DIRS else next((x for x in p.parts[1:] if x.lower() in SENSITIVE_PARENTS), "")
        if closed:
            raise Denied(f"“{closed}” is closed by JARVIS's safety rules, so that folder can't be approved.", "POLICY_PATH_DENIED")
        for r in self.list():
            if inside(p, Path(r["path"])):
                raise JarvisError(f"Already covered by {r['path']}.")
        row = {"id": new_id(), "path": str(p), "content_ok": 0, "created": time.time()}
        self._db.insert("roots", **row)
        self._db.audit("root_added", str(p))
        return row

    def revoke(self, root_id: str) -> None:
        """Withdraw JARVIS's access. The folder itself is untouched."""
        if not self._db.run("DELETE FROM roots WHERE id=?", root_id):
            raise NotFound("That folder isn't on the list.")
        self._db.audit("root_revoked", root_id)

    def set_content(self, root_id: str, allowed: bool) -> None:
        if not self._db.run("UPDATE roots SET content_ok=? WHERE id=?", int(allowed), root_id):
            raise NotFound("That folder isn't on the list.")

    def paths(self, content_only: bool = False) -> list[Path]:
        return [Path(r["path"]) for r in self.list() if r["exists"] and (r["content_ok"] or not content_only)]

    def resolve(self, raw: str | Path, *, want: str = "any") -> Path:
        """Canonical path if it is allowed right now, otherwise raise."""
        try:
            return self._resolve(raw, want)
        except Denied as e:
            self._db.audit("file_denied", e.code)
            raise

    def _resolve(self, raw: str | Path, want: str) -> Path:
        p = canonical(raw)
        home = next((r for r in self.paths() if inside(p, r)), None)
        if home is None:
            raise Denied("That's outside your approved folders.", "POLICY_PATH_DENIED")
        if is_prohibited(p, home):
            raise Denied("That folder is closed by JARVIS's safety rules.", "POLICY_PATH_DENIED")
        if is_secret(p):
            raise Denied("That looks like a credentials file, so JARVIS won't open it.", "POLICY_PATH_DENIED")
        if not p.exists():
            raise NotFound("That file no longer exists.", "FILE_NOT_FOUND")
        if want == "file" and not p.is_file():
            raise NotFound("That isn't a file.", "FILE_NOT_FOUND")
        if want == "dir" and not p.is_dir():
            raise NotFound("That isn't a folder.", "FILE_NOT_FOUND")
        return p

    def read_bytes(self, raw: str | Path, limit: int) -> tuple[Path, bytes]:
        """Check, open, then check what was really opened, and read from that same handle."""
        p = self.resolve(raw, want="file")
        try:
            with open(p, "rb") as f:
                real = handle_path(f)
                if real is not None and os.path.normcase(str(real)) != os.path.normcase(str(p)):
                    self._db.audit("file_denied", "FILE_CHANGED_DURING_ACCESS")
                    raise Denied("That file changed while it was being opened, so I stopped.", "FILE_CHANGED_DURING_ACCESS")
                if os.fstat(f.fileno()).st_size > limit:
                    raise JarvisError(f"That file is over {limit // 1_000_000} MB, which is too big to read here.", "FILE_TOO_LARGE")
                data = f.read(limit + 1)
        except PermissionError as e:
            raise Denied("Your computer won't let JARVIS read that file.", "FILE_PERMISSION_DENIED") from e
        except FileNotFoundError as e:
            raise NotFound("That file no longer exists.", "FILE_NOT_FOUND") from e
        except OSError as e:
            raise JarvisError("That file couldn't be read. Another program may be using it.", "FILE_READ_FAILED") from e
        self._db.audit("file_read", p.suffix.lower() or "no extension")
        return p, data

    def walk(self, roots: list[Path] | None = None, *, max_entries: int = 200_000, seconds: float = 20.0, cancelled=lambda: False):
        """Yield DirEntry for ordinary files. Never follows links out of a root."""
        deadline, seen = time.monotonic() + seconds, 0
        self.truncated = False
        stack = [str(r) for r in (roots if roots is not None else self.paths())]
        while stack:
            here = stack.pop()
            try:
                entries = list(os.scandir(here))
            except OSError:
                continue
            for e in entries:
                seen += 1
                if seen > max_entries or time.monotonic() > deadline or cancelled():
                    self.truncated = True
                    return
                try:
                    if is_link(e.path):
                        continue
                    if e.is_dir(follow_symlinks=False):
                        low = e.name.lower()
                        if low not in PROHIBITED_DIRS:
                            stack.append(e.path)
                    elif e.is_file(follow_symlinks=False) and not is_secret(Path(e.path)):
                        yield e
                except OSError:
                    continue
