"""Start JARVIS: local API in the background, desktop window in front."""
from __future__ import annotations

import argparse
import os
import socket
import sys
import threading
import time
import webbrowser

import httpx
import uvicorn

from .paths import data_dir
from .server import Jarvis, create_app, log, setup_logging

PORT = 47615


def already_running() -> bool:
    try:
        with httpx.Client(trust_env=False, timeout=2) as c:
            return c.get(f"http://127.0.0.1:{PORT}/ping?show=1", headers={"X-Jarvis-Show": "1"}).json().get("app") == "jarvis"
    except (httpx.HTTPError, ValueError, AttributeError):
        return False


def bind() -> socket.socket:
    for port in (PORT, 0):
        s = socket.socket()
        try:
            if sys.platform == "win32":
                s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            s.bind(("127.0.0.1", port))
            return s
        except OSError:
            s.close()
    raise SystemExit("JARVIS couldn't open a local port.")


def main() -> None:
    ap = argparse.ArgumentParser(prog="jarvis", description="JARVIS personal assistant")
    ap.add_argument("--browser", action="store_true", help="use your web browser instead of the desktop window")
    ap.add_argument("--background", action="store_true", help="start hidden in background waiting for Alt+M / Hey JARVIS")
    ap.add_argument("--no-window", action="store_true", help="start the local service and print its address")
    ap.add_argument("--reset-pin", action="store_true", help="forget the PIN and withdraw every permission it protected")
    a = ap.parse_args()
    if already_running():
        if a.reset_pin:
            _say("Close JARVIS first, then run Reset PIN again.")
        return
    setup_logging()
    os.chdir(data_dir())
    if a.reset_pin:
        return reset_pin()
    j = Jarvis()
    sock = bind()
    j.port = sock.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(create_app(j), log_level="error", access_log=False, timeout_graceful_shutdown=2, log_config=None))
    t = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    t.start()
    while not server.started:
        if not t.is_alive():
            raise SystemExit("JARVIS couldn't start. See the log for details.")
        time.sleep(0.03)
    url = f"http://127.0.0.1:{j.port}/#{j.token}"
    log.info("started on port %s", j.port)
    try:
        if a.no_window:
            print(url, flush=True)
            j.quit.wait()
        elif a.browser or not _window(j, url, background=a.background):
            webbrowser.open(url)
            j.quit.wait()
    except KeyboardInterrupt:
        pass
    finally:
        j.quit.set()
        server.should_exit = True
        t.join(6)
        log.info("stopped")


def _say(text: str) -> None:
    if sys.platform == "win32":
        import ctypes

        ctypes.windll.user32.MessageBoxW(None, text, "JARVIS", 0x40)
    else:
        print(text)


def reset_pin() -> None:
    """Recovery for a forgotten PIN. It never reveals or skips the old one: everything it protected is withdrawn too."""
    question = "Forget the JARVIS PIN?\n\nJARVIS will also forget your approved folders, applications, project run settings, OpenJarvis folder and Gemini key, and go back to Normal mode. Your files, conversations and memories are kept."
    if sys.platform == "win32":
        import ctypes

        if ctypes.windll.user32.MessageBoxW(None, question, "JARVIS", 0x4 | 0x30 | 0x100) != 6:  # Yes/No, warning, No is the default
            return
    elif input(question + "\n\nType RESET to continue: ").strip() != "RESET":
        return
    withdraw_everything(Jarvis())


def withdraw_everything(j: Jarvis) -> None:
    from .security import keystore

    for table in ("roots", "apps"):
        j.db.run(f"DELETE FROM {table}")
    j.db.run("UPDATE projects SET profile=NULL")
    j.db.set("openjarvis_trust", "")
    j.settings.update({"mode": "normal", "openjarvis_path": "", "wake_enabled": False})
    keystore.clear()
    j.pins.forget()


def _has_webview2() -> bool:
    """Without this Windows component the window would fall back to Internet Explorer."""
    import winreg

    key = r"Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
    for hive, base in ((winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node"), (winreg.HKEY_LOCAL_MACHINE, "SOFTWARE"), (winreg.HKEY_CURRENT_USER, "Software")):
        try:
            with winreg.OpenKey(hive, f"{base}\\{key}") as k:
                if winreg.QueryValueEx(k, "pv")[0] not in ("", "0.0.0.0"):
                    return True
        except OSError:
            continue
    return False


def _window(j: Jarvis, url: str, background: bool = False) -> bool:
    """True once the window has been shown and closed."""
    if sys.platform == "win32" and not _has_webview2():
        log.info("WebView2 isn't installed, using the browser")
        return False
    try:
        import webview
    except ImportError:
        return False
    shown = []
    try:
        webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = True
        j.window = webview.create_window("JARVIS", url, width=1280, height=800, min_size=(820, 560), background_color="#F5F5F7", text_select=True, hidden=background)
        j.window.events.shown += lambda: shown.append(1)
        webview.start(private_mode=True)
    except Exception:
        log.exception("the desktop window failed, using the browser instead")
        j.window = None
        return bool(shown)
    return True


if __name__ == "__main__":
    main()
