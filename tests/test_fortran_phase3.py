"""Phase 3 hardening, stress, and OS-SD integration tests for FOR-NEO."""

from pathlib import Path
import shutil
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
OS_SD_IMG = REPO_ROOT / "build" / "os_sd.img"
FIXTURES_DIR = Path(__file__).resolve().parent / "fortran"


def _ensure_fort_host() -> Path:
    if not FORT_HOST.is_file():
        subprocess.run(
            ["make", "-C", str(REPO_ROOT / "src" / "cmd" / "fort"), "host"],
            check=True,
        )
    return FORT_HOST


def _compile_on_host(src_path: Path, out_pgz: Path) -> bytes:
    fort = _ensure_fort_host()
    res = subprocess.run(
        [str(fort), str(src_path), str(out_pgz)],
        capture_output=True,
        text=True,
    )
    assert res.returncode == 0, f"Compilation of {src_path.name} failed:\n{res.stdout}\n{res.stderr}"
    data = out_pgz.read_bytes()
    segs, entry = parse_pgz_records(data)
    assert len(segs) == 1 and segs[0][0] == 0x020000 and entry == 0x020000
    return data


def test_phase3_stress_arrays_goto_dummy_do_and_nested_stop(tmp_path: Path) -> None:
    """Verify 3D negative-bound arrays, SC_DUMMY DO loops, GOTO, deep exprs, and nested STOP."""
    sd_img = prepare_clean_sd(tmp_path, "forneo_phase3_stress.img")

    stress_src = tmp_path / "stress.for"
    stress_src.write_text(
        "      PROGRAM STRESS\n"
        "      INTEGER IA(-2:2, 0:1, 1:3)\n"
        "      INTEGER I, J, K, ISUM, IK, IG, N, IE\n"
        "      DO 10 K = 1, 3\n"
        "         DO 10 J = 0, 1\n"
        "            DO 10 I = -2, 2\n"
        "               IA(I, J, K) = I * 100 + J * 10 + K\n"
        "   10 CONTINUE\n"
        "      ISUM = 0\n"
        "      IK = 0\n"
        "      CALL SUM3D(IA, ISUM, IK)\n"
        "      IG = 0\n"
        "      N = 1\n"
        "   30 IF (N .GT. 5) GOTO 40\n"
        "      IG = IG + N * N\n"
        "      N = N + 1\n"
        "      GOTO 30\n"
        "   40 CONTINUE\n"
        "      IE = -((3 + 4) * (10 - (2 + 3)) - (18 / 3)) + 2 * (5 - 8)\n"
        "      PRINT *, 'P3:', IA(-2,0,1), IA(0,1,2), IA(2,1,3),\n"
        "     +         ISUM, IK, IG, IE\n"
        "      END\n"
        "\n"
        "      SUBROUTINE SUM3D(A, ISUM, IK)\n"
        "      INTEGER A(-2:2, 0:1, 1:3)\n"
        "      INTEGER ISUM, IK\n"
        "      ISUM = 0\n"
        "      DO 20 IK = 1, 3\n"
        "         ISUM = ISUM + A(-2, 0, IK)\n"
        "   20 CONTINUE\n"
        "      RETURN\n"
        "      END\n"
    )

    stop_src = tmp_path / "stptst.for"
    stop_src.write_text(
        "      PROGRAM STPTST\n"
        "      CALL OUTER\n"
        "      PRINT *, 'UNREACHABLE MAIN'\n"
        "      END\n"
        "\n"
        "      SUBROUTINE OUTER\n"
        "      CALL INNER\n"
        "      PRINT *, 'UNREACHABLE OUTER'\n"
        "      RETURN\n"
        "      END\n"
        "\n"
        "      SUBROUTINE INNER\n"
        "      PRINT *, 'STOPPED DEEP'\n"
        "      STOP\n"
        "      PRINT *, 'UNREACHABLE INNER'\n"
        "      RETURN\n"
        "      END\n"
    )

    stress_pgz = _compile_on_host(stress_src, tmp_path / "STRESS.PGZ")
    stop_pgz = _compile_on_host(stop_src, tmp_path / "STPTST.PGZ")

    write_fat16_root_file(sd_img, b"STRESS  PGZ", stress_pgz)
    write_fat16_root_file(sd_img, b"STPTST  PGZ", stop_pgz)

    with AIM65TestHarness.from_rom_dir(str(DEFAULT_ROM_DIR), sd_image=str(sd_img)) as aim65:
        aim65.boot()
        aim65.send(">")
        aim65.expect("SD>", max_steps=2_000_000)

        # 1. Stress test: 3D custom bounds, SC_DUMMY DO, GOTO, deep expression
        aim65.send("RUN STRESS\r")
        out_stress = aim65.expect("SD>", max_steps=30_000_000)
        assert "P3: -199 12 213 -594 4 55 -35" in out_stress, f"Unexpected output:\n{out_stress}"

        # 2. Nested STOP unwinds call stack cleanly back to SD>
        aim65.send("RUN STPTST\r")
        out_stop = aim65.expect("SD>", max_steps=20_000_000)
        assert "STOPPED DEEP" in out_stop, f"Missing STOP banner:\n{out_stop}"
        assert "UNREACHABLE" not in out_stop, f"Execution continued past STOP:\n{out_stop}"


def test_phase3_os_sd_bare_fort_compile_and_run(tmp_path: Path) -> None:
    """Boot production build/os_sd.img, run bare FORT from /BIN, and execute output .PGZ."""
    if not OS_SD_IMG.is_file():
        pytest.skip("build/os_sd.img not built (run 'make os-sd')")

    sieve_src = REPO_ROOT / "examples" / "fortran" / "SIEVE.FOR"
    expected_pgz = _compile_on_host(sieve_src, tmp_path / "HOST_SIEVE.PGZ")

    sd_img = tmp_path / "os_sd_p3.img"
    shutil.copy2(str(OS_SD_IMG), str(sd_img))

    with AIM65TestHarness.from_rom_dir(str(DEFAULT_ROM_DIR), sd_image=str(sd_img)) as aim65:
        aim65.boot()
        aim65.send(">")
        aim65.expect("SD>", max_steps=2_000_000)

        # Bare FORT resolves /BIN/FORT.PGZ and compiles staged /FORTRAN/SIEVE.FOR
        aim65.send("FORT /FORTRAN/SIEVE.FOR SIEVE.PGZ\r")
        out_fort = aim65.expect("SD>", max_steps=100_000_000)
        assert "WROTE SIEVE.PGZ" in out_fort, f"Native FORT failed:\n{out_fort}"

        # Execute the freshly compiled SIEVE.PGZ binary
        aim65.send("RUN SIEVE\r")
        out_run = aim65.expect("SD>", max_steps=30_000_000)
        assert "PRIMES UP TO 100 = 25" in out_run, f"Compiled SIEVE failed:\n{out_run}"

    native_pgz = read_fat16_root_file(sd_img, b"SIEVE   PGZ")
    assert native_pgz == expected_pgz, (
        f"OS-SD FORT.PGZ output ({len(native_pgz)} B) differs from host ({len(expected_pgz)} B)"
    )


def test_phase3_bundled_fortran_samples(tmp_path: Path) -> None:
    """Compile and execute all bundled examples/fortran/*.FOR programs on AIM-65 NEO."""
    examples_dir = REPO_ROOT / "examples" / "fortran"
    samples = ["SIEVE.FOR", "FACT.FOR", "MATRIX.FOR", "GUESS.FOR"]
    sd_img = prepare_clean_sd(tmp_path, "forneo_samples.img")

    for fname in samples:
        src = examples_dir / fname
        assert src.is_file(), f"Missing sample: {src}"
        stem = src.stem.upper()
        pgz_bytes = _compile_on_host(src, tmp_path / f"{stem}.PGZ")
        write_fat16_root_file(sd_img, (stem.ljust(8) + "PGZ").encode("ascii"), pgz_bytes)

    with AIM65TestHarness.from_rom_dir(str(DEFAULT_ROM_DIR), sd_image=str(sd_img)) as aim65:
        aim65.boot()
        aim65.send(">")
        aim65.expect("SD>", max_steps=2_000_000)

        aim65.send("RUN SIEVE\r")
        out = aim65.expect("SD>", max_steps=30_000_000)
        assert "PRIMES UP TO 100 = 25" in out, out

        aim65.send("RUN FACT\r")
        out = aim65.expect("SD>", max_steps=30_000_000)
        assert "7! = 5040" in out, out
        assert "GCD(48,18) = 6, LCM(12,18) = 36" in out, out

        aim65.send("RUN MATRIX\r")
        out = aim65.expect("SD>", max_steps=30_000_000)
        assert "ROW 1: 7 5 4" in out, out
        assert "ROW 2: 16 11 13" in out, out
        assert "ROW 3: 25 17 22" in out, out
        assert "TRACE = 40" in out, out

        # Interactive GUESS: seed=7 -> target = MOD(7*37+13, 100)+1 = 73
        aim65.send("RUN GUESS\r")
        aim65.expect("ENTER SEED (1-500):", max_steps=10_000_000)
        aim65.send("7\r")
        aim65.expect("GUESS (1-100):", max_steps=10_000_000)
        aim65.send("50\r")
        out_lo = aim65.expect("GUESS (1-100):", max_steps=10_000_000)
        assert "TOO LOW" in out_lo, out_lo
        aim65.send("80\r")
        out_hi = aim65.expect("GUESS (1-100):", max_steps=10_000_000)
        assert "TOO HIGH" in out_hi, out_hi
        aim65.send("73\r")
        out_win = aim65.expect("SD>", max_steps=10_000_000)
        assert "CORRECT IN 3 TRIES!" in out_win, out_win
