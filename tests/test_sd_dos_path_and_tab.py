"""
Tests for AIM-65 SD-DOS multi-segment path parser and path-only TAB completion.
"""
from __future__ import annotations


def _run_sd_cmds(sd_sandbox, commands: list[str], max_steps: int = 4_000_000) -> str:
    """Enter SD_CMD_ENTRY, execute a sequence of commands, and exit with ESC."""
    payload = "".join(f"{cmd}\r" for cmd in commands) + "\x1b"
    sd_sandbox.harness.console.reset()
    sd_sandbox.harness.send(payload.encode("ascii"))
    res = sd_sandbox.call("SD_CMD_ENTRY", dbr=0x00, max_steps=max_steps)
    assert res.dbr == 0x00
    return sd_sandbox.harness.console.unconsumed_text()


def _run_sd_raw(sd_sandbox, raw_input: bytes, max_steps: int = 4_000_000) -> str:
    """Send raw keystrokes (including TAB) to SD_CMD_ENTRY and return console output."""
    sd_sandbox.harness.console.reset()
    sd_sandbox.harness.send(raw_input)
    res = sd_sandbox.call("SD_CMD_ENTRY", dbr=0x00, max_steps=max_steps)
    assert res.dbr == 0x00
    return sd_sandbox.harness.console.unconsumed_text()


def _write_file(sd_sandbox, name: str, data: bytes) -> None:
    """Create a file in the current directory via SD_OPEN_OUT / SD_PUTC / SD_CLOSE_OUT."""
    sd_sandbox.harness.console.reset()
    sd_sandbox.harness.send(name.encode("ascii") + b"\r")
    res = sd_sandbox.call("SD_OPEN_OUT_ENTRY", dbr=0x00, max_steps=1_500_000)
    assert not res.carry, f"SD_OPEN_OUT failed for {name!r}"
    for b in data:
        sd_sandbox.call("SD_PUTC_ENTRY", a=b, dbr=0x00, max_steps=1_500_000)
    sd_sandbox.call("SD_CLOSE_OUT_ENTRY", dbr=0x00, max_steps=1_500_000)


def test_path_mkdir_cd_ls_and_dot_traversal(sd_sandbox):
    """Multi-segment MKDIR, CD, LS with absolute, relative, '.', '..', and trailing '/'."""
    out = _run_sd_cmds(
        sd_sandbox,
        [
            "MKDIR A",
            "MKDIR A/B",
            "MKDIR /A/B/C/",
            "LS /A/B",
            "CD A/B/C",
            "CD ../..",
            "LS",
            "CD /",
        ],
    )
    assert "C" in out
    assert "B" in out
    assert sd_sandbox.read_u16("FAT_CUR_DIR_CLUS") == 0


def test_path_cat_hex_rm_rmdir_across_directories(sd_sandbox):
    """CAT, HEX, RM, and RMDIR operate on files/dirs in other directories without changing CWD."""
    _run_sd_cmds(sd_sandbox, ["MKDIR DIR1", "MKDIR DIR1/SUB", "CD DIR1/SUB"])
    _write_file(sd_sandbox, "HELLO.TXT", b"AIM-65 NEO\r\n")
    _run_sd_cmds(sd_sandbox, ["CD /"])

    out_cat = _run_sd_cmds(sd_sandbox, ["CAT /DIR1/SUB/HELLO.TXT"])
    assert "AIM-65 NEO" in out_cat
    assert sd_sandbox.read_u16("FAT_CUR_DIR_CLUS") == 0

    out_hex = _run_sd_cmds(sd_sandbox, ["HEX DIR1/SUB/HELLO.TXT"])
    assert "0000: 41 49 4D 2D 36 35" in out_hex

    # Trailing slash on regular file must be rejected
    out_bad = _run_sd_cmds(sd_sandbox, ["RM DIR1/SUB/HELLO.TXT/"])
    assert "?" in out_bad

    # Remove file and empty subdir by path from root
    _run_sd_cmds(sd_sandbox, ["RM /DIR1/SUB/HELLO.TXT", "RMDIR /DIR1/SUB"])
    out_ls = _run_sd_cmds(sd_sandbox, ["LS /DIR1"])
    assert "SUB" not in out_ls


def test_path_cp_mv_cmp_cross_directory_and_dir_shorthand(sd_sandbox):
    """CP, MV, and CMP work across directories and support directory-target shorthand."""
    _run_sd_cmds(sd_sandbox, ["MKDIR SRC", "MKDIR DST", "CD SRC"])
    _write_file(sd_sandbox, "DATA.BIN", b"0123456789ABCDEF")
    _run_sd_cmds(sd_sandbox, ["CD /"])

    # CP with directory-target shorthand (trailing '/')
    _run_sd_cmds(sd_sandbox, ["CP /SRC/DATA.BIN /DST/"])
    out_cmp = _run_sd_cmds(sd_sandbox, ["CMP SRC/DATA.BIN DST/DATA.BIN"])
    assert "OK" in out_cmp

    # Cross-directory MV with directory-target shorthand (no trailing '/')
    _run_sd_cmds(sd_sandbox, ["MKDIR ARCHIVE", "MV /DST/DATA.BIN /ARCHIVE"])
    out_ls_dst = _run_sd_cmds(sd_sandbox, ["LS /DST"])
    out_ls_arc = _run_sd_cmds(sd_sandbox, ["LS /ARCHIVE"])
    assert "DATA     BIN" not in out_ls_dst
    assert "DATA     BIN" in out_ls_arc

    # Verify moved file content is intact
    out_cmp2 = _run_sd_cmds(sd_sandbox, ["CMP /SRC/DATA.BIN /ARCHIVE/DATA.BIN"])
    assert "OK" in out_cmp2


def test_tab_whitespace_and_path_only_completion(sd_sandbox):
    """TAB is ignored on command verbs, completes unique file/dir paths, and lists ambiguous matches."""
    _run_sd_cmds(sd_sandbox, ["MKDIR ALPHA", "MKDIR ALPHA/INNER"])
    _write_file(sd_sandbox, "ALPHA1.TXT", b"one")
    _write_file(sd_sandbox, "ALPHA2.TXT", b"two")
    _write_file(sd_sandbox, "UNIQUE.TXT", b"solo")

    # 1. TAB on command verb ("L\t") must NOT auto-complete the command
    out_verb = _run_sd_raw(sd_sandbox, b"L\tS\r\x1b")
    assert "UNIQUE   TXT" in out_verb

    # 2. TAB on unique file completes filename ("CAT UN\t" -> "CAT UNIQUE.TXT ")
    out_file = _run_sd_raw(sd_sandbox, b"CAT UN\t\r\x1b")
    assert "UNIQUE.TXT" in out_file
    assert "solo" in out_file

    # 3. TAB on unique subdirectory completes with trailing '/' and chains into subdir
    out_dir = _run_sd_raw(sd_sandbox, b"LS ALPHA/IN\t\r\x1b")
    assert "ALPHA/INNER/" in out_dir

    # 4. TAB on ambiguous prefix extends to LCP ("ALPHA") and second TAB lists candidates
    out_ambig = _run_sd_raw(sd_sandbox, b"CAT A\t\t\x1b")
    assert "ALPHA/" in out_ambig
    assert "ALPHA1.TXT" in out_ambig
    assert "ALPHA2.TXT" in out_ambig


def test_path_stream_io_and_reopen_across_directories(sd_sandbox):
    """SD_OPEN_OUT_ENTRY, SD_OPEN_IN_ENTRY, and SD_REOPEN_IN_ENTRY accept multi-segment paths."""
    _run_sd_cmds(sd_sandbox, ["MKDIR PROJ", "MKDIR PROJ/DATA", "CD /"])
    assert sd_sandbox.read_u16("FAT_CUR_DIR_CLUS") == 0

    # Write /PROJ/DATA/MSG.TXT from root without changing CWD
    payload = b"CROSS-DIR-STREAM"
    _write_file(sd_sandbox, "/PROJ/DATA/MSG.TXT", payload)
    assert sd_sandbox.read_u16("FAT_CUR_DIR_CLUS") == 0

    # Open and read back via relative path
    sd_sandbox.harness.console.reset()
    sd_sandbox.harness.send(b"PROJ/DATA/MSG.TXT\r")
    res = sd_sandbox.call("SD_OPEN_IN_ENTRY", dbr=0x00, max_steps=1_500_000)
    assert not res.carry

    got = bytearray()
    for _ in range(len(payload)):
        r = sd_sandbox.call("SD_GETC_ENTRY", dbr=0x00, max_steps=1_500_000)
        got.append(r.a & 0xFF)
    sd_sandbox.call("SD_CLOSE_IN_ENTRY", dbr=0x00, max_steps=1_500_000)
    assert bytes(got) == payload

    # Reopen from a different CWD and verify SD_IN_DIR_CLUS was preserved
    _run_sd_cmds(sd_sandbox, ["CD /PROJ"])
    res = sd_sandbox.call("SD_REOPEN_IN_ENTRY", dbr=0x00, max_steps=1_500_000)
    assert not res.carry
    r0 = sd_sandbox.call("SD_GETC_ENTRY", dbr=0x00, max_steps=1_500_000)
    sd_sandbox.call("SD_CLOSE_IN_ENTRY", dbr=0x00, max_steps=1_500_000)
    assert (r0.a & 0xFF) == payload[0]
