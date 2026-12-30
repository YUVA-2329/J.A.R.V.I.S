"""Search, inspect and open files inside approved folders. Read-only by design."""
from __future__ import annotations

import difflib
import hashlib
import os
import re
import subprocess
import sys
import time
from pathlib import Path

from ..errors import Denied, JarvisError, NotFound
from ..security.containment import Roots
from ..security.redact import redact
from ..security.policy import EXECUTABLE_MAGIC, MAGIC, OPENABLE

TYPES = {
    "pdf": {".pdf"}, "word": {".docx", ".doc", ".odt", ".rtf"}, "spreadsheet": {".xlsx", ".xls", ".csv", ".ods"},
    "slides": {".pptx", ".ppt", ".odp"}, "image": {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".heic", ".svg"},
    "video": {".mp4", ".mkv", ".mov", ".avi", ".webm"}, "audio": {".mp3", ".wav", ".m4a", ".flac", ".ogg"},
    "code": {".py", ".js", ".ts", ".tsx", ".jsx", ".java", ".c", ".cpp", ".h", ".cs", ".go", ".rs", ".sql", ".html", ".css", ".json", ".yml", ".yaml"},
    "text": {".txt", ".md", ".log"},
}
_ALIAS = {"document": "word", "doc": "word", "sheet": "spreadsheet", "excel": "spreadsheet", "workbook": "spreadsheet", "csv": "spreadsheet",
          "presentation": "slides", "deck": "slides", "slide": "slides", "powerpoint": "slides", "photo": "image", "picture": "image",
          "screenshot": "image", "movie": "video", "song": "audio", "script": "code"}
_STOP = set("the a an my me of for in on from to with file files folder latest newest recent last all any that which about and is are please named called".split())
def info(path: str | Path) -> dict:
    st = os.stat(path)
    p = Path(path)
    return {"path": str(p), "name": p.name, "folder": str(p.parent), "size": st.st_size, "modified": st.st_mtime, "type": p.suffix.lower().lstrip(".") or "file"}


def infos(paths) -> list[dict]:
    """Details for files that still exist. Files can vanish between a search and this."""
    out = []
    for p in paths:
        try:
            out.append(info(p))
        except OSError:
            continue
    return out


def words(q: str) -> list[str]:
    out = []
    for w in re.findall(r"[a-z0-9+#]+", q.lower()):
        if w in _STOP or w in _ALIAS or w in TYPES or w.rstrip("s") in _ALIAS or w.rstrip("s") in TYPES:
            continue
        out.append(w)
    return out


def kind_of(q: str) -> str:
    for w in re.findall(r"[a-z]+", q.lower()):
        for k in (w, w.rstrip("s")):
            if k in TYPES and k not in ("text",):
                return k
            if k in _ALIAS and k not in ("document", "doc"):
                return _ALIAS[k]
    return ""


class Files:
    def __init__(self, roots: Roots):
        self.roots = roots

    def _need_roots(self) -> None:
        if not self.roots.paths():
            raise NotFound("No folders are approved yet. Add one in Folders, then ask again.")

    def search(self, query: str, type_: str = "", limit: int = 25, cancelled=lambda: False) -> dict:
        self._need_roots()
        exts = TYPES.get(_ALIAS.get(type_.lower().rstrip("s"), type_.lower().rstrip("s"))) or TYPES.get(kind_of(query))
        if m := re.fullmatch(r".*\.(\w{1,5})", query.strip()):
            exts = {"." + m[1].lower()}
        terms = words(query)
        phrase = re.sub(r"[^a-z0-9]+", "", query.lower())
        newest = bool(re.search(r"\b(latest|newest|recent|last)\b", query.lower())) or not terms
        now, hits, looked = time.time(), [], 0
        for e in self.roots.walk(cancelled=cancelled):
            looked += 1
            ext = os.path.splitext(e.name)[1].lower()
            if exts and ext not in exts:
                continue
            name = e.name.lower()
            flat = re.sub(r"[^a-z0-9]+", "", name)
            tokens = re.findall(r"[a-z0-9+#]+", name)
            folder = os.path.dirname(e.path).lower()
            score, matched = 0.0, 0
            for t in terms:
                if t in tokens:
                    score += 10
                elif t in flat:
                    score += 7
                elif t in folder:
                    score += 4
                elif any(difflib.SequenceMatcher(None, t, k).ratio() > 0.82 for k in tokens if len(t) > 3):
                    score += 5
                else:
                    continue
                matched += 1
            if terms and matched < max(1, len(terms) - (len(terms) > 2)):
                continue
            if phrase and phrase in flat:
                score += 15
            try:
                mt = e.stat(follow_symlinks=False).st_mtime
            except OSError:
                continue
            age = max(0.0, (now - mt) / 86400)
            hits.append(((-round(score), -mt) if newest and terms else (-mt, 0) if newest else (-(score + 3 / (1 + age / 30)), -mt), e.path))
        hits.sort()
        return {"files": infos(p for _, p in hits[:limit]), "total": len(hits), "looked_at": looked, "complete": not self.roots.truncated}

    def search_contents(self, query: str, limit: int = 20, cancelled=lambda: False) -> list[dict]:
        """Text search, only in folders where the user separately allowed it."""
        allowed = self.roots.paths(content_only=True)
        terms = [w for w in words(query) if w not in ("note", "notes")]
        out: list[dict] = []
        if not allowed or not terms:
            return out
        for e in self.roots.walk(allowed, cancelled=cancelled):
            ext = os.path.splitext(e.name)[1].lower()
            try:
                if ext not in TYPES["code"] | TYPES["text"] | {".csv"} or e.stat().st_size > 2_000_000:
                    continue
            except OSError:
                continue
            try:
                text = redact(self.roots.read_bytes(e.path, 2_000_000)[1].decode("utf-8", "ignore"))
            except (JarvisError, OSError):
                continue
            low = text.lower()
            if all(t in low for t in terms):
                line = low[: low.find(terms[0])].count("\n") + 1
                out.append({**info(e.path), "line": line, "snippet": text.splitlines()[line - 1].strip()[:200] if text else ""})
                if len(out) >= limit:
                    break
        return out

    def recent(self, limit: int = 15) -> list[dict]:
        return self.search("", limit=limit)["files"]

    def open_document(self, raw: str | Path) -> Path:
        """Hand a passive document to its usual program. That program's own behaviour applies from there."""
        p = self.roots.resolve(raw, want="file")
        ext = p.suffix.lower()
        if ext not in OPENABLE:
            self.roots._db.audit("open_blocked", ext or "no extension")
            raise Denied(f"JARVIS opens only documents, pictures, audio and video, not {ext or 'files like this'}. Open it yourself if you trust it.", "POLICY_FILE_TYPE_DENIED")
        head = self._head(p)
        if head.startswith(EXECUTABLE_MAGIC) or (ext in MAGIC and head and not head.startswith(MAGIC[ext])):
            self.roots._db.audit("open_blocked", f"{ext} contents don't match")
            raise Denied("That file isn't what its name says it is, so JARVIS won't open it.", "POLICY_FILE_TYPE_DENIED")
        self._hand_over(self.roots.resolve(p, want="file"))
        return p

    def _head(self, p: Path) -> bytes:
        with open(p, "rb") as f:
            return f.read(64)

    def open_folder(self, raw: str | Path) -> Path:
        p = self.roots.resolve(raw, want="dir")
        self._hand_over(p)
        return p

    @staticmethod
    def _hand_over(p: Path) -> None:
        if sys.platform == "win32":
            os.startfile(str(p))  # noqa: S606 - checked path, passive type, no arguments
            return
        try:
            subprocess.Popen(["/usr/bin/open" if sys.platform == "darwin" else "xdg-open", str(p)], shell=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError as e:
            raise JarvisError("There's no program set to open this file.", "OPEN_FAILED") from e

    # ---- reports. These only ever read. ----
    def storage(self, cancelled=lambda: False) -> dict:
        self._need_roots()
        per_type: dict[str, int] = {}
        per_folder: dict[str, int] = {}
        big: list[tuple[int, str]] = []
        total = count = 0
        roots = self.roots.paths()
        for e in self.roots.walk(cancelled=cancelled, seconds=60):
            try:
                size = e.stat(follow_symlinks=False).st_size
            except OSError:
                continue
            total, count = total + size, count + 1
            ext = os.path.splitext(e.name)[1].lower()
            label = next((k for k, v in TYPES.items() if ext in v), "other")
            per_type[label] = per_type.get(label, 0) + size
            for r in roots:
                rel = os.path.relpath(e.path, r) if e.path.startswith(str(r)) else None
                if rel:
                    top = rel.split(os.sep)[0] if os.sep in rel else "(loose files)"
                    k = str(r / top) if top != "(loose files)" else f"{r} (loose files)"
                    per_folder[k] = per_folder.get(k, 0) + size
                    break
            big.append((size, e.path))
            if len(big) > 400:
                big = sorted(big, reverse=True)[:50]
        top = lambda d: [{"name": k, "size": v} for k, v in sorted(d.items(), key=lambda x: -x[1])[:10]]  # noqa: E731
        return {"total": total, "count": count, "types": top(per_type), "folders": top(per_folder),
                "largest": infos(p for _, p in sorted(big, reverse=True)[:15]), "complete": not self.roots.truncated}

    def duplicates(self, cancelled=lambda: False) -> dict:
        self._need_roots()
        by_size: dict[int, list[str]] = {}
        for e in self.roots.walk(cancelled=cancelled, seconds=60):
            try:
                size = e.stat(follow_symlinks=False).st_size
            except OSError:
                continue
            if size >= 4096:
                by_size.setdefault(size, []).append(e.path)

        def digest(p: str, whole: bool) -> str | None:
            h = hashlib.sha256()
            try:
                with open(p, "rb") as f:
                    if not whole:
                        h.update(f.read(65536))
                        return h.hexdigest()
                    while b := f.read(1 << 20):
                        if cancelled():
                            return None
                        h.update(b)
            except OSError:
                return None
            return h.hexdigest()

        groups = []
        for size, paths in sorted(by_size.items(), reverse=True):
            if len(paths) < 2 or cancelled():
                continue
            buckets = [paths]
            for whole in (False, True):
                nxt = []
                for b in buckets:
                    d: dict[str, list[str]] = {}
                    for p in b:
                        if k := digest(p, whole):
                            d.setdefault(k, []).append(p)
                    nxt += [v for v in d.values() if len(v) > 1]
                buckets = nxt
            groups += [{"size": size, "files": infos(b)} for b in buckets]
            if len(groups) >= 100:
                break
        return {"groups": groups, "extra": sum(g["size"] * (len(g["files"]) - 1) for g in groups), "complete": not self.roots.truncated}

    def metadata(self, path: Path) -> dict:
        """Return validated file metadata inside an approved folder without sending contents."""
        real = self.roots.resolve(str(path), want="file")
        st = os.stat(real)
        h = hashlib.sha256()
        with open(real, "rb") as f:
            while b := f.read(65536):
                h.update(b)
        return {
            **info(real),
            "created": st.st_ctime,
            "sha256": h.hexdigest(),
            "readonly": not os.access(real, os.W_OK),
        }
