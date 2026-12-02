"""Phase 4B tests: ANSI F77 CHARACTER*N strings and core FORMAT (I, Iw.m, A, Aw, nX, /, r(...))."""

from pathlib import Path
import subprocess
import sys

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


def _expect_fail(tmp_path: Path, name: str, code: str, expected_tag: str = "[SEMANTIC]") -> None:
    fort = _ensure_fort_host()
    src = tmp_path / name
    src.write_text(code)
    res = subprocess.run([str(fort), "-c", str(src)], capture_output=True, text=True)
    assert res.returncode != 0, f"Expected failure for {name}, got OK:\n{res.stdout}"
    assert expected_tag in res.stdout, f"Expected {expected_tag} in:\n{res.stdout}"


def test_phase4b_character_and_format_diagnostics(tmp_path: Path) -> None:
    """Validate ANSI F77 compile-time diagnostics for CHARACTER*N and FORMAT."""
    _expect_fail(
        tmp_path, "char_zero_len.for",
        "      PROGRAM M\n"
        "      CHARACTER*0 S\n"
        "      END\n",
    )
    _expect_fail(
        tmp_path, "assumed_non_dummy.for",
        "      PROGRAM M\n"
        "      CHARACTER*(*) S\n"
        "      END\n",
    )
    _expect_fail(
        tmp_path, "char_arith.for",
        "      PROGRAM M\n"
        "      CHARACTER*4 A\n"
        "      INTEGER K\n"
        "      A = 'TEST'\n"
        "      K = A + 1\n"
        "      END\n",
    )
    _expect_fail(
        tmp_path, "bad_substr.for",
        "      PROGRAM M\n"
        "      CHARACTER*4 A\n"
        "      A(3:2) = 'X'\n"
        "      END\n",
    )
    _expect_fail(
        tmp_path, "goto_format.for",
        "      PROGRAM M\n"
        "      GOTO 100\n"
        "  100 FORMAT(I4)\n"
        "      END\n",
    )
    _expect_fail(
        tmp_path, "unlabeled_format.for",
        "      PROGRAM M\n"
        "      FORMAT(I4)\n"
        "      END\n",
    )


def test_phase4b_character_ops_dummy_assumed_and_char_fn_on_aim65_neo(tmp_path: Path) -> None:
    """Verify CHARACTER*N, *(*) dummy args, CHAR FUNCTION, //, substrings, DATA, COMMON, intrinsics."""
    src = tmp_path / "chartst.for"
    src.write_text(
        "      PROGRAM CHRTST\n"
        "      CHARACTER*6 PFX\n"
        "      PARAMETER (PFX = 'AIM-65')\n"
        "      CHARACTER*8 S1, S2, WORDS(2)\n"
        "      CHARACTER*16 FULL\n"
        "      CHARACTER*4 TAGFN\n"
        "      INTEGER L1, L2, POS, IC\n"
        "      COMMON /CBLK/ WORDS\n"
        "      DATA WORDS / 'NEO', 'FORTRAN77' /\n"
        "      S1 = 'HELLO'\n"
        "      S2 = 'HELLO   '\n"
        "      FULL = PFX // ' ' // WORDS(1)(1:3) // '!'\n"
        "      L1 = LEN(FULL)\n"
        "      CALL MEAS(WORDS(2), L2)\n"
        "      POS = INDEX(FULL, 'NEO')\n"
        "      IC = ICHAR(CHAR(65))\n"
        "      IF (S1 .EQ. S2 .AND. 'ABC' .LT. 'ABD') THEN\n"
        "         PRINT *, '[', FULL, ']', L1, L2, POS, IC, ' ',\n"
        "     +            WORDS(2)(1:4), ' ', TAGFN('77')\n"
        "      ENDIF\n"
        "      S1(2:4) = 'XYZ'\n"
        "      S2 = S1\n"
        "      S2 = S2(2:8)\n"
        "      PRINT *, 'SUB:', S1(1:5), ':', S2(1:4)\n"
        "      END\n"
        "\n"
        "      SUBROUTINE MEAS(STR, N)\n"
        "      CHARACTER*(*) STR\n"
        "      INTEGER N\n"
        "      N = LEN(STR)\n"
        "      RETURN\n"
        "      END\n"
        "\n"
        "      CHARACTER*4 FUNCTION TAGFN(SUF)\n"
        "      CHARACTER*(*) SUF\n"
        "      TAGFN = 'F-' // SUF\n"
        "      RETURN\n"
        "      END\n"
    )

    pgz = _compile_host(src, tmp_path / "CHRTST.PGZ")
    sd_img = prepare_clean_sd(tmp_path, "p4b_char.img")
    write_fat16_root_file(sd_img, b"CHRTST  PGZ", pgz)

    with AIM65TestHarness.from_rom_dir(str(DEFAULT_ROM_DIR), sd_image=str(sd_img)) as aim65:
        aim65.boot()
        aim65.send(">")
        aim65.expect("SD>", max_steps=2_000_000)
        aim65.send("RUN CHRTST\r")
        out = aim65.expect("SD>", max_steps=30_000_000)
        assert "[AIM-65 NEO!     ] 16 8 8 65 FORT F-77" in out, f"Unexpected output:\n{out}"
        assert "SUB:HXYZO:XYZO" in out, f"Unexpected substring output:\n{out}"


def test_phase4b_formatted_io_reversion_and_self_hosted_fort(tmp_path: Path) -> None:
    """Verify FORMAT (Iw, Iw.m, A, Aw, nX, /, repeat groups, * overflow, reversion) & FORT.PGZ."""
    src = tmp_path / "fmttst.for"
    src.write_text(
        "      PROGRAM FMTTST\n"
        "      CHARACTER*6 TAG\n"
        "      INTEGER N1, N2, BIG, ARR(3)\n"
        "      DATA ARR / 5, 12, 99 /\n"
        "      READ (5, 200) TAG, N1, N2\n"
        "  200 FORMAT(A6, 1X, I3, I4)\n"
        "      BIG = 12345\n"
        "      WRITE (6, 100) TAG, N1, N2, BIG\n"
        "  100 FORMAT(1X, 'ITEM=', A, 2X, 2(I4, ','), 'OVF=', I3, /, 2X, 'DONE')\n"
        "      PRINT '(''REV:'', (1X, I3.2))', ARR(1), ARR(2), ARR(3)\n"
        "      END\n"
    )

    host_pgz = _compile_host(src, tmp_path / "HOST_FMTTST.PGZ")
    assert FORT_PGZ.is_file(), "build/cmd/FORT.PGZ missing (run 'make')"

    sd_img = prepare_clean_sd(tmp_path, "p4b_fmt.img")
    write_fat16_root_file(sd_img, b"FORT    PGZ", FORT_PGZ.read_bytes())
    write_fat16_root_file(sd_img, b"FMTTST  FOR", src.read_bytes())

    with AIM65TestHarness.from_rom_dir(str(DEFAULT_ROM_DIR), sd_image=str(sd_img)) as aim65:
        aim65.boot()
        aim65.send(">")
        aim65.expect("SD>", max_steps=2_000_000)

        aim65.send("RUN FORT FMTTST.FOR\r")
        out_c = aim65.expect("SD>", max_steps=120_000_000)
        assert "WROTE FMTTST.PGZ" in out_c, f"Self-hosted FORT failed:\n{out_c}"

        aim65.send("RUN FMTTST\r")
        aim65.send("NODE1   42 -17\r")
        out_r = aim65.expect("SD>", max_steps=30_000_000)
        assert " ITEM=NODE1     42, -17,OVF=***" in out_r, f"Unexpected formatted output:\n{out_r}"
        assert "  DONE" in out_r, f"Missing slash-newline output:\n{out_r}"
        # Reversion: first line prints 'REV:  05', subsequent lines revert to (1X, I3.2) -> '  12' and '  99'
        assert "REV:  05" in out_r and "  12" in out_r and "  99" in out_r, f"Missing reversion output:\n{out_r}"

    native_pgz = read_fat16_root_file(sd_img, b"FMTTST  PGZ")
    assert native_pgz == host_pgz, "Native FORT.PGZ output differs from host cross-compiler"
