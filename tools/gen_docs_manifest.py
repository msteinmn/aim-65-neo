#!/usr/bin/env python3
"""Generate web/docs/manifest.json (GitHub Pages has no directory listings)."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "web" / "docs"

def sort_files(files):
    return sorted(files, key=lambda f: (f.lower() != "readme.md", f.lower()))

def scan(path):
    md  = sort_files(p.name for p in path.iterdir() if p.suffix.lower() == ".md")
    pdf = sort_files(p.name for p in path.iterdir() if p.suffix.lower() == ".pdf")
    return md, pdf

md, pdf = scan(DOCS)
sections = []
for d in sorted(DOCS.iterdir()):
    if d.is_dir() and not d.name.startswith("."):
        smd, spdf = scan(d)
        if smd or spdf:
            sections.append({"name": d.name, "md": smd, "pdf": spdf})

out = DOCS / "manifest.json"
out.write_text(json.dumps({"md": md, "pdf": pdf, "sections": sections}, indent=2) + "\n")
print(f"Wrote {out}")
