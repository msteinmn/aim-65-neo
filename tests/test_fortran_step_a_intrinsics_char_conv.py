"""Step A tests: ANSI F77 intrinsics, character ops, and numeric conversions (host + native parity)."""

from pathlib import Path
import subprocess

from conftest import AIM65TestHarness, DEFAULT_ROM_DIR
from fortran_sd_helpers import prepare_clean_sd, write_fat16_root_file

FORT_HOST = Path(__file__).resolve().parents[1] / "build" / "fort_host"
FORT_PGZ = Path(__file__).resolve().parents[1] / "build" / "cmd" / "FORT.PGZ"


def test_step_a_f77_intrinsic_type_diagnostics(tmp_path: Path):
    # Specific AMIN1 must reject INTEGER arguments per ANSI F77 Table 5
    bad_amin1 = (
        "      PROGRAM BADA\n"
        "      REAL R\n"
        "      R = AMIN1(1, 2)\n"
        "      END\n"
    )
    f1 = tmp_path / "BADA.FOR"
    f1.write_text(bad_amin1, encoding="ascii")
    r1 = subprocess.run([str(FORT_HOST), str(f1), str(tmp_path / "BADA.PGZ")],
                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True)
    assert r1.returncode != 0
    assert "requires REAL arguments" in r1.stdout

    # Generic MAX must reject mixed INTEGER / REAL arguments per ANSI F77 Table 5
    bad_mix = (
        "      PROGRAM BADM\n"
        "      REAL R\n"
        "      R = MAX(1, 2.0)\n"
        "      END\n"
    )
    f2 = tmp_path / "BADM.FOR"
    f2.write_text(bad_mix, encoding="ascii")
    r2 = subprocess.run([str(FORT_HOST), str(f2), str(tmp_path / "BADM.PGZ")],
                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True)
    assert r2.returncode != 0
    assert "same type" in r2.stdout


def test_step_a_intrinsics_char_and_conversions_parity(tmp_path: Path):
    src = (
        "      PROGRAM STEPA\n"
        "      REAL X, Y, Z, RMIN, RMAX, RSGN, RSGN0, RDIM, RDIM0, REQ, RCV\n"
        "      INTEGER N1, N2, N3, K1, K2, K3, K4, G1, G2, G3, G4\n"
        "      CHARACTER*12 S1, S2, S3\n"
        "      X = -3.75\n"
        "      Y = 2.25\n"
        "      Z = SQRT(16.0) + ABS(X)\n"
        "      N1 = NINT(X)\n"
        "      N2 = NINT(2.5)\n"
        "      N3 = NINT(-2.5)\n"
        "      RMIN = AMIN1(X, Y, -1.5)\n"
        "      RMAX = AMAX1(X, Y, 5.5)\n"
        "      REQ = AMAX1(5.0, 5.0)\n"
        "      RSGN = SIGN(4.0, X)\n"
        "      RSGN0 = SIGN(-4.0, 0.0)\n"
        "      RDIM = DIM(7.0, 2.5)\n"
        "      RDIM0 = DIM(2.0, 5.0)\n"
        "      RCV = MAX(3, 7) + NINT(1.6) + 0.5\n"
        "      K1 = MOD(17, 5)\n"
        "      K2 = MIN0(12, 4, 9)\n"
        "      K3 = MAX0(12, 4, 9)\n"
        "      K4 = ISIGN(6, -2)\n"
        "      G1 = MIN(12, 4, 9)\n"
        "      G2 = MAX(12, 4, 9)\n"
        "      G3 = SIGN(6, -2)\n"
        "      G4 = DIM(9, 4)\n"
        "      S1 = 'AIM-' // '65'\n"
        "      S2 = S1(1:6) // 'NEO'\n"
        "      S3 = 'AIM-65NEO'\n"
        "      WRITE(*, '(''N='',3I3,1X,''K='',4I3)') N1, N2, N3, K1, K2, K3, K4\n"
        "      WRITE(*, '(''G='',4I3,1X,''C='',F5.2)') G1, G2, G3, G4, RCV\n"
        "      WRITE(*, '(''R='',4F6.2)') Z, RMIN, RMAX, RDIM\n"
        "      WRITE(*, '(''E='',4F6.2)') RSGN, RSGN0, RDIM0, REQ\n"
        "      IF (S2 .EQ. S3 .AND. 'ABC' .LT. 'ABD') THEN\n"
        "        WRITE(*, '(''STR='',A10)') S2\n"
        "      END IF\n"
        "      END\n"
    )
    fsrc = tmp_path / "STEPA.FOR"
    hpgz = tmp_path / "STEPAH.PGZ"
    fsrc.write_text(src, encoding="ascii")
    subprocess.run([str(FORT_HOST), str(fsrc), str(hpgz)], check=True)

    expected = [
        "N= -4  3 -3 K=  2  4 12 -6",
        "G=  4 12 -6  5 C= 9.50",
        "R=  7.75 -3.75  5.50  4.50",
        "E= -4.00  4.00  0.00  5.00",
        "STR=AIM-65NEO",
    ]

    sd_h = prepare_clean_sd(tmp_path, "stepa_h.img")
    write_fat16_root_file(sd_h, b"STEPAH  PGZ", hpgz.read_bytes())
    with AIM65TestHarness.from_rom_dir(str(DEFAULT_ROM_DIR), sd_image=str(sd_h)) as aim65:
        aim65.boot()
        aim65.send(">")
        aim65.expect("SD>", max_steps=3_000_000)
        aim65.send("RUN STEPAH\r")
        out_h = aim65.expect("SD>", max_steps=20_000_000)
    for ln in expected:
        assert ln in out_h, f"Missing {ln!r} in host output:\n{out_h}"

    sd_n = prepare_clean_sd(tmp_path, "stepa_n.img")
    write_fat16_root_file(sd_n, b"FORT    PGZ", FORT_PGZ.read_bytes())
    write_fat16_root_file(sd_n, b"STEPA   FOR", src.replace("\n", "\r\n").encode("ascii"))
    with AIM65TestHarness.from_rom_dir(str(DEFAULT_ROM_DIR), sd_image=str(sd_n)) as aim65:
        aim65.boot()
        aim65.send(">")
        aim65.expect("SD>", max_steps=3_000_000)
        aim65.send("RUN FORT STEPA.FOR STEPAN.PGZ\r")
        out_c = aim65.expect("SD>", max_steps=160_000_000)
        assert "WROTE STEPAN.PGZ" in out_c, f"Native compile failed:\n{out_c}"
        aim65.send("RUN STEPAN\r")
        out_n = aim65.expect("SD>", max_steps=20_000_000)
    for ln in expected:
        assert ln in out_n, f"Missing {ln!r} in native output:\n{out_n}"
