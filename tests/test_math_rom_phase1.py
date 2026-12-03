"""Phase 1 verification for shared Flash Math ROM (Math_ROM.raw at $25:0000)."""
from __future__ import annotations

import os
import struct
import subprocess
from pathlib import Path

import pytest

import importlib
import sys

_REPO_ROOT = Path(__file__).resolve().parents[1]
_harness_files = [
    hp for hp in _REPO_ROOT.rglob("harness.py")
    if (hp.parent / "__init__.py").exists() and (hp.parents[1] / "__init__.py").exists()
]
if not _harness_files:
    _harness_files = list(_REPO_ROOT.rglob("harness.py"))
_hp = _harness_files[0]
sys.path.insert(0, str(_hp.parents[1]))
AIM65TestHarness = importlib.import_module(
    f"{_hp.parents[1].name}.{_hp.parent.name}.harness"
).AIM65TestHarness

REPO_ROOT = Path(__file__).resolve().parents[1]
ROM_DIR = REPO_ROOT / "build" / "rom"
MATH_ROM = ROM_DIR / "Math_ROM.raw"
MATH_INC = REPO_ROOT / "build" / "calypsi" / "math_syms.inc"
MATH_H = REPO_ROOT / "build" / "calypsi" / "math_syms.h"


def _ensure_math_rom() -> None:
    subprocess.run(["make", "math-rom"], cwd=REPO_ROOT, check=True)


def _f32_bits(val: float) -> int:
    return struct.unpack("<I", struct.pack("<f", val))[0]


def test_math_rom_build_and_symbols() -> None:
    _ensure_math_rom()
    assert MATH_ROM.is_file()
    data = MATH_ROM.read_bytes()
    assert len(data) == 0x4000  # 16 KB Flash image

    # All 22 jump-table slots ($25:0000..$25:0054) must start with JMP ($4C)
    for slot in range(22):
        off = slot * 4
        assert data[off] == 0x4C, f"Slot {slot} missing JMP opcode"
        target = data[off + 1] | (data[off + 2] << 8)
        assert target == 0x0100 + slot * 14

    # Unused slots (22..63) must safely return with RTL ($6B)
    for slot in range(22, 64):
        assert data[slot * 4] == 0x6B

    inc_text = MATH_INC.read_text()
    hdr_text = MATH_H.read_text()
    for sym, vec in [
        ("MATH_I32_MUL", "0x250004"),
        ("MATH_F32_ADD", "0x25001C"),
        ("MATH_F32_SQRT", "0x250030"),
        ("MATH_F32_SIN", "0x250038"),
        ("MATH_F32_COS", "0x25003C"),
        ("MATH_F32_EXP", "0x250044"),
        ("MATH_F32_LOG", "0x250048"),
    ]:
        assert sym in inc_text and vec in inc_text
        assert f"#define {sym}" in hdr_text


@pytest.mark.skipif(
    not (ROM_DIR / "aim65_neo.raw").is_file(),
    reason="Full NEO ROM set not built yet",
)
def test_math_rom_65816_jsl_execution() -> None:
    _ensure_math_rom()
    with AIM65TestHarness.from_rom_dir(str(ROM_DIR)) as h:
        h.boot()

        # Verify Math_ROM.raw is mapped at $25:0000 in the emulator MemoryBus
        assert h.read_mem(0x250000, 1) == b"\x4c"

        # Assemble a small 65C816 test routine at $00:2000 that sets a non-default
        # caller DPR ($0400), calls FADD, FSQRT, FSIN, FCOS via JSL $25xxxx,
        # saves each 32-bit result to $00:3000..$00:300F, saves post-JSL DPR to
        # $00:3010, and executes STP ($DB).
        a_2_5 = _f32_bits(2.5)
        b_1_5 = _f32_bits(1.5)
        a_9_0 = _f32_bits(9.0)

        code = bytearray()
        # CLC ; XCE ; REP #$38 ; LDA #$0400 ; TCD
        code += b"\x18\xFB\xC2\x38\xA9\x00\x04\x5B"

        # 1) FADD(2.5, 1.5) -> $00:3000
        code += b"\xA9" + struct.pack("<H", a_2_5 & 0xFFFF) + b"\x8F\x20\x10\x00"
        code += b"\xA9" + struct.pack("<H", a_2_5 >> 16)     + b"\x8F\x22\x10\x00"
        code += b"\xA9" + struct.pack("<H", b_1_5 & 0xFFFF) + b"\x8F\x24\x10\x00"
        code += b"\xA9" + struct.pack("<H", b_1_5 >> 16)     + b"\x8F\x26\x10\x00"
        code += b"\x22\x1C\x00\x25"  # JSL 0x25001C (MATH_F32_ADD)
        code += b"\xAF\x20\x10\x00\x8F\x00\x30\x00"
        code += b"\xAF\x22\x10\x00\x8F\x02\x30\x00"

        # 2) FSQRT(9.0) -> $00:3004
        code += b"\xA9" + struct.pack("<H", a_9_0 & 0xFFFF) + b"\x8F\x20\x10\x00"
        code += b"\xA9" + struct.pack("<H", a_9_0 >> 16)     + b"\x8F\x22\x10\x00"
        code += b"\x22\x30\x00\x25"  # JSL 0x250030 (MATH_F32_SQRT)
        code += b"\xAF\x20\x10\x00\x8F\x04\x30\x00"
        code += b"\xAF\x22\x10\x00\x8F\x06\x30\x00"

        # 3) FSIN(0.0) -> $00:3008
        code += b"\xA9\x00\x00\x8F\x20\x10\x00\x8F\x22\x10\x00"
        code += b"\x22\x38\x00\x25"  # JSL 0x250038 (MATH_F32_SIN)
        code += b"\xAF\x20\x10\x00\x8F\x08\x30\x00"
        code += b"\xAF\x22\x10\x00\x8F\x0A\x30\x00"

        # 4) FCOS(0.0) -> $00:300C
        code += b"\xA9\x00\x00\x8F\x20\x10\x00\x8F\x22\x10\x00"
        code += b"\x22\x3C\x00\x25"  # JSL 0x25003C (MATH_F32_COS)
        code += b"\xAF\x20\x10\x00\x8F\x0C\x30\x00"
        code += b"\xAF\x22\x10\x00\x8F\x0E\x30\x00"

        # Save caller DPR ($0400) to $00:3010 and halt (STP)
        code += b"\x7B\x8F\x10\x30\x00\xDB"

        h.write_mem(0x002000, code)
        h.cpu.pc = 0x002000

        h.step(50_000)
        assert h.cpu.halted

        res_add, res_sqrt, res_sin, res_cos, saved_dpr = struct.unpack(
            "<IIIIH", h.read_mem(0x003000, 18)
        )
        assert res_add == _f32_bits(4.0)
        assert res_sqrt == _f32_bits(3.0)
        assert res_sin == _f32_bits(0.0)
        assert res_cos == _f32_bits(1.0)
        assert saved_dpr == 0x0400
