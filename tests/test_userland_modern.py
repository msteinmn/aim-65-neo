"""Host C99 + FUZIX binary tests for modernized Phase 1 userland utilities:
  - fuzix/userland/grep.c  (grep / fgrep)
  - fuzix/userland/ls.c    (ls / la)
  - fuzix/userland/find.c  (find)
"""
from __future__ import annotations

import os
import shutil
import struct
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
USERLAND = ROOT / "fuzix" / "userland"
BIN_DIR = USERLAND / "bin"


@pytest.fixture(scope="module")
def host_bins(tmp_path_factory: pytest.TempPathFactory) -> Path:
    cc = shutil.which("cc") or shutil.which("gcc")
    if not cc:
        pytest.skip("No host C compiler found")
    out = tmp_path_factory.mktemp("userland_host_bins")
    specs = [
        ("grep", USERLAND / "grep.c", ["-DGREP_HOST_BUILD"]),
        ("ls",   USERLAND / "ls.c",   []),
        ("find", USERLAND / "find.c", []),
    ]
    for name, src, extra in specs:
        cmd = [
            cc, "-std=c99", "-D_POSIX_C_SOURCE=200809L",
            "-Wall", "-Wextra", "-Werror", "-pedantic", "-O2",
            *extra, "-o", str(out / name), str(src),
        ]
        res = subprocess.run(cmd, capture_output=True, text=True)
        assert res.returncode == 0, f"Host compile failed for {name}:\n{res.stderr}"
    os.link(out / "ls", out / "la")
    os.link(out / "grep", out / "fgrep")
    return out


@pytest.fixture(scope="module")
def sample_tree(tmp_path_factory: pytest.TempPathFactory) -> Path:
    tree = tmp_path_factory.mktemp("sample_tree")
    (tree / "sub" / "deep").mkdir(parents=True)
    (tree / "empty_dir").mkdir()
    (tree / ".hidden").write_text("secret line\nfoo bar\n", encoding="utf-8")
    (tree / "alpha.txt").write_text(
        "Hello World\nfoo bar\nfoobar\nline 4\nline 5\nFOO end\n", encoding="utf-8"
    )
    (tree / "beta.c").write_text(
        "int main(void) {\n    /* foo */\n    return 0;\n}\n", encoding="utf-8"
    )
    (tree / "sub" / "gamma.H").write_text(
        "alpha\nbeta\ngamma\ndelta\nepsilon\n", encoding="utf-8"
    )
    (tree / "sub" / "deep" / "zero.txt").write_text("", encoding="utf-8")
    (tree / "sub" / "bin.dat").write_bytes(b"hello\x00world\nfoo\n")
    os.chmod(tree / "beta.c", 0o755)
    return tree


def _run(bins: Path, name: str, *args: str, stdin_data: str | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(bins / name), *args],
        input=stdin_data,
        capture_output=True,
        text=True,
    )


def test_grep_recursive_word_count_max_context(host_bins: Path, sample_tree: Path) -> None:
    r = _run(host_bins, "grep", "-rn", "foo", str(sample_tree))
    assert r.returncode == 0
    assert "alpha.txt:2:foo bar" in r.stdout
    assert "beta.c:2:    /* foo */" in r.stdout
    assert "Binary file" in r.stdout and "bin.dat matches" in r.stdout

    r = _run(host_bins, "grep", "-nw", "foo", str(sample_tree / "alpha.txt"))
    assert r.stdout.strip() == "2:foo bar"

    r = _run(host_bins, "grep", "-ic", "foo", str(sample_tree / "alpha.txt"))
    assert r.stdout.strip() == "3"

    r = _run(host_bins, "grep", "-i", "-m", "2", "foo", str(sample_tree / "alpha.txt"))
    assert len(r.stdout.strip().splitlines()) == 2

    r = _run(host_bins, "grep", "-F", "/* foo */", str(sample_tree / "beta.c"))
    assert r.returncode == 0 and "/* foo */" in r.stdout

    r = _run(host_bins, "fgrep", "/* foo */", str(sample_tree / "beta.c"))
    assert r.returncode == 0 and "/* foo */" in r.stdout

    r = _run(host_bins, "grep", "-n", "-C", "1", "alpha|epsilon", str(sample_tree / "sub" / "gamma.H"))
    assert r.stdout == "1:alpha\n2-beta\n--\n4-delta\n5:epsilon\n"

    r = _run(host_bins, "grep", "-q", "World", str(sample_tree / "alpha.txt"))
    assert r.returncode == 0 and r.stdout == ""
    r = _run(host_bins, "grep", "-q", "NO_SUCH_TEXT", str(sample_tree / "alpha.txt"))
    assert r.returncode == 1 and r.stdout == ""

    r = _run(host_bins, "grep", "-e", "World", "-e", "end", str(sample_tree / "alpha.txt"))
    assert len(r.stdout.strip().splitlines()) == 2

    r = _run(host_bins, "grep", "-l", "return", str(sample_tree / "alpha.txt"), str(sample_tree / "beta.c"))
    assert r.stdout.strip().endswith("beta.c")
    r = _run(host_bins, "grep", "-L", "return", str(sample_tree / "alpha.txt"), str(sample_tree / "beta.c"))
    assert r.stdout.strip().endswith("alpha.txt")

    r = _run(host_bins, "grep", "-n", "two", stdin_data="one\ntwo\nthree\n")
    assert r.stdout.strip() == "2:two"


def test_ls_and_la_flags(host_bins: Path, sample_tree: Path) -> None:
    r = _run(host_bins, "ls", str(sample_tree))
    assert r.returncode == 0
    assert ".hidden" not in r.stdout and "alpha.txt" in r.stdout

    r = _run(host_bins, "ls", "-A", str(sample_tree))
    assert ".hidden" in r.stdout
    assert "\n.\n" not in ("\n" + r.stdout)

    r = _run(host_bins, "la", str(sample_tree))
    assert r.returncode == 0
    assert ".hidden" in r.stdout and "total " in r.stdout and "drwx" in r.stdout

    r = _run(host_bins, "ls", "-laFh", str(sample_tree))
    assert "beta.c*" in r.stdout and "sub/" in r.stdout

    r = _run(host_bins, "ls", "-R", str(sample_tree))
    assert "gamma.H" in r.stdout and "zero.txt" in r.stdout

    r = _run(host_bins, "ls", "-d", str(sample_tree))
    assert r.stdout.strip() == str(sample_tree)


def test_find_predicates_and_readonly_guard(host_bins: Path, sample_tree: Path) -> None:
    r = _run(host_bins, "find", str(sample_tree), "-maxdepth", "1", "-type", "f")
    assert r.returncode == 0
    assert "alpha.txt" in r.stdout and "gamma.H" not in r.stdout

    r = _run(host_bins, "find", str(sample_tree), "-mindepth", "2", "-type", "f")
    assert "gamma.H" in r.stdout and "alpha.txt" not in r.stdout

    r = _run(host_bins, "find", str(sample_tree), "-iname", "*.h")
    assert r.stdout.strip().endswith("gamma.H")

    r = _run(host_bins, "find", str(sample_tree), "-empty")
    lines = r.stdout.strip().splitlines()
    assert any(x.endswith("empty_dir") for x in lines)
    assert any(x.endswith("zero.txt") for x in lines)

    r = _run(host_bins, "find", str(sample_tree), "-type", "f", "!", "-name", "*.txt")
    assert "alpha.txt" not in r.stdout and "beta.c" in r.stdout

    r = _run(host_bins, "find", str(sample_tree), "-type", "f", "-size", "+30c")
    assert "alpha.txt" in r.stdout and "zero.txt" not in r.stdout

    r = _run(host_bins, "find", str(sample_tree), "-name", "[ab]*")
    assert "alpha.txt" in r.stdout and "beta.c" in r.stdout and "gamma.H" not in r.stdout

    r = _run(host_bins, "find", str(sample_tree), "-exec", "rm", "{}", ";")
    assert r.returncode == 2 and "unknown predicate" in r.stderr


@pytest.mark.parametrize("bin_name", ["grep.bin", "ls.bin", "find.bin"])
def test_fuzix_single_bank_headers(bin_name: str) -> None:
    bp = BIN_DIR / bin_name
    if not bp.is_file():
        pytest.skip(f"{bp} not built yet")
    hdr = bp.read_bytes()[:16]
    magic = struct.unpack_from("<H", hdr, 0)[0]
    base = hdr[4] * 256
    a_text, a_data, a_bss = struct.unpack_from("<HHH", hdr, 6)
    end = base + a_text + a_data + a_bss
    assert magic == 0x80A8, f"{bin_name} expected single-bank 0x80A8, got 0x{magic:04X}"
    assert end <= 0xE400, f"{bin_name} end=0x{end:04X} exceeds 0xE400 headroom guard"
