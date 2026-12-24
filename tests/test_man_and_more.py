"""Regression tests for fuzix/patches/17-util-more-marksman-fixes.patch:
  1. Verifies patched more.c ignores ANSI CSI/ESC escapes when counting columns,
     does not double-count 80-col lines, and never prints --More-- mid-line or
     inside an escape sequence.
  2. Audits ALL man pages in fuzix/man/src/ rendered through host_marksman
     for bracket explosions, lost brackets, stripped intraword underscores, and
     glued unordered-list bullets.
"""
from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
FUZIX = ROOT / "fuzix"
UPSTREAM = FUZIX / "upstream" / "fuzix-65816"
MORE_C = UPSTREAM / "Applications" / "util" / "more.c"
HOST_MARKSMAN = FUZIX / "build" / "host_marksman"
MAN_SRC = FUZIX / "man" / "src"
PATCH_17 = FUZIX / "patches" / "17-util-more-marksman-fixes.patch"

ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def test_patch17_exists_and_documented() -> None:
    assert PATCH_17.is_file(), f"Missing {PATCH_17}"
    p_txt = PATCH_17.read_text(encoding="utf-8")
    assert "Applications/util/more.c" in p_txt
    assert "Applications/util/marksman.c" in p_txt
    rd = (FUZIX / "patches" / "README.md").read_text(encoding="utf-8")
    assert "17-util-more-marksman-fixes.patch" in rd


def test_patched_more_ansi_and_80col_paging(tmp_path: Path) -> None:
    cc = shutil.which("cc") or shutil.which("gcc")
    if not cc:
        pytest.skip("No host C compiler")
    if not MORE_C.is_file():
        pytest.skip(f"Missing {MORE_C}")

    more_src = MORE_C.read_text(encoding="utf-8")
    assert "more_prompt" in more_src, "17-util-more-marksman-fixes.patch not applied to more.c"

    harness = (
        '#include <stdio.h>\n'
        '#include <unistd.h>\n'
        'static ssize_t test_tty_read(int fd, void *buf, size_t n) {\n'
        '    (void)fd; (void)n;\n'
        '    ((char *)buf)[0] = \'\\n\';\n'
        '    putchar(\'\\n\');\n'
        '    return 1;\n'
        '}\n'
        '#define read test_tty_read\n'
        '#define main more_orig_main\n'
        + more_src
        + '\n#undef main\n'
        'int main(void) { more(stdin); return 0; }\n'
    )
    c_path = tmp_path / "test_more.c"
    b_path = tmp_path / "test_more"
    c_path.write_text(harness, encoding="utf-8")
    r = subprocess.run([cc, "-O2", "-o", str(b_path), str(c_path)], capture_output=True, text=True)
    assert r.returncode == 0, f"Compiling more.c harness failed:\n{r.stderr}"

    # 1. Heavy ANSI escapes (raw line > 100 bytes, visible < 60 cols)
    ansi_in = "".join(
        f"       \033[1mOPT{i:02d}\033[0m: \033[1m--flag-{i:02d}\033[0m \033[4mval\033[0m text\n"
        for i in range(1, 31)
    )
    out1 = subprocess.run([str(b_path)], input=ansi_in, capture_output=True, text=True, check=True).stdout
    assert [ln for ln in out1.splitlines() if "--More--" in ln] == ["--More--"]
    i1 = out1.index("--More--")
    assert "OPT23" in out1[:i1] and "OPT24" in out1[i1:]

    # 2. Exact 80 visible cols + ANSI + '\n' (must count as 1 row, not 2)
    exact80 = "".join(f"\033[1mL{i:02d}\033[0m" + ("X" * 77) + "\033[0m\n" for i in range(1, 31))
    out2 = subprocess.run([str(b_path)], input=exact80, capture_output=True, text=True, check=True).stdout
    assert [ln for ln in out2.splitlines() if "--More--" in ln] == ["--More--"]
    i2 = out2.index("--More--")
    assert "L23" in out2[:i2] and "L24" in out2[i2:]

    # 3. ANSI escape sequence immediately at col 80 (former `ore--` bug)
    edge = ("A\n" * 22) + ("X" * 79) + "\033[1mY\033[0m\nNEXT\n"
    out3 = subprocess.run([str(b_path)], input=edge, capture_output=True, text=True, check=True).stdout
    assert "\033[1mY\033[0m\n--More--\nNEXT" in out3

    # 4. Long unwrapped line (> 23 * 80 chars) preserves pending 1841st char
    long_in = ("A" * 1839) + "Z" + "B" + ("C" * 50) + "\n"
    out4 = subprocess.run([str(b_path)], input=long_in, capture_output=True, text=True, check=True).stdout
    assert "Z\n--More--\nBC" in out4


def test_all_man_pages_render_cleanly_via_marksman() -> None:
    if not HOST_MARKSMAN.is_file():
        pytest.skip(f"Missing {HOST_MARKSMAN}; build fuzix man corpus first")

    pages = sorted(p for p in MAN_SRC.rglob("*") if p.is_file() and re.search(r"\.[1-8]$", p.name))
    assert len(pages) >= 100

    failures: list[str] = []
    for p in pages:
        raw = p.read_text(encoding="utf-8", errors="ignore")
        r = subprocess.run([str(HOST_MARKSMAN), "-W", "80", str(p)], capture_output=True, text=True)
        assert r.returncode == 0, f"marksman failed on {p}: {r.stderr}"
        out = ANSI_RE.sub("", r.stdout)

        rel = str(p.relative_to(MAN_SRC))
        if len(raw) > 80 and len(out) > len(raw) * 2.0 + 300:
            failures.append(f"{rel}: output bloat ({len(raw)}B -> {len(out)}B)")
        if re.search(r"(.{24,})\s+\1", out):
            failures.append(f"{rel}: repeated text loop")

        bad_dash = re.findall(r"^\s+--(?:[A-Za-z0-9](?:[^A-Za-z0-9-]|$)|-[a-z])", out, flags=re.M)
        if bad_dash:
            failures.append(f"{rel}: glued bullet dash {bad_dash[0].strip()!r}")

        if re.search(r"^\s+\*/\S+", out, flags=re.M):
            failures.append(f"{rel}: glued bullet asterisk")

        in_under = set(re.findall(r"\b[A-Za-z][A-Za-z0-9]*_[A-Za-z0-9_]+\b", raw))
        missing_u = [u for u in sorted(in_under) if u not in out and u.replace("_", "") in out]
        if missing_u:
            failures.append(f"{rel}: lost underscores {missing_u[:3]}")

        raw_no_links = re.sub(r"!?\[[^\]]+\]\([^)]+\)", "", raw)
        if raw_no_links.count("[") > 0 and out.count("[") < raw_no_links.count("["):
            failures.append(
                f"{rel}: lost '[' brackets ({raw_no_links.count('[')} -> {out.count('[')})"
            )

    assert not failures, "Man page formatting regressions:\n  " + "\n  ".join(failures)
