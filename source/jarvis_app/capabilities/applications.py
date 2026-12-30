"""Registry of applications the user has verified. Only these can be launched."""
from __future__ import annotations

import difflib
import functools
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path

import psutil

from ..db import Database, new_id
from ..errors import Denied, JarvisError, NeedsClarification, NotFound

# Shells, script hosts and system tools that could run arbitrary commands.
BLOCKED = {"cmd", "powershell", "powershell_ise", "pwsh", "wt", "windowsterminal", "conhost", "openconsole", "bash", "sh", "zsh", "dash", "wsl", "wslhost",
           "wscript", "cscript", "mshta", "rundll32", "regsvr32", "regedit", "reg", "msiexec", "certutil", "bitsadmin", "schtasks",
           "at", "sc", "net", "net1", "netsh", "wmic", "diskpart", "format", "cipher", "sdelete", "sdelete64", "vssadmin", "bcdedit",
           "takeown", "icacls", "runas", "psexec", "psexec64", "installutil", "msbuild", "python", "pythonw", "py", "node", "perl",
           "terminal", "iterm2", "gnome-terminal", "xterm", "konsole", "osascript", "automator", "script editor", "ruby", "php", "java", "javaw", "dotnet", "git", "ssh", "curl", "cleanmgr", "robocopy", "forfiles", "sudo",
           "taskkill", "taskmgr", "mmc", "git-bash", "git-cmd", "mintty", "busybox", "toybox", "fish", "ksh", "csh", "tcsh", "nu", "elvish", "xonsh", "deno", "bun", "lua", "luajit", "tclsh", "wish", "rscript",
           "ftp", "tftp", "telnet", "hh", "winget", "choco", "scoop", "cmdkey", "winrs", "winrm", "pcalua", "scriptrunner", "syncappvpublishingserver", "presentationhost", "ieexec", "control", "eventvwr",
           "wevtutil", "fsutil", "dism", "sfc", "shutdown", "logoff", "systempropertiesadvanced", "tar", "expand", "xcopy", "del", "rm", "rmdir", "awk", "gawk", "sed", "env", "xargs", "find", "make", "cmake", "gdb",
           "alacritty", "wezterm", "wezterm-gui", "kitty", "hyper", "conemu", "conemu64", "tabby", "putty", "plink", "autohotkey", "autohotkey64", "autoit3", "nircmd", "nc", "ncat", "netcat", "socat", "jshell", "ipython", "pip", "pip3", "conda", "uv", "uvx", "npm", "npx", "msdt"}
# What such programs call themselves inside the file, whatever the file is named
BLOCKED_TITLES = {"windows command processor", "windows powershell", "powershell", "console window host", "windows script host", "microsoft (r) html application host", "windows subsystem for linux", "registry editor", "registry console tool"}


# Programs that hand over to a differently named one. Windows 11's Notepad, Calculator and Paint do this.
HANDOFFS = {"calc": {"calculatorapp", "calculator"}, "mspaint": {"paintstudio.view", "mspaint"}, "notepad": {"notepad"}, "wordpad": {"wordpad"}, "snippingtool": {"snippingtool"},
            "outlook": {"outlook", "olk"}, "teams": {"ms-teams", "teams"}, "code": {"code"}, "spotify": {"spotify"}}


class Launch(StrEnum):
    LAUNCH_REQUESTED = "LAUNCH_REQUESTED"
    PROCESS_STARTED = "PROCESS_STARTED"
    HANDOFF_DETECTED = "HANDOFF_DETECTED"
    APPLICATION_RUNNING = "APPLICATION_RUNNING"
    APPLICATION_READY = "APPLICATION_READY"
    LAUNCH_FAILED = "LAUNCH_FAILED"
    VERIFICATION_TIMEOUT = "VERIFICATION_TIMEOUT"
    BLOCKED_BY_POLICY = "BLOCKED_BY_POLICY"
    UNKNOWN = "UNKNOWN"


@dataclass
class LaunchResult:
    state: Launch
    pid: int = 0
    handoff: bool = False
    trail: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        """Only a program that was really seen counts."""
        return self.state == Launch.APPLICATION_READY or (self.state == Launch.APPLICATION_RUNNING and sys.platform != "win32")


def stem(path: str | Path) -> str:
    return re.sub(r"[\d.]+$", "", Path(path).name.lower().removesuffix(".exe")) or Path(path).name.lower()


def _inner(name: str) -> str:
    return stem(name.lower().removesuffix(".mui").strip())


@functools.lru_cache(maxsize=1)
def _known_tools() -> dict[int, list[str]]:
    """Blocked programs found on this computer, by size, so a renamed copy can be recognised."""
    out: dict[int, list[str]] = {}
    root = os.environ.get("SystemRoot", "C:\\Windows")
    dirs = [os.path.join(root, d) for d in ("System32", "SysWOW64", "System32\\WindowsPowerShell\\v1.0", "SysWOW64\\WindowsPowerShell\\v1.0", "System32\\wbem", "")] if sys.platform == "win32" else ["/bin", "/usr/bin", "/usr/local/bin", "/usr/sbin"]
    for n in BLOCKED:
        for p in {*(os.path.join(d, n + (".exe" if sys.platform == "win32" else "")) for d in dirs), shutil.which(n) or ""}:
            try:
                if p and os.path.isfile(p):
                    out.setdefault(os.path.getsize(p), []).append(p)
            except OSError:
                continue
    return out


def blocked_as(path: str, ident: dict | None = None) -> set[str]:
    """Names of blocked tools this file really is: by its file name, its built-in name, or being an exact copy."""
    ident = ident or identity(path)
    names = {stem(path), stem(os.path.realpath(path)), *(_inner(ident[k]) for k in ("OriginalFilename", "InternalName") if ident.get(k))}
    hits = names & BLOCKED
    if any(str(ident.get(k, "")).lower().strip() in BLOCKED_TITLES for k in ("FileDescription", "ProductName")):
        hits.add("shell")
    for p in _known_tools().get(ident["size"], []):
        try:
            if sha256(p) == ident["sha256"]:
                hits.add(stem(p))
        except OSError:
            continue
    return hits


def exe_of(pid: int) -> str:
    """Full program path of a running process, or ''."""
    if sys.platform == "win32":
        from . import win

        return win.exe_path(pid)
    try:
        return psutil.Process(pid).exe()
    except (psutil.Error, OSError):
        return ""


def processes():
    """(pid, name, start time, ended) of every process that can be read. One odd process never stops the scan."""
    for p in psutil.process_iter():
        try:
            born, ended = p.create_time(), sys.platform != "win32" and p.status() == psutil.STATUS_ZOMBIE
            try:
                name = p.name()
            except OSError:
                name = Path(exe_of(p.pid)).name
        except (psutil.Error, OSError):
            continue
        yield p.pid, name, born, ended


def sha256(path: str | Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while b := f.read(1 << 20):
            h.update(b)
    return h.hexdigest()


def identity(path: str) -> dict:
    out = {"sha256": sha256(path), "size": os.path.getsize(path)}
    if sys.platform == "win32":
        from . import win

        out.update(win.version_strings(path))
    return out


def match(name: str, rows: list[dict], what: str, intent: str, key: str) -> dict:
    """Find one row by friendly name or alias, or ask."""
    want = re.sub(r"[^a-z0-9+#]+", " ", name.lower()).strip()
    if not want:
        raise NeedsClarification(f"Which {what}?", [{"label": r["name"], "detail": "", "intent": intent, "params": {key: r["id"]}} for r in rows[:8]])
    names = {r["id"]: [re.sub(r"[^a-z0-9+#]+", " ", n.lower()).strip() for n in [r["name"], *r.get("aliases", [])]] for r in rows}
    exact = [r for r in rows if want in names[r["id"]]]
    if len(exact) == 1:
        return exact[0]
    near = exact or [r for r in rows if any(set(want.split()) <= set(n.split()) or (len(want) > 3 and want.replace(" ", "") in n.replace(" ", "")) for n in names[r["id"]])]
    if len(near) == 1:
        return near[0]
    if not near:
        near = [r for r in rows if any(difflib.SequenceMatcher(None, want, n).ratio() > 0.72 for n in names[r["id"]])]
        if not near:
            raise NotFound(f"I don't have {'an' if what[0] in 'aeiou' else 'a'} {what} called \"{name.strip()}\".")
    raise NeedsClarification(f"Which {what} did you mean?", [{"label": r["name"], "detail": r.get("path", ""), "intent": intent, "params": {key: r["id"]}} for r in near[:8]])


def mac_programs() -> list[dict]:
    """Applications in the standard macOS folders, by their real program file."""
    import plistlib

    out = []
    for base in (Path("/Applications"), Path("/System/Applications"), Path.home() / "Applications"):
        for app in sorted(base.glob("*.app")):
            try:
                info = plistlib.loads((app / "Contents/Info.plist").read_bytes())
                exe = app / "Contents/MacOS" / info["CFBundleExecutable"]
            except (OSError, KeyError, ValueError, plistlib.InvalidFileException):
                continue
            if exe.is_file():
                out.append({"path": str(exe), "name": app.stem, "company": info.get("CFBundleIdentifier", "")})
    return out


def linux_programs() -> list[dict]:
    """Applications with a desktop entry whose command is a single plain program."""
    out = {}
    for base in (Path("/usr/share/applications"), Path.home() / ".local/share/applications"):
        for f in sorted(base.glob("*.desktop")):
            try:
                kv = dict(x.split("=", 1) for x in f.read_text("utf-8", "replace").split("\n[")[0].splitlines() if "=" in x)
            except OSError:
                continue
            cmd = [x for x in kv.get("Exec", "").split() if not x.startswith("%")]
            exe = shutil.which(cmd[0]) if len(cmd) == 1 else None
            if exe and kv.get("NoDisplay") != "true" and kv.get("Terminal") != "true":
                out.setdefault(os.path.realpath(exe), {"path": exe, "name": kv.get("Name", f.stem), "company": ""})
    return list(out.values())


class Applications:
    def __init__(self, db: Database):
        self._db = db

    def list(self) -> list[dict]:
        rows = self._db.all("SELECT * FROM apps ORDER BY name COLLATE NOCASE")
        for r in rows:
            r["aliases"], r["args"], r["identity"] = json.loads(r["aliases"]), json.loads(r["args"]), json.loads(r["identity"])
            r["status"] = "verified" if self._quick_ok(r) else ("missing" if not os.path.isfile(r["path"]) else "changed")
        return rows

    @staticmethod
    def _quick_ok(r: dict) -> bool:
        try:
            return os.path.getsize(r["path"]) == r["identity"]["size"]
        except OSError:
            return False

    def discover(self) -> list[dict]:
        if sys.platform == "win32":
            from . import win

            found = win.installed_programs()
        else:
            found = mac_programs() if sys.platform == "darwin" else linux_programs()
        have = {os.path.normcase(r["path"]) for r in self.list()}
        return [a for a in found if stem(a["path"]) not in BLOCKED and os.path.normcase(a["path"]) not in have]

    def register(self, name: str, path: str, aliases: list[str] | None = None, args: list[str] | None = None) -> dict:
        name = name.strip()[:80]
        if not name:
            raise JarvisError("Give the application a name.")
        if not os.path.isabs(path) or path.startswith(("\\\\", "//")):
            raise Denied("Pick the application's program file on this computer.")
        real = os.path.realpath(path)
        if not os.path.isfile(real):
            raise NotFound("That program file doesn't exist.")
        if sys.platform == "win32" and not real.lower().endswith(".exe"):
            raise Denied("Only .exe programs can be registered.")
        ident = identity(real)
        if stem(path) in BLOCKED or blocked_as(real, ident):
            raise Denied("Command shells and system tools can't be registered.")
        args = [str(a)[:500] for a in (args or [])][:20]
        if args and stem(real) == "explorer":
            raise Denied("File Explorer can be added only without arguments.", "POLICY_EXECUTION_DENIED")
        row = {"id": new_id(), "name": name, "aliases": json.dumps([a.strip()[:60] for a in (aliases or []) if a.strip()][:12]), "path": real,
               "identity": json.dumps(ident), "args": json.dumps(args), "policy": "allow", "created": time.time()}
        self._db.insert("apps", **row)
        self._db.audit("app_registered", f"{name} {real}")
        return next(a for a in self.list() if a["id"] == row["id"])

    def edit(self, app_id: str, name: str, aliases: list[str]) -> None:
        if not name.strip():
            raise JarvisError("Give the application a name.")
        if not self._db.run("UPDATE apps SET name=?, aliases=? WHERE id=?", name.strip()[:80], json.dumps([a.strip()[:60] for a in aliases if a.strip()][:12]), app_id):
            raise NotFound("That application isn't registered.")

    def unregister(self, app_id: str) -> None:
        """Forget the registration. The program itself is untouched."""
        if not self._db.run("DELETE FROM apps WHERE id=?", app_id):
            raise NotFound("That application isn't registered.")

    def reverify(self, app_id: str) -> None:
        a = self.get(app_id)
        self._db.run("UPDATE apps SET identity=? WHERE id=?", json.dumps(identity(a["path"])), app_id)
        self._db.audit("app_reverified", a["path"])

    def get(self, app_id: str) -> dict:
        a = next((a for a in self.list() if a["id"] == app_id), None)
        if not a:
            raise NotFound("That application isn't registered.")
        return a

    def find(self, name: str) -> dict:
        rows = self.list()
        if not rows:
            raise NotFound("No applications are registered yet. Add them in Applications.")
        return match(name, rows, "application", "OPEN_APPLICATION", "app_id")

    def changed(self, a: dict) -> dict | None:
        """None if the file is the one registered, otherwise its new identity."""
        if not os.path.isfile(a["path"]):
            raise NotFound(f"{a['name']} isn't at {a['path']} any more. Register it again.")
        now = identity(a["path"])
        return None if now["sha256"] == a["identity"]["sha256"] else now

    @staticmethod
    def _family(a: dict) -> set[str]:
        base = stem(a["path"])
        return {base} | HANDOFFS.get(base, set())

    def snapshot(self, a: dict) -> dict:
        """What was running just before the launch."""
        want, fam = os.path.normcase(a["path"]), self._family(a)
        same = {}
        for pid, name, born, _ in processes():
            if stem(name) in fam or (sys.platform != "win32" and os.path.normcase(exe_of(pid)) == want):
                same[pid] = born
        return {"pids": same, "windows": self._windows(set(same)), "at": time.time()}

    @staticmethod
    def _windows(pids: set[int]) -> set[int]:
        if sys.platform != "win32" or not pids:
            return set()
        from . import win

        return {w["hwnd"] for w in win.windows() if w["pid"] in pids}

    def launch(self, a: dict, extra: list[str] | None = None) -> dict:
        if self.changed(a) is not None:
            raise Denied(f"{a['name']} changed since you verified it.", "APP_IDENTITY_CHANGED")
        before = self.snapshot(a)
        kw = {"creationflags": subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP} if sys.platform == "win32" else {"start_new_session": True}
        self._db.audit("launch_requested", a["name"])
        try:
            p = subprocess.Popen([a["path"], *a["args"], *(extra or [])], shell=False, close_fds=True, cwd=str(Path(a["path"]).parent),
                                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **kw)
        except OSError as e:
            self._db.audit("launch_failed", a["name"])
            if getattr(e, "winerror", 0) == 740:
                raise Denied(f"{a['name']} needs administrator rights, so JARVIS won't start it.", "POLICY_EXECUTION_DENIED") from e
            raise JarvisError(f"Your computer couldn't start {a['name']}.", "APP_LAUNCH_FAILED") from e
        return {"pid": p.pid, "proc": p, "before": before}

    def _relatives(self, a: dict, run: dict, children: dict[int, float]) -> tuple[set[int], set[int]]:
        """(new processes, already running ones) that are this application."""
        want, fam, before = os.path.normcase(a["path"]), self._family(a), run["before"]
        store = os.path.normcase(os.path.join(os.environ.get("ProgramFiles", "C:\\Program Files"), "WindowsApps"))
        new, old = set(), set()
        for pid, name, born, ended in processes():
            if ended:
                continue
            path = os.path.normcase(exe_of(pid))
            named = stem(name) in fam
            # A matching name alone isn't proof: the file must be the registered one, or Windows' own packaged version of it.
            if not (path == want or (named and path.startswith(store)) or children.get(pid) == born):
                continue
            (old if before["pids"].get(pid) == born else new).add(pid)
        return new, old

    def verify(self, a: dict, run: dict, seconds: float = 12.0, cancelled=lambda: False) -> LaunchResult:
        """Watch until the application is really there, or say truthfully that it wasn't seen."""
        proc, res, children = run["proc"], LaunchResult(Launch.LAUNCH_REQUESTED, run["pid"]), {}
        res.trail.append(res.state)

        def to(state: Launch) -> None:
            if res.state != state:
                res.state = state
                res.trail.append(state)

        start, end = time.monotonic(), time.monotonic() + seconds
        while time.monotonic() < end and not cancelled():
            code = proc.poll()
            try:
                if code is None:
                    children.update({c.pid: c.create_time() for c in psutil.Process(proc.pid).children(recursive=True)})
            except (psutil.Error, OSError):
                pass
            new, old = self._relatives(a, run, children)
            if code is None:
                new.add(proc.pid)
                to(Launch.PROCESS_STARTED) if res.state == Launch.LAUNCH_REQUESTED else None
            elif new or old:
                res.handoff = True
                to(Launch.HANDOFF_DETECTED) if res.state in (Launch.LAUNCH_REQUESTED, Launch.PROCESS_STARTED) else None
                res.pid = min(new or old)
            elif time.monotonic() - start > 2:  # gone, with nothing left behind
                to(Launch.LAUNCH_FAILED)
                break
            if sys.platform == "win32":
                fresh = self._windows(new) - run["before"]["windows"]
                if fresh or (res.handoff and self._windows(old)):
                    to(Launch.APPLICATION_READY)
                    break
            elif time.monotonic() - start > 1.2 and (new or old):
                to(Launch.APPLICATION_RUNNING)
                break
            time.sleep(0.2)
        else:
            new, old = self._relatives(a, run, children)
            to(Launch.APPLICATION_RUNNING if proc.poll() is None or new or old else Launch.VERIFICATION_TIMEOUT)
        self._db.audit("launch_verified" if res.ok else "launch_unverified", f"{a['name']} {res.state} pid={res.pid}")
        return res
