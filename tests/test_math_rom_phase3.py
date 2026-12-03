"""Phase 3 verification: FOR-NEO using Bank $25 Math_ROM.raw + --standalone parity."""
from __future__ import annotations

import subprocess
from pathlib import Path

from conftest import AIM65TestHarness, DEFAULT_ROM_DIR
from fortran_sd_helpers import (
    prepare_clean_sd,
    read_fat16_root_file,
    write_fat16_root_file,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
FORT_HOST = REPO_ROOT / "build" / "fort_host"
FORT_PGZ = REPO_ROOT / "build" / "cmd" / "FORT.PGZ"

TRIG_BENCH_SRC = """      PROGRAM M3TEST
      REAL X, S, C, E, L, Q, A
      INTEGER*4 N, M
      N = 12345
      M = N * 67
      X = 0.5
      S = SIN(X)
      C = COS(X)
      E = EXP(1.0)
      L = LOG(2.7182818)
      Q = SQRT(2.0)
      A = ATAN(1.0)
      WRITE(*, '(I8)') M
      WRITE(*, '(F7.4,1X,F7.4)') S, C
      WRITE(*, '(F7.4,1X,F7.4)') E, L
      WRITE(*, '(F7.4,1X,F7.4)') Q, A
      END
"""


def _run_pgz(tmp_path: Path, stem: str, pgz_bytes: bytes) -> str:
    sd_img = prepare_clean_sd(tmp_path, f"{stem.lower()}.img")
    write_fat16_root_file(sd_img, (stem.ljust(8) + "PGZ").encode("ascii"), pgz_bytes)
    with AIM65TestHarness.from_rom_dir(str(DEFAULT_ROM_DIR), sd_image=str(sd_img)) as aim65:
        aim65.boot()
        aim65.send(">")
        aim65.expect("SD>", max_steps=3_000_000)
        aim65.send(f"RUN {stem}\r")
        return aim65.expect("SD>", max_steps=35_000_000)


def test_forneo_math_rom_vs_standalone_size_and_output(tmp_path: Path) -> None:
    src = tmp_path / "M3TEST.FOR"
    pgz_rom = tmp_path / "M3ROM.PGZ"
    pgz_std = tmp_path / "M3STD.PGZ"
    src.write_text(TRIG_BENCH_SRC, encoding="ascii")

    r_rom = subprocess.run([str(FORT_HOST), str(src), str(pgz_rom)], capture_output=True, text=True)
    assert r_rom.returncode == 0, r_rom.stdout + r_rom.stderr
    r_std = subprocess.run(
        [str(FORT_HOST), "--standalone", str(src), str(pgz_std)],
        capture_output=True,
        text=True,
    )
    assert r_std.returncode == 0, r_std.stdout + r_std.stderr

    rom_bytes = pgz_rom.read_bytes()
    std_bytes = pgz_std.read_bytes()

    # Math ROM mode must emit JSL $25xxxx calls (opcode 0x22 .. 0x25) and save >3 KB
    assert b"\x22\x38\x00\x25" in rom_bytes  # JSL MATH_F32_SIN ($250038)
    assert b"\x22\x38\x00\x25" not in std_bytes
    assert len(std_bytes) - len(rom_bytes) > 3000, (
        f"Expected >3 KB savings from Math ROM, got rom={len(rom_bytes)} std={len(std_bytes)}"
    )

    # Both binaries must execute natively and produce identical numerical output
    out_rom = _run_pgz(tmp_path, "M3ROM", rom_bytes)
    out_std = _run_pgz(tmp_path, "M3STD", std_bytes)
    for out in (out_rom, out_std):
        assert "827115" in out
        assert "0.4794" in out
        assert "0.8776" in out
        assert "2.7183" in out
        assert "1.0000" in out
        assert "1.4142" in out
        assert "0.7854" in out


def test_forneo_native_fort_pgz_parity_both_modes(tmp_path: Path) -> None:
    """Verify host fort_host and native 65C816 FORT.PGZ emit byte-identical PGZs."""
    assert FORT_PGZ.is_file(), "Run `make fort` first to build build/cmd/FORT.PGZ"

    src = tmp_path / "M3PAR.FOR"
    host_rom = tmp_path / "HROM.PGZ"
    host_std = tmp_path / "HSTD.PGZ"
    src.write_text(TRIG_BENCH_SRC, encoding="ascii")

    subprocess.run([str(FORT_HOST), str(src), str(host_rom)], check=True)
    subprocess.run([str(FORT_HOST), "--standalone", str(src), str(host_std)], check=True)

    sd_img = prepare_clean_sd(tmp_path, "m3par.img")
    write_fat16_root_file(sd_img, b"FORT    PGZ", FORT_PGZ.read_bytes())
    write_fat16_root_file(sd_img, b"M3PAR   FOR", TRIG_BENCH_SRC.encode("ascii"))

    with AIM65TestHarness.from_rom_dir(str(DEFAULT_ROM_DIR), sd_image=str(sd_img)) as aim65:
        aim65.boot()
        aim65.send(">")
        aim65.expect("SD>", max_steps=3_000_000)

        aim65.send("RUN FORT M3PAR.FOR NROM.PGZ\r")
        out1 = aim65.expect("SD>", max_steps=40_000_000)
        assert "WROTE NROM.PGZ" in out1

        aim65.send("RUN FORT --standalone M3PAR.FOR NSTD.PGZ\r")
        out2 = aim65.expect("SD>", max_steps=40_000_000)
        assert "WROTE NSTD.PGZ" in out2

    native_rom = read_fat16_root_file(sd_img, b"NROM    PGZ")
    native_std = read_fat16_root_file(sd_img, b"NSTD    PGZ")
    assert native_rom == host_rom.read_bytes()
    assert native_std == host_std.read_bytes()
