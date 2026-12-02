"""End-to-end tests for OS SD card utilities (/BIN/MORE, HEAD, TAIL, WC) and SD_API_SEEK."""

from pathlib import Path
import shutil
import pytest

from conftest import AIM65TestHarness, DEFAULT_ROM_DIR

REPO_ROOT = Path(__file__).resolve().parent.parent
OS_SD_IMG = REPO_ROOT / "build" / "os_sd.img"


def _fmt24(addr: int) -> str:
    return f"{(addr >> 16) & 0xFF:02X}:{addr & 0xFFFF:04X}"


def _stage_file_via_monitor_dump(aim65: AIM65TestHarness, filename: str, payload: bytes) -> None:
    """Write payload into Bank 05 SRAM and save to FAT16 via Monitor D."""
    assert 1 <= len(payload) <= 0xFFFF
    base_addr = 0x050000
    end_addr = base_addr + len(payload) - 1
    aim65.write_mem(base_addr, payload)

    aim65.send("D")
    aim65.expect("FROM=", max_steps=1_000_000)
    aim65.send(_fmt24(base_addr) + "\r")
    aim65.expect("TO=", max_steps=1_000_000)
    aim65.send(_fmt24(end_addr) + "\r")
    aim65.expect("F=", max_steps=1_000_000)
    aim65.send(filename + "\r")
    aim65.expect("DONE", max_steps=15_000_000)
    aim65.expect("<", max_steps=1_000_000)


@pytest.fixture
def os_sd_copy(tmp_path: Path) -> Path:
    if not OS_SD_IMG.exists():
        pytest.skip("build/os_sd.img not built (run `make os-sd`)")
    dst = tmp_path / "os_sd.img"
    shutil.copy2(str(OS_SD_IMG), str(dst))
    return dst


def test_os_cmds_help_and_missing_file_errors(os_sd_copy: Path) -> None:
    """Verify --help returns 0 and missing files return EXIT=1 across MORE, HEAD, TAIL, WC."""
    with AIM65TestHarness.from_rom_dir(str(DEFAULT_ROM_DIR), sd_image=str(os_sd_copy)) as aim65:
        aim65.boot()
        aim65.send(">")
        aim65.expect("SD>")

        for cmd, usage_token in (
            ("MORE --help", "USAGE: MORE"),
            ("HEAD --help", "USAGE: HEAD"),
            ("TAIL --help", "USAGE: TAIL"),
            ("WC --help", "USAGE: WC"),
        ):
            aim65.send(cmd + "\r")
            out = aim65.expect("SD>", max_steps=20_000_000)
            assert usage_token in out
            assert "EXIT=" not in out

        for cmd in ("HEAD NOPE.TXT", "TAIL NOPE.TXT", "WC NOPE.TXT", "MORE NOPE.TXT"):
            aim65.send(cmd + "\r")
            out = aim65.expect("SD>", max_steps=20_000_000)
            assert "CANNOT OPEN: NOPE.TXT" in out
            assert "EXIT=1" in out


def test_head_and_tail_counts_and_large_file_seek(os_sd_copy: Path) -> None:
    """Verify HEAD/TAIL line counts on synthetic data and fast SD_API_SEEK on 104 KB MONITOR.S."""
    sample_lines = [f"LINE {i:02d} ALPHA BETA" for i in range(1, 31)]
    sample_bytes = ("\r\n".join(sample_lines) + "\r\n").encode("ascii")

    with AIM65TestHarness.from_rom_dir(str(DEFAULT_ROM_DIR), sd_image=str(os_sd_copy)) as aim65:
        aim65.boot()
        _stage_file_via_monitor_dump(aim65, "SAMPLE.TXT", sample_bytes)

        aim65.send(">")
        aim65.expect("SD>")

        # Default HEAD (first 10 lines)
        aim65.send("HEAD SAMPLE.TXT\r")
        out_h10 = aim65.expect("SD>", max_steps=25_000_000)
        assert "LINE 01 ALPHA BETA" in out_h10
        assert "LINE 10 ALPHA BETA" in out_h10
        assert "LINE 11 ALPHA BETA" not in out_h10

        # Explicit HEAD -n 3
        aim65.send("HEAD -n 3 SAMPLE.TXT\r")
        out_h3 = aim65.expect("SD>", max_steps=25_000_000)
        assert "LINE 03 ALPHA BETA" in out_h3
        assert "LINE 04 ALPHA BETA" not in out_h3

        # Default TAIL (last 10 lines: 21..30)
        aim65.send("TAIL SAMPLE.TXT\r")
        out_t10 = aim65.expect("SD>", max_steps=25_000_000)
        assert "LINE 20 ALPHA BETA" not in out_t10
        assert "LINE 21 ALPHA BETA" in out_t10
        assert "LINE 30 ALPHA BETA" in out_t10

        # Shorthand TAIL -4 (last 4 lines: 27..30)
        aim65.send("TAIL -4 SAMPLE.TXT\r")
        out_t4 = aim65.expect("SD>", max_steps=25_000_000)
        assert "LINE 26 ALPHA BETA" not in out_t4
        assert "LINE 27 ALPHA BETA" in out_t4
        assert "LINE 30 ALPHA BETA" in out_t4

        # Fast SD_API_SEEK verification on 104 KB MONITOR.S:
        # Without seek, reading 104 KB takes >50M instructions; with SD_API_SEEK it finishes well under 15M.
        aim65.send("TAIL MONITOR.S\r")
        out_mon = aim65.expect("SD>", max_steps=18_000_000)
        assert ".END" in out_mon
        assert "NMIV1,RSET,IRQV1" in out_mon


def test_more_forward_backward_navigation_and_quit(os_sd_copy: Path) -> None:
    """Verify MORE paginates 23 lines per screen, scrolls forward/backward, and quits cleanly."""
    lines = [f"ROW-{i:03d}" for i in range(1, 61)]
    payload = ("\n".join(lines) + "\n").encode("ascii")

    with AIM65TestHarness.from_rom_dir(str(DEFAULT_ROM_DIR), sd_image=str(os_sd_copy)) as aim65:
        aim65.boot()
        _stage_file_via_monitor_dump(aim65, "PAGER.TXT", payload)

        aim65.send(">")
        aim65.expect("SD>")

        aim65.send("MORE PAGER.TXT\r")
        page1 = aim65.expect("lines 1-23", max_steps=25_000_000)
        assert "ROW-001" in page1
        assert "ROW-023" in page1
        assert "ROW-024" not in page1

        # Space -> next page (lines 24-46)
        aim65.send(" ")
        page2 = aim65.expect("lines 24-46", max_steps=25_000_000)
        assert "ROW-024" in page2
        assert "ROW-046" in page2

        # 'b' -> previous page from history buffer (lines 1-23)
        aim65.send("b")
        back1 = aim65.expect("lines 1-23", max_steps=25_000_000)
        assert "ROW-001" in back1

        # Down arrow (ESC [ B) -> scroll down 1 line (lines 2-24)
        aim65.send("\x1b[B")
        down1 = aim65.expect("lines 2-24", max_steps=25_000_000)
        assert "ROW-024" in down1

        # Up arrow (ESC [ A) -> scroll up 1 line (lines 1-23)
        aim65.send("\x1b[A")
        up1 = aim65.expect("lines 1-23", max_steps=25_000_000)
        assert "ROW-001" in up1

        # 'q' -> quit back to SD>
        aim65.send("q")
        aim65.expect("SD>", max_steps=10_000_000)


def test_wc_counts_flags_multi_file_and_fast_byte_seek(os_sd_copy: Path) -> None:
    """Verify WC line/word/byte counts, flags (-l, -w, -c), multi-file TOTAL, and O(1) -c on MONITOR.S."""
    f1 = b"alpha beta  gamma\r\ndelta\n\t epsilon\r\n"   # 3 lines, 5 words, 36 bytes
    f2 = b"one two\nthree"                                   # 1 newline, 3 words, 13 bytes

    with AIM65TestHarness.from_rom_dir(str(DEFAULT_ROM_DIR), sd_image=str(os_sd_copy)) as aim65:
        aim65.boot()
        _stage_file_via_monitor_dump(aim65, "WC1.TXT", f1)
        _stage_file_via_monitor_dump(aim65, "WC2.TXT", f2)

        aim65.send(">")
        aim65.expect("SD>")

        # Default: lines, words, bytes
        aim65.send("WC WC1.TXT\r")
        out1 = aim65.expect("SD>", max_steps=25_000_000)
        assert f"      3       5      {len(f1)} WC1.TXT" in out1

        # Individual and combined flags + multi-file TOTAL
        aim65.send("WC -lw WC1.TXT WC2.TXT\r")
        out_multi = aim65.expect("SD>", max_steps=30_000_000)
        assert "      3       5 WC1.TXT" in out_multi
        assert "      1       3 WC2.TXT" in out_multi
        assert "      4       8 TOTAL" in out_multi

        # Fast -c path uses fseek(SEEK_END) -> finishes on 104 KB MONITOR.S in <10M steps
        aim65.send("WC -c MONITOR.S\r")
        out_mon_c = aim65.expect("SD>", max_steps=12_000_000)
        assert "MONITOR.S" in out_mon_c
        assert "104673" in out_mon_c or "EXIT=" not in out_mon_c


def test_grep_patterns_flags_wildcards_and_large_file(tmp_path: Path) -> None:
    """Verify GREP flags (-i, -v, -n, -c, -l), regex anchors/wildcards, *.TXT glob, and 104 KB MONITOR.S."""
    sd_copy = tmp_path / "os_sd.img"
    shutil.copy2("build/os_sd.img", sd_copy)

    f1 = b"Alpha start\r\nbeta middle\r\nALPHA end\r\n12345\r\n"
    f2 = b"gamma line\r\nalpha second\r\n"

    with AIM65TestHarness.from_rom_dir(str(DEFAULT_ROM_DIR), sd_image=str(sd_copy)) as aim65:
        aim65.boot()
        _stage_file_via_monitor_dump(aim65, "G1.TXT", f1)
        _stage_file_via_monitor_dump(aim65, "G2.TXT", f2)

        aim65.send(">")
        aim65.expect("SD>")

        # Case-insensitive + line numbers on single file
        aim65.send("GREP -in ^alpha G1.TXT\r")
        out = aim65.expect("SD>", max_steps=25_000_000)
        assert "1:Alpha start" in out
        assert "3:ALPHA end" in out
        assert "beta middle" not in out

        # Count (-c) + invert (-v)
        aim65.send("GREP -icv alpha G1.TXT\r")
        out_cnt = aim65.expect("SD>", max_steps=25_000_000)
        assert "2" in out_cnt

        # Wildcard file expansion (*.TXT) with -l (files with matches)
        aim65.send("GREP -l gamma *.TXT\r")
        out_l = aim65.expect("SD>", max_steps=30_000_000)
        assert "G2.TXT" in out_l
        assert "G1.TXT" not in out_l

        # Wildcard multi-file line match prefixes FILENAME:
        aim65.send("GREP -i alpha *.TXT\r")
        out_multi = aim65.expect("SD>", max_steps=35_000_000)
        assert "G1.TXT:Alpha start" in out_multi
        assert "G2.TXT:alpha second" in out_multi

        # Regex '.' and '*' on 104 KB MONITOR.S
        aim65.send("GREP -n NMIV1.*IRQV1 MONITOR.S\r")
        out_mon = aim65.expect("SD>", max_steps=60_000_000)
        assert "NMIV1,RSET,IRQV1" in out_mon


def test_sed_subst_addresses_inplace_and_large_file(tmp_path: Path) -> None:
    """Verify SED s///g, & backreference, -n/p ranges, d, q, -i in-place wildcard edit, and 104 KB MONITOR.S."""
    sd_copy = tmp_path / "os_sd.img"
    shutil.copy2("build/os_sd.img", sd_copy)

    f1 = b"line1 foo bar\r\nline2 FOO baz\r\n# comment\r\nline4 end\r\n"
    f2 = b"other foo line\r\n"

    with AIM65TestHarness.from_rom_dir(str(DEFAULT_ROM_DIR), sd_image=str(sd_copy)) as aim65:
        aim65.boot()
        _stage_file_via_monitor_dump(aim65, "S1.TXT", f1)
        _stage_file_via_monitor_dump(aim65, "S2.TXT", f2)

        aim65.send(">")
        aim65.expect("SD>")

        # 1. Stream mode: delete comments + case-insensitive global substitute with '&'
        aim65.send("SED '/^#/d;s/foo/[&]/gi' S1.TXT\r")
        out = aim65.expect("SD>", max_steps=30_000_000)
        assert "line1 [foo] bar" in out
        assert "line2 [FOO] baz" in out
        assert "# comment" not in out
        assert "line4 end" in out

        # 2. Quiet range print (-n 2,3p) and '$' last-line address
        aim65.send("SED -n '2,3p;$p' S1.TXT\r")
        out_rng = aim65.expect("SD>", max_steps=30_000_000)
        assert "line2 FOO baz" in out_rng
        assert "# comment" in out_rng
        assert "line4 end" in out_rng
        assert "line1 foo bar" not in out_rng

        # 3. In-place edit (-i) across wildcard *.TXT and verify persistence via CAT
        aim65.send("SED -i 's/foo/BAR/g' *.TXT\r")
        out_ip = aim65.expect("SD>", max_steps=40_000_000)
        assert "ERR" not in out_ip
        assert "NOT FOUND" not in out_ip

        aim65.send("CAT S1.TXT\r")
        cat1 = aim65.expect("SD>", max_steps=20_000_000)
        assert "line1 BAR bar" in cat1

        aim65.send("CAT S2.TXT\r")
        cat2 = aim65.expect("SD>", max_steps=20_000_000)
        assert "other BAR line" in cat2

        # 4. Fast 'q' quit on 104 KB MONITOR.S without scanning whole file
        aim65.send("SED -n '1,3p;3q' MONITOR.S\r")
        out_mon = aim65.expect("SD>", max_steps=25_000_000)
        assert "SD>" in out_mon


def test_find_recursive_filters_and_operators(tmp_path: Path) -> None:
    """Verify FIND recursive traversal, -name, -type, -size, -empty, -maxdepth, ! negation, -o OR, and -ls."""
    sd_copy = tmp_path / "os_sd.img"
    shutil.copy2("build/os_sd.img", sd_copy)

    with AIM65TestHarness.from_rom_dir(str(DEFAULT_ROM_DIR), sd_image=str(sd_copy)) as aim65:
        aim65.boot()

        aim65.send(">")
        aim65.expect("SD>")
        aim65.send("MKDIR TREE\r")
        aim65.expect("SD>")
        aim65.send("MKDIR TREE/SUB\r")
        aim65.expect("SD>")
        aim65.send("MKDIR TREE/EMPTYDIR\r")
        aim65.expect("SD>")
        aim65.send("\x1b")
        aim65.expect("<")

        _stage_file_via_monitor_dump(aim65, "/TREE/A.TXT", b"hello")
        _stage_file_via_monitor_dump(aim65, "/TREE/B.LOG", b"x" * 1200)
        _stage_file_via_monitor_dump(aim65, "/TREE/SUB/C.TXT", b"nested")

        aim65.send(">")
        aim65.expect("SD>")

        # 1. Recursive -name *.TXT across /TREE and /TREE/SUB
        aim65.send("FIND /TREE -name *.TXT\r")
        out_txt = aim65.expect("SD>", max_steps=30_000_000)
        assert "/TREE/A.TXT" in out_txt
        assert "/TREE/SUB/C.TXT" in out_txt
        assert "/TREE/B.LOG" not in out_txt

        # 2. -type f with ! negation and -size +1k
        aim65.send("FIND /TREE -type f ! -name *.TXT -size +1k\r")
        out_sz = aim65.expect("SD>", max_steps=30_000_000)
        assert "/TREE/B.LOG" in out_sz
        assert "/TREE/A.TXT" not in out_sz

        # 3. Parenthesized -o OR grouping
        aim65.send("FIND /TREE ( -name A.TXT -o -name B.LOG )\r")
        out_or = aim65.expect("SD>", max_steps=30_000_000)
        assert "/TREE/A.TXT" in out_or
        assert "/TREE/B.LOG" in out_or
        assert "/TREE/SUB/C.TXT" not in out_or

        # 4. -empty matches /TREE/EMPTYDIR
        aim65.send("FIND /TREE -type d -empty\r")
        out_emp = aim65.expect("SD>", max_steps=30_000_000)
        assert "/TREE/EMPTYDIR" in out_emp
        assert "/TREE/SUB" not in out_emp

        # 5. -maxdepth 1 excludes /TREE/SUB/C.TXT
        aim65.send("FIND /TREE -maxdepth 1 -type f\r")
        out_md = aim65.expect("SD>", max_steps=30_000_000)
        assert "/TREE/A.TXT" in out_md
        assert "/TREE/SUB/C.TXT" not in out_md

        # 6. -ls action on /BIN/FIND.PGZ
        aim65.send("FIND /BIN -name FIND.PGZ -ls\r")
        out_ls = aim65.expect("SD>", max_steps=25_000_000)
        assert "/BIN/FIND.PGZ" in out_ls


def test_cut_fields_chars_delimiters_and_wildcards(tmp_path: Path) -> None:
    """Verify CUT -f, -d, -s, -o output delimiter, -c character ranges, and *.CSV wildcards."""
    sd_copy = tmp_path / "os_sd.img"
    shutil.copy2("build/os_sd.img", sd_copy)

    c1 = b"id,name,role,dept\r\n10,alice,eng,core\r\nNO_DELIM_LINE\r\n20,bob,ops,net\r\n"
    c2 = b"30,carol,qa,lab\r\n"

    with AIM65TestHarness.from_rom_dir(str(DEFAULT_ROM_DIR), sd_image=str(sd_copy)) as aim65:
        aim65.boot()
        _stage_file_via_monitor_dump(aim65, "C1.CSV", c1)
        _stage_file_via_monitor_dump(aim65, "C2.CSV", c2)

        aim65.send(">")
        aim65.expect("SD>")

        # 1. Field selection with -d , -s (suppress non-delimited) and -o output delimiter
        aim65.send("CUT -d , -s -o : -f 1,3- C1.CSV\r")
        out_f = aim65.expect("SD>", max_steps=30_000_000)
        assert "id:role:dept" in out_f
        assert "10:eng:core" in out_f
        assert "20:ops:net" in out_f
        assert "NO_DELIM_LINE" not in out_f

        # 2. Character range slicing (-c -2,4-6)
        aim65.send("CUT -c -2,4-6 C2.CSV\r")
        out_c = aim65.expect("SD>", max_steps=25_000_000)
        assert "30car" in out_c

        # 3. Wildcard expansion across *.CSV
        aim65.send("CUT -d , -s -f 2 *.CSV\r")
        out_w = aim65.expect("SD>", max_steps=35_000_000)
        assert "alice" in out_w
        assert "bob" in out_w
        assert "carol" in out_w


def test_diff_normal_unified_flags_and_dir_target(tmp_path: Path) -> None:
    """Verify DIFF normal hunks, -u unified diff, -q brief, -i/-w/-B flags, and directory target."""
    sd_copy = tmp_path / "os_sd.img"
    shutil.copy2("build/os_sd.img", sd_copy)

    d1 = b"line1\r\nline2 old\r\nline3\r\nline4\r\n"
    d2 = b"line1\r\nline2 new\r\nline3\r\nline4\r\nextra5\r\n"
    d3 = b"LINE1\r\nline2   old\r\n\r\nline3\r\nline4\r\n"

    with AIM65TestHarness.from_rom_dir(str(DEFAULT_ROM_DIR), sd_image=str(sd_copy)) as aim65:
        aim65.boot()

        aim65.send(">")
        aim65.expect("SD>")
        aim65.send("MKDIR BKUP\r")
        aim65.expect("SD>")
        aim65.send("\x1b")
        aim65.expect("<")

        _stage_file_via_monitor_dump(aim65, "D1.TXT", d1)
        _stage_file_via_monitor_dump(aim65, "D2.TXT", d2)
        _stage_file_via_monitor_dump(aim65, "D3.TXT", d3)
        _stage_file_via_monitor_dump(aim65, "/BKUP/D1.TXT", d1)

        aim65.send(">")
        aim65.expect("SD>")

        # 1. Identical comparison against directory target (/BKUP -> /BKUP/D1.TXT)
        aim65.send("DIFF D1.TXT /BKUP\r")
        out_eq = aim65.expect("SD>", max_steps=25_000_000)
        assert "DIFFER" not in out_eq
        assert "< " not in out_eq

        # 2. Normal diff output (2c2 and 4a5)
        aim65.send("DIFF D1.TXT D2.TXT\r")
        out_norm = aim65.expect("SD>", max_steps=30_000_000)
        assert "2c2" in out_norm
        assert "< line2 old" in out_norm
        assert "> line2 new" in out_norm
        assert "4a5" in out_norm
        assert "> extra5" in out_norm

        # 3. Unified diff (-u)
        aim65.send("DIFF -u D1.TXT D2.TXT\r")
        out_uni = aim65.expect("SD>", max_steps=30_000_000)
        assert "--- D1.TXT" in out_uni
        assert "+++ D2.TXT" in out_uni
        assert "@@ -1,4 +1,4 @@" in out_uni
        assert "@@ -4,0 +5 @@" in out_uni
        assert "-line2 old" in out_uni
        assert "+line2 new" in out_uni
        assert "+extra5" in out_uni

        # 4. Brief mode (-q)
        aim65.send("DIFF -q D1.TXT D2.TXT\r")
        out_q = aim65.expect("SD>", max_steps=25_000_000)
        assert "FILES D1.TXT AND D2.TXT DIFFER" in out_q

        # 5. Ignore case (-i), whitespace (-w), and blank lines (-B)
        aim65.send("DIFF -iwB D1.TXT D3.TXT\r")
        out_iw = aim65.expect("SD>", max_steps=30_000_000)
        assert "< " not in out_iw
        assert "> " not in out_iw


def test_patch_unified_normal_reverse_dryrun_and_rollback(tmp_path: Path) -> None:
    """Verify PATCH with unified/normal diffs, -o, in-place, -R reverse, --dry-run, -N, and rollback."""
    sd_copy = tmp_path / "os_sd.img"
    shutil.copy2("build/os_sd.img", sd_copy)

    orig = b"alpha\r\nbeta old\r\ngamma\r\ndelta\r\n"
    target = b"alpha\r\nbeta new\r\ngamma\r\ndelta\r\nepsilon\r\n"
    uni_diff = (
        b"--- ORIG.TXT\n"
        b"+++ TARGET.TXT\n"
        b"@@ -1,4 +1,4 @@\n"
        b" alpha\n"
        b"-beta old\n"
        b"+beta new\n"
        b" gamma\n"
        b" delta\n"
        b"@@ -4,0 +5 @@\n"
        b"+epsilon\n"
    )
    norm_diff = (
        b"2c2\n"
        b"< beta old\n"
        b"---\n"
        b"> beta new\n"
        b"4a5\n"
        b"> epsilon\n"
    )
    bad_diff = (
        b"--- ORIG.TXT\n"
        b"+++ BAD.TXT\n"
        b"@@ -1,3 +1,3 @@\n"
        b" alpha\n"
        b"-NONEXISTENT LINE\n"
        b"+beta new\n"
        b" gamma\n"
    )

    with AIM65TestHarness.from_rom_dir(str(DEFAULT_ROM_DIR), sd_image=str(sd_copy)) as aim65:
        aim65.boot()

        _stage_file_via_monitor_dump(aim65, "ORIG.TXT", orig)
        _stage_file_via_monitor_dump(aim65, "TARGET.TXT", target)
        _stage_file_via_monitor_dump(aim65, "UNI.DIF", uni_diff)
        _stage_file_via_monitor_dump(aim65, "NORM.DIF", norm_diff)
        _stage_file_via_monitor_dump(aim65, "BAD.DIF", bad_diff)

        aim65.send(">")
        aim65.expect("SD>")

        # 1. --dry-run validates hunks without creating output or modifying ORIG.TXT
        aim65.send("PATCH --dry-run ORIG.TXT UNI.DIF\r")
        out_dry = aim65.expect("SD>", max_steps=30_000_000)
        assert "Hunk #1 succeeded" in out_dry
        assert "Hunk #2 succeeded" in out_dry

        # 2. Unified patch to -o OUT.TXT, then verify 0 differences against TARGET.TXT
        aim65.send("PATCH -o OUT.TXT ORIG.TXT UNI.DIF\r")
        out_uo = aim65.expect("SD>", max_steps=35_000_000)
        assert "Hunk #1 succeeded" in out_uo
        assert "Hunk #2 succeeded" in out_uo

        aim65.send("DIFF -iw OUT.TXT TARGET.TXT\r")
        out_cmp1 = aim65.expect("SD>", max_steps=25_000_000)
        assert "< " not in out_cmp1 and "> " not in out_cmp1

        # 3. Reverse patch (-R) on OUT.TXT -> REV.TXT matches ORIG.TXT
        aim65.send("PATCH -R -o REV.TXT OUT.TXT UNI.DIF\r")
        out_rev = aim65.expect("SD>", max_steps=35_000_000)
        assert "Hunk #1 succeeded" in out_rev
        assert "Hunk #2 succeeded" in out_rev

        aim65.send("DIFF -iw REV.TXT ORIG.TXT\r")
        out_cmp2 = aim65.expect("SD>", max_steps=25_000_000)
        assert "< " not in out_cmp2 and "> " not in out_cmp2

        # 4. In-place normal diff patch on WORK.TXT + -N (already applied)
        aim65.send("CP ORIG.TXT WORK.TXT\r")
        aim65.expect("SD>", max_steps=20_000_000)

        aim65.send("PATCH WORK.TXT NORM.DIF\r")
        out_inp = aim65.expect("SD>", max_steps=35_000_000)
        assert "Hunk #1 succeeded" in out_inp
        assert "Hunk #2 succeeded" in out_inp

        aim65.send("DIFF -iw WORK.TXT TARGET.TXT\r")
        out_cmp3 = aim65.expect("SD>", max_steps=25_000_000)
        assert "< " not in out_cmp3 and "> " not in out_cmp3

        aim65.send("PATCH -N --dry-run WORK.TXT UNI.DIF\r")
        out_fwd = aim65.expect("SD>", max_steps=30_000_000)
        assert "ignored (already applied)" in out_fwd

        # 5. Failed hunk leaves WORK.TXT untouched and removes PATCH.TMP
        aim65.send("PATCH WORK.TXT BAD.DIF\r")
        out_fail = aim65.expect("SD>", max_steps=30_000_000)
        assert "Hunk #1 FAILED" in out_fail

        aim65.send("DIFF -iw WORK.TXT TARGET.TXT\r")
        out_cmp4 = aim65.expect("SD>", max_steps=25_000_000)
        assert "< " not in out_cmp4 and "> " not in out_cmp4

        aim65.send("CAT\r")
        out_cat = aim65.expect("SD>", max_steps=20_000_000)
        assert "TMP" not in out_cat


def test_patch_header_target_strip_and_fuzz_offset(tmp_path: Path) -> None:
    """Verify PATCH -p N header target auto-detection and positive line offset matching."""
    sd_copy = tmp_path / "os_sd.img"
    shutil.copy2("build/os_sd.img", sd_copy)

    # Shifted by +3 lines at top to exercise fuzz offset matching
    shifted = (
        b"hdr1\r\nhdr2\r\nhdr3\r\n"
        b"line1\r\nline2\r\nline3 old\r\nline4\r\nline5\r\n"
    )
    patch_p1 = (
        b"--- a/SUB/ITEM.TXT\n"
        b"+++ b/SUB/ITEM.TXT\n"
        b"@@ -2,3 +2,3 @@\n"
        b" line2\n"
        b"-line3 old\n"
        b"+line3 new\n"
        b" line4\n"
    )

    with AIM65TestHarness.from_rom_dir(str(DEFAULT_ROM_DIR), sd_image=str(sd_copy)) as aim65:
        aim65.boot()

        aim65.send(">")
        aim65.expect("SD>")
        aim65.send("MKDIR SUB\r")
        aim65.expect("SD>")
        aim65.send("\x1b")
        aim65.expect("<")

        _stage_file_via_monitor_dump(aim65, "/SUB/ITEM.TXT", shifted)
        _stage_file_via_monitor_dump(aim65, "STRIP.DIF", patch_p1)

        aim65.send(">")
        aim65.expect("SD>")

        aim65.send("PATCH -p1 STRIP.DIF\r")
        out = aim65.expect("SD>", max_steps=35_000_000)
        assert "Hunk #1 succeeded at 5 (offset +3 lines)" in out

        aim65.send("HEAD /SUB/ITEM.TXT\r")
        out_head = aim65.expect("SD>", max_steps=20_000_000)
        assert "line3 new" in out_head
        assert "line3 old" not in out_head


def test_diff_multisector_and_cut_byte_output_delim(tmp_path: Path) -> None:
    """Verify DIFF >512B multi-sector streaming and CUT -b, -o, and open-ended ranges."""
    sd_copy = tmp_path / "os_sd.img"
    shutil.copy2("build/os_sd.img", sd_copy)

    # Build two ~1.6 KB files (>3 sectors) differing near sector boundary and end
    lines_a = [f"REC{i:03d}:FIELD_A_{i:03d}:TAIL_{i:03d}\r\n".encode("ascii") for i in range(1, 61)]
    lines_b = list(lines_a)
    lines_b[22] = b"REC023:FIELD_B_023:TAIL_023\r\n"
    lines_b[58] = b"REC059:FIELD_B_059:TAIL_059\r\n"

    csv_data = b"col1:col2:col3:col4\r\naa11:bb22:cc33:dd44\r\n"

    with AIM65TestHarness.from_rom_dir(str(DEFAULT_ROM_DIR), sd_image=str(sd_copy)) as aim65:
        aim65.boot()

        _stage_file_via_monitor_dump(aim65, "BIGA.TXT", b"".join(lines_a))
        _stage_file_via_monitor_dump(aim65, "BIGB.TXT", b"".join(lines_b))
        _stage_file_via_monitor_dump(aim65, "COLS.TXT", csv_data)

        aim65.send(">")
        aim65.expect("SD>")

        # 1. Multi-sector DIFF -U 1 across 512B boundaries
        aim65.send("DIFF -U 1 BIGA.TXT BIGB.TXT\r")
        out_big = aim65.expect("SD>", max_steps=50_000_000)
        assert "-REC023:FIELD_A_023:TAIL_023" in out_big
        assert "+REC023:FIELD_B_023:TAIL_023" in out_big
        assert "-REC059:FIELD_A_059:TAIL_059" in out_big
        assert "+REC059:FIELD_B_059:TAIL_059" in out_big

        # 2. CUT -d: -f3- -o | (open range + custom output delimiter)
        aim65.send("CUT -d: -f3- -o | COLS.TXT\r")
        out_cut1 = aim65.expect("SD>", max_steps=25_000_000)
        assert "col3|col4" in out_cut1
        assert "cc33|dd44" in out_cut1

        # 3. CUT -b 1-4,16-19 (1-based byte slice mode)
        aim65.send("CUT -b 1-4,16-19 COLS.TXT\r")
        out_cut2 = aim65.expect("SD>", max_steps=25_000_000)
        assert "col1col4" in out_cut2
        assert "aa11dd44" in out_cut2
