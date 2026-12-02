"""Phase 5A compliance tests for FORTRAN 77 OPEN / CLOSE parser and semantics."""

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


def test_open_close_valid_basic():
    src = """      PROGRAM TOPEN
      INTEGER IOS, IU
      CHARACTER*12 FNAME
      FNAME = 'DATA.TXT'
      IU = 10
      OPEN(10, FILE='DATA.TXT', STATUS='UNKNOWN', IOSTAT=IOS, ERR=90)
      CLOSE(UNIT=10, STATUS='KEEP', ERR=90)
      OPEN(UNIT=IU, FILE=FNAME, STATUS='NEW', ACCESS='SEQUENTIAL',
     &     FORM='FORMATTED', BLANK='NULL')
      CLOSE(IU, STATUS='DELETE', IOSTAT=IOS)
      IF (IOS .EQ. 0) CLOSE(10)
   90 CONTINUE
      END
"""
    r = run_check(src)
    assert r.returncode == 0, f"Expected OK, got rc={r.returncode}\n{r.stdout}\n{r.stderr}"


def test_open_close_keyword_order_and_trailing_blanks():
    src = """      PROGRAM TORD
      OPEN(FILE='OUT.DAT', STATUS='old   ', UNIT=7, FORM='formatted ')
      CLOSE(STATUS='keep  ', UNIT=7)
      END
"""
    r = run_check(src)
    assert r.returncode == 0, f"Expected OK, got rc={r.returncode}\n{r.stdout}\n{r.stderr}"


def test_open_close_multi_unit_reset():
    src = """      PROGRAM TMAIN
      CALL SUB1
      OPEN(10, FILE='A.TXT', STATUS='OLD')
      CLOSE(10)
      END
      SUBROUTINE SUB1
      OPEN(11, FILE='B.TXT', STATUS='NEW')
      CLOSE(11, STATUS='KEEP')
      RETURN
      END
"""
    r = run_check(src)
    assert r.returncode == 0, f"Expected OK, got rc={r.returncode}\n{r.stdout}\n{r.stderr}"


@pytest.mark.parametrize("name,src,expected_substr", [
    (
        "console_star_unit_open",
        "      PROGRAM E1\n      OPEN(*, FILE='A.TXT')\n      END\n",
        "Console unit '*'",
    ),
    (
        "console_star_unit_close",
        "      PROGRAM E2\n      CLOSE(*)\n      END\n",
        "Console unit '*'",
    ),
    (
        "missing_unit",
        "      PROGRAM E3\n      OPEN(FILE='A.TXT')\n      END\n",
        "requires a UNIT specifier",
    ),
    (
        "duplicate_unit",
        "      PROGRAM E4\n      OPEN(10, UNIT=10, FILE='A.TXT')\n      END\n",
        "Duplicate UNIT=",
    ),
    (
        "missing_file_on_open",
        "      PROGRAM E5\n      OPEN(10, STATUS='OLD')\n      END\n",
        "requires a FILE= specifier",
    ),
    (
        "scratch_with_file",
        "      PROGRAM E6\n      OPEN(10, FILE='A.TXT', STATUS='SCRATCH')\n      END\n",
        "STATUS='SCRATCH'",
    ),
    (
        "invalid_open_status",
        "      PROGRAM E7\n      OPEN(10, FILE='A.TXT', STATUS='BOGUS')\n      END\n",
        "OPEN STATUS=",
    ),
    (
        "invalid_close_status",
        "      PROGRAM E8\n      CLOSE(10, STATUS='OLD')\n      END\n",
        "CLOSE STATUS=",
    ),
    (
        "non_integer_unit",
        "      PROGRAM E9\n      OPEN('10', FILE='A.TXT')\n      END\n",
        "UNIT specifier must be INTEGER",
    ),
    (
        "non_char_file",
        "      PROGRAM E10\n      OPEN(10, FILE=123)\n      END\n",
        "FILE= specifier must be CHARACTER",
    ),
    (
        "non_integer_iostat",
        "      PROGRAM E11\n      REAL X\n      OPEN(10, FILE='A.TXT', IOSTAT=X)\n      END\n",
        "IOSTAT= specifier must be an INTEGER",
    ),
    (
        "err_format_label",
        "      PROGRAM E12\n      OPEN(10, FILE='A.TXT', ERR=100)\n  100 FORMAT(I5)\n      END\n",
        "FORMAT label",
    ),
    (
        "unsupported_access_direct",
        "      PROGRAM E13\n      OPEN(10, FILE='A.TXT', ACCESS='DIRECT')\n      END\n",
        "ACCESS='SEQUENTIAL'",
    ),
    (
        "unsupported_form_unformatted",
        "      PROGRAM E14\n      OPEN(10, FILE='A.TXT', FORM='UNFORMATTED')\n      END\n",
        "FORM='FORMATTED'",
    ),
    (
        "unsupported_recl",
        "      PROGRAM E15\n      OPEN(10, FILE='A.TXT', RECL=80)\n      END\n",
        "RECL=",
    ),
])
def test_open_close_diagnostics(name, src, expected_substr):
    r = run_check(src)
    combined = r.stdout + r.stderr
    assert r.returncode != 0, f"{name}: expected failure, got rc=0"
    assert expected_substr in combined, f"{name}: expected {expected_substr!r} in:\n{combined}"
