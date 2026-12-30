"""Where the Gemini key lives. It is never returned by the API, logged, or written to settings.

Order: GEMINI_API_KEY in the environment, then a .env file in JARVIS's data
folder (for development), then the protected store: Windows Credential Manager,
or on Mac and Linux a file only your account can read.
"""
from __future__ import annotations

import os
import re
import sys

from ..errors import JarvisError
from ..paths import data_dir
from .redact import register_secret

NAME = "GEMINI_API_KEY"
_TARGET = "JARVIS/Gemini"
_FILE = "gemini.key"


def looks_valid(key: str) -> bool:
    """Shape only. Google decides whether it works."""
    return bool(re.fullmatch(r"[A-Za-z0-9._\-]{20,400}", key)) and "YOUR_" not in key.upper()


def _dotenv() -> str:
    try:
        for line in (data_dir() / ".env").read_text("utf-8").splitlines():
            k, _, v = line.partition("=")
            if k.strip() == NAME:
                return v.strip().strip("\"'")
    except OSError:
        pass
    return ""


def _cred():
    import ctypes
    from ctypes import wintypes

    class CREDENTIAL(ctypes.Structure):
        _fields_ = [("Flags", wintypes.DWORD), ("Type", wintypes.DWORD), ("TargetName", wintypes.LPWSTR), ("Comment", wintypes.LPWSTR), ("LastWritten", wintypes.FILETIME),
                    ("CredentialBlobSize", wintypes.DWORD), ("CredentialBlob", ctypes.POINTER(ctypes.c_char)), ("Persist", wintypes.DWORD), ("AttributeCount", wintypes.DWORD),
                    ("Attributes", ctypes.c_void_p), ("TargetAlias", wintypes.LPWSTR), ("UserName", wintypes.LPWSTR)]

    adv = ctypes.WinDLL("advapi32", use_last_error=True)
    adv.CredReadW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(ctypes.POINTER(CREDENTIAL))]
    adv.CredWriteW.argtypes = [ctypes.POINTER(CREDENTIAL), wintypes.DWORD]
    adv.CredFree.argtypes = [ctypes.c_void_p]
    return ctypes, CREDENTIAL, adv


def _read_store() -> str:
    if sys.platform == "win32":
        ctypes, CREDENTIAL, adv = _cred()
        p = ctypes.POINTER(CREDENTIAL)()
        if not adv.CredReadW(_TARGET, 1, 0, ctypes.byref(p)):
            return ""
        try:
            return ctypes.string_at(p.contents.CredentialBlob, p.contents.CredentialBlobSize).decode("utf-8", "replace").strip()
        finally:
            adv.CredFree(p)
    try:
        return (data_dir() / _FILE).read_text("utf-8").strip()
    except OSError:
        return ""


def _write_store(key: str) -> None:
    if sys.platform == "win32":
        ctypes, CREDENTIAL, adv = _cred()
        raw = key.encode() or b" "  # an empty credential isn't allowed, a blank one reads back as no key
        buf = ctypes.create_string_buffer(raw, len(raw))
        c = CREDENTIAL(Type=1, TargetName=_TARGET, CredentialBlobSize=len(raw), CredentialBlob=ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)), Persist=2, UserName="JARVIS")
        if not adv.CredWriteW(ctypes.byref(c), 0):
            raise JarvisError("Windows Credential Manager wouldn't save the key.", "PROVIDER_KEY_NOT_SAVED")
        return
    path = data_dir() / _FILE
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(key)
    os.chmod(path, 0o600)


def load() -> tuple[str, str]:
    """(key, where it came from). Both empty if there isn't one."""
    store = "Windows Credential Manager" if sys.platform == "win32" else "a protected file on this computer"
    for value, source in ((os.environ.get(NAME, "").strip(), "the GEMINI_API_KEY environment variable"), (_dotenv(), "the .env file in JARVIS's data folder"), (_read_store(), store)):
        if value and looks_valid(value):
            register_secret(value)
            return value, source
    return "", ""


def save(key: str) -> None:
    key = key.strip()
    if not looks_valid(key):
        raise JarvisError("That doesn't look like a Gemini key. Copy it again from Google AI Studio.", "PROVIDER_KEY_INVALID")
    register_secret(key)
    _write_store(key)


def clear() -> None:
    """Forget the stored key. To cancel it completely, revoke it in Google AI Studio."""
    _write_store("")


def save_named(name: str, value: str) -> None:
    safe = re.sub(r"[^a-z0-9_-]", "", name.lower())
    val = value.strip()
    if val:
        register_secret(val)
    if sys.platform == "win32":
        ctypes, CREDENTIAL, adv = _cred()
        raw = val.encode() or b" "
        buf = ctypes.create_string_buffer(raw, len(raw))
        c = CREDENTIAL(Type=1, TargetName=f"{_TARGET}/{safe}", CredentialBlobSize=len(raw), CredentialBlob=ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)), Persist=2, UserName="JARVIS")
        if not adv.CredWriteW(ctypes.byref(c), 0):
            raise JarvisError("Windows Credential Manager wouldn't save the credential.", "PROVIDER_KEY_NOT_SAVED")
        return
    path = data_dir() / f"{safe}.key"
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(val)
    os.chmod(path, 0o600)


def load_named(name: str) -> str:
    safe = re.sub(r"[^a-z0-9_-]", "", name.lower())
    if sys.platform == "win32":
        ctypes, CREDENTIAL, adv = _cred()
        p = ctypes.POINTER(CREDENTIAL)()
        if not adv.CredReadW(f"{_TARGET}/{safe}", 1, 0, ctypes.byref(p)):
            return ""
        try:
            val = ctypes.string_at(p.contents.CredentialBlob, p.contents.CredentialBlobSize).decode("utf-8", "replace").strip()
            if val:
                register_secret(val)
            return val
        finally:
            adv.CredFree(p)
    try:
        val = (data_dir() / f"{safe}.key").read_text("utf-8").strip()
        if val:
            register_secret(val)
        return val
    except OSError:
        return ""
