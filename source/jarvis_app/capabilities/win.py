"""Small ctypes layer over documented Win32 calls. Imported only on Windows."""
from __future__ import annotations

import ctypes
import os
from ctypes import wintypes

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
_EnumProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
user32.GetForegroundWindow.restype = wintypes.HWND
user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
user32.IsIconic.argtypes = [wintypes.HWND]
user32.IsWindowVisible.argtypes = [wintypes.HWND]
user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]


def windows() -> list[dict]:
    """Visible titled top-level windows, front to back, JARVIS excluded."""
    out: list[dict] = []
    own = os.getpid()  # not its children: those include applications JARVIS opened for the user

    def cb(hwnd, _):
        n = user32.GetWindowTextLengthW(hwnd)
        if not user32.IsWindowVisible(hwnd) or not n or user32.GetWindowLongW(hwnd, -20) & 0x80:  # tool windows
            return True
        buf = ctypes.create_unicode_buffer(n + 1)
        user32.GetWindowTextW(hwnd, buf, n + 1)
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value == own or buf.value in ("Program Manager", "JARVIS"):
            return True
        r = wintypes.RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(r))
        exe = os.path.basename(exe_path(pid.value))
        out.append({"hwnd": int(hwnd), "title": buf.value, "pid": pid.value, "exe": exe,
                    "rect": [r.left, r.top, r.right, r.bottom], "minimized": bool(user32.IsIconic(hwnd))})
        return True

    user32.EnumWindows(_EnumProc(cb), 0)
    return out


def exe_path(pid: int) -> str:
    """Full program path of a process, or '' if Windows won't say."""
    kernel32.OpenProcess.restype = wintypes.HANDLE
    h = kernel32.OpenProcess(0x1000, False, pid)  # query limited information
    if not h:
        return ""
    try:
        buf, n = ctypes.create_unicode_buffer(32768), wintypes.DWORD(32768)
        return buf.value if kernel32.QueryFullProcessImageNameW(wintypes.HANDLE(h), 0, buf, ctypes.byref(n)) else ""
    finally:
        kernel32.CloseHandle(wintypes.HANDLE(h))


def final_path(handle: int):
    """Where an open file really is, after every link and junction."""
    from pathlib import Path

    buf = ctypes.create_unicode_buffer(32768)
    n = kernel32.GetFinalPathNameByHandleW(wintypes.HANDLE(handle), buf, 32768, 0)
    if not n or n >= 32768:
        return None
    text = buf.value
    return Path(text[4:] if text.startswith("\\\\?\\") and not text.startswith("\\\\?\\UNC") else text)


def focus(hwnd: int) -> bool:
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)
    user32.SetForegroundWindow(hwnd)
    return int(user32.GetForegroundWindow() or 0) == hwnd


def release_input() -> None:
    """Release modifier keys and mouse buttons that an interrupted action may hold."""
    for vk in (0x10, 0x11, 0x12, 0x5B, 0x5C):
        if user32.GetAsyncKeyState(vk) & 0x8000:
            user32.keybd_event(vk, 0, 2, 0)
    for vk, flag in ((0x01, 0x4), (0x02, 0x10), (0x04, 0x40)):
        if user32.GetAsyncKeyState(vk) & 0x8000:
            user32.mouse_event(flag, 0, 0, 0, 0)


def version_strings(path: str) -> dict[str, str]:
    ver = ctypes.WinDLL("version")
    size = ver.GetFileVersionInfoSizeW(path, None)
    if not size:
        return {}
    buf = ctypes.create_string_buffer(size)
    if not ver.GetFileVersionInfoW(path, 0, size, buf):
        return {}
    ptr, n = ctypes.c_void_p(), wintypes.UINT()
    if not ver.VerQueryValueW(buf, "\\VarFileInfo\\Translation", ctypes.byref(ptr), ctypes.byref(n)) or n.value < 4:
        return {}
    lang, cp = ctypes.cast(ptr, ctypes.POINTER(wintypes.WORD))[0:2]
    out = {}
    for key in ("CompanyName", "ProductName", "FileDescription", "OriginalFilename", "InternalName"):
        if ver.VerQueryValueW(buf, f"\\StringFileInfo\\{lang:04x}{cp:04x}\\{key}", ctypes.byref(ptr), ctypes.byref(n)) and n.value:
            out[key] = ctypes.wstring_at(ptr.value).strip()
    return out


def installed_programs() -> list[dict]:
    """Executables that Windows itself lists as installed applications."""
    import winreg

    found: dict[str, dict] = {}

    def add(path: str, name: str) -> None:
        path = os.path.expandvars(path.strip().strip('"')).split(",")[0].strip('"')
        if path.lower().endswith(".exe") and os.path.isfile(path):
            info = version_strings(path)
            low = os.path.basename(path).lower()
            if any(w in low for w in ("unins", "setup", "install", "update", "helper", "crash")):
                return
            found.setdefault(os.path.normcase(path), {"path": path, "name": name or info.get("FileDescription") or os.path.basename(path)[:-4],
                                                      "company": info.get("CompanyName", "")})

    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for base, kind in ((r"Software\Microsoft\Windows\CurrentVersion\App Paths", "app"),
                           (r"Software\Microsoft\Windows\CurrentVersion\Uninstall", "un"),
                           (r"Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall", "un")):
            try:
                root = winreg.OpenKey(hive, base)
            except OSError:
                continue
            with root:
                for i in range(winreg.QueryInfoKey(root)[0]):
                    try:
                        with winreg.OpenKey(root, winreg.EnumKey(root, i)) as k:
                            if kind == "app":
                                add(winreg.QueryValueEx(k, "")[0], "")
                            else:
                                add(winreg.QueryValueEx(k, "DisplayIcon")[0], winreg.QueryValueEx(k, "DisplayName")[0])
                    except (OSError, TypeError, AttributeError):
                        continue
    return sorted(found.values(), key=lambda a: a["name"].lower())
