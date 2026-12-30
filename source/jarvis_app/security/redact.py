"""Finding and masking secrets, in one place, for logs, storage and everything sent to a model.

Detection is layered: known token shapes, labelled values, credentials inside
addresses, private key blocks, long random-looking strings, terms the user has
listed, and exact values registered at runtime (such as the Gemini key).
It can't catch everything: a password written with no label in ordinary words
looks like ordinary words.
"""
from __future__ import annotations

import itertools
import logging
import math
import re
import threading
import time

K, P, T, KEY, C = "[REDACTED_API_KEY]", "[REDACTED_PASSWORD]", "[REDACTED_TOKEN]", "[REDACTED_PRIVATE_KEY]", "[REDACTED_CREDENTIAL]"
MASK = "[REDACTED"  # every placeholder starts like this
SEP = "\x1e"        # joins document sections, kept through redaction

_lock = threading.Lock()
_known: dict[str, str] = {}
_terms: list[str] = []
_pin = ""


def set_pin(pin: str) -> None:
    """The user's PIN, kept in memory only once it has been typed correctly, so it can be recognised elsewhere."""
    global _pin
    with _lock:
        _pin = pin


def looks_like_pin(text: str, *, asked: bool = False, waiting: bool = False) -> bool:
    """Has the PIN been typed into the chat by mistake? `asked`: JARVIS is waiting for an answer, `waiting`: for an approval."""
    low = text.lower()
    if _pin and re.search(rf"\bpin\b.{{0,25}}(?<!\d){_pin}(?!\d)|(?<!\d){_pin}(?!\d).{{0,25}}\bpin\b", low, re.S):
        return True
    rest = re.sub(r"\b(?:my|the|pin|code|number|is|it|its|s|use|enter|here|ok|okay|and|with|jarvis|please|try)\b|[^\w]+", "", low)
    if not re.fullmatch(r"[0-9]{4,12}", rest):
        return False
    return rest == _pin or "pin" in low or waiting or not asked


def register_secret(value: str, mask: str = K) -> None:
    """Mask this exact value everywhere from now on."""
    if value and len(value) >= 8:
        with _lock:
            _known[value] = mask


def set_terms(terms: list[str]) -> None:
    global _terms
    with _lock:
        _terms = [t for t in terms if len(t) >= 3]


_BLOCK = re.compile(r"-----BEGIN [A-Z0-9 ]*(?:PRIVATE KEY|OPENSSH)[A-Z ]*-----.*?(?:-----END [A-Z0-9 ]*-----|\Z)", re.S)
_SHAPES = [
    (re.compile(r"\bAIza[0-9A-Za-z_-]{20,}"), K),
    (re.compile(r"\bAQ\.[0-9A-Za-z_-]{16,}"), K),
    (re.compile(r"\b(?:sk|pk|rk)[-_](?:live_|test_|proj-|ant-)?[A-Za-z0-9_-]{16,}"), K),
    (re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"), K),
    (re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}|\bgithub_pat_[A-Za-z0-9_]{20,}|\bglpat-[A-Za-z0-9_-]{16,}"), T),
    (re.compile(r"\bxox[abeprs]-[A-Za-z0-9-]{10,}|\bya29\.[A-Za-z0-9_-]{16,}|\bhf_[A-Za-z0-9]{20,}|\bnpm_[A-Za-z0-9]{30,}"), T),
    (re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}(?:\.[A-Za-z0-9_-]*)?"), T),
    # FAKE_TEST_TOKEN_123456, PROD_API_KEY_9f8e7d
    (re.compile(r"\b(?:[A-Z0-9]+_)*(?:TOKEN|SECRET|APIKEY|KEY|PASSWORD|PASSWD|CREDENTIAL)_(?=[A-Za-z0-9]*\d)[A-Za-z0-9]{6,}\b"), T),
    (re.compile(r"\bSG\.[A-Za-z0-9_-]{16,}\.[A-Za-z0-9_-]{16,}|\bxapp-[A-Za-z0-9-]{20,}"), T),
]
# user:password@host in any address
_URL = re.compile(r"(\b[a-z][a-z0-9+.-]{1,20}://[^\s:/@]{0,100}:)([^\s@/]{1,200})(@)", re.I)
_GAP = rf"[\s{SEP}]*"
_AUTH = re.compile(rf"(?i)\b((?:proxy-)?authorization{_GAP}[:=]{_GAP}(?:bearer|basic|token)?{_GAP}|bearer\s+)([A-Za-z0-9._~+/=-]{{8,}})")
_COOKIE = re.compile(r"(?im)\b((?:set-)?cookie\s*:\s*)([^\r\n\x1e]{4,})")
_Q = r"[\"'`“”]?"
# label, separator, value. An explicit separator means any value counts.
_LABEL = re.compile(
    rf"(?i)(?<![A-Za-z])((?:[A-Za-z0-9]+[_ -]){{0,3}}?(pass(?:word|code|phrase|wd)?|pwd|secret(?:[_ -]?key)?|api[_ -]?key|access[_ -]?key(?:[_ -]?id)?|(?:access|refresh|auth|bearer|session|csrf)[_ -]?token|token|session[_ -]?id|client[_ -]?secret|private[_ -]?key|credentials?|connection[_ -]?string){_Q}{_GAP}(?:=>|:=|[:=：]){_GAP}[\[(]?{_Q})"
    rf"([^\s\"'`,;“”<>{SEP}\[][^\s\"'`,;“”<>{SEP}]{{2,}})")
_PIN = re.compile(rf"(?i)\b((?:my\s+|the\s+)?pin(?:\s*(?:code|number))?{_GAP}(?:is|was|to|=|:|as){_GAP})([0-9]{{3,12}})\b")
# "my password is hunter2": without a separator, only values that hold a digit or symbol
_SAID = re.compile(r"(?i)\b((?:password|passcode|passphrase|api[_ -]?key|secret|token)\s+(?:is|was|to|as)\s+[\"'`“]?)(?=[^\s\"'`,;]*[\d!@#$%^&*])([^\s\"'`,;”]{4,})")
_BARE = re.compile(r"(?i)\b((?:password|passcode|passphrase)\s+)(?=[^\s,;]*\d)(?=[^\s,;]*[a-z])([^\s\"'`,;()\[\]]{6,})")  # "Password hunter2!"
_CODE = re.compile(r"(?i)\b((?:otp|one[- ]time (?:code|password)|verification code|cvv2?|cvc|security code(?=\s*[:=：]))\s*(?:is|:|=|：)?\s*)([0-9]{3,8})\b")
_KEYVAL = re.compile(r"(?i)(?<![\w-])(?<!primary )(?<!foreign )(?<!sort )(key\s*=\s*[\"']?)(?=[a-z0-9]*\d)(?=[a-z0-9]*[a-z])([a-z0-9]{10,})(?![\w-])")
_CARD = re.compile(r"(?<![\d-])[3-6](?:[ -]?\d){12,18}(?!\d)")
_AADHAAR = re.compile(r"(?i)(\b(?:aadhaa?r|uidai|uid)\b\W{0,4}(?:(?:card|no|number|is)\W{1,3}){0,3})?(?<![\d-])(\d{4})([ -]?)(\d{4})\3(\d{4})(?![\d-])")
_LONG = re.compile(r"(?<![\w/\\.-])[A-Za-z0-9+/_-]{28,}={0,2}(?![\w/\\-])")
_ORDINARY = {"yes", "no", "none", "null", "true", "false", "required", "optional", "string", "str", "text", "hidden", "here", "changed", "reset", "field", "input", "the", "count", "limit", "limits", "os.environ", "your"}


_D = [[(i + j) % 5 if i < 5 and j < 5 else (i + j - 5) % 5 + 5 if i < 5 else (i - j) % 5 + 5 if j < 5 else (i - j) % 5 for j in range(10)] for i in range(10)]
_Pm = [[0, 1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 5, 7, 6, 2, 8, 3, 0, 9, 4]]
for _ in range(6):
    _Pm.append([_Pm[-1][x] for x in _Pm[1]])


def _aadhaar(m: re.Match) -> str:
    """An Indian ID number: named as one, or 12 digits that pass its check digit. Rows of years and amounts rarely do."""
    n, c = m[2] + m[4] + m[5], 0
    for i, ch in enumerate(reversed(n)):
        c = _D[c][_Pm[i % 8][int(ch)]]
    line = m.string[m.string.rfind("\n", 0, m.start()) + 1:m.string.find("\n", m.end()) if "\n" in m.string[m.end():] else len(m.string)]
    alone = line.strip(" \r\t.;,") == m[0].strip()  # in a row with other words or numbers it's far more likely to be figures
    return f"{m[1] or ''}{C}" if m[1] or (alone and n[0] in "23456789" and c == 0) else m[0]


def _card(m: re.Match) -> str:
    """13 to 19 digits that pass the check every payment card number passes, even with an expiry or CVV right after."""
    ends = [i for i in range(len(m[0]), 0, -1) if i == len(m[0]) or m[0][i] in " -"]
    for end in ends:
        d = [int(x) for x in m[0][:end] if x.isdigit()][::-1]
        if len(d) >= 13 and (sum(d[::2]) + sum(sum(divmod(2 * x, 10)) for x in d[1::2])) % 10 == 0:
            return C + m[0][end:]
    return m[0]


def _entropy(s: str) -> float:
    n = len(s)
    return -sum(c / n * math.log2(c / n) for c in (s.count(x) for x in set(s)))


def _mask_for(label: str) -> str:
    low = label.lower()
    return P if re.search(r"pass|pwd", low) else K if re.search(r"api|access.?key", low) else KEY if "private" in low else T if re.search(r"token|session", low) else C


def _keep(match_text: str, mask: str) -> str:
    return mask + SEP * match_text.count(SEP)


_PIECE = 60_000
_CUTS = re.compile(rf"[\n{SEP} ,;]")


def redact(text: str) -> str:
    """Long text is done in pieces, cut only where the cut can't hide a secret, so the window stays responsive."""
    if len(text) <= 2 * _PIECE:
        return _redact(text)
    text = _BLOCK.sub(lambda m: _keep(m[0], KEY), text)  # key blocks can be longer than a piece
    out, i = [], 0
    while len(text) - i > 2 * _PIECE:
        cut = i + 2 * _PIECE
        for m in itertools.islice(_CUTS.finditer(text, i + _PIECE, cut), 200):
            p = m.start()
            a, b = text[max(i, p - 400):p], text[p:p + 400]
            if _redact(a + b) == _redact(a) + _redact(b):
                cut = p
                break
        out.append(_redact(text[i:cut]))
        i = cut
        time.sleep(0)  # let other threads run
    return "".join([*out, _redact(text[i:])])


def redact_tree(x, skip: frozenset[str] = frozenset({"path", "path2", "folder", "id", "app_id", "project_id", "url", "sha256"})):
    """Redact every string inside a record. Paths and ids are kept, because buttons use them."""
    if isinstance(x, str):
        return redact(x)
    if isinstance(x, dict):
        return {k: v if k in skip else redact_tree(v, skip) for k, v in x.items()}
    return [redact_tree(v, skip) for v in x] if isinstance(x, (list, tuple)) else x


def _redact(text: str) -> str:
    if not text:
        return text
    with _lock:
        known, terms = sorted(_known.items(), key=lambda kv: -len(kv[0])), list(_terms)
    for value, mask in known:
        text = text.replace(value, mask)
    if len(_pin) >= 6:  # a shorter one would also hide ordinary numbers such as years and ports
        text = re.sub(rf"(?<![\d.]){_pin}(?!\d)", C, text)
    text = _BLOCK.sub(lambda m: _keep(m[0], KEY), text)
    text = _URL.sub(lambda m: f"{m[1]}{P}{m[3]}", text)
    text = _COOKIE.sub(lambda m: f"{m[1]}{C}", text)
    text = _AUTH.sub(lambda m: f"{m[1]}{T}", text)
    for pat, mask in _SHAPES:
        text = pat.sub(mask, text)

    def labelled(m: re.Match) -> str:
        v = m[3].rstrip(".)")
        if v.lower() in _ORDINARY or v.startswith(("(", "{", "$", "%", "os.", "process.env")) or MASK in m[0]:
            return m[0]
        return f"{m[1]}{_mask_for(m[2])}{m[3][len(v):]}"

    text = _LABEL.sub(labelled, text)
    text = _PIN.sub(lambda m: f"{m[1]}{C}", text)
    text = _SAID.sub(lambda m: m[0] if MASK in m[0] else f"{m[1]}{_mask_for(m[1])}", text)

    text = _CARD.sub(_card, text)
    text = _AADHAAR.sub(_aadhaar, text)
    text = _BARE.sub(lambda m: m[0] if MASK in m[0] or re.fullmatch(r"[A-Z][a-z]+\d{2,4}", m[2]) else f"{m[1]}{P}", text)
    text = _CODE.sub(lambda m: f"{m[1]}{C}", text)
    text = _KEYVAL.sub(lambda m: f"{m[1]}{K}", text)

    def random_looking(m: re.Match) -> str:
        s = m[0]
        mixed = bool(re.search(r"[a-z]", s)) and bool(re.search(r"[A-Z]", s)) and len(re.findall(r"\d", s)) >= 3
        return C if mixed and s.count("/") < 3 and _entropy(s) > 4.0 else s

    text = _LONG.sub(random_looking, text)
    for t in terms:
        text = re.sub(re.escape(t), C, text, flags=re.I)
    return text


def redact_parts(parts: list[str]) -> list[str]:
    """Redact a document as a whole, so a secret split across sections is still seen."""
    clean = [p.replace(SEP, " ") for p in parts]
    out = redact(SEP.join(clean)).split(SEP)
    # Losing count would misplace text, so fall back to the stricter of the two.
    return out if len(out) == len(parts) else [redact(p) for p in clean]


def count(text: str) -> int:
    return text.count(MASK)


def has_secret(text: str) -> bool:
    return redact(text) != text


class RedactingFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = redact(record.getMessage())
        record.args = ()
        if record.exc_info and not record.exc_text:
            record.exc_text = redact(logging.Formatter().formatException(record.exc_info))
        return True
