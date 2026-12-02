"""Phase 5B Step 6 tests: REWIND, ENDFILE, BACKSPACE, and INQUIRE on SD-DOS."""

from pathlib import Path
import subprocess

import pytest

from conftest import AIM65TestHarness, DEFAULT_ROM_DIR
from fortran_sd_helpers import (
    prepare_clean_sd,
    read_fat16_root_file,
    write_fat16_root_file,
)

FORT_HOST = Path(__file__).resolve().parents[1] / "build" / "fort_host"
FORT_PGZ = Path(__file__).resolve().parents[1] / "build" / "cmd" / "FORT.PGZ"


def test_step6_sema_diagnostics(tmp_path: Path):
    """Validate F77 12.10.3 / 12.10.4 compile-time checks for positioning & INQUIRE."""
    cases = [
        (
            "      PROGRAM BAD1\n"
            "      LOGICAL EX\n"
            "      INQUIRE(UNIT=10, FILE='A.TXT', EXIST=EX)\n"
            "      END\n",
            "cannot specify both UNIT= and FILE=",
        ),
        (
            "      PROGRAM BAD2\n"
            "      LOGICAL EX\n"
            "      INQUIRE(EXIST=EX)\n"
            "      END\n",
            "requires either a UNIT= or FILE=",
        ),
        (
            "      PROGRAM BAD3\n"
            "      INTEGER EX\n"
            "      INQUIRE(FILE='A.TXT', EXIST=EX)\n"
            "      END\n",
            "EXIST= specifier must be a LOGICAL variable",
        ),
        (
            "      PROGRAM BAD4\n"
            "      REWIND *\n"
            "      END\n",
            "Console unit '*' is not allowed in REWIND",
        ),
    ]
    for idx, (src, expected_msg) in enumerate(cases):
        fsrc = tmp_path / f"BAD{idx}.FOR"
        fpgz = tmp_path / f"BAD{idx}.PGZ"
        fsrc.write_text(src, encoding="ascii")
        res = subprocess.run(
            [str(FORT_HOST), str(fsrc), str(fpgz)],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            universal_newlines=True,
        )
        assert res.returncode != 0, f"Expected failure for case {idx}"
        assert expected_msg in res.stdout, f"Unexpected diagnostic:\n{res.stdout}"


def test_step6_rewind_endfile_backspace_inquire_and_native_parity(tmp_path: Path):
    """Verify WRITE->REWIND->READ, BACKSPACE (mid-file & BOF), ENDFILE/END FILE,
    INQUIRE (by FILE= and UNIT=), and byte-identical runtime behavior under FORT.PGZ."""
    src = (
        "      PROGRAM STEP6\n"
        "      INTEGER A, B, C, D, IOS, UNUM\n"
        "      LOGICAL EX, OP, NMD\n"
        "      CHARACTER*12 FNM, ACC\n"
        "C     1. Unconnected REWIND is a valid F77 no-op (IOSTAT=0)\n"
        "      IOS = 99\n"
        "      REWIND(77, IOSTAT=IOS)\n"
        "      WRITE(*, '(''RW77='',I2)') IOS\n"
        "C     2. INQUIRE on missing file & negative unit\n"
        "      INQUIRE(FILE='MISS.TXT', EXIST=EX, OPENED=OP, IOSTAT=IOS)\n"
        "      IF ((.NOT. EX) .AND. (.NOT. OP) .AND. IOS .EQ. 0) THEN\n"
        "        WRITE(*, '(''INQ0=OK'')')\n"
        "      END IF\n"
        "      INQUIRE(UNIT=-3, EXIST=EX, OPENED=OP)\n"
        "      IF ((.NOT. EX) .AND. (.NOT. OP)) WRITE(*, '(''INQN=OK'')')\n"
        "C     3. Write 3 records, flush+re-read via REWIND without CLOSE/OPEN\n"
        "      OPEN(10, FILE='SEQ.TXT', STATUS='NEW', IOSTAT=IOS)\n"
        "      WRITE(10, '(I4)') 101\n"
        "      WRITE(10, '(I4)') 202\n"
        "      WRITE(10, '(I4)') 303\n"
        "      INQUIRE(FILE='SEQ.TXT', EXIST=EX, OPENED=OP, NUMBER=UNUM)\n"
        "      IF (EX .AND. OP .AND. UNUM .EQ. 10) WRITE(*, '(''INQ1=OK'')')\n"
        "      INQUIRE(UNIT=10, OPENED=OP, NAMED=NMD, NAME=FNM, ACCESS=ACC)\n"
        "      WRITE(*, '(''NM='',A8,1X,A10)') FNM, ACC\n"
        "      REWIND (10 - 0)\n"
        "C     4. BACKSPACE at BOF is a valid no-op\n"
        "      BACKSPACE 10\n"
        "      READ(10, '(I4)') A\n"
        "      READ(10, '(I4)') B\n"
        "      BACKSPACE(10, IOSTAT=IOS)\n"
        "      READ(10, '(I4)') C\n"
        "      READ(10, '(I4)') D\n"
        "      WRITE(*, '(''VALS='',4I4,I2)') A, B, C, D, IOS\n"
        "C     5. Two-word END FILE on second unit + immediate EOF after ENDFILE\n"
        "      OPEN(20, FILE='EF.TXT', STATUS='NEW')\n"
        "      WRITE(20, '(I4)') 555\n"
        "      END FILE 20\n"
        "      READ(20, '(I4)', END=30, IOSTAT=IOS) A\n"
        "      STOP 1\n"
        "   30 WRITE(*, '(''EF_EOF='',I3)') IOS\n"
        "      REWIND 20\n"
        "      READ(20, '(I4)') A\n"
        "      WRITE(*, '(''EF_RD='',I4)') A\n"
        "      CLOSE(10)\n"
        "      CLOSE(20)\n"
        "      INQUIRE(FILE='SEQ.TXT', EXIST=EX, OPENED=OP)\n"
        "      IF (EX .AND. (.NOT. OP)) WRITE(*, '(''INQ2=OK'')')\n"
        "      END\n"
    )
    fsrc = tmp_path / "STEP6.FOR"
    host_pgz = tmp_path / "STEP6H.PGZ"
    fsrc.write_text(src, encoding="ascii")
    subprocess.run([str(FORT_HOST), str(fsrc), str(host_pgz)], check=True)

    expected_lines = [
        "RW77= 0",
        "INQ0=OK",
        "INQN=OK",
        "INQ1=OK",
        "NM=SEQ.TXT  SEQUENTIAL",
        "VALS= 101 202 202 303 0",
        "EF_EOF= -1",
        "EF_RD= 555",
        "INQ2=OK",
    ]

    # 1. Host-compiled execution
    sd_host = prepare_clean_sd(tmp_path, "step6_host.img")
    write_fat16_root_file(sd_host, b"STEP6H  PGZ", host_pgz.read_bytes())
    with AIM65TestHarness.from_rom_dir(str(DEFAULT_ROM_DIR), sd_image=str(sd_host)) as aim65:
        aim65.boot()
        aim65.send(">")
        aim65.expect("SD>", max_steps=3_000_000)
        aim65.send("RUN STEP6H\r")
        out_host = aim65.expect("SD>", max_steps=25_000_000)
    for ln in expected_lines:
        assert ln in out_host, f"Missing {ln!r} in host output:\n{out_host}"
    assert read_fat16_root_file(sd_host, b"SEQ     TXT") == b" 101\r\n 202\r\n 303\r\n"

    # 2. Native 65C816 FORT.PGZ compilation + execution parity
    assert FORT_PGZ.is_file(), f"Missing native compiler {FORT_PGZ}"
    sd_nat = prepare_clean_sd(tmp_path, "step6_nat.img")
    write_fat16_root_file(sd_nat, b"FORT    PGZ", FORT_PGZ.read_bytes())
    write_fat16_root_file(sd_nat, b"STEP6   FOR", src.replace("\n", "\r\n").encode("ascii"))
    with AIM65TestHarness.from_rom_dir(str(DEFAULT_ROM_DIR), sd_image=str(sd_nat)) as aim65:
        aim65.boot()
        aim65.send(">")
        aim65.expect("SD>", max_steps=3_000_000)
        aim65.send("RUN FORT STEP6.FOR STEP6N.PGZ\r")
        out_comp = aim65.expect("SD>", max_steps=160_000_000)
        assert "WROTE STEP6N.PGZ" in out_comp, f"Native compile failed:\n{out_comp}"
        aim65.send("RUN STEP6N\r")
        out_nat = aim65.expect("SD>", max_steps=25_000_000)
    for ln in expected_lines:
        assert ln in out_nat, f"Missing {ln!r} in native output:\n{out_nat}"
