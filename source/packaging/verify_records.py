"""Check every installed file against the SHA-256 its wheel's RECORD lists."""
import sys,csv,hashlib,base64,pathlib
sp=pathlib.Path(sys.argv[1]); bad=[]; n=0
for r in sp.glob("*.dist-info/RECORD"):
    for path,h,_ in csv.reader(open(r,encoding="utf-8")):
        if not h: continue
        f=(sp/path)
        if not f.exists(): bad.append(("missing",path)); continue
        a,v=h.split("=",1); n+=1
        if base64.urlsafe_b64encode(hashlib.new(a,f.read_bytes()).digest()).rstrip(b"=").decode()!=v: bad.append(("changed",path))
print(n, "packaged files match their publishers' checksums" if not bad else f"checked, {len(bad)} problems: {bad[:12]}")
sys.exit(bool(bad))
