"""Typed local API. Listens on 127.0.0.1 only and needs a per-launch token."""
from __future__ import annotations

import asyncio
import hmac
import json
import logging
import os
import re
import secrets
import threading
import time
import webbrowser
from collections import deque
from contextlib import asynccontextmanager
from logging.handlers import RotatingFileHandler
from typing import Any, Literal
from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import __version__
from .brain.gemini import Gemini
from .brain.orchestrator import Orchestrator
from .capabilities import screen, system
from .capabilities.applications import Applications
from .capabilities.career import CareerService
from .capabilities.files import Files
from .capabilities.openjarvis import OpenJarvis
from .capabilities.projects import Projects
from .capabilities.research import STYLES, Research
from .capabilities.voice import Voice
from .db import Database
from .errors import Denied, JarvisError, NotFound, PinNeeded
from .events import EventBus
from .memory import EpisodicMemory, Memory, ShortTermMemory
from .paths import UI_DIR, data_dir
from .security import keystore
from .security.approvals import ApprovalStore
from .security.gateway import Gateway
from .security.containment import Roots
from .security.pin import PinManager
from .security.policy import PRIVILEGED_SETTINGS
from .security.redact import RedactingFilter
from .settings import EMBEDDING_MODELS, MODELS, SettingsStore
from .tasks import FINAL, load_task, recover_interrupted
from .workers import Workers

log = logging.getLogger("jarvis")


def setup_logging() -> None:
    if log.handlers:
        return
    h = RotatingFileHandler(data_dir() / "logs" / "jarvis.log", maxBytes=1_000_000, backupCount=2, encoding="utf-8")
    h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    h.addFilter(RedactingFilter())
    log.addHandler(h)
    log.setLevel(logging.INFO)
    log.propagate = False


class Jarvis:
    """Everything the app is made of, wired together once."""

    def __init__(self, db: Database | None = None, provider=None, research: Research | None = None, open_mic=None):
        self.db = db or Database(data_dir() / "jarvis.db")
        self.bus = EventBus()
        self.work = Workers()
        self.settings = SettingsStore(self.db)
        self.pins = PinManager(self.db)
        self.approvals = ApprovalStore(self.pins, self.db)
        self.roots = Roots(self.db)
        self.files = Files(self.roots)
        self.apps = Applications(self.db)
        self.projects = Projects(self.db, self.roots)
        self.memory = Memory(self.db)
        self.short_memory = ShortTermMemory(self.db)
        self.episodes = EpisodicMemory(self.db)
        self.career = CareerService(self.db, self.roots)
        self.gateway = Gateway(provider or Gemini(self.settings, self.db), self.db)
        self.research = research or Research()
        self.openjarvis = OpenJarvis(self.settings, self.bus, self.db)
        self.voice = Voice(self.settings, self.bus, self._heard, open_mic)
        self.brain = Orchestrator(self)
        self.voice._on_stop = lambda: self.bus.loop.call_soon_threadsafe(self.brain.cancel_all) if self.bus.loop else None
        self.voice._on_wake = self.show_window
        self.token = secrets.token_urlsafe(32)
        self.port = 0
        self.window: Any = None  # set by the desktop shell
        self.quit = threading.Event()
        self.last_conversation = ""
        recover_interrupted(self.db)
        threading.Thread(target=self.projects.tidy_old, daemon=True, name="tidy").start()

    def show_window(self) -> None:
        """Bring the desktop window forward when 'Hey JARVIS' is heard."""
        if self.window is not None:
            try:
                self.window.show()
                self.window.restore()
            except Exception:
                pass

    def set_muted(self, on: bool) -> None:
        self.settings.update({"muted": on})
        if on:
            self.voice.speaker.stop()
        self.bus.publish("settings")

    def _heard(self, text: str, source: str) -> None:
        """Called on the microphone thread with a finished transcript."""
        review = self.settings.get().review_transcript and source == "push"
        self.bus.publish("transcript", text=text, review=review)
        if not review and self.bus.loop:
            self.bus.loop.call_soon_threadsafe(self._submit_heard, text)

    def _submit_heard(self, text: str) -> None:
        """One spoken task at a time. While one is running, only an answer, 'stop' or 'mute' gets through."""
        from .brain.intents import I, by_rules

        try:
            spoken = [t for t, _ in self.brain.live.values() if t.on_state and t.state not in FINAL]
            asked = self.last_conversation in self.brain.questions
            rule = by_rules(text)
            control = bool(rule and rule.steps[0].intent in (I.CANCEL_TASK, I.MUTE_AUDIO))
            if spoken and not asked and not control:
                self.bus.publish("notice", text="I'm still working on your last request. Say “stop” to cancel it.")
                return
            got = self.brain.submit(text, self.last_conversation or None, source="voice")
            self.last_conversation = got["conversation_id"]
        except JarvisError as e:
            self.bus.publish("notice", text=e.message)

    def pick(self, kind: str) -> str:
        """Native picker. Returns '' if cancelled."""
        if self.window is None:
            raise JarvisError("The folder picker needs the desktop window. Paste the full path instead.")
        import webview

        if kind == "folder":
            got = self.window.create_file_dialog(getattr(webview, "FileDialog", None).FOLDER if hasattr(webview, "FileDialog") else webview.FOLDER_DIALOG)
        else:
            got = self.window.create_file_dialog(webview.FileDialog.OPEN if hasattr(webview, "FileDialog") else webview.OPEN_DIALOG, file_types=("Programs (*.exe)",))
        return (got[0] if isinstance(got, (list, tuple)) else got) if got else ""


# ---- request bodies ----
class Pinned(BaseModel):
    """Anything that can grant a new power carries the PIN with the exact change it is for."""

    pin: str | None = Field(None, max_length=64)


class Ask(BaseModel):
    text: str = Field(max_length=8000)
    conversation_id: str | None = None
    intent: str | None = None
    params: dict[str, str] = {}
    source: Literal["typed", "voice", "choice", "button"] = "typed"


class Answer(BaseModel):
    fingerprint: str
    granted: bool
    pin: str | None = Field(None, max_length=64)


class SettingsIn(Pinned):
    changes: dict[str, Any]


class KeyIn(Pinned):
    key: str = Field("", max_length=500)


class NewPin(BaseModel):
    new: str = Field(max_length=64)


class PathIn(Pinned):
    path: str = Field(max_length=2000)


class AppIn(Pinned):
    name: str
    path: str = ""
    aliases: list[str] = []
    args: list[str] = []


class AppsIn(Pinned):
    apps: list[AppIn] = Field(max_length=60)


class ProjectIn(Pinned):
    name: str
    path: str
    kind: str = ""
    profile: dict | None = None


class MemoryIn(BaseModel):
    text: str
    kind: str = "fact"


class PinIn(BaseModel):
    current: str = Field(max_length=64)
    new: str = Field(max_length=64)


class Flag(Pinned):
    on: bool


class Name(BaseModel):
    name: str


LICENCES = [
    ("OpenJarvis", "Apache-2.0", "https://github.com/open-jarvis/OpenJarvis", "The original project. Runs as its own separate program."),
    ("Google Gemini API", "Google's terms of service", "https://ai.google.dev/gemini-api/terms", "The AI model. It runs on Google's servers, not in JARVIS."),
    ("FastAPI, Uvicorn, HTTPX, Pydantic", "MIT and BSD-3-Clause", "https://github.com/fastapi/fastapi", "Local API and connections"),
    ("argon2-cffi", "MIT", "https://github.com/hynek/argon2-cffi", "PIN hashing"),
    ("psutil", "BSD-3-Clause", "https://github.com/giampaolo/psutil", "System readings"),
    ("nvidia-ml-py", "BSD-3-Clause", "https://pypi.org/project/nvidia-ml-py/", "Graphics card readings"),
    ("pdfplumber, python-docx, python-pptx, openpyxl", "MIT", "https://github.com/jsvine/pdfplumber", "Document reading"),
    ("ddgs", "MIT", "https://github.com/deedy5/ddgs", "Web search"),
    ("trafilatura", "Apache-2.0", "https://github.com/adbar/trafilatura", "Web page reading"),
    ("pywebview", "BSD-3-Clause", "https://github.com/r0x0r/pywebview", "Desktop window"),
    ("uiautomation", "Apache-2.0", "https://github.com/yinkaisheng/Python-UIAutomation-for-Windows", "Reading and operating windows"),
    ("Pillow", "MIT-CMU", "https://github.com/python-pillow/Pillow", "Window pictures"),
    ("PyWinRT", "MIT", "https://github.com/pywinrt/pywinrt", "Windows text recognition"),
    ("sherpa-onnx", "Apache-2.0", "https://github.com/k2-fsa/sherpa-onnx", "Speech recognition engine"),
    ("Whisper base.en", "MIT", "https://github.com/openai/whisper", "Speech recognition model, converted by the sherpa-onnx project"),
    ("openWakeWord", "Apache-2.0 code, CC BY-NC-SA 4.0 models", "https://github.com/dscripka/openWakeWord", "Wake word. Its models are for non-commercial use only."),
    ("sounddevice", "MIT", "https://github.com/spatialaudio/python-sounddevice", "Microphone"),
]


def create_app(j: Jarvis) -> FastAPI:
    @asynccontextmanager
    async def life(_app):
        j.bus.loop = asyncio.get_running_loop()
        j.voice.refresh()
        yield
        j.brain.cancel_all()
        await asyncio.to_thread(j.voice.close)
        j.work.close()

    app = FastAPI(title="JARVIS local API", version=__version__, lifespan=life, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.jarvis = j
    attempts: deque = deque(maxlen=400)

    async def need_pin(pin: str | None, action: str, shown: list[tuple[str, str]]) -> None:
        """Backend check for privileged changes. The PIN covers only the request that carried it."""
        if not pin:
            if j.pins.status()["needs_setup"]:
                raise Denied("Choose a PIN first, on the PIN screen.", "AUTH_PIN_NOT_SET", needs_setup=True)
            raise PinNeeded(action, shown)
        await j.work.quick(j.pins.verify, pin)
        j.db.audit("privileged_change", action)

    @app.middleware("http")
    async def gate(req: Request, call_next):
        host = req.headers.get("host", "")
        if host not in (f"127.0.0.1:{j.port}", f"localhost:{j.port}"):  # stops DNS rebinding
            return JSONResponse({"error": "denied", "message": "Unknown host."}, 403)
        origin = req.headers.get("origin")
        if origin and origin not in (f"http://127.0.0.1:{j.port}", f"http://localhost:{j.port}"):
            return JSONResponse({"error": "denied", "message": "Unknown origin."}, 403)
        if req.url.path.startswith("/api/"):
            if not hmac.compare_digest(req.headers.get("x-jarvis-token", "").encode(), j.token.encode()):
                return JSONResponse({"error": "denied", "message": "This window has lost its connection to JARVIS. Restart JARVIS."}, 401)
            if req.method == "POST":
                now = time.monotonic()
                attempts.append(now)
                if len(attempts) == attempts.maxlen and now - attempts[0] < 60:
                    return JSONResponse({"error": "denied", "message": "Too many requests. Wait a moment."}, 429)
        res = await call_next(req)
        res.headers.update({"X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer", "Cache-Control": "no-store",
                            "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; font-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"})
        return res

    @app.exception_handler(JarvisError)
    async def known(_r, e: JarvisError):
        return JSONResponse({"error": e.code, "message": e.message, "details": e.details}, e.status)

    @app.exception_handler(RequestValidationError)
    async def invalid(_r, _e):
        # The default reply repeats what was sent, which could include a PIN.
        return JSONResponse({"error": "invalid", "message": "That request wasn't valid."}, 422)

    @app.exception_handler(Exception)
    async def crash(_r, e: Exception):
        log.error("unhandled error", exc_info=e)
        return JSONResponse({"error": "internal", "message": "Something went wrong inside JARVIS. The details are in Diagnostics."}, 500)

    @app.get("/")
    async def index():
        return FileResponse(UI_DIR / "index.html")

    @app.get("/ping")
    async def ping(req: Request, show: int = 0):
        if show and j.window and req.headers.get("x-jarvis-show"):  # a web page can't add this header
            await j.work.run(lambda: (j.window.restore(), j.window.show()))
        return {"app": "jarvis"}

    app.mount("/static", StaticFiles(directory=UI_DIR), name="static")

    # ---- live state ----
    @app.get("/api/state")
    async def state():
        return {"version": __version__, "settings": j.settings.get().model_dump(), "pin": j.pins.status(), "voice": j.voice.brief(), "folders": len(await j.work.quick(j.roots.list)),
                "apps": j.db.one("SELECT COUNT(*) AS n FROM apps")["n"], "desktop": j.window is not None, "windows": screen.available(), "models": MODELS, "styles": STYLES,
                "running": list(j.brain.live), "setup_done": bool(j.db.get("setup_done"))}

    @app.post("/api/setup-done")
    async def setup_done():
        j.db.set("setup_done", True)
        return {"ok": True}

    @app.get("/api/events")
    async def events(req: Request):
        q = j.bus.subscribe()

        async def gen():
            try:
                yield ": connected\n\n"
                while not j.quit.is_set():
                    try:
                        yield f"data: {await asyncio.wait_for(q.get(), 10)}\n\n"
                    except asyncio.TimeoutError:
                        if await req.is_disconnected():
                            break
                        yield ": still here\n\n"
            finally:
                j.bus.unsubscribe(q)

        return StreamingResponse(gen(), media_type="text/event-stream")

    # ---- tasks ----
    @app.post("/api/ask")
    async def ask(b: Ask):
        got = j.brain.submit(b.text, b.conversation_id, b.intent, b.params, b.source)
        j.last_conversation = got["conversation_id"]
        return got

    @app.post("/api/stop")
    async def stop():
        return {"stopped": j.brain.cancel_all()}

    @app.get("/api/tasks")
    async def tasks(limit: int = 60, state: str = ""):
        rows = j.db.all("SELECT id,conversation_id,request,intent,mode,state,error,created,updated FROM tasks WHERE (?='' OR state=?) ORDER BY created DESC LIMIT ?", state, state, min(max(limit, 1), 300))
        return {"tasks": rows}

    @app.get("/api/tasks/{tid}")
    async def task(tid: str):
        a = j.approvals.pending_for(tid)
        return {**load_task(j.db, tid), "pending_approval": a.public() if a else None}

    @app.post("/api/tasks/{tid}/cancel")
    async def cancel(tid: str):
        return {"stopped": j.brain.cancel(tid)}

    @app.post("/api/approvals/{aid}")
    async def approval(aid: str, b: Answer):
        # Argon2 is slow on purpose, so it runs off the event loop. Then the waiting task is woken on it.
        if b.granted:
            a = await j.work.quick(j.approvals.grant, aid, b.fingerprint, b.pin)
        else:
            a = j.approvals.refuse(aid)
        j.brain.answered(a.id, b.granted)
        return {"state": a.state}

    # ---- conversations ----
    @app.get("/api/conversations")
    async def conversations():
        return {"conversations": j.db.all("SELECT c.id,c.title,c.updated,COUNT(m.id) AS messages FROM conversations c JOIN messages m ON m.conversation_id=c.id GROUP BY c.id ORDER BY c.updated DESC LIMIT 200")}

    @app.get("/api/conversations/{cid}")
    async def conversation(cid: str):
        rows = j.db.all("SELECT * FROM messages WHERE conversation_id=? ORDER BY created", cid)
        for r in rows:
            r["extra"] = json.loads(r["extra"])
        return {"id": cid, "messages": rows}

    @app.post("/api/conversations/{cid}/forget")
    async def forget_conversation(cid: str):
        for t in j.db.all("SELECT id FROM tasks WHERE conversation_id=?", cid):
            j.brain.cancel(t["id"])
            j.db.run("DELETE FROM task_events WHERE task_id=?", t["id"])
        j.db.run("DELETE FROM tasks WHERE conversation_id=?", cid)
        j.db.run("DELETE FROM messages WHERE conversation_id=?", cid)
        j.db.run("DELETE FROM conversations WHERE id=?", cid)
        return {"ok": True}

    # ---- settings, PIN, model ----
    @app.get("/api/settings")
    async def get_settings():
        return j.settings.get().model_dump()

    @app.post("/api/settings")
    async def set_settings(b: SettingsIn):
        old = j.settings.get().model_dump()
        words = b.changes.get("sensitive_terms", [])
        if not isinstance(words, list) or not all(isinstance(t, str) for t in words):
            raise JarvisError("Private words must be plain text.", "SETTING_INVALID")
        risky = {k: v for k, v in b.changes.items() if k in PRIVILEGED_SETTINGS and v != old.get(k) and (not isinstance(v, (str, list)) or PRIVILEGED_SETTINGS[k](old[k], v))}
        if risky:
            await need_pin(b.pin, "Change " + ", ".join(k.replace("_", " ") for k in risky), [(k.replace("_", " ").capitalize(), ", ".join(v) if isinstance(v, list) else str(v) or "nothing") for k, v in risky.items()])
        new = j.settings.update(b.changes)
        if "openjarvis_path" in risky:
            await j.work.run(j.openjarvis.trust)
        for k in risky:
            j.db.audit("setting_changed", k)
        j.voice.refresh()
        if new.muted:
            j.voice.speaker.stop()
        j.bus.publish("settings")
        return new.model_dump()

    @app.get("/api/model")
    async def model(live: int = 0):
        h = await j.gateway.health(bool(live))
        offered = dict(MODELS)
        offered_emb = dict(EMBEDDING_MODELS)
        for lm in h.get("local_models") or []:
            key = f"ollama:{lm}"
            if "embed" in lm.lower():
                offered_emb.setdefault(key, f"Ollama: {lm} (local)")
            else:
                offered.setdefault(key, f"Ollama: {lm} (local)")
        return {**h, "last": j.gateway.last, "offered": offered, "offered_embeddings": offered_emb}

    @app.post("/api/model/check")
    async def model_check():
        return await j.gateway.check()

    @app.post("/api/model/key")
    async def model_key(b: KeyIn):
        """Save or forget the Gemini key. It is never sent back."""
        await need_pin(b.pin, "Save a Gemini key" if b.key else "Forget the Gemini key", [("Used for", "Sending your questions to Google Gemini"), ("Kept in", "Windows Credential Manager" if screen.available() else "A protected file on this computer")])
        await j.work.quick(keystore.save, b.key) if b.key else await j.work.quick(keystore.clear)
        j.db.set("provider_status", {})
        j.db.audit("provider_key_changed")
        return await j.gateway.health()

    @app.get("/api/pin")
    async def pin():
        return j.pins.status()

    @app.post("/api/pin/setup")
    async def pin_setup(b: NewPin):
        await j.work.quick(j.pins.setup, b.new)
        return j.pins.status()

    @app.post("/api/pin")
    async def pin_change(b: PinIn):
        await j.work.quick(j.pins.change, b.current, b.new)
        return j.pins.status()

    # ---- applications ----
    @app.get("/api/apps")
    async def apps():
        return {"apps": await j.work.run(j.apps.list)}

    @app.get("/api/apps/discover")
    async def discover_apps():
        return {"found": await j.work.run(j.apps.discover)}

    @app.post("/api/apps")
    async def add_app(b: AppIn):
        await need_pin(b.pin, f"Add {b.name.strip()[:80]}", [("Program", b.path), ("Arguments", " ".join(b.args) or "none")])
        return await j.work.run(j.apps.register, b.name, b.path, b.aliases, b.args)

    @app.post("/api/apps/batch")
    async def add_apps(b: AppsIn):
        await need_pin(b.pin, f"Add {len(b.apps)} application{'s' if len(b.apps) != 1 else ''}", [(a.name[:80], " ".join([a.path, *a.args])) for a in b.apps])
        failed = []
        for a in b.apps:
            try:
                await j.work.run(j.apps.register, a.name, a.path, a.aliases, a.args)
            except JarvisError as e:
                failed.append({"name": a.name, "message": e.message})
        return {"added": len(b.apps) - len(failed), "failed": failed}

    @app.post("/api/apps/{aid}/edit")
    async def edit_app(aid: str, b: AppIn):
        j.apps.edit(aid, b.name, b.aliases)
        return {"ok": True}

    @app.post("/api/apps/{aid}/unregister")
    async def unregister_app(aid: str):
        j.apps.unregister(aid)
        return {"ok": True}

    @app.post("/api/apps/{aid}/verify")
    async def verify_app(aid: str, b: Pinned):
        a = await j.work.run(j.apps.get, aid)
        await need_pin(b.pin, f"Trust this version of {a['name']}", [("Program", a["path"])])
        await j.work.run(j.apps.reverify, aid)
        return {"ok": True}

    # ---- folders ----
    @app.post("/api/pick/{kind}")
    async def pick(kind: Literal["folder", "program"]):
        return {"path": await j.work.run(j.pick, kind, timeout=600)}

    @app.get("/api/folders")
    async def folders():
        return {"folders": await j.work.quick(j.roots.list)}

    @app.post("/api/folders")
    async def add_folder(b: PathIn):
        await need_pin(b.pin, "Approve a folder", [("Folder", b.path), ("What it allows", "Search, read and open documents inside it")])
        return await j.work.run(j.roots.add, b.path)

    @app.post("/api/folders/{rid}/revoke")
    async def revoke_folder(rid: str):
        j.roots.revoke(rid)
        return {"ok": True}

    @app.post("/api/folders/{rid}/content")
    async def folder_content(rid: str, b: Flag):
        if b.on:
            await need_pin(b.pin, "Search inside files", [("Folder", next((r["path"] for r in j.roots.list() if r["id"] == rid), "unknown"))])
        j.roots.set_content(rid, b.on)
        return {"ok": True}

    @app.get("/api/documents/recent")
    async def recent_docs():
        from .capabilities.documents import CODE, SUPPORTED

        if not j.roots.paths():
            return {"files": []}
        rows = await j.work.run(j.files.recent, 200)
        return {"files": [f for f in rows if "." + f["type"] in SUPPORTED - CODE][:40]}

    # ---- projects ----
    @app.get("/api/projects")
    async def projects():
        return {"projects": await j.work.run(j.projects.list), "runs": await j.work.run(j.projects.processes)}

    @app.get("/api/projects/discover")
    async def discover_projects():
        return {"found": await j.work.run(j.projects.discover)}

    @app.post("/api/projects/suggest")
    async def suggest_profile(b: PathIn):
        return {"profile": await j.work.run(j.projects.suggest, b.path)}

    @app.post("/api/projects")
    async def add_project(b: ProjectIn):
        if b.profile and b.profile.get("exe"):
            await need_pin(b.pin, f"Save how {b.name[:80]} runs", [("Program", str(b.profile["exe"])), ("Arguments", " ".join(map(str, b.profile.get("args", []))) or "none"), ("Folder", b.path)])
        return await j.work.run(j.projects.register, b.name, b.path, b.kind, b.profile)

    @app.post("/api/projects/{pid}/unregister")
    async def unregister_project(pid: str):
        await j.work.run(j.projects.unregister, pid)
        return {"ok": True}

    @app.get("/api/runs/{rid}/log")
    async def run_log(rid: str):
        return {"log": await j.work.run(j.projects.log_tail, rid)}

    # ---- memory and research history ----
    @app.get("/api/memory")
    async def memory():
        return {"items": j.memory.list()}

    @app.post("/api/memory")
    async def add_memory(b: MemoryIn):
        return j.memory.add(b.text, b.kind, "added by you")

    @app.post("/api/memory/clear")
    async def clear_memory():
        return {"cleared": j.memory.clear()}

    @app.post("/api/memory/{mid}/edit")
    async def edit_memory(mid: str, b: MemoryIn):
        j.memory.edit(mid, b.text, b.kind)
        return {"ok": True}

    @app.post("/api/memory/{mid}/forget")
    async def forget_memory(mid: str):
        j.memory.forget(mid)
        return {"ok": True}

    @app.get("/api/research")
    async def research_history():
        rows = j.db.all("SELECT * FROM research ORDER BY created DESC LIMIT 100")
        for r in rows:
            r["sources"], r["notes"] = json.loads(r["sources"]), json.loads(r["notes"])
        return {"items": rows}

    @app.post("/api/research/clear")
    async def clear_research():
        return {"cleared": j.db.run("DELETE FROM research")}

    # ---- voice ----
    @app.get("/api/voice")
    async def voice():
        return await j.work.run(j.voice.status)

    @app.post("/api/voice/listen")
    async def listen():
        await j.work.run(j.voice.listen)
        return j.voice.brief()

    @app.post("/api/voice/finish")
    async def finish():
        j.voice.finish()
        return {"ok": True}

    @app.post("/api/voice/abort")
    async def abort():
        j.voice.abort()
        return {"ok": True}

    @app.post("/api/voice/microphone-off")
    async def mic_off():
        j.settings.update({"wake_enabled": False})
        await j.work.run(j.voice.stop_microphone)
        j.bus.publish("settings")
        return j.voice.brief()

    @app.post("/api/voice/mute")
    async def mute(b: Flag):
        j.set_muted(b.on)
        return {"ok": True}

    @app.post("/api/voice/try")
    async def try_voice():
        if not j.voice.speaker.available:
            raise NotFound("Windows voices aren't available here.")
        j.voice.speaker.say("Hey, I'm JARVIS. This is how I sound.")
        return {"ok": True}

    @app.post("/api/voice/download")
    async def download(b: Name):
        j.voice.download(b.name)
        return {"ok": True}

    # ---- OpenJarvis ----
    @app.get("/api/openjarvis")
    async def oj():
        return {**await j.work.run(j.openjarvis.status), "trusted": await j.work.run(j.openjarvis.trusted)}

    @app.post("/api/openjarvis/start")
    async def oj_start(b: Pinned):
        if not await j.work.run(j.openjarvis.trusted):
            await need_pin(b.pin, "Start this copy of OpenJarvis", [("Folder", j.settings.get().openjarvis_path), ("Why", "Its program files changed since you last approved it.")])
            await j.work.run(j.openjarvis.trust)
        return await j.work.run(j.openjarvis.start)

    @app.post("/api/openjarvis/stop")
    async def oj_stop():
        return await j.work.run(j.openjarvis.stop)

    # ---- diagnostics and the rest ----
    @app.get("/api/system")
    async def sys_():
        return await j.work.run(system.snapshot)

    @app.get("/api/career/overview")
    async def career_overview():
        return j.career.overview()

    @app.post("/api/career/resume")
    async def career_resume(b: dict):
        return await j.work.run(lambda: j.career.import_resume(path=b.get("path", ""), text=b.get("text", ""), name=b.get("name", ""), email_addr=b.get("email", "")))

    @app.post("/api/career/discover")
    async def career_discover(b: dict):
        boards = [tuple(x[:2]) for x in (b.get("boards") or []) if isinstance(x, list) and len(x) >= 2]
        return await j.work.run(lambda: j.career.discover(b.get("query", ""), category=b.get("category", ""), boards=boards, seed_jobs=b.get("seed_jobs")))

    @app.post("/api/career/company")
    async def career_company(b: dict):
        return await j.work.run(j.career.research_company, b.get("job_uid", ""))

    @app.post("/api/career/recruiters")
    async def career_recruiters(b: dict):
        return {"contacts": await j.work.run(lambda: j.career.discover_recruiters(b.get("job_uid", ""), public_hits=b.get("public_hits")))}

    @app.post("/api/career/drafts/generate")
    async def career_drafts_generate(b: dict):
        return {"drafts": await j.work.run(lambda: j.career.generate_drafts(b.get("job_uid", ""), b.get("contact_id", "")))}

    @app.post("/api/career/drafts/save")
    async def career_drafts_save(b: dict):
        return j.career.update_draft(b.get("id", ""), subject=b.get("subject"), body=b.get("body"))

    @app.post("/api/career/drafts/send")
    async def career_drafts_send(b: dict):
        await need_pin(b.get("pin"), "Send career email", [("Draft ID", b.get("id", "")), ("Mode", "Practice outbox (.eml)" if b.get("dry_run", True) else "Gmail SMTP")])
        return await j.work.run(lambda: j.career.send_draft(b.get("id", ""), approved_with_pin=True, dry_run=bool(b.get("dry_run", True))))

    @app.post("/api/career/drafts/followup")
    async def career_drafts_followup(b: dict):
        return j.career.mark_reply_or_bounce(b.get("id", ""), b.get("reply_status", "none"))

    @app.post("/api/career/gmail")
    async def career_gmail(b: dict):
        await need_pin(b.get("pin"), "Save Gmail credentials", [("Address", b.get("address", ""))])
        j.career.save_gmail(b.get("address", ""), b.get("app_password", ""))
        return j.career.gmail_status()

    @app.get("/api/diagnostics")
    async def diagnostics():
        try:
            with open(data_dir() / "logs" / "jarvis.log", encoding="utf-8", errors="replace") as f:
                tail = "".join(deque(f, 120))
        except OSError:
            tail = ""
        counts = {r["state"]: r["n"] for r in j.db.all("SELECT state, COUNT(*) AS n FROM tasks GROUP BY state")}
        return {"log": tail, "data_dir": str(data_dir()), "tasks": counts, "audit": j.db.all("SELECT seq,event,detail,created FROM audit ORDER BY seq DESC LIMIT 60"), "screen": screen.available(), "last_generation": j.gateway.last, "workers": j.work.status(), "log_intact": await j.work.run(j.db.audit_intact)}

    @app.get("/api/about")
    async def about():
        return {"version": __version__, "licences": [dict(zip(("name", "licence", "url", "use"), x)) for x in LICENCES]}

    @app.post("/api/open-link")
    async def open_link(b: PathIn):
        if not re.match(r"https?://[^\s]+$", b.path) or not urlsplit(b.path).hostname:
            raise Denied("Only web links can be opened.")
        await j.work.run(webbrowser.open, b.path)
        return {"ok": True}

    @app.post("/api/quit")
    async def quit_():
        def later() -> None:
            time.sleep(0.4)
            j.quit.set()
            if j.window:
                j.window.destroy()

        threading.Thread(target=later, daemon=True).start()
        return {"ok": True}

    return app


def pid() -> int:
    return os.getpid()
