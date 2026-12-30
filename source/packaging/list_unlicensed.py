"""Packages whose publisher ships no licence file: write down what their own metadata states."""
import email
import pathlib
import sys

sp, out = map(pathlib.Path, sys.argv[1:])
rows = []
for d in sorted(sp.glob("*.dist-info")):
    full = d.name.removesuffix(".dist-info").replace("!", "-")
    if not [*out.glob(full + "-*.txt"), *out.glob(full.split("-")[0] + "-LICENSE.txt")]:
        m = email.message_from_string((d / "METADATA").read_text("utf-8"))
        lic = m.get("License-Expression") or (m.get("License") or "").strip().split("\n")[0] or "; ".join(c for c in m.get_all("Classifier", []) if c.startswith("License")) or "not stated"
        url = m.get("Home-page") or next(iter(m.get_all("Project-URL", [])), "")
        rows.append(f"{m['Name']} {m['Version']}\n  Licence: {lic}\n  {url}")
(out / "PACKAGES-WITHOUT-A-LICENCE-FILE.txt").write_text("These packages come without a licence file. This is what their own details say.\n\n" + "\n\n".join(rows) + "\n", "utf-8")
