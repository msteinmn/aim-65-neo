"""Phase 5B-1 compliance tests for F77 READ / WRITE control information lists."""

import subprocess
from pathlib import Path
import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
FORT_HOST = REPO_ROOT / "build" / "fort_host"


def run_check(src: str) -> subprocess.CompletedProcess:
    assert FORT_HOST.is_file(), "build/fort_host missing (run 'make -C src/cmd/fort')"
    return subprocess.run(
        [str(FORT_HOST), "-c", "/dev/stdin"],
        input=src,
        text=True,
        capture_output=True,
        check=False,
    )


def test_rw_cilist_valid_forms():
    src = """      PROGRAM TRW
      INTEGER IU, IOS, X, ARR(4)
      PARAMETER (CFMT = '(I6)')
      CHARACTER*8 CFMT
      IU = 10
      WRITE(10, *) X
      WRITE(IU + 1, '(I5)') X
      WRITE(UNIT=IU, FMT=100, IOSTAT=IOS, ERR=90) X
      WRITE(FMT=CFMT, UNIT=10, IOSTAT=ARR(2)) X
      WRITE(*, *) X
      WRITE(6, 100) X
      READ(10, *, END=80, ERR=90, IOSTAT=IOS) X
      READ(UNIT=IU, FMT=100, END=80) X
      READ(*, *, END=80) X
      READ(5, *) X
      READ *, X
  100 FORMAT(I5)
   80 CONTINUE
   90 CONTINUE
      END
"""
    r = run_check(src)
    assert r.returncode == 0, f"Expected OK, got rc={r.returncode}\n{r.stdout}\n{r.stderr}"


def test_console_write_still_compiles_to_pgz(tmp_path):
    """Ensure legacy console READ/WRITE(*|5|6, ...) codegen path is untouched."""
    fsrc = tmp_path / "CONS.FOR"
    fpgz = tmp_path / "CONS.PGZ"
    fsrc.write_text(
        "      PROGRAM CONS\n"
        "      INTEGER X\n"
        "      X = 42\n"
        "      WRITE(*, '(I4)') X\n"
        "      WRITE(6, *) X\n"
        "      END\n",
        encoding="utf-8",
    )
    r = subprocess.run(
        [str(FORT_HOST), str(fsrc), str(fpgz)],
        text=True,
        capture_output=True,
        check=False,
    )
    assert r.returncode == 0, f"Console codegen failed:\n{r.stdout}\n{r.stderr}"
    assert fpgz.is_file() and fpgz.stat().st_size > 0


def test_file_write_codegen_emits_pgz(tmp_path):
    """Verify WRITE(10, *) now compiles cleanly to a .PGZ in Phase 5B-3."""
    fsrc = tmp_path / "FW.FOR"
    fpgz = tmp_path / "FW.PGZ"
    fsrc.write_text(
        "      PROGRAM FW\n"
        "      WRITE(10, *) 123\n"
        "      END\n",
        encoding="utf-8",
    )
    r = subprocess.run(
        [str(FORT_HOST), str(fsrc), str(fpgz)],
        text=True,
        capture_output=True,
        check=False,
    )
    assert r.returncode == 0, f"Expected OK:\n{r.stdout}\n{r.stderr}"
    assert fpgz.is_file() and fpgz.read_bytes().startswith(b"Z")


@pytest.mark.parametrize("name,src,expected_substr", [
    (
        "empty_cilist",
        "      PROGRAM E0\n      WRITE() 1\n      END\n",
        "requires a UNIT specifier",
    ),
    (
        "write_with_end",
        "      PROGRAM E1\n      WRITE(10, *, END=90) 1\n   90 CONTINUE\n      END\n",
        "END= specifier is only allowed in READ",
    ),
    (
        "missing_unit",
        "      PROGRAM E2\n      WRITE(FMT=*) 1\n      END\n",
        "requires a UNIT specifier",
    ),
    (
        "missing_fmt_unformatted",
        "      PROGRAM E3\n      WRITE(10) 1\n      END\n",
        "Unformatted WRITE",
    ),
    (
        "positional_fmt_after_keyword_unit",
        "      PROGRAM E4\n      WRITE(UNIT=10, *) 1\n      END\n",
        "Expected 'KEY=value'",
    ),
    (
        "end_format_label",
        "      PROGRAM E5\n      INTEGER X\n      READ(10, *, END=100) X\n  100 FORMAT(I5)\n      END\n",
        "FORMAT label",
    ),
    (
        "undefined_end_label",
        "      PROGRAM E5B\n      INTEGER X\n      READ(10, *, END=999) X\n      END\n",
        "999",
    ),
    (
        "unresolved_fmt_label_in_file_rw",
        "      PROGRAM E5C\n      INTEGER X\n   50 CONTINUE\n      WRITE(10, 50) X\n      END\n",
        "not a FORMAT statement",
    ),
    (
        "rec_unsupported",
        "      PROGRAM E6\n      INTEGER X\n      READ(10, *, REC=1) X\n      END\n",
        "REC=",
    ),
    (
        "internal_file_char_literal_write_rejected",
        "      PROGRAM E7\n      WRITE('CONST', '(I5)') 1\n      END\n",
        "Internal file WRITE unit must be a CHARACTER variable",
    ),
    (
        "real_unit_rejected",
        "      PROGRAM E7B\n      REAL U\n      WRITE(U, *) 1\n      END\n",
        "UNIT specifier must be INTEGER",
    ),
    (
        "negative_unit_in_write",
        "      PROGRAM E7C\n      WRITE(-3, *) 1\n      END\n",
        "UNIT number in WRITE must be non-negative",
    ),
    (
        "non_integer_iostat",
        "      PROGRAM E8\n      REAL R\n      WRITE(10, *, IOSTAT=R) 1\n      END\n",
        "IOSTAT= specifier must be an INTEGER",
    ),
])
def test_rw_cilist_diagnostics(name, src, expected_substr):
    r = run_check(src)
    combined = r.stdout + r.stderr
    assert r.returncode != 0, f"{name}: expected failure, got rc=0"
    assert expected_substr in combined, f"{name}: expected {expected_substr!r} in:\n{combined}"
