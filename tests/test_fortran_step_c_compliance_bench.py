"""Step C: ANSI X3.9-1978 compliance suite and 65C816 scientific benchmark suite (host + native parity)."""

from pathlib import Path
import subprocess
import time

from conftest import AIM65TestHarness, DEFAULT_ROM_DIR
from fortran_sd_helpers import prepare_clean_sd, write_fat16_root_file

FORT_HOST = Path(__file__).resolve().parents[1] / "build" / "fort_host"
FORT_PGZ = Path(__file__).resolve().parents[1] / "build" / "cmd" / "FORT.PGZ"


def _assert_fixed_form_72(src: str) -> None:
    for idx, line in enumerate(src.splitlines(), 1):
        assert len(line) <= 72, f"Line {idx} exceeds 72 cols ({len(line)}): {line!r}"


def _read_sim_cycles(aim65: AIM65TestHarness):
    """Best-effort read of simulator 65C816 cycle counter if exposed."""
    for obj in (aim65, getattr(aim65, "_sim", None), getattr(aim65, "_cpu", None),
                getattr(aim65, "sim", None), getattr(aim65, "cpu", None)):
        if obj is None:
            continue
        for attr in ("step_count", "cycles", "total_cycles", "cycle_count", "steps"):
            val = getattr(obj, attr, None)
            if isinstance(val, int):
                return val
    return None


def _run_host_and_native_parity(tmp_path: Path, stem: str, src: str, expected: list,
                                max_run_steps: int = 40_000_000,
                                max_compile_steps: int = 200_000_000):
    _assert_fixed_form_72(src)
    fsrc = tmp_path / f"{stem}.FOR"
    hpgz = tmp_path / f"{stem}H.PGZ"
    fsrc.write_text(src, encoding="ascii")
    subprocess.run([str(FORT_HOST), str(fsrc), str(hpgz)], check=True)
    host_pgz_bytes = hpgz.read_bytes()

    # 1. Execute host-compiled .PGZ
    sd_h = prepare_clean_sd(tmp_path, f"{stem.lower()}_h.img")
    name_h = f"{stem}H".ljust(8).encode("ascii") + b"PGZ"
    write_fat16_root_file(sd_h, name_h, host_pgz_bytes)
    with AIM65TestHarness.from_rom_dir(str(DEFAULT_ROM_DIR), sd_image=str(sd_h)) as aim65:
        aim65.boot()
        aim65.send(">")
        aim65.expect("SD>", max_steps=3_000_000)
        c0 = _read_sim_cycles(aim65)
        t0 = time.monotonic()
        aim65.send(f"RUN {stem}H\r")
        out_h = aim65.expect("SD>", max_steps=max_run_steps)
        dt_h = time.monotonic() - t0
        c1 = _read_sim_cycles(aim65)
    for ln in expected:
        assert ln in out_h, f"[{stem}] Missing {ln!r} in host output:\n{out_h}"

    # 2. Compile natively with FORT.PGZ and execute
    sd_n = prepare_clean_sd(tmp_path, f"{stem.lower()}_n.img")
    write_fat16_root_file(sd_n, b"FORT    PGZ", FORT_PGZ.read_bytes())
    src_name = stem.ljust(8).encode("ascii") + b"FOR"
    write_fat16_root_file(sd_n, src_name, src.replace("\n", "\r\n").encode("ascii"))
    with AIM65TestHarness.from_rom_dir(str(DEFAULT_ROM_DIR), sd_image=str(sd_n)) as aim65:
        aim65.boot()
        aim65.send(">")
        aim65.expect("SD>", max_steps=3_000_000)
        aim65.send(f"RUN FORT {stem}.FOR {stem}N.PGZ\r")
        out_c = aim65.expect("SD>", max_steps=max_compile_steps)
        assert f"WROTE {stem}N.PGZ" in out_c, f"[{stem}] Native compile failed:\n{out_c}"
        aim65.send(f"RUN {stem}N\r")
        out_n = aim65.expect("SD>", max_steps=max_run_steps)
    for ln in expected:
        assert ln in out_n, f"[{stem}] Missing {ln!r} in native output:\n{out_n}"

    cyc = (c1 - c0) if (c0 is not None and c1 is not None) else None
    return {"pgz_bytes": len(host_pgz_bytes), "host_wall_s": dt_h, "sim_cycles": cyc}


def test_step_c_ansi_f77_compliance_parity(tmp_path: Path):
    """End-to-end ANSI F77 compliance test covering control flow, procedures, COMMON/DATA,
    intrinsics, character ops, Ew.d/Lw/nH/Tab FORMAT, and internal file round-trip."""
    src = (
        "      PROGRAM F77CMP\n"
        "      PARAMETER (NMAX=4)\n"
        "      COMMON /CBLK/ CSUM, CCNT\n"
        "      INTEGER CSUM, CCNT, I, J, ZTRIP, KBRNCH, KARI\n"
        "      INTEGER ARR(4), MAT(2,2)\n"
        "      LOGICAL OK1, OK2\n"
        "      CHARACTER*24 REC\n"
        "      DATA ARR /3, 1, 4, 2/\n"
        "      DATA MAT /10, 20, 30, 40/\n"
        "      CSUM = 0\n"
        "      CCNT = 0\n"
        "C     1. ANSI F77 zero-trip DO loop check\n"
        "      ZTRIP = 0\n"
        "      DO 10 I = 5, 1\n"
        "        ZTRIP = ZTRIP + 1\n"
        "   10 CONTINUE\n"
        "C     2. Negative-step DO + SUBROUTINE + COMMON mutation\n"
        "      DO 20 I = NMAX, 1, -1\n"
        "        CALL ACCUM(ARR(I))\n"
        "   20 CONTINUE\n"
        "C     3. Block IF/ELSE IF/ELSE and GOTO control flow\n"
        "      KBRNCH = 0\n"
        "      DO 35 I = 1, 3\n"
        "        IF (I .EQ. 1) THEN\n"
        "          KBRNCH = KBRNCH + 1\n"
        "        ELSE IF (I .EQ. 2) THEN\n"
        "          KBRNCH = KBRNCH + 10\n"
        "        ELSE\n"
        "          KBRNCH = KBRNCH + 100\n"
        "        END IF\n"
        "   35 CONTINUE\n"
        "      KARI = 0\n"
        "      IF (CSUM .LT. 10) GOTO 41\n"
        "      IF (CSUM .EQ. 10) GOTO 42\n"
        "      KARI = 1\n"
        "      GOTO 44\n"
        "   41 KARI = -1\n"
        "      GOTO 44\n"
        "   42 KARI = 77\n"
        "   44 CONTINUE\n"
        "C     4. User FUNCTION + intrinsics + column-major 2D array\n"
        "      RVAL = FPOLY(2.5) + SQRT(9.0) + DIM(5.0, 2.0)\n"
        "      OK1 = (MAT(2,1) .EQ. 20) .AND. (MAT(1,2) .EQ. 30)\n"
        "      OK2 = (ZTRIP .EQ. 0) .AND. (NINT(RVAL) .EQ. 13)\n"
        "C     5. Internal file WRITE/READ with Ew.d, Lw, nH, and Tab\n"
        "      WRITE(REC, '(I3,1X,E10.3,1X,L2,1X,L2)')\n"
        "     +      KARI, RVAL, OK1, OK2\n"
        "      READ(REC, '(T1,I3,TR1,E10.3,TR1,L2,TR1,L2)')\n"
        "     +     J, R2, OK1, OK2\n"
        "      WRITE(*, 100) ZTRIP, CSUM, CCNT, KBRNCH, J\n"
        "  100 FORMAT(4HCMP=,I2,1X,I3,1X,I2,1X,I4,1X,I3)\n"
        "      WRITE(*, '(4HVAL=,F6.2,1X,E10.3,1X,2L2)')\n"
        "     +      R2, R2, OK1, OK2\n"
        "      END\n"
        "      SUBROUTINE ACCUM(V)\n"
        "      COMMON /CBLK/ CSUM, CCNT\n"
        "      INTEGER CSUM, CCNT, V\n"
        "      CSUM = CSUM + V\n"
        "      CCNT = CCNT + 1\n"
        "      RETURN\n"
        "      END\n"
        "      REAL FUNCTION FPOLY(X)\n"
        "      REAL X\n"
        "      FPOLY = X * X + 1.0\n"
        "      RETURN\n"
        "      END\n"
    )
    expected = [
        "CMP= 0  10  4  111  77",
        "VAL= 13.30  0.133E+02  T T",
    ]
    stats = _run_host_and_native_parity(tmp_path, "F77CMP", src, expected)
    print(f"\n[F77CMP] pgz={stats['pgz_bytes']}B wall={stats['host_wall_s']:.2f}s insns={stats['sim_cycles']}")


def test_step_c_scientific_benchmarks_parity(tmp_path: Path):
    """65C816 scientific benchmark suite:
      1) Sieve of Eratosthenes up to 500 (INTEGER*2 arrays & loops)
      2) Dense 6x6 REAL*4 Matrix Multiply C = A * B (exact binary fractions)
      3) Simpson's Rule Integration + Newton-Raphson SQRT(2.0) (REAL*4 div/loop)
      4) INTEGER*4 sum of cubes 1..50 (32-bit integer arithmetic)
    """
    src = (
        "      PROGRAM BENCH\n"
        "      INTEGER FLAGS(500), I, J, K, CNT, LASTP\n"
        "      INTEGER*4 SUM3, II\n"
        "      REAL A(6,6), B(6,6), C(6,6), S, TRACE, H, X, SIMP, NR, ERR\n"
        "      LOGICAL OKERR\n"
        "C     --- Bench 1: Sieve of Eratosthenes (N=500) ---\n"
        "      DO 10 I = 1, 500\n"
        "        FLAGS(I) = 1\n"
        "   10 CONTINUE\n"
        "      FLAGS(1) = 0\n"
        "      DO 30 I = 2, 23\n"
        "        IF (FLAGS(I) .EQ. 1) THEN\n"
        "          DO 20 J = I * I, 500, I\n"
        "            FLAGS(J) = 0\n"
        "   20     CONTINUE\n"
        "        END IF\n"
        "   30 CONTINUE\n"
        "      CNT = 0\n"
        "      LASTP = 0\n"
        "      DO 40 I = 2, 500\n"
        "        IF (FLAGS(I) .EQ. 1) THEN\n"
        "          CNT = CNT + 1\n"
        "          LASTP = I\n"
        "        END IF\n"
        "   40 CONTINUE\n"
        "C     --- Bench 2: 6x6 REAL*4 Matrix Multiply ---\n"
        "      DO 60 J = 1, 6\n"
        "        DO 50 I = 1, 6\n"
        "          A(I,J) = I + 0.5 * J\n"
        "          B(I,J) = 0.25 * I + J\n"
        "   50   CONTINUE\n"
        "   60 CONTINUE\n"
        "      TRACE = 0.0\n"
        "      DO 90 J = 1, 6\n"
        "        DO 80 I = 1, 6\n"
        "          S = 0.0\n"
        "          DO 70 K = 1, 6\n"
        "            S = S + A(I,K) * B(K,J)\n"
        "   70     CONTINUE\n"
        "          C(I,J) = S\n"
        "          IF (I .EQ. J) TRACE = TRACE + S\n"
        "   80   CONTINUE\n"
        "   90 CONTINUE\n"
        "C     --- Bench 3: Simpson Rule int_0^4 (3x^2+2x+1)dx + NR sqrt(2) ---\n"
        "      H = 4.0 / 20.0\n"
        "      SIMP = 1.0 + (3.0 * 16.0 + 2.0 * 4.0 + 1.0)\n"
        "      DO 110 I = 1, 19\n"
        "        X = I * H\n"
        "        S = 3.0 * X * X + 2.0 * X + 1.0\n"
        "        IF (MOD(I, 2) .EQ. 1) THEN\n"
        "          SIMP = SIMP + 4.0 * S\n"
        "        ELSE\n"
        "          SIMP = SIMP + 2.0 * S\n"
        "        END IF\n"
        "  110 CONTINUE\n"
        "      SIMP = SIMP * H / 3.0\n"
        "      NR = 1.5\n"
        "      DO 120 I = 1, 8\n"
        "        NR = 0.5 * (NR + 2.0 / NR)\n"
        "  120 CONTINUE\n"
        "      ERR = ABS(NR - SQRT(2.0))\n"
        "      OKERR = ERR .LT. 0.0001\n"
        "C     --- Bench 4: INTEGER*4 Sum of Cubes 1..50 ---\n"
        "      SUM3 = 0\n"
        "      DO 130 I = 1, 50\n"
        "        II = I\n"
        "        SUM3 = SUM3 + II * II * II\n"
        "  130 CONTINUE\n"
        "      WRITE(*, '(6HSIEVE=,I3,1X,I3)') CNT, LASTP\n"
        "      WRITE(*, '(6HMAT6 =,F7.3,1X,F7.3,1X,F7.2)')\n"
        "     +      C(1,1), C(6,6), TRACE\n"
        "      WRITE(*, '(6HSIMP =,F6.2,1X,F6.4,1X,L2)')\n"
        "     +      SIMP, NR, OKERR\n"
        "      WRITE(*, '(6HCUBE4=,I8)') SUM3\n"
        "      END\n"
    )
    expected = [
        "SIEVE= 95 499",
        "MAT6 = 33.125 321.875  945.00",
        "SIMP = 84.00 1.4142  T",
        "CUBE4= 1625625",
    ]
    stats = _run_host_and_native_parity(tmp_path, "BENCH", src, expected,
                                        max_run_steps=80_000_000,
                                        max_compile_steps=220_000_000)
    print(f"\n[BENCH]  pgz={stats['pgz_bytes']}B wall={stats['host_wall_s']:.2f}s insns={stats['sim_cycles']}")
