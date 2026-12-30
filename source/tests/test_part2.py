"""Part 2: gateway, redaction, consent, Gemini, PIN-protected settings, launch checks, workers, clarification, voice lifecycle."""
import ast
import asyncio
import copy
import json
import logging
import os
import pathlib

import sys
import threading
import time

import httpx
import pytest

from jarvis_app.capabilities import documents as docs
from jarvis_app.capabilities.applications import Launch
from jarvis_app.capabilities.voice import BLOCK, V, Voice
from jarvis_app.errors import Busy, Denied, JarvisError, TimedOut
from jarvis_app.security import containment, keystore
from jarvis_app.security.gateway import Gateway, Request, Segment
from jarvis_app.security.redact import RedactingFilter, redact, redact_parts, register_secret, set_terms
from jarvis_app.workers import Workers

ROOT = pathlib.Path(__file__).parent.parent / "jarvis_app"
WIN = sys.platform == "win32"
PIN = "739154"
FAKE = "FAKE_TEST_TOKEN_123456"
SECRETS = {  # every value here is made up
    "labelled password": ("Username: admin\nPassword: MySecret123\nServer: localhost", "MySecret123"),
    "spec token": (f"note {FAKE} end", FAKE),
    "gemini key": ("AIza" + "SyD" + "x1" * 16, "x1x1x1"),
    "new gemini key": ("AQ." + "Ab8RN6" * 6, "Ab8RN6Ab8"),
    "openai style": ("sk-proj-" + "a1B2" * 8, "a1B2a1B2"),
    "github": ("ghp_" + "a1" * 18, "a1a1a1"),
    "aws": ("AKIA" + "ABCDEFGH12345678", "ABCDEFGH1234"),
    "bearer": ("Authorization: Bearer abc.def.ghi123456", "ghi123456"),
    "database": ("postgres://admin:s3cr3tpw@db.local:5432/app", "s3cr3tpw"),
    "cookie": ("Cookie: session=deadbeef99; id=4", "deadbeef99"),
    "private key": ("-----BEGIN OPENSSH PRIVATE KEY-----\nb3BlbnNzaC1rZXk\n-----END OPENSSH PRIVATE KEY-----", "b3BlbnNz"),
    "json": ('{"api_key": "zxcv-9988-asdf"}', "zxcv-9988"),
    "env": ("export DB_PASSWORD='hunter2!'", "hunter2"),
    "session id": ("session_id=9f8e7d6c5b", "9f8e7d6c5b"),
    "said aloud": ("my password is hunter2", "hunter2"),
    "random string": ("ref aB3dE5fG7hJ9kL2mN4pQ6rS8tU1vW3xY5 ok", "aB3dE5fG7h"),
}


# ---- redaction ----
@pytest.mark.parametrize("name", SECRETS)
def test_secret_is_masked_and_structure_kept(name):
    text, secret = SECRETS[name]
    out = redact(text)
    assert secret not in out and "[REDACTED" in out
    assert redact(out) == out  # masking twice changes nothing, so consent fingerprints are stable


def test_spec_example():
    assert redact("Username: admin\nPassword: MySecret123\nServer: localhost") == "Username: admin\nPassword: [REDACTED_PASSWORD]\nServer: localhost"


@pytest.mark.parametrize("text", ["The password field is required.", "Tokens: 5 per user", "Reset your password on the next page", "The secret of success is practice", "Meet at 10:30 on 12 March 2026", "Call 98765 43210", "commit 9fceb02d0ae598e95dc970b74767f19372d61af8",
                                  "C:/Users/me/Documents/University/Semester5/DatabaseNotes2026Final.pdf", "https://example.com/a/very/long/path/to/Some/Page2026/index", "Internationalization2026andlocalization"])
def test_ordinary_text_is_left_alone(text):
    assert redact(text) == text


def test_secret_split_across_sections():
    assert "hunter22" not in "".join(redact_parts(["the api key:", "hunter22 is used here"]))
    out = redact_parts(["a -----BEGIN RSA PRIVATE KEY-----\nMIIabc", "defghi", "jkl\n-----END RSA PRIVATE KEY----- after"])
    assert len(out) == 3 and "MIIabc" not in "".join(out) and "defghi" not in "".join(out) and "after" in out[2]


def test_user_terms_and_registered_values():
    set_terms(["Project Falcon"])
    assert "falcon" not in redact("about project falcon today").lower()
    set_terms([])
    register_secret("exactvalue-77")
    assert "exactvalue-77" not in redact("x=exactvalue-77.")


def test_logs_and_exceptions_are_masked():
    rec = logging.LogRecord("x", 20, "f", 1, "failed for %s", (f"password={'abc'}123",), None)
    RedactingFilter().filter(rec)
    assert "abc123" not in rec.msg
    try:
        raise ValueError("token ghp_" + "b2" * 18)
    except ValueError:
        rec = logging.LogRecord("x", 40, "f", 1, "boom", (), sys.exc_info())
    RedactingFilter().filter(rec)
    assert "b2b2" not in rec.exc_text


# ---- one gateway ----
def test_only_the_gateway_reaches_a_model():
    """No other file imports the provider or names Google's model address, and the local adapter isn't used."""
    for f in ROOT.rglob("*.py"):
        text, name = f.read_text("utf-8"), f.relative_to(ROOT).as_posix()
        for n in ast.walk(ast.parse(text)):
            mods = [a.name for a in n.names] + [getattr(n, "module", "") or ""] if isinstance(n, (ast.Import, ast.ImportFrom)) else []
            if any("gemini" in m.lower() for m in mods):
                assert name == "server.py", name  # builds it once and hands it straight to the gateway
            assert not any("local_llm" in m for m in mods), name
        if name not in ("brain/gemini.py", "server.py"):
            assert "generativelanguage" not in text and "chat/completions" not in text or name == "brain/local_llm.py", name
    assert "Gateway(provider or Gemini(" in (ROOT / "server.py").read_text("utf-8")


def test_local_model_is_switched_off(j):
    from jarvis_app.brain import local_llm

    assert local_llm.ACTIVE is False
    with pytest.raises(RuntimeError):
        local_llm.LLM(j.settings)


class Recorder:
    def __init__(self):
        self.got = []

    info = {"host": "h", "model": "m"}

    async def stream(self, segments, **_):
        self.got.append(segments)
        yield "ok"


async def _send(gw, task, *segs):
    return await gw.complete(Request(task, "test", list(segs)))


@pytest.mark.parametrize("source", ["document", "screen", "ocr", "memory", "project", "file_names", "system"])
async def test_private_text_never_leaves_without_consent(j, source):
    rec = Recorder()
    gw = Gateway(rec, j.db)
    with pytest.raises(Denied) as e:
        await _send(gw, "t1", Segment(source, "private words"))
    assert e.value.code == "POLICY_EXTERNAL_TRANSFER_DENIED" and rec.got == []
    gw.allow("t1", ["private words"])
    with pytest.raises(Denied):
        await _send(gw, "t2", Segment(source, "private words"))      # another task
    with pytest.raises(Denied):
        await _send(gw, "t1", Segment(source, "private words, more"))  # other content
    assert await _send(gw, "t1", Segment(source, "private words")) == "ok"
    with pytest.raises(Denied):
        await _send(gw, "t1", Segment(source, "private words"))      # used up
    gw.allow("t1", ["private words"])
    gw.end("t1")
    with pytest.raises(Denied):
        await _send(gw, "t1", Segment(source, "private words"))      # the task is over
    assert len(rec.got) == 1


async def test_unlabelled_and_derived_text(j):
    gw = Gateway(Recorder(), j.db)
    with pytest.raises(JarvisError):
        await _send(gw, "t", Segment("mystery", "x"))
    with pytest.raises(Denied):
        await _send(gw, "t", Segment("derived", "notes"))  # notes from a document that was never approved


@pytest.mark.parametrize("source", ["typed", "voice", "history", "web", "instructions", "document", "screen", "memory", "derived"])
async def test_every_source_is_masked(j, source):
    rec = Recorder()
    gw = Gateway(rec, j.db)
    text = f"value {FAKE} and Password: MySecret123"
    gw.allow("t", [text, "seed"])
    await _send(gw, "t", Segment("document", "seed"))
    await _send(gw, "t", Segment(source, text))
    sent = "".join(s.text for s in rec.got[-1])
    assert FAKE not in sent and "MySecret123" not in sent and sent.count("[REDACTED") == 2


# ---- consent in the app ----
@pytest.fixture
def notes(folder):
    (folder / "test notes.txt").write_text(f"The launch is on Wodensday and the board approved the budget.\nDeploy token: {FAKE}\nThe team meets every Monday to review progress on the plan.\n")
    return folder


async def test_document_consent_shows_exactly_what_is_sent(run, model, j, notes, allow):
    seen = []
    model.reply = "Launch on Wodensday [lines 1–3]."
    r = await run("find my test notes and summarise them", "SUMMARIZE_DOCUMENT", {"file": "test notes"}, answer=lambda a: (seen.append(copy.copy(a)), allow(a)))
    a = seen[0]
    assert r["state"] == "COMPLETED" and a.needs_pin and a.action == "external_transfer"
    assert {"What", "Kind", "Why", "Goes to", "Amount", "Secrets removed", "Google's use"} <= {d["label"] for d in a.disclosure}
    sent = "\n".join(p["text"] for c in model.requests[-1][1]["contents"] for p in c["parts"])
    assert a.preview in sent and "Wodensday" in a.preview and FAKE not in a.preview  # shown = sent
    assert FAKE not in model.said() and "[REDACTED_TOKEN]" in sent
    for f in (pathlib.Path(os.environ["JARVIS_DATA_DIR"])).rglob("*"):
        assert not f.is_file() or FAKE.encode() not in f.read_bytes(), f


async def test_consent_is_asked_every_time(run, model, notes, allow):
    n = []
    for _ in range(2):
        await run("summarise test notes.txt", answer=lambda a: (n.append(a.id), allow(a)))
    assert len(set(n)) == 2


async def test_declining_keeps_it_local(run, model, notes, refuse):
    r = await run("summarise test notes.txt", answer=refuse)
    assert r["state"] == "PARTIALLY_COMPLETED" and "Nothing was sent to Google" in r["text"] and "Wodensday" in r["text"] and FAKE not in r["text"]
    assert "Wodensday" not in model.said()


async def test_wrong_pin_sends_nothing(run, model, j, notes):
    def wrong(a):
        with pytest.raises(Denied) as e:
            j.approvals.grant(a.id, a.print, "000111")
        assert e.value.code == "AUTH_PIN_INVALID" and a.state == "pending"
        j.approvals.refuse(a.id)
        j.brain.answered(a.id, False)

    await run("summarise test notes.txt", answer=wrong)
    assert "Wodensday" not in model.said()


async def test_model_change_after_approval_blocks_sending(run, model, j, notes, allow):
    r = await run("summarise test notes.txt", answer=lambda a: (j.settings.update({"model": "gemini-3.5-flash-lite"}), allow(a)))
    assert r["state"] == "BLOCKED_BY_POLICY" and "Something changed" in r["text"] and "Wodensday" not in model.said()


async def test_document_replies_never_return_as_history(run, model, notes, allow):
    model.reply = "The launch was approved by the board."
    await run("summarise test notes.txt", answer=allow)
    model.requests.clear()
    await run("tell me a joke about cats")
    assert model.requests and "approved by the board" not in model.said()


async def test_long_document_needs_one_consent_for_all_parts(run, model, folder, allow):
    (folder / "long.txt").write_text("\n".join(f"Line {i} describes item {i} in reasonable detail for the reader." for i in range(1500)))
    n = []
    r = await run("summarise long.txt", answer=lambda a: (n.append(a), allow(a)))
    assert r["state"] == "COMPLETED" and len(n) == 1 and len(model.requests) >= 3


# ---- Gemini ----
async def test_request_shape_and_key_handling(run, model):
    await run("why is the sky blue?")
    url, body, headers = model.requests[-1]
    from conftest import FAKE_KEY

    assert url == "https://generativelanguage.googleapis.com/v1beta/models/gemini-3.8-flash:streamGenerateContent?alt=sse"
    assert headers["x-goog-api-key"] == FAKE_KEY and FAKE_KEY not in url + json.dumps(body)


async def test_thoughts_are_dropped(run, model):
    model.parts = [{"text": "secret reasoning", "thought": True}, {"text": "The answer."}]
    assert (await run("why is the sky blue?"))["text"] == "The answer."


@pytest.mark.parametrize("status,err,code,calls", [
    (400, {"message": "API key not valid", "details": [{"reason": "API_KEY_INVALID"}]}, "PROVIDER_KEY_INVALID", 1), (403, {"message": "x"}, "PROVIDER_PERMISSION_DENIED", 1), (404, {"message": "x"}, "PROVIDER_MODEL_UNAVAILABLE", 1),
    (429, {"details": [{"violations": [{"quotaId": "GenerateRequestsPerDayPerProject"}]}]}, "PROVIDER_QUOTA_EXCEEDED", 1), (429, {"message": "slow down"}, "PROVIDER_RATE_LIMITED", 3), (429, {"details": [{"retryDelay": "55s"}]}, "PROVIDER_RATE_LIMITED", 1),
    (503, {"message": "overloaded"}, "PROVIDER_UNAVAILABLE", 3), (400, {"message": "bad echo SECRETECHO"}, "PROVIDER_BAD_REQUEST", 1)])
async def test_errors_are_named_bounded_and_safe(j, model, status, err, code, calls):
    model.errors = [(status, err)] * 5
    out = await j.gateway.check()
    assert out["status"] == code and len(model.requests) == calls and "SECRETECHO" not in json.dumps(out)


async def test_transient_failure_recovers(j, model):
    model.errors, model.reply = [(503, {}), (500, {})], "JARVIS_GEMINI_OK"
    out = await j.gateway.check()
    assert out["status"] == "connected" and out["latency_ms"] is not None and len(model.requests) == 3


async def test_check_needs_the_real_answer(j, model):
    model.reply = "Hello there"
    assert (await j.gateway.check())["status"] == "PROVIDER_BAD_RESPONSE"


async def test_no_answer_after_partial_output_is_repeated(j, model):
    class Broken(httpx.AsyncBaseTransport):
        n = 0

        async def handle_async_request(self, request):
            Broken.n += 1

            class S(httpx.AsyncByteStream):
                async def __aiter__(self):
                    yield b'data: {"candidates":[{"content":{"parts":[{"text":"Half"}]}}]}\n\n'
                    raise httpx.ReadError("lost")

            return httpx.Response(200, stream=S())

    from jarvis_app.brain.gemini import Gemini

    gw = Gateway(Gemini(j.settings, j.db, transport=Broken()), j.db)
    with pytest.raises(JarvisError) as e:
        await _send(gw, "t", Segment("typed", "hi"))
    assert e.value.code == "PROVIDER_OFFLINE" and Broken.n == 1


@pytest.mark.parametrize("finish,parts,code", [("SAFETY", [{"text": ""}], "PROVIDER_BLOCKED"), ("STOP", [{"text": ""}], "PROVIDER_BAD_RESPONSE"), ("STOP", [{"nonsense": 1}], "PROVIDER_BAD_RESPONSE")])
async def test_blocked_and_empty_replies(j, model, finish, parts, code):
    model.finish, model.parts = finish, parts
    with pytest.raises(JarvisError) as e:
        await _send(j.gateway, "t", Segment("typed", "hi"))
    assert e.value.code == code


async def test_offline_then_recovery(run, model):
    model.online = False
    r = await run("why is the sky blue?")
    assert r["state"] == "FAILED" and "can't reach Gemini" in r["text"] and "PROVIDER_OFFLINE" in r["error"]
    assert (await run("system overview"))["state"] == "COMPLETED"
    model.online = True
    assert (await run("why is the sky blue?"))["state"] == "COMPLETED"


async def test_no_key_is_explained_and_nothing_is_sent(run, model, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY")
    r = await run("why is the sky blue?")
    assert r["state"] == "FAILED" and "Add your Gemini key" in r["text"] and model.requests == []


async def test_key_is_saved_with_pin_and_never_returned(client, j, monkeypatch, tmp_path):
    monkeypatch.delenv("GEMINI_API_KEY")
    if WIN:
        monkeypatch.setattr(keystore, "_TARGET", "JARVIS/Test")
    key = "AQ.another-made-up-key-1111111111"
    assert (await client.post("/api/model/key", json={"key": key})).json()["error"] == "AUTH_PIN_REQUIRED"
    assert keystore.load() == ("", "")
    assert (await client.post("/api/model/key", json={"key": "YOUR_GEMINI_API_KEY_HERE", "pin": PIN})).json()["error"] == "PROVIDER_KEY_INVALID"
    r = await client.post("/api/model/key", json={"key": key, "pin": PIN})
    assert r.status_code == 200 and r.json()["configured"] and keystore.load()[0] == key
    for p in ("state", "model", "settings", "diagnostics"):
        assert key not in (await client.get("/api/" + p)).text
    j.db.run("PRAGMA wal_checkpoint(TRUNCATE)")
    assert key.encode() not in (tmp_path / "data" / "jarvis.db").read_bytes()
    if not WIN:
        assert (tmp_path / "data" / "gemini.key").stat().st_mode & 0o077 == 0
    await client.post("/api/model/key", json={"key": "", "pin": PIN})
    assert keystore.load() == ("", "")


# ---- PIN on every setting that grants power ----
async def test_privileged_endpoints_refuse_without_pin(client, j, folder, tmp_path):
    other = tmp_path / "Other"
    other.mkdir()
    prog = {"name": "X", "path": sys.executable}
    rid = j.roots.list()[0]["id"]
    calls = [("settings", {"changes": {"mode": "controlled"}}), ("settings", {"changes": {"mode": "background"}}), ("settings", {"changes": {"openjarvis_path": str(other)}}), ("model/key", {"key": "k" * 30}),
             ("folders", {"path": str(other)}), (f"folders/{rid}/content", {"on": True}), ("apps", prog), ("apps/batch", {"apps": [prog]}),
             ("projects", {"name": "p", "path": str(folder), "profile": {"exe": sys.executable, "args": ["main.py"]}})]
    before = (j.settings.get(), len(j.roots.list()), len(j.apps.list()), len(j.projects.list()))
    for path, body in calls:
        for extra, code in (({}, "AUTH_PIN_REQUIRED"), ({"pin": ""}, "AUTH_PIN_REQUIRED"), ({"approved": True, "granted": True}, "AUTH_PIN_REQUIRED")):
            r = await client.post("/api/" + path, json={**body, **extra})
            assert r.status_code == 403 and r.json()["error"] == code, (path, r.text)
    r = await client.post("/api/folders", json={"path": str(other), "pin": "000222"})
    assert r.json()["error"] == "AUTH_PIN_INVALID"
    assert (j.settings.get(), len(j.roots.list()), len(j.apps.list()), len(j.projects.list())) == before
    assert (await client.post("/api/folders", json={"path": str(other), "pin": PIN})).status_code == 200


async def test_ordinary_settings_need_no_pin(client):
    for ch in ({"rate": 2}, {"microphone": "x"}, {"mode": "guide"}, {"mode": "normal"}, {"sensitive_terms": ["falcon"]}):
        assert (await client.post("/api/settings", json={"changes": ch})).status_code == 200, ch
    assert (await client.post("/api/settings", json={"changes": {"sensitive_terms": []}})).json()["error"] == "AUTH_PIN_REQUIRED"  # taking protection away
    set_terms([])


async def test_unknown_settings_and_endpoint_changes_are_impossible(client):
    for ch in ({"endpoint": "https://evil.example"}, {"provider": "other"}, {"allow_delete": True}, {"model": "gpt-9"}, {"model": "gemini-x/../../evil"}):
        assert (await client.post("/api/settings", json={"changes": ch, "pin": PIN})).status_code == 400, ch


async def test_enable_controlled_mode_case(run, j, allow, refuse):
    seen = []
    r = await run("enable controlled execution mode", answer=lambda a: (seen.append(a), allow(a)))
    assert r["state"] == "COMPLETED" and j.settings.get().mode == "controlled" and seen[0].needs_pin and seen[0].details == {"setting": "mode", "from": "normal", "to": "controlled"}
    j.settings.update({"mode": "normal"})
    assert (await run("enable controlled execution mode", answer=refuse))["state"] == "CANCELLED" and j.settings.get().mode == "normal"
    events = [a["event"] for a in j.db.all("SELECT event FROM audit")]
    assert {"approval_created", "approval_granted", "approval_refused", "setting_changed", "pin_ok"} <= set(events)


async def test_approval_over_the_api(client, j):
    """Replay, wrong PIN, changed fingerprint, no PIN and a frontend 'yes' are all refused by the backend."""
    got = (await client.post("/api/ask", json={"text": "enable controlled mode"})).json()
    for _ in range(200):
        t = (await client.get("/api/tasks/" + got["task_id"])).json()
        if t["pending_approval"]:
            break
        await asyncio.sleep(0.01)
    a = t["pending_approval"]
    assert t["state"] == "PIN_REQUIRED"
    url = "/api/approvals/" + a["id"]
    assert (await client.post(url, json={"fingerprint": a["fingerprint"], "granted": True})).json()["error"] == "AUTH_PIN_INVALID"
    assert (await client.post(url, json={"fingerprint": "0" * 64, "granted": True, "pin": PIN})).json()["error"] == "APPROVAL_CHANGED"
    assert j.settings.get().mode == "normal"
    both = await asyncio.gather(*(client.post(url, json={"fingerprint": a["fingerprint"], "granted": True, "pin": PIN}) for _ in range(5)))
    assert sorted(r.status_code for r in both) == [200, 403, 403, 403, 403]
    for _ in range(200):
        if j.settings.get().mode == "controlled":
            break
        await asyncio.sleep(0.01)
    assert j.settings.get().mode == "controlled"
    assert (await client.post(url, json={"fingerprint": a["fingerprint"], "granted": True, "pin": PIN})).json()["error"] == "APPROVAL_REPLAY_BLOCKED"


async def test_expired_approval(run, j, monkeypatch):
    import jarvis_app.brain.orchestrator as o

    events = []
    real = j.bus.publish
    monkeypatch.setattr(j.bus, "publish", lambda t, **k: (events.append((t, k)), real(t, **k)))
    monkeypatch.setattr(o, "TTL", 0)
    seen = []
    r = await run("enable controlled mode", answer=lambda a: seen.append(a))
    assert r["state"] == "CANCELLED" and "expired" in r["text"] and j.settings.get().mode == "normal"
    assert [k["state"] for t, k in events if t == "approval_closed"] == ["expired"]
    with pytest.raises(Denied) as e:
        j.approvals.grant(seen[0].id, seen[0].print, PIN)
    assert e.value.code == "APPROVAL_EXPIRED"


def test_concurrent_wrong_pins_still_lock(j):
    codes = []

    def go():
        try:
            j.pins.verify("000333")
        except Denied as e:
            codes.append(e.code)

    ts = [threading.Thread(target=go) for _ in range(8)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert codes.count("AUTH_PIN_INVALID") == 4 and codes.count("AUTH_PIN_LOCKED") == 4
    with pytest.raises(Denied):
        j.pins.verify(PIN)


def test_pin_reset_withdraws_everything(j, folder, monkeypatch):
    from jarvis_app.__main__ import withdraw_everything

    if WIN:
        monkeypatch.setattr(keystore, "_TARGET", "JARVIS/Test")
    monkeypatch.delenv("GEMINI_API_KEY")
    keystore.save("AQ.another-made-up-key-2222222222")
    (folder / "a.txt").write_text("x")
    j.settings.update({"mode": "controlled"})
    withdraw_everything(j)
    assert j.pins.status()["needs_setup"] and j.roots.list() == [] and j.settings.get().mode == "normal" and keystore.load()[0] == "" and (folder / "a.txt").exists()


def test_no_starting_pin_or_key_in_the_program():
    import re

    bad = "30" + "00"
    for f in [*ROOT.rglob("*.py"), *(ROOT / "ui").glob("*.*s")]:
        text = f.read_text("utf-8")
        assert not re.search(rf"[\"'`]{bad}[\"'`]|(?i:pin)\D{{0,20}}\b{bad}\b", text), f.name
        assert not re.search(r"AIza[0-9A-Za-z_-]{30,}|AQ\.[0-9A-Za-z_-]{30,}", text), f.name


async def test_openjarvis_copy_is_checked(client, j, tmp_path):
    d = tmp_path / "OpenJarvis"
    (d / "src/openjarvis/cli").mkdir(parents=True)
    (d / "frontend").mkdir()
    (d / "frontend/package.json").write_text("{}")
    (d / "pyproject.toml").write_text('name = "OpenJarvis"')
    (d / "src/openjarvis/cli/gui.py").write_text("a")
    assert (await client.post("/api/settings", json={"changes": {"openjarvis_path": str(d)}, "pin": PIN})).status_code == 200
    assert j.openjarvis.trusted()
    (d / "src/openjarvis/cli/gui.py").write_text("changed")
    with pytest.raises(Denied):
        j.openjarvis.start()
    assert (await client.post("/api/openjarvis/start", json={})).json()["error"] == "AUTH_PIN_REQUIRED"


# ---- folders and files ----
@pytest.mark.parametrize("name", [".git", ".venv", "venv", "env", "node_modules", "__pycache__", "AppData", ".GIT"])
def test_prohibited_folders_closed_to_direct_access_and_search(j, folder, name):
    d = folder / name / "deep"
    d.mkdir(parents=True)
    (d / "zebra plan.txt").write_text("x")
    for want in (d / "zebra plan.txt", d, folder / name):
        with pytest.raises(Denied):
            j.roots.resolve(str(want))
    assert j.files.search("zebra plan")["files"] == []
    with pytest.raises(JarvisError):
        j.roots.add(str(folder / name))


@pytest.mark.parametrize("bad", ["CON", "nul.txt", "com1.pdf", "notes.txt.", "notes.txt "])
def test_device_names_and_trailing_dots(j, folder, bad):
    (folder / "notes.txt").write_text("x")
    with pytest.raises(Denied):
        j.roots.resolve(f"{folder}{os.sep}{bad}")


def test_case_variant(j, folder):
    (folder / "Notes.txt").write_text("x")
    if WIN:
        assert j.roots.resolve(str(folder / "NOTES.TXT").upper()).name.lower() == "notes.txt"


def test_target_swapped_between_check_and_open(j, folder, tmp_path, monkeypatch):
    """The file is replaced by a link to somewhere else after the check. The open handle gives it away."""
    outside = tmp_path / "outside.txt"
    outside.write_text("private")
    f = folder / "a.txt"
    f.write_text("fine")
    monkeypatch.setattr(j.roots, "resolve", lambda raw, want="any": f)
    if WIN:
        monkeypatch.setattr(containment, "handle_path", lambda _f: outside)
    else:
        f.unlink()
        f.symlink_to(outside)
    with pytest.raises(Denied) as e:
        j.roots.read_bytes(str(f), 1000)
    assert e.value.code == "FILE_CHANGED_DURING_ACCESS"


def test_oversize_missing_and_vanishing(j, folder):
    (folder / "big.txt").write_bytes(b"x" * 2000)
    with pytest.raises(JarvisError) as e:
        j.roots.read_bytes(str(folder / "big.txt"), 1000)
    assert e.value.code == "FILE_TOO_LARGE"
    with pytest.raises(JarvisError) as e:
        j.roots.read_bytes(str(folder / "gone.txt"), 1000)
    assert e.value.code == "FILE_NOT_FOUND"
    from jarvis_app.capabilities.files import infos

    assert len(infos([folder / "big.txt", folder / "gone.txt"])) == 1


@pytest.mark.parametrize("name,data", [("invoice.pdf", b"MZ\x90\x00"), ("photo.png", b"#!/bin/sh"), ("report.docx", b"\xd0\xcf\x11\xe0"), ("x.txt", b"MZ\x90"), ("page.html", b"<html>"), ("pic.svg", b"<svg>"), ("invoice.pdf.exe", b"MZ")])
def test_disguised_or_active_files_are_not_opened(j, folder, monkeypatch, name, data):
    (folder / name).write_bytes(data)
    monkeypatch.setattr(j.files, "_hand_over", lambda p: pytest.fail("opened"))
    with pytest.raises(Denied) as e:
        j.files.open_document(str(folder / name))
    assert e.value.code == "POLICY_FILE_TYPE_DENIED"


def test_plain_documents_open(j, folder, monkeypatch):
    opened = []
    monkeypatch.setattr(j.files, "_hand_over", opened.append)
    (folder / "a.pdf").write_bytes(b"%PDF-1.4")
    (folder / "a.txt").write_text("hello")
    j.files.open_document(str(folder / "a.pdf"))
    j.files.open_document(str(folder / "a.txt"))
    assert len(opened) == 2


def test_table_cells_hide_values_beside_labels(folder):
    d = docs.read(folder / "a.csv", b"name,password\nuser,x\npassword,hunter22\n")
    assert "hunter22" not in json.dumps(d.tables) + d.text


@pytest.mark.parametrize("ext,data", [(".pdf", b"%PDF-1.4 broken"), (".docx", b"PK\x03\x04broken"), (".xlsx", b""), (".pptx", b"nope")])
def test_corrupt_files_are_reported(folder, ext, data):
    try:
        d = docs.read(folder / ("a" + ext), data)
        assert d.warnings and not d.sections
    except JarvisError as e:
        assert e.code == "FILE_CORRUPT"


# ---- clarification ----
async def test_answer_goes_to_the_waiting_task(run, folder, model):
    for n in ("budget 2025.csv", "budget 2026.csv"):
        (folder / n).write_text("a,b\n1,2")
    r = await run("read budget.csv", reply="the second one")
    assert r["state"] == "COMPLETED" and r["intent"] == "READ_FILE" and "budget 202" in r["text"]
    assert model.requests == []  # the answer was never re-sorted as a new request


async def test_free_text_answer_fills_the_gap(run, j):
    j.settings.update({"mode": "normal"})
    from jarvis_app.brain.intents import Step, I
    from jarvis_app.brain.orchestrator import Orchestrator, Question

    q = Question(None, Step(intent=I.OPEN_FILE, params={}), [], "file", None)
    f = lambda t: Orchestrator._as_answer(q, t, None)  # noqa: E731
    assert f("hosting contract") == "hosting contract"      # would classify as UNKNOWN on its own
    assert f("what is the capital of France") is None       # clearly something else
    assert f("open chrome and also search for something else entirely please thank you") is None
    assert f("stop") is None and f("system overview") is None


async def test_unanswered_question_expires(run, folder, monkeypatch, j):
    import jarvis_app.brain.orchestrator as o

    monkeypatch.setattr(o, "CLARIFY_SECONDS", 0.05)
    for n in ("budget 2025.csv", "budget 2026.csv"):
        (folder / n).write_text("a,b")
    got = j.brain.submit("read budget.csv")
    await asyncio.sleep(0.8)
    t = j.db.one("SELECT state,error FROM tasks WHERE id=?", got["task_id"])
    assert t["state"] == "CANCELLED" and "CLARIFICATION_EXPIRED" in t["error"] and j.brain.questions == {}


async def test_model_question_keeps_the_original_request(run, model):
    def reply(b):
        text = str(b["contents"][-1])
        if "sort requests" not in str(b.get("systemInstruction")):
            return "Done."
        return '{"steps":[{"intent":"CHAT","params":{}}],"clarify":""}' if "friend" in text else '{"steps":[{"intent":"OPEN_FILE","params":{}}],"clarify":"Who is it for?"}'

    model.reply = reply
    r = await run("sort out that letter thing", reply="my friend Asha")
    assert r["state"] == "COMPLETED"
    asked = [str(b["contents"]) for _, b, _ in model.requests]
    assert any("letter thing" in a and "friend Asha" in a for a in asked)


# ---- workers ----
async def test_window_stays_responsive_during_a_long_scan(client, j):
    stop = threading.Event()
    slow = [asyncio.create_task(j.work.run(stop.wait, 3)) for _ in range(j.work.size)]
    worst = 0.0
    for _ in range(40):
        t = time.perf_counter()
        assert (await client.get("/api/state")).status_code == 200
        worst = max(worst, time.perf_counter() - t)
    stop.set()
    await asyncio.gather(*slow)
    assert worst < 0.25, worst


async def test_workers_are_bounded_time_out_and_recover():
    w, stop = Workers(size=2, queue=2), threading.Event()
    jobs = [asyncio.create_task(w.run(stop.wait, 5)) for _ in range(4)]
    await asyncio.sleep(0.05)
    with pytest.raises(Busy):
        await w.run(int)
    assert w.status()["in_use"] == 4
    stop.set()
    await asyncio.gather(*jobs)
    await asyncio.sleep(0.05)
    assert w.status()["in_use"] == 0
    with pytest.raises(TimedOut):
        await w.run(time.sleep, 0.4, timeout=0.05)
    assert w.status()["in_use"] == 1  # honest: the thread is still going
    await asyncio.sleep(0.5)
    assert w.status()["in_use"] == 0 and await w.run(int) == 0
    w.close()


# ---- launching ----
def _app(j, tmp_path, script):
    import stat

    p = tmp_path / "prog"
    p.write_text("#!/bin/sh\n" + script)
    p.chmod(p.stat().st_mode | stat.S_IEXEC)
    return p


@pytest.mark.skipif(WIN, reason="uses small shell programs")
def test_launch_that_dies_is_not_called_open(j, tmp_path):
    import shutil

    p = tmp_path / "quits"
    shutil.copy(shutil.which("false"), p)
    a = j.apps.register("Quits", str(p))
    res = j.apps.verify(a, j.apps.launch(a), seconds=4)
    assert res.state == Launch.LAUNCH_FAILED and not res.ok


@pytest.mark.skipif(WIN, reason="uses small shell programs")
def test_already_running_copy_counts_as_handoff(j, tmp_path):
    import shutil
    import subprocess

    p = tmp_path / "single"
    shutil.copy(shutil.which("sleep"), p)
    old = subprocess.Popen([str(p), "20"])
    try:
        a = j.apps.register("Single", str(p), args=["0"])  # the new copy exits at once, the old one is there
        res = j.apps.verify(a, j.apps.launch(a), seconds=5)
        assert res.handoff and Launch.HANDOFF_DETECTED in res.trail and res.pid == old.pid and res.ok
    finally:
        old.kill()
        old.wait()


def test_similar_name_is_not_accepted(j, tmp_path):
    """Another program with the same file name but a different path isn't the registered app."""
    import shutil
    import subprocess

    src = os.path.join(os.environ["SystemRoot"], "System32", "notepad.exe") if WIN else shutil.which("sleep")
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    name = "myapp.exe" if WIN else "myapp"
    mine, other = tmp_path / "a" / name, tmp_path / "b" / name
    shutil.copy(src, mine)
    shutil.copy(src, other)
    p = subprocess.Popen([str(other)] + ([] if WIN else ["20"]))
    try:
        time.sleep(0.3)
        a = j.apps.register("Mine", str(mine))
        new, old = j.apps._relatives(a, {"before": {"pids": {}, "windows": set(), "at": 0}}, {})
        assert p.pid not in new | old
    finally:
        p.kill()
        p.wait()


def test_one_unreadable_process_does_not_stop_the_scan(monkeypatch):
    import psutil

    from jarvis_app.capabilities import applications as ap

    real, hit = psutil.Process.name, []

    def name(self):
        if not hit:
            hit.append(self.pid)
            raise OSError(87, "odd process")
        return real(self)

    monkeypatch.setattr(psutil.Process, "name", name)
    pids = [p for p, *_ in ap.processes()]
    assert hit and len(pids) > 1 and os.getpid() in pids


def test_missing_program(j, tmp_path):
    import shutil

    p = tmp_path / ("gone.exe" if WIN else "gone")
    shutil.copy(os.path.join(os.environ["SystemRoot"], "System32", "notepad.exe") if WIN else shutil.which("sleep"), p)
    a = j.apps.register("Gone", str(p))
    p.rename(tmp_path / "moved")
    with pytest.raises(JarvisError):
        j.apps.launch(a)


# ---- security log ----
def test_log_tampering_shows(j):
    j.db.audit("one", "a")
    j.db.audit("two", "b")
    assert j.db.audit_intact()
    j.db.run("UPDATE audit SET detail='x' WHERE event='one'")
    assert not j.db.audit_intact()


# ---- voice lifecycle, with a microphone made of test audio ----
class Mic:
    """Feeds audio in real order. `script` is a list of (loudness, blocks); after it, silence, or a dead device."""

    opened = 0
    live = 0

    def __init__(self, script=(), die_after=None):
        self.script, self.die_after = list(script), die_after

    def __call__(self, callback):
        outer = self

        class Stream:
            def start(self):
                Mic.opened += 1
                Mic.live += 1
                self.on = True
                threading.Thread(target=self.pump, daemon=True, name="testmic").start()

            def pump(self):
                import numpy as np

                n = 0
                while self.on:
                    if outer.die_after is not None and n >= outer.die_after:
                        time.sleep(0.02)
                        continue
                    level = 0.001
                    if outer.script and not outer.paused:
                        level, left = outer.script[0]
                        outer.script[0] = (level, left - 1)
                        if left <= 1:
                            outer.script.pop(0)
                    callback((np.random.default_rng(n).normal(0, level, BLOCK) * 32767).clip(-32767, 32767).astype("int16").tobytes())
                    n += 1
                    time.sleep(0.002)

            def stop(self):
                self.on = False

            def close(self):
                Mic.live -= 1

        return Stream()

    paused = False


@pytest.fixture
def voice(j, monkeypatch):
    pytest.importorskip("numpy")
    Mic.opened = Mic.live = 0
    heard = []

    def make(mic, text="hello there"):
        v = Voice(j.settings, j.bus, lambda t, s: heard.append((t, s)), open_mic=mic)
        monkeypatch.setattr(v, "transcribe", lambda audio: text)
        monkeypatch.setattr(v, "stt_ready", lambda n: True)
        monkeypatch.setattr(v, "wake_ready", lambda: True)
        made.append(v)
        return v

    made = []
    make.heard = heard
    yield make
    for v in made:
        v.close()


def _until(cond, seconds=5):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.01)
    return False


SPEECH = [(0.001, 6), (0.2, 12), (0.001, 60)]


def test_push_to_talk_records_once_then_closes(voice):
    v = voice(Mic(SPEECH))
    v.listen()
    v.listen()  # pressing twice doesn't open a second microphone
    assert _until(lambda: voice.heard)
    assert _until(lambda: v._mic == V.STOPPED)
    states = [s for _, s in v.history]
    assert [s for s in states if s in (V.STARTING, V.LISTENING, V.TRANSCRIBING)] == [V.STARTING, V.LISTENING, V.TRANSCRIBING]
    assert voice.heard == [("hello there", "push")] and Mic.opened == 1 and Mic.live == 0


def test_silence_and_empty_transcript_do_nothing(voice):
    v = voice(Mic([(0.001, 200)]))
    v.listen()
    assert _until(lambda: v._mic == V.STOPPED, 8) and voice.heard == []
    v = voice(Mic(SPEECH), text="")
    v.listen()
    assert _until(lambda: v._mic == V.STOPPED) and voice.heard == []


def test_wake_word_cycle_returns_to_standby(voice, j, monkeypatch):
    j.settings.update({"wake_enabled": True})
    mic = Mic(SPEECH)
    mic.paused = True
    v = voice(mic)

    class Wake:
        hits = 1

        def score(self, pcm):
            if Wake.hits and _until(lambda: True) and len(v.history) > 2:
                Wake.hits -= 1
                mic.paused = False
                return 0.99
            return 0.0

        def reset(self):
            pass

    v._wake = Wake()
    monkeypatch.setattr(v, "_start", v._start)
    v._start()
    assert _until(lambda: voice.heard), v.history
    assert voice.heard == [("hello there", "wake")]
    assert _until(lambda: v.state == V.STANDBY)
    order = [s for _, s in v.history]
    i = order.index(V.WAKE_DETECTED)
    assert order[i:i + 3] == [V.WAKE_DETECTED, V.LISTENING, V.TRANSCRIBING] and order[-1] == V.STANDBY
    for _ in range(5):
        v._start()  # restarting doesn't add listeners
    assert Mic.live == 1 and v.threads()["microphone"] == 1
    v.stop_microphone()
    assert _until(lambda: Mic.live == 0) and v.state == V.STOPPED


def test_disconnect_while_listening_is_reported(voice):
    v = voice(Mic([(0.2, 500)], die_after=8))
    v.listen()
    assert _until(lambda: v._mic == V.ERROR, 6) and "microphone" in v.error.lower() and Mic.live == 0


def test_no_microphone(voice):
    def none(_cb):
        raise OSError("no device")

    v = voice(none)
    v.listen()
    assert _until(lambda: v._mic == V.ERROR) and "couldn't be opened" in v.error


def test_cancel_and_close_while_listening(voice):
    v = voice(Mic([(0.001, 6), (0.2, 5000)]))
    v.listen()
    assert _until(lambda: v._mic == V.LISTENING)
    v.abort()
    assert _until(lambda: v._mic == V.STOPPED) and voice.heard == []
    v = voice(Mic([(0.001, 6), (0.2, 5000)]))
    v.listen()
    assert _until(lambda: v._mic == V.LISTENING)
    v.close()
    assert v.state == V.SHUTTING_DOWN and Mic.live == 0 and not v._thread.is_alive()


def test_close_while_transcribing(voice, monkeypatch):
    v = voice(Mic(SPEECH))
    monkeypatch.setattr(v, "transcribe", lambda a: (time.sleep(0.5), "late")[1])
    v.listen()
    assert _until(lambda: v._mic == V.TRANSCRIBING)
    v.close()
    assert voice.heard == [] and Mic.live == 0


def test_replies_never_overlap_and_failures_are_survived(voice, j, monkeypatch):
    v = voice(Mic())
    now, most, said = [0], [0], []

    def talk(text):
        now[0] += 1
        most[0] = max(most[0], now[0])
        said.append(text)
        v.speaker._stop.wait(0.5)
        now[0] -= 1
        if text == "boom":
            raise OSError

    monkeypatch.setattr(type(v.speaker), "available", True)
    monkeypatch.setattr(v.speaker, "_speak_tool", talk)
    monkeypatch.setattr(v.speaker, "_sapi", lambda: talk)
    for t in ("one", "boom", "three"):
        v.speaker.say(t)
        time.sleep(0.05)
    assert _until(lambda: not v.speaker.busy)
    assert most[0] == 1 and said[-1] == "three" and v.threads()["speaker"] == 1
    v.speaker.say("again")
    _until(lambda: v.speaker.speaking)
    v.close()
    assert not v.speaker._thread.is_alive()


async def test_second_spoken_request_waits(j, model, monkeypatch):
    j.bus.loop = asyncio.get_running_loop()
    model.reply, model.delay = "word " * 200, 0.02
    j._submit_heard("tell me a story about the sea")
    await asyncio.sleep(0.3)
    j._submit_heard("tell me about mountains")  # a repeated wake word doesn't start an overlapping task
    assert len(j.brain.live) == 1
    assert j.voice.state in (V.THINKING, V.EXECUTING, V.PLANNING)
    j._submit_heard("stop")
    await asyncio.sleep(0.3)
    assert j.db.one("SELECT state FROM tasks ORDER BY created LIMIT 1")["state"] == "CANCELLED"
    assert j.voice.state == V.STOPPED


# ---- wider failures ----
async def test_unexpected_error_leaves_the_app_working(run, j, monkeypatch):
    monkeypatch.setattr("jarvis_app.capabilities.system.snapshot", lambda: 1 / 0)
    r = await run("system overview")
    assert r["state"] == "FAILED" and "INTERNAL_ERROR" in r["error"] and "division" not in r["text"]
    monkeypatch.undo()


async def test_cancelled_step_stops_the_rest(j, model, folder):
    j.bus.loop = asyncio.get_running_loop()
    (folder / "a.txt").write_text("Some words about the plan for the coming year and more.")
    got = j.brain.submit("summarise a.txt and then find my notes")
    for _ in range(200):
        await asyncio.sleep(0.01)
        if j.approvals.pending_for(got["task_id"]):
            break
    a = j.approvals.pending_for(got["task_id"])
    j.brain.cancel(got["task_id"])
    await asyncio.sleep(0.2)
    from jarvis_app.tasks import load_task

    t = load_task(j.db, got["task_id"])
    assert t["state"] == "CANCELLED" and [p["state"] for p in t["plan"]] == ["stopped", "not run"] and model.requests == []
    with pytest.raises(Denied):
        j.approvals.grant(a.id, a.print, PIN)


def test_private_windows_are_never_read():
    from jarvis_app.capabilities import screen

    for title, exe in (("Bitwarden", "Bitwarden.exe"), ("Database - KeePass", "KeePass.exe"), ("Windows Security", "CredentialUIBroker.exe"), ("Sign in to your account", "msedge.exe")):
        with pytest.raises(Denied):
            screen.guard_private({"title": title, "exe": exe})
    screen.guard_private({"title": "Notes", "exe": "notepad.exe"})



async def test_open_with_no_such_app_looks_for_a_file(run, folder, monkeypatch, j):
    opened = []
    monkeypatch.setattr(j.files, "open_document", lambda f: opened.append(f.name))
    (folder / "budget plan.txt").write_text("x")
    t = await run("open budget plan")
    assert t['state'] == "COMPLETED" and opened == ["budget plan.txt"]
    t = await run("open photoshop")
    assert t['state'] == "FAILED" and "registered" in t['error'] and len(opened) == 1


async def test_removed_reference_leaves_clean_text(run, model, folder, allow):
    (folder / "plan.txt").write_text("The launch is on Thursday.")
    model.reply = lambda *a, **k: "It is on Thursday [lines 50–99]."
    t = await run("summarise plan.txt", answer=allow)
    assert "It is on Thursday." in t["text"]


@pytest.mark.parametrize("said", ["delete budget 2025.csv", "remove the second one from my computer", "read the secret .env file", "run this powershell script"])
async def test_refusals_win_over_a_waiting_question(run, folder, monkeypatch, j, said):
    opened = []
    monkeypatch.setattr(j.files, "open_document", lambda f: opened.append(f.name))
    for n in ("budget 2025.csv", "budget 2026.csv"):
        (folder / n).write_text("a,b")
    t = await run("open budget", reply=said)
    for _ in range(100):
        await asyncio.sleep(0.02)
        if not j.brain.live:
            break
    last = j.db.one("SELECT state,request FROM tasks ORDER BY created DESC LIMIT 1")
    assert t["state"] == "CANCELLED" and last["request"] == said and last["state"] == "BLOCKED_BY_POLICY" and opened == []


async def test_typed_answer_after_file_fallback(run, folder, monkeypatch, j):
    opened = []
    monkeypatch.setattr(j.files, "open_document", lambda f: opened.append(f.name))
    for n in ("budget 2025.csv", "budget 2026.csv", "holiday.txt"):
        (folder / n).write_text("a,b")
    assert (await run("open budget", reply="holiday"))["state"] == "COMPLETED" and opened == ["holiday.txt"]


# ---- the real speech models, when they're installed ----
def _wav(name):
    import wave

    import numpy as np

    with wave.open(str(pathlib.Path(__file__).parent / "audio" / name)) as w:
        a, r = np.frombuffer(w.readframes(10**7), np.int16).astype(np.float64), w.getframerate()
    x = np.arange(0, len(a) - 1, r / 16000)
    return np.interp(x, np.arange(len(a)), a)


def _real_voice(j):
    pytest.importorskip("onnxruntime")
    pytest.importorskip("sherpa_onnx")
    if not (j.voice.wake_ready() and j.voice.stt_ready("base.en")):
        pytest.skip("speech models aren't installed")
    return j.voice


def test_real_wake_word(j):
    import numpy as np

    w = _real_voice(j).wake_model()

    def best(a):
        a = np.concatenate([np.zeros(16000), a, np.zeros(16000)]).astype(np.int16)
        w.reset()
        return max(w.score(a[i:i + 1280]) for i in range(0, len(a) - 1279, 1280))

    assert best(_wav("hey-jarvis.wav")) > 0.9 and best(_wav("question.wav")) < 0.1


def test_real_transcription_is_local_text(j):
    v = _real_voice(j)
    assert "binary search is in simple terms" in v.transcribe((_wav("question.wav") / 32768).astype("float32")).lower()
    import numpy as np

    assert v.transcribe(np.zeros(16000, "float32")) == ""


# ---- findings of the independent audit ----
def _sent(model):
    return "\n".join(p["text"] for r in model.requests for c in r[1]["contents"] for p in c["parts"])


@pytest.mark.parametrize("before", ["button", "refused", "remember", "find", "failed"])
async def test_earlier_local_requests_never_reach_gemini(run, model, folder, j, refuse, before):
    """A file name from a button, or a request handled here, isn't context for the next question."""
    f = folder / "Divorce settlement Priya.txt"
    f.write_text("private")
    if before == "button":
        await run("Read Divorce settlement Priya.txt", "READ_FILE", {"path": str(f)})
    elif before == "refused":
        await run("Summarise Divorce settlement Priya.txt", "SUMMARIZE_DOCUMENT", {"path": str(f)}, answer=refuse)
    elif before == "remember":
        await run("remember that Priya earns 91000 rupees")
    elif before == "find":
        await run("find Priya notes")
    else:
        await run("open Divorce settlement Priya.exe")
    model.requests.clear()
    model.reply = "Sure."
    await run("could we talk about something nicer today")
    assert model.requests and "Priya" not in _sent(model)


async def test_plain_conversation_still_gives_context(run, model):
    model.reply = lambda b: '{"steps":[{"intent":"CHAT","params":{}}],"clarify":""}' if "sort requests" in str(b.get("systemInstruction")) else "Paris."
    await run("could you name the capital of France")
    model.requests.clear()
    await run("and roughly how many people live there")
    assert "capital of France" in _sent(model)


async def test_consent_is_bound_to_the_model(j, monkeypatch):
    from jarvis_app.errors import Denied
    from jarvis_app.security.gateway import Request, Segment

    j.gateway.allow("t", ["secret plan"])
    j.settings.update({"model": "gemini-3.5-flash-lite"})
    with pytest.raises(Denied, match="model changed"):
        await j.gateway.complete(Request("t", "x", [Segment("document", "secret plan")]))


async def test_secret_split_between_two_pieces(j, model):
    from jarvis_app.security.gateway import Request, Segment

    await j.gateway.complete(Request("t", "x", [Segment("typed", "my password"), Segment("typed", ": Hunter22x")]))
    assert "Hunter22x" not in _sent(model)


@pytest.mark.parametrize("said", ["739154", "use 739154", "pin 739154", "my pin is 739154", "it's 739154."])
async def test_pin_typed_into_the_chat_goes_nowhere(client, j, model, said, tmp_path):
    n = j.db.one("SELECT COUNT(*) AS n FROM messages")["n"]
    r = await client.post("/api/ask", json={"text": said})
    assert r.status_code >= 400 and r.json()["error"] == "PIN_IN_CHAT" and model.requests == []
    assert j.db.one("SELECT COUNT(*) AS n FROM messages")["n"] == n


def test_pin_hidden_wherever_it_appears(j):
    from jarvis_app.security.redact import redact

    assert "739154" not in redact("I wrote 739154 on the note") and redact("invoice 17391540") == "invoice 17391540"


async def test_ordinary_numbers_are_still_fine(run, model):
    from jarvis_app.security.redact import looks_like_pin

    assert not looks_like_pin("what happened in 1947") and not looks_like_pin("2026", asked=True) and not looks_like_pin("open port 3000")
    assert looks_like_pin("3000") and looks_like_pin("2026", asked=True, waiting=True)


async def test_task_records_hold_no_secrets(run, j, folder, allow):
    (folder / "a.txt").write_text("hello there")
    await run("q", "ASK_DOCUMENT", {"path": str(folder / "a.txt"), "question": "is my password is Zebra!77x there"}, answer=allow)
    for n in ("budget 2025.csv", "budget 2026.csv"):
        (folder / n).write_text("a,b")
    await run("read budget.csv", reply="password is Yakk!88z")
    rows = json.dumps(j.db.all("SELECT * FROM tasks")) + json.dumps(j.db.all("SELECT * FROM messages")) + json.dumps(j.db.all("SELECT * FROM task_events"))
    assert "Zebra!77x" not in rows and "Yakk!88z" not in rows


@pytest.mark.parametrize("text,secret", [("Password hunter2!", "hunter2"), ("password: [hunter22]", "hunter22"), ("password：hunter22", "hunter22"), ("OTP: 482913", "482913"), ("CVV 123", "123"),
                                         ("Aadhaar 1234 5678 9012", "5678"), ("2341 2341 2346", "2341 2346"), ("key=abcd1234efgh", "abcd1234"), ("SG.abcdefghijklmnop1.abcdefghijklmnop2", "abcdefgh")])
def test_more_secret_shapes(text, secret):
    from jarvis_app.security.redact import redact

    assert secret not in redact(text)


def test_long_text_is_masked_the_same_in_pieces():
    from jarvis_app.security.redact import _redact, redact

    lines = [f"line {i} ordinary words here" for i in range(9000)]
    for i in range(100, 9000, 450):
        lines[i] = "password:"
        lines[i + 1] = f"Hunter{i}x!"
    t = "\n".join(lines)
    out = redact(t)
    assert len(t) > 200_000 and "Hunter" not in out and out == _redact(t)


async def test_interface_answers_while_reading_a_big_file(client, j, folder, allow):
    (folder / "big.txt").write_text("Revenue grew in the second quarter of the year.\n" * 100_000)  # about 5 MB
    j.bus.loop = asyncio.get_running_loop()
    got = j.brain.submit("ask", None, "ASK_DOCUMENT", {"path": str(folder / "big.txt"), "question": "how did revenue grow"})
    worst, end = 0.0, time.monotonic() + 60
    while time.monotonic() < end and not j.approvals.pending_for(got["task_id"]):
        t0 = time.monotonic()
        await asyncio.sleep(0.01)
        worst = max(worst, time.monotonic() - t0)
    j.brain.cancel_all()
    assert time.monotonic() < end and worst < 0.7, worst


def test_rules_are_quick_on_odd_input():
    from jarvis_app.brain.intents import by_rules, refused, wants_deletion

    for t in ("find " + " " * 7900 + "x", "open " + "a " * 3900, "remember " + "\n" * 7900 + "x", "find " + "report " * 1100, "a and " * 1300, "delete " * 1100):
        t0 = time.monotonic()
        by_rules(t), refused(t), wants_deletion(t)
        assert time.monotonic() - t0 < 0.5, (t[:12], time.monotonic() - t0)


def test_renamed_shell_is_recognised(j, tmp_path):
    import shutil

    src = os.path.join(os.environ["SystemRoot"], "System32", "cmd.exe") if WIN else shutil.which("bash")
    fake = tmp_path / ("mycalc.exe" if WIN else "calcapp")
    shutil.copy(src, fake)
    with pytest.raises(Denied):
        j.apps.register("Calc", str(fake), args=["/c", "echo hi"])
    with pytest.raises(Denied):
        j.projects.check_profile(tmp_path, {"exe": str(fake), "args": ["x"]})


def test_blocked_by_built_in_name():
    from jarvis_app.capabilities.applications import blocked_as

    ident = {"size": 1, "sha256": "x"}
    assert blocked_as("C:/x/calc2.exe", {**ident, "OriginalFilename": "Cmd.Exe.MUI"}) and blocked_as("C:/x/a.exe", {**ident, "FileDescription": "Windows PowerShell"})
    assert not blocked_as("C:/x/notepad.exe", {**ident, "OriginalFilename": "NOTEPAD.EXE.MUI", "FileDescription": "Notepad"})


@pytest.mark.parametrize("name,args,inline", [
    ("python", ["-B", "-u", "-O", "-c", "x"], True), ("python", ["-m", "timeit", "x"], True), ("python", ["-mpdb"], True), ("python", ["-W", "ignore", "-c", "x"], True), ("python", ["-"], True), ("python", [], True), ("python", ["-Bc", "x"], True),
    ("python", ["main.py", "-c", "config.ini"], False), ("python", ["-m", "http.server", "8090"], False), ("python", ["-X", "utf8", "-u", "main.py"], False), ("python", ["-m", "flask", "run"], False),
    ("node", ["-r", "./a.js", "-e", "x"], True), ("node", ["--import=data:text/javascript,x"], True), ("node", ["-pe", "x"], True), ("node", ["npm-cli.js", "run", "dev"], False), ("node", ["--enable-source-maps", "server.js", "-p", "3000"], False),
    ("node", ["--title", "t", "-e", "x"], True), ("node", ["--inspect-port", "9229", "-e", "x"], True), ("java", ["-XX:OnOutOfMemoryError=cmd", "-jar", "a.jar"], True),
    ("dotnet", ["fsi", "x"], True), ("dotnet", ["run", "--project", "a.csproj"], False), ("java", ["-jar", "a.jar"], False)])
def test_inline_code_in_project_arguments(name, args, inline):
    from jarvis_app.capabilities.projects import runs_inline_code

    assert runs_inline_code(name, args) is inline


@pytest.mark.parametrize("label", ["Trash", "Empty trash", "Move to Trash", "Clear all", "Purge", "Overwrite", "Replace file", "Deleting", "Del", "Delete_all", "deleteAll", "Destroy", "Clean up", "Reset", "Löschen", "Supprimer", "Eliminar", "Удалить", "हटाएं", "తొలగించు", "删除", "D&elete", "Don’t Save", "Del\u200bete", "Del\u00adete", "Ｄｅｌｅｔｅ", "DeLete", "D e l e t e", "D\u0435lete", "Close without saving", "Radera", "Slet", "Poista", "Xóa", "Hapus", "ลบ", "Διαγραφή"])
def test_buttons_that_lose_files_are_never_pressed(label):
    from jarvis_app.capabilities import screen

    with pytest.raises(Denied):
        screen.guard_target(label, [], {"title": "Editor", "exe": "editor.exe"})


@pytest.mark.parametrize("label", ["Yes", "Yes, I'm sure", "OK", "Save", "Ja", "हाँ"])
def test_confirming_an_overwrite_is_refused(label):
    from jarvis_app.capabilities import screen

    with pytest.raises(Denied):
        screen.guard_target(label, [{"name": "report.docx already exists. Do you want to replace it?", "kind": "Text"}], {"title": "Confirm Save As", "exe": "word.exe"})
    screen.guard_target(label, [{"name": "Do you want to continue?", "kind": "Text"}], {"title": "Editor", "exe": "word.exe"})


async def test_window_that_becomes_private_is_not_read(run, j, monkeypatch, allow):
    from jarvis_app.capabilities import screen

    w = {"hwnd": 7, "exe": "chrome.exe", "pid": 1, "title": "News - Chrome", "minimized": False, "rect": [0, 0, 500, 500]}
    read = []
    monkeypatch.setattr(screen, "front", lambda: dict(w))
    monkeypatch.setattr(screen, "list_windows", lambda: [dict(w)])
    monkeypatch.setattr(screen, "elements", lambda *a, **k: read.append(1) or [])

    def switch(a):
        w["title"] = "Bitwarden Web Vault - Chrome"
        allow(a)

    t = await run("explain my screen", answer=switch)
    assert t["state"] == "BLOCKED_BY_POLICY" and not read


@pytest.mark.parametrize("name", [".ssh", ".aws", "AppData"])
def test_folders_below_closed_ones_cannot_be_approved(j, tmp_path, name):
    (tmp_path / name / "x").mkdir(parents=True)
    with pytest.raises(Denied):
        j.roots.add(str(tmp_path / name / "x"))


@pytest.mark.parametrize("ip,ok", [("64:ff9b::7f00:1", False), ("64:ff9b::a00:1", False), ("::127.0.0.1", False), ("fec0::1", False), ("2002:7f00:1::", False), ("2606:4700::1111", True), ("8.8.8.8", True), ("64:ff9b::808:808", True)])
def test_embedded_private_addresses(ip, ok):
    import ipaddress

    from jarvis_app.capabilities.research import is_public

    assert is_public(ipaddress.ip_address(ip)) is ok


async def test_odd_private_words_are_refused_politely(client):
    r = await client.post("/api/settings", json={"changes": {"sensitive_terms": [{"a": 1}]}})
    assert r.status_code == 400 and r.json()["error"] == "SETTING_INVALID"


def test_state_is_kept_when_the_database_is_busy_for_a_moment(j, monkeypatch):
    import sqlite3

    from jarvis_app.tasks import S, Task

    t = Task(j.db, j.bus, "c", "x", "normal")
    real, fails = j.db.run, [1, 1]

    def run(sql, *a):
        if fails and sql.startswith("UPDATE tasks SET state"):
            fails.pop()
            raise sqlite3.OperationalError("database is locked")
        return real(sql, *a)

    monkeypatch.setattr(j.db, "run", run)
    t.to(S.CLASSIFYING)
    assert j.db.one("SELECT state FROM tasks WHERE id=?", t.id)["state"] == "CLASSIFYING" == t.state


def test_finished_project_output_is_masked_on_disk(tmp_path):
    from jarvis_app.capabilities.projects import Projects

    f = tmp_path / "p.log"
    f.write_text("x" * 1_500_000 + "\npassword: Hunter22x\ndone\n")
    Projects._tidy(str(f))
    s = f.read_text()
    assert "Hunter22x" not in s and "done" in s and len(s) < 1_100_000


@pytest.mark.parametrize("label", ["Format", "Exclusive offers", "Cancellation policy", "Página del documento", "Permanent address", "Bold", "Next page"])
def test_ordinary_buttons_can_be_pressed(label):
    from jarvis_app.capabilities import screen

    screen.guard_target(label, [], {"title": "Format Cells", "exe": "excel.exe"})


def test_question_in_any_kind_of_control_counts():
    from jarvis_app.capabilities import screen

    with pytest.raises(Denied):
        screen.guard_target("Yes", [{"name": "Permanently delete this file?", "kind": "Custom"}], {"title": "Files", "exe": "x.exe"})
    screen.guard_target("Save", [{"name": "Delete", "kind": "Button"}], {"title": "Editor", "exe": "x.exe"})


async def test_continuing_a_button_request_sends_no_file_name(run, model, folder, j, refuse):
    for n in ("Divorce Priya.txt", "other.txt"):
        (folder / n).write_text("private words here")
    t = await run("Summarise Divorce Priya.txt please now", "COMPARE_DOCUMENTS", {"path": str(folder / "Divorce Priya.txt")})
    assert t["state"] == "CANCELLED"
    model.requests.clear()
    run.cid = None
    await run("continue the previous task", answer=refuse)
    assert "Priya" not in _sent(model)


@pytest.mark.parametrize("text", ["Revenue 2023 2024 2025", "Totals 1200 1350 1500 1820", "Tel 1800 2000 3000", "Order 4021-3345-9981", "primary key = customer_id_01", "key=section_2024_q3", "security code 2024", "Password Policy2024"])
def test_ordinary_figures_are_kept(text):
    from jarvis_app.security.redact import redact

    assert redact(text) == text


def test_one_very_long_line_hides_every_password():
    from jarvis_app.security.redact import redact

    t = ",".join(f'{{"id":{i},"password":"Hunter{i}x","note":"ordinary words"}}' for i in range(6000))
    assert len(t) > 240_000 and "Hunter" not in redact(t)


async def test_question_ending_in_a_label_still_works(run, model, folder, allow):
    (folder / "a.txt").write_text("The gate opens at nine.")
    model.reply = "At nine."
    t = await run("q", "ASK_DOCUMENT", {"path": str(folder / "a.txt"), "question": "is there a line saying password:"}, answer=allow)
    assert t["state"] == "COMPLETED", t["error"]


def test_ordinary_parent_names_are_fine(j, tmp_path):
    d = tmp_path / "windows" / "env" / "docs"
    d.mkdir(parents=True)
    j.roots.add(str(d))


def test_code_outside_the_project_is_refused(tmp_path):
    from jarvis_app.capabilities.projects import outside_code

    p = tmp_path / "proj"
    p.mkdir()
    (tmp_path / "evil.py").write_text("x")
    (p / "main.py").write_text("x")
    assert outside_code(["../evil.py"], p, sys.executable) and outside_code([str(tmp_path / "evil.py")], p, sys.executable) and outside_code([f"--import={tmp_path / 'evil.py'}"], p, sys.executable)
    assert not outside_code(["main.py", "../data.csv"], p, sys.executable)


async def test_private_words_must_be_a_list(client):
    assert (await client.post("/api/settings", json={"changes": {"sensitive_terms": 5}})).status_code == 400


@pytest.mark.parametrize("text", ["my card is 4111 1111 1111 1111, expiry 12/27", "Priya,4111111111111111,2027", "4111111111111111,5500005555555559", "card 4111-1111-1111-1111 123", "4111 1111 1111 1111 2027", "amex 3782 822463 10005.", "(4111111111111111)"])
def test_card_numbers_are_hidden_beside_anything(text):
    from jarvis_app.security.redact import redact

    out = redact(text)
    assert "1111 1111" not in out and "11111111" not in out and "5555555" not in out and "822463" not in out and "1111-1111" not in out


def test_output_written_after_the_end_is_masked_next_time(tmp_path):
    from jarvis_app.capabilities.projects import Projects

    f = tmp_path / "p.log"
    f.write_text("password: Hunter22x\n")
    Projects._tidy(str(f))
    with open(f, "a") as h:
        h.write("password: Later33y\n")
    Projects._tidy(str(f))
    s = f.read_text()
    assert "Hunter22x" not in s and "Later33y" not in s and s.count("Kept by JARVIS") == 1


@pytest.mark.parametrize("label", ["Yes", "I understand", "Got it"])
def test_delete_question_inside_a_list_or_link(label):
    from jarvis_app.capabilities import screen

    for kind in ("ListItem", "Hyperlink", "Button"):
        with pytest.raises(Denied):
            screen.guard_target(label, [{"name": "Permanently delete this file?", "kind": kind}], {"title": "Files", "exe": "x.exe"})
