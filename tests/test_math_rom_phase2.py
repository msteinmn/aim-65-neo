"""Phase 2 verification: Calypsi C bindings (libaim65neo.a) calling Math_ROM.raw."""
from __future__ import annotations

import importlib
import math
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Dict, Optional, Tuple

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[1]
_harness_files = [
    hp for hp in _REPO_ROOT.rglob("harness.py")
    if (hp.parent / "__init__.py").exists() and (hp.parents[1] / "__init__.py").exists()
]
if not _harness_files:
    _harness_files = list(_REPO_ROOT.rglob("harness.py"))
_hp = _harness_files[0]
sys.path.insert(0, str(_hp.parents[1]))
AIM65TestHarness = importlib.import_module(
    f"{_hp.parents[1].name}.{_hp.parent.name}.harness"
).AIM65TestHarness

ROM_DIR = _REPO_ROOT / "build" / "rom"
CALYPSI_DIR = _REPO_ROOT / "calypsi"
LIB_OUT = _REPO_ROOT / "build" / "calypsi" / "lib" / "libaim65neo.a"
LNK_SCM = CALYPSI_DIR / "linker" / "aim65-neo.scm"

TEST_C_SRC = r"""
#include <stdint.h>
#include <aim65neo.h>

typedef struct {
    uint32_t magic;
    int32_t  i_mul;
    int32_t  i_div;
    int32_t  i_mod;
    int32_t  i_pow;
    int32_t  i_neg;
    int16_t  i_cmp_lt;
    int16_t  i_cmp_eq;
    int16_t  i_cmp_gt;
    int16_t  f_cmp_lt;
    int16_t  f_cmp_eq;
    int16_t  f_cmp_gt;
    float    f_add;
    float    f_sub;
    float    f_mul;
    float    f_div;
    float    f_i2f;
    int32_t  i_f2i;
    float    f_sqrt;
    float    f_powi;
    float    f_sin;
    float    f_cos;
    float    f_tan;
    float    f_exp;
    float    f_log;
    float    f_log10;
    float    f_atan;
    float    f_atan2;
} MathResults;

#define RESULTS ((volatile MathResults *)0x003000UL)

int main(void) {
    RESULTS->i_mul    = neo_i32_mul(123456L, -789L);
    RESULTS->i_div    = neo_i32_div(-100000L, 333L);
    RESULTS->i_mod    = neo_i32_mod(-100000L, 333L);
    RESULTS->i_pow    = neo_i32_pow(3L, 12L);
    RESULTS->i_neg    = neo_i32_neg(424242L);
    RESULTS->i_cmp_lt = (int16_t)neo_i32_cmp(-50000L, 50000L);
    RESULTS->i_cmp_eq = (int16_t)neo_i32_cmp(77777L, 77777L);
    RESULTS->i_cmp_gt = (int16_t)neo_i32_cmp(99999L, -1L);

    RESULTS->f_cmp_lt = (int16_t)neo_fcmpf(-2.5f, 1.25f);
    RESULTS->f_cmp_eq = (int16_t)neo_fcmpf(3.5f, 3.5f);
    RESULTS->f_cmp_gt = (int16_t)neo_fcmpf(9.0f, 4.5f);

    RESULTS->f_add    = neo_faddf(2.5f, 1.75f);
    RESULTS->f_sub    = neo_fsubf(10.0f, 3.25f);
    RESULTS->f_mul    = neo_fmulf(-3.5f, 4.0f);
    RESULTS->f_div    = neo_fdivf(22.0f, 8.0f);
    RESULTS->f_i2f    = neo_i32_to_f32(-12345L);
    RESULTS->i_f2i    = neo_f32_to_i32(-987.6f);

    RESULTS->f_sqrt   = neo_sqrtf(2.0f);
    RESULTS->f_powi   = neo_fpowif(2.0f, -3L);
    RESULTS->f_sin    = neo_sinf(1.0f);
    RESULTS->f_cos    = neo_cosf(1.0f);
    RESULTS->f_tan    = neo_tanf(0.5f);
    RESULTS->f_exp    = neo_expf(1.0f);
    RESULTS->f_log    = neo_logf(2.7182818f);
    RESULTS->f_log10  = neo_log10f(1000.0f);
    RESULTS->f_atan   = neo_atanf(1.0f);
    RESULTS->f_atan2  = neo_atan2f(1.0f, -1.0f);

    RESULTS->magic    = 0xCAFEBABEUL;
    return 0;
}
"""


def _parse_intel_hex(hex_text: str) -> Tuple[Dict[int, bytes], Optional[int]]:
    chunks: Dict[int, bytes] = {}
    upper = 0
    entry: Optional[int] = None
    for raw_line in hex_text.splitlines():
        line = raw_line.strip()
        if not line or not line.startswith(":"):
            continue
        count = int(line[1:3], 16)
        addr16 = int(line[3:7], 16)
        rtype = int(line[7:9], 16)
        data = bytes.fromhex(line[9 : 9 + count * 2])
        if rtype == 0x00:
            chunks[upper + addr16] = data
        elif rtype == 0x01:
            break
        elif rtype == 0x02:
            upper = struct.unpack(">H", data)[0] << 4
        elif rtype == 0x04:
            upper = struct.unpack(">H", data)[0] << 16
        elif rtype == 0x05:
            entry = struct.unpack(">I", data)[0]
    return chunks, entry


@pytest.mark.skipif(
    shutil.which("cc65816") is None or not (ROM_DIR / "aim65_neo.raw").is_file(),
    reason="Requires Calypsi 65816 toolchain and built NEO ROMs",
)
@pytest.mark.parametrize("fpu_mode", [0, 1], ids=["sw", "teensy_hw"])
def test_calypsi_c_math32_bindings_e2e(fpu_mode: int) -> None:
    subprocess.run(["make", "math-rom"], cwd=_REPO_ROOT, check=True)
    subprocess.run(["make", "-C", str(CALYPSI_DIR), "lib"], cwd=_REPO_ROOT, check=True)
    assert LIB_OUT.is_file()

    with tempfile.TemporaryDirectory() as td:
        td_path = Path(td)
        c_file = td_path / "test_math32.c"
        o_file = td_path / "test_math32.o"
        hex_file = td_path / "test_math32.hex"
        c_file.write_text(TEST_C_SRC)

        subprocess.run(
            [
                "cc65816",
                "--core=65816",
                "--code-model=large",
                "--data-model=large",
                "-O1",
                f"-I{CALYPSI_DIR / 'include'}",
                "-o",
                str(o_file),
                str(c_file),
            ],
            check=True,
        )
        subprocess.run(
            [
                "ln65816",
                "--hosted",
                "--cstartup=aim65neo",
                "--output-format=intel-hex",
                "-o",
                str(hex_file),
                str(o_file),
                str(LIB_OUT),
                str(LNK_SCM),
            ],
            check=True,
        )

        chunks, entry = _parse_intel_hex(hex_file.read_text())
        assert entry is not None, "Intel HEX missing Start Linear Address (type 05)"

        with AIM65TestHarness.from_rom_dir(str(ROM_DIR), enable_teensy_fpu=(fpu_mode == 1)) as h:
            h.boot()
            h.write_mem(0x00105F, bytes([fpu_mode]))
            for addr, data in chunks.items():
                h.write_mem(addr, data)

            # Mimic SD-DOS launch (native mode, DBR=$1F) so _Stub_exit() executes
            # _neo_exit_restore() and RTLs straight into STP ($DB).
            stub = bytes([
                0x18, 0xFB,             # CLC ; XCE
                0xE2, 0x20,             # SEP #$20
                0xA9, 0x1F,             # LDA #$1F
                0x48, 0xAB,             # PHA ; PLB (DBR = $1F)
                0x22,                   # JSL entry24
                entry & 0xFF,
                (entry >> 8) & 0xFF,
                (entry >> 16) & 0xFF,
                0xDB,                   # STP
            ])
            h.write_mem(0x002000, stub)
            h.cpu.pc = 0x002000
            h.step(2_000_000)
            assert h.cpu.halted, (
                f"Calypsi math32 test did not reach STP "
                f"(PC={h.cpu.pc:06X} DBR={h.cpu.dbr:02X} DPR={h.cpu.dpr:04X})"
            )

            fmt = "<Iiiiii hhhhhh ffff f i ff fff fff ff"
            raw = h.read_mem(0x003000, struct.calcsize(fmt))
            vals = struct.unpack(fmt, raw)
            (
                magic,
                i_mul, i_div, i_mod, i_pow, i_neg,
                i_cmp_lt, i_cmp_eq, i_cmp_gt,
                f_cmp_lt, f_cmp_eq, f_cmp_gt,
                f_add, f_sub, f_mul, f_div,
                f_i2f, i_f2i,
                f_sqrt, f_powi,
                f_sin, f_cos, f_tan,
                f_exp, f_log, f_log10,
                f_atan, f_atan2,
            ) = vals

            assert magic == 0xCAFEBABE
            assert i_mul == 123456 * -789
            assert i_div == -300
            assert i_mod == -100
            assert i_pow == 3 ** 12
            assert i_neg == -424242
            assert (i_cmp_lt, i_cmp_eq, i_cmp_gt) == (-1, 0, 1)
            assert (f_cmp_lt, f_cmp_eq, f_cmp_gt) == (-1, 0, 1)

            assert f_add == pytest.approx(4.25, abs=1e-6)
            assert f_sub == pytest.approx(6.75, abs=1e-6)
            assert f_mul == pytest.approx(-14.0, abs=1e-6)
            assert f_div == pytest.approx(2.75, abs=1e-6)
            assert f_i2f == pytest.approx(-12345.0, abs=1e-4)
            assert i_f2i == -987

            assert f_sqrt == pytest.approx(math.sqrt(2.0), rel=1e-5)
            assert f_powi == pytest.approx(0.125, abs=1e-6)
            assert f_sin == pytest.approx(math.sin(1.0), rel=1e-4)
            assert f_cos == pytest.approx(math.cos(1.0), rel=1e-4)
            assert f_tan == pytest.approx(math.tan(0.5), rel=1e-4)
            assert f_exp == pytest.approx(math.e, rel=1e-4)
            assert f_log == pytest.approx(1.0, rel=1e-4)
            assert f_log10 == pytest.approx(3.0, rel=1e-4)
            assert f_atan == pytest.approx(math.pi / 4.0, rel=1e-4)
            assert f_atan2 == pytest.approx(3.0 * math.pi / 4.0, rel=1e-4)
