"""Phase 5 IEEE-754 accuracy, edge-case, and ABI stress tests for transcendental routines."""
from __future__ import annotations

import math
import random
import struct
import subprocess
import sys
from pathlib import Path
from typing import List, Optional, Tuple

_REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_REPO_ROOT))

from aim65_neo_sim.testing.harness import AIM65TestHarness

ROM_DIR = _REPO_ROOT / "build" / "rom"

VEC_FSQRT  = 0x250030
VEC_FSIN   = 0x250038
VEC_FCOS   = 0x25003C
VEC_FTAN   = 0x250040
VEC_FEXP   = 0x250044
VEC_FLOG   = 0x250048
VEC_FLOG10 = 0x25004C
VEC_FATAN  = 0x250050
VEC_FATAN2 = 0x250054


def _f32_bits(v: float) -> int:
    return struct.unpack("<I", struct.pack("<f", v))[0]


def _bits_f32(b: int) -> float:
    return struct.unpack("<f", struct.pack("<I", b))[0]


def _ulp_diff(a_bits: int, b_bits: int) -> int:
    def ordered(u: int) -> int:
        return (0x80000000 - (u & 0x7FFFFFFF)) if (u & 0x80000000) else (0x80000000 + u)
    return abs(ordered(a_bits) - ordered(b_bits))


def _run_unary_batch(vec24: int, inputs: List[int]) -> List[int]:
    """Execute a batch of unary float32 bit inputs inside a single booted harness."""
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
        for a_bits in inputs:
            h.write_mem(0x001020, struct.pack("<I", a_bits))
            h.cpu.halted = False
            h.cpu.halt_reason = None
            h.cpu.pc = 0x002000
            h.step(50_000)
            assert h.cpu.halted, f"vec {vec24:#08x} hung on {a_bits:#010x}"
            res_bits, dpr, dbr = struct.unpack("<IHB", h.read_mem(0x003000, 7))
            assert dpr == 0x0400, f"DPR clobbered: {dpr:#06x}"
            assert dbr == 0x02, f"DBR clobbered: {dbr:#04x}"
            out.append(res_bits)
    return out


def test_opt_fsqrt_edge_cases_and_random_ulp() -> None:
    subprocess.run(["make", "math-rom"], cwd=_REPO_ROOT, check=True)

    edge_cases: List[Tuple[int, str]] = [
        (0x00000000,            "+0.0"),
        (0x80000000,            "-0.0"),
        (_f32_bits(-1.0),       "-1.0 -> 0.0"),
        (_f32_bits(-123.456),   "-123.456 -> 0.0"),
        (0x00400000,            "subnormal -> 0.0"),
        (0x00800000,            "min normal 2^-126 (odd exp=1)"),
        (0x01000000,            "2^-125 (even exp=2)"),
        (_f32_bits(0.25),       "0.25"),
        (_f32_bits(0.5),        "0.5"),
        (_f32_bits(1.0),        "1.0"),
        (0x3F800001,            "1.0 + 1 ULP"),
        (0x3FFFFFFF,            "2.0 - 1 ULP (max odd-exp mantissa)"),
        (_f32_bits(2.0),        "2.0"),
        (0x40000001,            "2.0 + 1 ULP"),
        (0x407FFFFF,            "4.0 - 1 ULP (max even-exp mantissa)"),
        (_f32_bits(4.0),        "4.0"),
        (_f32_bits(9.0),        "9.0"),
        (_f32_bits(10.0),       "10.0"),
        (_f32_bits(10000.0),    "10000.0"),
        (0x7F7FFFFF,            "max normal (even exp=254, max mantissa)"),
        (0x7EFFFFFF,            "max odd-exp normal (exp=253)"),
        (0x7F800000,            "+Inf -> +Inf"),
    ]

    rng = random.Random(20260501)
    rand_inputs: List[int] = []
    for i in range(250):
        exp = rng.randint(1, 254)
        if i % 10 == 0:
            mant = (rng.randint(0, 0x7F) << 16)  # frac8 == 0 fast path
        else:
            mant = rng.randint(0, 0x7FFFFF)
        rand_inputs.append((exp << 23) | mant)

    all_inputs = [b for b, _ in edge_cases] + rand_inputs
    got_list = _run_unary_batch(VEC_FSQRT, all_inputs)

    def check_sqrt(in_bits: int, got_bits: int, label: str) -> int:
        if ((in_bits >> 23) & 0xFF) == 0:
            exp_zero = in_bits & 0x80000000
            assert got_bits == exp_zero, f"{label}: got {got_bits:#010x}, expected {exp_zero:#010x}"
            return 0
        if in_bits & 0x80000000:
            assert got_bits == 0x7FC00000, f"{label}: got {got_bits:#010x}, expected qNaN"
            return 0
        if in_bits == 0x7F800000:
            assert got_bits == 0x7F800000, f"{label}: got {got_bits:#010x}, expected +Inf"
            return 0
        exp_bits = _f32_bits(math.sqrt(_bits_f32(in_bits)))
        ulp = _ulp_diff(got_bits, exp_bits)
        assert ulp <= 1, f"{label} ({in_bits:#010x}): got {got_bits:#010x} vs {exp_bits:#010x} ({ulp} ULP)"
        return ulp

    max_ulp = 0
    for idx, (in_bits, label) in enumerate(edge_cases):
        max_ulp = max(max_ulp, check_sqrt(in_bits, got_list[idx], label))
    for idx, in_bits in enumerate(rand_inputs):
        max_ulp = max(
            max_ulp,
            check_sqrt(in_bits, got_list[len(edge_cases) + idx], f"fsqrt rand[{idx}]"),
        )
    assert max_ulp <= 1


def test_opt_fsin_fcos_ftan_accuracy_and_identities() -> None:
    subprocess.run(["make", "math-rom"], cwd=_REPO_ROOT, check=True)

    special_angles = [
        0.0, -0.0, 1e-6, -1e-6, 1e-4, -1e-4, 0.01, -0.01,
        0.03125, 0.0624, 0.0625, 0.0626, -0.0625,
        0.1, 0.25, 0.5, 1.0, -1.0,
        math.pi / 6.0, -math.pi / 6.0,
        math.pi / 4.0, -math.pi / 4.0,
        math.pi / 3.0, -math.pi / 3.0,
        math.pi / 2.0, -math.pi / 2.0,
        2.0 * math.pi / 3.0, 3.0 * math.pi / 4.0,
        math.pi, -math.pi,
        1.5 * math.pi, -1.5 * math.pi,
        2.0 * math.pi, -2.0 * math.pi,
        10.0, -10.0, 50.0, -100.0, 255.5,
        256.0, 300.0, -300.0, 1000.0, -1000.0,
    ]

    rng = random.Random(20260502)
    rand_angles = [rng.uniform(-20.0, 20.0) for _ in range(200)] + [
        rng.uniform(-250.0, 250.0) for _ in range(50)
    ]

    all_x = [_f32_bits(v) for v in (special_angles + rand_angles)]

    got_sin = _run_unary_batch(VEC_FSIN, all_x)
    got_cos = _run_unary_batch(VEC_FCOS, all_x)

    # Verify sin, cos, and sin^2 + cos^2 == 1
    for idx, x_bits in enumerate(all_x):
        x = _bits_f32(x_bits)
        s_got = _bits_f32(got_sin[idx])
        c_got = _bits_f32(got_cos[idx])
        s_ref = math.sin(x)
        c_ref = math.cos(x)

        tol = 5e-6 if abs(x) >= 256.0 else 5e-7
        assert abs(s_got - s_ref) <= tol, f"sin({x}) got {s_got} vs {s_ref} (err={abs(s_got-s_ref):.3e})"
        assert abs(c_got - c_ref) <= tol, f"cos({x}) got {c_got} vs {c_ref} (err={abs(c_got-c_ref):.3e})"
        assert abs((s_got * s_got + c_got * c_got) - 1.0) <= 5e-6, (
            f"sin^2+cos^2({x}) = {s_got*s_got + c_got*c_got}"
        )

    # Verify tan (skip exact multiples of pi/2 where tan has a pole)
    tan_x = [
        _f32_bits(v)
        for v in (special_angles + rand_angles)
        if abs(math.cos(_bits_f32(_f32_bits(v)))) > 0.02
    ]
    got_tan = _run_unary_batch(VEC_FTAN, tan_x)
    for idx, x_bits in enumerate(tan_x):
        x = _bits_f32(x_bits)
        t_got = _bits_f32(got_tan[idx])
        t_ref = math.tan(x)
        rel_tol = 5e-5 if abs(x) >= 256.0 else 3e-6
        assert abs(t_got - t_ref) <= max(5e-7, rel_tol * abs(t_ref)), (
            f"tan({x}) got {t_got} vs {t_ref}"
        )


def test_opt_fexp_edge_cases_and_random_ulp() -> None:
    subprocess.run(["make", "math-rom"], cwd=_REPO_ROOT, check=True)

    edge_values = [
        0.0, -0.0,
        1e-8, -1e-8, 1e-5, -1e-5, 1e-3, -1e-3,
        0.0078, -0.0078, 0.0078125, -0.0078125, 0.0079, -0.0079,
        0.5, -0.5, 1.0, -1.0,
        math.log(2.0), -math.log(2.0),
        2.0 * math.log(2.0), -2.0 * math.log(2.0),
        math.log(2.0) / 64.0, -math.log(2.0) / 64.0,
        2.0, -2.0, 5.0, -5.0, 10.0, -10.0, 50.0, -50.0,
        87.0, -87.0, -87.33, -87.34, -88.0, -100.0, -1000.0,
        88.5, 88.7, 88.722, 88.73, 89.0, 100.0, 1000.0,
    ]

    rng = random.Random(20260503)
    rand_values = [rng.uniform(-87.0, 88.5) for _ in range(250)]

    all_x = [_f32_bits(v) for v in (edge_values + rand_values)]
    got_list = _run_unary_batch(VEC_FEXP, all_x)

    max_ulp = 0
    for idx, x_bits in enumerate(all_x):
        x = _bits_f32(x_bits)
        got_bits = got_list[idx]
        if x <= -87.33655:
            assert got_bits == 0x00000000, f"exp({x}): got {got_bits:#010x}, expected 0"
            continue
        if x >= 88.72284:
            assert got_bits == 0x7F800000, f"exp({x}): got {got_bits:#010x}, expected +Inf"
            continue
        ref = math.exp(x)
        if ref < 1.17549435e-38:
            assert got_bits == 0x00000000, f"exp({x}): got {got_bits:#010x}, expected 0"
            continue
        if ref >= 3.4028235e38:
            assert got_bits == 0x7F800000, f"exp({x}): got {got_bits:#010x}, expected +Inf"
            continue
        ref_bits = _f32_bits(ref)
        ulp = _ulp_diff(got_bits, ref_bits)
        assert ulp <= 2, f"exp({x}) ({x_bits:#010x}): got {got_bits:#010x} vs {ref_bits:#010x} ({ulp} ULP)"
        max_ulp = max(max_ulp, ulp)
    assert max_ulp <= 2


def test_opt_flog_and_flog10_edge_cases_and_random_ulp() -> None:
    subprocess.run(["make", "math-rom"], cwd=_REPO_ROOT, check=True)

    edge_bits = [
        0x00000000,            # +0.0 -> 0.0
        0x80000000,            # -0.0 -> 0.0
        _f32_bits(-1.0),       # negative -> 0.0
        _f32_bits(-100.0),     # negative -> 0.0
        0x00400000,            # subnormal -> 0.0
        0x00800000,            # min normal 2^-126
        _f32_bits(1e-30),
        _f32_bits(0.25),
        _f32_bits(0.5),
        _f32_bits(0.749),
        _f32_bits(0.75),
        _f32_bits(0.751),
        _f32_bits(0.875),
        _f32_bits(0.9375),
        _f32_bits(0.99),
        _f32_bits(0.996),
        _f32_bits(0.9999),
        0x3F7FFFFE,            # 1.0 - 2 ULP
        0x3F7FFFFF,            # 1.0 - 1 ULP
        0x3F800000,            # 1.0 exact
        0x3F800001,            # 1.0 + 1 ULP
        0x3F800002,            # 1.0 + 2 ULP
        _f32_bits(1.0001),
        _f32_bits(1.0078125),
        _f32_bits(1.01),
        _f32_bits(1.124),
        _f32_bits(1.125),
        _f32_bits(1.126),
        _f32_bits(1.499),
        _f32_bits(1.5),
        _f32_bits(1.501),
        _f32_bits(2.0),
        _f32_bits(math.e),
        _f32_bits(10.0),
        _f32_bits(1000.0),
        _f32_bits(1e30),
        0x7F7FFFFF,            # max normal
        0x7F800000,            # +Inf -> +Inf
    ]

    rng = random.Random(20260504)
    rand_bits: List[int] = []
    for i in range(200):
        exp = rng.randint(1, 254)
        mant = rng.randint(0, 0x7FFFFF)
        rand_bits.append((exp << 23) | mant)
    # 50 extra dense samples around 1.0 in [0.75, 1.5]
    for _ in range(50):
        rand_bits.append(_f32_bits(rng.uniform(0.75, 1.5)))

    all_bits = edge_bits + rand_bits
    got_list = _run_unary_batch(VEC_FLOG, all_bits)

    max_ulp = 0
    for idx, x_bits in enumerate(all_bits):
        got_bits = got_list[idx]
        if ((x_bits >> 23) & 0xFF) == 0:
            assert got_bits == 0xFF800000, f"log({x_bits:#010x}): got {got_bits:#010x}, expected -Inf"
            continue
        if x_bits & 0x80000000:
            assert got_bits == 0x7FC00000, f"log({x_bits:#010x}): got {got_bits:#010x}, expected qNaN"
            continue
        if x_bits == 0x7F800000:
            assert got_bits == 0x7F800000, f"log(+Inf): got {got_bits:#010x}"
            continue
        if x_bits == 0x3F800000:
            assert got_bits == 0x00000000, f"log(1.0): got {got_bits:#010x}"
            continue
        ref_bits = _f32_bits(math.log(_bits_f32(x_bits)))
        ulp = _ulp_diff(got_bits, ref_bits)
        assert ulp <= 2, f"log({_bits_f32(x_bits)}) ({x_bits:#010x}): got {got_bits:#010x} vs {ref_bits:#010x} ({ulp} ULP)"
        max_ulp = max(max_ulp, ulp)
    assert max_ulp <= 2

    # Verify rt_flog10 wrapper parity via hooked opt_flog
    log10_vals = [0.001, 0.1, 1.0, 2.0, 10.0, 100.0, 1000.0, 1e12, 1e-12]
    log10_bits = [_f32_bits(v) for v in log10_vals]
    got_log10 = _run_unary_batch(VEC_FLOG10, log10_bits)
    for idx, x_bits in enumerate(log10_bits):
        if x_bits == 0x3F800000:
            assert got_log10[idx] == 0x00000000
            continue
        ref_bits = _f32_bits(math.log10(_bits_f32(x_bits)))
        ulp = _ulp_diff(got_log10[idx], ref_bits)
        assert ulp <= 3, f"log10({_bits_f32(x_bits)}): got {got_log10[idx]:#010x} vs {ref_bits:#010x} ({ulp} ULP)"


def _run_binary_batch(vec24: int, pairs: List[Tuple[int, int]]) -> List[int]:
    """Execute a batch of binary float32 bit pairs (A32, B32) inside a single booted harness."""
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
            h.write_mem(0x001020, struct.pack("<II", a_bits, b_bits))
            h.cpu.halted = False
            h.cpu.halt_reason = None
            h.cpu.pc = 0x002000
            h.step(50_000)
            assert h.cpu.halted, f"vec {vec24:#08x} hung on ({a_bits:#010x}, {b_bits:#010x})"
            res_bits, dpr, dbr = struct.unpack("<IHB", h.read_mem(0x003000, 7))
            assert dpr == 0x0400, f"DPR clobbered: {dpr:#06x}"
            assert dbr == 0x02, f"DBR clobbered: {dbr:#04x}"
            out.append(res_bits)
    return out


def test_opt_fatan_and_fatan2_edge_cases_and_random_ulp() -> None:
    subprocess.run(["make", "math-rom"], cwd=_REPO_ROOT, check=True)

    edge_values = [
        0.0, -0.0,
        1e-7, -1e-7, 1e-4, -1e-4, 0.00024, -0.00024,
        0.01, -0.01, 0.0624, -0.0624, 0.0625, -0.0625, 0.0626, -0.0626,
        0.125, 0.25, 0.5, 0.7, -0.7,
        0.99609375, 0.998, 0.99999994, -0.99999994,
        1.0, -1.0,
        1.0000001, -1.0000001, 1.005, 1.5, -1.5,
        math.sqrt(3.0), -math.sqrt(3.0), 1.0 / math.sqrt(3.0),
        2.0, -2.0, 10.0, -10.0, 16.0, -16.0, 100.0, -100.0,
        1e4, -1e4, 1e6, -1e6, 3.3554432e7, -3.3554432e7, 1e20, -1e20,
    ]

    rng = random.Random(20260505)
    rand_values: List[float] = []
    for _ in range(100):
        rand_values.append(rng.uniform(-1.0, 1.0))
    for _ in range(100):
        mag = 10.0 ** rng.uniform(-6.0, 8.0)
        rand_values.append(mag if rng.random() < 0.5 else -mag)
    for _ in range(50):
        # Dense around the |x| = 1.0 transition
        mag = rng.uniform(0.95, 1.05)
        rand_values.append(mag if rng.random() < 0.5 else -mag)

    all_bits = [_f32_bits(v) for v in (edge_values + rand_values)]
    got_list = _run_unary_batch(VEC_FATAN, all_bits)

    max_ulp = 0
    for idx, x_bits in enumerate(all_bits):
        x = _bits_f32(x_bits)
        got_bits = got_list[idx]
        if x == 0.0:
            exp_zero = x_bits & 0x80000000
            assert got_bits == exp_zero, f"atan({x_bits:#010x}): got {got_bits:#010x}, expected {exp_zero:#010x}"
            continue
        ref_bits = _f32_bits(math.atan(x))
        ulp = _ulp_diff(got_bits, ref_bits)
        assert ulp <= 2, f"atan({x}) ({x_bits:#010x}): got {got_bits:#010x} vs {ref_bits:#010x} ({ulp} ULP)"
        max_ulp = max(max_ulp, ulp)
    assert max_ulp <= 2

    # Verify rt_fatan2 wrapper across all 4 quadrants & axes via hooked opt_fatan
    atan2_cases = [
        (0.0, 0.0), (1.0, 0.0), (-1.0, 0.0), (0.0, 1.0), (0.0, -1.0),
        (1.0, 1.0), (1.0, -1.0), (-1.0, 1.0), (-1.0, -1.0),
        (3.0, 4.0), (-3.0, 4.0), (3.0, -4.0), (-3.0, -4.0),
        (10.0, 0.1), (-10.0, -0.1), (0.1, -10.0),
    ]
    pairs = [(_f32_bits(y), _f32_bits(x)) for y, x in atan2_cases]
    got_a2 = _run_binary_batch(VEC_FATAN2, pairs)
    for idx, (y, x) in enumerate(atan2_cases):
        if x == 0.0 and y == 0.0:
            assert got_a2[idx] == 0x00000000
            continue
        ref_bits = _f32_bits(math.atan2(y, x))
        ulp = _ulp_diff(got_a2[idx], ref_bits)
        assert ulp <= 3, f"atan2({y}, {x}): got {got_a2[idx]:#010x} vs {ref_bits:#010x} ({ulp} ULP)"
