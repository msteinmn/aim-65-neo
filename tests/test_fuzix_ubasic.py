"""End-to-end 65816 FUZIX emulator verification suite for multi-bank ubasic."""
from __future__ import annotations

import shutil
import sys
from pathlib import Path
import pytest

from tests.test_fuzix_math_rom import _run_shell_cmds

REPO_ROOT = Path(__file__).resolve().parents[1]
BIN_DIR = REPO_ROOT / "fuzix" / "userland" / "bin"

BASIC_SUITE = """\
10 REM --- IEEE-754 math, DEF FN, logic, strings, arrays, DATA, file I/O ---
20 DEF FNA(X) = X * X + 0.5
30 A = 2 ^ 3 ^ 2
40 B = INT(SQRT(2) * 1000)
50 C = FNA(3)
60 PRINT "MATH:"; A; "|"; B; "|"; C; "|"; (10 MOD 3); "|"; SGN(-4.2); "|"; INT(COS(0) + SQR(9))
70 S$ = LEFT$("AIM-65 NEO", 6) + "-" + RIGHT$("FUZIX", 5)
80 PRINT "STR:"; S$; "|"; LEN(S$); "|"; MID$(S$, 8, 5); "|"; ASC("A"); "|"; VAL("42.5")
90 IF (1 AND NOT 0) AND (2 < 3) THEN PRINT "LOGIC:OK" ELSE PRINT "LOGIC:BAD"
100 OPTION BASE 1
110 DIM M(3)
120 READ M(1), M(2), M(3), W$
130 RESTORE 190
140 READ Q
150 PRINT "DATA:"; M(1) + M(2) + M(3); "|"; W$; "|"; Q
160 S = 0
170 FOR I = 0.5 TO 2.0 STEP 0.5 : S = S + I : NEXT I
180 PRINT "LOOP:"; S
190 DATA 1.5, 2.5, 6.0, "NEO-OK"
200 REM --- File stream I/O ---
210 OPEN #1, "/tmp/ub_io.dat", "w"
220 PRINT #1, "12, 3.5, "; CHR$(34); "Hello, FUZIX"; CHR$(34)
230 CLOSE #1
240 OPEN "a", #1, "/tmp/ub_io.dat"
250 PRINT #1, "Line two, raw"
260 CLOSE #1
270 OPEN #1, "/tmp/ub_io.dat", "r"
280 INPUT #1, X, Y, Z$
290 LINE INPUT #1, L$
300 PRINT "FILE:"; X; "|"; Y; "|"; Z$; "|"; L$; "|EOF="; EOF(1)
310 CLOSE
320 END
"""

REPL_SESSION = """\
30 PRINT "REPL-C="; C
10 A = 10 : B = 20
20 C = A + B : STOP : PRINT "AFTER-STOP="; C
15 REM DELETE ME
15
LIST
RUN
PRINT "IMM-C="; C
C = 777
CONT
20 C = A + B
SAVE "/tmp/ub_saved.bas"
NEW
MEM
LOAD "/tmp/ub_saved.bas"
RUN
BYE
"""


def _build_ubasic_sd(tmp_path: Path) -> Path:
    ub_bin = BIN_DIR / "ubasic.bin"
    if not ub_bin.is_file():
        if shutil.which("cc65816") is None:
            pytest.skip("ubasic.bin missing and Calypsi cc65816 not in PATH")
        sys.path.insert(0, str((REPO_ROOT / "fuzix" / "tools").resolve()))
        import build_userland as bu
        assert bu.build_batch(["ubasic"]) == 0

    sys.path.insert(0, str((REPO_ROOT / "fuzix" / "tools").resolve()))
    from mk_sdcard import build_sd_image

    extra_bins = {p.stem: p.read_bytes() for p in sorted(BIN_DIR.glob("*.bin"))}
    assert "ubasic" in extra_bins, "ubasic.bin missing from fuzix/userland/bin/"
    assert "sh" in extra_bins, "sh.bin missing from fuzix/userland/bin/"

    extra_files = {
        "/ubtests/suite.bas": BASIC_SUITE.encode("ascii"),
        "/ubtests/repl.in": REPL_SESSION.encode("ascii"),
    }
    sd_img = tmp_path / "ubasic_test_sd.img"
    build_sd_image(
        sd_img,
        fs_blocks=8192,
        extra_bins=extra_bins,
        extra_files=extra_files,
        include_man=True,
    )
    return sd_img


@pytest.mark.slow
def test_fuzix_ubasic_end_to_end(tmp_path: Path) -> None:
    """Verify multi-bank ubasic on 65816 FUZIX: -e, floats/arrays/file I/O, REPL, man(1)."""
    sd_img = _build_ubasic_sd(tmp_path)
    cmds = [
        """ubasic -e 'PRINT "EVAL:"; 2^3^2; "|"; INT(PI*100); "|"; ASC("Z")'""",
        "ubasic /ubtests/suite.bas",
        "ubasic < /ubtests/repl.in",
        "ubasic /tmp/ub_saved.bas",
        "man ubasic | head -12",
        "echo UBASIC_ALL_DONE",
    ]
    out, _ = _run_shell_cmds(
        sd_img,
        cmds,
        enable_teensy_fpu=True,
        max_steps=90_000_000,
        stall_limit=20_000_000,
    )

    # 1. Immediate -e mode
    assert "EVAL:512|314|90" in out, out

    # 2. Language features + IEEE-754 floats + File stream I/O
    assert "MATH:512|1414|9.5|1|-1|4" in out, out
    assert "STR:AIM-65-FUZIX|12|FUZIX|65|42.5" in out, out
    assert "LOGIC:OK" in out, out
    assert "DATA:10|NEO-OK|1.5" in out, out
    assert "LOOP:5" in out, out
    assert "FILE:12|3.5|Hello, FUZIX|Line two, raw|EOF=1" in out, out

    # 3. REPL editing, STOP/CONT, SAVE/NEW/MEM/LOAD/RUN, and batch replay
    assert "BREAK IN 20" in out, out
    assert "IMM-C=30" in out, out
    assert "AFTER-STOP=777" in out, out
    assert "REPL-C=777" in out, out
    assert "0 lines, 0 bytes used" in out, out
    assert out.count("REPL-C=30") >= 2, out

    # 4. Man page
    assert "IEEE-754 BASIC" in out, out
    assert "UBASIC_ALL_DONE" in out, out
