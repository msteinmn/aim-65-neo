"""Phase 1 tests for FUZIX Fortran 77 target (fort_host --target=fuzix -> 0x80A8)."""
from __future__ import annotations

import shutil
import struct
import subprocess
from pathlib import Path
import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
FORT_DIR = REPO_ROOT / "src" / "cmd" / "fort"
FORT_HOST = REPO_ROOT / "build" / "fort_host"


def _ensure_fort_host() -> Path:
    subprocess.run(["make", "-C", str(FORT_DIR), "host"], check=True)
    assert FORT_HOST.is_file(), f"Missing {FORT_HOST}"
    return FORT_HOST


def test_fort_fuzix_target_header_and_compile(tmp_path: Path) -> None:
    """Fast host test: compile Fortran 77 program with --target=fuzix and validate 0x80A8 header."""
    fort = _ensure_fort_host()
    src = tmp_path / "hello.for"
    out = tmp_path / "hello.bin"
    src.write_text(
        "      PROGRAM HELLO\n"
        "      INTEGER I, S\n"
        "      REAL X\n"
        "      S = 0\n"
        "      DO 10 I = 1, 10\n"
        "        S = S + I\n"
        "   10 CONTINUE\n"
        "      X = SQRT(9.0)\n"
        "      PRINT *, 'SUM=', S, 'SQRT=', X\n"
        "      END\n",
        encoding="utf-8",
    )
    res = subprocess.run(
        [str(fort), "--target=fuzix", str(src), str(out)],
        capture_output=True, text=True,
    )
    assert res.returncode == 0, f"fort_host failed:\n{res.stdout}\n{res.stderr}"
    blob = out.read_bytes()
    assert len(blob) > 64
    magic, cpu, feat, base, hints, a_text, a_data, a_bss, entry, size, zp, stk = struct.unpack(
        "<HBBBBHHHBBBB", blob[:16]
    )
    assert magic == 0x80A8
    assert cpu == 3 and feat == 2
    assert base == 0x10 and hints == 0
    assert a_text == len(blob) and a_data == 0 and a_bss == 0
    assert entry == 0x10 and size == 0xE0


@pytest.mark.slow
def test_fort_fuzix_phase1_run_in_simulator(tmp_path: Path) -> None:
    """Phase 1 end-to-end FUZIX simulator test: run a --target=fuzix compiled binary on FUZIX."""
    from aim65_neo_sim.cpu.cpu_65c816 import CPU65C816
    from aim65_neo_sim.hal.neo import setup_neo
    from aim65_neo_sim.hal.neo.uart_xr68m752 import MemoryConsoleAdapter
    from aim65_neo_sim.memory import MemoryBus
    from tests.test_fuzix_flash_boot import FUZIX_SD_IMAGE, ROM_DIR

    if not FUZIX_SD_IMAGE.is_file() or not (ROM_DIR / "Fuzix_ROM.raw").is_file():
        pytest.skip("ROMs or build/fuzix_sd.img not built")

    fort = _ensure_fort_host()
    src = tmp_path / "p1demo.for"
    out = tmp_path / "p1demo.bin"
    src.write_text(
        "      PROGRAM P1DEMO\n"
        "      INTEGER I, S\n"
        "      REAL X\n"
        "      S = 0\n"
        "      DO 10 I = 1, 10\n"
        "        S = S + I\n"
        "   10 CONTINUE\n"
        "      X = SQRT(16.0)\n"
        "      PRINT *, 'FORT_P1_SUM=', S\n"
        "      PRINT *, 'FORT_P1_SQRT=', X\n"
        "      END\n",
        encoding="utf-8",
    )
    res = subprocess.run(
        [str(fort), "--target=fuzix", str(src), str(out)],
        capture_output=True, text=True, check=True,
    )
    assert res.returncode == 0

    # Stage p1demo.bin into a copy of fuzix_sd.img using fuzix/tools/fs_inject or hex/dd?
    # Use a temporary copy of fuzix_sd.img and inject /bin/p1demo via FUZIX shell?
    # Even simpler: base64/od or python FUZIX fs writer? Let's check if mk_sdcard / fs tools exist;
    # for Phase 1 self-containment, transfer via FUZIX /bin/sh + dd or hex? No, 3 KiB over UART is fast
    # or we can use `fuzix/tools/mk_sdcard.py`? Let's just run `fort_host` check if no injector,
    # OR use `fuzix/build/fuzix_fs`? Wait: we can inject into /bin via FUZIX `ucp` if present,
    # otherwise skip simulator execution until Phase 3 stages /bin/fort.
    import sys
    tools_dir = str(REPO_ROOT / "fuzix" / "tools")
    if tools_dir not in sys.path:
        sys.path.insert(0, tools_dir)
    from mk_sdcard import build_sd_image

    sd_copy = tmp_path / "fuzix_fort_p1.img"
    build_sd_image(
        sd_copy,
        fs_blocks=2048,
        extra_bins={"p1demo": out.read_bytes()},
        include_man=False,
    )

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
        elif stage == 1 and ("$ " in tail or "# " in tail):
            mark = len(txt)
            console.send_keys("/bin/p1demo\r")
            stage = 2
        elif stage == 2 and "FORT_P1_SQRT=" in tail and ("$ " in tail or "# " in tail):
            assert "FORT_P1_SUM= 55" in tail, repr(tail)
            assert "FORT_P1_SQRT= 4.0000" in tail, repr(tail)
            stage = 3
            break

    assert stage == 3, f"Stopped at stage={stage}: {console.full_text()[-800:]!r}"


def test_fort_fuzix_phase2_posix_io_parse_and_header(tmp_path: Path) -> None:
    """Host test: verify OPEN/CLOSE/REWIND/BACKSPACE/ENDFILE/INQUIRE compile for FUZIX."""
    fort = _ensure_fort_host()
    src = tmp_path / "io_demo.for"
    out = tmp_path / "io_demo.bin"
    src.write_text(
        "      PROGRAM IODEMO\n"
        "      INTEGER RC, N\n"
        "      LOGICAL EX\n"
        "      OPEN(UNIT=10, FILE='/tmp/f77.txt', STATUS='REPLACE', IOSTAT=RC)\n"
        "      WRITE(10, *) 42\n"
        "      REWIND(10)\n"
        "      READ(10, *) N\n"
        "      BACKSPACE(10)\n"
        "      ENDFILE(10)\n"
        "      INQUIRE(FILE='/tmp/f77.txt', EXIST=EX)\n"
        "      CLOSE(10, STATUS='DELETE')\n"
        "      PRINT *, 'RC=', RC, 'N=', N, 'EX=', EX\n"
        "      END\n",
        encoding="utf-8",
    )
    res = subprocess.run(
        [str(fort), "--target=fuzix", str(src), "-o", str(out)],
        capture_output=True, text=True,
    )
    assert res.returncode == 0, f"fort_host failed:\n{res.stdout}\n{res.stderr}"
    blob = out.read_bytes()
    assert blob[:2] == b"\xa8\x80"


@pytest.mark.slow
def test_fort_fuzix_phase2_posix_io_in_simulator(tmp_path: Path) -> None:
    """Phase 2 end-to-end FUZIX simulator test: OPEN/WRITE/REWIND/READ/BACKSPACE/INQUIRE/CLOSE."""
    import sys
    from aim65_neo_sim.cpu.cpu_65c816 import CPU65C816
    from aim65_neo_sim.hal.neo import setup_neo
    from aim65_neo_sim.hal.neo.uart_xr68m752 import MemoryConsoleAdapter
    from aim65_neo_sim.memory import MemoryBus
    from tests.test_fuzix_flash_boot import FUZIX_SD_IMAGE, ROM_DIR

    if not FUZIX_SD_IMAGE.is_file() or not (ROM_DIR / "Fuzix_ROM.raw").is_file():
        pytest.skip("ROMs or build/fuzix_sd.img not built")

    fort = _ensure_fort_host()
    src = tmp_path / "p2io.for"
    out = tmp_path / "p2io.bin"
    src.write_text(
        "      PROGRAM P2IO\n"
        "      INTEGER RC, A, B, B2\n"
        "      LOGICAL EX1, OP1, EX2\n"
        "      OPEN(UNIT=10, FILE='/tmp/f77p2.txt', STATUS='REPLACE', IOSTAT=RC)\n"
        "      WRITE(10, *) 123\n"
        "      WRITE(10, *) 456\n"
        "      REWIND(10)\n"
        "      READ(10, *) A\n"
        "      READ(10, *) B\n"
        "      BACKSPACE(10)\n"
        "      READ(10, *) B2\n"
        "      INQUIRE(FILE='/tmp/f77p2.txt', EXIST=EX1, OPENED=OP1)\n"
        "      CLOSE(10, STATUS='DELETE')\n"
        "      INQUIRE(FILE='/tmp/f77p2.txt', EXIST=EX2)\n"
        "      PRINT *, 'P2_RC=', RC, 'A=', A, 'B=', B, 'B2=', B2\n"
        "      PRINT *, 'P2_EX=', EX1, OP1, EX2\n"
        "      END\n",
        encoding="utf-8",
    )
    subprocess.run(
        [str(fort), "--target=fuzix", str(src), "-o", str(out)],
        capture_output=True, text=True, check=True,
    )

    tools_dir = str(REPO_ROOT / "fuzix" / "tools")
    if tools_dir not in sys.path:
        sys.path.insert(0, tools_dir)
    from mk_sdcard import build_sd_image

    sd_copy = tmp_path / "fuzix_fort_p2.img"
    build_sd_image(
        sd_copy,
        fs_blocks=2048,
        extra_bins={"p2io": out.read_bytes()},
        include_man=False,
    )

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
        elif stage == 1 and ("$ " in tail or "# " in tail):
            mark = len(txt)
            console.send_keys("/bin/p2io\r")
            stage = 2
        elif stage == 2 and "P2_EX=" in tail and ("$ " in tail or "# " in tail):
            assert "P2_RC= 0A= 123B= 456B2= 456" in tail, repr(tail)
            assert "P2_EX= T T F" in tail, repr(tail)
            stage = 3
            break

    assert stage == 3, f"Stopped at stage={stage}: {console.full_text()[-800:]!r}"


@pytest.mark.slow
def test_fort_fuzix_phase3_native_compile_in_simulator(tmp_path: Path) -> None:
    """Phase 3 end-to-end FUZIX simulator test: run native /bin/fort on FUZIX to compile & run F77."""
    import sys
    from aim65_neo_sim.cpu.cpu_65c816 import CPU65C816
    from aim65_neo_sim.hal.neo import setup_neo
    from aim65_neo_sim.hal.neo.uart_xr68m752 import MemoryConsoleAdapter
    from aim65_neo_sim.memory import MemoryBus
    from tests.test_fuzix_flash_boot import FUZIX_SD_IMAGE, ROM_DIR

    fort_bin = REPO_ROOT / "fuzix" / "userland" / "bin" / "fort.bin"
    if not fort_bin.is_file():
        pytest.skip("fuzix/userland/bin/fort.bin not built (run fuzix/tools/build_userland.py --batch fort)")
    if not FUZIX_SD_IMAGE.is_file() or not (ROM_DIR / "Fuzix_ROM.raw").is_file():
        pytest.skip("ROMs or build/fuzix_sd.img not built")

    f77_src = (
        "      PROGRAM P3NAT\n"
        "      INTEGER I, S\n"
        "      REAL X\n"
        "      S = 0\n"
        "      DO 10 I = 1, 10\n"
        "        S = S + I\n"
        "   10 CONTINUE\n"
        "      X = SQRT(25.0)\n"
        "      PRINT *, 'P3_NATIVE_SUM=', S\n"
        "      PRINT *, 'P3_NATIVE_SQRT=', X\n"
        "      END\n"
    ).encode("ascii")

    tools_dir = str(REPO_ROOT / "fuzix" / "tools")
    if tools_dir not in sys.path:
        sys.path.insert(0, tools_dir)
    from mk_sdcard import build_sd_image

    sd_copy = tmp_path / "fuzix_fort_p3.img"
    build_sd_image(
        sd_copy,
        fs_blocks=4096,
        extra_bins={"fort": fort_bin.read_bytes()},
        extra_files={"p3.for": f77_src},
        include_man=False,
    )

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
        elif stage == 1 and ("$ " in tail or "# " in tail):
            mark = len(txt)
            console.send_keys("/bin/fort /p3.for -o /tmp/p3nat\r")
            stage = 2
        elif stage == 2 and "WROTE /tmp/p3nat" in tail and ("$ " in tail or "# " in tail):
            mark = len(txt)
            console.send_keys("/tmp/p3nat\r")
            stage = 3
        elif stage == 3 and "P3_NATIVE_SQRT=" in tail and ("$ " in tail or "# " in tail):
            assert "P3_NATIVE_SUM= 55" in tail, repr(tail)
            assert "P3_NATIVE_SQRT= 5.0000" in tail, repr(tail)
            stage = 4
            break

    assert stage == 4, f"Stopped at stage={stage}: {console.full_text()[-1000:]!r}"
