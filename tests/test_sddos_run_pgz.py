"""End-to-end tests for SD-DOS `RUN` command with Calypsi .pgz executables."""

from pathlib import Path
import shutil
import struct
import subprocess

import pytest

from conftest import AIM65TestHarness, DEFAULT_ROM_DIR, DEFAULT_SD_IMG

REPO_ROOT = Path(__file__).resolve().parent.parent
CALYPSI_DIR = REPO_ROOT / "calypsi"
EXAMPLES_DIR = CALYPSI_DIR / "examples"
TESTS_DIR = EXAMPLES_DIR.parent / "tests"


def _build_example_pgz(tmp_path: Path, target_name: str) -> bytes:
    """Build target_name via calypsi/examples/Makefile using sources in calypsi/examples/."""
    if not shutil.which("cc65816") or not shutil.which("ln65816"):
        pytest.skip("Calypsi toolchain (cc65816/ln65816) not in PATH")

    obj_dir = tmp_path / "obj"
    out_dir = tmp_path / "pgz"
    target_path = out_dir / target_name
    subprocess.run(
        [
            "make",
            "-C",
            str(TESTS_DIR if target_name in {"TESTRTC.PGZ", "PATHS.PGZ", "DIRS.PGZ", "TESTIRQ.PGZ", "APPEND.PGZ"} else EXAMPLES_DIR),
            "OBJ_DIR=" + str(obj_dir),
            "OUT_DIR=" + str(out_dir),
            str(target_path),
        ],
        check=True,
    )

    data = target_path.read_bytes()
    assert data[0] in (ord("Z"), ord("z")), f"Unexpected PGZ header byte: {data[:8]!r}"
    return data


def _fmt24(addr: int) -> str:
    return f"{(addr >> 16) & 0xFF:02X}:{addr & 0xFFFF:04X}"


def _stage_file_via_monitor_dump(aim65: AIM65TestHarness, filename: str, payload: bytes) -> None:
    """Write payload into Bank 05 SRAM and save to FAT16 via Monitor D."""
    assert 1 <= len(payload) <= 0xFFFF, f"Payload size {len(payload)} out of single DUMP range"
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


def test_sddos_run_calypsi_hello_pgz(tmp_path: Path) -> None:
    """Build hello_sddos.c -> HELLO.PGZ, stage to SD, execute RUN HELLO, and verify return."""
    pgz_bytes = _build_example_pgz(tmp_path, "HELLO.PGZ")

    sd_copy = tmp_path / "sdcard.img"
    shutil.copy2(str(DEFAULT_SD_IMG), str(sd_copy))

    with AIM65TestHarness.from_rom_dir(str(DEFAULT_ROM_DIR), sd_image=str(sd_copy)) as aim65:
        aim65.boot()
        _stage_file_via_monitor_dump(aim65, "HELLO.PGZ", pgz_bytes)

        aim65.send(">")
        aim65.expect("SD>")
        aim65.send("RUN HELLO\r")

        aim65.expect("AIM-65 NEO Calypsi C Runtime Ready!", max_steps=30_000_000)
        aim65.expect("Read 40 bytes: Hello from AIM-65 NEO SD-DOS via stdio!", max_steps=50_000_000)
        aim65.expect("SD>", max_steps=10_000_000)

        aim65.send("CAT CTEST.TXT\r")
        aim65.expect("Hello from AIM-65 NEO SD-DOS via stdio!", max_steps=20_000_000)
        aim65.expect("SD>")

        aim65.send("RUN HELLO.PGZ\r")
        aim65.expect("Read 40 bytes: Hello from AIM-65 NEO SD-DOS via stdio!", max_steps=50_000_000)
        aim65.expect("SD>", max_steps=10_000_000)

        aim65.send("\x1b")
        aim65.expect("<")


def test_sddos_run_calypsi_rtc_pgz(tmp_path: Path) -> None:
    """Build test_rtc_sddos.c -> TESTRTC.PGZ, run via SD-DOS, and verify RTC + rename/unlink."""
    pgz_bytes = _build_example_pgz(tmp_path, "TESTRTC.PGZ")

    sd_copy = tmp_path / "sdcard.img"
    shutil.copy2(str(DEFAULT_SD_IMG), str(sd_copy))

    with AIM65TestHarness.from_rom_dir(str(DEFAULT_ROM_DIR), sd_image=str(sd_copy)) as aim65:
        aim65.boot()
        _stage_file_via_monitor_dump(aim65, "TESTRTC.PGZ", pgz_bytes)

        aim65.send(">")
        aim65.expect("SD>")
        aim65.send("RUN TESTRTC\r")

        aim65.expect("RTC_SET=0 RTC_GET=0", max_steps=30_000_000)
        aim65.expect("RTC=26-11-26 14:35", max_steps=10_000_000)
        aim65.expect("TIME_OK=1", max_steps=10_000_000)
        aim65.expect("RENAME=0 OLD_GONE=1 READ=Rename+Unlink OK", max_steps=50_000_000)
        aim65.expect("UNLINK=0 NEW_GONE=1", max_steps=30_000_000)
        aim65.expect("SD>", max_steps=10_000_000)


def test_sddos_run_calypsi_paths_pgz(tmp_path: Path) -> None:
    """Build test_paths_sddos.c -> PATHS.PGZ, prepare subdirs, and verify path operations."""
    pgz_bytes = _build_example_pgz(tmp_path, "PATHS.PGZ")

    sd_copy = tmp_path / "sdcard.img"
    shutil.copy2(str(DEFAULT_SD_IMG), str(sd_copy))

    with AIM65TestHarness.from_rom_dir(str(DEFAULT_ROM_DIR), sd_image=str(sd_copy)) as aim65:
        aim65.boot()
        _stage_file_via_monitor_dump(aim65, "PATHS.PGZ", pgz_bytes)

        aim65.send(">")
        aim65.expect("SD>")

        for d in ("DIR1", "DIR1/SUB", "DIR2"):
            aim65.send("MKDIR " + d + "\r")
            aim65.expect("SD>", max_steps=20_000_000)

        aim65.send("RUN PATHS\r")
        aim65.expect("DOTDOT_READ=Nested Path OK", max_steps=50_000_000)
        aim65.expect("XDIR_RENAME=0 OLD_GONE=1 READ=Nested Path OK", max_steps=50_000_000)
        aim65.expect("UNLINK=0 GONE=1", max_steps=30_000_000)
        aim65.expect("BAD_DIR_REJECT=1", max_steps=30_000_000)
        aim65.expect("SD>", max_steps=10_000_000)


def test_sddos_run_calypsi_dirs_pgz(tmp_path: Path) -> None:
    """Build test_dirs_sddos.c -> DIRS.PGZ, run via SD-DOS, and verify directory APIs."""
    pgz_bytes = _build_example_pgz(tmp_path, "DIRS.PGZ")

    sd_copy = tmp_path / "sdcard.img"
    shutil.copy2(str(DEFAULT_SD_IMG), str(sd_copy))

    with AIM65TestHarness.from_rom_dir(str(DEFAULT_ROM_DIR), sd_image=str(sd_copy)) as aim65:
        aim65.boot()
        _stage_file_via_monitor_dump(aim65, "DIRS.PGZ", pgz_bytes)

        aim65.send(">")
        aim65.expect("SD>")
        aim65.send("RUN DIRS\r")

        aim65.expect("INIT_CWD=0:/", max_steps=30_000_000)
        aim65.expect("MKDIR=0,0 DUP_REJECT=1", max_steps=40_000_000)
        aim65.expect("CHDIR_NEST=0 CWD=0:/CDIR/NEST", max_steps=30_000_000)
        aim65.expect("UP=0:/CDIR READ=Dir API OK NONEMPTY_REJECT=1", max_steps=50_000_000)
        aim65.expect("CLEANUP=0,0,0 ROOT=/ RM_CDIR=0 GONE=1", max_steps=50_000_000)
        aim65.expect("SD>", max_steps=10_000_000)


def test_sddos_run_pgz_protection_and_format_checks(tmp_path: Path) -> None:
    """Verify RUN rejects non-PGZ files (BAD PGZ) and protected RAM segments (PROT ERR)."""
    sd_copy = tmp_path / "sdcard.img"
    shutil.copy2(str(DEFAULT_SD_IMG), str(sd_copy))

    bad_magic = b"NOT_A_PGZ_BINARY"

    prot_bank1f = (
        b"Z"
        + struct.pack("<I", 0x1F0000)[:3]
        + struct.pack("<I", 4)[:3]
        + b"\x00\x00\x00\x00"
        + struct.pack("<I", 0x020000)[:3]
        + b"\x00\x00\x00"
    )

    prot_bank00 = (
        b"Z"
        + struct.pack("<I", 0x00A400)[:3]
        + struct.pack("<I", 4)[:3]
        + b"\x00\x00\x00\x00"
        + struct.pack("<I", 0x020000)[:3]
        + b"\x00\x00\x00"
    )

    with AIM65TestHarness.from_rom_dir(str(DEFAULT_ROM_DIR), sd_image=str(sd_copy)) as aim65:
        aim65.boot()
        _stage_file_via_monitor_dump(aim65, "JUNK.PGZ", bad_magic)
        _stage_file_via_monitor_dump(aim65, "BAD1F.PGZ", prot_bank1f)
        _stage_file_via_monitor_dump(aim65, "BADA4.PGZ", prot_bank00)

        aim65.send(">")
        aim65.expect("SD>")

        aim65.send("RUN JUNK.PGZ\r")
        aim65.expect("BAD PGZ")
        aim65.expect("SD>")

        aim65.send("RUN BAD1F.PGZ\r")
        aim65.expect("PROT ERR")
        aim65.expect("SD>")

        aim65.send("RUN BADA4.PGZ\r")
        aim65.expect("PROT ERR")
        aim65.expect("SD>")


def test_sddos_run_calypsi_args_pgz(tmp_path: Path) -> None:
    """Build args_sddos.c -> ARGS.PGZ and verify argc/argv edge cases via SD-DOS RUN."""
    pgz_bytes = _build_example_pgz(tmp_path, "ARGS.PGZ")

    sd_copy = tmp_path / "sdcard.img"
    shutil.copy2(str(DEFAULT_SD_IMG), str(sd_copy))

    with AIM65TestHarness.from_rom_dir(str(DEFAULT_ROM_DIR), sd_image=str(sd_copy)) as aim65:
        aim65.boot()
        _stage_file_via_monitor_dump(aim65, "ARGS.PGZ", pgz_bytes)

        aim65.send(">")
        aim65.expect("SD>")

        # 1. No extra arguments -> argc=1, argv[0]=<ARGS>, argv[1]==NULL
        aim65.send("RUN ARGS\r")
        aim65.expect("argc=1 null_term=1", max_steps=30_000_000)
        aim65.expect("argv[0]=<ARGS>", max_steps=10_000_000)
        aim65.expect("SD>", max_steps=10_000_000)

        # 2. Multiple spaces + quoted string with spaces
        aim65.send('RUN ARGS   one   "two three"   4\r')
        aim65.expect("argc=4 null_term=1", max_steps=30_000_000)
        aim65.expect("argv[0]=<ARGS>", max_steps=10_000_000)
        aim65.expect("argv[1]=<one>", max_steps=10_000_000)
        aim65.expect("argv[2]=<two three>", max_steps=10_000_000)
        aim65.expect("argv[3]=<4>", max_steps=10_000_000)
        aim65.expect("SD>", max_steps=10_000_000)

        # 3. Empty quoted string + unclosed trailing quote + explicit .PGZ extension
        aim65.send('RUN ARGS.PGZ "" "tail arg\r')
        aim65.expect("argc=3 null_term=1", max_steps=30_000_000)
        aim65.expect("argv[0]=<ARGS.PGZ>", max_steps=10_000_000)
        aim65.expect("argv[1]=<>", max_steps=10_000_000)
        aim65.expect("argv[2]=<tail arg>", max_steps=10_000_000)
        aim65.expect("SD>", max_steps=10_000_000)


def test_sddos_run_calypsi_copy_pgz(tmp_path: Path) -> None:
    """Build copy_sddos.c -> COPY.PGZ and verify CLI file copy + argv survival across SD I/O."""
    pgz_bytes = _build_example_pgz(tmp_path, "COPY.PGZ")
    sample_payload = b"Command-line copy via argc/argv OK!\r\n"

    sd_copy = tmp_path / "sdcard.img"
    shutil.copy2(str(DEFAULT_SD_IMG), str(sd_copy))

    with AIM65TestHarness.from_rom_dir(str(DEFAULT_ROM_DIR), sd_image=str(sd_copy)) as aim65:
        aim65.boot()
        _stage_file_via_monitor_dump(aim65, "COPY.PGZ", pgz_bytes)
        _stage_file_via_monitor_dump(aim65, "SRC.TXT", sample_payload)

        aim65.send(">")
        aim65.expect("SD>")

        # 1. Missing arguments -> prints usage and returns cleanly to SD>
        aim65.send("RUN COPY\r")
        aim65.expect("USAGE: COPY <src> <dst>", max_steps=30_000_000)
        aim65.expect("EXIT=1", max_steps=10_000_000)
        aim65.expect("SD>", max_steps=10_000_000)

        # 2. Copy SRC.TXT -> DST.TXT and verify argv strings survive fopen/fclose
        aim65.send("RUN COPY SRC.TXT DST.TXT\r")
        aim65.expect(f"COPIED SRC.TXT -> DST.TXT ({len(sample_payload)} bytes)", max_steps=50_000_000)
        aim65.expect("SD>", max_steps=10_000_000)

        # 3. Verify copied file contents via SD-DOS CAT
        aim65.send("CAT DST.TXT\r")
        aim65.expect("Command-line copy via argc/argv OK!", max_steps=20_000_000)
        aim65.expect("SD>", max_steps=10_000_000)


def test_sddos_run_bin_fallback(tmp_path: Path) -> None:
    """Verify RUN falls back to /BIN when invoked from a subdirectory without a path."""
    pgz_bytes = _build_example_pgz(tmp_path, "ARGS.PGZ")

    sd_copy = tmp_path / "sdcard.img"
    shutil.copy2(str(DEFAULT_SD_IMG), str(sd_copy))

    with AIM65TestHarness.from_rom_dir(str(DEFAULT_ROM_DIR), sd_image=str(sd_copy)) as aim65:
        aim65.boot()
        _stage_file_via_monitor_dump(aim65, "ARGS.PGZ", pgz_bytes)

        aim65.send(">")
        aim65.expect("SD>")

        # Move ARGS.PGZ into /BIN and switch into /WORK
        aim65.send("MKDIR BIN\r")
        aim65.expect("SD>")
        aim65.send("MV ARGS.PGZ /BIN/ARGS.PGZ\r")
        aim65.expect("SD>")
        aim65.send("MKDIR WORK\r")
        aim65.expect("SD>")
        aim65.send("CD WORK\r")
        aim65.expect("SD>")

        # Running bare "RUN ARGS" from /WORK should find /BIN/ARGS.PGZ
        aim65.send("RUN ARGS frombin\r")
        aim65.expect("argc=2 null_term=1", max_steps=30_000_000)
        aim65.expect("argv[0]=<ARGS>", max_steps=10_000_000)
        aim65.expect("argv[1]=<frombin>", max_steps=10_000_000)
        aim65.expect("SD>", max_steps=10_000_000)

        # Explicit relative path should NOT fall back to /BIN
        aim65.send("RUN ./ARGS\r")
        aim65.expect("NOT FOUND", max_steps=20_000_000)
        aim65.expect("SD>", max_steps=10_000_000)


def test_sddos_run_calypsi_ls_pgz(tmp_path: Path) -> None:
    """Verify C sd_opendir/sd_readdir/sd_closedir via LS.PGZ on root and subdir."""
    pgz_bytes = _build_example_pgz(tmp_path, "LS.PGZ")

    sd_copy = tmp_path / "sdcard.img"
    shutil.copy2(str(DEFAULT_SD_IMG), str(sd_copy))

    with AIM65TestHarness.from_rom_dir(str(DEFAULT_ROM_DIR), sd_image=str(sd_copy)) as aim65:
        aim65.boot()
        aim65.send(">")
        aim65.expect("SD>")
        aim65.send("INIT\r")
        aim65.expect("ERASE ALL? ")
        aim65.send("Y")
        aim65.expect("SD>", max_steps=30_000_000)
        aim65.send("\x1b")
        aim65.expect("<")

        _stage_file_via_monitor_dump(aim65, "LS.PGZ", pgz_bytes)
        _stage_file_via_monitor_dump(aim65, "NOTE.TXT", b"hello dir")

        aim65.send(">")
        aim65.expect("SD>")
        aim65.send("MKDIR SUB\r")
        aim65.expect("SD>")

        # List current directory (root)
        aim65.send("RUN LS\r")
        out = aim65.expect("TOTAL=3\r\n", max_steps=30_000_000)
        assert "LS.PGZ" in out
        assert "NOTE.TXT" in out and "9 B" in out
        assert "SUB" in out and "<DIR>" in out
        aim65.expect("SD>", max_steps=10_000_000)

        # List subdirectory by path argument
        aim65.send("RUN LS /SUB\r")
        sub_out = aim65.expect("TOTAL=2", max_steps=30_000_000)
        assert "." in sub_out and ".." in sub_out
        aim65.expect("SD>", max_steps=10_000_000)

        # Missing directory returns exit code 1
        aim65.send("RUN LS /NOPE\r")
        aim65.expect("OPENDIR FAILED: /NOPE", max_steps=30_000_000)
        aim65.expect("EXIT=1", max_steps=10_000_000)
        aim65.expect("SD>", max_steps=10_000_000)


def test_sddos_run_skips_same_named_dir_for_bin_fallback(tmp_path: Path) -> None:
    """Verify RUN/bare command skips a same-named directory and falls back to /BIN."""
    pgz_bytes = _build_example_pgz(tmp_path, "ARGS.PGZ")

    sd_copy = tmp_path / "sdcard.img"
    shutil.copy2(str(DEFAULT_SD_IMG), str(sd_copy))

    with AIM65TestHarness.from_rom_dir(str(DEFAULT_ROM_DIR), sd_image=str(sd_copy)) as aim65:
        aim65.boot()
        _stage_file_via_monitor_dump(aim65, "ARGS.PGZ", pgz_bytes)

        aim65.send(">")
        aim65.expect("SD>")

        # Put ARGS.PGZ in /BIN and create a colliding directory /ARGS in root
        aim65.send("MKDIR BIN\r")
        aim65.expect("SD>")
        aim65.send("MV ARGS.PGZ /BIN/ARGS.PGZ\r")
        aim65.expect("SD>")
        aim65.send("MKDIR ARGS\r")
        aim65.expect("SD>")

        # Bare command "ARGS" must skip /ARGS directory and execute /BIN/ARGS.PGZ
        aim65.send("ARGS barecmd\r")
        aim65.expect("argc=2 null_term=1", max_steps=30_000_000)
        aim65.expect("argv[0]=<ARGS>", max_steps=10_000_000)
        aim65.expect("argv[1]=<barecmd>", max_steps=10_000_000)
        aim65.expect("SD>", max_steps=10_000_000)

        # Explicit "RUN ARGS" must also skip /ARGS directory and execute /BIN/ARGS.PGZ
        aim65.send("RUN ARGS runcmd\r")
        aim65.expect("argc=2 null_term=1", max_steps=30_000_000)
        aim65.expect("argv[0]=<ARGS>", max_steps=10_000_000)
        aim65.expect("argv[1]=<runcmd>", max_steps=10_000_000)
        aim65.expect("SD>", max_steps=10_000_000)

        # Explicit path to directory must NOT fall back to /BIN
        aim65.send("RUN /ARGS\r")
        aim65.expect("NOT FOUND", max_steps=20_000_000)
        aim65.expect("SD>", max_steps=10_000_000)
