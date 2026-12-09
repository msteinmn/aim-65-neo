"""Tier 2 & Tier 3 verification: Compiled C++ Teensy 4.1 FPU firmware co-simulation.

- Tier 2: Differential parity between compiled C++ FpuCore (libteensy_fpu) and
  Python TeensyFPUDevice across all 22 opcodes, edge cases, and random vectors.
- Tier 3: Full 65C816 Math_ROM.raw execution routed through the compiled C++
  Teensy firmware mapped at $00:A840-$00:A87F in AIM65TestHarness.
"""
from __future__ import annotations

import ctypes
import importlib
import math
import platform
import random
import shutil
import struct
import subprocess
import sys
from pathlib import Path
from typing import Dict, Tuple

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[1]
_FW_DIR = _REPO_ROOT / "firmware" / "teensy_fpu"
_SHLIB = _FW_DIR / "build" / (
    "libteensy_fpu.dylib" if platform.system() == "Darwin" else "libteensy_fpu.so"
)

_harness_files = [
    hp for hp in _REPO_ROOT.rglob("harness.py")
    if (hp.parent / "__init__.py").exists() and (hp.parents[1] / "__init__.py").exists()
]
_hp = _harness_files[0]
sys.path.insert(0, str(_hp.parents[1]))
AIM65TestHarness = importlib.import_module(
    f"{_hp.parents[1].name}.{_hp.parent.name}.harness"
).AIM65TestHarness
TeensyFPUDevice = importlib.import_module(
    f"{_hp.parents[1].name}.hal.neo.teensy_fpu"
).TeensyFPUDevice

ROM_DIR = _REPO_ROOT / "build" / "rom"


def _f32_bits(val: float) -> int:
    return struct.unpack("<I", struct.pack("<f", val))[0]


def _bits_f32(bits: int) -> float:
    return struct.unpack("<f", struct.pack("<I", bits & 0xFFFFFFFF))[0]


def _ulp_diff(u1: int, u2: int) -> int:
    def _ordered(u: int) -> int:
        return (0x80000000 - (u & 0x7FFFFFFF)) if (u & 0x80000000) else (0x80000000 + u)
    return abs(_ordered(u1 & 0xFFFFFFFF) - _ordered(u2 & 0xFFFFFFFF))


class CppTeensyFPU:
    """ctypes bridge to firmware/teensy_fpu/src/fpu_core.cpp."""

    def __init__(self, lib_path: Path) -> None:
        self._lib = ctypes.CDLL(str(lib_path))
        self._lib.teensy_fpu_create.restype = ctypes.c_void_p
        self._lib.teensy_fpu_destroy.argtypes = [ctypes.c_void_p]
        self._lib.teensy_fpu_reset.argtypes = [ctypes.c_void_p]
        self._lib.teensy_fpu_read.argtypes = [ctypes.c_void_p, ctypes.c_uint8]
        self._lib.teensy_fpu_read.restype = ctypes.c_uint8
        self._lib.teensy_fpu_write.argtypes = [ctypes.c_void_p, ctypes.c_uint8, ctypes.c_uint8]
        self._handle = self._lib.teensy_fpu_create()

    def close(self) -> None:
        if self._handle:
            self._lib.teensy_fpu_destroy(self._handle)
            self._handle = None

    def reset(self) -> None:
        self._lib.teensy_fpu_reset(self._handle)

    def read(self, offset: int) -> int:
        return int(self._lib.teensy_fpu_read(self._handle, offset & 0x3F))

    def write(self, offset: int, value: int) -> None:
        self._lib.teensy_fpu_write(self._handle, offset & 0x3F, value & 0xFF)


@pytest.fixture(scope="module")
def cpp_fpu_lib() -> Path:
    if shutil.which("c++") is None:
        pytest.skip("Requires host C++ compiler")
    subprocess.run(["make", "-C", str(_FW_DIR), "all"], check=True)
    assert _SHLIB.is_file()
    return _SHLIB


def _write_u32(dev, off: int, val: int) -> None:
    for i in range(4):
        dev.write(off + i, (val >> (8 * i)) & 0xFF)


def _read_u32(dev, off: int) -> int:
    v = 0
    for i in range(4):
        v |= (dev.read(off + i) & 0xFF) << (8 * i)
    return v


def _run_op(dev, cmd: int, a: int, b: int = 0) -> Tuple[int, int, int]:
    _write_u32(dev, 0x00, a & 0xFFFFFFFF)
    _write_u32(dev, 0x04, b & 0xFFFFFFFF)
    dev.write(0x0C, cmd)
    return _read_u32(dev, 0x00), _read_u32(dev, 0x08), dev.read(0x0D)


def test_tier2_cpp_firmware_vs_python_simulator_parity(cpp_fpu_lib: Path) -> None:
    cpp = CppTeensyFPU(cpp_fpu_lib)
    py = TeensyFPUDevice(base=0xA840, busy_cycles=0)
    try:
        # Identification, status, reserved offsets, invalid opcode & reset
        for off in (0x0D, 0x0E, 0x0F, 0x10, 0x11, 0x3F):
            assert cpp.read(off) == py.read(off), f"Mismatch at offset ${off:02X}"
        assert cpp.read(0x0E) == 0x54
        assert cpp.read(0x0F) == 0x10

        cpp.write(0x0C, 42)
        py.write(0x0C, 42)
        assert cpp.read(0x0D) == py.read(0x0D) == 0x03  # FTZ_ACTIVE | ERR
        cpp.write(0x10, 0x03)
        py.write(0x10, 0x03)
        assert cpp.read(0x0D) == py.read(0x0D) == 0x02

        rng = random.Random(20261209)

        # 1. Integer ops (0..4): exact bit-for-bit equality
        int_pairs = [
            (0, 0), (1, 1), (-1, 1), (-7, 2), (7, -2), (-7, -2),
            (123456, -789), (-100000, 333), (0x7FFFFFFF, 1),
            (-0x80000000, -1), (-0x80000000, 1), (42, 0),
        ] + [(rng.randint(-10**7, 10**7), rng.randint(-10**5, 10**5)) for _ in range(100)]

        for cmd in (0, 1, 2, 4):
            for a, b in int_pairs:
                assert _run_op(cpp, cmd, a, b) == _run_op(py, cmd, a, b), (cmd, a, b)

        for a, b in [(3, 0), (3, 12), (-2, 5), (-2, 6), (5, -1), (0, 0), (0, 5)]:
            assert _run_op(cpp, 3, a, b) == _run_op(py, 3, a, b)

        # 2. Conversions & Core FP (5..11): exact bit-for-bit equality
        for a in (0, 1, -1, 12345, -12345, 0x7FFFFFFF, -0x80000000):
            assert _run_op(cpp, 5, a) == _run_op(py, 5, a)

        f32_edges = [
            0x00000000, 0x80000000,  # +0.0, -0.0
            0x00000001, 0x80000001,  # +subnormal, -subnormal (FTZ)
            0x3F800000, 0xBF800000,  # +1.0, -1.0
            0x7F800000, 0xFF800000,  # +Inf, -Inf
            0x7FC00000,              # qNaN
            _f32_bits(3.1415927), _f32_bits(-2.7182818), _f32_bits(1e20), _f32_bits(1e-20),
        ]
        for a in f32_edges:
            if not (a in (0x7F800000, 0xFF800000, 0x7FC00000) or abs(_bits_f32(a)) >= 2e9):
                assert _run_op(cpp, 6, a) == _run_op(py, 6, a)

        for cmd in (7, 8, 9, 10, 11):
            for a in f32_edges:
                for b in f32_edges:
                    ca, cr, cs = _run_op(cpp, cmd, a, b)
                    pa, pr, ps = _run_op(py, cmd, a, b)
                    assert (ca, cr, cs) == (pa, pr, ps), (cmd, hex(a), hex(b), hex(ca), hex(pa))

        # 3. SQRT, POW_I & Transcendentals (12..21): exact edges, <=1 ULP on normal floats
        for cmd in (12, 14, 15, 16, 17, 18, 19, 20):
            for a in f32_edges:
                ca, _, cs = _run_op(cpp, cmd, a)
                pa, _, ps = _run_op(py, cmd, a)
                assert cs == ps
                if math.isnan(_bits_f32(pa)):
                    assert ca == 0x7FC00000
                elif math.isinf(_bits_f32(pa)) or pa in (0x00000000, 0x80000000):
                    assert ca == pa, (cmd, hex(a), hex(ca), hex(pa))
                else:
                    assert _ulp_diff(ca, pa) <= 1, (cmd, hex(a), hex(ca), hex(pa))

        for _ in range(100):
            x = rng.uniform(-10.0, 10.0)
            pos = rng.uniform(1e-4, 100.0)
            for cmd, arg in [
                (12, pos), (14, x), (15, x), (16, x),
                (17, x), (18, pos), (19, pos), (20, x),
            ]:
                ca, _, _ = _run_op(cpp, cmd, _f32_bits(arg))
                pa, _, _ = _run_op(py, cmd, _f32_bits(arg))
                assert _ulp_diff(ca, pa) <= 1, (cmd, arg, hex(ca), hex(pa))

            y = rng.uniform(-10.0, 10.0)
            ca, _, _ = _run_op(cpp, 21, _f32_bits(y), _f32_bits(x))
            pa, _, _ = _run_op(py, 21, _f32_bits(y), _f32_bits(x))
            assert _ulp_diff(ca, pa) <= 1

            exp = rng.randint(-5, 6)
            ca, _, _ = _run_op(cpp, 13, _f32_bits(pos), exp)
            pa, _, _ = _run_op(py, 13, _f32_bits(pos), exp)
            assert _ulp_diff(ca, pa) <= 1
    finally:
        cpp.close()


@pytest.mark.skipif(
    not (ROM_DIR / "Math_ROM.raw").is_file(),
    reason="Requires built build/rom/Math_ROM.raw",
)
def test_tier3_65816_math_rom_cosim_with_cpp_firmware(cpp_fpu_lib: Path) -> None:
    """Mount compiled C++ Teensy firmware at $00:A840-$00:A87F and drive it via 65C816 Math_ROM.raw."""
    cpp = CppTeensyFPU(cpp_fpu_lib)
    try:
        with AIM65TestHarness.from_rom_dir(str(ROM_DIR), enable_teensy_fpu=True) as h:
            h.boot()
            # Redirect the simulator's $00:A840-$00:A87F HAL device straight into C++ FpuCore
            h.teensy_fpu.read = lambda addr: cpp.read(addr & 0x3F)
            h.teensy_fpu.write = lambda addr, val: cpp.write(addr & 0x3F, val)

            def call_vec(vec: int, a_u32: int = 0, b_u32: int = 0, acc: int = 0) -> Tuple[int, int, int]:
                h.write_mem(0x001020, struct.pack("<II", a_u32 & 0xFFFFFFFF, b_u32 & 0xFFFFFFFF))
                # REP #$30 ; LDA #acc ; JSL vec ; STP
                code = bytes([
                    0xC2, 0x30,
                    0xA9, acc & 0xFF, (acc >> 8) & 0xFF,
                    0x22, vec & 0xFF, (vec >> 8) & 0xFF, (vec >> 16) & 0xFF,
                    0xDB,
                ])
                h.write_mem(0x020000, code)
                h.cpu.e = False
                h.cpu.p = 0x04
                h.cpu.sp = 0x01FF
                h.cpu.pc = 0x020000
                h.cpu.halted = False
                h.step(50_000)
                assert h.cpu.halted
                res_a, _, res_r = struct.unpack("<III", h.read_mem(0x001020, 12))
                return h.cpu.a, res_a, res_r

            # Enable HW FPU via MATH_FPU_SET_MODE ($250058) — probes C++ FPU_MAGIC ($54)
            acc, _, _ = call_vec(0x250058, acc=1)
            assert acc == 1
            assert h.read_mem(0x00105F, 1)[0] == 1

            # Verify core FP, DIVMOD, and transcendentals executed by 65C816 -> C++ firmware
            _, res_a, res_r = call_vec(0x250008, (-100000) & 0xFFFFFFFF, 333)
            assert struct.unpack("<i", struct.pack("<I", res_a))[0] == -300
            assert struct.unpack("<i", struct.pack("<I", res_r))[0] == -100

            _, res_a, _ = call_vec(0x250030, _f32_bits(2.0))
            assert _bits_f32(res_a) == pytest.approx(math.sqrt(2.0), rel=1e-6)

            _, res_a, _ = call_vec(0x250038, _f32_bits(1.0))
            assert _bits_f32(res_a) == pytest.approx(math.sin(1.0), rel=1e-6)

            _, res_a, _ = call_vec(0x250054, _f32_bits(2.0), _f32_bits(3.0))
            assert _bits_f32(res_a) == pytest.approx(math.atan2(2.0, 3.0), rel=1e-6)
    finally:
        cpp.close()
