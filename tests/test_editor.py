from __future__ import annotations

import mmap
import re
from pathlib import Path
from typing import Dict, List, Tuple

import pytest

from aim65_neo_sim.testing import AIM65TestHarness
from tests.sd_integrity import SECTOR_SIZE, SdLayout, parse_directory_entries

REPO_ROOT = Path(__file__).resolve().parent.parent


def _load_editor_symbols() -> Dict[str, int]:
    map_text = (REPO_ROOT / "build" / "rom" / "aim65_neo.txt").read_text()
    m = re.search(r"^editor_bss\s+([0-9a-fA-F]+)-([0-9a-fA-F]+)", map_text, re.M)
    if not m:
        raise RuntimeError("editor_bss section not found in build/rom/aim65_neo.txt")
    bss_start = int(m.group(1), 16)

    vars_base = bss_start

    lst_text = (REPO_ROOT / "build" / "obj" / "editor" / "vars.lst").read_text()
    syms: Dict[str, int] = {}
    for lm in re.finditer(r"^\d+\s+([0-9a-fA-F]{6})\s+(\w+):", lst_text, re.M):
        syms[lm.group(2)] = vars_base + int(lm.group(1), 16)
    return syms


class AnsiScreen:
    """Minimal 24x80 ANSI/VT100 screen model for verifying editor output."""

    ROWS = 24
    COLS = 80

    def __init__(self) -> None:
        self.grid: List[List[str]] = [[" "] * self.COLS for _ in range(self.ROWS)]
        self.row = 0
        self.col = 0
        self._buf = ""

    def feed(self, text: str) -> None:
        s = self._buf + text
        self._buf = ""
        i = 0
        n = len(s)
        while i < n:
            ch = s[i]
            if ch == "\x1b":
                if i + 1 >= n:
                    self._buf = s[i:]
                    break
                if s[i + 1] == "[":
                    m = re.match(r"\x1b\[([0-9;]*)([A-Za-z])", s[i:])
                    if not m:
                        if len(s) - i < 16:
                            self._buf = s[i:]
                            break
                        i += 1
                        continue
                    params, cmd = m.group(1), m.group(2)
                    self._handle_csi(params, cmd)
                    i += m.end()
                    continue
                i += 2
                continue
            if ch == "\r":
                self.col = 0
            elif ch == "\n":
                self.row = min(self.ROWS - 1, self.row + 1)
            elif ch == "\x08":
                self.col = max(0, self.col - 1)
            elif 0x20 <= ord(ch) <= 0x7E:
                if 0 <= self.row < self.ROWS and 0 <= self.col < self.COLS:
                    self.grid[self.row][self.col] = ch
                if self.col < self.COLS - 1:
                    self.col += 1
            i += 1

    def _handle_csi(self, params: str, cmd: str) -> None:
        if cmd == "J" and params == "2":
            self.grid = [[" "] * self.COLS for _ in range(self.ROWS)]
        elif cmd == "K":
            for c in range(self.col, self.COLS):
                self.grid[self.row][c] = " "
        elif cmd == "H":
            parts = params.split(";") if params else []
            r = (int(parts[0]) - 1) if len(parts) >= 1 and parts[0] else 0
            c = (int(parts[1]) - 1) if len(parts) >= 2 and parts[1] else 0
            self.row = max(0, min(self.ROWS - 1, r))
            self.col = max(0, min(self.COLS - 1, c))
        elif cmd == "m":
            pass  # Reverse/normal video attribute

    def line(self, row: int) -> str:
        return "".join(self.grid[row]).rstrip()

    @property
    def cursor(self) -> Tuple[int, int]:
        return (self.row, self.col)


class EditorInspector:
    """Reads editor BSS state and multi-bank packed text directly from RAM."""

    def __init__(self, aim65: AIM65TestHarness) -> None:
        self.aim65 = aim65
        self._syms = _load_editor_symbols()

    def _u16(self, name: str) -> int:
        addr = self._syms[name]
        b = self.aim65.read_mem(addr, 2)
        return b[0] | (b[1] << 8)

    @property
    def line_count(self) -> int:
        return self._u16("line_count")

    @property
    def cursor_row(self) -> int:
        return self._u16("cursor_row")

    @property
    def cursor_col(self) -> int:
        return self._u16("cursor_col")

    @property
    def dirty_flag(self) -> int:
        return self._u16("dirty_flag")

    @property
    def buf_end(self) -> Tuple[int, int]:
        return (self._u16("buf_end_bank"), self._u16("buf_end_offset"))

    def read_lines(self) -> List[str]:
        count = self.line_count
        tbl_addr = self._syms["line_table"]
        raw_tbl = self.aim65.read_mem(tbl_addr, count * 3)

        lines: List[str] = []
        prev_bank = -1
        prev_end = -1
        for i in range(count):
            off = raw_tbl[i * 3] | (raw_tbl[i * 3 + 1] << 8)
            bank = raw_tbl[i * 3 + 2]
            assert 0x07 <= bank <= 0x1F, f"Row {i} bank out of range: 0x{bank:02X}"
            if bank == prev_bank:
                assert off >= prev_end, (
                    f"Row {i} overlaps previous line in bank 0x{bank:02X}: "
                    f"off=0x{off:04X} < prev_end=0x{prev_end:04X}"
                )
            addr24 = (bank << 16) | off
            length = self.aim65.read_mem(addr24, 1)[0]
            data = self.aim65.read_mem(addr24 + 1, length)
            lines.append(bytes(data).decode("ascii"))
            prev_bank = bank
            prev_end = off + 1 + length
        return lines


def _enter_editor(aim65: AIM65TestHarness, screen: AnsiScreen) -> None:
    aim65.boot()
    aim65.send("2")
    screen.feed(aim65.expect("^V NextPg"))
    screen.feed(aim65.expect("\x1b[001;001H"))


def _send_and_sync(aim65: AIM65TestHarness, screen: AnsiScreen, keys: str, row: int, col: int) -> None:
    """Send keystrokes and wait until editor positions cursor at 0-based (row, col)."""
    aim65.send(keys)
    marker = f"\x1b[{row + 1:03d};{col + 1:03d}H"
    out = aim65.expect(marker)
    screen.feed(out)


def test_editor_cold_start_screen_and_ram_buffer(aim65: AIM65TestHarness) -> None:
    screen = AnsiScreen()
    insp = EditorInspector(aim65)

    _enter_editor(aim65, screen)

    expected = [
        "AIM-65 65C816 Editor - Multi-Bank Buffer",
        "Spans Banks $07-$1F (1.5+ MB) with fast MVN/MVP.",
        "Ready.",
    ]
    assert insp.read_lines() == expected
    assert insp.dirty_flag == 0
    assert (insp.cursor_row, insp.cursor_col) == (0, 0)
    assert screen.line(0) == expected[0]
    assert screen.line(1) == expected[1]
    assert screen.line(2) == expected[2]
    assert "Ln 0001/0003  Col 001" in screen.line(21)
    assert "[New Buffer]" in screen.line(21)

    # Clean exit via Ctrl-X returns directly to Monitor '<' prompt
    aim65.send("\x18")
    aim65.expect("<")


def test_editor_insert_split_backspace_delete_tab_and_discard(aim65: AIM65TestHarness) -> None:
    screen = AnsiScreen()
    insp = EditorInspector(aim65)
    _enter_editor(aim65, screen)

    # Insert "Hi" at (0, 0) -> cursor moves to (0, 2)
    _send_and_sync(aim65, screen, "Hi", row=0, col=2)
    assert insp.dirty_flag == 1
    assert insp.read_lines()[0].startswith("HiAIM-65")

    # TAB at col 2 expands 2 spaces to col 4
    _send_and_sync(aim65, screen, "\t", row=0, col=4)
    assert insp.read_lines()[0].startswith("Hi  AIM-65")

    # CR splits line 0 at col 4 -> cursor moves to (1, 0), line_count becomes 4
    _send_and_sync(aim65, screen, "\r", row=1, col=0)
    lines = insp.read_lines()
    assert len(lines) == 4
    assert lines[0] == "Hi  "
    assert lines[1] == "AIM-65 65C816 Editor - Multi-Bank Buffer"

    # Backspace at (1, 0) rejoins line 1 onto line 0 -> cursor at (0, 4)
    _send_and_sync(aim65, screen, "\x08", row=0, col=4)
    assert insp.line_count == 3
    assert insp.read_lines()[0] == "Hi  AIM-65 65C816 Editor - Multi-Bank Buffer"

    # Ctrl-D deletes 'A' at (0, 4)
    _send_and_sync(aim65, screen, "\x04", row=0, col=4)
    assert insp.read_lines()[0] == "Hi  IM-65 65C816 Editor - Multi-Bank Buffer"
    assert "[Modified]" in screen.line(21)

    # Ctrl-X on modified buffer prompts -> Ctrl-C cancels -> Ctrl-X + 'N' discards
    aim65.send("\x18")
    screen.feed(aim65.expect("Save modified buffer?"))
    _send_and_sync(aim65, screen, "\x03", row=0, col=4)

    aim65.send("\x18")
    aim65.expect("Save modified buffer?")
    aim65.send("N")
    aim65.expect("<")


def test_editor_cut_copy_paste_and_navigation(aim65: AIM65TestHarness) -> None:
    screen = AnsiScreen()
    insp = EditorInspector(aim65)
    _enter_editor(aim65, screen)

    # Move down to line 2 ("Ready.") via ANSI Down arrows, then ^E (End) and ^A (Home)
    _send_and_sync(aim65, screen, "\x1b[B\x1b[B", row=2, col=0)
    _send_and_sync(aim65, screen, "\x05", row=2, col=6)
    _send_and_sync(aim65, screen, "\x01", row=2, col=0)

    # M-6 (ESC 6) copies "Ready." into cut_buffer, ^U pastes it above row 2 (cursor -> row 3)
    _send_and_sync(aim65, screen, "\x1b6", row=2, col=0)
    _send_and_sync(aim65, screen, "\x15", row=3, col=0)
    assert insp.read_lines()[2:] == ["Ready.", "Ready."]

    # GoTo line 1 via ^_ -> "1\r"
    aim65.send("\x1f")
    aim65.expect("Enter line number:")
    _send_and_sync(aim65, screen, "1\r", row=0, col=0)
    assert insp.cursor_row == 0

    # ^K cuts line 0 ("AIM-65 65C816 Editor - Multi-Bank Buffer")
    _send_and_sync(aim65, screen, "\x0b", row=0, col=0)
    lines = insp.read_lines()
    assert len(lines) == 3
    assert lines[0] == "Spans Banks $07-$1F (1.5+ MB) with fast MVN/MVP."


def test_editor_search_and_replace_all(aim65: AIM65TestHarness) -> None:
    screen = AnsiScreen()
    insp = EditorInspector(aim65)
    _enter_editor(aim65, screen)

    # ^W search for "Ready" -> jumps to (2, 0)
    aim65.send("\x17")
    aim65.expect("Search:")
    _send_and_sync(aim65, screen, "Ready\r", row=2, col=0)
    assert (insp.cursor_row, insp.cursor_col) == (2, 0)

    # Jump back to line 1, then ^\ replace "Banks" with "RAM" using [A]ll
    aim65.send("\x1f")
    aim65.expect("Enter line number:")
    _send_and_sync(aim65, screen, "1\r", row=0, col=0)

    aim65.send("\x1c")
    aim65.expect("Search")
    aim65.send("Banks\r")
    aim65.expect("Replace with:")
    aim65.send("RAM\r")
    aim65.expect("Replace this instance?")
    _send_and_sync(aim65, screen, "A", row=1, col=8)

    assert "Spans RAM $07-$1F" in insp.read_lines()[1]


def test_editor_write_and_read_sd_roundtrip(aim65: AIM65TestHarness) -> None:
    screen = AnsiScreen()
    insp = EditorInspector(aim65)
    _enter_editor(aim65, screen)

    # Edit line 0 so buffer is modified
    _send_and_sync(aim65, screen, "X", row=0, col=1)
    expected = insp.read_lines()
    assert insp.dirty_flag == 1

    # ^O WriteOut to SD-DOS ('T') as EDTEST.TXT
    aim65.send("\x0f")
    aim65.expect("OUT=")
    aim65.send("T")
    aim65.expect("F=")
    _send_and_sync(aim65, screen, "EDTEST.TXT\r", row=0, col=1)

    assert insp.dirty_flag == 0
    assert "File: EDTEST.TXT" in screen.line(21)

    # Modify buffer, then ^R ReadFile EDTEST.TXT (discarding unsaved edit with 'N')
    _send_and_sync(aim65, screen, "Z", row=0, col=2)
    assert insp.dirty_flag == 1

    aim65.send("\x12")
    aim65.expect("Save modified buffer?")
    aim65.send("N")
    aim65.expect("IN=")
    aim65.send("T")
    aim65.expect("LOAD FILE:")
    _send_and_sync(aim65, screen, "EDTEST.TXT\r", row=0, col=0)

    assert insp.dirty_flag == 0
    assert insp.read_lines() == expected + [""]


def _read_sd_file(aim65: AIM65TestHarness, tmp_path: Path, filename: str) -> bytes:
    """Read a file's raw payload directly from the test's isolated sdcard.img."""
    img_path = Path(getattr(aim65, "sdcard_path", "") or (tmp_path / "sdcard.img"))
    assert img_path.is_file(), f"SD image not found at {img_path}"
    layout = SdLayout()
    with img_path.open("rb") as fh:
        with mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ) as buf:
            for ent in parse_directory_entries(buf, layout):
                if ent.name.upper() == filename.upper():
                    start = ent.start_sector * SECTOR_SIZE
                    return bytes(buf[start : start + ent.size_bytes])
            names = [e.name for e in parse_directory_entries(buf, layout)]
    raise AssertionError(f"File {filename!r} not found in SD-DOS directory; found: {names}")


def test_editor_save_on_exit_and_sd_disk_bytes(aim65: AIM65TestHarness, tmp_path: Path) -> None:
    screen = AnsiScreen()
    insp = EditorInspector(aim65)
    _enter_editor(aim65, screen)

    # Modify line 0
    _send_and_sync(aim65, screen, "SAVE:", row=0, col=5)
    expected_lines = insp.read_lines()
    assert insp.dirty_flag == 1

    # Ctrl-X -> 'Y' (Save modified buffer) -> 'T' (SD-DOS) -> EXSAVE.TXT -> exits to '<'
    aim65.send("\x18")
    aim65.expect("Save modified buffer?")
    aim65.send("Y")
    aim65.expect("OUT=")
    aim65.send("T")
    aim65.expect("F=")
    aim65.send("EXSAVE.TXT\r")
    aim65.expect("<")

    # Verify exact CRLF bytes written to sdcard.img
    disk_bytes = _read_sd_file(aim65, tmp_path, "EXSAVE.TXT")
    expected_bytes = ("\r\n".join(expected_lines) + "\r\n").encode("ascii")
    assert disk_bytes == expected_bytes

    # Re-enter editor (cold start) and load EXSAVE.TXT back via Ctrl-R
    aim65.send("2")
    screen.feed(aim65.expect("^V NextPg"))
    screen.feed(aim65.expect("\x1b[001;001H"))

    aim65.send("\x12")
    aim65.expect("IN=")
    aim65.send("T")
    aim65.expect("LOAD FILE:")
    _send_and_sync(aim65, screen, "EXSAVE.TXT\r", row=0, col=0)

    screen.feed(aim65.expect("Mem:"))
    assert insp.dirty_flag == 0
    assert "File: EXSAVE.TXT" in screen.line(21)
    assert insp.read_lines() == expected_lines + [""]


def test_editor_read_confirm_cancel_and_save(aim65: AIM65TestHarness, tmp_path: Path) -> None:
    screen = AnsiScreen()
    insp = EditorInspector(aim65)
    _enter_editor(aim65, screen)

    # First save an initial file BASE.TXT
    _send_and_sync(aim65, screen, "BASE:", row=0, col=5)
    base_lines = insp.read_lines()
    aim65.send("\x0f")
    aim65.expect("OUT=")
    aim65.send("T")
    aim65.expect("F=")
    _send_and_sync(aim65, screen, "BASE.TXT\r", row=0, col=5)
    assert insp.dirty_flag == 0

    # Make an unsaved edit, then press Ctrl-R and cancel with Ctrl-C
    _send_and_sync(aim65, screen, "!", row=0, col=6)
    edited_lines = insp.read_lines()
    assert insp.dirty_flag == 1

    aim65.send("\x12")
    aim65.expect("Save modified buffer?")
    _send_and_sync(aim65, screen, "\x03", row=0, col=6)
    assert insp.dirty_flag == 1
    assert insp.read_lines() == edited_lines

    # Now press Ctrl-R -> 'Y' to save current edits as SAVED2.TXT, then load BASE.TXT
    aim65.send("\x12")
    aim65.expect("Save modified buffer?")
    aim65.send("Y")
    aim65.expect("OUT=")
    aim65.send("T")
    aim65.expect("F=")
    aim65.send("SAVED2.TXT\r")
    aim65.expect("IN=")
    aim65.send("T")
    aim65.expect("LOAD FILE:")
    _send_and_sync(aim65, screen, "BASE.TXT\r", row=0, col=0)

    assert insp.dirty_flag == 0
    assert insp.read_lines() == base_lines + [""]

    # Verify SAVED2.TXT on disk contains the pre-load edited buffer
    saved2_bytes = _read_sd_file(aim65, tmp_path, "SAVED2.TXT")
    assert saved2_bytes == ("\r\n".join(edited_lines) + "\r\n").encode("ascii")


@pytest.mark.slow
@pytest.mark.slow
def test_editor_load_105kb_monitor_and_assemble_to_sd(tmp_path: Path) -> None:
    """
    End-to-end stress test:
      1. Mount isolated FAT16 sdcard.img silently via macOS hdiutil (-nobrowse -noautoopen).
      2. Copy the untouched 105 KB AIM-65 Monitor assembly source onto FAT16 as MONSRC.ASM.
      3. Boot AIM-65 NEO, load Assembler ROM (1 -> A), enter 65C816 Editor (2), and ^R MONSRC.ASM.
      4. Verify multi-bank load across Banks $07..$09, then ^X to Monitor.
      5. Run Assembler (N) with Bank 0 symbol table ($0200-$9FFF), IN=M, LIST?=N, OBJ?=Y, OUT=T -> MONOBJ.BIN.
      6. Verify PASS 1, PASS 2, ERRORS= 0000, and non-empty MONOBJ.BIN on sdcard.img.
    """
    import shutil
    import subprocess
    import sys
    import time
    from conftest import AIM65TestHarness, DEFAULT_ROM_DIR, DEFAULT_SD_IMG

    if sys.platform != "darwin":
        pytest.skip("macOS hdiutil FAT16 mount test requires darwin")

    t0 = time.monotonic()

    def log(msg: str) -> None:
        print(f"\n[105KB-ASM {time.monotonic() - t0:6.1f}s] {msg}", flush=True)

    src_asm = Path("languages/tools/Test_Assembler/AIM-65_Monitor_AIM_Assembler_Format.s")
    assert src_asm.is_file(), f"Missing assembly source: {src_asm}"
    assert DEFAULT_SD_IMG.is_file(), f"Missing base SD image: {DEFAULT_SD_IMG}"

    sd_copy = tmp_path / "sdcard.img"
    shutil.copy2(str(DEFAULT_SD_IMG), str(sd_copy))

    mnt_dir = tmp_path / "mnt_fat16"
    mnt_dir.mkdir()

    log("Phase 1/6: Mounting FAT16 sdcard.img via hdiutil and copying 105 KB MONSRC.ASM...")
    subprocess.run(
        [
            "hdiutil", "attach",
            "-nobrowse", "-noautoopen",
            "-mountpoint", str(mnt_dir),
            str(sd_copy),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )
    try:
        shutil.copy2(str(src_asm), str(mnt_dir / "MONSRC.ASM"))
    finally:
        subprocess.run(
            ["hdiutil", "detach", str(mnt_dir), "-force"],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )

    with AIM65TestHarness.from_rom_dir(str(DEFAULT_ROM_DIR), sd_image=str(sd_copy)) as aim65:
        log("Phase 2/6: Booting AIM-65 NEO and loading Assembler ROM (1 -> A)...")
        aim65.boot()
        aim65.send("1")
        aim65.expect("LANG=")
        aim65.send("A")
        aim65.expect("<")

        log("Phase 3/6: Entering 65C816 Editor (2) and loading MONSRC.ASM via ^R (IN=T)...")
        aim65.send("2")
        aim65.expect("Mem:", max_steps=2_000_000)

        aim65.send("\x12")  # Ctrl-R
        aim65.expect("IN=", max_steps=2_000_000)
        aim65.send("T")
        aim65.expect("FILE:", max_steps=2_000_000)
        aim65.send("MONSRC.ASM\r")
        aim65.expect("Mem:", max_steps=200_000_000)

        insp = EditorInspector(aim65)
        end_bank, end_off = insp.buf_end
        log(f"Loaded {insp.line_count} lines into multi-bank RAM (end=${end_bank:02X}:{end_off:04X}). Exiting Editor (^X)...")
        assert insp.line_count >= 4283, f"Expected >=4283 lines, got {insp.line_count}"
        assert end_bank >= 0x09, f"Expected multi-bank span >= $09, got ${end_bank:02X}"

        aim65.send("\x18")  # Ctrl-X
        aim65.expect("<", max_steps=2_000_000)

        log("Phase 4/6: Starting Assembler (N) with FROM=0200 TO=9FFF, IN=M, LIST?=N, OBJ?=Y, OUT=T -> MONOBJ.BIN...")
        aim65.send("N")
        aim65.expect("ASSEMBLER", max_steps=2_000_000)
        aim65.expect("FROM=", max_steps=2_000_000)
        aim65.send("0200\r")
        aim65.expect("TO=", max_steps=2_000_000)
        aim65.send("9FFF\r")

        aim65.expect("IN=", max_steps=2_000_000)
        aim65.send("M")

        aim65.expect("LIST?", max_steps=2_000_000)
        aim65.send("N")
        aim65.expect("OUT=", max_steps=2_000_000)
        aim65.send(" ")

        aim65.expect("OBJ?", max_steps=2_000_000)
        aim65.send("Y")
        aim65.expect("OUT=", max_steps=2_000_000)
        aim65.send("T")
        aim65.expect("F=", max_steps=2_000_000)
        aim65.send("MONOBJ.BIN\r")

        aim65.expect("PASS 1", max_steps=10_000_000)
        log("Phase 5/6: PASS 1 running (streaming 105 KB via MREAD)...")
        aim65.expect("PASS 2", max_steps=500_000_000)
        log("Phase 6/6: PASS 2 running (writing object code to MONOBJ.BIN)...")
        out = aim65.expect("ERRORS=", max_steps=500_000_000)
        out += aim65.expect("<", max_steps=10_000_000)
        Path("/tmp/105kb_asm_out.txt").write_text(out, errors="replace")
        assert "ERRORS= 0000" in out, f"Assembler reported errors (full log in /tmp/105kb_asm_out.txt):\n{out[-1500:]}"

        obj_bytes = _read_sd_file(aim65, tmp_path, "MONOBJ.BIN")
        log(f"Done! ERRORS= 0000, MONOBJ.BIN size = {len(obj_bytes)} bytes.")
        assert len(obj_bytes) > 0, "MONOBJ.BIN is empty"


def test_legacy_editor_mread_assemble_to_sd(aim65: AIM65TestHarness, tmp_path: Path) -> None:
    """
    Verify MREAD backward compatibility with the legacy Bank 0 line editor (E):
      1. Boot AIM-65 NEO (65C816 editor never opened -> line_count == 0 -> MREAD_REM == $FF).
      2. Load Assembler ROM (1 -> A).
      3. Enter legacy line editor (E) at $0200-$0400, input a small 6502 program via IN= (terminal),
         finish input with blank CR, and quit to Monitor (Q).
      4. Run Assembler (N) with non-overlapping symbol table ($1000-$2000), IN=M, LIST?=N,
         OBJ?=Y, OUT=T -> LEGOBJ.BIN.
      5. Verify PASS 1, PASS 2, ERRORS= 0000, and non-empty LEGOBJ.BIN on sdcard.img.
    """
    aim65.boot()

    # Load Assembler ROM into Bank 0 slot
    aim65.send("1")
    aim65.expect("LANG=")
    aim65.send("A")
    aim65.expect("<")

    # Enter legacy line editor (E) at $0200-$0400
    aim65.send("E")
    aim65.expect("FROM=", max_steps=1_000_000)
    aim65.send("0200\r")
    aim65.expect("TO=", max_steps=1_000_000)
    aim65.send("0400\r")

    # Legacy editor automatically enters R (Read) -> IN= prompt; space selects terminal
    aim65.expect("IN=", max_steps=1_000_000)
    aim65.send(" ")

    # Enter small AIM-65 Assembler source program (blank line ends R mode)
    for line in (
        " *=$0300",
        " LDA #$42",
        " STA $0310",
        " RTS",
        " .END",
        "",
    ):
        aim65.send(line + "\r")

    # Quit legacy line editor back to Monitor
    aim65.send("Q")
    aim65.expect("<", max_steps=2_000_000)

    # Run Assembler with symbol table at $1000-$2000 (keeps $0200-$0400 text intact)
    aim65.send("N")
    aim65.expect("ASSEMBLER", max_steps=2_000_000)
    aim65.expect("FROM=", max_steps=2_000_000)
    aim65.send("1000\r")
    aim65.expect("TO=", max_steps=2_000_000)
    aim65.send("2000\r")

    aim65.expect("IN=", max_steps=2_000_000)
    aim65.send("M")

    aim65.expect("LIST?", max_steps=2_000_000)
    aim65.send("N")
    aim65.expect("OUT=", max_steps=2_000_000)
    aim65.send(" ")

    aim65.expect("OBJ?", max_steps=2_000_000)
    aim65.send("Y")
    aim65.expect("OUT=", max_steps=2_000_000)
    aim65.send("T")
    aim65.expect("F=", max_steps=2_000_000)
    aim65.send("LEGOBJ.BIN\r")

    aim65.expect("PASS 1", max_steps=5_000_000)
    aim65.expect("PASS 2", max_steps=5_000_000)
    out = aim65.expect("<", max_steps=5_000_000)
    assert "ERRORS= 0000" in out, f"Assembler reported errors:\n{out[-500:]}"

    obj_bytes = _read_sd_file(aim65, tmp_path, "LEGOBJ.BIN")
    assert len(obj_bytes) > 0, "LEGOBJ.BIN is empty"
