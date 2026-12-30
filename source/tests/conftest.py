import asyncio
import importlib.util
import json
import os
import sys
import time

import httpx
import pytest

if importlib.util.find_spec("jarvis_app") is None:  # in the released package, test the installed copy
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from jarvis_app.brain.gemini import Gemini  # noqa: E402
from jarvis_app.db import Database  # noqa: E402
from jarvis_app.server import Jarvis, create_app  # noqa: E402
from jarvis_app.settings import SettingsStore  # noqa: E402

PIN = "739154"
FAKE_KEY = "AQ.synthetic-test-key-0000000000"  # made up, matches nothing at Google


class FakeGoogle(httpx.AsyncBaseTransport):
    """Speaks Gemini's REST protocol in memory and records every request it receives."""

    def __init__(self):
        self.online, self.reply, self.requests, self.delay, self.errors, self.parts, self.finish = True, "Hello from the model.", [], 0.0, [], None, "STOP"

    @staticmethod
    def text_of(body) -> str:
        return json.dumps(body, ensure_ascii=False)

    def said(self) -> str:
        return "\n".join(self.text_of(b) for _, b, _ in self.requests)

    async def handle_async_request(self, request):
        if not self.online:
            raise httpx.ConnectError("refused")
        assert request.url.host == "generativelanguage.googleapis.com" and request.url.scheme == "https"
        if request.method == "GET":
            return httpx.Response(200, json={"models": [{"name": "models/gemini-3.8-flash", "supportedGenerationMethods": ["generateContent"]}, {"name": "models/gemini-3.8-flash-tts", "supportedGenerationMethods": ["generateContent"]}]})
        body = json.loads(await request.aread())
        self.requests.append((str(request.url), body, dict(request.headers)))
        if self.errors:
            status, err = self.errors.pop(0)
            return httpx.Response(status, json={"error": err})
        text = self.reply(body) if callable(self.reply) else self.reply
        parts = self.parts or [{"text": text[i:i + 7]} for i in range(0, len(text), 7)]
        fake = self

        class Stream(httpx.AsyncByteStream):
            async def __aiter__(self):
                for n, p in enumerate(parts):
                    if fake.delay:
                        await asyncio.sleep(fake.delay)
                    cand = {"content": {"role": "model", "parts": [p]}, **({"finishReason": fake.finish} if n == len(parts) - 1 else {})}
                    yield f"data: {json.dumps({'candidates': [cand]})}\r\n\r\n".encode()

        return httpx.Response(200, headers={"content-type": "text/event-stream"}, stream=Stream())


@pytest.fixture
def model():
    return FakeGoogle()


@pytest.fixture
def j(tmp_path, monkeypatch, model):
    monkeypatch.setenv("JARVIS_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("GEMINI_API_KEY", FAKE_KEY)
    monkeypatch.setattr("jarvis_app.security.keystore._TARGET", "JARVIS/Test")  # never your real saved key
    (tmp_path / "data" / "logs").mkdir(parents=True)
    db = Database(tmp_path / "data" / "jarvis.db")

    async def no_wait(_):
        pass

    app = Jarvis(db=db, provider=Gemini(SettingsStore(db), db, transport=model, sleep=no_wait))
    app.port = 47615
    app.settings.update({"speak_replies": False})  # tests stay silent
    app.pins.setup(PIN)
    yield app
    app.voice.close()
    app.work.close()
    db.close()


@pytest.fixture
def folder(j, tmp_path):
    d = tmp_path / "My Docs"
    d.mkdir()
    j.roots.add(str(d))
    return d


@pytest.fixture
async def client(j):
    app = create_app(j)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:47615", headers={"X-Jarvis-Token": j.token}) as c:
            yield c


@pytest.fixture
def run(j):
    """Submit a request and return the finished task. `answer` handles an approval if one appears."""

    async def go(text, intent=None, params=None, answer=None, timeout=20, reply=None):
        j.bus.loop = asyncio.get_running_loop()
        got = j.brain.submit(text, getattr(go, "cid", None), intent, params)
        go.cid = got["conversation_id"]
        end = time.monotonic() + timeout
        while got["task_id"] in j.brain.live:
            if time.monotonic() > end:
                raise AssertionError("task never finished: " + j.brain.live[got["task_id"]][0].state)
            a = j.approvals.pending_for(got["task_id"])
            if a and a.id in j.brain.waits:
                assert answer is not None, "an approval appeared: " + a.title
                answer(a)
            q = j.brain.questions.get(go.cid)
            if q and not q.future.done():
                if reply is None:
                    q.future.set_result(None)  # nobody answers: the question is dropped
                else:
                    r, reply = reply, None
                    j.brain.submit(r, go.cid)
            await asyncio.sleep(0.01)
        from jarvis_app.tasks import load_task

        t = load_task(j.db, got["task_id"])
        t["text"] = t["result"].get("text", "")
        t["blocks"] = t["result"].get("blocks", [])
        t["said"] = [json.loads(m["extra"]) | {"text": m["text"]} for m in j.db.all("SELECT text,extra FROM messages WHERE task_id=? AND role='assistant' ORDER BY created", got["task_id"])]
        return t

    return go


@pytest.fixture
def allow(j):
    def yes(a, pin=PIN):
        j.approvals.grant(a.id, a.print, pin if a.needs_pin else None)
        j.brain.answered(a.id, True)

    return yes


@pytest.fixture
def refuse(j):
    def no(a):
        j.approvals.refuse(a.id)
        j.brain.answered(a.id, False)

    return no
