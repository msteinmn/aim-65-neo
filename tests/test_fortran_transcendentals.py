"""Verify FOR-NEO ANSI X3.9-1978 REAL*4 transcendental intrinsics and math edge cases on 65C816."""

import math
from pathlib import Path
import shutil
import subprocess
import pytest

from conftest import AIM65TestHarness, DEFAULT_ROM_DIR
from fortran_sd_helpers import prepare_clean_sd, write_fat16_root_file, read_fat16_root_file

REPO_ROOT = Path(__file__).resolve().parents[1]
FORT_HOST = REPO_ROOT / "build" / "fort_host"
FORT_PGZ = REPO_ROOT / "build" / "cmd" / "FORT.PGZ"


def _fort_sources_mtime() -> float:
    fort_dir = REPO_ROOT / "src" / "cmd" / "fort"
    return max(p.stat().st_mtime for p in list(fort_dir.glob("*.c")) + list(fort_dir.glob("*.h")))


def _ensure_fort_host() -> Path:
    if not FORT_HOST.is_file() or FORT_HOST.stat().st_mtime < _fort_sources_mtime():
        subprocess.run(["make", "-C", str(REPO_ROOT / "src" / "cmd" / "fort"), "host"], check=True)
    return FORT_HOST


def _ensure_fort_pgz() -> Path:
    if shutil.which("cc65816") and (not FORT_PGZ.is_file() or FORT_PGZ.stat().st_mtime < _fort_sources_mtime()):
        subprocess.run(
            ["make", "-C", str(REPO_ROOT / "src" / "cmd"), "../../build/cmd/FORT.PGZ"],
            check=True,
        )
    return FORT_PGZ


def _run_fortran_on_65816(tmp_path: Path, stem: str, fortran_src: str, max_steps: int = 40_000_000) -> str:
    fort = _ensure_fort_host()
    src = tmp_path / f"{stem}.FOR"
    pgz = tmp_path / f"{stem}.PGZ"
    src.write_text(fortran_src, encoding="ascii")

    gfortran = shutil.which("gfortran")
    if gfortran:
        chk = subprocess.run(
            [gfortran, "-fsyntax-only", "-ffixed-form", "-std=legacy", str(src)],
            capture_output=True, text=True,
        )
        assert chk.returncode == 0, f"gfortran rejected {stem}.FOR:\n{chk.stderr}"

    res = subprocess.run([str(fort), str(src), str(pgz)], capture_output=True, text=True)
    assert res.returncode == 0, f"fort_host failed on {stem}.FOR:\n{res.stdout}\n{res.stderr}"

    sd_img = prepare_clean_sd(tmp_path, f"{stem.lower()}.img")
    write_fat16_root_file(sd_img, (stem.ljust(8) + "PGZ").encode("ascii"), pgz.read_bytes())

    with AIM65TestHarness.from_rom_dir(str(DEFAULT_ROM_DIR), sd_image=str(sd_img)) as aim65:
        aim65.boot()
        aim65.send(">")
        aim65.expect("SD>", max_steps=3_000_000)
        aim65.send(f"RUN {stem}\r")
        return aim65.expect("SD>", max_steps=max_steps)


def _extract_float_triples(out: str):
    vals = []
    for line in out.splitlines():
        parts = line.strip().split()
        if len(parts) == 3:
            try:
                vals.extend(float(x) for x in parts)
            except ValueError:
                pass
    return vals


def test_transcendentals_semantic_type_and_arity_checks(tmp_path: Path) -> None:
    """ANSI F77 Table 5: SIN/COS/TAN/EXP/LOG/ALOG/LOG10/ALOG10/ATAN/ATAN2 reject INTEGER args."""
    fort = _ensure_fort_host()
    bad_cases = [
        ("SIN_INT.FOR", "      PROGRAM P\n      REAL Y\n      Y = SIN(1)\n      END\n"),
        ("EXP_INT.FOR", "      PROGRAM P\n      REAL Y\n      Y = EXP(2)\n      END\n"),
        ("LOG_INT.FOR", "      PROGRAM P\n      REAL Y\n      Y = LOG(10)\n      END\n"),
        ("ATAN2_1.FOR", "      PROGRAM P\n      REAL Y\n      Y = ATAN2(1.0)\n      END\n"),
        ("ATAN2_I.FOR", "      PROGRAM P\n      REAL Y\n      Y = ATAN2(1.0, 2)\n      END\n"),
        ("SIN_2A.FOR",  "      PROGRAM P\n      REAL Y\n      Y = SIN(1.0, 2.0)\n      END\n"),
    ]
    for fname, code in bad_cases:
        src = tmp_path / fname
        src.write_text(code, encoding="ascii")
        res = subprocess.run([str(fort), "--check", str(src)], capture_output=True, text=True)
        assert res.returncode == 1, f"{fname} should have failed semantic check"
        assert "[SEMANTIC]" in res.stdout, f"{fname} expected [SEMANTIC], got: {res.stdout}"


def test_transcendentals_execution_and_accuracy_on_65816(tmp_path: Path) -> None:
    """Verify SIN, COS, TAN, EXP, LOG/ALOG, LOG10/ALOG10, ATAN, ATAN2 accuracy on 65C816."""
    fortran_src = """\
      PROGRAM TMATH
      REAL PI, NEG1
      DATA PI /3.1415927/, NEG1 /-1.0/
      WRITE(*, 100) SIN(0.0), COS(0.0), TAN(0.0)
      WRITE(*, 100) SIN(PI/6.0), COS(PI/3.0), TAN(PI/4.0)
      WRITE(*, 100) SIN(-1.2), COS(-1.2), SIN(20.0)
      WRITE(*, 100) SIN(1.234)**2 + COS(1.234)**2, COS(PI), SIN(PI/2.0)
      WRITE(*, 100) EXP(0.0), EXP(1.0), EXP(-1.0)
      WRITE(*, 100) EXP(5.0), LOG(1.0), ALOG(EXP(2.5))
      WRITE(*, 100) LOG(1.95), LOG10(1000.0), ALOG10(0.01)
      WRITE(*, 100) ATAN(0.0), ATAN(1.0), ATAN(-3.5)
      WRITE(*, 100) ATAN2(1.0, 1.0), ATAN2(1.0, -1.0), ATAN2(-1.0, -1.0)
      WRITE(*, 100) ATAN2(2.0, 0.0), ATAN2(-2.0, 0.0), LOG(NEG1)
  100 FORMAT(3F12.6)
      END
"""
    out = _run_fortran_on_65816(tmp_path, "TMATH", fortran_src)
    vals = _extract_float_triples(out)

    pi = 3.1415927
    expected = [
        0.0, 1.0, 0.0,
        math.sin(pi / 6.0), math.cos(pi / 3.0), math.tan(pi / 4.0),
        math.sin(-1.2), math.cos(-1.2), math.sin(20.0),
        1.0, -1.0, 1.0,
        1.0, math.exp(1.0), math.exp(-1.0),
        math.exp(5.0), 0.0, 2.5,
        math.log(1.95), 3.0, -2.0,
        0.0, math.atan(1.0), math.atan(-3.5),
        math.atan2(1.0, 1.0), math.atan2(1.0, -1.0), math.atan2(-1.0, -1.0),
        math.pi / 2.0, -math.pi / 2.0, math.nan,
    ]
    assert len(vals) == len(expected), f"Expected {len(expected)} floats, got {len(vals)} in:\n{out}"
    for idx, (got, exp) in enumerate(zip(vals, expected)):
        if math.isnan(exp):
            assert math.isnan(got), f"Mismatch at item {idx}: got {got}, expected NaN\nOutput:\n{out}"
        else:
            tol = max(2e-5, abs(exp) * 2e-5)
            assert abs(got - exp) <= tol, f"Mismatch at item {idx}: got {got}, expected {exp:.6f}\nOutput:\n{out}"


def test_math_edge_cases_and_precision_on_65816(tmp_path: Path) -> None:
    """Stress-test div-by-zero, underflow/overflow, domain guards, and high-sensitivity regions."""
    fortran_src = """\
      PROGRAM MEDGE
      REAL PI, Z, NEG1, NEG4, NEG5, TINY, BIG, OVF
      DATA PI /3.1415927/, Z /0.0/, NEG1 /-1.0/, NEG4 /-4.0/
      DATA NEG5 /-5.0/, TINY /1.0E-20/, BIG /1.0E12/, OVF /89.0/
C     1) Division by zero (runtime Z=0.0) must not hang/crash
      WRITE(*, 110) 1.0 / Z, -1.0 / Z, 0.0 / Z
C     2) Underflow to zero & overflow saturation
      WRITE(*, 100) EXP(-89.0), EXP(-100.0), TINY * TINY
      WRITE(*, 110) EXP(OVF), SQRT(1.0E-12), SQRT(BIG)
C     3) Domain guards for SQRT, LOG, LOG10, ATAN2
      WRITE(*, 100) SQRT(Z), SQRT(NEG4), LOG(Z)
      WRITE(*, 100) LOG10(Z), LOG10(NEG5), ATAN2(Z, Z)
      WRITE(*, 100) ATAN2(Z, NEG1), SQRT(2.0)**2, EXP(1.0E-4) - 1.0
C     4) Small-argument precision (near 0)
      WRITE(*, 100) SIN(1.0E-4), TAN(1.0E-4), ATAN(1.0E-4)
C     5) LOG mantissa-fold boundary (sqrt(2), 1.9999, 0.5001, 1.0001)
      WRITE(*, 100) LOG(1.4142135), LOG(1.9999), LOG(0.5001)
C     6) Trig zeros, near-pole TAN(1.57), and multi-turn Cody-Waite (100 rad)
      WRITE(*, 100) COS(PI / 2.0), SIN(PI), SIN(100.0)
      WRITE(*, 100) COS(100.0), TAN(1.57), LOG(1.0001)
C     7) ATAN segment boundaries (tan(pi/12), 1.0001, 1000.0)
      WRITE(*, 100) ATAN(0.267949), ATAN(1.0001), ATAN(1000.0)
  100 FORMAT(3F12.6)
  110 FORMAT(3E14.6)
      END
"""
    out = _run_fortran_on_65816(tmp_path, "MEDGE", fortran_src)
    vals = _extract_float_triples(out)
    assert len(vals) == 33, f"Expected 33 floats (11 lines x 3), got {len(vals)} in:\n{out}"

    # 1) Div by zero: rt_fdiv returns +/-Inf for +/-1/0 and qNaN for 0/0 without hanging/crashing
    assert vals[0] > 1.0e30 and vals[1] < -1.0e30 and math.isnan(vals[2]), f"Div-by-zero unexpected: {vals[0:3]}"

    # 2) Underflow to 0.0 and overflow saturation (> 1e30) + SQRT extremes
    assert vals[3] == 0.0 and vals[4] == 0.0 and vals[5] == 0.0, f"Underflow failed: {vals[3:6]}"
    assert vals[6] > 1.0e30, f"EXP(89.0) overflow saturation failed: {vals[6]}"
    assert abs(vals[7] - 1.0e-6) <= 2e-11, f"SQRT(1e-12) inaccurate: {vals[7]}"
    assert abs(vals[8] - 1.0e6) <= 2.0, f"SQRT(1e12) inaccurate: {vals[8]}"

    # 3) Domain guards (IEEE-754: sqrt(<0)->NaN, log(0)->-Inf, log10(0)->-Inf, log10(<0)->NaN)
    assert vals[9] == 0.0 and math.isnan(vals[10]) and math.isinf(vals[11]) and vals[11] < 0, f"SQRT/LOG guards failed: {vals[9:12]}"
    assert math.isinf(vals[12]) and vals[12] < 0 and math.isnan(vals[13]) and vals[14] == 0.0, f"LOG10/ATAN2(0,0) guards failed: {vals[12:15]}"
    assert abs(vals[15] - math.pi) <= 2e-5, f"ATAN2(0,-1) failed: {vals[15]}"
    assert abs(vals[16] - 2.0) <= 2e-5, f"SQRT(2)**2 failed: {vals[16]}"
    assert abs(vals[17] - (math.exp(1e-4) - 1.0)) <= 2e-5, f"EXP(1e-4)-1 failed: {vals[17]}"

    # 4) Small-argument precision
    for idx, exp in [(18, math.sin(1e-4)), (19, math.tan(1e-4)), (20, math.atan(1e-4))]:
        assert abs(vals[idx] - exp) <= 2e-6, f"Small-arg idx={idx}: got {vals[idx]}, exp {exp}"

    # 5) LOG mantissa-fold boundaries
    for idx, exp in [(21, math.log(1.4142135)), (22, math.log(1.9999)), (23, math.log(0.5001))]:
        assert abs(vals[idx] - exp) <= 2e-5, f"LOG boundary idx={idx}: got {vals[idx]}, exp {exp}"

    # 6) Trig zeros, multi-turn (100 rad), near-pole TAN(1.57), LOG(1.0001)
    assert abs(vals[24] - 0.0) <= 2e-5, f"COS(PI/2) inaccurate: {vals[24]}"
    assert abs(vals[25] - 0.0) <= 2e-5, f"SIN(PI) inaccurate: {vals[25]}"
    assert abs(vals[26] - math.sin(100.0)) <= 5e-5, f"SIN(100.0) inaccurate: {vals[26]} vs {math.sin(100.0)}"
    assert abs(vals[27] - math.cos(100.0)) <= 5e-5, f"COS(100.0) inaccurate: {vals[27]} vs {math.cos(100.0)}"
    assert abs(vals[28] - math.tan(1.57)) <= 0.15, f"TAN(1.57) near-pole inaccurate: {vals[28]} vs {math.tan(1.57)}"
    assert abs(vals[29] - math.log(1.0001)) <= 2e-5, f"LOG(1.0001) inaccurate: {vals[29]}"

    # 7) ATAN segment boundaries & large argument
    for idx, exp in [(30, math.atan(0.267949)), (31, math.atan(1.0001)), (32, math.atan(1000.0))]:
        assert abs(vals[idx] - exp) <= 2e-5, f"ATAN boundary idx={idx}: got {vals[idx]}, exp {exp}"


def test_native_fort_pgz_byte_identical_transcendental_codegen(tmp_path: Path) -> None:
    """Host fort_host and native 65C816 FORT.PGZ must emit byte-identical .PGZ binaries."""
    fort = _ensure_fort_host()
    _ensure_fort_pgz()
    if not FORT_PGZ.is_file():
        pytest.skip("FORT.PGZ not built")

    src = tmp_path / "PARITY.FOR"
    host_pgz = tmp_path / "PARITY.PGZ"
    src.write_text(
        "      PROGRAM PARITY\n"
        "      REAL X\n"
        "      X = SIN(0.5) + COS(0.5) + TAN(0.2) + EXP(1.0) + LOG(2.0)\n"
        "      X = X + ALOG10(10.0) + ATAN(0.5) + ATAN2(1.0, 2.0)\n"
        "      WRITE(*, 10) X\n"
        "   10 FORMAT(F10.5)\n"
        "      END\n",
        encoding="ascii",
    )
    subprocess.run([str(fort), str(src), str(host_pgz)], check=True)

    sd_img = prepare_clean_sd(tmp_path, "parity.img")
    write_fat16_root_file(sd_img, b"FORT    PGZ", FORT_PGZ.read_bytes())
    write_fat16_root_file(sd_img, b"PARITY  FOR", src.read_bytes())

    with AIM65TestHarness.from_rom_dir(str(DEFAULT_ROM_DIR), sd_image=str(sd_img)) as aim65:
        aim65.boot()
        aim65.send(">")
        aim65.expect("SD>", max_steps=3_000_000)
        aim65.send("RUN FORT PARITY.FOR\r")
        out = aim65.expect("SD>", max_steps=80_000_000)
    assert "WROTE PARITY.PGZ" in out, f"Native FORT.PGZ failed:\n{out}"

    native_bytes = read_fat16_root_file(sd_img, b"PARITY  PGZ")
    assert native_bytes == host_pgz.read_bytes(), "Host vs native FORT.PGZ binary mismatch!"
