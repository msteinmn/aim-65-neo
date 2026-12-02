#!/usr/bin/env python3
"""Insert a 'back to home' link into docs.html."""
import sys

PATH = "docs.html"

CSS_AFTER = "header h1 {"     # insert home-link CSS right after this rule
HOME_CSS = (
    "    header .home-link {\n"
    "      font-size: 13px;\n"
    "      color: var(--accent);\n"
    "      text-decoration: none;\n"
    "      white-space: nowrap;\n"
    "    }\n"
    "    header .home-link:hover { text-decoration: underline; }\n"
)

H1_MARKER = "<h1>"            # insert the link just before the header title
HOME_A = '    <a href="index.html" class="home-link">\u2190 AIM-65 NEO Home</a>\n'

with open(PATH, encoding="utf-8") as f:
    lines = f.readlines()

out, css_done, html_done = [], False, False
for ln in lines:
    if not html_done and H1_MARKER in ln:
        out.append(HOME_A)
        html_done = True
    out.append(ln)
    if not css_done and CSS_AFTER in ln:
        out.append(HOME_CSS)
        css_done = True

if not css_done:  sys.exit("ERROR: could not find 'header h1 {' CSS rule")
if not html_done: sys.exit("ERROR: could not find '<h1>' header element")

with open(PATH, "w", encoding="utf-8") as f:
    f.writelines(out)
print("OK: added home link (CSS + header)")
