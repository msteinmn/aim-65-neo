"""Tests for FAT 8.3 wildcard (* and ?) support in AIM-65 SD-DOS."""

import shutil
from pathlib import Path

from conftest import AIM65TestHarness, DEFAULT_ROM_DIR
from test_os_commands import _stage_file_via_monitor_dump


def test_fat_norm_83_wildcard_expansion(sd_sandbox) -> None:
    """Verify FAT_NORM_83 expands '*' and '?' and sets SD_PATH_FLAGS bit 3."""
    cases = [
        ("*",           b"???????????", True),
        ("*.*",         b"???????????", True),
        ("*.pgz",       b"????????PGZ", True),
        ("test?.txt",   b"TEST?   TXT", True),
        ("a*b.c",       b"A???????C  ", True),
        ("hello.txt",   b"HELLO   TXT", False),
    ]

    name_addr = sd_sandbox.sym("NAME")
    buf_addr = sd_sandbox.sym("FAT_NAME_BUF")
    flags_addr = sd_sandbox.sym("SD_PATH_FLAGS")

    for raw, expected, want_wild in cases:
        padded = raw.encode("ascii").ljust(11, b" ")[:11]
        for i, b in enumerate(padded):
            sd_sandbox.write_u8(name_addr + i, b)
        sd_sandbox.write_u8(flags_addr, 0)

        res = sd_sandbox.call("FAT_NORM_83")
        assert not res.carry, f"FAT_NORM_83 failed for {raw!r}"

        actual = bytes(sd_sandbox.read_u8(buf_addr + i) for i in range(11))
        assert actual == expected, f"{raw!r}: expected {expected!r}, got {actual!r}"

        flags = sd_sandbox.read_u8(flags_addr)
        assert bool(flags & 0x08) == want_wild, f"{raw!r}: wildcard flag mismatch (0x{flags:02X})"


def test_ls_and_rm_wildcards_and_guards(tmp_path: Path) -> None:
    """Verify LS/RM wildcard matching across directories and rejection in single-file commands."""
    sd_copy = tmp_path / "os_sd.img"
    shutil.copy2("build/os_sd.img", sd_copy)

    with AIM65TestHarness.from_rom_dir(str(DEFAULT_ROM_DIR), sd_image=str(sd_copy)) as aim65:
        aim65.boot()

        # Enter SD> shell and create directory structure
        aim65.send(">")
        aim65.expect("SD>")
        aim65.send("MKDIR SUB\r")
        aim65.expect("SD>")
        aim65.send("\x1b")
        aim65.expect("<")

        # Stage test files in root and /SUB
        _stage_file_via_monitor_dump(aim65, "ALPHA.TXT", b"AAA")
        _stage_file_via_monitor_dump(aim65, "ALPH1.TXT", b"A11")
        _stage_file_via_monitor_dump(aim65, "BETA.TMP",  b"BBB")
        _stage_file_via_monitor_dump(aim65, "GAMMA.TMP", b"GGG")
        _stage_file_via_monitor_dump(aim65, "/SUB/ONE.BIN", b"111")
        _stage_file_via_monitor_dump(aim65, "/SUB/TWO.BIN", b"222")
        _stage_file_via_monitor_dump(aim65, "/SUB/README.TXT", b"RRR")

        aim65.send(">")
        aim65.expect("SD>")

        # 1. LS *.TXT -> matches ALPHA.TXT and ALPH1.TXT, excludes *.TMP
        aim65.send("LS *.TXT\r")
        out = aim65.expect("SD>")
        assert "ALPHA" in out
        assert "ALPH1" in out
        assert "BETA" not in out
        assert "GAMMA" not in out

        # 2. LS ALPH?.TXT -> single-char '?' wildcard
        aim65.send("LS ALPH?.TXT\r")
        out = aim65.expect("SD>")
        assert "ALPHA" in out
        assert "ALPH1" in out

        # 3. LS /SUB/*.BIN -> path prefix + wildcard leaf
        aim65.send("LS /SUB/*.BIN\r")
        out = aim65.expect("SD>")
        assert "ONE" in out
        assert "TWO" in out
        assert "README" not in out

        # 4. Wildcards rejected in intermediate path segments & single-file commands
        for bad_cmd in ("LS S*/*.BIN", "CD S*", "MKDIR *.DIR", "CAT *.TXT", "HEX *.TXT"):
            aim65.send(f"{bad_cmd}\r")
            out = aim65.expect("SD>")
            assert "?" in out, f"Expected '?' error for {bad_cmd!r}, got {out!r}"

        # 5. RM *.TMP -> deletes BETA.TMP and GAMMA.TMP, preserves *.TXT and SUB/
        aim65.send("RM *.TMP\r")
        out = aim65.expect("SD>")
        assert "NOT FOUND" not in out
        assert "SD ERR" not in out

        aim65.send("LS\r")
        out = aim65.expect("SD>")
        assert "BETA" not in out
        assert "GAMMA" not in out
        assert "ALPHA" in out
        assert "SUB" in out

        # 6. RM *.TMP again -> zero matches prints NOT FOUND
        aim65.send("RM *.TMP\r")
        out = aim65.expect("SD>")
        assert "NOT FOUND" in out
