"""Verify all 6 documented Fortran 77 examples on AIM-65 NEO and build/os_sd.img:/EXAMPLES."""

from pathlib import Path
import shutil
import subprocess
import pytest

from conftest import AIM65TestHarness, DEFAULT_ROM_DIR
from fortran_sd_helpers import prepare_clean_sd, write_fat16_root_file, read_fat16_root_file

REPO_ROOT = Path(__file__).resolve().parents[1]
FORT_HOST = REPO_ROOT / "build" / "fort_host"
OS_SD_IMG = REPO_ROOT / "build" / "os_sd.img"
DOCS_EX_DIR = REPO_ROOT / "examples" / "fortran" / "docs"

DOC_EXAMPLES = [
    ("TEMPTB.FOR", ["TEMP CONVERSION TABLE", "-40.0", "233.15", "32.0", "273.15", "212.0", "373.15"]),
    ("GAUSS.FOR", ["GAUSSIAN ELIMINATION 4X4", "X(1) =   1.000", "X(2) =   2.000", "X(3) =  -1.000", "X(4) =   3.000", "OK=T"]),
    ("NUMINT.FOR", ["SIMPSON(0..4)= 84.0000", "X= 2.09455", "SQRT(2)=1.41421", "OK=T"]),
    ("STATS.FOR", ["N= 6 MIN=12.50 MAX=20.00 MEAN=16.00 SDEV=2.811 EX=T"]),
    ("TRIG.FOR", ["SIN(0)=0.0000 COS(0)=1.0000", "SIN(PI/6)=0.5000 COS(PI/3)=0.5000", "SIN^2+COS^2 (1) = 1.0000", "EXP(0)=1.0000 EXP(1)=2.7183", "EXP(-1)=0.3679 EXP(2)=7.3891"]),
    ("BIGFAC.FOR", ["8! =     40320", "10! =   3628800", "12! = 479001600", "SUM3 = 1625625  SQ1= 1625625  MATCH=T"]),
]


def test_doc_examples_compile_and_run_on_aim65_neo(tmp_path: Path) -> None:
    sd_img = prepare_clean_sd(tmp_path, "doc_examples.img")
    for fname, _ in DOC_EXAMPLES:
        src = DOCS_EX_DIR / fname
        assert src.is_file(), f"Missing doc example: {src}"
        stem = src.stem.upper()
        pgz = tmp_path / f"{stem}.PGZ"
        if not FORT_HOST.is_file():
            subprocess.run(["make", "-C", str(REPO_ROOT / "src" / "cmd" / "fort"), "host"], check=True)
        subprocess.run([str(FORT_HOST), str(src), str(pgz)], check=True)
        write_fat16_root_file(sd_img, (stem.ljust(8) + "PGZ").encode("ascii"), pgz.read_bytes())

    with AIM65TestHarness.from_rom_dir(str(DEFAULT_ROM_DIR), sd_image=str(sd_img)) as aim65:
        aim65.boot()
        aim65.send(">")
        aim65.expect("SD>", max_steps=3_000_000)
        for fname, expected in DOC_EXAMPLES:
            stem = Path(fname).stem.upper()
            aim65.send(f"RUN {stem}\r")
            out = aim65.expect("SD>", max_steps=40_000_000)
            for needle in expected:
                assert needle in out, f"[{stem}] Missing {needle!r} in output:\n{out}"

    report_txt = read_fat16_root_file(sd_img, b"REPORT  TXT").decode("ascii", errors="replace")
    assert "N= 6 MIN=12.50 MAX=20.00 MEAN=16.00 SDEV=2.811 EX=T" in report_txt, report_txt


def test_os_sd_examples_directory_staged(tmp_path: Path) -> None:
    if not OS_SD_IMG.is_file():
        pytest.skip("build/os_sd.img not built (run 'make os-sd')")
    sd_img = tmp_path / "os_sd_examples.img"
    shutil.copy2(str(OS_SD_IMG), str(sd_img))
    with AIM65TestHarness.from_rom_dir(str(DEFAULT_ROM_DIR), sd_image=str(sd_img)) as aim65:
        aim65.boot()
        aim65.send(">")
        aim65.expect("SD>", max_steps=3_000_000)
        aim65.send("CD /EXAMPLES\r")
        aim65.expect("SD>", max_steps=5_000_000)
        aim65.send("LS\r")
        ls_out = aim65.expect("SD>", max_steps=10_000_000)
        for fname, _ in DOC_EXAMPLES:
            entry = f"{Path(fname).stem:<8} {Path(fname).suffix.lstrip('.')}"
            assert entry in ls_out, f"Missing {entry!r} in /EXAMPLES:\n{ls_out}"
        aim65.send("FORT BIGFAC.FOR /BIGFAC.PGZ\r")
        c_out = aim65.expect("SD>", max_steps=150_000_000)
        assert "WROTE" in c_out, c_out
        aim65.send("CD /\r")
        aim65.expect("SD>", max_steps=5_000_000)
        aim65.send("RUN BIGFAC\r")
        r_out = aim65.expect("SD>", max_steps=40_000_000)
        assert "12! = 479001600" in r_out, r_out
        assert "SUM3 = 1625625  SQ1= 1625625  MATCH=T" in r_out, r_out
