"""Isolated 65C816 execution and binary-size tests for FOR-NEO dead-runtime stripping."""

from pathlib import Path
from typing import Tuple
import subprocess
import pytest

from conftest import AIM65TestHarness, DEFAULT_ROM_DIR
from fortran_sd_helpers import prepare_clean_sd, write_fat16_root_file

REPO_ROOT = Path(__file__).resolve().parents[1]
FORT_HOST = REPO_ROOT / "build" / "fort_host"


def _fort_sources_mtime() -> float:
    fort_dir = REPO_ROOT / "src" / "cmd" / "fort"
    return max(p.stat().st_mtime for p in list(fort_dir.glob("*.c")) + list(fort_dir.glob("*.h")))


def _ensure_fort_host() -> Path:
    if not FORT_HOST.is_file() or FORT_HOST.stat().st_mtime < _fort_sources_mtime():
        subprocess.run(["make", "-C", str(REPO_ROOT / "src" / "cmd" / "fort"), "host"], check=True)
    return FORT_HOST


def _compile_and_run(tmp_path: Path, stem: str, fortran_src: str) -> Tuple[str, int]:
    fort = _ensure_fort_host()
    src = tmp_path / f"{stem}.FOR"
    pgz = tmp_path / f"{stem}.PGZ"
    src.write_text(fortran_src, encoding="ascii")

    res = subprocess.run([str(fort), str(src), str(pgz)], capture_output=True, text=True)
    assert res.returncode == 0, f"fort_host failed on {stem}.FOR:\n{res.stdout}\n{res.stderr}"
    pgz_bytes = pgz.read_bytes()

    sd_img = prepare_clean_sd(tmp_path, f"{stem.lower()}.img")
    write_fat16_root_file(sd_img, (stem.ljust(8) + "PGZ").encode("ascii"), pgz_bytes)

    with AIM65TestHarness.from_rom_dir(str(DEFAULT_ROM_DIR), sd_image=str(sd_img)) as aim65:
        aim65.boot()
        aim65.send(">")
        aim65.expect("SD>", max_steps=3_000_000)
        aim65.send(f"RUN {stem}\r")
        out = aim65.expect("SD>", max_steps=25_000_000)
    return out, len(pgz_bytes)


def test_strip_int16_only_zero_num32(tmp_path: Path) -> None:
    """used_mask == 0: pure INTEGER*2 program runs with zero 32-bit/FP runtime."""
    src = """      PROGRAM I16ONL
      INTEGER*2 A, B, C
      A = 123
      B = 456
      C = A + B
      PRINT *, C
      END
"""
    out, _ = _compile_and_run(tmp_path, "I16ONL", src)
    assert "579" in out


def test_strip_int32_io_pulls_int32_math_transitively(tmp_path: Path) -> None:
    """N32_INT_IO alone must transitively pull N32_INT_MATH (divmod32/mul32/neg32)."""
    src = """      PROGRAM I32IO
      CHARACTER*8 S
      INTEGER*4 N
      S = ' -123456'
      READ(S, '(I8)') N
      WRITE(*, '(I8)') N
      END
"""
    out, _ = _compile_and_run(tmp_path, "I32IO", src)
    assert "-123456" in out


def test_strip_f32_read_without_f32_print(tmp_path: Path) -> None:
    """N32_F32_READ alone must work without emitting N32_F32_PRINT."""
    src = """      PROGRAM F32RD
      CHARACTER*8 S
      REAL X
      INTEGER*2 K
      S = '   12.34'
      READ(S, '(F8.2)') X
      K = INT(X * 100.0 + 0.5)
      PRINT *, K
      END
"""
    out, _ = _compile_and_run(tmp_path, "F32RD", src)
    assert "1234" in out


def test_strip_f32_print_without_f32_read(tmp_path: Path) -> None:
    """N32_F32_PRINT alone must work without emitting N32_F32_READ or transcendentals."""
    src = """      PROGRAM F32PR
      REAL X
      X = 3.25
      WRITE(*, '(F6.2)') X
      END
"""
    out, _ = _compile_and_run(tmp_path, "F32PR", src)
    assert "3.25" in out


def test_strip_f32_sqrt_and_pow_isolated(tmp_path: Path) -> None:
    """N32_F32_SQRT alone (SQRT and REAL**INT) without transcendentals or F32_PRINT."""
    src = """      PROGRAM F32SQ
      INTEGER*2 A, B
      A = INT(SQRT(2.0) * 1000.0)
      B = INT((1.5 ** 2) * 100.0 + 0.5)
      PRINT *, A, B
      END
"""
    out, _ = _compile_and_run(tmp_path, "F32SQ", src)
    assert "1414" in out and "225" in out


def test_strip_f32_trig_isolated(tmp_path: Path) -> None:
    """N32_F32_TRIG alone (SIN/COS/TAN) without EXP/LOG/ATAN/F32_PRINT."""
    src = """      PROGRAM F32TR
      INTEGER*2 S, C, T
      S = INT(SIN(0.5) * 1000.0 + 0.5)
      C = INT(COS(0.5) * 1000.0 + 0.5)
      T = INT(TAN(0.5) * 1000.0 + 0.5)
      PRINT *, S, C, T
      END
"""
    out, _ = _compile_and_run(tmp_path, "F32TR", src)
    assert "479" in out and "878" in out and "546" in out


def test_strip_f32_exp_isolated(tmp_path: Path) -> None:
    """N32_F32_EXP alone without TRIG/LOG/ATAN/F32_PRINT."""
    src = """      PROGRAM F32EX
      INTEGER*2 E
      E = INT(EXP(1.0) * 1000.0 + 0.5)
      PRINT *, E
      END
"""
    out, _ = _compile_and_run(tmp_path, "F32EX", src)
    assert "2718" in out


def test_strip_f32_log_isolated(tmp_path: Path) -> None:
    """N32_F32_LOG alone (LOG and LOG10) without TRIG/EXP/ATAN/F32_PRINT."""
    src = """      PROGRAM F32LG
      INTEGER*2 A, B
      A = INT(LOG(2.7182818) * 1000.0 + 0.5)
      B = INT(LOG10(100.0) * 1000.0 + 0.5)
      PRINT *, A, B
      END
"""
    out, _ = _compile_and_run(tmp_path, "F32LG", src)
    assert "1000" in out and "2000" in out


def test_strip_f32_atan_isolated(tmp_path: Path) -> None:
    """N32_F32_ATAN alone (ATAN and ATAN2) without TRIG/EXP/LOG/F32_PRINT."""
    src = """      PROGRAM F32AT
      INTEGER*2 A, B
      A = INT(ATAN(1.0) * 1000.0 + 0.5)
      B = INT(ATAN2(1.0, 1.0) * 1000.0 + 0.5)
      PRINT *, A, B
      END
"""
    out, _ = _compile_and_run(tmp_path, "F32AT", src)
    assert "785" in out


def test_strip_binary_size_ordering(tmp_path: Path) -> None:
    """Verify dead-runtime stripping measurably reduces PGZ size."""
    fort = _ensure_fort_host()
    cases = {
        "SZ_I16": """      PROGRAM SZI16
      INTEGER*2 A
      A = 42
      PRINT *, A
      END
""",
        "SZ_EXP": """      PROGRAM SZEXP
      INTEGER*2 A
      A = INT(EXP(1.0) * 100.0)
      PRINT *, A
      END
""",
        "SZ_ALL": """      PROGRAM SZALL
      REAL X
      X = SIN(0.5) + EXP(0.5) + LOG(2.0) + ATAN(1.0) + SQRT(2.0)
      WRITE(*, '(F8.4)') X
      END
""",
    }
    sizes = {}
    for stem, src in cases.items():
        f_src = tmp_path / f"{stem}.FOR"
        f_pgz = tmp_path / f"{stem}.PGZ"
        f_src.write_text(src, encoding="ascii")
        res = subprocess.run([str(fort), "--standalone", str(f_src), str(f_pgz)], capture_output=True, text=True)
        assert res.returncode == 0, res.stdout + res.stderr
        sizes[stem] = f_pgz.stat().st_size

    assert sizes["SZ_I16"] < sizes["SZ_EXP"] < sizes["SZ_ALL"], f"Unexpected PGZ sizes: {sizes}"
    assert sizes["SZ_ALL"] - sizes["SZ_I16"] > 2000, f"Expected >2 KB savings, got: {sizes}"


def test_strip_char_ops_without_fmt_io(tmp_path: Path) -> None:
    """RT_BASE_CHAR_OPS works via list-directed PRINT * without emitting RT_BASE_FMT_IO."""
    src = """\
      PROGRAM CHROPS
      CHARACTER*8 A, B
      INTEGER*2 POS
      A = 'HELLO'
      B = 'HELLO'
      POS = INDEX(A, 'LL')
      IF (A .EQ. B) THEN
        PRINT *, POS
      END IF
      END
"""
    out, _ = _compile_and_run(tmp_path, "CHROPS", src)
    assert "3" in out


def test_strip_char_data_init_pulls_char_ops(tmp_path: Path) -> None:
    """CHARACTER DATA statement initialization must pull RT_BASE_CHAR_OPS before emission."""
    src = """\
      PROGRAM CHRDAT
      CHARACTER*6 MSG
      DATA MSG /'OKAY'/
      PRINT *, MSG
      END
"""
    out, _ = _compile_and_run(tmp_path, "CHRDAT", src)
    assert "OKAY" in out


def test_strip_fmt_io_tabs_and_internal_file(tmp_path: Path) -> None:
    """RT_BASE_FMT_IO handles tabs + internal file I/O and pulls RT_BASE_CHAR_OPS."""
    src = """\
      PROGRAM FMTINT
      CHARACTER*16 BUF
      INTEGER*2 V
      WRITE(BUF, '(I5)') 42
      READ(BUF, '(I5)') V
      WRITE(*, '(T5,I4)') V + 8
      END
"""
    out, _ = _compile_and_run(tmp_path, "FMTINT", src)
    assert "50" in out
