"""Adapter for the original OpenJarvis interface, through its documented `jarvis gui` command."""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import httpx
import psutil

from ..errors import Denied, JarvisError, NotFound, Unavailable
from ..events import EventBus
from ..paths import data_dir
from ..settings import SettingsStore
from .projects import free_port


def is_checkout(path: str) -> bool:
    p = Path(path)
    try:
        return bool(path) and (p / "src" / "openjarvis").is_dir() and (p / "frontend" / "package.json").is_file() and 'name = "openjarvis"' in (p / "pyproject.toml").read_text("utf-8").lower()
    except OSError:
        return False


def _find_npm() -> str | None:
    if sys.platform == "win32":
        user_npm = Path(os.environ.get("APPDATA", "")) / "npm" / "npm.cmd"
        if user_npm.is_file():
            return str(user_npm)
    return shutil.which("npm")


def npm_problem(path: str) -> str:
    """OpenJarvis refuses an npm older than its package.json asks for, so say it up front."""
    npm = _find_npm()
    if not npm:
        return "OpenJarvis needs Node.js 22 or newer, which includes npm."
    real = Path(os.path.realpath(npm))
    pkg = next((c for c in (real.parent / "node_modules/npm/package.json", real.parent.parent / "package.json") if c.is_file()), None)
    try:
        have = json.loads(pkg.read_text("utf-8"))["version"] if pkg else ""
        need = re.search(r">=\s*([\d.]+)", json.loads((Path(path) / "frontend/package.json").read_text("utf-8")).get("engines", {}).get("npm", ""))
    except (OSError, ValueError, KeyError):
        return ""
    num = lambda v: [int(x) for x in re.findall(r"\d+", v)[:3]]  # noqa: E731
    if have and need and num(have) < num(need[1]):
        return f"OpenJarvis needs npm {need[1]} or newer, and this computer has {have}. Update it with: npm install -g npm@{num(need[1])[0]}"
    return ""


def reviewed_state(path: str) -> str:
    """Fingerprint of what `jarvis gui` would run: the launcher, the manifests and the lock files."""
    h = hashlib.sha256(os.path.normcase(os.path.realpath(path)).encode())
    root = Path(path)
    files = [root / "pyproject.toml", root / "uv.lock", root / "frontend/package.json", root / "frontend/package-lock.json", *sorted((root / "src/openjarvis/cli").glob("*.py"))]
    for f in files:
        try:
            h.update(f.name.encode() + f.read_bytes())
        except OSError:
            h.update(f.name.encode() + b"missing")
    return h.hexdigest()


class OpenJarvis:
    def __init__(self, settings: SettingsStore, bus: EventBus, db):
        self._settings, self._bus, self._db = settings, bus, db
        self._proc: subprocess.Popen | None = None
        self._ports = (5173, 8000)
        self.phase, self.message = "stopped", ""
        self._lock = threading.Lock()

    @staticmethod
    def _get(url: str) -> httpx.Response | None:
        try:
            with httpx.Client(trust_env=False, timeout=2) as c:
                return c.get(url)
        except httpx.HTTPError:
            return None

    def _is_ui(self, port: int) -> bool:
        r = self._get(f"http://127.0.0.1:{port}/")
        return bool(r and r.status_code == 200 and re.search(r"<title>[^<]*openjarvis", r.text, re.I))

    def _api_state(self, port: int) -> str:
        r = self._get(f"http://127.0.0.1:{port}/health")
        if r is None:
            return "down"
        return "ready" if r.status_code == 200 else "no_model" if r.status_code == 503 else "other"

    def url(self) -> str:
        return f"http://127.0.0.1:{self._ports[0]}/"

    def status(self) -> dict:
        path = self._settings.get().openjarvis_path
        up = self._is_ui(self._ports[0])
        if up and self.phase != "starting":
            self.phase = "running"
        elif not up and self.phase == "running":
            self.phase = "stopped"
        return {"path": path, "configured": is_checkout(path), "uv": bool(shutil.which("uv")), "node": bool(shutil.which("node")), "phase": self.phase, "message": self.message, "url": self.url() if up else "",
                "api": self._api_state(self._ports[1]) if up else "down", "owned": self._proc is not None and self._proc.poll() is None}

    def trust(self) -> None:
        """Called only after the PIN: this exact copy may be started."""
        self._db.set("openjarvis_trust", reviewed_state(self._settings.get().openjarvis_path))

    def trusted(self) -> bool:
        path = self._settings.get().openjarvis_path
        return not is_checkout(path) or self._db.get("openjarvis_trust") == reviewed_state(path)

    def start(self) -> dict:
        with self._lock:
            if self.phase == "starting":
                return self.status()
            if self._is_ui(self._ports[0]):
                self.phase = "running"
                return self.status()
            path = self._settings.get().openjarvis_path
            if not is_checkout(path):
                raise NotFound("Choose your OpenJarvis folder first. It's the one that contains pyproject.toml, src and frontend.")
            if not self.trusted():
                raise Denied("That copy of OpenJarvis changed since you approved it.", "POLICY_EXECUTION_DENIED")
            uv = shutil.which("uv")
            if not uv or not shutil.which("node"):
                raise Unavailable("OpenJarvis needs uv and Node.js 22 or newer. The guide explains how to install them.")
            if problem := npm_problem(path):
                raise Unavailable(problem)
            self._ports = (free_port(5173), free_port(8000))
            log = data_dir() / "logs" / "openjarvis.log"
            env = {**{k: v for k, v in os.environ.items() if k != "GEMINI_API_KEY"}, "DO_NOT_TRACK": "1", "PYTHONUTF8": "1"}
            if sys.platform == "win32":
                user_npm_dir = str(Path(os.environ.get("APPDATA", "")) / "npm")
                if os.path.isdir(user_npm_dir):
                    env["PATH"] = user_npm_dir + os.pathsep + env.get("PATH", "")
            kw = {"creationflags": subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP} if sys.platform == "win32" else {"start_new_session": True}
            with open(log, "wb") as out:
                self._proc = subprocess.Popen([uv, "run", "--extra", "desktop", "jarvis", "gui", "--no-browser", "--frontend-port", str(self._ports[0]), "--api-port", str(self._ports[1])],
                                              cwd=path, env=env, shell=False, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, **kw)
            self.phase, self.message = "starting", "Starting OpenJarvis. The first start installs its packages and can take several minutes."
            threading.Thread(target=self._wait, args=(self._proc, log), daemon=True).start()
        self._publish()
        return self.status()

    def _publish(self) -> None:
        self._bus.publish("openjarvis", phase=self.phase, message=self.message, url=self.url() if self.phase == "running" else "")

    def _wait(self, proc: subprocess.Popen, log: Path) -> None:
        end = time.monotonic() + 1200
        while time.monotonic() < end:
            if self._is_ui(self._ports[0]):
                self.phase, self.message = "running", ""
                return self._publish()
            if proc.poll() is not None:
                tail = re.sub(r"\x1b\[[0-9;]*m", "", log.read_text("utf-8", "replace")).strip().splitlines()
                why = next((x.split("Error:", 1)[1].strip() for x in reversed(tail) if "Error:" in x), tail[-1] if tail else "no output")
                self.phase, self.message = "failed", f"OpenJarvis didn't start: {why[:300]}"
                return self._publish()
            time.sleep(1)
        self.phase, self.message = "failed", "OpenJarvis took longer than 20 minutes to start."
        self._publish()

    def stop(self) -> dict:
        """Stop only what this app started."""
        proc = self._proc
        if proc is None or proc.poll() is not None:
            raise JarvisError("JARVIS didn't start OpenJarvis, so it won't stop it.")
        kids = []
        try:
            root = psutil.Process(proc.pid)
            kids = [root, *root.children(recursive=True)]
        except psutil.Error:
            pass
        # Its API server is a separate background service with its own documented stop command.
        subprocess.run([shutil.which("uv") or "uv", "run", "--no-sync", "jarvis", "stop"], cwd=self._settings.get().openjarvis_path, shell=False, timeout=60, check=False,
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **({"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}))
        for p in kids:
            try:
                p.terminate()
            except psutil.Error:
                pass
        for p in psutil.wait_procs(kids, timeout=6)[1]:
            try:
                p.kill()
            except psutil.Error:
                pass
        proc.poll()
        self._proc, self.phase, self.message = None, "stopped", ""
        self._publish()
        return self.status()
