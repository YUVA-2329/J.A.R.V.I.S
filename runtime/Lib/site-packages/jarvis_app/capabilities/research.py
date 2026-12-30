"""Public web research: search, fetch, extract, check citations. Never sends local content."""
from __future__ import annotations

import asyncio
import datetime as dt
import ipaddress
import re
import socket
from dataclasses import asdict, dataclass
from urllib.parse import urljoin, urlsplit

import httpx

from ..errors import Denied, JarvisError, Unavailable

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) JARVIS/1.0 personal research"
MAX_PAGE = 4_000_000
STYLES = {
    "quick": {"label": "Quick", "queries": 1, "pages": 3}, "focused": {"label": "Focused", "queries": 2, "pages": 5},
    "technical": {"label": "Technical", "queries": 2, "pages": 6}, "docs_first": {"label": "Documentation first", "queries": 2, "pages": 6},
    "comparison": {"label": "Comparison", "queries": 3, "pages": 7}, "fact_check": {"label": "Fact check", "queries": 3, "pages": 7},
    "latest": {"label": "Latest release", "queries": 2, "pages": 6},
}
_LOW = ("pinterest.", "quora.com", "facebook.com", "instagram.com", "tiktok.com", "x.com", "twitter.com", "youtube.com")


_NAT64, _COMPAT = ipaddress.ip_network("64:ff9b::/96"), ipaddress.ip_network("::/96")
PAGE_SECONDS = 30  # for one page, however slowly it arrives


@dataclass
class Source:
    n: int
    title: str
    publisher: str
    domain: str
    url: str
    published: str  # ISO date found on the page, or ""
    retrieved: str
    text: str
    primary: bool = False
    stale: bool = False


def choose_style(q: str) -> str:
    low = q.lower()
    if re.search(r"\b(vs\.?|versus|compare|comparison|difference between|better)\b", low):
        return "comparison"
    if re.search(r"\b(is it true|fact[- ]?check|did .+ really|myth)\b", low):
        return "fact_check"
    if re.search(r"\b(latest|newest|current|today|this (?:week|month|year)|release|version|recent|news|now)\b", low):
        return "latest"
    if re.search(r"\b(docs|documentation|api reference|how to (?:install|configure|use)|syntax)\b", low):
        return "docs_first"
    if re.search(r"\b(error|exception|library|framework|algorithm|protocol|architecture|benchmark)\b", low):
        return "technical"
    return "focused"


def build_queries(q: str, style: str, today: dt.date) -> list[str]:
    base = re.sub(r"(?i)^(?:please\s+)?(?:tell me|find out|what is|what are|what's|who is|the)\s+", "", q).strip(" ?.") or q
    out = [base]
    if style == "latest":
        out.append(f"{base} {today:%B %Y}")
    elif style == "docs_first":
        out.append(f"{base} official documentation")
    elif style == "technical":
        out.append(f"{base} documentation github")
    elif style == "comparison":
        out += [f"{base} comparison", f"{base} benchmark differences"]
    elif style == "fact_check":
        out += [f"{base} fact check", f"{base} evidence"]
    elif style == "focused":
        out.append(f"{base} official")
    return out[: STYLES[style]["queries"]]


def is_primary(url: str, question: str) -> bool:
    host = (urlsplit(url).hostname or "").removeprefix("www.")
    path = urlsplit(url).path.lower()
    if re.search(r"\.(?:gov|edu|mil)(?:\.\w\w)?$|\.(?:gov|ac|nic)\.\w\w$|\.int$", host) or host.startswith(("docs.", "developer.", "developers.", "learn.", "support.")):
        return True
    if host in ("github.com", "arxiv.org", "pypi.org", "npmjs.com", "huggingface.co") or "/docs" in path or "/releases" in path:
        return True
    name = host.split(".")[-2] if host.count(".") else host
    return len(name) > 3 and name in re.sub(r"[^a-z0-9]", "", question.lower())


def is_public(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if ip.version == 6:
        inner = ip.ipv4_mapped or ip.sixtofour or (ip.teredo[1] if ip.teredo else None)
        if ip in _NAT64 or ip in _COMPAT:  # an IPv4 address carried in the last 32 bits
            inner = ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
        if ip.is_site_local or ip in _COMPAT or (inner and not is_public(inner)):
            return False
    return ip.is_global and not ip.is_multicast


async def check_public(url: str) -> str:
    """Refuse anything that isn't an ordinary public website, and return an address to pin."""
    u = urlsplit(url)
    try:
        port = u.port
    except ValueError:
        port = -1
    if u.scheme not in ("http", "https") or not u.hostname or u.username or port not in (None, 80, 443):
        raise Denied("That address isn't a public web page.")
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(u.hostname, port or (443 if u.scheme == "https" else 80), type=socket.SOCK_STREAM)
    except OSError as e:
        raise Unavailable(f"{u.hostname} couldn't be found.") from e
    ips = [ipaddress.ip_address(i[4][0].split("%")[0]) for i in infos]
    if not ips or not all(map(is_public, ips)):
        raise Denied("That address points inside your network, so it was skipped.")
    return str(ips[0])


class PinnedTransport(httpx.AsyncHTTPTransport):
    """Connects to the address that was checked, so DNS can't change in between."""

    async def handle_async_request(self, request):
        ip = await check_public(str(request.url))
        host = request.url.host
        request.extensions = {**request.extensions, "sni_hostname": host}
        request.headers["Host"] = host
        request.url = request.url.copy_with(host=ip)
        return await super().handle_async_request(request)


class Research:
    def __init__(self, transport: httpx.AsyncBaseTransport | None = None, search_fn=None, now=lambda: dt.datetime.now(dt.timezone.utc)):
        self._transport, self._search_fn, self._now = transport, search_fn, now

    async def search(self, query: str) -> list[dict]:
        def run():
            if self._search_fn:
                return self._search_fn(query)
            from ddgs import DDGS

            return DDGS(timeout=12).text(query, max_results=8)

        try:
            rows = await asyncio.wait_for(asyncio.to_thread(run), 30)
        except Exception as e:
            if type(e).__name__ == "DDGSException" and "No results" in str(e):
                return []
            raise Unavailable("The web search didn't answer. Check your internet connection.") from e
        return [{"url": r.get("href") or r.get("url", ""), "title": r.get("title", ""), "snippet": r.get("body", "")} for r in rows if r.get("href") or r.get("url")]

    async def fetch(self, url: str) -> tuple[str, str]:
        async with httpx.AsyncClient(transport=self._transport or PinnedTransport(retries=1), timeout=httpx.Timeout(15, connect=8), headers={"User-Agent": UA, "Accept": "text/html,text/plain;q=0.9"},
                                     follow_redirects=False, trust_env=False) as c:
            for _ in range(6):
                async with c.stream("GET", url) as r:
                    if r.is_redirect:
                        url = urljoin(url, r.headers.get("location", ""))
                        continue
                    if r.status_code != 200:
                        raise Unavailable(f"The page answered {r.status_code}.")
                    if not re.match(r"text/(?:html|plain)|application/xhtml", r.headers.get("content-type", "text/html")):
                        raise Unavailable("Not a readable page.")
                    body = b""
                    async for part in r.aiter_bytes():
                        body += part
                        if len(body) > MAX_PAGE:
                            break
                    return url, body.decode(r.charset_encoding or "utf-8", "replace")
        raise Unavailable("Too many redirects.")

    def extract(self, n: int, url: str, html: str, fallback_title: str, question: str, style: str) -> Source | None:
        import trafilatura

        d = trafilatura.bare_extraction(html, url=url, with_metadata=True, include_comments=False, include_tables=True)
        d = d.as_dict() if hasattr(d, "as_dict") else (d or {})
        text = (d.get("text") or "").strip()
        if len(text) < 200:
            return None
        host = (urlsplit(url).hostname or "").removeprefix("www.")
        date = d.get("date") or ""
        try:
            age = (self._now().date() - dt.date.fromisoformat(date)).days if date else None
        except ValueError:
            date, age = "", None
        if age is not None and age < 0:
            date, age = "", None  # a date in the future is a misread, so don't show it
        return Source(n, (d.get("title") or fallback_title or host)[:200], (d.get("sitename") or host)[:100], host, url, date,
                      self._now().isoformat(timespec="seconds"), text, is_primary(url, question), bool(age is not None and age > (365 if style == "latest" else 1095)))

    async def gather(self, question: str, style: str, step, check) -> list[Source]:
        plan = STYLES[style]
        queries = build_queries(question, style, self._now().date())
        seen: dict[str, dict] = {}
        for q in queries:
            check()
            step(f"Searching for “{q}”")
            for rank_, h in enumerate(await self.search(q)):
                host = (urlsplit(h["url"]).hostname or "").removeprefix("www.")
                key = h["url"].split("#")[0].rstrip("/")
                if not host or key in seen or any(x in host for x in _LOW):
                    continue
                h["score"] = rank_ - (4 if is_primary(h["url"], question) else 0)
                seen[key] = h
        if not seen:
            raise JarvisError("The search found nothing useful for that.")
        ranked, hosts = [], {}
        for h in sorted(seen.values(), key=lambda h: h["score"]):
            host = urlsplit(h["url"]).hostname
            hosts[host] = hosts.get(host, 0) + 1
            if hosts[host] <= 2:
                ranked.append(h)
        out: list[Source] = []
        batch = plan["pages"]
        for i in range(0, min(len(ranked), batch * 2), batch):
            check()
            todo = ranked[i:i + batch]
            step(f"Reading {len(todo)} pages")
            pages = await asyncio.gather(*(asyncio.wait_for(self.fetch(h["url"]), PAGE_SECONDS) for h in todo), return_exceptions=True)
            for h, p in zip(todo, pages):
                if isinstance(p, BaseException):
                    continue
                s = await asyncio.to_thread(self.extract, len(out) + 1, p[0], p[1], h["title"], question, style)
                if s and len(out) < plan["pages"]:
                    out.append(s)
                    step(f"Read {s.domain}: {s.title}")
            if len(out) >= min(3, plan["pages"]):
                break
        if not out:
            raise Unavailable("Search worked, but none of the pages could be read.")
        return out


def check_citations(answer: str, sources: list[Source]) -> tuple[str, list[str]]:
    """Drop citations to sources that don't exist and flag weakly supported or uncited claims."""
    from .documents import terms

    valid = {s.n: s for s in sources}
    notes, invented, weak, bare = [], 0, 0, 0
    lines = []
    for line in answer.splitlines():
        parts = re.split(r"(?<=[.!?\]])\s+(?=[A-Z“\"(\[])", line)
        kept = []
        for sent in parts:
            nums = [int(x) for g in re.findall(r"\[([\d,\s]+)\]", sent) for x in re.findall(r"\d+", g)]
            bad = [n for n in nums if n not in valid]
            if bad:
                invented += len(bad)
                sent = re.sub(r"\s*\[([\d,\s]+)\]", lambda m: "".join(f" [{n}]" for n in re.findall(r"\d+", m[1]) if int(n) in valid), sent)
            good = [n for n in nums if n in valid]
            ws = set(terms(re.sub(r"\[[\d,\s]+\]", "", sent)))
            digits = set(re.findall(r"\d[\d.,]*\d|\d", re.sub(r"\[[\d,\s]+\]", "", sent)))
            if good and len(ws) >= 4:
                blob = " ".join(valid[n].text for n in good).lower()
                support = sum(w in blob for w in ws) / len(ws)
                if support < 0.45 or any(d not in blob for d in digits):
                    weak += 1
                    sent += " (not confirmed in the cited page)"
            elif not good and len(ws) >= 6 and not re.match(r"(?i)\W*(?:inference|uncertain|sources (?:disagree|differ))", sent):
                bare += 1
            kept.append(sent)
        lines.append(" ".join(kept))
    if invented:
        notes.append(f"{invented} citation{'s' if invented > 1 else ''} pointed to a source that doesn't exist and {'were' if invented > 1 else 'was'} removed.")
    if weak:
        notes.append(f"{weak} statement{'s' if weak > 1 else ''} couldn't be matched to the cited page.")
    if bare:
        notes.append(f"{bare} statement{'s have' if bare > 1 else ' has'} no citation. Treat {'them' if bare > 1 else 'it'} as the model's own reasoning.")
    return "\n".join(lines).strip(), notes


def findings(question: str, sources: list[Source]) -> str:
    """Quoted key sentences per source, used when no model is available."""
    from .documents import Section, rank, terms

    q = set(terms(question))
    out = []
    for s in sources:
        sents = [x.strip() for x in re.split(r"(?<=[.!?])\s+|\n+", s.text) if 40 < len(x.strip()) < 320]
        best = rank([Section("", x) for x in sents], question)[:2]
        got = [b.text for b in best if q & set(terms(b.text))]
        if got:
            out.append(f"- {got[0]} [{s.n}]")
    return "\n".join(out) or "None of the pages addressed the question directly. The sources are listed below."


def public(s: Source) -> dict:
    d = asdict(s)
    d.pop("text")
    return d
