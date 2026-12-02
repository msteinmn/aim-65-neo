"""Phase 5B-3 tests for OPEN, CLOSE, and file-unit READ/WRITE codegen & 65C816 execution."""

from pathlib import Path
import subprocess
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from conftest import AIM65TestHarness, DEFAULT_ROM_DIR
from fortran_sd_helpers import (
    prepare_clean_sd,
    read_fat16_root_file,
    write_fat16_root_file,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
FORT_HOST = REPO_ROOT / "build" / "fort_host"
FORT_PGZ = REPO_ROOT / "build" / "cmd" / "FORT.PGZ"


def compile_to_pgz(src: str, tmp_path: Path, name: str = "PROG"):
    assert FORT_HOST.is_file(), "build/fort_host missing (run 'make -C src/cmd/fort')"
    fsrc = tmp_path / f"{name}.FOR"
    fpgz = tmp_path / f"{name}.PGZ"
    fsrc.write_text(src, encoding="utf-8")
    proc = subprocess.run(
        [str(FORT_HOST), str(fsrc), str(fpgz)],
        text=True,
        capture_output=True,
        check=False,
    )
    return proc, fpgz


def test_open_close_read_write_pgz_generation(tmp_path):
    src = (
        "      PROGRAM FIO\n"
        "      INTEGER IOS, A, B, ARR(4)\n"
        "      INTEGER*4 IOS4, U4\n"
        "      U4 = 10\n"
        "      OPEN(U4, FILE='DATA.TXT', STATUS='NEW', IOSTAT=IOS4, ERR=90)\n"
        "      A = 42\n"
        "      WRITE(10, '(I5)', IOSTAT=ARR(2), ERR=90) A\n"
        "      CLOSE(10, IOSTAT=IOS, ERR=90)\n"
        "      OPEN(0, FILE='DATA.TXT', STATUS='OLD', IOSTAT=IOS, ERR=90)\n"
        "      READ(0, '(I5)', END=80, ERR=90, IOSTAT=IOS) B\n"
        "   80 CONTINUE\n"
        "      CLOSE(0, STATUS='DELETE')\n"
        "      STOP\n"
        "   90 CONTINUE\n"
        "      STOP\n"
        "      END\n"
    )
    proc, fpgz = compile_to_pgz(src, tmp_path, "FIO")
    assert proc.returncode == 0, f"Codegen failed:\n{proc.stdout}\n{proc.stderr}"
    assert fpgz.is_file() and fpgz.stat().st_size > 64
    assert fpgz.read_bytes().startswith(b"Z")


def test_two_simultaneous_units_and_list_directed_io(tmp_path):
    src = (
        "      PROGRAM TWO\n"
        "      INTEGER X, Y, IOS\n"
        "      OPEN(10, FILE='IN.TXT', STATUS='OLD', IOSTAT=IOS)\n"
        "      OPEN(20, FILE='OUT.TXT', STATUS='NEW', IOSTAT=IOS)\n"
        "   10 READ(10, *, END=20, IOSTAT=IOS) X\n"
        "      Y = X * 2\n"
        "      WRITE(20, *, IOSTAT=IOS) Y\n"
        "      GOTO 10\n"
        "   20 CONTINUE\n"
        "      CLOSE(10)\n"
        "      CLOSE(20)\n"
        "      END\n"
    )
    proc, fpgz = compile_to_pgz(src, tmp_path, "TWO")
    assert proc.returncode == 0, f"Codegen failed:\n{proc.stdout}\n{proc.stderr}"
    assert fpgz.is_file() and fpgz.read_bytes().startswith(b"Z")


def test_sd_dos_formatted_roundtrip_eof_err_delete_and_native_parity(tmp_path):
    """Compile with both fort_host and native FORT.PGZ, then run full SD-DOS file I/O lifecycle."""
    assert FORT_PGZ.is_file(), "build/cmd/FORT.PGZ missing (run 'make -C src/cmd ../../build/cmd/FORT.PGZ')"

    src = (
        "      PROGRAM FIORT\n"
        "      INTEGER IOS, V, SUM, CNT, EOK, DOK, COK\n"
        "      SUM = 0\n"
        "      CNT = 0\n"
        "      EOK = 0\n"
        "      DOK = 0\n"
        "      COK = 0\n"
        "      CLOSE(99, IOSTAT=IOS)\n"
        "      IF (IOS .EQ. 0) COK = 1\n"
        "      OPEN(10, FILE='NOFILE.TXT', STATUS='OLD', ERR=15, IOSTAT=IOS)\n"
        "      GOTO 18\n"
        "   15 IF (IOS .GT. 0) EOK = 1\n"
        "   18 CONTINUE\n"
        "      OPEN(10, FILE='DATA.TXT', STATUS='NEW', IOSTAT=IOS)\n"
        "      WRITE(10, '(I5)', IOSTAT=IOS) 11\n"
        "      WRITE(10, '(I5)', IOSTAT=IOS) 22\n"
        "      WRITE(10, '(I5)', IOSTAT=IOS) 33\n"
        "      CLOSE(10, IOSTAT=IOS)\n"
        "      OPEN(10, FILE='DATA.TXT', STATUS='OLD', IOSTAT=IOS)\n"
        "   20 READ(10, '(I5)', END=30, IOSTAT=IOS) V\n"
        "      CNT = CNT + 1\n"
        "      SUM = SUM + V\n"
        "      GOTO 20\n"
        "   30 CONTINUE\n"
        "      WRITE(*, '(''READ='',I2,1X,I3,1X,I3)') CNT, SUM, IOS\n"
        "      CLOSE(10, STATUS='DELETE', IOSTAT=IOS)\n"
        "      OPEN(10, FILE='DATA.TXT', STATUS='OLD', ERR=40, IOSTAT=IOS)\n"
        "      GOTO 45\n"
        "   40 IF (IOS .GT. 0) DOK = 1\n"
        "   45 CONTINUE\n"
        "      WRITE(*, '(''FLAGS='',I1,1X,I1,1X,I1)') COK, EOK, DOK\n"
        "      END\n"
    )

    proc, host_pgz_path = compile_to_pgz(src, tmp_path, "FIORT")
    assert proc.returncode == 0, f"fort_host failed:\n{proc.stdout}\n{proc.stderr}"
    host_pgz = host_pgz_path.read_bytes()

    sd_img = prepare_clean_sd(tmp_path, "p5_fiort.img")
    write_fat16_root_file(sd_img, b"FORT    PGZ", FORT_PGZ.read_bytes())
    write_fat16_root_file(sd_img, b"FIORT   FOR", src.encode("ascii"))

    with AIM65TestHarness.from_rom_dir(str(DEFAULT_ROM_DIR), sd_image=str(sd_img)) as aim65:
        aim65.boot()
        aim65.send(">")
        aim65.expect("SD>", max_steps=2_000_000)

        aim65.send("RUN FORT FIORT.FOR\r")
        out_c = aim65.expect("SD>", max_steps=120_000_000)
        assert "WROTE FIORT.PGZ" in out_c, f"Self-hosted FORT failed:\n{out_c}"

        aim65.send("RUN FIORT\r")
        out_r = aim65.expect("SD>", max_steps=40_000_000)
        assert "READ= 3  66  -1" in out_r, f"Unexpected READ/EOF output:\n{out_r}"
        assert "FLAGS=1 1 1" in out_r, f"Unexpected CLOSE/ERR/DELETE flags:\n{out_r}"

    native_pgz = read_fat16_root_file(sd_img, b"FIORT   PGZ")
    assert native_pgz == host_pgz, "Native FORT.PGZ output differs from host cross-compiler"

    with pytest.raises(AssertionError):
        read_fat16_root_file(sd_img, b"DATA    TXT")


def test_sd_dos_two_simultaneous_units_filter(tmp_path):
    """Run two simultaneously open SD-DOS units (slot 0 IN + slot 1 OUT) with list-directed READ."""
    src = (
        "      PROGRAM TWOFIL\n"
        "      INTEGER X, Y, CNT, IOS\n"
        "      CNT = 0\n"
        "      OPEN(10, FILE='IN.TXT', STATUS='OLD', IOSTAT=IOS)\n"
        "      OPEN(20, FILE='OUT.TXT', STATUS='NEW', IOSTAT=IOS)\n"
        "   10 READ(10, *, END=20, IOSTAT=IOS) X\n"
        "      Y = X * 2\n"
        "      WRITE(20, '(I5)', IOSTAT=IOS) Y\n"
        "      CNT = CNT + 1\n"
        "      GOTO 10\n"
        "   20 CONTINUE\n"
        "      CLOSE(10)\n"
        "      CLOSE(20)\n"
        "      WRITE(*, '(''DONE='',I2,1X,I3)') CNT, IOS\n"
        "      END\n"
    )

    proc, host_pgz_path = compile_to_pgz(src, tmp_path, "TWOFIL")
    assert proc.returncode == 0, f"fort_host failed:\n{proc.stdout}\n{proc.stderr}"

    sd_img = prepare_clean_sd(tmp_path, "p5_twofil.img")
    write_fat16_root_file(sd_img, b"TWOFIL  PGZ", host_pgz_path.read_bytes())
    write_fat16_root_file(sd_img, b"IN      TXT", b"10\r\n25\r\n-5\r\n")

    with AIM65TestHarness.from_rom_dir(str(DEFAULT_ROM_DIR), sd_image=str(sd_img)) as aim65:
        aim65.boot()
        aim65.send(">")
        aim65.expect("SD>", max_steps=2_000_000)

        aim65.send("RUN TWOFIL\r")
        out_r = aim65.expect("SD>", max_steps=40_000_000)
        assert "DONE= 3  -1" in out_r, f"Unexpected two-unit filter output:\n{out_r}"

    out_txt = read_fat16_root_file(sd_img, b"OUT     TXT").decode("ascii", errors="replace")
    lines = [ln.strip() for ln in out_txt.replace("\r", "").splitlines() if ln.strip()]
    assert lines == ["20", "50", "-10"], f"Unexpected OUT.TXT contents: {out_txt!r}"
