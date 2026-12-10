from __future__ import annotations

from pathlib import Path
import pytest


def _load_intel_hex(aim65, hex_path: Path) -> None:
    upper = 0
    for raw_line in hex_path.read_text(encoding="ascii").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        assert line.startswith(":")
        byte_count = int(line[1:3], 16)
        addr16 = int(line[3:7], 16)
        rec_type = int(line[7:9], 16)
        data = bytes.fromhex(line[9 : 9 + byte_count * 2])
        if rec_type == 0x00:
            aim65.write_mem(upper + addr16, data)
        elif rec_type == 0x01:
            break
        elif rec_type == 0x04:
            upper = int.from_bytes(data, "big") << 16
        elif rec_type == 0x02:
            upper = int.from_bytes(data, "big") << 4


def test_calypsi_hello_sddos_end_to_end(aim65, sd_integrity_guard) -> None:
    hex_path = Path(__file__).resolve().parent.parent / "build" / "calypsi" / "apps" / "hello_sddos.hex"
    if not hex_path.is_file():
        pytest.skip("hello_sddos.hex not built; run 'make -C calypsi'")

    aim65.boot()
    _load_intel_hex(aim65, hex_path)

    # Set Monitor target address to $02:0000 (__program_start) and run via G/
    aim65.send("*02:0000\r")
    aim65.expect("<")

    output = aim65.send_command("G/", append_cr=False, max_steps=30_000_000)

    assert "AIM-65 NEO Calypsi C Runtime Ready!" in output
    assert "RAM Banks: 32 (2048 KB)" in output
    assert "Read 40 bytes: Hello from AIM-65 NEO SD-DOS via stdio!" in output


def test_calypsi_rtc_and_file_ops_end_to_end(aim65, sd_integrity_guard) -> None:
    hex_path = Path(__file__).resolve().parent.parent / "build" / "calypsi" / "apps" / "test_rtc_sddos.hex"
    if not hex_path.is_file():
        pytest.skip("test_rtc_sddos.hex not built; run 'make -C calypsi'")

    aim65.boot()
    _load_intel_hex(aim65, hex_path)

    aim65.send("*02:0000\r")
    aim65.expect("<")

    output = aim65.send_command("G/", append_cr=False, max_steps=30_000_000)

    assert "RTC_SET=0 RTC_GET=0" in output
    assert "RTC=26-11-26 14:35" in output
    assert "TIME_OK=1" in output
    assert "RENAME=0 OLD_GONE=1 READ=Rename+Unlink OK" in output
    assert "UNLINK=0 NEW_GONE=1" in output


def test_calypsi_hierarchical_paths_end_to_end(aim65, sd_integrity_guard) -> None:
    hex_path = Path(__file__).resolve().parent.parent / "build" / "calypsi" / "apps" / "test_paths_sddos.hex"
    if not hex_path.is_file():
        pytest.skip("test_paths_sddos.hex not built; run 'make -C calypsi'")

    aim65.boot()

    # Create subdirectories via SD-DOS shell before running the C program
    aim65.send(">")
    aim65.expect("SD> ", max_steps=5_000_000)
    for cmd in ("MKDIR DIR1", "MKDIR DIR1/SUB", "MKDIR DIR2"):
        aim65.send(cmd + "\r")
        aim65.expect("SD> ", max_steps=5_000_000)
    aim65.send("\x1b")
    aim65.expect("<", max_steps=5_000_000)

    _load_intel_hex(aim65, hex_path)

    aim65.send("*02:0000\r")
    aim65.expect("<")

    output = aim65.send_command("G/", append_cr=False, max_steps=30_000_000)

    assert "DOTDOT_READ=Nested Path OK" in output
    assert "XDIR_RENAME=0 OLD_GONE=1 READ=Nested Path OK" in output
    assert "UNLINK=0 GONE=1" in output
    assert "BAD_DIR_REJECT=1" in output


def test_calypsi_directory_apis_end_to_end(aim65, sd_integrity_guard) -> None:
    hex_path = Path(__file__).resolve().parent.parent / "build" / "calypsi" / "apps" / "test_dirs_sddos.hex"
    if not hex_path.is_file():
        pytest.skip("test_dirs_sddos.hex not built; run 'make -C calypsi'")

    aim65.boot()
    _load_intel_hex(aim65, hex_path)

    aim65.send("*02:0000\r")
    aim65.expect("<")

    output = aim65.send_command("G/", append_cr=False, max_steps=40_000_000)

    assert "INIT_CWD=0:/" in output
    assert "MKDIR=0,0 DUP_REJECT=1" in output
    assert "CHDIR_NEST=0 CWD=0:/CDIR/NEST" in output
    assert "UP=0:/CDIR READ=Dir API OK NONEMPTY_REJECT=1" in output
    assert "CLEANUP=0,0,0 ROOT=/ RM_CDIR=0 GONE=1" in output


def test_calypsi_append_end_to_end(aim65, sd_integrity_guard) -> None:
    hex_path = Path(__file__).resolve().parent.parent / "build" / "calypsi" / "apps" / "test_append_sddos.hex"
    if not hex_path.is_file():
        pytest.skip("test_append_sddos.hex not built; run 'make -C calypsi'")

    aim65.boot()
    _load_intel_hex(aim65, hex_path)

    aim65.send("*02:0000\r")
    aim65.expect("<")

    output = aim65.send_command("G/", append_cr=False, max_steps=30_000_000)
    assert "APPEND_OK=18:Line1\r\nLine2\r\nLine3\r\n" in output or "APPEND_OK=18:Line1" in output
    assert "Line2" in output and "Line3" in output
