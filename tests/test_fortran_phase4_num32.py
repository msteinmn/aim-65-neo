"""Phase 4C tests: INTEGER*4, IEEE-754 REAL*4, mixed-mode math, intrinsics, and Fw.d FORMAT."""

from pathlib import Path
import subprocess
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from conftest import AIM65TestHarness, DEFAULT_ROM_DIR
from fortran_sd_helpers import prepare_clean_sd, write_fat16_root_file

REPO_ROOT = Path(__file__).resolve().parent.parent
FORT_HOST = REPO_ROOT / "build" / "fort_host"
FORT_PGZ = REPO_ROOT / "build" / "cmd" / "FORT.PGZ"


def _compile_and_run(tmp_path: Path, src_text: str, stdin_lines=None) -> str:
    src_file = tmp_path / "prog.for"
    pgz_file = tmp_path / "PROG.PGZ"
    src_file.write_text(src_text)

    res = subprocess.run([str(FORT_HOST), str(src_file), str(pgz_file)],
                         capture_output=True, text=True)
    assert res.returncode == 0, f"fort_host failed:\n{res.stdout}\n{res.stderr}"

    sd_img = prepare_clean_sd(tmp_path)
    write_fat16_root_file(sd_img, b"PROG    PGZ", pgz_file.read_bytes())

    with AIM65TestHarness.from_rom_dir(str(DEFAULT_ROM_DIR), sd_image=str(sd_img)) as aim:
        aim.boot()
        aim.send(">")
        aim.expect("SD>", max_steps=5_000_000)
        aim.send("RUN PROG.PGZ\r")
        if stdin_lines:
            for ln in stdin_lines:
                aim.send(ln + "\r")
        out = aim.expect("SD>", max_steps=10_000_000)
    return out


def test_integer4_arithmetic_and_io(tmp_path: Path) -> None:
    src = """\
      PROGRAM I4DEMO
      INTEGER*4 A, B, C, D, E
      DATA A, B /100000, -25000/
      C = A + B
      D = A * 300
      E = D / 7
      PRINT *, A, B
      PRINT *, C, D, E
      WRITE (*, 100) D, B
 100  FORMAT('D=', I10, ' B=', I8)
      END
"""
    out = _compile_and_run(tmp_path, src)
    assert "100000" in out
    assert "-25000" in out
    assert "75000" in out
    assert "30000000" in out
    assert "4285714" in out
    assert "D=  30000000 B=  -25000" in out


def test_real4_arithmetic_intrinsics_and_format(tmp_path: Path) -> None:
    src = """\
      PROGRAM R4DEMO
      REAL X, Y, Z, R
      PARAMETER (PI = 3.14159)
      INTEGER I
      DATA X /2.5/
      Y = 4.0
      Z = (X + Y) * 2.0 - 1.5
      R = SQRT(16.0) + ABS(-3.25)
      I = INT(PI)
      WRITE (*, 10) Z, R, PI
  10  FORMAT(F6.2, ',', F6.2, ',', F6.3)
      PRINT *, I, IFIX(9.9), REAL(7) / 2.0
      IF (Z .GT. 11.0 .AND. R .EQ. 7.25) PRINT *, 'CMP_OK'
      END
"""
    out = _compile_and_run(tmp_path, src)
    assert " 11.50,  7.25, 3.142" in out
    assert "3" in out and "9" in out and "3.5000" in out
    assert "CMP_OK" in out


def test_real4_and_int4_read(tmp_path: Path) -> None:
    src = """\
      PROGRAM R4READ
      INTEGER*4 N
      REAL V, W
      READ *, N, V
      READ (*, 20) W
  20  FORMAT(F8.2)
      WRITE (*, 30) N + 1, V * 2.0, W
  30  FORMAT(I8, 1X, F7.2, 1X, F6.2)
      END
"""
    out = _compile_and_run(tmp_path, src, stdin_lines=["123456 3.5", "   12.75"])
    assert "  123457    7.00  12.75" in out
