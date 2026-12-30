"""Local document reading. Parsers only extract text: no macros, scripts or links are run."""
from __future__ import annotations

import csv
import io
import re
import zipfile
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from ..errors import Denied, JarvisError

MAX_BYTES = 60_000_000
MAX_UNZIPPED = 400_000_000
MAX_PAGES = 600
MAX_CHARS = 5_000_000  # of text from one file
CODE = {".py", ".js", ".ts", ".tsx", ".jsx", ".java", ".c", ".cpp", ".h", ".hpp", ".cs", ".go", ".rs", ".rb", ".php", ".sql", ".html", ".css", ".json", ".yml", ".yaml", ".toml", ".ini", ".xml", ".kt", ".swift", ".sh", ".ps1", ".bat", ".ipynb"}
SUPPORTED = {".pdf", ".docx", ".xlsx", ".pptx", ".csv", ".tsv", ".txt", ".md", ".log"} | CODE


@dataclass
class Section:
    ref: str
    text: str


@dataclass
class Document:
    path: str
    name: str
    kind: str
    sections: list[Section] = field(default_factory=list)
    tables: list[dict] = field(default_factory=list)  # {ref, rows}
    warnings: list[str] = field(default_factory=list)
    masked: int = 0  # secrets removed

    @property
    def text(self) -> str:
        return "\n\n".join(s.text for s in self.sections)


def _check_zip(p: io.BytesIO) -> None:
    try:
        with zipfile.ZipFile(p) as z:
            items = z.infolist()
            total = sum(i.file_size for i in items)
            if total > MAX_UNZIPPED or len(items) > 20000 or any(i.file_size > 50_000_000 and i.file_size > 200 * max(1, i.compress_size) for i in items):
                raise Denied("That file expands to an unsafe size, so it wasn't opened.")
    except zipfile.BadZipFile as e:
        raise JarvisError("That file is damaged or password-protected.", "FILE_CORRUPT") from e


def _pdf(p: io.BytesIO, d: Document, cancelled) -> None:
    import pdfplumber

    try:
        pdf = pdfplumber.open(p)
    except Exception as e:
        raise JarvisError("That PDF is damaged or password-protected.", "FILE_CORRUPT") from e
    empty = []
    with pdf:
        n = len(pdf.pages)
        for i, page in enumerate(pdf.pages[:MAX_PAGES], 1):
            if cancelled():
                return
            text = (page.extract_text() or "").strip()
            if len(text) < 15:
                empty.append(i)
            if text:
                d.sections.append(Section(f"p. {i}", text))
            if len(d.tables) < 60 and page.lines + page.rects:
                for rows in page.extract_tables() or []:
                    clean = mask_columns([[(c or "").strip() for c in r] for r in rows])
                    if len(clean) > 1 and len(clean[0]) > 1:
                        d.tables.append({"ref": f"p. {i}", "rows": clean})
            page.close()
        if n > MAX_PAGES:
            d.warnings.append(f"Only the first {MAX_PAGES} of {n} pages were read.")
    if empty and len(empty) == n:
        d.warnings.append("This PDF has no readable text. It's probably a scan, so I can't tell you what it says.")
    elif empty:
        d.warnings.append(f"{len(empty)} of {n} pages have little or no readable text and may be scans: {', '.join(map(str, empty[:12]))}{'…' if len(empty) > 12 else ''}.")


def _docx(p: io.BytesIO, d: Document) -> None:
    import docx
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    doc = docx.Document(p)
    head, buf, start, n = "", [], 1, 0

    def flush():
        if buf:
            d.sections.append(Section(f"“{head}”" if head else f"para. {start}", "\n".join(buf)))
            buf.clear()

    for el in doc.element.body.iterchildren():
        if el.tag.endswith("}p"):
            para = Paragraph(el, doc)
            t = para.text.strip()
            if not t:
                continue
            n += 1
            if (para.style.name if para.style else "").startswith(("Heading", "Title")):
                flush()
                head, start = t[:80], n
            elif sum(map(len, buf)) > 1800:
                flush()
                start = n
            buf.append(t)
        elif el.tag.endswith("}tbl"):
            rows = mask_columns([[c.text.strip() for c in r.cells] for r in Table(el, doc).rows])
            d.tables.append({"ref": f"table {len(d.tables) + 1}", "rows": rows})
            buf.append("\n".join(" | ".join(r) for r in rows))
    flush()


def _xlsx(p: io.BytesIO, d: Document, cancelled) -> None:
    import openpyxl
    from openpyxl.utils import get_column_letter as col

    wb = openpyxl.load_workbook(p, read_only=True, data_only=True, keep_links=False)
    try:
        for ws in wb.worksheets:
            rows, first, width, head = [], 1, 1, None
            table = []

            def flush(last):
                if rows:
                    d.sections.append(Section(f"{ws.title}!A{first}:{col(width)}{last}", "\n".join(rows)))
                    rows.clear()

            r = 0
            for r, row in enumerate(ws.iter_rows(values_only=True), 1):
                if cancelled():
                    return
                if r > 50000:
                    d.warnings.append(f"Only the first 50,000 rows of {ws.title} were read.")
                    break
                vals = ["" if v is None else str(v) for v in row[:100]]
                while vals and not vals[-1]:
                    vals.pop()
                if not vals:
                    continue
                if head is None:
                    head = vals
                else:
                    vals = mask_columns([head, vals])[1]
                width = max(width, len(vals))
                rows.append(f"[row {r}] " + " | ".join(vals))
                if len(table) < 200:
                    table.append(vals)
                if len(rows) >= 40:
                    flush(r)
                    first = r + 1
            flush(r)
            if len(table) > 1:
                d.tables.append({"ref": ws.title, "rows": table})
    finally:
        wb.close()


def _pptx(p: io.BytesIO, d: Document) -> None:
    from pptx import Presentation

    for i, slide in enumerate(Presentation(p).slides, 1):
        bits = []
        for sh in slide.shapes:
            if sh.has_text_frame and sh.text_frame.text.strip():
                bits.append(sh.text_frame.text.strip())
            if getattr(sh, "has_table", False) and sh.has_table:
                rows = mask_columns([[c.text.strip() for c in r.cells] for r in sh.table.rows])
                d.tables.append({"ref": f"slide {i}", "rows": rows})
                bits.append("\n".join(" | ".join(r) for r in rows))
        if slide.has_notes_slide and slide.notes_slide.notes_text_frame and slide.notes_slide.notes_text_frame.text.strip():
            bits.append("Notes: " + slide.notes_slide.notes_text_frame.text.strip())
        if bits:
            d.sections.append(Section(f"slide {i}", "\n".join(bits)))


def _decode(raw: bytes) -> str:
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16", "replace")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("cp1252", "replace")


def _text(data: bytes, d: Document) -> None:
    text = _decode(data[:4 * MAX_CHARS])
    if len(data) > 4 * MAX_CHARS or len(text) > MAX_CHARS:
        text = text[:MAX_CHARS]
        d.warnings.append("This file is very long, so only its first 5 million characters were read.")
    if "." + d.kind in (".csv", ".tsv"):
        try:
            dialect = csv.Sniffer().sniff(text[:4000], ",;\t|")
        except csv.Error:
            dialect = csv.excel
        rows = mask_columns([r for r in csv.reader(io.StringIO(text), dialect) if any(c.strip() for c in r)])
        d.tables.append({"ref": "rows", "rows": rows[:200]})
        head = " | ".join(rows[0]) if rows else ""
        for i in range(0, len(rows), 40):
            d.sections.append(Section(f"rows {i + 1}–{min(i + 40, len(rows))}", (head + "\n" if i else "") + "\n".join(" | ".join(r) for r in rows[i:i + 40])))
        return
    lines = text.splitlines()
    for i in range(0, len(lines), 50):
        chunk = "\n".join(lines[i:i + 50])
        if chunk.strip():
            d.sections.append(Section(f"lines {i + 1}–{min(i + 50, len(lines))}", chunk))


def read(p: Path, data: bytes, cancelled=lambda: False) -> Document:
    """`p` and `data` come from Roots.read_bytes, so the file checked is the file read.

    The whole document has its secrets removed here, before it's shown, split or sent.
    """
    from ..security.redact import redact, redact_parts

    ext = p.suffix.lower()
    if ext not in SUPPORTED:
        raise JarvisError(f"I can't read {ext or 'this kind of'} files. I can read PDF, Word, Excel, PowerPoint, CSV, text, Markdown and code.", "POLICY_FILE_TYPE_DENIED")
    d = Document(str(p), p.name, ext.lstrip("."))
    f = io.BytesIO(data)
    try:
        if ext == ".pdf":
            _pdf(f, d, cancelled)
        elif ext in (".docx", ".xlsx", ".pptx"):
            _check_zip(f)
            f.seek(0)
            {".docx": lambda: _docx(f, d), ".xlsx": lambda: _xlsx(f, d, cancelled), ".pptx": lambda: _pptx(f, d)}[ext]()
        else:
            _text(data, d)
    except JarvisError:
        raise
    except Exception as e:
        raise JarvisError(f"{p.name} couldn't be read. It may be damaged or password-protected.", "FILE_CORRUPT") from e
    if not d.sections and not d.warnings:
        d.warnings.append("No readable text was found in this file.")
    total = 0
    for n, s in enumerate(d.sections):
        total += len(s.text)
        if total > MAX_CHARS + 100_000:
            d.sections = d.sections[:n + 1]
            d.warnings.append("This file is very long, so only its first part was read.")
            break
    before = [s.text for s in d.sections]
    after = redact_parts(before)
    d.masked = sum(t.count("[REDACTED") for t in after)
    d.sections = [Section(s.ref, t) for s, t in zip(d.sections, after)]
    for t in d.tables:
        t["rows"] = [_clean_row(r, redact) for r in t["rows"]]
    return d


_SECRET_HEAD = re.compile(r"(?i)^\W*(?:\w+[ _-])?(?:password|passwd|pwd|passcode|pin|pin code|secret|api[ _-]?key|access[ _-]?key|private[ _-]?key|(?:access|refresh|auth|session)[ _-]?token|token|credentials?|cvv|cvc)\W*$")


def mask_columns(rows: list[list[str]]) -> list[list[str]]:
    """Hide the values under a heading such as Password, and beside a cell such as Password."""
    if not rows:
        return rows
    hide = {i for i, c in enumerate(rows[0]) if _SECRET_HEAD.match(c)}
    out = [rows[0]]
    for r in rows[1:]:
        r = ["[REDACTED_CREDENTIAL]" if i in hide and c.strip() else c for i, c in enumerate(r)]
        for i in range(len(r) - 1):
            if _SECRET_HEAD.match(r[i]) and r[i + 1].strip():
                r[i + 1] = "[REDACTED_CREDENTIAL]"
        out.append(r)
    return out


def _clean_row(row: list[str], redact) -> list[str]:
    """Redact a row as one line, so a label in one cell protects the value in the next."""
    joined = redact(": ".join(c.replace(": ", ":\u2009") for c in row)).split(": ")
    return [redact(c) for c in row] if len(joined) != len(row) else [redact(c).replace(":\u2009", ": ") for c in joined]


_SW = set("the a an and or of to in on for is are was were be been this that these those with as by at from it its we you they he she i not no can will may which their our your has have had but if than then so do does did into about over after also more most such".split())


def terms(text: str) -> list[str]:
    return [w for w in re.findall(r"[^\W_]{2,}", text.lower()) if w not in _SW]


def rank(sections: list[Section], query: str) -> list[Section]:
    """Best matching sections first (BM25)."""
    import math

    q = set(terms(query))
    docs = [Counter(terms(s.text)) for s in sections]
    if not q or not docs:
        return sections
    avg = sum(sum(c.values()) for c in docs) / len(docs) or 1
    idf = {t: math.log(1 + (len(docs) - (n := sum(t in c for c in docs)) + 0.5) / (n + 0.5)) for t in q}
    score = [sum(idf[t] * c[t] * 2.2 / (c[t] + 1.2 * (0.25 + 0.75 * sum(c.values()) / avg)) for t in q if c[t]) for c in docs]
    return [sections[i] for i in sorted(range(len(sections)), key=lambda i: (-score[i], i))]


def pick(sections: list[Section], chars: int) -> list[Section]:
    """Take sections in the given order until the space is used."""
    out, used = [], 0
    for s in sections:
        if used + len(s.text) > chars:
            if not out:
                out.append(Section(s.ref, s.text[:chars]))
            break
        out.append(s)
        used += len(s.text) + 20
    return out


def extractive(sections: list[Section], n: int = 6) -> list[tuple[str, str]]:
    """Most representative sentences, quoted from the file. Used when no model is running."""
    freq = Counter(t for s in sections for t in terms(s.text))
    cand = []
    for si, s in enumerate(sections):
        for sent in re.split(r"(?<=[.!?])\s+|\n+", s.text):
            ws = terms(sent)
            if 5 <= len(ws) <= 45:
                cand.append((sum(freq[w] for w in ws) / len(ws), si, sent.strip(), s.ref))
    best, seen = [], set()
    for c in sorted(cand, key=lambda c: -c[0]):
        key = c[2].lower()[:60]
        if key not in seen:
            seen.add(key)
            best.append(c)
        if len(best) == n:
            break
    return [(c[2][:400], c[3]) for c in sorted(best, key=lambda c: c[1])]


def diff_terms(a: Document, b: Document) -> dict:
    import difflib

    la, lb = [[x.strip() for x in d.text.splitlines() if x.strip()] for d in (a, b)]
    sm = difflib.SequenceMatcher(None, la, lb, autojunk=len(la) + len(lb) > 4000)
    only_a, only_b = [], []
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op != "equal":
            only_a += la[i1:i2]
            only_b += lb[j1:j2]
    ta, tb = Counter(terms(a.text)), Counter(terms(b.text))
    return {"similarity": round(100 * sm.ratio()), "only_a": only_a[:40], "only_b": only_b[:40],
            "terms_a": [t for t, _ in (ta - tb).most_common(60) if not tb[t]][:12], "terms_b": [t for t, _ in (tb - ta).most_common(60) if not ta[t]][:12]}
