"""
Unit and bus-integration tests for the simulated Teensy 4.1 NE Math Co-Processor
(aim65_neo_sim/hal/neo/teensy_fpu.py, mapped at $00:A840-$00:A87F via CPLD T_CS_N).
"""
from __future__ import annotations

import math
import struct
from pathlib import Path

import pytest

from aim65_neo_sim.__main__ import parse_args
from aim65_neo_sim.hal.neo import setup_neo
from aim65_neo_sim.hal.neo.teensy_fpu import (
    CMD_F32_ADD,
    CMD_F32_ATAN,
    CMD_F32_ATAN2,
    CMD_F32_CMP,
    CMD_F32_COS,
    CMD_F32_DIV,
    CMD_F32_EXP,
    CMD_F32_LOG,
    CMD_F32_LOG10,
    CMD_F32_MUL,
    CMD_F32_POW_I,
    CMD_F32_SIN,
    CMD_F32_SQRT,
    CMD_F32_SUB,
    CMD_F32_TAN,
    CMD_F32_TO_I32,
    CMD_I32_CMP,
    CMD_I32_DIVMOD,
    CMD_I32_MUL,
    CMD_I32_NEG,
    CMD_I32_POW,
    CMD_I32_TO_F32,
    CMD_RESET,
    CTRL_CLEAR_ERR,
    CTRL_FTZ_EN,
    FPU_BASE,
    FPU_MAGIC_VALUE,
    FPU_VER_VALUE,
    NEG_INF_BITS,
    POS_INF_BITS,
    QNAN_BITS,
    REG_FPU_A_LO,
    REG_FPU_B_LO,
    REG_FPU_CMD,
    REG_FPU_CTRL,
    REG_FPU_MAGIC,
    REG_FPU_R_LO,
    REG_FPU_STAT,
    REG_FPU_VER,
    STAT_BUSY,
    STAT_ERR,
    STAT_FTZ_ACTIVE,
    TeensyFPUDevice,
)
from aim65_neo_sim.memory import MemoryBus
from aim65_neo_sim.testing import AIM65TestHarness

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_ROM_DIR = REPO_ROOT / "build" / "rom"


def f32_bits(val: float) -> int:
    return struct.unpack("<I", struct.pack("<f", val))[0]


def bits_to_f32(bits: int) -> float:
    return struct.unpack("<f", struct.pack("<I", bits & 0xFFFFFFFF))[0]


def write_u32(mem: MemoryBus, addr: int, val: int) -> None:
    raw = (val & 0xFFFFFFFF).to_bytes(4, "little")
    for i, b in enumerate(raw):
        mem.write(addr + i, b)


def read_u32(mem: MemoryBus, addr: int) -> int:
    return int.from_bytes(bytes(mem.read(addr + i) for i in range(4)), "little")


def read_i32(mem: MemoryBus, addr: int) -> int:
    u = read_u32(mem, addr)
    return u - 0x100000000 if (u & 0x80000000) else u


def exec_op(mem: MemoryBus, cmd: int, a: int, b: int = 0) -> tuple:
    write_u32(mem, FPU_BASE + REG_FPU_A_LO, a)
    write_u32(mem, FPU_BASE + REG_FPU_B_LO, b)
    mem.write(FPU_BASE + REG_FPU_CMD, cmd)
    while mem.read(FPU_BASE + REG_FPU_STAT) & STAT_BUSY:
        pass
    return read_u32(mem, FPU_BASE + REG_FPU_A_LO), read_u32(mem, FPU_BASE + REG_FPU_R_LO)


@pytest.fixture
def fpu_bus():
    mem = MemoryBus(system="neo")
    devs = setup_neo(mem, sd_image=None, enable_teensy_fpu=True)
    return mem, devs["teensy_fpu"]


def test_magic_version_ctrl_and_reserved_registers(fpu_bus):
    mem, fpu = fpu_bus
    assert mem.read(FPU_BASE + REG_FPU_MAGIC) == FPU_MAGIC_VALUE == 0x54
    assert mem.read(FPU_BASE + REG_FPU_VER) == FPU_VER_VALUE == 0x10
    assert mem.read(FPU_BASE + REG_FPU_CTRL) == CTRL_FTZ_EN
    assert mem.read(FPU_BASE + REG_FPU_STAT) == STAT_FTZ_ACTIVE

    for off in (0x11, 0x20, 0x3F):
        assert mem.read(FPU_BASE + off) == 0x00

    mem.write(FPU_BASE + REG_FPU_R_LO, 0xAB)
    assert mem.read(FPU_BASE + REG_FPU_R_LO) == 0x00


def test_integer_opcodes_0_to_4(fpu_bus):
    mem, fpu = fpu_bus

    a, _ = exec_op(mem, CMD_I32_NEG, 123456)
    assert a == (-123456 & 0xFFFFFFFF)
    a, _ = exec_op(mem, CMD_I32_NEG, (-42) & 0xFFFFFFFF)
    assert a == 42

    a, _ = exec_op(mem, CMD_I32_MUL, (-1000) & 0xFFFFFFFF, 2500)
    assert a == (-2_500_000 & 0xFFFFFFFF)

    for num, den, exp_q, exp_r in [
        (7, 2, 3, 1),
        (-7, 2, -3, -1),
        (7, -2, -3, 1),
        (-7, -2, 3, -1),
        (100, 0, 0, 0),
        (-0x80000000, -1, -0x80000000, 0),
    ]:
        q_u, r_u = exec_op(mem, CMD_I32_DIVMOD, num & 0xFFFFFFFF, den & 0xFFFFFFFF)
        assert q_u == (exp_q & 0xFFFFFFFF)
        assert r_u == (exp_r & 0xFFFFFFFF)

    assert exec_op(mem, CMD_I32_POW, 3, 5)[0] == 243
    assert exec_op(mem, CMD_I32_POW, 7, 0)[0] == 1
    assert exec_op(mem, CMD_I32_POW, 2, (-3) & 0xFFFFFFFF)[0] == 0

    assert exec_op(mem, CMD_I32_CMP, (-5) & 0xFFFFFFFF, 3)[1] == 0xFFFF
    assert exec_op(mem, CMD_I32_CMP, 42, 42)[1] == 0x0000
    assert exec_op(mem, CMD_I32_CMP, 100, (-100) & 0xFFFFFFFF)[1] == 0x0001

    assert fpu.op_counts[CMD_I32_DIVMOD] == 6


def test_float_conversions_and_core_ops_5_to_11(fpu_bus):
    mem, _ = fpu_bus

    a, _ = exec_op(mem, CMD_I32_TO_F32, (-12345) & 0xFFFFFFFF)
    assert bits_to_f32(a) == pytest.approx(-12345.0)

    assert exec_op(mem, CMD_F32_TO_I32, f32_bits(3.9))[0] == 3
    assert exec_op(mem, CMD_F32_TO_I32, f32_bits(-3.9))[0] == (-3 & 0xFFFFFFFF)
    assert exec_op(mem, CMD_F32_TO_I32, QNAN_BITS)[0] == 0

    assert bits_to_f32(exec_op(mem, CMD_F32_ADD, f32_bits(2.5), f32_bits(1.5))[0]) == 4.0
    assert bits_to_f32(exec_op(mem, CMD_F32_SUB, f32_bits(2.5), f32_bits(4.0))[0]) == -1.5
    assert bits_to_f32(exec_op(mem, CMD_F32_MUL, f32_bits(-3.5), f32_bits(2.0))[0]) == -7.0
    assert bits_to_f32(exec_op(mem, CMD_F32_DIV, f32_bits(7.5), f32_bits(2.5))[0]) == 3.0

    assert exec_op(mem, CMD_F32_CMP, 0x80000000, 0x00000000)[1] == 0x0000
    assert exec_op(mem, CMD_F32_CMP, f32_bits(-1.0), f32_bits(1.0))[1] == 0xFFFF
    assert exec_op(mem, CMD_F32_CMP, f32_bits(2.0), f32_bits(1.0))[1] == 0x0001


def test_roots_powers_and_transcendentals_12_to_21(fpu_bus):
    mem, _ = fpu_bus

    assert bits_to_f32(exec_op(mem, CMD_F32_SQRT, f32_bits(2.0))[0]) == pytest.approx(math.sqrt(2.0), rel=1e-6)
    assert exec_op(mem, CMD_F32_SQRT, 0x80000000)[0] == 0x80000000
    assert exec_op(mem, CMD_F32_SQRT, f32_bits(-1.0))[0] == QNAN_BITS

    assert bits_to_f32(exec_op(mem, CMD_F32_POW_I, f32_bits(2.0), (-3) & 0xFFFFFFFF)[0]) == 0.125
    assert bits_to_f32(exec_op(mem, CMD_F32_POW_I, f32_bits(3.0), 4)[0]) == 81.0

    assert bits_to_f32(exec_op(mem, CMD_F32_SIN, f32_bits(1.0))[0]) == pytest.approx(math.sin(1.0), rel=1e-6)
    assert bits_to_f32(exec_op(mem, CMD_F32_COS, f32_bits(1.0))[0]) == pytest.approx(math.cos(1.0), rel=1e-6)
    assert bits_to_f32(exec_op(mem, CMD_F32_TAN, f32_bits(1.0))[0]) == pytest.approx(math.tan(1.0), rel=1e-6)
    assert exec_op(mem, CMD_F32_SIN, 0x80000000)[0] == 0x80000000
    assert exec_op(mem, CMD_F32_TAN, 0x80000000)[0] == 0x80000000

    assert bits_to_f32(exec_op(mem, CMD_F32_EXP, f32_bits(1.0))[0]) == pytest.approx(math.e, rel=1e-6)
    assert exec_op(mem, CMD_F32_EXP, f32_bits(100.0))[0] == POS_INF_BITS
    assert exec_op(mem, CMD_F32_EXP, f32_bits(-100.0))[0] == 0x00000000

    assert bits_to_f32(exec_op(mem, CMD_F32_LOG, f32_bits(math.e))[0]) == pytest.approx(1.0, rel=1e-6)
    assert bits_to_f32(exec_op(mem, CMD_F32_LOG10, f32_bits(1000.0))[0]) == pytest.approx(3.0, rel=1e-6)
    assert exec_op(mem, CMD_F32_LOG, 0x00000000)[0] == NEG_INF_BITS
    assert exec_op(mem, CMD_F32_LOG, 0x80000000)[0] == NEG_INF_BITS
    assert exec_op(mem, CMD_F32_LOG, f32_bits(-2.0))[0] == QNAN_BITS
    assert exec_op(mem, CMD_F32_LOG10, 0x00000000)[0] == NEG_INF_BITS
    assert exec_op(mem, CMD_F32_LOG10, f32_bits(-2.0))[0] == QNAN_BITS

    assert bits_to_f32(exec_op(mem, CMD_F32_ATAN, f32_bits(1.0))[0]) == pytest.approx(math.pi / 4.0, rel=1e-6)
    assert exec_op(mem, CMD_F32_ATAN, 0x80000000)[0] == 0x80000000
    assert bits_to_f32(exec_op(mem, CMD_F32_ATAN2, f32_bits(1.0), f32_bits(-1.0))[0]) == pytest.approx(3.0 * math.pi / 4.0, rel=1e-6)


def test_ieee754_edge_cases_and_subnormal_ftz(fpu_bus):
    mem, _ = fpu_bus

    assert exec_op(mem, CMD_F32_ADD, 0x80000000, 0x80000000)[0] == 0x80000000

    assert exec_op(mem, CMD_F32_DIV, 0x00000000, 0x00000000)[0] == QNAN_BITS
    assert exec_op(mem, CMD_F32_DIV, f32_bits(1.0), 0x00000000)[0] == POS_INF_BITS
    assert exec_op(mem, CMD_F32_DIV, f32_bits(-1.0), 0x00000000)[0] == NEG_INF_BITS
    assert exec_op(mem, CMD_F32_DIV, f32_bits(1.0), 0x80000000)[0] == NEG_INF_BITS

    assert exec_op(mem, CMD_F32_SUB, POS_INF_BITS, POS_INF_BITS)[0] == QNAN_BITS
    assert exec_op(mem, CMD_F32_SIN, POS_INF_BITS)[0] == QNAN_BITS
    assert exec_op(mem, CMD_F32_COS, NEG_INF_BITS)[0] == QNAN_BITS
    assert exec_op(mem, CMD_F32_TAN, POS_INF_BITS)[0] == QNAN_BITS

    sub_pos = 0x00000001
    sub_neg = 0x80000001
    assert exec_op(mem, CMD_F32_ADD, sub_pos, 0x00000000)[0] == 0x00000000
    assert exec_op(mem, CMD_F32_ADD, sub_neg, 0x80000000)[0] == 0x80000000

    mem.write(FPU_BASE + REG_FPU_CTRL, 0x00)
    assert (mem.read(FPU_BASE + REG_FPU_STAT) & STAT_FTZ_ACTIVE) == 0
    assert exec_op(mem, CMD_F32_ADD, sub_pos, 0x00000000)[0] == sub_pos

    mem.write(FPU_BASE + REG_FPU_CMD, CMD_RESET)
    assert (mem.read(FPU_BASE + REG_FPU_STAT) & STAT_FTZ_ACTIVE) == STAT_FTZ_ACTIVE
    assert read_u32(mem, FPU_BASE + REG_FPU_A_LO) == 0


def test_invalid_opcode_err_bit_and_clear(fpu_bus):
    mem, _ = fpu_bus
    mem.write(FPU_BASE + REG_FPU_CMD, 22)
    assert mem.read(FPU_BASE + REG_FPU_STAT) & STAT_ERR

    mem.write(FPU_BASE + REG_FPU_CTRL, CTRL_FTZ_EN | CTRL_CLEAR_ERR)
    assert (mem.read(FPU_BASE + REG_FPU_STAT) & STAT_ERR) == 0

    mem.write(FPU_BASE + REG_FPU_CMD, 0xFE)
    assert mem.read(FPU_BASE + REG_FPU_STAT) & STAT_ERR
    exec_op(mem, CMD_I32_NEG, 1)
    assert (mem.read(FPU_BASE + REG_FPU_STAT) & STAT_ERR) == 0


def test_busy_cycles_and_force_busy_polls():
    mem = MemoryBus(system="neo")
    devs = setup_neo(mem, sd_image=None, enable_teensy_fpu=True, teensy_busy_cycles=3)
    fpu: TeensyFPUDevice = devs["teensy_fpu"]

    write_u32(mem, FPU_BASE + REG_FPU_A_LO, f32_bits(9.0))
    mem.write(FPU_BASE + REG_FPU_CMD, CMD_F32_SQRT)

    assert (mem.read(FPU_BASE + REG_FPU_STAT) & STAT_BUSY) == STAT_BUSY
    assert (mem.read(FPU_BASE + REG_FPU_STAT) & STAT_BUSY) == STAT_BUSY
    assert (mem.read(FPU_BASE + REG_FPU_STAT) & STAT_BUSY) == STAT_BUSY
    assert (mem.read(FPU_BASE + REG_FPU_STAT) & STAT_BUSY) == 0
    assert bits_to_f32(read_u32(mem, FPU_BASE + REG_FPU_A_LO)) == 3.0

    fpu.busy_cycles = 0
    fpu.force_busy_polls(2)
    assert (mem.read(FPU_BASE + REG_FPU_STAT) & STAT_BUSY) == STAT_BUSY
    assert (mem.read(FPU_BASE + REG_FPU_STAT) & STAT_BUSY) == STAT_BUSY
    assert (mem.read(FPU_BASE + REG_FPU_STAT) & STAT_BUSY) == 0


def test_open_bus_ff_when_disabled_and_bank0_isolation():
    mem = MemoryBus(system="neo")
    devs = setup_neo(mem, sd_image=None, enable_teensy_fpu=False)
    assert devs["teensy_fpu"] is None

    assert mem.read(FPU_BASE + REG_FPU_MAGIC) == 0xFF
    assert mem.read(FPU_BASE + REG_FPU_STAT) == 0xFF

    mem.write(FPU_BASE + REG_FPU_A_LO, 0x42)
    assert mem.read(FPU_BASE + REG_FPU_A_LO) == 0xFF
    assert mem.ram[FPU_BASE + REG_FPU_A_LO] == 0x00

    mem.write(0x01A840, 0x5A)
    assert mem.read(0x01A840) == 0x5A


def test_cli_flags_teensy_fpu():
    args_default = parse_args(["--system", "neo", "rom.raw", "$200000"])
    assert args_default.teensy_fpu is True

    args_off = parse_args(["--system", "neo", "--no-teensy-fpu", "rom.raw", "$200000"])
    assert args_off.teensy_fpu is False

    args_on = parse_args(["--system", "neo", "--teensy-fpu", "rom.raw", "$200000"])
    assert args_on.teensy_fpu is True


def test_harness_exposes_teensy_fpu_and_open_bus_toggle():
    if not (DEFAULT_ROM_DIR / "Bank20_Monitor.raw").is_file():
        pytest.skip("build/rom images not built")

    with AIM65TestHarness.from_rom_dir(
        str(DEFAULT_ROM_DIR), enable_teensy_fpu=True, teensy_busy_cycles=1
    ) as h:
        assert h.teensy_fpu is not None
        assert h.read_mem(FPU_BASE + REG_FPU_MAGIC, 1) == b"\x54"
        h.force_fpu_busy_polls(2)
        assert (h.read_mem(FPU_BASE + REG_FPU_STAT, 1)[0] & STAT_BUSY) == STAT_BUSY
        assert (h.read_mem(FPU_BASE + REG_FPU_STAT, 1)[0] & STAT_BUSY) == STAT_BUSY
        assert (h.read_mem(FPU_BASE + REG_FPU_STAT, 1)[0] & STAT_BUSY) == 0

    with AIM65TestHarness.from_rom_dir(
        str(DEFAULT_ROM_DIR), enable_teensy_fpu=False
    ) as h_off:
        assert h_off.teensy_fpu is None
        assert h_off.read_mem(FPU_BASE + REG_FPU_MAGIC, 1) == b"\xff"
