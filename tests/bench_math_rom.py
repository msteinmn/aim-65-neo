#!/usr/bin/env python3
"""
Phase 4 Benchmark Suite for AIM-65 NEO Shared Math ROM ($25:0000).

Measures exact 65C816 instruction counts via AIM65TestHarness across core FP
primitives and transcendentals, while verifying numerical accuracy and strict
ABI preservation (DPR, DBR, DP_C32, DP_D32, DP_NEG).

Usage:
  python3 tests/bench_math_rom.py              # Benchmark current build/rom/Math_ROM.raw
  python3 tests/bench_math_rom.py --compare    # Compare --no-opt baseline vs --opt
"""
from __future__ import annotations

import argparse
import importlib
import math
import struct
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Dict, List, Optional, Tuple

_REPO_ROOT = Path(__file__).resolve().parents[1]
_harness_files = [
    hp for hp in _REPO_ROOT.rglob("harness.py")
    if (hp.parent / "__init__.py").exists() and (hp.parents[1] / "__init__.py").exists()
]
_hp = _harness_files[0]
sys.path.insert(0, str(_REPO_ROOT))
AIM65TestHarness = importlib.import_module(
    f"{_hp.parents[1].name}.{_hp.parent.name}.harness"
).AIM65TestHarness

ROM_DIR = _REPO_ROOT / "build" / "rom"
BUILD_TOOL = _REPO_ROOT / "build" / "build_math_rom"
MATH_OPT_BIN = ROM_DIR / "math_opt.raw"

VEC_FADD  = 0x25001C
VEC_FSUB  = 0x250020
VEC_FMUL  = 0x250024
VEC_FDIV  = 0x250028
VEC_FSQRT = 0x250030
VEC_FSIN  = 0x250038
VEC_FCOS   = 0x25003C
VEC_FTAN   = 0x250040
VEC_FEXP   = 0x250044
VEC_FLOG   = 0x250048
VEC_FLOG10 = 0x25004C
VEC_FATAN  = 0x250050
VEC_FATAN2 = 0x250054

# (name, vec24, a, b_or_None, expected, rel_tol)
BENCH_CASES: List[Tuple[str, int, float, Optional[float], float, float]] = [
    ("fadd (aligned, diff=0)",  VEC_FADD,  1.5,        2.25,       3.75,              1e-6),
    ("fadd (shifted, diff=10)", VEC_FADD,  1024.0,     1.25,       1025.25,           1e-6),
    ("fadd (cancel, diff=0)",   VEC_FADD,  1.0001221, -1.0,        0.0001221,         1e-3),
    ("fsub (general)",          VEC_FSUB,  10.5,       3.125,      7.375,             1e-6),
    ("fmul (general pi*e)",     VEC_FMUL,  3.1415927,  2.7182818,  3.1415927*2.7182818, 1e-6),
    ("fmul (const *10.0)",      VEC_FMUL,  1.234567,   10.0,       12.34567,          1e-6),
    ("fdiv (24-bit pi/e)",      VEC_FDIV,  3.1415927,  2.7182818,  3.1415927/2.7182818, 1e-6),
    ("fdiv (8-bit 22/7)",       VEC_FDIV,  22.0,       7.0,        22.0/7.0,          1e-6),
    ("fdiv (pow2 /4.0)",        VEC_FDIV,  123.456,    4.0,        123.456/4.0,       1e-6),
    ("fsqrt (2.0)",             VEC_FSQRT, 2.0,        None,       math.sqrt(2.0),    1e-5),
    ("fsin (1.0)",              VEC_FSIN,  1.0,        None,       math.sin(1.0),     1e-4),
    ("fcos (1.0)",              VEC_FCOS,   1.0,       None,       math.cos(1.0),     1e-4),
    ("ftan (1.0)",              VEC_FTAN,   1.0,       None,       math.tan(1.0),     1e-4),
    ("fexp (1.0)",              VEC_FEXP,   1.0,       None,       math.e,            1e-4),
    ("flog (2.7182818)",        VEC_FLOG,   2.7182818, None,       1.0,               1e-4),
    ("flog10 (1000.0)",         VEC_FLOG10, 1000.0,    None,       3.0,               1e-4),
    ("fatan (0.7)",             VEC_FATAN,  0.7,       None,       math.atan(0.7),    1e-4),
    ("fatan (1.0)",             VEC_FATAN,  1.0,       None,       math.pi/4.0,       1e-4),
    ("fatan2 (2.0, 3.0)",       VEC_FATAN2, 2.0,       3.0,        math.atan2(2, 3),  1e-4),
    ("fatan2 (3.0, 4.0)",       VEC_FATAN2, 3.0,       4.0,        math.atan2(3, 4),  1e-4),
    ("fatan2 (1.0, 1.0)",       VEC_FATAN2, 1.0,       1.0,        math.pi/4.0,       1e-4),
]


def _f32_bits(v: float) -> int:
    return struct.unpack("<I", struct.pack("<f", v))[0]


def _bits_f32(b: int) -> float:
    return struct.unpack("<f", struct.pack("<I", b))[0]


def _build_stub(vec24: Optional[int], a_bits: int, b_bits: int) -> bytes:
    code = bytearray()
    # Native 16-bit mode, clean SP=$0FFF, caller DPR=$0400, caller DBR=$02
    code += b"\x18\xFB\xC2\x38"                    # CLC ; XCE ; REP #$38
    code += b"\xA9\xFF\x0F\x1B"                    # LDA #$0FFF ; TCS
    code += b"\xA9\x00\x04\x5B"                    # LDA #$0400 ; TCD
    code += b"\xE2\x20\xA9\x02\x48\xAB\xC2\x20"    # SEP #$20 ; LDA #$02 ; PHA ; PLB ; REP #$20
    # Load A32 ($00:1020) and B32 ($00:1024)
    code += b"\xA9" + struct.pack("<H", a_bits & 0xFFFF) + b"\x8F\x20\x10\x00"
    code += b"\xA9" + struct.pack("<H", a_bits >> 16)     + b"\x8F\x22\x10\x00"
    code += b"\xA9" + struct.pack("<H", b_bits & 0xFFFF) + b"\x8F\x24\x10\x00"
    code += b"\xA9" + struct.pack("<H", b_bits >> 16)     + b"\x8F\x26\x10\x00"
    if vec24 is not None:
        code += bytes([0x22, vec24 & 0xFF, (vec24 >> 8) & 0xFF, (vec24 >> 16) & 0xFF])
    # Save A32 -> $00:3000, caller DPR -> $00:3004, caller DBR -> $00:3006, then STP
    code += b"\xAF\x20\x10\x00\x8F\x00\x30\x00"
    code += b"\xAF\x22\x10\x00\x8F\x02\x30\x00"
    code += b"\x7B\x8F\x04\x30\x00"
    code += b"\xE2\x20\x8B\x68\x8F\x06\x30\x00\xC2\x20"
    code += b"\xDB"
    return bytes(code)


def run_benchmark(math_rom_path: Path, fpu_mode: int = 0) -> Dict[str, Tuple[int, float]]:
    results: Dict[str, Tuple[int, float]] = {}
    rom_bytes = math_rom_path.read_bytes()

    with AIM65TestHarness.from_rom_dir(str(ROM_DIR)) as h:
        h.boot()
        # Overlay selected Math_ROM.raw at $25:0000
        h.mem.load_binary(rom_bytes, 0x250000)
        h.write_mem(0x00105F, bytes([fpu_mode & 0xFF]))

        def exec_stub(stub: bytes) -> int:
            h.write_mem(0x002000, stub)
            h.cpu.halted = False
            h.cpu.halt_reason = None
            h.cpu.pc = 0x002000
            start = h.cpu.step_count
            h.step(500_000)
            assert h.cpu.halted, "Benchmark stub did not reach STP"
            return h.cpu.step_count - start

        overhead = exec_stub(_build_stub(None, 0, 0))

        for name, vec24, a_val, b_val, expected, rel_tol in BENCH_CASES:
            # Plant sentinels in preserved DP slots (DP_NEG, DP_C32, DP_D32)
            h.write_mem(0x00100A, struct.pack("<H", 0xBEEF))
            h.write_mem(0x00102C, struct.pack("<II", 0x11223344, 0x55667788))

            a_bits = _f32_bits(a_val)
            b_bits = _f32_bits(b_val) if b_val is not None else 0
            steps = exec_stub(_build_stub(vec24, a_bits, b_bits)) - overhead

            res_bits, saved_dpr, saved_dbr = struct.unpack("<IHB", h.read_mem(0x003000, 7))
            got = _bits_f32(res_bits)

            # Verify strict ABI preservation
            neg_after = struct.unpack("<H", h.read_mem(0x00100A, 2))[0]
            c32_after, d32_after = struct.unpack("<II", h.read_mem(0x00102C, 8))
            assert saved_dpr == 0x0400, f"{name}: DPR clobbered ({saved_dpr:#06x})"
            assert saved_dbr == 0x02, f"{name}: DBR clobbered ({saved_dbr:#04x})"
            if vec24 in (VEC_FADD, VEC_FSUB, VEC_FMUL, VEC_FDIV):
                assert neg_after == 0xBEEF, f"{name}: DP_NEG clobbered ({neg_after:#06x})"
                assert (c32_after, d32_after) == (0x11223344, 0x55667788), (
                    f"{name}: DP_C32/D32 clobbered ({c32_after:#010x}, {d32_after:#010x})"
                )
            assert math.isclose(got, expected, rel_tol=rel_tol, abs_tol=1e-6), (
                f"{name}: got {got}, expected {expected}"
            )
            results[name] = (steps, got)
    return results


def test_math_rom_benchmark_smoke() -> None:
    """Pytest entry point: verifies all benchmark cases pass accuracy & ABI checks."""
    subprocess.run(["make", "math-rom"], cwd=_REPO_ROOT, check=True)
    res = run_benchmark(ROM_DIR / "Math_ROM.raw")
    assert len(res) == len(BENCH_CASES)
    for name, (steps, _) in res.items():
        assert steps > 0, f"{name} reported invalid instruction count"


def main() -> None:
    ap = argparse.ArgumentParser(description="Benchmark AIM-65 NEO Math_ROM.raw")
    ap.add_argument("--compare", action="store_true", help="Compare --no-opt baseline vs --opt")
    ap.add_argument("--compare-fpu", action="store_true", help="Compare --no-opt baseline vs Phase 5 SW vs Teensy HW FPU")
    args = ap.parse_args()

    subprocess.run(["make", "math-rom"], cwd=_REPO_ROOT, check=True)

    if not args.compare and not args.compare_fpu:
        res = run_benchmark(ROM_DIR / "Math_ROM.raw")
        print("| Workload | 65C816 Instructions | Result |")
        print("|---|---:|---:|")
        for name, (steps, got) in res.items():
            print(f"| `{name}` | {steps:,} | {got:.7g} |")
        return

    with tempfile.TemporaryDirectory() as td:
        td_p = Path(td)
        base_rom = td_p / "Math_ROM_base.raw"
        opt_rom = td_p / "Math_ROM_opt.raw"
        dummy_inc = td_p / "math_syms.inc"
        dummy_h = td_p / "math_syms.h"

        subprocess.run(
            [str(BUILD_TOOL), "--no-opt", str(base_rom), str(dummy_inc), str(dummy_h)],
            check=True,
        )
        subprocess.run(
            [str(BUILD_TOOL), "--opt", str(MATH_OPT_BIN), str(opt_rom), str(dummy_inc), str(dummy_h)],
            check=True,
        )

        base = run_benchmark(base_rom, fpu_mode=0)
        opt = run_benchmark(opt_rom, fpu_mode=0)

        if args.compare_fpu:
            hw = run_benchmark(opt_rom, fpu_mode=1)
            print("\n| Workload | Baseline (--no-opt) | Phase 5 SW | Teensy HW FPU | HW vs SW | HW vs Base |")
            print("|---|---:|---:|---:|---:|---:|")
            for name in base:
                b_s, s_s, h_s = base[name][0], opt[name][0], hw[name][0]
                r_sw = s_s / h_s if h_s else 0.0
                r_bs = b_s / h_s if h_s else 0.0
                print(f"| `{name}` | {b_s:,} | {s_s:,} | {h_s:,} | **{r_sw:.1f}x** | **{r_bs:.1f}x** |")
            return

        print("\n| Workload | Baseline (instr) | Optimized (instr) | Speedup |")
        print("|---|---:|---:|---:|")
        for name in base:
            b_steps = base[name][0]
            o_steps = opt[name][0]
            ratio = b_steps / o_steps if o_steps else 0.0
            print(f"| `{name}` | {b_steps:,} | {o_steps:,} | **{ratio:.2f}x** |")


if __name__ == "__main__":
    main()
