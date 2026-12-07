#!/usr/bin/env python3
"""
Generate web/docs/manifest.json, pre-rendered static HTML documentation pages,
web/robots.txt, and web/sitemap.xml for GitHub Pages SEO.
"""
from __future__ import annotations

import datetime
import html
import json
import re
from pathlib import Path
from urllib.parse import quote

import markdown

REPO_ROOT = Path(__file__).resolve().parent.parent
WEB_DIR = REPO_ROOT / "web"
DOCS_DIR = WEB_DIR / "docs"
BASE_URL = "https://msteinmn.github.io/aim-65-neo"
OG_IMAGE = f"{BASE_URL}/assets/img/AIM-65_NEO.jpeg"

DISPLAY_NAMES = {
    "README.md": "Overview",
    "MONITOR.md": "Monitor",
    "SD-DOS.md": "SD-DOS",
    "FORTRAN/FORTRAN77.md": "Fortran 77",
}

DIR_DISPLAY_NAMES = {
    "FORTRAN": "Fortran",
}

PROJECT_LINKS = [
    ("https://github.com/msteinmn/aim-65-neo", "GitHub Repository"),
]

EXTERNAL_LINKS = [
    ("https://www.calypsi.cc/", "Calypsi Toolchain"),
    ("http://retro.hansotten.nl/6502-sbc/aim-65/aim-65/", "AIM-65 Retro Archive"),
    ("http://retro.hansotten.nl/uploads/books/Programmingthe65816_ProgManual%201986.pdf", "Programming the 65816"),
]


def sort_files(files: list[str]) -> list[str]:
    return sorted(files, key=lambda f: (0 if f.lower() == "readme.md" else 1, f.lower()))


def format_name(rel_path: str) -> str:
    if rel_path in DISPLAY_NAMES:
        return DISPLAY_NAMES[rel_path]
    base = rel_path.split("/")[-1]
    base = re.sub(r"\.(md|pdf)$", "", base, flags=re.I)
    return re.sub(r"[-_]", " ", base).title()


def format_dir_name(name: str) -> str:
    if name in DIR_DISPLAY_NAMES:
        return DIR_DISPLAY_NAMES[name]
    return re.sub(r"[-_]", " ", name).title()


def md_to_html_rel(rel_md: str) -> str:
    return re.sub(r"\.md$", ".html", rel_md, flags=re.I)


def url_encode_path(rel_path: str) -> str:
    return "/".join(quote(part) for part in rel_path.split("/"))


def extract_title_and_desc(md_text: str, fallback_title: str) -> tuple[str, str]:
    title = fallback_title
    m = re.search(r"^#\s+(.+)$", md_text, flags=re.M)
    if m:
        title = re.sub(r"[`*_~]", "", m.group(1)).strip()

    desc = f"{title} — AIM-65 NEO 65C816 single-board computer documentation."
    for block in re.split(r"\n\s*\n", md_text):
        b = block.strip()
        if not b or b.startswith(("#", "```", "|", "-", "*", ">", "---", "<")):
            continue
        clean = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", b)
        clean = re.sub(r"[`*_~]", "", clean)
        clean = re.sub(r"\s+", " ", clean).strip()
        if len(clean) >= 30:
            desc = clean[:157].rstrip(" .,;:") + ("..." if len(clean) > 157 else "")
            break
    return title, desc


def scan_docs() -> dict:
    top_md = sort_files([p.name for p in DOCS_DIR.iterdir() if p.is_file() and p.suffix.lower() == ".md"])
    top_pdf = sort_files([p.name for p in DOCS_DIR.iterdir() if p.is_file() and p.suffix.lower() == ".pdf"])
    sections = []
    for sub in sorted([p for p in DOCS_DIR.iterdir() if p.is_dir()], key=lambda p: p.name.lower()):
        s_md = sort_files([p.name for p in sub.iterdir() if p.is_file() and p.suffix.lower() == ".md"])
        s_pdf = sort_files([p.name for p in sub.iterdir() if p.is_file() and p.suffix.lower() == ".pdf"])
        if s_md or s_pdf:
            sections.append({"name": sub.name, "md": s_md, "pdf": s_pdf})
    return {"md": top_md, "pdf": top_pdf, "sections": sections}


def render_sidebar_html(manifest: dict, current_rel_md: str, rel_root: str) -> str:
    parts: list[str] = []

    def md_li(rel_md: str) -> str:
        active = " active" if rel_md == current_rel_md else ""
        href = f"{rel_root}docs/{url_encode_path(md_to_html_rel(rel_md))}"
        return f'<li><a class="doc-link{active}" href="{href}">{html.escape(format_name(rel_md))}</a></li>'

    def pdf_li(rel_pdf: str) -> str:
        href = f"{rel_root}docs.html?file=./docs/{url_encode_path(rel_pdf)}"
        return (
            f'<li><a class="doc-link pdf-link" href="{href}">'
            f'<span>{html.escape(format_name(rel_pdf))}</span>'
            f'<span class="pdf-badge">PDF</span></a></li>'
        )

    if manifest["md"] or manifest["pdf"]:
        items = [md_li(f) for f in manifest["md"]] + [pdf_li(f) for f in manifest["pdf"]]
        parts.append("<ul>" + "".join(items) + "</ul>")

    for sec in manifest["sections"]:
        name = sec["name"]
        items = [md_li(f"{name}/{f}") for f in sec["md"]] + [pdf_li(f"{name}/{f}") for f in sec["pdf"]]
        parts.append(
            f'<details class="doc-section" open>'
            f'<summary>{html.escape(format_dir_name(name))}</summary>'
            f'<ul>{"".join(items)}</ul></details>'
        )

    def link_sec(heading: str, links: list[tuple[str, str]]) -> str:
        lis = "".join(
            f'<li><a class="ext-link" href="{u}" target="_blank" rel="noopener noreferrer">{html.escape(t)}</a></li>'
            for u, t in links
        )
        return f'<div class="link-section"><h3>{html.escape(heading)}</h3><ul>{lis}</ul></div>'

    parts.append(
        '<div class="sidebar-bottom">'
        + link_sec("Project", PROJECT_LINKS)
        + link_sec("External Resources", EXTERNAL_LINKS)
        + "</div>"
    )
    return "".join(parts)


def extract_docs_css() -> str:
    docs_html = (WEB_DIR / "docs.html").read_text(encoding="utf-8")
    m = re.search(r"<style>(.*?)</style>", docs_html, flags=re.S)
    return m.group(1) if m else ""


SEARCH_JS = r'''
(function(){
  const box = document.getElementById('search-box');
  const input = document.getElementById('doc-search');
  const clearBtn = document.getElementById('search-clear');
  const panel = document.getElementById('search-results');
  const content = document.getElementById('content');
  if (!box || !input || !panel || !content) return;
  let marks = [], curIdx = -1;
  const esc = s => s.replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');
  const escRe = s => s.replace(/[.*+?^${}()|[\]\\]/g,'\\$&');
  function clearHighlights(){
    content.querySelectorAll('mark.doc-hl').forEach(m => {
      const p = m.parentNode; if (!p) return;
      p.replaceChild(document.createTextNode(m.textContent), m); p.normalize();
    });
    marks = []; curIdx = -1;
  }
  function nearestHeading(el, body){
    let cur = el;
    while (cur && cur !== body){
      let prev = cur.previousElementSibling;
      while (prev){ if (/^H[1-6]$/.test(prev.tagName)) return prev.textContent.trim(); prev = prev.previousElementSibling; }
      cur = cur.parentElement;
    }
    return '';
  }
  function jumpTo(idx){
    if (!marks.length) return;
    idx = ((idx % marks.length) + marks.length) % marks.length;
    if (curIdx >= 0 && marks[curIdx]) marks[curIdx].classList.remove('doc-hl-cur');
    curIdx = idx;
    const el = marks[curIdx];
    el.classList.add('doc-hl-cur');
    const top = el.getBoundingClientRect().top - content.getBoundingClientRect().top + content.scrollTop - content.clientHeight * 0.3;
    content.scrollTo({ top: Math.max(0, top), behavior: 'smooth' });
  }
  function runSearch(openPanel){
    const raw = input.value.trim();
    clearBtn.hidden = !input.value;
    clearHighlights();
    if (!raw){ panel.hidden = true; return; }
    const body = content.querySelector('.md-body');
    if (!body) return;
    const re = new RegExp(escRe(raw), 'gi');
    const walker = document.createTreeWalker(body, NodeFilter.SHOW_TEXT);
    const nodes = []; let n;
    while ((n = walker.nextNode())) if (n.nodeValue && re.test(n.nodeValue)){ re.lastIndex = 0; nodes.push(n); }
    for (const tn of nodes){
      const val = tn.nodeValue, frag = document.createDocumentFragment();
      let last = 0, m; re.lastIndex = 0;
      while ((m = re.exec(val)) !== null){
        if (m.index > last) frag.appendChild(document.createTextNode(val.slice(last, m.index)));
        const mark = document.createElement('mark'); mark.className = 'doc-hl'; mark.textContent = m[0];
        frag.appendChild(mark); marks.push(mark); last = m.index + m[0].length;
      }
      if (last < val.length) frag.appendChild(document.createTextNode(val.slice(last)));
      tn.parentNode.replaceChild(frag, tn);
    }
    if (!marks.length){
      if (openPanel){ panel.innerHTML = '<div class="sr-msg">No matches for "' + esc(raw) + '"</div>'; panel.hidden = false; }
      return;
    }
    const hlRe = new RegExp('(' + escRe(raw) + ')', 'gi');
    panel.innerHTML = '<div class="sr-meta">' + marks.length + (marks.length === 1 ? ' match' : ' matches') + ' in this document</div>' +
      marks.map((mark, i) => {
        const blk = mark.closest('h1,h2,h3,h4,h5,h6,p,li,td,th,pre,blockquote') || mark.parentElement;
        const sec = /^H[1-6]$/.test(blk.tagName) ? blk.textContent.trim() : nearestHeading(blk, body);
        const rawTxt = blk.textContent.replace(/\s+/g, ' ');
        const r = document.createRange(); r.setStart(blk, 0); r.setEndBefore(mark);
        const pos = r.toString().replace(/\s+/g, ' ').length;
        const start = Math.max(0, pos - 40), end = Math.min(rawTxt.length, pos + raw.length + 100);
        const snip = (start > 0 ? '…' : '') + rawTxt.slice(start, end).trim() + (end < rawTxt.length ? '…' : '');
        return '<button type="button" class="sr-item" data-i="' + i + '">' +
          (sec ? '<div class="sr-title">' + esc(sec) + '</div>' : '') +
          '<div class="sr-snip">' + esc(snip).replace(hlRe, '<mark>$1</mark>') + '</div></button>';
      }).join('');
    if (openPanel) panel.hidden = false;
    panel.querySelectorAll('.sr-item').forEach((btn, i) => btn.addEventListener('click', () => { panel.hidden = true; jumpTo(i); }));
  }
  input.addEventListener('input', () => runSearch(true));
  input.addEventListener('focus', () => { if (input.value.trim()) panel.hidden = false; });
  clearBtn.addEventListener('click', () => { input.value = ''; clearBtn.hidden = true; panel.hidden = true; clearHighlights(); input.focus(); });
  input.addEventListener('keydown', e => {
    if (e.key === 'Escape') panel.hidden = true;
    else if (e.key === 'Enter' && marks.length){ e.preventDefault(); panel.hidden = true; jumpTo(e.shiftKey ? curIdx - 1 : curIdx + 1); }
  });
  document.addEventListener('click', e => { if (!box.contains(e.target)) panel.hidden = true; });
})();
'''


def render_static_doc(rel_md: str, manifest: dict, docs_css: str) -> str:
    md_path = DOCS_DIR / rel_md
    md_text = md_path.read_text(encoding="utf-8")
    title, desc = extract_title_and_desc(md_text, format_name(rel_md))
    body_html = markdown.markdown(md_text, extensions=["tables", "fenced_code", "toc", "sane_lists"])

    depth = rel_md.count("/") + 1
    rel_root = "../" * depth
    rel_html = md_to_html_rel(rel_md)
    canonical = f"{BASE_URL}/docs/{url_encode_path(rel_html)}"
    raw_name = rel_md.split("/")[-1]
    sidebar_html = render_sidebar_html(manifest, rel_md, rel_root)

    ld_json = json.dumps({
        "@context": "[https://schema.org](https://schema.org)",
        "@type": "TechArticle",
        "headline": title,
        "description": desc,
        "url": canonical,
        "image": OG_IMAGE,
        "isPartOf": {"@type": "WebSite", "name": "AIM-65 NEO", "url": f"{BASE_URL}/"},
    })

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>{html.escape(title)} — AIM-65 NEO Documentation</title>
  <meta name="description" content="{html.escape(desc)}">
  <link rel="canonical" href="{canonical}">
  <meta property="og:type" content="article">
  <meta property="og:title" content="{html.escape(title)} — AIM-65 NEO Documentation">
  <meta property="og:description" content="{html.escape(desc)}">
  <meta property="og:url" content="{canonical}">
  <meta property="og:image" content="{OG_IMAGE}">
  <meta name="twitter:card" content="summary_large_image">
  <link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='[http://www.w3.org/2000/svg](http://www.w3.org/2000/svg)' viewBox='0 0 32 32'%3E%3Crect width='32' height='32' rx='7' fill='%2304070c'/%3E%3Ccircle cx='16' cy='16' r='6' fill='%233ffb8c'/%3E%3C/svg%3E">
  <link rel="preconnect" href="[https://fonts.googleapis.com](https://fonts.googleapis.com)">
  <link rel="preconnect" href="[https://fonts.gstatic.com](https://fonts.gstatic.com)" crossorigin>
  <link href="[https://fonts.googleapis.com/css2?family=Exo:ital,wght@0,100..900;1,100..900&amp;display=swap](https://fonts.googleapis.com/css2?family=Exo:ital,wght@0,100..900;1,100..900&amp;display=swap)" rel="stylesheet">
  <script type="application/ld+json">{ld_json}</script>
  <style>{docs_css}</style>
  <link rel="stylesheet" href="{rel_root}assets/css/exo.css">
</head>
<body>
  <header>
    <a href="{rel_root}index.html" class="home-link">← AIM-65 NEO Home</a>
    <h1>Documentation — AIM-65 NEO</h1>
    <div class="search-box" id="search-box">
      <input type="search" id="doc-search" placeholder="Search this document…" autocomplete="off" aria-label="Search documentation">
      <button type="button" id="search-clear" aria-label="Clear search" hidden>×</button>
      <div id="search-results" hidden></div>
    </div>
    <a href="{quote(raw_name)}" class="source-link" id="source-link">View Raw: {html.escape(raw_name)}</a>
  </header>
  <div class="layout">
    <nav id="sidebar">
      <h3>Documentation</h3>
      <div id="doc-list">{sidebar_html}</div>
    </nav>
    <main id="content">
      <div class="md-body">{body_html}</div>
    </main>
  </div>
  <footer>AIM-65 NEO • Open-Source Hardware &amp; Software Educational Platform</footer>
  <script>{SEARCH_JS}</script>
</body>
</html>
"""


def main() -> None:
    manifest = scan_docs()
    (DOCS_DIR / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

    docs_css = extract_docs_css()
    all_md = list(manifest["md"]) + [
        f"{sec['name']}/{f}" for sec in manifest["sections"] for f in sec["md"]
    ]

    today = datetime.date.today().isoformat()
    sitemap_urls = [
        (f"{BASE_URL}/", "1.0"),
        (f"{BASE_URL}/technical.html", "0.9"),
        (f"{BASE_URL}/docs.html", "0.8"),
    ]

    for rel_md in all_md:
        out_html = DOCS_DIR / md_to_html_rel(rel_md)
        out_html.write_text(render_static_doc(rel_md, manifest, docs_css), encoding="utf-8")
        sitemap_urls.append((f"{BASE_URL}/docs/{url_encode_path(md_to_html_rel(rel_md))}", "0.7"))

    (WEB_DIR / "robots.txt").write_text(
        f"User-agent: *\nAllow: /\n\nSitemap: {BASE_URL}/sitemap.xml\n",
        encoding="utf-8",
    )

    url_entries = "\n".join(
        f"  <url><loc>{u}</loc><lastmod>{today}</lastmod><priority>{p}</priority></url>"
        for u, p in sitemap_urls
    )
    (WEB_DIR / "sitemap.xml").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="[http://www.sitemaps.org/schemas/sitemap/0.9](http://www.sitemaps.org/schemas/sitemap/0.9)">\n'
        f"{url_entries}\n"
        "</urlset>\n",
        encoding="utf-8",
    )
    print(f"[OK] Generated manifest.json, {len(all_md)} static doc HTML pages, robots.txt, and sitemap.xml")


if __name__ == "__main__":
    main()
