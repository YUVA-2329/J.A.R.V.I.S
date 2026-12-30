import asyncio
import datetime as dt
import json
import os
import shutil
import sys
import time

import httpx
import pytest

from jarvis_app.brain.intents import I, by_rules
from jarvis_app.brain.text import ThinkFilter, strip_thinking
from jarvis_app.capabilities import documents as docs
from jarvis_app.capabilities import research as web
from jarvis_app.capabilities.projects import free_port
from jarvis_app.errors import Denied, JarvisError, NotFound

WIN = sys.platform == "win32"


@pytest.mark.parametrize("text,intent,params", [
    ("Open Chrome.", "OPEN_APPLICATION", {"app": "Chrome"}), ("hey jarvis, please launch visual studio code", "OPEN_APPLICATION", {"app": "visual studio code"}),
    ("Find my latest DBMS notes.", "FIND_FILE", {"query": "latest DBMS notes"}), ("Open my SQL Ghost Hunter project.", "OPEN_PROJECT", {"project": "SQL Ghost Hunter"}),
    ("Explain this error.", "EXPLAIN_SCREEN", None), ("Read this PDF.", "READ_FILE", {}), ("Research the latest local AI models.", "RESEARCH_WEB", {"question": "the latest local AI models"}),
    ("Compare these two documents.", "COMPARE_DOCUMENTS", {}), ("Show what is consuming storage.", "STORAGE_ANALYSIS", {}), ("Continue the previous task.", "RESUME_TASK", {}), ("Stop what you are doing.", "CANCEL_TASK", {}),
    ("run the portfolio project", "RUN_PROJECT", {"project": "portfolio"}), ("stop the portfolio server", "STOP_OWNED_PROCESS", {"project": "portfolio"}), ("mute", "MUTE_AUDIO", {"on": "true"}),
    ("remember that my exams start in May", "MEMORY_SAVE", {"text": "my exams start in May"}), ("system overview", "SYSTEM_STATUS", {}), ("find duplicate files", "DUPLICATE_REPORT", {}),
    ("click the Save button", "CLICK_ELEMENT", {"target": "Save"}), ('type "hello there" into the search box', "TYPE_TEXT", {"text": "hello there", "target": "search"}), ("scroll down", "SCROLL", {"direction": "down"}),
    ("dry run mode", "SETTINGS_CHANGE", {"setting": "mode", "value": "dry_run"}), ("summarise the project report.docx", "SUMMARIZE_DOCUMENT", {"file": "project report.docx"}), ("what have you done today", "RECENT_ACTIVITY", {}),
])
def test_rules(text, intent, params):
    p = by_rules(text)
    assert p and p.steps[0].intent == intent
    if params is not None:
        assert p.steps[0].params == params


def test_several_steps_and_plain_questions():
    p = by_rules("open chrome and then find my dbms notes")
    assert [s.intent for s in p.steps] == [I.OPEN_APPLICATION, I.FIND_FILE]
    for t in ("why is the sky blue?", "write a haiku about rain", "what's the capital of France"):
        assert by_rules(t) is None


def test_thinking_is_hidden_across_chunks():
    f = ThinkFilter()
    assert "".join(f.feed(c) for c in "a<think>secret</think>b<c") + f.flush() == "ab<c"


@pytest.mark.parametrize("raw,shown", [("<think>cut off", ""), ("Hi <thinking>never closed", "Hi"), ("Hi <thi", "Hi"), ("lost start</think>Hello", "Hello"), ("a < b and c > d", "a < b and c > d"), ("<reasoning>x</reasoning>Done", "Done")])
def test_broken_thinking_never_leaks(raw, shown):
    assert strip_thinking(raw) == shown
    f = ThinkFilter()
    live = "".join(f.feed(c) for c in raw) + f.flush()
    assert "cut off" not in live and "never closed" not in live and "<thi" not in live


async def test_chat_uses_history_but_not_memory(run, model, j):
    j.memory.add("Call me Sai", "preference", "test")
    r = await run("why is the sky blue?")
    assert r["state"] == "COMPLETED" and r["text"] == "Hello from the model."
    await run("and at sunset?")
    body = model.requests[-1][1]
    assert [c["role"] for c in body["contents"]] == ["user", "model", "user"] and "sky blue" in str(body["contents"][0])
    assert "Call me Sai" not in model.said()  # private, and nobody agreed to send it


async def test_memory_is_sent_only_with_consent(run, model, j, allow, refuse):
    j.memory.add("Call me Sai", "preference", "test")
    r = await run("write a greeting using my memory", answer=refuse)
    assert r["state"] == "CANCELLED" and "Call me Sai" not in model.said()
    r = await run("write a greeting using my memory", answer=allow)
    assert r["state"] == "COMPLETED" and "Call me Sai" in model.said()


async def test_offline_model_still_runs_commands(run, model):
    model.online = False
    assert (await run("system overview"))["state"] == "COMPLETED"
    r = await run("why is the sky blue?")
    assert r["state"] == "FAILED" and "can't reach Gemini" in r["text"]


async def test_model_understands_free_wording(run, model, folder):
    (folder / "dbms unit 2.pdf").write_bytes(b"x")
    model.reply = '{"steps":[{"intent":"FIND_FILE","params":{"query":"dbms unit"}}],"clarify":""}'
    r = await run("I was studying databases, where did that go?")
    assert r["intent"] == "FIND_FILE" and r["blocks"][0]["files"][0]["name"] == "dbms unit 2.pdf"


async def test_dry_run_does_nothing(run, j, folder):
    j.settings.update({"mode": "dry_run"})
    r = await run("open chrome and then find my notes")
    assert r["state"] == "COMPLETED" and "Dry run" in r["text"] and all(p["state"] == "not run" for p in r["plan"])


async def test_cancel_stops_generation(j, model):
    j.bus.loop = asyncio.get_running_loop()
    model.reply, model.delay = "word " * 400, 0.02
    t = j.brain.submit("tell me a long story about the sea")["task_id"]
    await asyncio.sleep(0.5)
    assert j.brain.cancel_all() == 1
    await asyncio.sleep(0.2)
    assert j.db.one("SELECT state FROM tasks WHERE id=?", t)["state"] == "CANCELLED"


async def test_resume(run, j, model):
    model.online = False
    await run("why is the sky blue?")
    model.online = True
    r = await run("continue the previous task")
    assert r["state"] == "COMPLETED" and r["text"] == "Hello from the model."


# ---- files ----
def _age(p, days):
    t = time.time() - days * 86400
    os.utime(p, (t, t))


async def test_find_latest(run, folder):
    for n, d in (("DBMS_notes_unit1.pdf", 30), ("dbms-notes-unit3.pdf", 1), ("physics notes.pdf", 0)):
        (folder / n).write_bytes(b"%PDF")
        _age(folder / n, d)
    r = await run("find my latest DBMS notes")
    assert [f["name"] for f in r["blocks"][0]["files"]] == ["dbms-notes-unit3.pdf", "DBMS_notes_unit1.pdf"]


async def test_no_folders_means_no_search(run):
    r = await run("find my dbms notes")
    assert r["state"] == "FAILED" and "No folders are approved" in r["text"]


async def test_content_search_needs_its_own_consent(run, j, folder):
    (folder / "a.txt").write_text("nothing\nzebra crossing plan")
    assert (await run("find zebra notes"))["blocks"] == []
    j.roots.set_content(j.roots.list()[0]["id"], True)
    f = (await run("find zebra notes"))["blocks"][0]["files"][0]
    assert f["line"] == 2


@pytest.mark.parametrize("name", ["run.bat", "x.ps1", "a.exe", "b.lnk", "c.docm", "d.js", "e.vbs", "f.hta"])
async def test_files_that_run_code_are_not_opened(run, folder, name):
    (folder / name).write_text("x")
    r = await run("Open " + name, "OPEN_FILE", {"path": str(folder / name)})
    assert r["state"] == "BLOCKED_BY_POLICY" and ("opens only documents" in r["text"] or "run scripts" in r["text"])


async def test_ambiguous_file_asks(run, folder):
    for n in ("budget 2025.csv", "budget 2026.csv"):
        (folder / n).write_text("a,b\n1,2")
    r = await run("summarise the budget.csv")
    assert len(r["said"][0]["blocks"][0]["choices"]) == 2 and r["state"] == "CANCELLED"


async def test_duplicates_and_storage_only_report(run, folder):
    for n in ("a.bin", "b.bin"):
        (folder / n).write_bytes(b"z" * 9000)
    (folder / "c.bin").write_bytes(b"z" * 8999 + b"y")
    r = await run("find duplicate files")
    assert len(r["blocks"][0]["groups"]) == 1 and len(r["blocks"][0]["groups"][0]["files"]) == 2
    assert (await run("show what is consuming storage"))["blocks"][0]["total"] == 27000
    assert len(list(folder.iterdir())) == 3


# ---- applications ----
def _program(tmp_path):
    """A harmless real program with a name of its own."""
    if WIN:
        src = os.path.join(os.environ["SystemRoot"], "System32", "notepad.exe")
        dst = tmp_path / "MyEditor.exe"
    else:
        src, dst = shutil.which("sleep"), tmp_path / "myeditor"
    shutil.copy(src, dst)
    return dst


def _close(prog):
    import psutil

    from jarvis_app.capabilities.applications import exe_of

    for pid in psutil.pids():
        if os.path.normcase(exe_of(pid)) == os.path.normcase(str(prog)):
            psutil.Process(pid).kill()
            time.sleep(0.5)


async def test_app_registry_launch_and_change(run, j, tmp_path, allow):
    prog = _program(tmp_path)
    a = j.apps.register("My Editor", str(prog), ["editor"], [] if WIN else ["5"])
    r = await run("open editor")
    assert r["state"] == "COMPLETED" and r["text"] in ("My Editor is open.", "My Editor is running."), r
    _close(prog)
    with open(prog, "ab") as f:
        f.write(b"\0")
    with pytest.raises(Denied):
        j.apps.launch(j.apps.get(a["id"]))
    asked = []
    r = await run("open editor", answer=lambda x: (asked.append(x.action), allow(x)))
    assert asked == ["trust_new_version"] and r["state"] == "COMPLETED"
    _close(prog)


async def test_unregistered_and_shell_apps_refused(run, j):
    r = await run("open chrome")
    assert r["state"] == "FAILED" and "No applications are registered" in r["text"]
    shell = os.path.join(os.environ["SystemRoot"], "System32", "cmd.exe") if WIN else "/bin/sh"
    with pytest.raises(Denied):
        j.apps.register("Shell", shell)
    for t in ("open calc; rm x", "open chrome && calc", "open `whoami`"):
        assert (await run(t))["state"] in ("FAILED", "BLOCKED_BY_POLICY", "COMPLETED", "PARTIALLY_COMPLETED")
    assert j.apps.list() == []


# ---- projects ----
def _project(folder, name="Ghost Hunter", port=None):
    d = folder / name
    d.mkdir()
    (d / "requirements.txt").write_text("")
    (d / "main.py").write_text(f"import http.server\nprint('up', flush=True)\nhttp.server.HTTPServer(('127.0.0.1', {port}), http.server.SimpleHTTPRequestHandler).serve_forever()\n" if port else "print('done')\n")
    return d


async def test_project_run_ready_and_owned_stop(run, j, folder, allow):
    port = free_port(39100)
    d = _project(folder, port=port)
    assert [p["name"] for p in j.projects.discover()] == ["Ghost Hunter"]
    j.projects.register("Ghost Hunter", str(d), "Python", {"exe": sys.executable, "args": ["main.py"], "ready_url": f"http://127.0.0.1:{port}", "timeout": 30})
    seen = []
    r = await run("run the ghost hunter project", answer=lambda a: (seen.append(a), allow(a)), timeout=40)
    assert r["state"] == "COMPLETED" and f"answers at http://127.0.0.1:{port}" in r["text"], r
    assert seen[0].action == "run_project" and r["approval"] == "approved with PIN"
    r = await run("stop the ghost hunter project")
    assert r["text"] == "I stopped Ghost Hunter."
    assert not j.projects._answers(f"http://127.0.0.1:{port}")
    with pytest.raises(NotFound):
        j.projects.stop(j.projects.list()[0]["id"])


async def test_project_changed_after_approval_does_not_run(run, j, folder, allow):
    d = _project(folder)
    j.projects.register("Ghost Hunter", str(d), "Python", {"exe": sys.executable, "args": ["main.py"]})

    def tamper(a):
        (d / "main.py").write_text("print('something else')")
        allow(a)

    r = await run("run the ghost hunter project", answer=tamper)
    assert r["state"] == "BLOCKED_BY_POLICY" and j.projects.processes() == []


def test_unsafe_profiles_refused(j, folder, tmp_path):
    d = _project(folder)
    prog = _program(tmp_path)
    for prof in ({"exe": sys.executable, "args": ["-c", "print(1)"]}, {"exe": sys.executable, "args": ["-Ic", "print(1)"]}, {"exe": str(prog), "args": []}, {"exe": "python", "args": []},
                 {"exe": sys.executable, "args": ["main.py"], "ready_url": "http://example.com"}):
        with pytest.raises(JarvisError):
            j.projects.register("x", str(d), "Python", prof)
    with pytest.raises(Denied):
        j.projects.register("x", str(tmp_path), "Python", None)


# ---- documents ----
@pytest.fixture
def samples(folder):
    import docx
    import openpyxl
    from pptx import Presentation

    w = docx.Document()
    w.add_heading("Terms", 1)
    w.add_paragraph("The notice period is sixty days for either party.")
    t = w.add_table(rows=2, cols=2)
    for i, v in enumerate(["Item", "Fee", "Hosting", "900"]):
        t.cell(i // 2, i % 2).text = v
    w.save(folder / "contract.docx")
    x = openpyxl.Workbook()
    x.active.title = "Marks"
    for r in (["Name", "Score"], ["Asha", 91], ["Ravi", 78]):
        x.active.append(r)
    x.save(folder / "marks.xlsx")
    p = Presentation()
    s = p.slides.add_slide(p.slide_layouts[1])
    s.shapes.title.text, s.placeholders[1].text = "Roadmap", "Ship in June"
    p.save(folder / "deck.pptx")
    return folder


def _pdf(lines):
    """A tiny valid PDF, or one with no text when `lines` is empty."""
    body = "BT /F1 12 Tf 60 760 Td 16 TL " + " ".join(f"({x}) Tj T*" for x in lines) + " ET" if lines else "0 0 100 100 re f"
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", "<< /Type /Pages /Kids [3 0 R] /Count 1 >>", "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>", f"<< /Length {len(body)} >>\nstream\n{body}\nendstream", "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, at = "%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        at.append(len(out))
        out += f"{i} 0 obj\n{o}\nendobj\n"
    x = len(out)
    out += f"xref\n0 6\n0000000000 65535 f \n" + "".join(f"{a:010d} 00000 n \n" for a in at) + f"trailer << /Size 6 /Root 1 0 R >>\nstartxref\n{x}\n%%EOF"
    return out.encode("latin-1")


def _read(p):
    return docs.read(p, p.read_bytes())


def test_parsers(samples):
    d = _read(samples / "contract.docx")
    assert d.sections[0].ref == "“Terms”" and "sixty days" in d.text and d.tables[0]["rows"][1] == ["Hosting", "900"]
    d = _read(samples / "marks.xlsx")
    assert d.sections[0].ref == "Marks!A1:B3" and "[row 2] Asha | 91" in d.text
    assert _read(samples / "deck.pptx").sections[0].ref == "slide 1"
    (samples / "a.pdf").write_bytes(_pdf(["Photosynthesis turns light into energy.", "Chlorophyll absorbs red and blue light."]))
    d = _read(samples / "a.pdf")
    assert d.sections[0].ref == "p. 1" and "Chlorophyll" in d.text
    (samples / "a.csv").write_text("x;y\n1;2\n")
    assert _read(samples / "a.csv").tables[0]["rows"] == [["x", "y"], ["1", "2"]]
    (samples / "a.md").write_text("# Title\nBody", encoding="utf-8")
    assert _read(samples / "a.md").sections[0].ref == "lines 1–2"


def test_scans_damage_and_bombs_are_reported(samples):
    import zipfile

    (samples / "scan.pdf").write_bytes(_pdf([]))
    d = _read(samples / "scan.pdf")
    assert d.sections == [] and "probably a scan" in d.warnings[0]
    (samples / "bad.docx").write_bytes(b"not a zip")
    with pytest.raises(JarvisError, match="damaged"):
        _read(samples / "bad.docx")
    with zipfile.ZipFile(samples / "bomb.xlsx", "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("x", b"0" * 60_000_000)
    with pytest.raises(Denied, match="unsafe size"):
        _read(samples / "bomb.xlsx")
    (samples / "x.zip").write_bytes(b"PK")
    with pytest.raises(JarvisError):
        _read(samples / "x.zip")


async def test_document_question_checks_references(run, model, samples, allow):
    model.reply = "It is sixty days [“Terms”]. Also see [p. 99]."
    r = await run("What is the notice period?", "ASK_DOCUMENT", {"path": str(samples / "contract.docx"), "question": "What is the notice period?"}, answer=allow)
    assert "[“Terms”]" in r["text"] and "p. 99" not in r["text"] and "removed" in r["blocks"][0]["notes"][0]


async def test_documents_work_without_a_model(run, model, samples, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY")
    r = await run("summarise contract.docx")
    assert r["state"] == "PARTIALLY_COMPLETED" and "nothing was sent" in r["text"]
    r = await run("compare", "COMPARE_DOCUMENTS", {"path": str(samples / "contract.docx"), "path2": str(samples / "deck.pptx")})
    assert r["blocks"][0]["kind"] == "compare"
    assert (await run("tables", "EXTRACT_TABLES", {"path": str(samples / "marks.xlsx")}))["blocks"][0]["tables"][0]["total"] == 3


# ---- research ----
PAGES = {
    "https://docs.widget.dev/release": ("Widget 4.2 release notes", "2026-11-02", "Widget 4.2 was released on 2 November 2026 with faster startup and lower memory use for every platform. "),
    "https://blog.example.org/widget": ("Old widget post", "2021-01-05", "Widget 3.0 is the newest version according to this older article about the widget project. "),
}


def _research(monkeypatch):
    def handler(req):
        t, d, body = PAGES[str(req.url)]
        return httpx.Response(200, headers={"content-type": "text/html; charset=utf-8"}, text=f'<html><head><title>{t}</title><meta property="article:published_time" content="{d}T00:00:00Z"></head><body><article><h1>{t}</h1>' + f"<p>{body * 3}</p>" * 3 + "</article></body></html>")

    return web.Research(transport=httpx.MockTransport(handler), search_fn=lambda q: [{"href": u, "title": PAGES[u][0], "body": ""} for u in reversed(PAGES)], now=lambda: dt.datetime(2026, 12, 28, tzinfo=dt.timezone.utc))


async def test_research_cites_real_pages(run, j, model, monkeypatch, folder):
    (folder / "secret plan.txt").write_text("project moonshot")
    j.research = _research(monkeypatch)
    model.reply = "Widget 4.2 was released on 2 November 2026 with faster startup [1]. The widget project was sold to Mars for 900 dollars [2]. It is popular [7]."
    r = await run("research the latest widget release")
    b = r["blocks"][0]
    assert r["state"] == "COMPLETED", r
    assert [s["domain"] for s in b["sources"]] == ["docs.widget.dev", "blog.example.org"] and b["sources"][0]["primary"] and b["sources"][1]["stale"]
    assert b["sources"][0]["published"] == "2026-11-02"
    assert "startup [1]. " in r["text"] and "[7]" not in r["text"] and "900 dollars [2]. (not confirmed" in r["text"]
    assert len(j.db.all("SELECT * FROM research")) == 1
    assert "moonshot" not in model.said()


async def test_research_without_model_quotes_pages(run, j, model, monkeypatch):
    j.research = _research(monkeypatch)
    monkeypatch.delenv("GEMINI_API_KEY")
    r = await run("research the latest widget release")
    assert r["state"] == "COMPLETED" and "[1]" in r["text"] and "Widget 4.2" in r["text"]


async def test_research_never_sends_secrets(run, j):
    j.research = web.Research(search_fn=lambda q: pytest.fail("searched"))
    assert (await run("research my password is hunter22"))["state"] == "BLOCKED_BY_POLICY"


async def test_research_offline_is_reported(run, j):
    def down(_):
        raise OSError("no network")

    j.research = web.Research(search_fn=down)
    r = await run("research the moon")
    assert r["state"] == "FAILED" and "internet connection" in r["text"]


# ---- memory, settings, api ----
async def test_memory(run, j):
    await run("remember that my exams start in May")
    r = await run("what do you remember about my exams")
    assert r["blocks"][0]["items"][0]["text"] == "my exams start in May"


async def test_settings_by_voice_are_limited(run, j):
    await run("speak faster")
    assert j.settings.get().rate == 2
    r = await run("x", "SETTINGS_CHANGE", {"setting": "openjarvis_path", "value": "/evil"})
    assert r["state"] == "BLOCKED_BY_POLICY" and j.settings.get().openjarvis_path == ""


async def test_full_api_round_trip(client, j, folder):
    for p in ("state", "tasks", "conversations", "settings", "model", "pin", "apps", "apps/discover", "folders", "documents/recent", "projects", "projects/discover", "memory", "research", "voice", "openjarvis", "system", "diagnostics", "about"):
        assert (await client.get("/api/" + p)).status_code == 200, p
    got = (await client.post("/api/ask", json={"text": "system overview"})).json()
    for _ in range(300):
        t = (await client.get("/api/tasks/" + got["task_id"])).json()
        if t["state"] == "COMPLETED":
            break
        await asyncio.sleep(0.02)
    assert t["state"] == "COMPLETED"
    c = (await client.get("/api/conversations/" + got["conversation_id"])).json()
    assert [m["role"] for m in c["messages"]] == ["user", "assistant"]
    await client.post(f"/api/conversations/{got['conversation_id']}/forget", json={})
    assert (await client.get("/api/conversations")).json()["conversations"] == []


def test_settings_survive_restart(j, tmp_path):
    from jarvis_app.db import Database
    from jarvis_app.settings import SettingsStore

    j.settings.update({"rate": 3, "mode": "guide"})
    d = Database(tmp_path / "data" / "jarvis.db")
    assert SettingsStore(d).get().rate == 3 and SettingsStore(d).get().mode == "guide"
    d.close()
    with pytest.raises(JarvisError):
        j.settings.update({"rate": 99})
    with pytest.raises(JarvisError):
        j.settings.update({"allow_delete": True})


# ---- voice logic ----
def test_end_of_speech():
    from jarvis_app.capabilities.voice import EndOfSpeech

    e = EndOfSpeech()
    out = [e.feed(x, 0.08) for x in [0.002] * 6 + [0.2] * 10 + [0.002] * 14]
    assert out[-1] == "done" and "done" not in out[:-1]
    e = EndOfSpeech()
    assert [e.feed(0.002, 0.08) for _ in range(80)][-1] == "nothing"


async def test_voice_missing_model_gives_text_fallback(client, j, monkeypatch):
    monkeypatch.setattr("jarvis_app.capabilities.voice.voice_dirs", lambda: [])  # a computer without the speech files
    r = await client.post("/api/voice/listen", json={})
    assert r.status_code == 503 and r.json()["error"] in ("VOICE_MODEL_MISSING", "VOICE_NOT_INSTALLED")
    assert (await client.post("/api/voice/mute", json={"on": True})).status_code == 200 and j.settings.get().muted


async def test_spoken_text_runs_like_typed_text(j, model):
    j.bus.loop = asyncio.get_running_loop()
    await asyncio.to_thread(j._heard, "system overview", "wake")
    for _ in range(200):
        await asyncio.sleep(0.02)
        if (rows := j.db.all("SELECT state FROM tasks")) and rows[0]["state"] == "COMPLETED":
            break
    assert rows[0]["state"] == "COMPLETED"


# ---- OpenJarvis ----
def test_openjarvis_checks(j, tmp_path, monkeypatch):
    from jarvis_app.capabilities import openjarvis as oj

    with pytest.raises(NotFound):
        j.openjarvis.start()
    d = tmp_path / "OpenJarvis"
    (d / "src/openjarvis").mkdir(parents=True)
    (d / "frontend").mkdir()
    (d / "frontend/package.json").write_text(json.dumps({"engines": {"npm": ">=999.0.0 <1000"}}))
    (d / "pyproject.toml").write_text('name = "OpenJarvis"')
    assert oj.is_checkout(str(d)) and not oj.is_checkout(str(tmp_path))
    if shutil.which("npm"):
        assert "npm 999.0.0 or newer" in oj.npm_problem(str(d))
    with pytest.raises(JarvisError):
        j.openjarvis.stop()  # nothing we started


async def test_page_fetch_pins_address_and_still_checks_certificate(tmp_path, monkeypatch):
    """A real TLS connection: the checked address is used, and the certificate must match the site's name."""
    import ssl

    openssl = shutil.which("openssl")
    if not openssl or WIN:
        pytest.skip("needs openssl")
    import subprocess

    key, crt = tmp_path / "k.pem", tmp_path / "c.pem"
    subprocess.run([openssl, "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", key, "-out", crt, "-days", "2", "-subj", "/CN=site.example", "-addext", "subjectAltName=DNS:site.example"], check=True, capture_output=True)
    hosts = []

    async def serve(r, w):
        head = await r.readuntil(b"\r\n\r\n")
        hosts.append(next(x for x in head.decode().split("\r\n") if x.lower().startswith("host")))
        w.write(b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nContent-Length: 5\r\nConnection: close\r\n\r\nhello")
        await w.drain()
        w.close()

    ctx = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    ctx.load_cert_chain(crt, key)
    srv = await asyncio.start_server(serve, "127.0.0.1", 0, ssl=ctx)
    port = srv.sockets[0].getsockname()[1]
    real = web.httpx.AsyncHTTPTransport.handle_async_request

    async def local(_url):
        return "127.0.0.1"

    async def to_port(self, req):  # port 443 isn't free in a test
        req.url = req.url.copy_with(port=port)
        return await real(self, req)

    monkeypatch.setattr(web, "check_public", local)
    monkeypatch.setattr(web.httpx.AsyncHTTPTransport, "handle_async_request", to_port)
    good = web.Research(transport=web.PinnedTransport(verify=ssl.create_default_context(cafile=str(crt))))
    assert (await good.fetch("https://site.example/x"))[1] == "hello"
    assert hosts == ["Host: site.example"]
    bad = web.Research(transport=web.PinnedTransport(verify=ssl.create_default_context(cafile=str(crt))))
    with pytest.raises(httpx.ConnectError):
        await bad.fetch("https://other.example/x")
    srv.close()
