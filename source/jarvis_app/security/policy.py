"""The rules, in one readable place. Code elsewhere asks this file; nothing a user or model says changes it."""
from __future__ import annotations

# Folders that are closed even inside an approved folder: never listed, searched, read or opened.
PROHIBITED_DIRS = frozenset({
    ".git", ".svn", ".hg", ".venv", "venv", "env", "__pycache__", "node_modules", ".tox", ".nox", ".mypy_cache", ".pytest_cache", ".ruff_cache",
    ".gradle", ".idea", ".vs", ".cache", ".npm", ".yarn", ".ssh", ".aws", ".gnupg", ".azure", ".kube", ".docker", ".gcloud", ".config",
    "$recycle.bin", "recycler", ".trash", ".trashes", "system volume information", "windows", "system32", "syswow64", "programdata",
    "program files", "program files (x86)", "appdata", "application data", "start menu", "user data",
})
# Nothing below these can be approved, however deep. The other names above are common in ordinary projects.
SENSITIVE_PARENTS = frozenset({".ssh", ".aws", ".gnupg", ".azure", ".kube", ".docker", ".gcloud", ".config", ".git", "appdata", "application data", "$recycle.bin", "system volume information", "windowsapps"})
SECRET_NAMES = (
    ".env", ".env.*", "*.env", "id_rsa*", "id_dsa*", "id_ecdsa*", "id_ed25519*", "*.pem", "*.key", "*.pfx", "*.p12", "*.ppk", "*.kdbx", "*.kdb",
    "*.jks", "*.keystore", "credentials*", "*credential*.json", "client_secret*", "service-account*.json", ".netrc", "_netrc", ".git-credentials",
    ".npmrc", ".pypirc", ".htpasswd", "secrets.*", "*.tfstate", "*.tfvars", "*.ovpn", "*password*", "*api_key*", "*api-key*", "*apikey*", "token.txt", "tokens.txt", "*_token.txt", "*recovery*codes*", "*backup*codes.*", "service_account*.json", "*seed*phrase*", "*private*key.*", "*private_key*", "*passwd*", "wallet.dat", "login data", "cookies",
    "logins.json", "key3.db", "key4.db", "ntuser.dat*",
)
DEVICE_NAMES = frozenset({"con", "prn", "aux", "nul", "conin$", "conout$", *(f"com{i}" for i in range(10)), *(f"lpt{i}" for i in range(10))})

# Opening hands a file to another program, so only these passive types are allowed. Everything else is refused.
OPENABLE = frozenset({
    ".pdf", ".docx", ".xlsx", ".pptx", ".odt", ".ods", ".odp", ".rtf", ".csv", ".tsv", ".txt", ".md", ".log", ".json",
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".heic", ".mp4", ".mkv", ".mov", ".avi", ".webm", ".mp3", ".wav", ".m4a", ".flac", ".ogg",
})
# First bytes that must match, so a program renamed to .pdf isn't opened.
MAGIC = {".pdf": (b"%PDF",), ".docx": (b"PK\x03\x04",), ".xlsx": (b"PK\x03\x04",), ".pptx": (b"PK\x03\x04",), ".odt": (b"PK\x03\x04",), ".ods": (b"PK\x03\x04",), ".odp": (b"PK\x03\x04",),
         ".rtf": (b"{\\rt",), ".png": (b"\x89PNG",), ".jpg": (b"\xff\xd8",), ".jpeg": (b"\xff\xd8",), ".gif": (b"GIF8",), ".bmp": (b"BM",)}
EXECUTABLE_MAGIC = (b"MZ", b"\x7fELF", b"#!", b"\xca\xfe\xba\xbe", b"\xcf\xfa\xed\xfe", b"L\x00\x00\x00\x01\x14\x02\x00", b"\xd0\xcf\x11\xe0")

# Settings that give JARVIS new powers. Changing one needs the PIN, checked in the backend.
PRIVILEGED_SETTINGS = {
    "mode": lambda old, new: new in ("background", "controlled"),
    "openjarvis_path": lambda old, new: new != old,
    "sensitive_terms": lambda old, new: not set(old) <= set(new),  # adding protection is free, removing it isn't
}

# Where text came from decides whether it may leave the computer without a fresh yes.
PRIVATE_SOURCES = frozenset({"document", "screen", "ocr", "memory", "project", "file_names", "system"})
OPEN_SOURCES = frozenset({"instructions", "typed", "voice", "history", "web"})
SOURCE_WORDS = {"document": "document text", "screen": "text from a window", "ocr": "text read from a picture", "memory": "your saved memories", "project": "project details",
                "file_names": "file names", "system": "system details"}

# Windows that may show passwords. Never pictured or read.
SENSITIVE_WINDOWS = ("1password", "bitwarden", "keepass", "lastpass", "dashlane", "nordpass", "roboform", "enpass", "credential manager", "windows security", "sign in to your account", "authenticator", "private key", "seed phrase")
