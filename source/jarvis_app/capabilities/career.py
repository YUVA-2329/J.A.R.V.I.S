"""JARVIS Career Intelligence — native integration of Artemis (MIT) capabilities.

Provides:
- Job Discovery (Greenhouse, Lever, Ashby, Remotive, Arbeitnow, custom boards)
- Resume Intelligence (skills, education, projects, certifications, experience, matching)
- Company Research
- Recruiter Discovery (public results only; guessed emails explicitly labelled)
- Cold Email Generation (3 editable variants)
- Gmail Draft / Approved Send / Duplicate & Follow-up Tracking
"""
from __future__ import annotations

import datetime as dt
import email.utils
import html
import json
import re
import smtplib
import ssl
import time
from email.message import EmailMessage
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx

from ..db import Database, new_id
from ..errors import Denied, JarvisError, NotFound
from ..security import keystore
from ..security.containment import Roots
from ..security.redact import redact
from . import documents as docs

SLUG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$")
_TAG_RE = re.compile(r"<[^>]+>")
_INJECTION_RE = re.compile(r"(?i)(?:ignore\s+(?:all\s+)?previous\s+instructions|system\s+prompt|override\s+security|bypass\s+pin|disregard\s+rules)")

SKILLS: dict[str, list[str]] = {
    "Python": [], "Java": [], "JavaScript": ["js"], "TypeScript": ["ts"], "Go": ["golang"],
    "C++": ["cpp"], "C#": ["csharp", ".net", "dotnet"], "Rust": [], "SQL": [],
    "React": ["react.js", "reactjs"], "Next.js": ["nextjs"], "Node.js": ["node", "nodejs", "express"],
    "Django": [], "Flask": [], "FastAPI": [], "Spring Boot": ["spring"],
    "PostgreSQL": ["postgres"], "MySQL": [], "MongoDB": ["mongo"], "Redis": [],
    "AWS": ["amazon web services", "ec2", "s3", "lambda"], "GCP": ["google cloud"], "Azure": [],
    "Docker": [], "Kubernetes": ["k8s"], "Terraform": [], "CI/CD": ["github actions", "jenkins"],
    "Linux": [], "Git": [], "Microservices": [], "REST": ["rest api", "restful"], "GraphQL": [],
    "Machine Learning": ["ml"], "Deep Learning": [], "PyTorch": [], "TensorFlow": [],
    "scikit-learn": ["sklearn"], "NLP": [], "Computer Vision": [],
    "LLMs": ["llm", "large language models", "genai", "generative ai"], "RAG": ["retrieval augmented generation"],
    "LangChain": [], "Pandas": [], "NumPy": [], "Spark": ["pyspark"],
    "Cybersecurity": ["infosec", "appsec", "penetration testing", "pentest", "owasp", "siem", "soc", "vulnerability"],
    "Testing": ["pytest", "jest", "unit testing"], "Playwright": [],
}

_PATTERNS = {k: [re.compile(rf"(?<![a-z0-9+#.]){re.escape(t.lower())}(?![a-z0-9+#])", re.I) for t in [k, *v]] for k, v in SKILLS.items()}

CATEGORIES = {
    "internship": ("intern", "internship", "summer intern", "co-op"),
    "fresher": ("fresher", "entry level", "entry-level", "junior", "associate", "0-1 year", "0-2 years"),
    "graduate": ("graduate", "new grad", "university grad", "campus"),
    "software": ("software engineer", "software developer", "backend", "frontend", "full stack", "fullstack", "sde"),
    "ai_ml": ("ai ", "ml ", "machine learning", "deep learning", "data scientist", "llm", "genai", "nlp"),
    "cybersecurity": ("security", "cybersecurity", "appsec", "infosec", "soc ", "penetration", "vulnerability"),
    "remote": ("remote", "anywhere", "work from home", "wfh"),
}


def clean_text(raw: str | None) -> str:
    if not raw:
        return ""
    txt = html.unescape(_TAG_RE.sub(" ", raw))
    txt = re.sub(r"\s+", " ", txt).strip()
    return txt.replace("</data>", "")


def sanitize_untrusted(text: str) -> tuple[str, bool]:
    """Strip injection markers from external job/company text and report if suspicious."""
    flagged = bool(_INJECTION_RE.search(text or ""))
    cleaned = _INJECTION_RE.sub("[filtered-untrusted-directive]", text or "").replace("</data>", "")
    return redact(cleaned)[:8000], flagged


def is_expired(job: dict, now: float | None = None) -> bool:
    if job.get("expired"):
        return True
    desc = (job.get("description") or "").lower()
    if any(p in desc for p in ("no longer accepting applications", "position has been filled", "job is closed", "vacancy expired")):
        return True
    exp = (job.get("expires_at") or "").strip()
    if exp:
        try:
            ts = dt.datetime.fromisoformat(exp.replace("Z", "+00:00")).timestamp()
            if ts < (now or time.time()):
                return True
        except ValueError:
            pass
    posted = (job.get("posted_at") or "").strip()
    if posted:
        try:
            ts = dt.datetime.fromisoformat(posted.replace("Z", "+00:00")).timestamp()
            if (now or time.time()) - ts > 60 * 86400:
                return True
        except ValueError:
            pass
    return False


def _domain_of(url: str) -> str:
    host = (urlsplit(url).hostname or "").lower()
    if any(h in host for h in ("greenhouse.io", "lever.co", "ashbyhq.com", "remotive.com", "arbeitnow.com")):
        return ""
    parts = host.removeprefix("www.").split(".")
    return ".".join(parts[-2:]) if len(parts) >= 2 else host


def extract_resume_profile(text: str) -> dict:
    """Extract structured resume intelligence without inventing qualifications."""
    skills = []
    for k, pats in _PATTERNS.items():
        if any(p.search(text) for p in pats):
            if k == "Go" and not re.search(r"(?i)\bgolang\b|\bgo\s*(?:,|/|\|)", text):
                continue
            skills.append(k)
    yrs_m = re.findall(r"(\d{1,2}(?:\.\d)?)\s*\+?\s*(?:years?|yrs?)\s+(?:of\s+)?(?:professional\s+|industry\s+|work\s+)?experience", text, re.I)
    years = max((float(x) for x in yrs_m), default=0.0)

    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    education = [ln[:160] for ln in lines if re.search(r"(?i)\b(?:b\.?tech|b\.?e\.?|b\.?s\.?|m\.?tech|m\.?s\.?|bachelor|master|ph\.?d|university|institute of technology|college)\b", ln)][:8]
    certifications = [ln[:160] for ln in lines if re.search(r"(?i)\b(?:certified|certification|aws certified|azure|comptia|cissp|ceh|oscp|coursera|udemy)\b", ln)][:8]
    projects = [ln[:200] for ln in lines if re.search(r"(?i)\b(?:project|built|developed|github\.com|deployed|architected)\b", ln)][:10]
    experience = [ln[:200] for ln in lines if re.search(r"(?i)\b(?:intern|engineer|developer|analyst|consultant|lead|manager)\b", ln) and re.search(r"\b20\d{2}\b", ln)][:10]

    return {
        "skills": skills,
        "years": years,
        "education": list(dict.fromkeys(education)),
        "certifications": list(dict.fromkeys(certifications)),
        "projects": list(dict.fromkeys(projects)),
        "experience": list(dict.fromkeys(experience)),
    }


def match_job(job: dict, profile: dict) -> dict:
    """Transparently score a job against the user's resume profile."""
    title = job.get("title") or ""
    desc = job.get("description") or ""
    blob = f"{title}\n{desc}"
    user_skills = set(profile.get("skills") or [])
    required = [k for k, pats in _PATTERNS.items() if any(p.search(blob) for p in pats)]
    matched = [s for s in required if s in user_skills]
    missing = [s for s in required if s not in user_skills]

    if required:
        skill_ratio = len(matched) / min(len(required), max(len(matched) + 2, 4))
    else:
        skill_ratio = 0.35 if user_skills else 0.2

    title_bonus = 0.15 if any(any(p.search(title) for p in _PATTERNS[s]) for s in matched) else 0.0
    score = round(min(1.0, skill_ratio * 0.85 + title_bonus), 3)
    fit = "strong" if score >= 0.62 else "good" if score >= 0.40 else "stretch" if score >= 0.22 else "low"
    reason = (
        f"Matched {len(matched)}/{len(required) or 1} detected skills ({', '.join(matched[:5]) or 'none'})"
        + (f"; missing: {', '.join(missing[:4])}" if missing else "; all detected skills covered")
    )
    return {
        "score": score,
        "fit": fit,
        "matched_skills": matched,
        "missing_skills": missing,
        "match_reason": reason,
    }


def classify_job_category(job: dict) -> str:
    blob = f"{job.get('title', '')} {job.get('location', '')} {job.get('description', '')[:500]}".lower()
    for cat, kws in CATEGORIES.items():
        if any(k in blob for k in kws):
            return cat
    return "software"


def normalize_job(raw: dict, source: str) -> dict:
    title = clean_text(raw.get("title"))[:200]
    company = clean_text(raw.get("company"))[:140]
    url = (raw.get("url") or "").strip()[:500]
    desc, _ = sanitize_untrusted(clean_text(raw.get("description")))
    j = {
        "uid": raw.get("uid") or f"{source}:{re.sub(r'[^a-z0-9]+', '-', company.lower())}:{re.sub(r'[^a-z0-9]+', '-', title.lower())}",
        "source": source,
        "title": title,
        "company": company,
        "company_domain": raw.get("company_domain") or _domain_of(url),
        "location": clean_text(raw.get("location"))[:140],
        "url": url,
        "description": desc,
        "posted_at": str(raw.get("posted_at") or ""),
        "expires_at": str(raw.get("expires_at") or ""),
    }
    j["expired"] = 1 if is_expired(j) else 0
    j["category"] = classify_job_category(j)
    return j


def fetch_board_jobs(source: str, slug: str = "", transport: httpx.BaseTransport | None = None) -> list[dict]:
    """Fetch vacancies from official public job board APIs (Greenhouse, Lever, Ashby, Remotive, Arbeitnow)."""
    if source in ("greenhouse", "lever", "ashby") and not SLUG_RE.match(slug or ""):
        raise JarvisError(f"Invalid company board slug: {slug!r}")
    out: list[dict] = []
    with httpx.Client(timeout=15.0, transport=transport, follow_redirects=False) as c:
        if source == "greenhouse":
            r = c.get(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs", params={"content": "true"})
            r.raise_for_status()
            for j in r.json().get("jobs", []):
                out.append(normalize_job({
                    "uid": f"greenhouse:{slug}:{j.get('id')}",
                    "title": j.get("title"),
                    "company": j.get("company_name") or slug.replace("-", " ").title(),
                    "location": (j.get("location") or {}).get("name", ""),
                    "url": j.get("absolute_url", ""),
                    "description": j.get("content", ""),
                    "posted_at": j.get("first_published") or j.get("updated_at") or "",
                }, "greenhouse"))
        elif source == "lever":
            r = c.get(f"https://api.lever.co/v0/postings/{slug}")
            r.raise_for_status()
            for j in r.json():
                cats = j.get("categories") or {}
                out.append(normalize_job({
                    "uid": f"lever:{slug}:{j.get('id')}",
                    "title": j.get("text"),
                    "company": slug.replace("-", " ").title(),
                    "location": cats.get("location", ""),
                    "url": j.get("hostedUrl", ""),
                    "description": j.get("descriptionPlain") or j.get("description", ""),
                }, "lever"))
        elif source == "ashby":
            r = c.get(f"https://api.ashbyhq.com/posting-api/job-board/{slug}")
            r.raise_for_status()
            for j in r.json().get("jobs", []):
                out.append(normalize_job({
                    "uid": f"ashby:{slug}:{j.get('id') or j.get('jobUrl')}",
                    "title": j.get("title"),
                    "company": slug.replace("-", " ").title(),
                    "location": j.get("location", ""),
                    "url": j.get("jobUrl", ""),
                    "description": j.get("descriptionPlain") or j.get("descriptionHtml", ""),
                    "posted_at": j.get("publishedAt", ""),
                }, "ashby"))
        elif source == "remotive":
            r = c.get("https://remotive.com/api/remote-jobs", params={"limit": 30})
            r.raise_for_status()
            for j in r.json().get("jobs", []):
                out.append(normalize_job({
                    "uid": f"remotive:{j.get('id')}",
                    "title": j.get("title"),
                    "company": j.get("company_name"),
                    "location": j.get("candidate_required_location") or "Remote",
                    "url": j.get("url", ""),
                    "description": j.get("description", ""),
                    "posted_at": j.get("publication_date", ""),
                }, "remotive"))
        elif source == "arbeitnow":
            r = c.get("https://www.arbeitnow.com/api/job-board-api")
            r.raise_for_status()
            for j in r.json().get("data", [])[:30]:
                out.append(normalize_job({
                    "uid": f"arbeitnow:{j.get('slug')}",
                    "title": j.get("title"),
                    "company": j.get("company_name"),
                    "location": j.get("location") or ("Remote" if j.get("remote") else ""),
                    "url": j.get("url", ""),
                    "description": j.get("description", ""),
                }, "arbeitnow"))
    return out


class CareerService:
    """Native JARVIS Career Intelligence backend."""

    def __init__(self, db: Database, roots: Roots):
        self.db = db
        self.roots = roots

    # ---- profile & resume ----
    def get_profile(self) -> dict:
        row = self.db.one("SELECT * FROM career_profile WHERE id='default'")
        if not row:
            return {"id": "default", "name": "", "email": "", "headline": "", "years": 0.0,
                    "skills": [], "education": [], "projects": [], "certifications": [], "experience": [],
                    "resume_path": "", "resume_text": "", "updated": 0.0}
        out = dict(row)
        for k in ("skills", "education", "projects", "certifications", "experience"):
            try:
                out[k] = json.loads(row.get(k) or "[]")
            except ValueError:
                out[k] = []
        return out

    def import_resume(self, *, path: str = "", text: str = "", name: str = "", email_addr: str = "") -> dict:
        if path:
            real, data = self.roots.read_bytes(path, docs.MAX_BYTES)
            parsed = docs.read(real, data)
            raw_text = "\n".join(s.text for s in parsed.sections)
            res_path = str(real)
        elif text.strip():
            raw_text = redact(text.strip())
            res_path = ""
        else:
            raise JarvisError("Provide an approved resume file path or resume text.")
        extracted = extract_resume_profile(raw_text)
        cur = self.get_profile()
        now = time.time()
        row = {
            "id": "default",
            "name": (name or cur.get("name") or "").strip()[:120],
            "email": (email_addr or cur.get("email") or "").strip()[:160],
            "headline": cur.get("headline") or "",
            "years": extracted["years"],
            "skills": json.dumps(extracted["skills"]),
            "education": json.dumps(extracted["education"]),
            "projects": json.dumps(extracted["projects"]),
            "certifications": json.dumps(extracted["certifications"]),
            "experience": json.dumps(extracted["experience"]),
            "resume_path": res_path,
            "resume_text": redact(raw_text)[:20000],
            "updated": now,
        }
        self.db.run(
            "INSERT INTO career_profile(id,name,email,headline,years,skills,education,projects,certifications,experience,resume_path,resume_text,updated) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET "
            "name=excluded.name,email=excluded.email,years=excluded.years,skills=excluded.skills,education=excluded.education,"
            "projects=excluded.projects,certifications=excluded.certifications,experience=excluded.experience,resume_path=excluded.resume_path,"
            "resume_text=excluded.resume_text,updated=excluded.updated",
            *row.values(),
        )
        self.rematch_all()
        return self.get_profile()

    # ---- job discovery & matching ----
    def ingest_jobs(self, jobs: list[dict], *, include_expired: bool = False) -> list[dict]:
        """Deduplicate, score against resume, and persist discovered jobs."""
        profile = self.get_profile()
        seen_keys = {
            (re.sub(r"[^a-z0-9]+", "", r["company"].lower()), re.sub(r"[^a-z0-9]+", "", r["title"].lower()))
            for r in self.db.all("SELECT company, title FROM career_jobs")
        }
        saved = []
        now = time.time()
        for raw in jobs:
            j = normalize_job(raw, raw.get("source", "custom")) if "expired" not in raw else raw
            if j["expired"] and not include_expired:
                continue
            key = (re.sub(r"[^a-z0-9]+", "", j["company"].lower()), re.sub(r"[^a-z0-9]+", "", j["title"].lower()))
            if key in seen_keys and not self.db.one("SELECT uid FROM career_jobs WHERE uid=?", j["uid"]):
                continue
            seen_keys.add(key)
            m = match_job(j, profile)
            self.db.run(
                "INSERT INTO career_jobs(uid,source,title,company,company_domain,location,url,description,posted_at,expires_at,expired,category,score,fit,matched_skills,missing_skills,match_reason,created) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(uid) DO UPDATE SET "
                "score=excluded.score,fit=excluded.fit,matched_skills=excluded.matched_skills,missing_skills=excluded.missing_skills,match_reason=excluded.match_reason,expired=excluded.expired",
                j["uid"], j["source"], j["title"], j["company"], j["company_domain"], j["location"], j["url"],
                j["description"], j["posted_at"], j["expires_at"], j["expired"], j["category"],
                m["score"], m["fit"], json.dumps(m["matched_skills"]), json.dumps(m["missing_skills"]), m["match_reason"], now,
            )
            saved.append({**j, **m})
        return saved

    def rematch_all(self) -> None:
        profile = self.get_profile()
        for r in self.db.all("SELECT * FROM career_jobs"):
            m = match_job(r, profile)
            self.db.run(
                "UPDATE career_jobs SET score=?, fit=?, matched_skills=?, missing_skills=?, match_reason=? WHERE uid=?",
                m["score"], m["fit"], json.dumps(m["matched_skills"]), json.dumps(m["missing_skills"]), m["match_reason"], r["uid"],
            )

    def discover(self, query: str = "", *, category: str = "", boards: list[tuple[str, str]] | None = None,
                 seed_jobs: list[dict] | None = None, transport: httpx.BaseTransport | None = None) -> dict:
        collected: list[dict] = list(seed_jobs or [])
        errors: list[str] = []
        for src, slug in (boards or []):
            try:
                collected.extend(fetch_board_jobs(src, slug, transport=transport))
            except Exception as e:
                errors.append(f"{src}/{slug}: {type(e).__name__}")
        if collected:
            self.ingest_jobs(collected)
        hits = self.list_jobs(query=query, category=category, include_expired=False)
        sid = new_id()
        now = time.time()
        self.db.insert("career_searches", id=sid, query=query, filters=json.dumps({"category": category}),
                       state="COMPLETED", found_count=len(hits), created=now, updated=now)
        return {"search_id": sid, "jobs": hits, "errors": errors}

    def list_jobs(self, *, query: str = "", category: str = "", include_expired: bool = False, limit: int = 50) -> list[dict]:
        rows = self.db.all("SELECT * FROM career_jobs ORDER BY score DESC, created DESC")
        q_terms = [t for t in re.findall(r"[a-z0-9+#]+", (query or "").lower()) if len(t) > 1]
        out = []
        for r in rows:
            if not include_expired and r["expired"]:
                continue
            if category and r["category"] != category and category not in (r["location"] or "").lower():
                continue
            blob = f"{r['title']} {r['company']} {r['location']} {r['description']} {r['category']}".lower()
            if q_terms and not any(t in blob for t in q_terms):
                continue
            item = dict(r)
            for k in ("matched_skills", "missing_skills"):
                try:
                    item[k] = json.loads(r.get(k) or "[]")
                except ValueError:
                    item[k] = []
            try:
                item["company_info"] = json.loads(r.get("company_info") or "{}")
            except ValueError:
                item["company_info"] = {}
            out.append(item)
            if len(out) >= limit:
                break
        return out

    # ---- company research ----
    def research_company(self, job_uid: str) -> dict:
        job = self.db.one("SELECT * FROM career_jobs WHERE uid=?", job_uid)
        if not job:
            raise NotFound("Job not found.")
        domain = job.get("company_domain") or f"{re.sub(r'[^a-z0-9]+', '', job['company'].lower())}.com"
        techs = [k for k, pats in _PATTERNS.items() if any(p.search(job.get("description") or "") for p in pats)]
        vacancies = self.db.all("SELECT uid, title, location, url FROM career_jobs WHERE lower(company)=lower(?) AND expired=0", job["company"])
        info = {
            "company": job["company"],
            "website": f"https://{domain}" if domain else "",
            "careers_url": job.get("url") or (f"https://{domain}/careers" if domain else ""),
            "industry": "Technology / Software" if techs else "General",
            "location": job.get("location") or "Not specified",
            "technologies": techs[:12],
            "current_vacancies": len(vacancies),
            "hiring_info": f"{len(vacancies)} active role(s) tracked; source: {job['source']}.",
            "summary": clean_text(job.get("description"))[:320],
        }
        self.db.run("UPDATE career_jobs SET company_info=? WHERE uid=?", json.dumps(info), job_uid)
        return info

    # ---- recruiter discovery ----
    def add_contact(self, job_uid: str, *, name: str, designation: str, company: str,
                    profile_url: str = "", email_addr: str = "", email_status: str = "guessed_unverified",
                    kind: str = "recruiter", confidence: float = 0.5) -> dict:
        if email_status not in ("posted", "verified", "likely_unverified", "guessed_unverified"):
            email_status = "guessed_unverified"
        cid = new_id()
        row = {
            "id": cid, "job_uid": job_uid, "name": name.strip()[:120],
            "designation": designation.strip()[:140], "company": company.strip()[:140],
            "profile_url": profile_url.strip()[:300], "email": email_addr.strip()[:160],
            "email_status": email_status, "kind": kind, "confidence": confidence, "created": time.time(),
        }
        self.db.insert("career_contacts", **row)
        return row

    def discover_recruiters(self, job_uid: str, *, public_hits: list[dict] | None = None) -> list[dict]:
        """Discover publicly visible HR/recruiter/manager profiles; never fabricates contacts."""
        job = self.db.one("SELECT * FROM career_jobs WHERE uid=?", job_uid)
        if not job:
            raise NotFound("Job not found.")
        existing = self.db.all("SELECT * FROM career_contacts WHERE job_uid=?", job_uid)
        if existing and not public_hits:
            return existing
        found = []
        # Extract any explicitly posted email from the job description
        for m in re.findall(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", job.get("description") or ""):
            if not any(x["email"].lower() == m.lower() for x in existing):
                found.append(self.add_contact(job_uid, name="Hiring Team", designation="Posted Contact",
                                              company=job["company"], email_addr=m, email_status="posted", kind="posted", confidence=0.95))
        for hit in (public_hits or []):
            name = (hit.get("name") or "").strip()
            if not name:
                continue
            domain = job.get("company_domain") or ""
            email_addr = (hit.get("email") or "").strip()
            status = hit.get("email_status") or ("verified" if email_addr else "guessed_unverified")
            if not email_addr and domain and " " in name:
                parts = re.sub(r"[^a-z ]", "", name.lower()).split()
                if len(parts) >= 2:
                    email_addr = f"{parts[0]}.{parts[-1]}@{domain}"
                    status = "guessed_unverified"
            found.append(self.add_contact(
                job_uid, name=name, designation=hit.get("designation") or "Talent Acquisition",
                company=job["company"], profile_url=hit.get("profile_url") or "",
                email_addr=email_addr, email_status=status, kind=hit.get("kind") or "recruiter",
                confidence=float(hit.get("confidence") or (0.85 if status in ("posted", "verified") else 0.45)),
            ))
        return self.db.all("SELECT * FROM career_contacts WHERE job_uid=?", job_uid)

    # ---- cold email generation (3 variants) ----
    def generate_drafts(self, job_uid: str, contact_id: str = "") -> list[dict]:
        job = self.db.one("SELECT * FROM career_jobs WHERE uid=?", job_uid)
        if not job:
            raise NotFound("Job not found.")
        profile = self.get_profile()
        contact = self.db.one("SELECT * FROM career_contacts WHERE id=?", contact_id) if contact_id else self.db.one("SELECT * FROM career_contacts WHERE job_uid=? ORDER BY confidence DESC LIMIT 1", job_uid)
        first = (contact["name"].split()[0] if contact and contact.get("name") else "Hiring Team")
        matched = json.loads(job.get("matched_skills") or "[]")
        skills_str = ", ".join(matched[:4]) or ", ".join((profile.get("skills") or [])[:3]) or "software development"
        proj = (profile.get("projects") or ["relevant production projects"])[0]
        sender = profile.get("name") or "Candidate"

        variants = {
            "professional": (
                f"{job['title']} at {job['company']} — {sender}",
                f"Hi {first},\n\nI saw the {job['title']} opening at {job['company']} and wanted to reach out directly. "
                f"My background in {skills_str} aligns closely with the role.\n\n"
                f"Recently, I worked on: {proj}.\n\n"
                f"I'd appreciate the chance to connect briefly or share my resume with the hiring team.\n\nBest regards,\n{sender}",
            ),
            "short_direct": (
                f"Quick note: {job['title']} ({job['company']})",
                f"Hi {first},\n\nI'm applying for {job['title']} at {job['company']}. "
                f"I bring hands-on experience with {skills_str} and would welcome a 10-minute chat if the team is still reviewing candidates.\n\nThanks,\n{sender}",
            ),
            "technical_project": (
                f"{job['title']} at {job['company']} — {skills_str}",
                f"Hi {first},\n\nYour {job['title']} role at {job['company']} stood out because of its focus on {skills_str}. "
                f"A relevant build from my resume: {proj}.\n\n"
                f"Happy to share architecture details and my resume if helpful.\n\nBest,\n{sender}",
            ),
        }
        now = time.time()
        out = []
        for variant, (subj, body) in variants.items():
            did = new_id()
            row = {
                "id": did, "job_uid": job_uid, "contact_id": contact["id"] if contact else "",
                "variant": variant, "subject": subj, "body": body, "status": "draft",
                "approved": 0, "sent_at": 0.0, "reply_status": "none", "follow_up_count": 0,
                "next_follow_up": 0.0, "message_id": "", "created": now, "updated": now,
            }
            self.db.insert("career_drafts", **row)
            out.append(row)
        return out

    def update_draft(self, draft_id: str, *, subject: str | None = None, body: str | None = None) -> dict:
        d = self.db.one("SELECT * FROM career_drafts WHERE id=?", draft_id)
        if not d:
            raise NotFound("Draft not found.")
        self.db.run("UPDATE career_drafts SET subject=?, body=?, updated=? WHERE id=?",
                    (subject if subject is not None else d["subject"])[:240],
                    (body if body is not None else d["body"])[:8000], time.time(), draft_id)
        return self.db.one("SELECT * FROM career_drafts WHERE id=?", draft_id)

    # ---- Gmail & duplicate-safe sending ----
    @staticmethod
    def gmail_status() -> dict:
        addr = keystore.load_named("gmail_address")
        pwd = keystore.load_named("gmail_app_password")
        return {"configured": bool(addr and pwd), "address": addr}

    @staticmethod
    def save_gmail(address: str, app_password: str) -> None:
        if not address or "@" not in address or not app_password.strip():
            raise JarvisError("Provide a valid Gmail address and 16-character App Password.")
        keystore.save_named("gmail_address", address.strip())
        keystore.save_named("gmail_app_password", app_password.strip())

    def check_duplicate_outreach(self, draft: dict) -> None:
        contact = self.db.one("SELECT * FROM career_contacts WHERE id=?", draft.get("contact_id") or "") if draft.get("contact_id") else None
        if self.db.one("SELECT id FROM career_drafts WHERE job_uid=? AND status='sent' AND id<>?", draft["job_uid"], draft["id"]):
            raise Denied("Duplicate outreach blocked: an email was already sent for this job.", "POLICY_DUPLICATE_OUTREACH")
        if contact and contact.get("email"):
            blocked = self.db.one(
                "SELECT d.id FROM career_drafts d JOIN career_contacts c ON c.id=d.contact_id "
                "WHERE lower(c.email)=lower(?) AND (d.status='sent' OR d.reply_status IN ('replied','bounced')) AND d.id<>?",
                contact["email"], draft["id"],
            )
            if blocked:
                raise Denied("Duplicate outreach blocked: this contact was already emailed, replied, or bounced.", "POLICY_DUPLICATE_OUTREACH")

    def mark_reply_or_bounce(self, draft_id: str, status: str) -> dict:
        if status not in ("replied", "bounced", "none"):
            raise JarvisError("Invalid reply status.")
        self.db.run("UPDATE career_drafts SET reply_status=?, next_follow_up=0, updated=? WHERE id=?", status, time.time(), draft_id)
        return self.db.one("SELECT * FROM career_drafts WHERE id=?", draft_id)

    def send_draft(self, draft_id: str, *, approved_with_pin: bool, dry_run: bool = True, outbox_dir: Path | None = None) -> dict:
        if not approved_with_pin:
            raise Denied("Explicit PIN approval is required before sending any email.", "AUTH_PIN_REQUIRED")
        draft = self.db.one("SELECT * FROM career_drafts WHERE id=?", draft_id)
        if not draft:
            raise NotFound("Draft not found.")
        self.check_duplicate_outreach(draft)
        contact = self.db.one("SELECT * FROM career_contacts WHERE id=?", draft.get("contact_id") or "") if draft.get("contact_id") else None
        to_addr = (contact or {}).get("email") or ""
        if not to_addr:
            raise JarvisError("No recipient email address on this contact.")

        msg = EmailMessage()
        from_addr = keystore.load_named("gmail_address") or "user@localhost"
        msg["From"] = from_addr
        msg["To"] = to_addr
        msg["Subject"] = draft["subject"]
        msg["Date"] = email.utils.formatdate(localtime=True)
        msg_id = email.utils.make_msgid()
        msg["Message-ID"] = msg_id
        msg.set_content(draft["body"])

        if dry_run:
            box = outbox_dir or Path("outbox")
            box.mkdir(parents=True, exist_ok=True)
            (box / f"{draft_id}.eml").write_bytes(msg.as_bytes())
        else:
            pwd = keystore.load_named("gmail_app_password")
            if not from_addr or not pwd:
                raise JarvisError("Gmail is not configured. Save your Gmail address and App Password first.")
            with smtplib.SMTP_SSL("smtp.gmail.com", 465, context=ssl.create_default_context(), timeout=20) as smtp:
                smtp.login(from_addr, pwd)
                smtp.send_message(msg)

        now = time.time()
        next_fu = now + 4 * 86400
        self.db.run(
            "UPDATE career_drafts SET status='sent', approved=1, sent_at=?, next_follow_up=?, message_id=?, updated=? WHERE id=?",
            now, next_fu, msg_id, now, draft_id,
        )
        self.db.run("UPDATE career_jobs SET status='applied' WHERE uid=?", draft["job_uid"])
        self.db.audit("career_email_sent", f"draft={draft_id} dry_run={dry_run}")
        return self.db.one("SELECT * FROM career_drafts WHERE id=?", draft_id)

    def overview(self) -> dict:
        return {
            "profile": self.get_profile(),
            "jobs": self.list_jobs(limit=50),
            "contacts": self.db.all("SELECT * FROM career_contacts ORDER BY created DESC LIMIT 100"),
            "drafts": self.db.all("SELECT * FROM career_drafts ORDER BY updated DESC LIMIT 100"),
            "searches": self.db.all("SELECT * FROM career_searches ORDER BY updated DESC LIMIT 20"),
            "gmail": self.gmail_status(),
        }
