"""Phase 2 end-to-end execution tests for FOR-NEO (65C816 codegen + .PGZ execution)."""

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
FIXTURES_DIR = Path(__file__).resolve().parent / "fortran"


def _ensure_fort_host() -> Path:
    if not FORT_HOST.is_file():
        subprocess.run(["make", "-C", str(REPO_ROOT / "src" / "cmd" / "fort"), "host"], check=True)
    return FORT_HOST


def _compile_on_host(src_path: Path, out_pgz: Path) -> bytes:
    fort = _ensure_fort_host()
    res = subprocess.run([str(fort), str(src_path), str(out_pgz)], capture_output=True, text=True)
    assert res.returncode == 0, f"Compilation of {src_path.name} failed:\n{res.stdout}\n{res.stderr}"
    assert f"WROTE {out_pgz}" in res.stdout
    data = out_pgz.read_bytes()
    segs, entry = parse_pgz_records(data)
    assert len(segs) == 1
    assert segs[0][0] == 0x020000
    assert entry == 0x020000
    return data


def test_pgz_binary_structure(tmp_path: Path) -> None:
    """Verify emitted .PGZ header, Bank $02 load address, prologue opcodes, and entry record."""
    out_pgz = tmp_path / "SIEVE.PGZ"
    data = _compile_on_host(FIXTURES_DIR / "valid" / "sieve.for", out_pgz)
    segs, entry = parse_pgz_records(data)
    load_addr, code = segs[0]
    assert load_addr == 0x020000
    assert entry == 0x020000
    assert 300 <= len(code) <= 16384
    # Entry at $02:0000 must start with CLC ($18) ; XCE ($FB) ; REP #$38 ($C2 $38)
    assert code[0:4] == bytes([0x18, 0xFB, 0xC2, 0x38])


def test_execute_compiled_fortran_programs_on_aim65_neo(tmp_path: Path) -> None:
    """Compile and run SIEVE, SUBFNC, LOGTST, CTRL (DO/IF/SWAP), and interactive ARITH."""
    sd_img = prepare_clean_sd(tmp_path, "forneo_phase2_exec.img")

    # Tests zero-trip DO, negative-step DO, forward SUBROUTINE scalar swap, and all IF/ELSEIF/ELSE arms
    ctrl_src = tmp_path / "ctrl.for"
    ctrl_src.write_text(
        "      PROGRAM CTRL\n"
        "      INTEGER I, IZ, INEG, IX, IY, IB1, IB2, IB3, ICLS\n"
        "      EXTERNAL ICLS\n"
        "      IZ = 99\n"
        "      DO 10 I = 5, 1\n"
        "         IZ = 0\n"
        "   10 CONTINUE\n"
        "      INEG = 0\n"
        "      DO 20 I = 5, 1, -2\n"
        "         INEG = INEG + I\n"
        "   20 CONTINUE\n"
        "      IX = 11\n"
        "      IY = 22\n"
        "      CALL SWAP(IX, IY)\n"
        "      IB1 = ICLS(-5)\n"
        "      IB2 = ICLS(0)\n"
        "      IB3 = ICLS(8)\n"
        "      PRINT *, 'CTRL:', IZ, INEG, IX, IY, IB1, IB2, IB3\n"
        "      END\n"
        "\n"
        "      SUBROUTINE SWAP(IA, IB)\n"
        "      INTEGER IA, IB, ITMP\n"
        "      ITMP = IA\n"
        "      IA = IB\n"
        "      IB = ITMP\n"
        "      RETURN\n"
        "      END\n"
        "\n"
        "      INTEGER FUNCTION ICLS(N)\n"
        "      INTEGER N\n"
        "      IF (N .LT. 0) THEN\n"
        "         ICLS = -10\n"
        "      ELSEIF (N .EQ. 0) THEN\n"
        "         ICLS = 0\n"
        "      ELSE\n"
        "         ICLS = 10\n"
        "      ENDIF\n"
        "      RETURN\n"
        "      END\n"
    )

    # Tests INT16_MIN (-32768), signed div/MOD, intrinsics, right-assoc **, LOGICAL, and READ *
    arith_src = tmp_path / "arith_io.for"
    arith_src.write_text(
        "      PROGRAM ARITH\n"
        "      INTEGER IA, IB, IQ, IR, IS1, IS2, ID1, ID2, IPW, IMN, IMX, IMINV\n"
        "      LOGICAL L1, L2\n"
        "      IMINV = -32768\n"
        "      IQ = -42 / 5\n"
        "      IR = MOD(-42, 5)\n"
        "      IS1 = ISIGN(-7, -1)\n"
        "      IS2 = ISIGN(-7, 3)\n"
        "      ID1 = IDIM(10, 4)\n"
        "      ID2 = IDIM(4, 10)\n"
        "      IPW = 2 ** 3 ** 2\n"
        "      IMN = MIN0(9, -3, 4)\n"
        "      IMX = MAX0(9, -3, 4)\n"
        "      L1 = (IQ .EQ. -8) .AND. (IR .EQ. -2)\n"
        "      L2 = .FALSE.\n"
        "      PRINT *, 'MATH:', IMINV, IQ, IR, IS1, IS2, ID1, ID2,\n"
        "     +         IPW, IMN, IMX, L1, L2\n"
        "      READ *, IA, IB\n"
        "      PRINT *, 'SUM=', IA + IB\n"
        "      END\n"
    )

    sieve_pgz = _compile_on_host(FIXTURES_DIR / "valid" / "sieve.for", tmp_path / "SIEVE.PGZ")
    subfnc_pgz = _compile_on_host(FIXTURES_DIR / "valid" / "sub_func.for", tmp_path / "SUBFNC.PGZ")
    logtst_pgz = _compile_on_host(FIXTURES_DIR / "valid" / "logic_if.for", tmp_path / "LOGTST.PGZ")
    ctrl_pgz = _compile_on_host(ctrl_src, tmp_path / "CTRL.PGZ")
    arith_pgz = _compile_on_host(arith_src, tmp_path / "ARITH.PGZ")

    write_fat16_root_file(sd_img, b"SIEVE   PGZ", sieve_pgz)
    write_fat16_root_file(sd_img, b"SUBFNC  PGZ", subfnc_pgz)
    write_fat16_root_file(sd_img, b"LOGTST  PGZ", logtst_pgz)
    write_fat16_root_file(sd_img, b"CTRL    PGZ", ctrl_pgz)
    write_fat16_root_file(sd_img, b"ARITH   PGZ", arith_pgz)

    with AIM65TestHarness.from_rom_dir(str(DEFAULT_ROM_DIR), sd_image=str(sd_img)) as aim65:
        aim65.boot()
        aim65.send(">")
        aim65.expect("SD>")

        # 1. Prime Sieve (25 primes <= 100)
        aim65.send("RUN SIEVE\r")
        aim65.expect("PRIMES UP TO 100 = 25", max_steps=30_000_000)
        aim65.expect("SD>", max_steps=5_000_000)

        # 2. Subroutine pass-by-reference array scaling + Euclidean GCD function
        aim65.send("RUN SUBFNC\r")
        aim65.expect("DON'T FAIL: TOTAL= 90GCD= 6", max_steps=30_000_000)
        aim65.expect("SD>", max_steps=5_000_000)

        # 3. 2D/3D column-major arrays, shared DO termination, logical operators
        aim65.send("RUN LOGTST\r")
        aim65.expect("PASS", max_steps=30_000_000)
        aim65.expect("SD>", max_steps=5_000_000)

        # 4. Zero-trip DO, negative-step DO, scalar pass-by-ref SWAP, IF/ELSEIF/ELSE
        aim65.send("RUN CTRL\r")
        aim65.expect("CTRL: 99 9 22 11 -10 0 10", max_steps=30_000_000)
        aim65.expect("SD>", max_steps=5_000_000)

        # 5. INT16_MIN, signed div/MOD, intrinsics, **, LOGICAL output, and interactive READ *
        aim65.send("RUN ARITH\r")
        aim65.expect("MATH: -32768 -8 -2 -7 7 6 0 512 -3 9 T F", max_steps=30_000_000)
        aim65.send("123 -45\r")
        aim65.expect("SUM= 78", max_steps=20_000_000)
        aim65.expect("SD>", max_steps=5_000_000)


def test_self_hosted_compile_and_run_on_aim65_neo(tmp_path: Path) -> None:
    """Compile SIEVE.FOR -> SIEVE.PGZ natively on AIM-65 NEO, run it, and verify binary match."""
    if not FORT_PGZ.is_file():
        pytest.skip("build/cmd/FORT.PGZ not built")

    sieve_src = FIXTURES_DIR / "valid" / "sieve.for"
    expected_pgz = _compile_on_host(sieve_src, tmp_path / "HOST_SIEVE.PGZ")

    sd_img = prepare_clean_sd(tmp_path, "forneo_selfhost.img")
    write_fat16_root_file(sd_img, b"FORT    PGZ", FORT_PGZ.read_bytes())
    write_fat16_root_file(sd_img, b"SIEVE   FOR", sieve_src.read_bytes())

    with AIM65TestHarness.from_rom_dir(str(DEFAULT_ROM_DIR), sd_image=str(sd_img)) as aim65:
        aim65.boot()
        aim65.send(">")
        aim65.expect("SD>")

        # 1. Native 65C816 compilation: SIEVE.FOR -> SIEVE.PGZ (default derived output name)
        aim65.send("RUN FORT SIEVE.FOR\r")
        aim65.expect("WROTE SIEVE.PGZ", max_steps=100_000_000)
        aim65.expect("SD>", max_steps=10_000_000)

        # 2. Execute the freshly compiled SIEVE.PGZ binary under SD-DOS
        aim65.send("RUN SIEVE\r")
        aim65.expect("PRIMES UP TO 100 = 25", max_steps=30_000_000)
        aim65.expect("SD>", max_steps=5_000_000)

    # 3. Verify byte-for-byte identical .PGZ emission between 65C816 FORT.PGZ and macOS fort_host
    native_pgz = read_fat16_root_file(sd_img, b"SIEVE   PGZ")
    assert native_pgz == expected_pgz, (
        f"Native 65C816 PGZ ({len(native_pgz)} B) differs from host PGZ ({len(expected_pgz)} B)"
    )
