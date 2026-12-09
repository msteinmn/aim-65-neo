"""End-to-end tests for SD-DOS /BIN/FPU.PGZ and MicroPython neo.fpu_* runtime switching."""
from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from conftest import AIM65TestHarness, DEFAULT_ROM_DIR

REPO_ROOT = Path(__file__).resolve().parent.parent
OS_SD_IMG = REPO_ROOT / "build" / "os_sd.img"


@pytest.fixture
def os_sd_copy(tmp_path: Path) -> Path:
    if not OS_SD_IMG.exists():
        pytest.skip("build/os_sd.img not built (run `make os-sd`)")
    dst = tmp_path / "os_sd.img"
    shutil.copy2(str(OS_SD_IMG), str(dst))
    return dst


def test_sddos_fpu_pgz_present_and_absent(os_sd_copy: Path) -> None:
    """Verify /BIN/FPU.PGZ STATUS/ON/OFF/HELP with Teensy FPU present and absent."""
    # Case A: Teensy 4.1 FPU present at $00:A840-$00:A87F
    with AIM65TestHarness.from_rom_dir(
        str(DEFAULT_ROM_DIR), sd_image=str(os_sd_copy), enable_teensy_fpu=True
    ) as h:
        h.boot()
        h.send(">")
        h.expect("SD>")

        h.send("FPU --HELP\r")
        out = h.expect("SD>", max_steps=20_000_000)
        assert "USAGE: FPU" in out
        assert "EXIT=" not in out

        # Boot default is SW ($00:105F=00), and FPU STATUS must not mutate mode
        h.send("FPU STATUS\r")
        out = h.expect("SD>", max_steps=20_000_000)
        assert "TEENSY FPU: PRESENT (V1.0)" in out
        assert "SW (65C816) ($00:105F=00)" in out
        assert h.read_mem(0x00105F, 1)[0] == 0

        h.send("FPU ON\r")
        out = h.expect("SD>", max_steps=20_000_000)
        assert "MATH MODE: HW (TEENSY 4.1)" in out
        assert "EXIT=" not in out
        assert h.read_mem(0x00105F, 1)[0] == 1

        h.send("FPU STATUS\r")
        out = h.expect("SD>", max_steps=20_000_000)
        assert "TEENSY FPU: PRESENT (V1.0)" in out
        assert "HW (TEENSY 4.1) ($00:105F=01)" in out

        h.send("FPU OFF\r")
        out = h.expect("SD>", max_steps=20_000_000)
        assert "MATH MODE: SW (65C816)" in out
        assert "EXIT=" not in out
        assert h.read_mem(0x00105F, 1)[0] == 0

        h.send("FPU STATUS\r")
        out = h.expect("SD>", max_steps=20_000_000)
        assert "SW (65C816) ($00:105F=00)" in out
        assert h.read_mem(0x00105F, 1)[0] == 0

    # Case B: Teensy 4.1 FPU absent (open-bus $FF -> graceful fallback to SW)
    with AIM65TestHarness.from_rom_dir(
        str(DEFAULT_ROM_DIR), sd_image=str(os_sd_copy), enable_teensy_fpu=False
    ) as h:
        h.boot()
        h.send(">")
        h.expect("SD>")

        h.send("FPU STATUS\r")
        out = h.expect("SD>", max_steps=20_000_000)
        assert "TEENSY FPU: NOT DETECTED" in out
        assert "SW (65C816) ($00:105F=00)" in out

        h.send("FPU ON\r")
        out = h.expect("SD>", max_steps=20_000_000)
        assert "NO TEENSY FPU DETECTED" in out
        assert h.read_mem(0x00105F, 1)[0] == 0


def test_micropython_neo_fpu_runtime_switch(os_sd_copy: Path) -> None:
    """Verify neo.fpu_available() and neo.fpu_mode() switch Math_ROM.raw live inside PYTHON.PGZ."""
    with AIM65TestHarness.from_rom_dir(
        str(DEFAULT_ROM_DIR), sd_image=str(os_sd_copy), enable_teensy_fpu=True
    ) as h:
        h.boot()
        h.send(">")
        h.expect("SD>")

        h.send("PYTHON\r")
        h.expect(">>> ", max_steps=60_000_000)

        h.send("import math, neo\r")
        h.expect(">>> ", max_steps=20_000_000)

        # Boot default is SW (0), and neo.fpu_available() must not alter mode
        h.send("print('AVAIL', neo.fpu_available(), neo.fpu_mode())\r")
        out = h.expect(">>> ", max_steps=20_000_000)
        assert "AVAIL True 0" in out

        # Run in SW mode (0), then switch to Teensy HW mode (1) and compare results
        h.send("s0 = math.sin(1.0) + math.sqrt(2.0)\r")
        h.expect(">>> ", max_steps=30_000_000)
        ops_before = sum(h.teensy_fpu.op_counts.values())

        h.send("m1 = neo.fpu_mode(1); s1 = math.sin(1.0) + math.sqrt(2.0); m0 = neo.fpu_mode(0)\r")
        h.expect(">>> ", max_steps=30_000_000)
        ops_after = sum(h.teensy_fpu.op_counts.values())
        assert ops_after > ops_before, "Expected Teensy FPU ops when neo.fpu_mode(1) active"
        assert h.teensy_fpu.op_counts.get(14, 0) >= 1  # MATH_F32_SIN
        assert h.teensy_fpu.op_counts.get(12, 0) >= 1  # MATH_F32_SQRT

        h.send("print('RES', m1, m0, abs(s1 - s0) < 1e-5)\r")
        out = h.expect(">>> ", max_steps=20_000_000)
        assert "RES 1 0 True" in out

        h.send("neo.exit(0)\r")
        h.expect("SD>", max_steps=20_000_000)
