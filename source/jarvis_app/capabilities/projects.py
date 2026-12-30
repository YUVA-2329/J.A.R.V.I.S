"""Project discovery and running through reviewed, fixed profiles."""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sqlite3
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import psutil

from ..db import Database, new_id
from ..errors import Denied, JarvisError, NotFound
from ..paths import data_dir
from ..security.containment import Roots, inside
from ..settings import is_loopback
from .applications import blocked_as, exe_of, match, sha256

MARKERS = [("package.json", "Node.js"), ("pyproject.toml", "Python"), ("requirements.txt", "Python"), ("manage.py", "Python"), ("setup.py", "Python"),
           ("pom.xml", "Java"), ("build.gradle", "Java"), ("build.gradle.kts", "Java"), ("CMakeLists.txt", "C/C++"), ("Makefile", "C/C++"),
           ("*.sln", ".NET"), ("*.csproj", ".NET"), ("index.html", "Web"), ("main.py", "Python"), ("app.py", "Python")]
RUNTIMES = {"python", "pythonw", "node", "java", "dotnet"}
# Python modules that run text given on the command line, or open a console
CODE_MODULES = {"timeit", "pdb", "code", "codeop", "profile", "cprofile", "trace", "runpy", "idlelib", "pip", "ensurepip", "venv", "zipapp", "pty", "bdb", "cmd", "ptpython", "ipython", "jupyter", "plumbum"}
BASE_ENV = ["PATH", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "TEMP", "TMP", "USERPROFILE", "HOMEDRIVE", "HOMEPATH", "HOME", "APPDATA", "LOCALAPPDATA",
            "PROGRAMFILES", "PROGRAMDATA", "PATHEXT", "COMSPEC", "NUMBER_OF_PROCESSORS", "LANG"]


def _kind(name: str) -> str | None:
    for pat, kind in MARKERS:
        if name == pat or (pat[0] == "*" and name.endswith(pat[1:])):
            return kind
    return None


def runtime_name(path: str) -> str:
    return re.sub(r"[\d.]+$", "", Path(path).name.lower().removesuffix(".exe"))


def runs_inline_code(name: str, args: list[str]) -> bool:
    """Would these arguments make the runtime run code written in them, instead of a file in the project?"""
    i = 0
    if name in ("python", "pythonw"):
        while i < len(args) and args[i].startswith("-"):
            a = args[i]
            if a == "-":
                return True
            if not a.startswith("--"):
                for n, ch in enumerate(a[1:], 1):
                    if ch == "c":
                        return True
                    if ch == "m":
                        mod = a[n + 1:] or (args[i + 1] if i + 1 < len(args) else "")
                        return mod.split(".")[0].lower() in CODE_MODULES or not re.fullmatch(r"[\w.]+", mod)
                    if ch in "WX":
                        i += 0 if a[n + 1:] else 1
                        break
            elif a == "--check-hash-based-pycs":
                i += 1
            i += 1
        return not args  # with nothing to run, Python opens a console
    if name == "node":
        while i < len(args) and args[i].startswith("-"):
            a = args[i]
            if a in ("-r", "--require", "--import", "--loader", "--experimental-loader"):  # these take a file
                i += 1
                if i >= len(args) or args[i].startswith(("-", "data:")):
                    return True
            elif not re.fullmatch(r"--(?:enable-source-maps|watch|watch-preserve-output|no-warnings|no-deprecation|trace-warnings|trace-deprecation|trace-uncaught|preserve-symlinks|preserve-symlinks-main|inspect|inspect-brk|expose-gc|experimental-(?:strip-types|transform-types|vm-modules|sqlite|default-type=module)"
                                  r"|(?:max-old-space-size|stack-size|port|inspect|inspect-brk|env-file|env-file-if-exists|title|conditions|watch-path|unhandled-rejections|dns-result-order)=[^,;]*|(?:require|import)=(?!data:).+)", a):
                return True  # any other option could carry code, so it isn't accepted
            i += 1
        return i >= len(args) or args[i].startswith("data:")
    if name == "dotnet":
        return not args or not (args[0] in ("run", "watch") or args[0].lower().endswith(".dll"))
    return (not args or any(re.match(r"-XX:(?:On|Flags|VMOptions)", a) or a.startswith("@") for a in args)) if name == "java" else False


_CODE_FILES = {".py", ".pyw", ".js", ".mjs", ".cjs", ".ts", ".mts", ".jar", ".dll", ".exe", ".csproj", ".fsproj", ".sln", ".class", ".java", ".cs", ".sh", ".bat", ".cmd", ".ps1"}


def outside_code(args: list[str], project: Path, exe: str) -> str:
    """The first argument that names a code file outside the project, or ''. The runtime's own npm is allowed."""
    for a in args:
        for part in {a, a.split("=", 1)[-1]}:
            f = Path(os.path.realpath(project / part))
            if f.suffix.lower() in _CODE_FILES and f.is_file() and not inside(f, project) and not (f.name in ("npm-cli.js", "npx-cli.js") and inside(f, Path(os.path.realpath(exe)).parent.parent)):
                return a
    return ""


def _which(name: str) -> str:
    p = shutil.which(name) or ""
    return "" if "windowsapps" in p.lower() else (os.path.abspath(p) if p else "")


class Projects:
    def __init__(self, db: Database, roots: Roots):
        self._db, self.roots = db, roots
        self._live: dict[str, subprocess.Popen] = {}

    # ---- registry ----
    def list(self) -> list[dict]:
        rows = self._db.all("SELECT * FROM projects ORDER BY name COLLATE NOCASE")
        running = {p["project_id"]: p for p in self.processes() if p["state"] == "running"}
        for r in rows:
            r["profile"] = json.loads(r["profile"]) if r["profile"] else None
            r["running"] = running.get(r["id"])
            r["exists"] = os.path.isdir(r["path"])
        return rows

    def get(self, pid: str) -> dict:
        p = next((p for p in self.list() if p["id"] == pid), None)
        if not p:
            raise NotFound("That project isn't registered.")
        return p

    def find(self, name: str, intent: str) -> dict:
        rows = self.list()
        if not rows:
            raise NotFound("No projects are registered yet. Add them in Projects.")
        return match(name, rows, "project", intent, "project_id")

    def discover(self, cancelled=lambda: False) -> list[dict]:
        found: dict[str, dict] = {}
        for e in self.roots.walk(cancelled=cancelled):
            kind = _kind(e.name)
            if not kind:
                continue
            d = os.path.dirname(e.path)
            cur = found.setdefault(d, {"path": d, "name": os.path.basename(d), "kind": kind, "markers": []})
            cur["markers"].append(e.name)
        order = [k for _, k in MARKERS]
        have = {p["path"] for p in self.list()}
        out = []
        for d in sorted(found, key=len):
            if d in have or any(inside(Path(d), Path(o["path"])) for o in out):
                continue
            f = found[d]
            f["kind"] = min((_kind(m) for m in f["markers"]), key=order.index)
            out.append(f)
        return sorted(out, key=lambda x: x["name"].lower())

    def suggest(self, raw: str) -> dict | None:
        """A starting profile for the user to review. Reads files, runs nothing."""
        d = self.roots.resolve(raw, want="dir")
        prof = {"exe": "", "args": [], "env": [], "timeout": 60, "ready_url": "", "prerequisites": ""}
        pkg = d / "package.json"
        if pkg.is_file():
            try:
                scripts = json.loads(pkg.read_text("utf-8")).get("scripts", {})
            except (ValueError, OSError, AttributeError):
                scripts = {}
            node = _which("node")
            script = next((s for s in ("dev", "start", "serve") if s in scripts), None)
            # npm.cmd is a batch file, so call npm's own program through node instead.
            cli = next((c for c in (Path(node).parent / "node_modules/npm/bin/npm-cli.js", Path(node).parent.parent / "lib/node_modules/npm/bin/npm-cli.js") if node and c.is_file()), None)
            if node and script and cli:
                ready = "http://127.0.0.1:5173" if "vite" in str(scripts[script]) else "http://127.0.0.1:3000"
                return {**prof, "exe": node, "args": [str(cli), "run", script], "ready_url": ready,
                        "prerequisites": "" if (d / "node_modules").is_dir() else "Run npm install in this folder first."}
        venv = next((p for p in (d / ".venv/Scripts/python.exe", d / "venv/Scripts/python.exe", d / ".venv/bin/python", d / "venv/bin/python") if p.is_file()), None)
        py = str(venv) if venv else (_which("python") or _which("python3"))
        for name, args, ready in (("manage.py", ["manage.py", "runserver", "127.0.0.1:8001", "--noreload"], "http://127.0.0.1:8001"), ("main.py", ["main.py"], ""), ("app.py", ["app.py"], "")):
            if (d / name).is_file() and py:
                return {**prof, "exe": py, "args": args, "ready_url": ready, "prerequisites": "" if venv else "Uses the Python on your PATH. Its packages must already be installed."}
        proj = next(iter(sorted(d.glob("*.csproj"))), None)
        if proj and _which("dotnet"):
            return {**prof, "exe": _which("dotnet"), "args": ["run", "--project", proj.name]}
        jar = next(iter(sorted([*d.glob("target/*.jar"), *d.glob("build/libs/*.jar")])), None)
        if jar and _which("java"):
            return {**prof, "exe": _which("java"), "args": ["-jar", str(jar.relative_to(d))]}
        if (d / "index.html").is_file() and py:
            return {**prof, "exe": py, "args": ["-m", "http.server", "8090", "--bind", "127.0.0.1"], "ready_url": "http://127.0.0.1:8090"}
        return None

    def check_profile(self, project_dir: Path, prof: dict) -> dict:
        exe = os.path.abspath(str(prof.get("exe", "")).strip()) if prof.get("exe") else ""
        if not exe or not os.path.isabs(str(prof["exe"]).strip()) or not os.path.isfile(exe):
            raise JarvisError("Pick the program that runs this project.")
        name = runtime_name(exe)
        own = inside(Path(os.path.realpath(exe)), project_dir)
        is_really = blocked_as(exe)
        if is_really - RUNTIMES - {"py"}:
            raise Denied("Command shells and system tools can't run a project, whatever the file is called.", "POLICY_EXECUTION_DENIED")
        if name not in RUNTIMES and is_really & RUNTIMES:
            name = next(iter(is_really & RUNTIMES))  # a renamed Python or Node.js follows their rules
        if name not in RUNTIMES and not own:
            raise Denied("Projects can only run with Python, Node.js, Java, .NET or a program inside the project folder.")
        if sys.platform == "win32" and not exe.lower().endswith(".exe"):
            raise Denied("Batch and script launchers aren't supported. Use the program itself.")
        args = [str(a) for a in prof.get("args", [])]
        if len(args) > 40 or any(len(a) > 1000 or "\x00" in a for a in args):
            raise JarvisError("Those arguments are too long.")
        if runs_inline_code(name, args):
            raise Denied("Code written in the arguments, consoles and unknown runtime options aren't allowed in a project.")
        if away := outside_code(args, project_dir, exe):
            raise Denied(f"{away} is outside the project folder. A project can only run its own code.")
        ready = str(prof.get("ready_url", "")).strip()
        if ready and not (ready.startswith("http://") and is_loopback(ready)):
            raise JarvisError("The ready address must be on this computer, such as http://127.0.0.1:3000")
        env = [e for e in prof.get("env", []) if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,60}", str(e))][:20]
        try:
            timeout = min(600, max(5, int(prof.get("timeout", 60))))
        except (TypeError, ValueError):
            raise JarvisError("Timeout must be a number of seconds.")
        # A venv's python is a link on some systems, so keep the path as given but fingerprint the bytes.
        return {"exe": exe, "exe_sha256": sha256(exe), "args": args, "env": env, "timeout": timeout, "ready_url": ready, "prerequisites": str(prof.get("prerequisites", ""))[:300]}

    def register(self, name: str, raw: str, kind: str, profile: dict | None) -> dict:
        d = self.roots.resolve(raw, want="dir")
        if not name.strip():
            raise JarvisError("Give the project a name.")
        prof = self.check_profile(d, profile) if profile and profile.get("exe") else None
        old = self._db.one("SELECT id FROM projects WHERE path=?", str(d))
        if old:
            self._db.run("UPDATE projects SET name=?, profile=? WHERE id=?", name.strip()[:80], json.dumps(prof) if prof else None, old["id"])
            pid = old["id"]
        else:
            pid = new_id()
            self._db.insert("projects", id=pid, name=name.strip()[:80], path=str(d), kind=kind[:30], profile=json.dumps(prof) if prof else None, created=time.time())
        self._db.audit("project_registered", str(d))
        return self.get(pid)

    def unregister(self, pid: str) -> None:
        """Forget the registration. The project folder is untouched."""
        if self.get(pid)["running"]:
            raise JarvisError("Stop the project first.")
        self._db.run("DELETE FROM projects WHERE id=?", pid)

    # ---- running ----
    def run_details(self, pid: str) -> dict:
        """Everything a run depends on, recomputed from disk each time."""
        p = self.get(pid)
        if not p["profile"]:
            raise JarvisError(f"{p['name']} has no run profile yet. Review one in Projects.")
        d = self.roots.resolve(p["path"], want="dir")
        prof = p["profile"]
        if not os.path.isfile(prof["exe"]):
            raise NotFound(f"{prof['exe']} is missing. Review the project's profile.")
        watched = {}
        for n in ["package.json", *[a for a in prof["args"] if not os.path.isabs(a)]]:
            f = d / n
            if f.is_file() and inside(Path(os.path.realpath(f)), d):
                watched[n] = hashlib.sha256(f.read_bytes()).hexdigest()
        return {"project": pid, "exe": prof["exe"], "exe_sha256": sha256(prof["exe"]), "reviewed_sha256": prof["exe_sha256"], "args": prof["args"],
                "cwd": str(d), "env": prof["env"], "files": watched}

    def start(self, pid: str) -> dict:
        p, det = self.get(pid), self.run_details(pid)
        if p["running"]:
            raise JarvisError(f"{p['name']} is already running.")
        if det["exe_sha256"] != det["reviewed_sha256"]:
            raise Denied(f"The program that runs {p['name']} changed since you reviewed it. Review its profile again.")
        prof = p["profile"]
        if prof["ready_url"] and self._answers(prof["ready_url"]):
            raise JarvisError(f"Something else is already using {prof['ready_url']}. Stop it or change the port.")
        env = {k: v for k, v in os.environ.items() if k.upper() in BASE_ENV or k in prof["env"]}
        env.update(PYTHONUNBUFFERED="1", BROWSER="none")
        rid = new_id()
        log = data_dir() / "logs" / f"project-{pid[:12]}.log"  # one per project, started afresh each run
        kw = {"creationflags": subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP} if sys.platform == "win32" else {"start_new_session": True}
        with open(log, "wb") as out:
            try:
                proc = subprocess.Popen([det["exe"], *det["args"]], cwd=det["cwd"], env=env, shell=False, close_fds=True, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, **kw)
            except OSError as e:
                raise JarvisError(f"Your computer couldn't start {p['name']}: {e.strerror}.") from e
        self._live[rid] = proc
        ps = psutil.Process(proc.pid)
        self._db.insert("processes", id=rid, project_id=pid, label=p["name"], pid=proc.pid, create_time=ps.create_time(), exe=exe_of(proc.pid), url=prof["ready_url"], log=str(log), state="running", created=time.time())
        self._db.audit("project_started", f"{p['name']} pid={proc.pid}")
        return {"id": rid, "pid": proc.pid, "url": prof["ready_url"], "timeout": prof["timeout"]}

    @staticmethod
    def _answers(url: str) -> bool:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            opener.open(url, timeout=1.5).close()
            return True
        except urllib.error.HTTPError:
            return True
        except (OSError, ValueError):
            return False

    def wait_ready(self, run: dict, cancelled=lambda: False) -> str:
        """'ready', 'running' (no address to check), 'exited', 'timeout' or 'cancelled'."""
        proc, end = self._live[run["id"]], time.monotonic() + run["timeout"]
        settle = time.monotonic() + 2
        while time.monotonic() < end:
            if cancelled():
                return "cancelled"
            if proc.poll() is not None:
                self._refresh()
                return "finished" if proc.returncode == 0 and not run["url"] else "exited"
            if run["url"]:
                if self._answers(run["url"]):
                    self._note_children(run["id"])
                    return "ready"
            elif time.monotonic() > settle:
                self._note_children(run["id"])
                return "running"
            time.sleep(0.25)
        return "timeout"

    def _note_children(self, rid: str) -> None:
        if ps := self._owned(self._db.one("SELECT * FROM processes WHERE id=?", rid)):
            try:
                kids = [[c.pid, c.create_time()] for c in ps.children(recursive=True)]
                self._db.run("UPDATE processes SET children=? WHERE id=?", json.dumps(kids), rid)
            except psutil.Error:
                pass

    @staticmethod
    def _same(pid: int, created: float) -> psutil.Process | None:
        try:
            p = psutil.Process(pid)
            if abs(p.create_time() - created) < 0.05 and p.status() != psutil.STATUS_ZOMBIE:
                return p
        except psutil.Error:
            pass
        return None

    def _owned(self, row: dict | None) -> psutil.Process | None:
        """The process only if PID, start time and program all still match our record."""
        if not row:
            return None
        p = self._same(row["pid"], row["create_time"])
        return p if p and row["exe"] and os.path.normcase(exe_of(p.pid)) == os.path.normcase(row["exe"]) else None

    def _refresh(self) -> None:
        for proc in self._live.values():
            proc.poll()
        for row in self._db.all("SELECT * FROM processes WHERE state='running'"):
            if not self._owned(row):
                self._db.run("UPDATE processes SET state='exited' WHERE id=?", row["id"])
                if not any(self._same(p, c) for p, c in json.loads(row["children"])):  # a helper may still be writing
                    self._tidy(row["log"])

    def tidy_old(self) -> None:
        """At the next start, for anything that was still running when JARVIS closed."""
        try:
            self._tidy_old()
        except (sqlite3.Error, OSError, ValueError):
            pass  # JARVIS is closing, so the next start does it

    def _tidy_old(self) -> None:
        self._refresh()
        busy = {r["log"] for r in self._db.all("SELECT log FROM processes WHERE state='running'")}
        for r in self._db.all("SELECT DISTINCT log FROM processes ORDER BY created DESC LIMIT 60"):
            if r["log"] and r["log"] not in busy:
                self._tidy(r["log"])

    @staticmethod
    def _tidy(log: str) -> None:
        """Once a project has ended, keep only the end of its output, with secrets removed."""
        from ..security.redact import redact

        note = "[Kept by JARVIS after the project ended, with recognised secrets removed]\n"
        try:
            with open(log, "rb") as f:
                f.seek(0, 2)
                f.seek(max(0, f.tell() - 1_000_000))
                text = redact(f.read().decode("utf-8", "replace").replace("\r\n", "\n"))
            with open(log, "w", encoding="utf-8", newline="\n") as f:
                f.write(note + text.replace(note, "").replace("\x00", ""))
        except OSError:
            pass

    def processes(self) -> list[dict]:
        self._refresh()
        return self._db.all("SELECT id,project_id,label,pid,url,state,created FROM processes ORDER BY created DESC LIMIT 30")

    def stop(self, project_id: str) -> str:
        row = self._db.one("SELECT * FROM processes WHERE project_id=? AND state='running' ORDER BY created DESC", project_id)
        root = self._owned(row)
        if not root:
            self._refresh()
            raise NotFound("JARVIS didn't start that, or it has already stopped.")
        targets = {root.pid: root}
        try:
            targets.update({c.pid: c for c in root.children(recursive=True)})
        except psutil.Error:
            pass
        for pid, created in json.loads(row["children"]):
            if c := self._same(pid, created):
                targets[pid] = c
        for p in targets.values():
            try:
                p.terminate()
            except psutil.Error:
                pass
        _, alive = psutil.wait_procs(list(targets.values()), timeout=5)
        for p in alive:
            try:
                p.kill()
            except psutil.Error:
                pass
        psutil.wait_procs(alive, timeout=3)
        self._refresh()
        if self._owned(row):
            raise JarvisError(f"{row['label']} didn't stop.")
        self._db.run("UPDATE processes SET state='stopped' WHERE id=?", row["id"])
        self._tidy(row["log"])
        self._db.audit("project_stopped", f"{row['label']} pid={row['pid']}")
        return row["label"]

    def log_tail(self, run_id: str) -> str:
        from ..security.redact import redact

        row = self._db.one("SELECT log FROM processes WHERE id=?", run_id)
        if not row:
            raise NotFound("That run doesn't exist.")
        try:
            with open(row["log"], "rb") as f:
                f.seek(0, 2)
                f.seek(max(0, f.tell() - 12000))
                return redact(f.read().decode("utf-8", "replace"))
        except OSError:
            return ""


def free_port(start: int) -> int:
    for port in range(start, start + 60):
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    raise JarvisError("No free local port was found.")
