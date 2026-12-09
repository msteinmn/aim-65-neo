"""
Phase 3 differential parity, ABI preservation, busy-polling, and open-bus
fallback tests for Bank $25 Math_ROM.raw (SW vs. Teensy 4.1 NE Hardware FPU).
"""
from __future__ import annotations

import math
import random
import struct
from pathlib import Path

import pytest

from aim65_neo_sim.testing import AIM65TestHarness

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_ROM_DIR = REPO_ROOT / "build" / "rom"

MATH_REG_A = 0x001020
MATH_REG_B = 0x001024
MATH_REG_R = 0x001028
MATH_FPU_MODE = 0x00105F

VEC_I32_MUL = 0x250004
VEC_I32_DIVMOD = 0x250008
VEC_I32_POW = 0x25000C
VEC_I32_TO_F32 = 0x250014
VEC_F32_TO_I32 = 0x250018
VEC_F32_ADD = 0x25001C
VEC_F32_SUB = 0x250020
VEC_F32_MUL = 0x250024
VEC_F32_DIV = 0x250028
VEC_F32_CMP = 0x25002C
VEC_F32_SQRT = 0x250030
VEC_F32_POW_I = 0x250034
VEC_F32_SIN = 0x250038
VEC_F32_COS = 0x25003C
VEC_F32_TAN = 0x250040
VEC_F32_EXP = 0x250044
VEC_F32_LOG = 0x250048
VEC_F32_LOG10 = 0x25004C
VEC_F32_ATAN = 0x250050
VEC_F32_ATAN2 = 0x250054
VEC_FPU_SET_MODE = 0x250058
VEC_FPU_GET_MODE = 0x25005C


def f32_u32(val: float) -> int:
    return struct.unpack("<I", struct.pack("<f", val))[0]


def u32_f32(bits: int) -> float:
    return struct.unpack("<f", struct.pack("<I", bits & 0xFFFFFFFF))[0]


def ulp_dist(a_bits: int, b_bits: int) -> int:
    fa, fb = u32_f32(a_bits), u32_f32(b_bits)
    if math.isnan(fa) and math.isnan(fb):
        return 0
    if math.isnan(fa) or math.isnan(fb):
        return 0x7FFFFFFF
    if fa == 0.0 and fb == 0.0:
        return 0
    if math.isinf(fa) or math.isinf(fb):
        return 0 if (math.isinf(fa) and math.isinf(fb) and (fa > 0) == (fb > 0)) else 0x7FFFFFFF

    def to_ordered(u: int) -> int:
        return (0x80000000 - (u & 0x7FFFFFFF)) if (u & 0x80000000) else (u + 0x80000000)

    return abs(to_ordered(a_bits & 0xFFFFFFFF) - to_ordered(b_bits & 0xFFFFFFFF))


def call_vec(
    h: AIM65TestHarness,
    vec24: int,
    a_u32: int = 0,
    b_u32: int = 0,
    a_reg: int = 0,
    caller_p: int = 0x04,
) -> tuple:
    h.write_mem(MATH_REG_A, (a_u32 & 0xFFFFFFFF).to_bytes(4, "little"))
    h.write_mem(MATH_REG_B, (b_u32 & 0xFFFFFFFF).to_bytes(4, "little"))
    stub = bytes([0x22, vec24 & 0xFF, (vec24 >> 8) & 0xFF, (vec24 >> 16) & 0xFF, 0xDB])
    h.write_mem(0x020000, stub)

    cpu = h.cpu
    cpu.e = False
    cpu.p = caller_p
    cpu.a = a_reg & 0xFFFF
    cpu.sp = 0x01FF
    cpu.dp = 0x0300
    cpu.db = 0x02
    cpu.pc = 0x020000
    cpu.halted = False

    steps = h.step(100_000)
    assert cpu.halted, f"Vector ${vec24:06X} did not halt within 100k steps"
    assert cpu.dp == 0x0300, f"DPR clobbered: ${cpu.dp:04X}"
    assert cpu.db == 0x02, f"DBR clobbered: ${cpu.db:02X}"
    assert cpu.p == caller_p, f"P clobbered: ${cpu.p:02X} !=${caller_p:02X}"
    assert cpu.sp == 0x01FF, f"SP unbalanced: ${cpu.sp:04X}"

    res_a = int.from_bytes(h.read_mem(MATH_REG_A, 4), "little")
    res_r = int.from_bytes(h.read_mem(MATH_REG_R, 4), "little")
    return res_a, res_r, cpu.a, steps


def test_fpu_mode_fallback_when_hardware_absent():
    with AIM65TestHarness.from_rom_dir(str(DEFAULT_ROM_DIR), enable_teensy_fpu=False) as h:
        h.reset(clear_sram=True)
        _, _, ret_mode, _ = call_vec(h, VEC_FPU_SET_MODE, a_reg=1)
        assert (ret_mode & 0xFF) == 0
        assert h.read_mem(MATH_FPU_MODE, 1)[0] == 0
        _, _, cur_mode, _ = call_vec(h, VEC_FPU_GET_MODE)
        assert (cur_mode & 0xFF) == 0

        # SW fallback still computes sqrt(2.0) accurately
        res_a, _, _, _ = call_vec(h, VEC_F32_SQRT, f32_u32(2.0))
        assert ulp_dist(res_a, f32_u32(math.sqrt(2.0))) <= 1


def test_fpu_busy_cycles_polling_loop_and_abi():
    with AIM65TestHarness.from_rom_dir(
        str(DEFAULT_ROM_DIR), enable_teensy_fpu=True, teensy_busy_cycles=3
    ) as h:
        h.reset(clear_sram=True)
        _, _, mode, _ = call_vec(h, VEC_FPU_SET_MODE, a_reg=1)
        assert (mode & 0xFF) == 1

        # Exercise BMI _tfpu_wait loop with both 16-bit (P=$04) and 8-bit M/X (P=$34) callers
        for caller_p in (0x04, 0x34):
            res_a, _, _, steps = call_vec(h, VEC_F32_SQRT, f32_u32(9.0), caller_p=caller_p)
            assert u32_f32(res_a) == 3.0
            assert steps > 20
        assert h.teensy_fpu.op_counts[12] == 2


def test_differential_parity_integer_core_and_transcendentals():
    rng = random.Random(20261208)
    with AIM65TestHarness.from_rom_dir(
        str(DEFAULT_ROM_DIR), enable_teensy_fpu=True, teensy_busy_cycles=0
    ) as h:
        h.reset(clear_sram=True)

        def run_both(vec: int, a: int, b: int = 0) -> tuple:
            call_vec(h, VEC_FPU_SET_MODE, a_reg=0)
            sw_a, sw_r, sw_acc, _ = call_vec(h, vec, a, b)
            call_vec(h, VEC_FPU_SET_MODE, a_reg=1)
            hw_a, hw_r, hw_acc, _ = call_vec(h, vec, a, b)
            return (sw_a, sw_r, sw_acc), (hw_a, hw_r, hw_acc)

        # 1. Integer ops: exact bit-for-bit parity
        for a, b in [(7, 2), (-7, 2), (7, -2), (-7, -2), (123456, 321), (-99999, 77)]:
            sw, hw = run_both(VEC_I32_DIVMOD, a & 0xFFFFFFFF, b & 0xFFFFFFFF)
            assert sw[0] == hw[0] and sw[1] == hw[1]
            sw, hw = run_both(VEC_I32_MUL, a & 0xFFFFFFFF, b & 0xFFFFFFFF)
            assert sw[0] == hw[0]

        for base, exp in [(3, 5), (-2, 7), (7, 0), (5, -2)]:
            sw, hw = run_both(VEC_I32_POW, base & 0xFFFFFFFF, exp & 0xFFFFFFFF)
            assert sw[0] == hw[0]

        for iv in [0, 1, -1, 42, -1234567, 16777215]:
            sw, hw = run_both(VEC_I32_TO_F32, iv & 0xFFFFFFFF)
            assert sw[0] == hw[0]

        for fv in [0.0, -0.0, 3.9, -3.9, 12345.5, -98765.25]:
            sw, hw = run_both(VEC_F32_TO_I32, f32_u32(fv))
            assert sw[0] == hw[0]

        # 2. Core FP (+, -, *, /, CMP, SQRT, POW_I): <= 1 ULP
        pairs = [(0.0, 0.0), (-0.0, -0.0), (1.0, -1.0), (3.14159, 2.71828), (-1e4, 1e-2)]
        pairs += [(rng.uniform(-1e3, 1e3), rng.uniform(-1e3, 1e3)) for _ in range(25)]
        for x, y in pairs:
            xb, yb = f32_u32(x), f32_u32(y)
            for vec in (VEC_F32_ADD, VEC_F32_SUB, VEC_F32_MUL):
                sw, hw = run_both(vec, xb, yb)
                assert ulp_dist(sw[0], hw[0]) <= 1
            if y != 0.0:
                sw, hw = run_both(VEC_F32_DIV, xb, yb)
                assert ulp_dist(sw[0], hw[0]) <= 1
            sw, hw = run_both(VEC_F32_CMP, xb, yb)
            assert sw[2] == hw[2]

        for x in [0.0, 0.25, 1.0, 2.0, 100.0] + [rng.uniform(0.01, 1e4) for _ in range(20)]:
            sw, hw = run_both(VEC_F32_SQRT, f32_u32(x))
            assert ulp_dist(sw[0], hw[0]) <= 1

        for base, exp in [(2.0, 3), (2.0, -3), (-1.5, 3), (3.0, 0)]:
            sw, hw = run_both(VEC_F32_POW_I, f32_u32(base), exp & 0xFFFFFFFF)
            assert ulp_dist(sw[0], hw[0]) <= 1

        # 3. Transcendentals (SIN, COS, TAN, EXP, LOG, LOG10, ATAN, ATAN2): <= 2 ULP
        for x in [0.0, 0.5, -0.5, 1.0, -2.5] + [rng.uniform(-6.0, 6.0) for _ in range(15)]:
            for vec in (VEC_F32_SIN, VEC_F32_COS, VEC_F32_TAN):
                sw, hw = run_both(vec, f32_u32(x))
                assert ulp_dist(sw[0], hw[0]) <= 2

        for x in [-10.0, -1.0, 0.0, 1.0, 5.0] + [rng.uniform(-8.0, 8.0) for _ in range(15)]:
            sw, hw = run_both(VEC_F32_EXP, f32_u32(x))
            assert ulp_dist(sw[0], hw[0]) <= 2

        for x in [0.01, 0.5, 1.0, math.e, 10.0, 1000.0] + [rng.uniform(0.05, 500.0) for _ in range(15)]:
            for vec in (VEC_F32_LOG, VEC_F32_LOG10):
                sw, hw = run_both(vec, f32_u32(x))
                assert ulp_dist(sw[0], hw[0]) <= 2

        for x in [-10.0, -1.0, 0.0, 1.0, 10.0] + [rng.uniform(-5.0, 5.0) for _ in range(15)]:
            sw, hw = run_both(VEC_F32_ATAN, f32_u32(x))
            assert ulp_dist(sw[0], hw[0]) <= 2

        for y, x in [(1.0, 1.0), (1.0, -1.0), (-1.0, -1.0), (-1.0, 1.0), (0.0, -1.0)]:
            sw, hw = run_both(VEC_F32_ATAN2, f32_u32(y), f32_u32(x))
            assert ulp_dist(sw[0], hw[0]) <= 2

        assert sum(h.teensy_fpu.op_counts.values()) > 200
