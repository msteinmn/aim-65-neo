"""Step B tests: Ew.d, Lw, nH Hollerith, Tn/TLn/TRn tabbing, and internal file I/O (host + native parity)."""

from pathlib import Path
import subprocess

from conftest import AIM65TestHarness, DEFAULT_ROM_DIR
from fortran_sd_helpers import prepare_clean_sd, write_fat16_root_file

FORT_HOST = Path(__file__).resolve().parents[1] / "build" / "fort_host"
FORT_PGZ = Path(__file__).resolve().parents[1] / "build" / "cmd" / "FORT.PGZ"


def test_step_b_internal_write_literal_rejected(tmp_path: Path):
    bad_src = (
        "      PROGRAM BADI\n"
        "      WRITE('CONST', '(I4)') 42\n"
        "      END\n"
    )
    f1 = tmp_path / "BADI.FOR"
    f1.write_text(bad_src, encoding="ascii")
    r1 = subprocess.run([str(FORT_HOST), str(f1), str(tmp_path / "BADI.PGZ")],
                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True)
    assert r1.returncode != 0
    assert "CHARACTER variable" in r1.stdout


def test_step_b_format_and_internal_io_parity(tmp_path: Path):
    src = (
        "      PROGRAM STEPB\n"
        "      REAL A, B, C, X1, X2\n"
        "      INTEGER N, K1, K2\n"
        "      LOGICAL L1, L2, R1, R2\n"
        "      CHARACTER*32 BUF\n"
        "      CHARACTER*16 INP\n"
        "      A = 123.45\n"
        "      B = -0.00456\n"
        "      C = 0.0\n"
        "      L1 = .TRUE.\n"
        "      L2 = .FALSE.\n"
        "      WRITE(*, 100) A, B, C\n"
        "  100 FORMAT(3HE= ,E11.4,1X,E11.3,1X,E10.3)\n"
        "      WRITE(*, '(3HL= ,L3,L3)') L1, L2\n"
        "      WRITE(*, '(T8,''B'',T2,''A'',TR2,''C'',TL2,''D'')')\n"
        "      WRITE(BUF, '(I4,1X,E11.4,1X,L2,1X,L2)') 42, -12.5, L1, L2\n"
        "      WRITE(*, '(''BUF=['',A22,'']'')') BUF\n"
        "      READ(BUF, '(I4,1X,E11.4,1X,L2,1X,L2)') N, X1, R1, R2\n"
        "      INP = '0011223344556677'\n"
        "      READ(INP, '(T5,I2,TR2,I2,TL6,I2)') K1, K2, N\n"
        "      READ('  0.250E+02', '(E11.3)') X2\n"
        "      WRITE(*, '(''RD='',I3,1X,F6.2,1X,L2,L2)') N, X1, R1, R2\n"
        "      WRITE(*, '(''TAB='',2I4,1X,F6.2)') K1, K2, X2\n"
        "      END\n"
    )
    fsrc = tmp_path / "STEPB.FOR"
    hpgz = tmp_path / "STEPBH.PGZ"
    fsrc.write_text(src, encoding="ascii")
    subprocess.run([str(FORT_HOST), str(fsrc), str(hpgz)], check=True)

    expected = [
        "E=  0.1235E+03  -0.456E-02  0.000E+00",
        "L=   T  F",
        " A DC  B",
        "BUF=[  42 -0.1250E+02  T  F]",
        "RD= 22 -12.50  T F",
        "TAB=  22  44  25.00",
    ]

    sd_h = prepare_clean_sd(tmp_path, "stepb_h.img")
    write_fat16_root_file(sd_h, b"STEPBH  PGZ", hpgz.read_bytes())
    with AIM65TestHarness.from_rom_dir(str(DEFAULT_ROM_DIR), sd_image=str(sd_h)) as aim65:
        aim65.boot()
        aim65.send(">")
        aim65.expect("SD>", max_steps=3_000_000)
        aim65.send("RUN STEPBH\r")
        out_h = aim65.expect("SD>", max_steps=20_000_000)
    for ln in expected:
        assert ln in out_h, f"Missing {ln!r} in host output:\n{out_h}"

    sd_n = prepare_clean_sd(tmp_path, "stepb_n.img")
    write_fat16_root_file(sd_n, b"FORT    PGZ", FORT_PGZ.read_bytes())
    write_fat16_root_file(sd_n, b"STEPB   FOR", src.replace("\n", "\r\n").encode("ascii"))
    with AIM65TestHarness.from_rom_dir(str(DEFAULT_ROM_DIR), sd_image=str(sd_n)) as aim65:
        aim65.boot()
        aim65.send(">")
        aim65.expect("SD>", max_steps=3_000_000)
        aim65.send("RUN FORT STEPB.FOR STEPBN.PGZ\r")
        out_c = aim65.expect("SD>", max_steps=160_000_000)
        assert "WROTE STEPBN.PGZ" in out_c, f"Native compile failed:\n{out_c}"
        aim65.send("RUN STEPBN\r")
        out_n = aim65.expect("SD>", max_steps=20_000_000)
    for ln in expected:
        assert ln in out_n, f"Missing {ln!r} in native output:\n{out_n}"
