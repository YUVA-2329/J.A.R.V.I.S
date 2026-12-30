"""Global Windows hotkey (Alt+M) for toggling JARVIS microphone monitoring."""
from __future__ import annotations

import ctypes
import logging
import sys
import threading

log = logging.getLogger("jarvis")

HOTKEY_ID = 0x4A4D  # 'JM' (Alt+M)
HOTKEY_STOP_ID = 0x4A4E  # 'JN' (Alt+N / Alt+M+N stop)
MOD_ALT = 0x0001
MOD_NOREPEAT = 0x4000
VK_M = 0x4D
VK_N = 0x4E
WM_HOTKEY = 0x0312
WM_QUIT = 0x0012


class GlobalHotkey:
    """Registers global Alt+M (toggle) and Alt+N (stop) hotkeys on Windows."""

    def __init__(self, on_trigger, on_stop=None):
        self._on_trigger = on_trigger
        self._on_stop = on_stop
        self._thread: threading.Thread | None = None
        self._tid: int = 0
        self._ready = threading.Event()
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self.registered = False
        self.error = ""

    def start(self) -> bool:
        if sys.platform != "win32":
            self.error = "Global hotkeys are only supported on Windows."
            return False
        with self._lock:
            if self._thread and self._thread.is_alive():
                return self.registered
            self._stop.clear()
            self._ready.clear()
            self._thread = threading.Thread(target=self._loop, daemon=True, name="hotkey")
            self._thread.start()
        self._ready.wait(timeout=3.0)
        return self.registered

    def _loop(self) -> None:
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        self._tid = int(kernel32.GetCurrentThreadId())
        ok = bool(user32.RegisterHotKey(None, HOTKEY_ID, MOD_ALT | MOD_NOREPEAT, VK_M))
        stop_ok = bool(user32.RegisterHotKey(None, HOTKEY_STOP_ID, MOD_ALT | MOD_NOREPEAT, VK_N))
        if not ok:
            err_code = int(kernel32.GetLastError())
            self.registered = False
            self.error = f"Alt+M hotkey could not be registered (Windows error {err_code})."
            log.warning(self.error)
            if stop_ok:
                user32.UnregisterHotKey(None, HOTKEY_STOP_ID)
            self._ready.set()
            return
        self.registered = True
        self.error = ""
        self._ready.set()

        class MSG(ctypes.Structure):
            _fields_ = [
                ("hwnd", ctypes.c_void_p),
                ("message", ctypes.c_uint),
                ("wParam", ctypes.c_size_t),
                ("lParam", ctypes.c_ssize_t),
                ("time", ctypes.c_uint),
                ("pt_x", ctypes.c_long),
                ("pt_y", ctypes.c_long),
            ]

        msg = MSG()
        try:
            while not self._stop.is_set():
                ret = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                if ret <= 0:
                    break
                if msg.message == WM_HOTKEY:
                    try:
                        if msg.wParam == HOTKEY_ID:
                            self._on_trigger()
                        elif msg.wParam == HOTKEY_STOP_ID and self._on_stop:
                            self._on_stop()
                    except Exception:
                        log.exception("hotkey callback failed")
        finally:
            user32.UnregisterHotKey(None, HOTKEY_ID)
            if stop_ok:
                user32.UnregisterHotKey(None, HOTKEY_STOP_ID)
            self.registered = False

    def stop(self) -> None:
        with self._lock:
            self._stop.set()
            if sys.platform == "win32" and self._tid:
                try:
                    ctypes.windll.user32.PostThreadMessageW(self._tid, WM_QUIT, 0, 0)
                except Exception:
                    pass
            if self._thread and self._thread is not threading.current_thread():
                self._thread.join(timeout=2.0)
            self._thread = None
            self._tid = 0
