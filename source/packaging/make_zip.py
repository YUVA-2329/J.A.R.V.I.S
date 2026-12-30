"""Pack a finished release folder into one ZIP, then check it: make_zip.py <release folder> <output.zip>

Refuses to pack secrets, personal data or rubbish. Prints sizes and SHA-256.
"""
import hashlib
import pathlib
import re
import sys
import zipfile

root, out = pathlib.Path(sys.argv[1]).resolve(), pathlib.Path(sys.argv[2]).resolve()
KEY = re.compile(rb"AIza[0-9A-Za-z_-]{35}|\bAQ\.[A-Za-z0-9_-]{20,}|\bAKIA[0-9A-Z]{16}\b|\bgh[pousr]_[A-Za-z0-9]{36}|\bxox[abprs]-[0-9A-Za-z-]{20,}|-----BEGIN [A-Z ]*PRIVATE KEY-----\s+[A-Za-z0-9+/=\s]{60,}")
MADE_UP = re.compile(rb"synthetic|made-up|FAKE|example|0000000000|1111111111|2222222222|EXAMPLE", re.I)
BANNED = re.compile(r"(^|/)(\.env|gemini\.key|jarvis\.db.*|id_rsa|\.git|\.venv|\.pytest_cache|@AutomationLog\.txt|.*\.log)(/|$)")
files, bad, made_up = sorted(p for p in root.rglob("*") if p.is_file()), [], 0
for p in files:
    rel = p.relative_to(root).as_posix()
    if BANNED.search(rel) or "mathshim" in rel:
        bad.append("shouldn't be here: " + rel)
    data = p.read_bytes()
    for m in KEY.finditer(data):
        if MADE_UP.search(data[max(0, m.start() - 60): m.end() + 60]) and rel.startswith(("source/tests", "evidence")):
            made_up += 1
        elif not rel.startswith("runtime/Lib/site-packages/") or rel.startswith("runtime/Lib/site-packages/jarvis_app"):
            bad.append("looks like a key: " + rel)
    if rel.startswith(("source/", "runtime/Lib/site-packages/jarvis_app", "documentation/")) and re.search(rb"/home/claude|/mnt/user-data", data) and "make_zip.py" not in rel:
        bad.append("development path: " + rel)
print(f"{len(files)} files searched. Made-up test keys: {made_up}. Problems: {len(bad)}")
if bad:
    sys.exit("\n".join(bad))
need = ["JARVIS.exe", "START_JARVIS.bat", "runtime/python312.dll", "runtime/msvcp140.dll", "runtime/Lib/site-packages/jarvis_app/server.py", "voice/wake/hey_jarvis_v0.1.onnx", "voice/sherpa-onnx-whisper-base.en/base.en-encoder.int8.onnx",
        "source/jarvis_app/server.py", "source/tests/e2e/run_e2e.py", "source/packaging/build.sh", "configuration/.env.example", "VERSION.txt", "documentation/README.md", "documentation/TEST_REPORT.md", "evidence/INDEPENDENT_AUDIT.md",
        "specifications/JARVIS_PART_1_COMPLETE_ASSISTANT.md", "specifications/JARVIS_PART_2_MASTER_IMPLEMENTATION_PROMPT.md", "specifications/FUNCTIONAL_VALIDATION_AND_RELEASE_APPENDIX.md"]
if missing := [n for n in need if not (root / n).is_file()]:
    sys.exit("missing: " + ", ".join(missing))
with zipfile.ZipFile(out, "x", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
    for p in files:
        z.write(p, root.name + "/" + p.relative_to(root).as_posix())
with zipfile.ZipFile(out) as z:
    assert z.testzip() is None and len(z.namelist()) == len(files)
longest = max(len(root.name + "/" + p.relative_to(root).as_posix()) for p in files)
h = hashlib.file_digest(open(out, "rb"), "sha256").hexdigest()
exe = (root / "JARVIS.exe")
print(f"{out.name}: {out.stat().st_size:,} bytes, SHA-256 {h}\nJARVIS.exe: {exe.stat().st_size:,} bytes, SHA-256 {hashlib.sha256(exe.read_bytes()).hexdigest()}\nLongest path inside: {longest} characters")
