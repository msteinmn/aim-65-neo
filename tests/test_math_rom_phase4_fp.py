"""Phase 4 IEEE-754 accuracy, edge-case, and ABI stress tests for optimized Math_ROM.raw."""
from __future__ import annotations

import math
import random
import struct
import subprocess
import sys
from pathlib import Path
from typing import List, Tuple

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_REPO_ROOT))

from aim65_neo_sim.testing.harness import AIM65TestHarness

ROM_DIR = _REPO_ROOT / "build" / "rom"
VEC_FADD = 0x25001C
VEC_FSUB = 0x250020
VEC_FMUL = 0x250024
VEC_FDIV = 0x250028


def _f32_bits(v: float) -> int:
    return struct.unpack("<I", struct.pack("<f", v))[0]


def _bits_f32(b: int) -> float:
    return struct.unpack("<f", struct.pack("<I", b))[0]


def _ulp_diff(a_bits: int, b_bits: int) -> int:
    """Ordered IEEE-754 ULP distance between two finite 32-bit floats."""
    def ordered(u: int) -> int:
        return (0x80000000 - (u & 0x7FFFFFFF)) if (u & 0x80000000) else (0x80000000 + u)
    return abs(ordered(a_bits) - ordered(b_bits))


def _run_batch(vec24: int, pairs: List[Tuple[int, int]]) -> List[int]:
    """Execute a batch of (a_bits, b_bits) pairs inside a single booted harness."""
    # Reusable runner at $00:2000 that reads A32=$00:1020, B32=$00:1024, JSL vec24,
    # saves result -> $00:3000, DPR -> $00:3004, DBR -> $00:3006, then STP.
    stub = bytearray()
    stub += b"\x18\xFB\xC2\x38"                    # CLC ; XCE ; REP #$38
    stub += b"\xA9\xFF\x0F\x1B"                    # LDA #$0FFF ; TCS
    stub += b"\xA9\x00\x04\x5B"                    # LDA #$0400 ; TCD
    stub += b"\xE2\x20\xA9\x02\x48\xAB\xC2\x20"    # DBR = $02
    stub += bytes([0x22, vec24 & 0xFF, (vec24 >> 8) & 0xFF, (vec24 >> 16) & 0xFF])
    stub += b"\xAF\x20\x10\x00\x8F\x00\x30\x00"
    stub += b"\xAF\x22\x10\x00\x8F\x02\x30\x00"
    stub += b"\x7B\x8F\x04\x30\x00"
    stub += b"\xE2\x20\x8B\x68\x8F\x06\x30\x00\xC2\x20"
    stub += b"\xDB"

    out: List[int] = []
    with AIM65TestHarness.from_rom_dir(str(ROM_DIR)) as h:
        h.boot()
        h.write_mem(0x002000, bytes(stub))
        for a_bits, b_bits in pairs:
            h.write_mem(0x00100A, struct.pack("<H", 0xBEEF))
            h.write_mem(0x001020, struct.pack("<II", a_bits, b_bits))
            h.write_mem(0x00102C, struct.pack("<II", 0x11223344, 0x55667788))
            h.cpu.halted = False
            h.cpu.halt_reason = None
            h.cpu.pc = 0x002000
            h.step(50_000)
            assert h.cpu.halted, f"vec {vec24:#08x} hung on ({a_bits:#010x}, {b_bits:#010x})"
            res_bits, dpr, dbr = struct.unpack("<IHB", h.read_mem(0x003000, 7))
            neg_after = struct.unpack("<H", h.read_mem(0x00100A, 2))[0]
            c32_after, d32_after = struct.unpack("<II", h.read_mem(0x00102C, 8))
            assert dpr == 0x0400
            assert dbr == 0x02
            assert neg_after == 0xBEEF
            assert (c32_after, d32_after) == (0x11223344, 0x55667788)
            out.append(res_bits)
    return out


def test_opt_fmul_edge_cases_and_random_ulp() -> None:
    subprocess.run(["make", "math-rom"], cwd=_REPO_ROOT, check=True)

    # 1. Targeted IEEE-754 edge cases
    edge_cases: List[Tuple[int, int, str]] = [
        (_f32_bits(0.0),       _f32_bits(3.14159),  "zero * x"),
        (_f32_bits(-3.14159),  _f32_bits(0.0),      "x * zero"),
        (_f32_bits(1.0),       _f32_bits(1.0),      "1 * 1"),
        (_f32_bits(-1.0),      _f32_bits(1.0),      "-1 * 1"),
        (_f32_bits(-1.0),      _f32_bits(-1.0),     "-1 * -1"),
        (_f32_bits(1.5),       _f32_bits(0.5),      "pow2 *0.5"),
        (_f32_bits(-123.456),  _f32_bits(4.0),      "pow2 *4.0"),
        (_f32_bits(1.234567),  _f32_bits(10.0),     "b0=b1=0 const"),
        (0x3FFFFFFF,           0x3FFFFFFF,          "max mantissa^2 rounding carry"),
        (0x3F800001,           0x3F800001,          "min mantissa >1^2"),
        (0x00800000,           0x3F000000,          "underflow flush-to-zero (pow2)"),
        (0x00800000,           0x3F400000,          "underflow flush-to-zero (general)"),
        (0x00800000,           0x3FC00000,          "exp=0 promoted to exp=1 by bit47=1"),
        (0x7F000000,           0x40000000,          "overflow to +Inf (pow2)"),
        (0xFF000000,           0x40400000,          "overflow to -Inf (general)"),
        (0x7F7FFFFF,           0x3F800001,          "rounding overflow to +Inf"),
    ]

    # 2. 250 deterministic random normal pairs spanning wide exponents & all limb patterns
    rng = random.Random(20260402)
    rand_pairs: List[Tuple[int, int]] = []
    for _ in range(250):
        exp_a = rng.randint(60, 190)
        exp_b = rng.randint(60, 190)
        sign_a = rng.randint(0, 1) << 31
        sign_b = rng.randint(0, 1) << 31
        mant_a = rng.randint(0, 0x7FFFFF)
        mant_b = rng.randint(0, 0x7FFFFF)
        rand_pairs.append((sign_a | (exp_a << 23) | mant_a, sign_b | (exp_b << 23) | mant_b))

    all_pairs = [(a, b) for a, b, _ in edge_cases] + rand_pairs
    got_list = _run_batch(VEC_FMUL, all_pairs)

    # Check edge cases
    for idx, (a_bits, b_bits, label) in enumerate(edge_cases):
        got_bits = got_list[idx]
        a_f, b_f = _bits_f32(a_bits), _bits_f32(b_bits)
        prod = a_f * b_f
        if prod == 0.0 or abs(prod) < 1.17549435e-38:
            exp_zero = (a_bits ^ b_bits) & 0x80000000
            assert got_bits == exp_zero, f"{label}: got {got_bits:#010x}, expected {exp_zero:#010x}"
        elif abs(prod) >= 3.4028235e38:
            exp_inf = 0xFF800000 if prod < 0 else 0x7F800000
            assert got_bits == exp_inf, f"{label}: got {got_bits:#010x}, expected {exp_inf:#010x}"
        else:
            exp_bits = _f32_bits(prod)
            ulp = _ulp_diff(got_bits, exp_bits)
            assert ulp <= 1, f"{label}: got {got_bits:#010x} vs {exp_bits:#010x} ({ulp} ULP)"

    # Check 250 random pairs
    max_ulp = 0
    for idx, (a_bits, b_bits) in enumerate(rand_pairs):
        got_bits = got_list[len(edge_cases) + idx]
        prod = _bits_f32(a_bits) * _bits_f32(b_bits)
        if abs(prod) < 1.17549435e-38:
            assert got_bits == ((a_bits ^ b_bits) & 0x80000000)
        elif abs(prod) >= 3.4028235e38:
            exp_inf = 0xFF800000 if prod < 0 else 0x7F800000
            assert got_bits == exp_inf
        else:
            exp_bits = _f32_bits(prod)
            ulp = _ulp_diff(got_bits, exp_bits)
            max_ulp = max(max_ulp, ulp)
            assert ulp <= 1, (
                f"rand[{idx}] ({a_bits:#010x} * {b_bits:#010x}): "
                f"got {got_bits:#010x} vs {exp_bits:#010x} ({ulp} ULP)"
            )
    assert max_ulp <= 1


def _check_addsub_result(a_bits: int, b_bits: int, got_bits: int, is_sub: bool, label: str) -> int:
    a_f, b_f = _bits_f32(a_bits), _bits_f32(b_bits)
    val = (a_f - b_f) if is_sub else (a_f + b_f)
    if val == 0.0 or abs(val) < 1.17549435e-38:
        assert got_bits == 0x00000000, f"{label}: got {got_bits:#010x}, expected 0"
        return 0
    if abs(val) >= 3.4028235e38:
        exp_inf = 0xFF800000 if val < 0 else 0x7F800000
        assert got_bits == exp_inf, f"{label}: got {got_bits:#010x}, expected {exp_inf:#010x}"
        return 0
    exp_bits = _f32_bits(val)
    ulp = _ulp_diff(got_bits, exp_bits)
    assert ulp <= 1, f"{label}: got {got_bits:#010x} vs {exp_bits:#010x} ({ulp} ULP)"
    return ulp


def test_opt_fadd_fsub_alignment_cancellation_and_random_ulp() -> None:
    subprocess.run(["make", "math-rom"], cwd=_REPO_ROOT, check=True)

    # 1. Targeted edge cases: zero, sign combinations, rounding carry, underflow, overflow
    edge_pairs: List[Tuple[int, int, str]] = [
        (_f32_bits(0.0),       _f32_bits(0.0),        "0 op 0"),
        (_f32_bits(0.0),       _f32_bits(3.25),       "0 op +x"),
        (_f32_bits(0.0),       _f32_bits(-3.25),      "0 op -x"),
        (_f32_bits(3.25),      _f32_bits(0.0),        "+x op 0"),
        (_f32_bits(-3.25),     _f32_bits(0.0),        "-x op 0"),
        (_f32_bits(5.5),       _f32_bits(5.5),        "x op x"),
        (_f32_bits(5.5),       _f32_bits(-5.5),       "x op -x"),
        (_f32_bits(-5.5),      _f32_bits(5.5),        "-x op x"),
        (_f32_bits(1.0),       0x3F7FFFFF,            "24-bit cancel 1.0 vs nextafter(1.0,0)"),
        (0x3F7FFFFF,           _f32_bits(1.0),        "24-bit cancel swapped"),
        (_f32_bits(1.0),       0xBF7FFFFF,            "24-bit cancel via add"),
        (0x3FFFFFFF,           0x33800000,            "rounding carry-out across exp boundary"),
        (0x3FFFFFFF,           0x3FFFFFFF,            "max mantissa + max mantissa"),
        (0x00800001,           0x00800000,            "underflow flush-to-zero on cancel"),
        (0x00800001,           0x80800000,            "underflow flush-to-zero on add cancel"),
        (0x7F7FFFFF,           0x7F7FFFFF,            "overflow to +Inf"),
        (0xFF7FFFFF,           0xFF7FFFFF,            "overflow to -Inf"),
    ]

    # 2. Full alignment sweep: diff = 0..27 in both orders (A >= B and A < B)
    for diff in range(28):
        big = 0x3F800000 | ((diff * 0x13579) & 0x7FFFFF) | (20 << 23)
        small_exp = (127 + 20) - diff
        small = (small_exp << 23) | ((diff * 0x2468A + 0x555555) & 0x7FFFFF)
        edge_pairs.append((big, small, f"align diff={diff} (A>=B)"))
        edge_pairs.append((small, big, f"align diff={diff} (A<B)"))
        edge_pairs.append((big, small | 0x80000000, f"align diff={diff} opp sign (A>=B)"))
        edge_pairs.append((small | 0x80000000, big, f"align diff={diff} opp sign (A<B)"))

    # 3. Cancellation sweep: 1..23 bits canceled
    for k in range(1, 24):
        a_b = 0x3F800000 | (1 << (23 - k))
        b_b = 0x3F800000
        edge_pairs.append((a_b, b_b, f"cancel {k} bits (A>B)"))
        edge_pairs.append((b_b, a_b, f"cancel {k} bits (A<B)"))
        edge_pairs.append((a_b, b_b | 0x80000000, f"cancel {k} bits add"))

    # 4. 250 deterministic random normal pairs (mix of close exponents & wide exponents)
    rng = random.Random(20260403)
    rand_pairs: List[Tuple[int, int]] = []
    for i in range(250):
        exp_a = rng.randint(60, 190)
        if i % 3 == 0:
            exp_b = exp_a  # stress same-exp cancellation & swaps
        elif i % 3 == 1:
            exp_b = max(30, min(220, exp_a + rng.randint(-26, 26)))
        else:
            exp_b = rng.randint(60, 190)
        sign_a = rng.randint(0, 1) << 31
        sign_b = rng.randint(0, 1) << 31
        mant_a = rng.randint(0, 0x7FFFFF)
        mant_b = rng.randint(0, 0x7FFFFF)
        rand_pairs.append((sign_a | (exp_a << 23) | mant_a, sign_b | (exp_b << 23) | mant_b))

    all_pairs = [(a, b) for a, b, _ in edge_pairs] + rand_pairs

    for vec, is_sub, op_name in ((VEC_FADD, False, "fadd"), (VEC_FSUB, True, "fsub")):
        got_list = _run_batch(vec, all_pairs)
        max_ulp = 0
        for idx, (a_bits, b_bits, label) in enumerate(edge_pairs):
            ulp = _check_addsub_result(a_bits, b_bits, got_list[idx], is_sub, f"{op_name} {label}")
            max_ulp = max(max_ulp, ulp)
        for idx, (a_bits, b_bits) in enumerate(rand_pairs):
            ulp = _check_addsub_result(
                a_bits, b_bits, got_list[len(edge_pairs) + idx], is_sub, f"{op_name} rand[{idx}]"
            )
            max_ulp = max(max_ulp, ulp)
        assert max_ulp <= 1


def test_opt_fdiv_edge_cases_and_random_ulp() -> None:
    subprocess.run(["make", "math-rom"], cwd=_REPO_ROOT, check=True)

    edge_cases: List[Tuple[int, int, str]] = [
        (_f32_bits(0.0),        _f32_bits(0.0),      "0 / 0 -> qNaN"),
        (_f32_bits(0.0),        _f32_bits(3.14159),  "0 / x"),
        (_f32_bits(1.0),        _f32_bits(0.0),      "+x / 0 -> +Inf"),
        (_f32_bits(-1.0),       _f32_bits(0.0),      "-x / 0 -> -Inf"),
        (_f32_bits(1.0),        _f32_bits(-0.0),     "+x / -0 -> -Inf"),
        (_f32_bits(1.0),        _f32_bits(1.0),      "1 / 1 (pow2)"),
        (_f32_bits(-123.456),   _f32_bits(4.0),      "-x / 4.0 (pow2)"),
        (_f32_bits(123.456),    _f32_bits(-0.25),    "x / -0.25 (pow2)"),
        (_f32_bits(22.0),       _f32_bits(7.0),      "22 / 7 (8-bit divisor)"),
        (_f32_bits(1.0),        _f32_bits(3.0),      "1 / 3 (8-bit divisor)"),
        (_f32_bits(123.456),    _f32_bits(10.0),     "x / 10.0 (8-bit divisor)"),
        (_f32_bits(15.0),       _f32_bits(3.0),      "15 / 3 (exact early exit)"),
        (_f32_bits(3.75),       _f32_bits(1.5),      "3.75 / 1.5 (exact early exit)"),
        (_f32_bits(3.1415927),  _f32_bits(2.7182818),"pi / e (general 24-bit)"),
        (_f32_bits(2.7182818),  _f32_bits(3.1415927),"e / pi (M_A < M_B general)"),
        (0x3F800000,            0x3F800001,          "Rem_HI == B_HI tie-break (M_A < M_B)"),
        (0x3F800001,            0x3F800000,          "Rem_HI == B_HI tie-break (M_A > M_B)"),
        (0x3F800001,            0x3F800001,          "identical 24-bit mantissas -> 1.0"),
        (0x3FFFFFFF,            0x3F800001,          "near-max mantissa rounding"),
        (0x3FFFFFFE,            0x3FFFFFFF,          "rounding carry-out across exp boundary"),
        (0x00800000,            0x40000000,          "underflow flush-to-zero (pow2)"),
        (0x00800000,            0x40400000,          "underflow flush-to-zero (8-bit)"),
        (0x00800000,            0x40400001,          "underflow flush-to-zero (general)"),
        (0x00FFFFFF,            0x3F800001,          "exp=1 boundary normal"),
        (0x7F000000,            0x3F000000,          "overflow to +Inf (pow2)"),
        (0xFF000000,            0x3EC00000,          "overflow to -Inf (8-bit)"),
        (0x7F7FFFFF,            0x3F7FFFFE,          "overflow to +Inf (general)"),
    ]

    rng = random.Random(20260404)
    rand_pairs: List[Tuple[int, int]] = []
    for i in range(250):
        exp_a = rng.randint(60, 190)
        exp_b = rng.randint(60, 190)
        sign_a = rng.randint(0, 1) << 31
        sign_b = rng.randint(0, 1) << 31
        mant_a = rng.randint(0, 0x7FFFFF)
        if i % 5 == 0:
            # Exercise 8-bit divisor path (B_LO == 0)
            mant_b = rng.randint(1, 0x7F) << 16
        elif i % 5 == 1:
            # Exercise same high-byte mantissas (Rem_HI == B_HI tie-breaks)
            mant_b = (mant_a & 0x7F0000) | rng.randint(0, 0xFFFF)
        else:
            mant_b = rng.randint(0, 0x7FFFFF)
        rand_pairs.append((sign_a | (exp_a << 23) | mant_a, sign_b | (exp_b << 23) | mant_b))

    all_pairs = [(a, b) for a, b, _ in edge_cases] + rand_pairs
    got_list = _run_batch(VEC_FDIV, all_pairs)

    def check_div(a_bits: int, b_bits: int, got_bits: int, label: str) -> int:
        exp_a = (a_bits >> 23) & 0xFF
        exp_b = (b_bits >> 23) & 0xFF
        sign_res = (a_bits ^ b_bits) & 0x80000000
        if exp_a == 0:
            if exp_b == 0:
                assert got_bits == 0x7FC00000, f"{label}: got {got_bits:#010x}, expected qNaN"
            else:
                assert got_bits == sign_res, f"{label}: got {got_bits:#010x}, expected {sign_res:#010x}"
            return 0
        if exp_b == 0:
            exp_inf = sign_res | 0x7F800000
            assert got_bits == exp_inf, f"{label}: got {got_bits:#010x}, expected {exp_inf:#010x}"
            return 0
        a_f, b_f = _bits_f32(a_bits), _bits_f32(b_bits)
        q = a_f / b_f
        if q == 0.0 or abs(q) < 1.17549435e-38:
            assert got_bits == sign_res, f"{label}: got {got_bits:#010x}, expected {sign_res:#010x}"
            return 0
        if abs(q) >= 3.4028235e38:
            exp_inf = sign_res | 0x7F800000
            assert got_bits == exp_inf, f"{label}: got {got_bits:#010x}, expected {exp_inf:#010x}"
            return 0
        exp_bits = _f32_bits(q)
        ulp = _ulp_diff(got_bits, exp_bits)
        assert ulp <= 1, f"{label}: got {got_bits:#010x} vs {exp_bits:#010x} ({ulp} ULP)"
        return ulp

    max_ulp = 0
    for idx, (a_bits, b_bits, label) in enumerate(edge_cases):
        max_ulp = max(max_ulp, check_div(a_bits, b_bits, got_list[idx], label))
    for idx, (a_bits, b_bits) in enumerate(rand_pairs):
        max_ulp = max(
            max_ulp,
            check_div(a_bits, b_bits, got_list[len(edge_cases) + idx], f"fdiv rand[{idx}]"),
        )
    assert max_ulp <= 1
