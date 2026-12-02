"""Phase 4A tests: ANSI F77 COMMON blocks, DATA initialization, Implied-DO, and BLOCK DATA."""

from pathlib import Path
import subprocess
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from conftest import AIM65TestHarness, DEFAULT_ROM_DIR
from fortran_sd_helpers import (
    parse_pgz_records,
    prepare_clean_sd,
    read_fat16_root_file,
    write_fat16_root_file,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
FORT_HOST = REPO_ROOT / "build" / "fort_host"
FORT_PGZ = REPO_ROOT / "build" / "cmd" / "FORT.PGZ"


def _ensure_fort_host() -> Path:
    if not FORT_HOST.is_file():
        subprocess.run(
            ["make", "-C", str(REPO_ROOT / "src" / "cmd" / "fort"), "host"],
            check=True,
        )
    return FORT_HOST


def _compile_host(src_path: Path, out_pgz: Path) -> bytes:
    fort = _ensure_fort_host()
    res = subprocess.run(
        [str(fort), str(src_path), str(out_pgz)],
        capture_output=True,
        text=True,
    )
    assert res.returncode == 0, f"Host compile failed:\n{res.stdout}\n{res.stderr}"
    data = out_pgz.read_bytes()
    segs, entry = parse_pgz_records(data)
    assert len(segs) == 1 and segs[0][0] == 0x020000 and entry == 0x020000
    return data


def _expect_sema_or_syntax_fail(tmp_path: Path, name: str, code: str, expected_tag: str = "[SEMANTIC]") -> None:
    fort = _ensure_fort_host()
    src = tmp_path / name
    src.write_text(code)
    res = subprocess.run([str(fort), "-c", str(src)], capture_output=True, text=True)
    assert res.returncode != 0, f"Expected failure for {name}, but succeeded:\n{res.stdout}"
    assert expected_tag in res.stdout, f"Expected {expected_tag} in:\n{res.stdout}"


def test_phase4a_common_and_data_semantic_diagnostics(tmp_path: Path) -> None:
    """Validate ANSI F77 semantic error checks for COMMON, DATA, and BLOCK DATA."""
    # 1. Dummy argument in COMMON
    _expect_sema_or_syntax_fail(
        tmp_path, "dummy_in_common.for",
        "      PROGRAM M\n"
        "      CALL S(1)\n"
        "      END\n"
        "      SUBROUTINE S(X)\n"
        "      INTEGER X\n"
        "      COMMON /B/ X\n"
        "      END\n",
    )

    # 2. Duplicate variable in COMMON
    _expect_sema_or_syntax_fail(
        tmp_path, "dup_common_var.for",
        "      PROGRAM M\n"
        "      INTEGER A\n"
        "      COMMON /B1/ A\n"
        "      COMMON /B2/ A\n"
        "      END\n",
    )

    # 3. Excess constants in DATA
    _expect_sema_or_syntax_fail(
        tmp_path, "excess_data.for",
        "      PROGRAM M\n"
        "      INTEGER A(2)\n"
        "      DATA A / 1, 2, 3 /\n"
        "      END\n",
    )

    # 4. Insufficient constants in DATA
    _expect_sema_or_syntax_fail(
        tmp_path, "short_data.for",
        "      PROGRAM M\n"
        "      INTEGER A(4)\n"
        "      DATA A / 2*5, 9 /\n"
        "      END\n",
    )

    # 5. Type mismatch in DATA (INTEGER initialized with .TRUE.)
    _expect_sema_or_syntax_fail(
        tmp_path, "type_mismatch_data.for",
        "      PROGRAM M\n"
        "      INTEGER K\n"
        "      DATA K / .TRUE. /\n"
        "      END\n",
    )

    # 6. Out-of-bounds subscript in DATA
    _expect_sema_or_syntax_fail(
        tmp_path, "oob_data.for",
        "      PROGRAM M\n"
        "      INTEGER A(-2:2)\n"
        "      DATA A(3) / 10 /\n"
        "      END\n",
    )

    # 7. Duplicate overlapping DATA initialization
    _expect_sema_or_syntax_fail(
        tmp_path, "dup_init_data.for",
        "      PROGRAM M\n"
        "      INTEGER A(3)\n"
        "      DATA A / 1, 2, 3 /\n"
        "      DATA A(2) / 99 /\n"
        "      END\n",
    )

    # 8. Executable statement inside BLOCK DATA
    _expect_sema_or_syntax_fail(
        tmp_path, "exec_in_bd.for",
        "      PROGRAM M\n"
        "      END\n"
        "      BLOCK DATA BD1\n"
        "      INTEGER X\n"
        "      COMMON /C1/ X\n"
        "      X = 5\n"
        "      END\n",
    )


def test_phase4a_common_blocks_and_block_data_on_aim65_neo(tmp_path: Path) -> None:
    """Verify blank COMMON, named COMMON (growing in later unit + split COMMON), and BLOCK DATA."""
    src = tmp_path / "comdat.for"
    src.write_text(
        "      PROGRAM COMDAT\n"
        "      INTEGER A, B, BLANK1, RES\n"
        "      INTEGER BUMP\n"
        "C     Unit 1 declares /STATE/ with 2 ints; Unit 2 declares 4 ints!\n"
        "      COMMON /STATE/ A, B\n"
        "      COMMON BLANK1\n"
        "      BLANK1 = 7\n"
        "      CALL WORK(5)\n"
        "      RES = BUMP(3)\n"
        "      PRINT *, 'COM:', A, B, BLANK1, RES\n"
        "      END\n"
        "\n"
        "      SUBROUTINE WORK(DELTA)\n"
        "      INTEGER DELTA, X, Y, Z, W, BK1, BK2\n"
        "C     Split COMMON /STATE/ across two statements in same unit\n"
        "      COMMON /STATE/ X, Y\n"
        "      COMMON /STATE/ Z(2)\n"
        "      COMMON // BK1, BK2\n"
        "      W = Z(1) + Z(2)\n"
        "      X = X + DELTA + W\n"
        "      Y = Y - DELTA\n"
        "      BK2 = BK1 * 3\n"
        "      BK1 = BK2 + 1\n"
        "      RETURN\n"
        "      END\n"
        "\n"
        "      INTEGER FUNCTION BUMP(K)\n"
        "      INTEGER K, P, Q\n"
        "      DIMENSION ARR(2)\n"
        "      INTEGER ARR\n"
        "      COMMON /STATE/ P, Q, ARR\n"
        "      P = P + K\n"
        "      BUMP = P + Q + ARR(2)\n"
        "      RETURN\n"
        "      END\n"
        "\n"
        "      BLOCK DATA INITST\n"
        "      INTEGER S1, S2, S3(2)\n"
        "      COMMON /STATE/ S1, S2, S3\n"
        "      DATA S1, S2 / 10, 25 /, S3 / 100, 200 /\n"
        "      END\n"
    )

    pgz = _compile_host(src, tmp_path / "COMDAT.PGZ")
    sd_img = prepare_clean_sd(tmp_path, "p4_comdat.img")
    write_fat16_root_file(sd_img, b"COMDAT  PGZ", pgz)

    with AIM65TestHarness.from_rom_dir(str(DEFAULT_ROM_DIR), sd_image=str(sd_img)) as aim65:
        aim65.boot()
        aim65.send(">")
        aim65.expect("SD>", max_steps=2_000_000)
        aim65.send("RUN COMDAT\r")
        out = aim65.expect("SD>", max_steps=30_000_000)
        # S1=10, S2=25, S3=(100,200) -> WORK(5): W=300, X=10+5+300=315, Y=25-5=20,
        # BK2=21, BK1=22 -> BUMP(3): P=315+3=318, BUMP=318+20+200=538
        assert "COM: 318 20 22 538" in out, f"Unexpected output:\n{out}"


def test_phase4a_data_repeats_implied_do_and_self_hosted_fort(tmp_path: Path) -> None:
    """Verify DATA repeats, negative bounds, nested implied-DO, exec-part DATA, and native FORT.PGZ."""
    src = tmp_path / "datimp.for"
    src.write_text(
        "      PROGRAM DATIMP\n"
        "      INTEGER NREP\n"
        "      PARAMETER (NREP = 3)\n"
        "      INTEGER IV, ARR(-1:2), MAT(2, 3), I, J, ISUM, MSUM\n"
        "      LOGICAL FLAGS(4)\n"
        "      DATA IV / -42 /, FLAGS / 2*.TRUE., .FALSE., .TRUE. /\n"
        "      DATA ARR / NREP*10, -5 /\n"
        "      DATA ((MAT(I, J), I = 1, 2), J = 1, 3) / 1, 2, 3*10, 99 /\n"
        "\n"
        "      ISUM = IV\n"
        "C     DATA statement legally placed among executable statements (ANSI F77 8.1)\n"
        "      DO 10 I = -1, 2\n"
        "         ISUM = ISUM + ARR(I)\n"
        "   10 CONTINUE\n"
        "\n"
        "      MSUM = 0\n"
        "      DO 20 J = 1, 3\n"
        "         DO 20 I = 1, 2\n"
        "            MSUM = MSUM + MAT(I, J)\n"
        "   20 CONTINUE\n"
        "\n"
        "      PRINT *, 'DAT:', ISUM, MSUM, MAT(1,2), MAT(2,3),\n"
        "     +         FLAGS(2), FLAGS(3)\n"
        "      END\n"
    )

    host_pgz = _compile_host(src, tmp_path / "HOST_DATIMP.PGZ")
    assert FORT_PGZ.is_file(), "build/cmd/FORT.PGZ missing (run 'make')"

    sd_img = prepare_clean_sd(tmp_path, "p4_selfhost.img")
    write_fat16_root_file(sd_img, b"FORT    PGZ", FORT_PGZ.read_bytes())
    write_fat16_root_file(sd_img, b"DATIMP  FOR", src.read_bytes())

    with AIM65TestHarness.from_rom_dir(str(DEFAULT_ROM_DIR), sd_image=str(sd_img)) as aim65:
        aim65.boot()
        aim65.send(">")
        aim65.expect("SD>", max_steps=2_000_000)

        # Compile natively on AIM-65 NEO via FORT.PGZ
        aim65.send("RUN FORT DATIMP.FOR\r")
        out_c = aim65.expect("SD>", max_steps=100_000_000)
        assert "WROTE DATIMP.PGZ" in out_c, f"Self-hosted FORT failed:\n{out_c}"

        # Execute the natively compiled binary
        aim65.send("RUN DATIMP\r")
        out_r = aim65.expect("SD>", max_steps=30_000_000)
        # ISUM = -42 + (10+10+10-5) = -17
        # MAT = [(1,1)=1, (2,1)=2, (1,2)=10, (2,2)=10, (1,3)=10, (2,3)=99] -> MSUM = 132
        assert "DAT: -17 132 10 99 T F" in out_r, f"Unexpected output:\n{out_r}"

    native_pgz = read_fat16_root_file(sd_img, b"DATIMP  PGZ")
    assert native_pgz == host_pgz, "Native FORT.PGZ output differs from host cross-compiler"
