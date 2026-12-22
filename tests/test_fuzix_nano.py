"""Host unit tests (Phases 1-3) and FUZIX simulator tests for /bin/nano."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
NANO_DIR = REPO_ROOT / "fuzix" / "userland" / "nano"


def _compile_and_run_host(
    tmp_path: Path,
    name: str,
    sources: list[Path],
    run_args: list[str] | None = None,
    extra_flags: list[str] | None = None,
) -> subprocess.CompletedProcess[str]:
    cc = shutil.which("cc") or shutil.which("clang") or shutil.which("gcc")
    if not cc:
        pytest.skip("No host C compiler (cc/clang/gcc) found")

    for src in sources:
        assert src.is_file(), f"Missing {src}"

    exe = tmp_path / name
    base_cmd = [
        cc,
        "-std=c99",
        "-O2",
        "-Wall",
        "-Wextra",
        "-Werror",
        "-pedantic",
        f"-I{NANO_DIR}",
        *(extra_flags or []),
        *(str(s) for s in sources),
        "-o",
        str(exe),
    ]

    asan_cmd = base_cmd + ["-fsanitize=address,undefined"]
    res = subprocess.run(asan_cmd, capture_output=True, text=True)
    if res.returncode != 0:
        res = subprocess.run(base_cmd, capture_output=True, text=True)
    assert res.returncode == 0, f"Host compile failed for {name}:\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"

    return subprocess.run([str(exe), *(run_args or [])], capture_output=True, text=True)


def _contains(haystack: str, needle: str) -> bool:
    """Return bool so pytest assertion diffs never dump raw VT100/ESC[6n] bytes to the host terminal."""
    return needle in haystack


def _safe_tail(text: str, limit: int = 1200) -> str:
    """Return an ASCII-escaped tail safe to print on any host terminal."""
    return repr(text[-limit:])


def _boot_fuzix_sim(tmp_path: Path, img_name: str):
    """Create a booted AIM-65 NEO simulator instance pointing at a copy of build/fuzix_sd.img."""
    from aim65_neo_sim.cpu.cpu_65c816 import CPU65C816
    from aim65_neo_sim.hal.neo import setup_neo
    from aim65_neo_sim.hal.neo.uart_xr68m752 import MemoryConsoleAdapter
    from aim65_neo_sim.memory import MemoryBus
    from tests.test_fuzix_flash_boot import FUZIX_SD_IMAGE, ROM_DIR

    if not FUZIX_SD_IMAGE.is_file() or not (ROM_DIR / "Fuzix_ROM.raw").is_file():
        pytest.skip("ROMs or build/fuzix_sd.img not built")

    nano_bin = REPO_ROOT / "fuzix" / "userland" / "bin" / "nano.bin"
    if not nano_bin.is_file():
        pytest.skip("fuzix/userland/bin/nano.bin not built yet (run make -C fuzix userland sd)")

    sd_copy = tmp_path / img_name
    shutil.copyfile(FUZIX_SD_IMAGE, sd_copy)

    bus = MemoryBus(system="neo")
    for fname, addr in [
        ("aim65_neo.raw", 0x200000),
        ("Bank20_Editor.raw", 0x205000),
        ("Bank20_MonitorAPI.raw", 0x208000),
        ("Bank20_Disasm.raw", 0x209000),
        ("Bank20_Mnemonic.raw", 0x20A000),
        ("Bank20_LineEditor.raw", 0x20B000),
        ("Bank20_Monitor.raw", 0x20E000),
        ("Math_ROM.raw", 0x250000),
        ("Fuzix_ROM.raw", 0x270000),
    ]:
        p = ROM_DIR / fname
        if p.is_file():
            bus.load_binary(p.read_bytes(), addr)

    console = MemoryConsoleAdapter()
    devs = setup_neo(bus, sd_image=str(sd_copy), console=console)
    via = devs["via"]
    kbd = devs.get("kbd")
    cpu = CPU65C816(bus)
    bus.set_cpu(cpu)
    cpu.irq_check = lambda: bool(via.irq_active or (kbd is not None and kbd.irq_active))
    cpu.reset()
    return cpu, via, console


def test_nano_gapbuf_host_c_unit_suite(tmp_path: Path) -> None:
    """Phase 1: Compile and run gapbuf.c + test_gapbuf.c on host with strict warnings & ASAN/UBSAN."""
    run = _compile_and_run_host(
        tmp_path,
        "test_gapbuf",
        [NANO_DIR / "gapbuf.c", NANO_DIR / "test_gapbuf.c"],
    )
    assert run.returncode == 0, f"test_gapbuf failed:\nSTDOUT:\n{run.stdout}\nSTDERR:\n{run.stderr}"
    assert "8/8 test groups PASSED" in run.stdout, run.stdout


def test_nano_term_and_view_host_c_unit_suite(tmp_path: Path) -> None:
    """Phase 2: Compile and run term.c + view.c host unit tests (CPR, keys, dynamic layouts, h-scroll)."""
    run = _compile_and_run_host(
        tmp_path,
        "test_term_view",
        [NANO_DIR / "gapbuf.c", NANO_DIR / "term.c", NANO_DIR / "view.c", NANO_DIR / "test_term_view.c"],
    )
    assert run.returncode == 0, f"test_term_view failed:\nSTDOUT:\n{run.stdout}\nSTDERR:\n{run.stderr}"
    assert "3/3 test groups PASSED" in run.stdout, run.stdout


def test_nano_file_io_and_prompts_host_c_unit_suite(tmp_path: Path) -> None:
    """Phase 3: Compile and run file_io.c + interactive status-prompt host unit tests."""
    io_dir = tmp_path / "io"
    io_dir.mkdir()
    run = _compile_and_run_host(
        tmp_path,
        "test_file_prompts",
        [
            NANO_DIR / "gapbuf.c",
            NANO_DIR / "term.c",
            NANO_DIR / "view.c",
            NANO_DIR / "file_io.c",
            NANO_DIR / "test_file_prompts.c",
        ],
        run_args=[str(io_dir)],
    )
    assert run.returncode == 0, f"test_file_prompts failed:\nSTDOUT:\n{run.stdout}\nSTDERR:\n{run.stderr}"
    assert "2/2 test groups PASSED" in run.stdout, run.stdout


def test_nano_host_binary_compiles_cleanly(tmp_path: Path) -> None:
    """Verify full nano binary (gapbuf+term+view+file_io+main) compiles cleanly and rejects non-TTY stdin."""
    run = _compile_and_run_host(
        tmp_path,
        "nano_host",
        [
            NANO_DIR / "gapbuf.c",
            NANO_DIR / "term.c",
            NANO_DIR / "view.c",
            NANO_DIR / "file_io.c",
            NANO_DIR / "main.c",
        ],
    )
    assert run.returncode == 1
    assert "must be a terminal" in run.stderr


@pytest.mark.slow
def test_nano_fuzix_dynamic_sizing_and_editing(tmp_path: Path) -> None:
    """Phase 2 end-to-end FUZIX simulator test: CPR 40x120 -> ^L 18x50 live resize -> ^X discard -> 24x80 fallback."""
    cpu, via, console = _boot_fuzix_sim(tmp_path, "fuzix_nano_p2.img")

    stage = 0
    mark = 0
    for step in range(45_000_000):
        cycles = cpu.step()
        via.tick(cycles if cycles > 0 else 4)
        if step & 0x1FF:
            continue

        txt = console.full_text()
        tail = txt[mark:]

        if stage == 0 and "login: " in tail:
            mark = len(txt)
            console.send_keys("root\r")
            stage = 1
        elif stage == 1 and "# " in tail:
            mark = len(txt)
            console.send_keys("echo hello > /tmp/p2.txt && nano /tmp/p2.txt\r")
            stage = 2
        elif stage == 2 and "\x1b[6n" in tail:
            mark = len(txt)
            console.send_keys("\x1b[40;120R")
            stage = 3
        elif stage == 3 and "\x1b[38;1H" in tail and "\x1b[40;1H" in tail and "Read " in tail:
            mark = len(txt)
            console.send_keys("\x1b[CX\rWorld\x0c")
            stage = 4
        elif stage == 4 and "\x1b[6n" in tail:
            mark = len(txt)
            console.send_keys("\x1b[18;50R")
            stage = 5
        elif stage == 5 and "\x1b[16;1H" in tail and "\x1b[18;1H" in tail:
            # Dirty buffer -> ^X prompts Save modified buffer? -> answer 'n' to discard
            mark = len(txt)
            console.send_keys("\x18")
            stage = 55
        elif stage == 55 and "Save modified buffer?" in tail:
            mark = len(txt)
            console.send_keys("n")
            stage = 6
        elif stage == 6 and "# " in tail:
            mark = len(txt)
            console.send_keys("echo NANO_P2_''A_OK && nano\r")
            stage = 7
        elif stage == 7 and "NANO_P2_A_OK" in tail and "\x1b[22;1H" in tail and "\x1b[24;1H" in tail:
            mark = len(txt)
            console.send_keys("\x18")
            stage = 8
        elif stage == 8 and "# " in tail:
            mark = len(txt)
            console.send_keys("echo NANO_P2_''B_OK\r")
            stage = 9
        elif stage == 9 and "NANO_P2_B_OK" in tail:
            stage = 10
            break

    full = console.full_text()
    assert stage == 10, f"Did not finish all nano Phase 2 stages (stopped at stage={stage}): {_safe_tail(full)}"
    assert not _contains(full, "out of memory"), f"Unexpected OOM warning: {_safe_tail(full)}"
    assert _contains(full, "NANO_P2_A_OK"), f"Missing NANO_P2_A_OK: {_safe_tail(full)}"
    assert _contains(full, "NANO_P2_B_OK"), f"Missing NANO_P2_B_OK: {_safe_tail(full)}"


@pytest.mark.slow
def test_nano_fuzix_full_edit_save_search_replace_and_prompts(tmp_path: Path) -> None:
    """Phase 3 end-to-end FUZIX simulator test: create, ^\\ replace-all, ^_ goto, ^K/^U, ^O save, +line, ^X guard, ^R insert."""
    cpu, via, console = _boot_fuzix_sim(tmp_path, "fuzix_nano_p3.img")

    stage = 0
    mark = 0
    for step in range(90_000_000):
        cycles = cpu.step()
        via.tick(cycles if cycles > 0 else 4)
        if step & 0x1FF:
            continue

        txt = console.full_text()
        tail = txt[mark:]

        if stage == 0 and "login: " in tail:
            mark = len(txt)
            console.send_keys("root\r")
            stage = 1
        elif stage == 1 and "# " in tail:
            mark = len(txt)
            console.send_keys("nano /tmp/p3.txt\r")
            stage = 2
        elif stage == 2 and "\x1b[6n" in tail:
            mark = len(txt)
            console.send_keys("\x1b[24;80R")
            stage = 3
        elif stage == 3 and "New File" in tail and "\x1b[24;1H" in tail:
            # Type 3 lines, jump to BOF (M-<), start Search & Replace (^\)
            mark = len(txt)
            console.send_keys("foo one\rbar two\rfoo three\x1b<\x1c")
            stage = 4
        elif stage == 4 and "Search (to replace)" in tail:
            mark = len(txt)
            console.send_keys("foo\r")
            stage = 5
        elif stage == 5 and "Replace with" in tail:
            mark = len(txt)
            console.send_keys("baz\r")
            stage = 6
        elif stage == 6 and "Replace this instance?" in tail:
            mark = len(txt)
            console.send_keys("a")
            stage = 7
        elif stage == 7 and "Replaced 2 occurrence(s)" in tail:
            # GoTo line 2 (^_)
            mark = len(txt)
            console.send_keys("\x1f")
            stage = 8
        elif stage == 8 and "Enter line number" in tail:
            mark = len(txt)
            console.send_keys("2\r")
            stage = 9
        elif stage == 9 and "Ln 0002/" in tail:
            # Cut & paste line 2 (^K ^U), then WriteOut (^O)
            mark = len(txt)
            console.send_keys("\x0b\x15\x0f")
            stage = 10
        elif stage == 10 and "File Name to Write" in tail and "/tmp/p3.txt" in tail:
            mark = len(txt)
            console.send_keys("\r")
            stage = 11
        elif stage == 11 and "Wrote 3 lines" in tail:
            # Clean buffer -> ^X exits immediately without prompt
            mark = len(txt)
            console.send_keys("\x18")
            stage = 12
        elif stage == 12 and "# " in tail:
            mark = len(txt)
            console.send_keys("cat /tmp/p3.txt && echo P3_''CAT_OK && nano +2 /tmp/p3.txt\r")
            stage = 13
        elif stage == 13 and "P3_CAT_OK" in tail and "\x1b[6n" in tail:
            assert _contains(tail, "baz one") and _contains(tail, "bar two") and _contains(tail, "baz three"), _safe_tail(tail)
            mark = len(txt)
            console.send_keys("\x1b[24;80R")
            stage = 14
        elif stage == 14 and "\x1b[24;1H" in tail:
            # Verify +2 landed on line 2, make dirty edit 'Z', test ^X -> ^C cancel -> ^X -> N discard
            mark = len(txt)
            console.send_keys("Z\x18")
            stage = 15
        elif stage == 15 and "Save modified buffer?" in tail:
            mark = len(txt)
            console.send_keys("\x03")
            stage = 16
        elif stage == 16 and "Cancelled" in tail:
            mark = len(txt)
            console.send_keys("\x18")
            stage = 17
        elif stage == 17 and "Save modified buffer?" in tail:
            mark = len(txt)
            console.send_keys("n")
            stage = 18
        elif stage == 18 and "# " in tail:
            # Open new file /tmp/p3b.txt, type TOP, ^R insert /tmp/p3.txt, save via ^X -> Y -> Enter
            mark = len(txt)
            console.send_keys("nano /tmp/p3b.txt\r")
            stage = 19
        elif stage == 19 and "\x1b[6n" in tail:
            mark = len(txt)
            console.send_keys("\x1b[24;80R")
            stage = 20
        elif stage == 20 and "New File" in tail and "\x1b[24;1H" in tail:
            mark = len(txt)
            console.send_keys("TOP\r\x12")
            stage = 21
        elif stage == 21 and "File to Insert" in tail:
            mark = len(txt)
            console.send_keys("/tmp/p3.txt\r")
            stage = 22
        elif stage == 22 and "Inserted" in tail:
            mark = len(txt)
            console.send_keys("\x18")
            stage = 23
        elif stage == 23 and "Save modified buffer?" in tail:
            mark = len(txt)
            console.send_keys("y")
            stage = 24
        elif stage == 24 and "File Name to Write" in tail and "/tmp/p3b.txt" in tail:
            mark = len(txt)
            console.send_keys("\r")
            stage = 25
        elif stage == 25 and "# " in tail:
            mark = len(txt)
            console.send_keys("cat /tmp/p3b.txt && echo P3_''ALL_OK\r")
            stage = 26
        elif stage == 26 and "P3_ALL_OK" in tail:
            assert _contains(tail, "TOP") and _contains(tail, "baz one") and _contains(tail, "bar two") and _contains(tail, "baz three"), _safe_tail(tail)
            assert not _contains(tail, "Zbar two"), _safe_tail(tail)
            stage = 27
            break

    full = console.full_text()
    assert stage == 27, f"Did not finish all nano Phase 3 stages (stopped at stage={stage}): {_safe_tail(full)}"
    assert not _contains(full, "out of memory"), f"Unexpected OOM warning: {_safe_tail(full)}"


def _cobs_encode(data: bytes) -> bytes:
    out = bytearray([0])
    ci, code = 0, 1
    for b in data:
        if b == 0:
            out[ci] = code
            ci = len(out)
            out.append(0)
            code = 1
        else:
            out.append(b)
            code += 1
            if code == 0xFF:
                out[ci] = code
                ci = len(out)
                out.append(0)
                code = 1
    out[ci] = code
    return bytes(out)


def _cobs_decode(data: bytes) -> bytes:
    out = bytearray()
    i = 0
    while i < len(data):
        code = data[i]
        assert code != 0
        i += 1
        out.extend(data[i : i + code - 1])
        i += code - 1
        if code < 0xFF and i < len(data):
            out.append(0)
    return bytes(out)


def _mux_frame(ftype: int, chan: int, payload: bytes = b"") -> bytes:
    return _cobs_encode(bytes([0x40 | ftype, chan]) + payload) + b"\x00"


@pytest.mark.slow
def test_nano_over_neo_mux_v1_and_man_page(tmp_path: Path) -> None:
    """Phase 4 end-to-end test: man 1 nano + /bin/nano CPR & ^L resize over NEO-MUX v1 (/dev/tty2 as neo)."""
    import struct
    from collections import deque
    from aim65_neo_sim.cpu.cpu_65c816 import CPU65C816
    from aim65_neo_sim.hal.neo import setup_neo
    from aim65_neo_sim.hal.neo.uart_xr68m752 import ConsoleAdapter
    from aim65_neo_sim.memory import MemoryBus
    from tests.test_fuzix_flash_boot import FUZIX_SD_IMAGE, ROM_DIR

    if not FUZIX_SD_IMAGE.is_file() or not (ROM_DIR / "Fuzix_ROM.raw").is_file():
        pytest.skip("ROMs or build/fuzix_sd.img not built")

    nano_bin = REPO_ROOT / "fuzix" / "userland" / "bin" / "nano.bin"
    if not nano_bin.is_file():
        pytest.skip("fuzix/userland/bin/nano.bin not built yet (run make -C fuzix userland sd)")

    class _RawMuxConsole(ConsoleAdapter):
        def __init__(self) -> None:
            self.tx = bytearray()
            self.rx: deque[int] = deque()

        def on_tx(self, value: int) -> None:
            self.tx.append(value & 0xFF)

        def poll_rx(self, rx_fifo: deque) -> None:
            maxlen = rx_fifo.maxlen or 64
            while self.rx and len(rx_fifo) < maxlen:
                rx_fifo.append(self.rx.popleft())

        def send_bytes(self, data: bytes) -> None:
            self.rx.extend(data)

    sd_copy = tmp_path / "fuzix_nano_p4_mux.img"
    shutil.copyfile(FUZIX_SD_IMAGE, sd_copy)

    bus = MemoryBus(system="neo")
    for fname, addr in [
        ("aim65_neo.raw", 0x200000),
        ("Bank20_Editor.raw", 0x205000),
        ("Bank20_MonitorAPI.raw", 0x208000),
        ("Bank20_Disasm.raw", 0x209000),
        ("Bank20_Mnemonic.raw", 0x20A000),
        ("Bank20_LineEditor.raw", 0x20B000),
        ("Bank20_Monitor.raw", 0x20E000),
        ("Math_ROM.raw", 0x250000),
        ("Fuzix_ROM.raw", 0x270000),
    ]:
        p = ROM_DIR / fname
        if p.is_file():
            bus.load_binary(p.read_bytes(), addr)

    con = _RawMuxConsole()
    devs = setup_neo(bus, sd_image=str(sd_copy), console=con)
    via = devs["via"]
    kbd = devs.get("kbd")
    cpu = CPU65C816(bus)
    bus.set_cpu(cpu)
    cpu.irq_check = lambda: bool(via.irq_active or (kbd is not None and kbd.irq_active))
    cpu.reset()

    mux_started = False
    mux_rx_pos = 0
    cobs_buf = bytearray()
    got_hello = False
    ch_text = {0: "", 1: "", 2: "", 3: "", 4: ""}

    stage = 0
    mark2 = 0

    for step in range(85_000_000):
        cycles = cpu.step()
        via.tick(cycles if cycles > 0 else 4)
        if step & 0x1FF:
            continue

        if not mux_started:
            if b"\x1b_NEO-MUX 1\x1b\\" in con.tx and b"login: " in con.tx:
                mux_rx_pos = len(con.tx)
                con.send_bytes(
                    b"\x00"
                    + _mux_frame(0x01, 0, b"NM\x01\x04\x40\x00")
                    + _mux_frame(0x08, 0, struct.pack("<H", 0x1234))
                )
                mux_started = True
            continue

        while mux_rx_pos < len(con.tx):
            b = con.tx[mux_rx_pos]
            mux_rx_pos += 1
            if b == 0:
                if cobs_buf:
                    dec = _cobs_decode(bytes(cobs_buf))
                    cobs_buf.clear()
                    vt, ch, pl = dec[0], dec[1], dec[2:]
                    assert (vt & 0xC0) == 0x40
                    ft = vt & 0x3F
                    if ft == 0x01 and ch == 0 and pl[:3] == b"NM\x01":
                        got_hello = True
                    elif ft == 0x02 and ch in ch_text:
                        ch_text[ch] += pl.decode("latin-1", errors="replace")
            else:
                cobs_buf.append(b)

        t2 = ch_text[2]
        tail2 = t2[mark2:]

        if stage == 0 and got_hello:
            # Open virtual terminal channel 2 (/dev/tty2) at 100x32 (Web Terminal pane size)
            con.send_bytes(_mux_frame(0x04, 2, bytes([100, 32])))
            stage = 1
        elif stage == 1 and "login: " in tail2:
            mark2 = len(t2)
            con.send_bytes(_mux_frame(0x02, 2, b"neo\r"))
            stage = 2
        elif stage == 2 and "$ " in tail2:
            # 1. Verify on-target man page renders cleanly
            mark2 = len(t2)
            con.send_bytes(_mux_frame(0x02, 2, b"man nano | cat && echo MAN_''NANO_OK\r"))
            stage = 3
        elif stage == 3 and "MAN_NANO_OK" in tail2:
            assert _contains(tail2, "NANO(1)") and _contains(tail2, "Ctrl-O") and _contains(tail2, "Ctrl-L"), _safe_tail(tail2)
            # 2. Launch nano over NEO-MUX channel 2
            mark2 = len(t2)
            con.send_bytes(_mux_frame(0x02, 2, b"nano /tmp/mux_nano.txt\r"))
            stage = 4
        elif stage == 4 and "\x1b[6n" in tail2:
            # Simulate xterm.js onData CPR reply for 32x100 pane
            mark2 = len(t2)
            con.send_bytes(_mux_frame(0x02, 2, b"\x1b[32;100R"))
            stage = 5
        elif stage == 5 and "\x1b[30;1H" in tail2 and "\x1b[32;1H" in tail2 and "New File" in tail2:
            # Type text, send MUX_RESIZE (60x20) + ^L to verify live browser-pane reflow
            mark2 = len(t2)
            con.send_bytes(
                _mux_frame(0x02, 2, b"NEO-MUX OK")
                + _mux_frame(0x06, 2, bytes([60, 20]))
                + _mux_frame(0x02, 2, b"\x0c")
            )
            stage = 6
        elif stage == 6 and "\x1b[6n" in tail2:
            # Simulate xterm.js CPR reply for resized 20x60 pane
            mark2 = len(t2)
            con.send_bytes(_mux_frame(0x02, 2, b"\x1b[20;60R"))
            stage = 7
        elif stage == 7 and "\x1b[18;1H" in tail2 and "\x1b[20;1H" in tail2:
            # Save (^O + Enter)
            mark2 = len(t2)
            con.send_bytes(_mux_frame(0x02, 2, b"\x0f"))
            stage = 8
        elif stage == 8 and "File Name to Write" in tail2 and "/tmp/mux_nano.txt" in tail2:
            mark2 = len(t2)
            con.send_bytes(_mux_frame(0x02, 2, b"\r"))
            stage = 9
        elif stage == 9 and "Wrote 1 lines" in tail2:
            # Clean exit (^X)
            mark2 = len(t2)
            con.send_bytes(_mux_frame(0x02, 2, b"\x18"))
            stage = 10
        elif stage == 10 and "$ " in tail2:
            mark2 = len(t2)
            con.send_bytes(_mux_frame(0x02, 2, b"cat /tmp/mux_nano.txt && echo MUX_''NANO_OK\r"))
            stage = 11
        elif stage == 11 and "MUX_NANO_OK" in tail2:
            assert _contains(tail2, "NEO-MUX OK"), _safe_tail(tail2)
            stage = 12
            break

    assert got_hello, "NEO-MUX v1 HELLO handshake did not complete"
    assert stage == 12, f"Did not finish Phase 4 NEO-MUX nano test (stopped at stage={stage}): {_safe_tail(ch_text[2])}"
    assert not _contains(ch_text[2], "out of memory"), f"Unexpected OOM warning on tty2: {_safe_tail(ch_text[2])}"


@pytest.mark.slow
def test_nano_fuzix_multibank_80k_large_file(tmp_path: Path) -> None:
    """Phase 5 end-to-end MB81 multi-bank test: create 80 KiB file (>64 KiB bank boundary), edit head & tail, save, verify."""
    cpu, via, console = _boot_fuzix_sim(tmp_path, "fuzix_nano_p5_mb81.img")

    # Verify nano.bin actually carries the MB81 multi-bank header (a_hints = 0x80 | 8 = 0x88)
    nano_hdr = (REPO_ROOT / "fuzix" / "userland" / "bin" / "nano.bin").read_bytes()[:16]
    assert (nano_hdr[5] & 0x80) != 0 and (nano_hdr[5] & 0x0F) == 8, f"Expected MB81 +8 banks in nano.bin, got hints={nano_hdr[5]:#x}"

    stage = 0
    mark = 0
    for step in range(180_000_000):
        cycles = cpu.step()
        via.tick(cycles if cycles > 0 else 4)
        if step & 0x1FF:
            continue

        txt = console.full_text()
        tail = txt[mark:]

        if stage == 0 and "login: " in tail:
            mark = len(txt)
            console.send_keys("root\r")
            stage = 1
        elif stage == 1 and "# " in tail:
            # Build an 81,920-byte (80 KiB, 1,280-line) ASCII file in short (<100 B) TTY lines
            # so FUZIX's 255-byte canonical TTY input buffer never truncates any command.
            mark = len(txt)
            console.send_keys(
                "echo 0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcde > /tmp/k1\r"
            )
            stage = 20
        elif stage == 20 and "# " in tail:
            mark = len(txt)
            console.send_keys(
                "cat /tmp/k1 /tmp/k1 /tmp/k1 /tmp/k1 > /tmp/k2 && "
                "cat /tmp/k2 /tmp/k2 /tmp/k2 /tmp/k2 > /tmp/k3\r"
            )
            stage = 21
        elif stage == 21 and "# " in tail:
            mark = len(txt)
            console.send_keys(
                "cat /tmp/k3 /tmp/k3 /tmp/k3 /tmp/k3 > /tmp/k4 && "
                "cat /tmp/k4 /tmp/k4 /tmp/k4 /tmp/k4 > /tmp/k5\r"
            )
            stage = 22
        elif stage == 22 and "# " in tail:
            mark = len(txt)
            console.send_keys(
                "cat /tmp/k5 /tmp/k5 /tmp/k5 /tmp/k5 /tmp/k5 > /tmp/big.txt && echo MK80K_''OK\r"
            )
            stage = 3
        elif stage == 3 and "MK80K_OK" in tail and "# " in tail:
            mark = len(txt)
            console.send_keys("nano /tmp/big.txt\r")
            stage = 4
        elif stage == 4 and "\x1b[6n" in tail:
            mark = len(txt)
            console.send_keys("\x1b[24;80R")
            stage = 5
        elif stage == 5 and "Read 1280 lines" in tail and "\x1b[24;1H" in tail:
            assert not _contains(tail, "Truncated"), _safe_tail(tail)
            # Insert HEAD_ at byte 0 (Bank 1), jump to EOF with Alt-> (slides 80 KiB across Bank 1 <-> Bank 2)
            mark = len(txt)
            console.send_keys("HEAD_\x1b>")
            stage = 6
        elif stage == 6 and "Ln 1281/1281" in tail:
            # Type TAIL_80K at byte > 81,920 (Bank 2), then WriteOut (^O)
            mark = len(txt)
            console.send_keys("TAIL_80K\x0f")
            stage = 7
        elif stage == 7 and "File Name to Write" in tail and "/tmp/big.txt" in tail:
            mark = len(txt)
            console.send_keys("\r")
            stage = 8
        elif stage == 8 and "Wrote 1281 lines (81934 B)" in tail:
            # Clean exit (^X)
            mark = len(txt)
            console.send_keys("\x18")
            stage = 9
        elif stage == 9 and "# " in tail:
            mark = len(txt)
            console.send_keys(
                "wc -c /tmp/big.txt && fgrep HEAD_ /tmp/big.txt && "
                "fgrep TAIL_80K /tmp/big.txt && echo BIG80K_''OK\r"
            )
            stage = 10
        elif stage == 10 and "BIG80K_OK" in tail:
            assert _contains(tail, "81934"), _safe_tail(tail)
            assert _contains(tail, "HEAD_0123456789abcdef"), _safe_tail(tail)
            assert _contains(tail, "TAIL_80K"), _safe_tail(tail)
            stage = 11
            break

    full = console.full_text()
    assert stage == 11, f"Did not finish Phase 5 80 KiB MB81 test (stopped at stage={stage}): {_safe_tail(full)}"
    assert not _contains(full, "out of memory"), f"Unexpected OOM warning: {_safe_tail(full)}"
