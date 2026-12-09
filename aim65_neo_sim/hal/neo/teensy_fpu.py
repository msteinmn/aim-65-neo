"""
AIM-65 NEO Teensy 4.1 NE Math Co-Processor (Hardware FPU)
Memory-mapped at $00:A840-$00:A87F via CPLD T_CS_N (PIN_69).

Register Map (64-byte Bank $00 window, little-endian):
  $00-$03 ($A840-$A843) : FPU_A (R/W) — 32-bit Operand A / Primary Result
  $04-$07 ($A844-$A847) : FPU_B (R/W) — 32-bit Operand B
  $08-$0B ($A848-$A84B) : FPU_R (R)   — 32-bit Secondary Result (DIVMOD rem / CMP)
  $0C     ($A84C)       : FPU_CMD (W) — Opcode 0..21 (matches Math_ROM slot) or $FF reset
  $0D     ($A84D)       : FPU_STAT (R)— Bit 7=BUSY, Bit 1=FTZ_ACTIVE, Bit 0=ERR
  $0E     ($A84E)       : FPU_MAGIC(R)— Fixed $54 ('T') presence signature
  $0F     ($A84F)       : FPU_VER (R) — Protocol version $10 (v1.0)
  $10     ($A850)       : FPU_CTRL(RW)— Bit 0=FTZ_EN (default 1), Bit 1=CLEAR_ERR (W1C)
  $11-$3F ($A851-$A87F) : Reserved (reads $00)
"""
from __future__ import annotations

import math
import struct
from typing import Dict

from ..base import HALDevice

FPU_BASE = 0xA840
FPU_SIZE = 64

REG_FPU_A_LO  = 0x00
REG_FPU_A_HI  = 0x02
REG_FPU_B_LO  = 0x04
REG_FPU_B_HI  = 0x06
REG_FPU_R_LO  = 0x08
REG_FPU_R_HI  = 0x0A
REG_FPU_CMD   = 0x0C
REG_FPU_STAT  = 0x0D
REG_FPU_MAGIC = 0x0E
REG_FPU_VER   = 0x0F
REG_FPU_CTRL  = 0x10

FPU_MAGIC_VALUE = 0x54  # 'T'
FPU_VER_VALUE   = 0x10  # v1.0

STAT_BUSY       = 0x80
STAT_FTZ_ACTIVE = 0x02
STAT_ERR        = 0x01

CTRL_FTZ_EN     = 0x01
CTRL_CLEAR_ERR  = 0x02

CMD_I32_NEG     = 0
CMD_I32_MUL     = 1
CMD_I32_DIVMOD  = 2
CMD_I32_POW     = 3
CMD_I32_CMP     = 4
CMD_I32_TO_F32  = 5
CMD_F32_TO_I32  = 6
CMD_F32_ADD     = 7
CMD_F32_SUB     = 8
CMD_F32_MUL     = 9
CMD_F32_DIV     = 10
CMD_F32_CMP     = 11
CMD_F32_SQRT    = 12
CMD_F32_POW_I   = 13
CMD_F32_SIN     = 14
CMD_F32_COS     = 15
CMD_F32_TAN     = 16
CMD_F32_EXP     = 17
CMD_F32_LOG     = 18
CMD_F32_LOG10   = 19
CMD_F32_ATAN    = 20
CMD_F32_ATAN2   = 21
CMD_RESET       = 0xFF

QNAN_BITS = 0x7FC00000
POS_INF_BITS = 0x7F800000
NEG_INF_BITS = 0xFF800000


def _u32_to_i32(u: int) -> int:
    u &= 0xFFFFFFFF
    return u - 0x100000000 if (u & 0x80000000) else u


def _ftz_u32(bits: int, ftz: bool) -> int:
    bits &= 0xFFFFFFFF
    if ftz and (bits & 0x7F800000) == 0 and (bits & 0x007FFFFF) != 0:
        return bits & 0x80000000
    return bits


def _u32_to_f32(bits: int, ftz: bool) -> float:
    bits = _ftz_u32(bits, ftz)
    return struct.unpack("<f", struct.pack("<I", bits))[0]


def _f32_to_u32(val: float, ftz: bool) -> int:
    if math.isnan(val):
        return QNAN_BITS
    try:
        bits = struct.unpack("<I", struct.pack("<f", val))[0]
    except OverflowError:
        bits = NEG_INF_BITS if math.copysign(1.0, val) < 0.0 else POS_INF_BITS
    return _ftz_u32(bits, ftz)


def _is_neg_zero(val: float) -> bool:
    return val == 0.0 and math.copysign(1.0, val) < 0.0


class OpenBusDevice(HALDevice):
    """
    Models an unpopulated CPLD-decoded peripheral slot (such as an unpopulated
    Teensy 4.1 NE on T_CS_N): blocks SRAM, returns $FF on reads, ignores writes.
    """

    def __init__(self, base: int = FPU_BASE, size: int = FPU_SIZE, name: str = "OPEN_BUS") -> None:
        super().__init__(base=base, size=size, name=name)

    def read(self, addr: int) -> int:
        return 0xFF

    def write(self, addr: int, value: int) -> None:
        return

    def reset(self) -> None:
        return


class TeensyFPUDevice(HALDevice):
    """Simulated Teensy 4.1 NE Hardware FPU mapped at $00:A840-$00:A87F."""

    def __init__(
        self,
        base: int = FPU_BASE,
        busy_cycles: int = 0,
        name: str = "TEENSY_FPU",
    ) -> None:
        super().__init__(base=base, size=FPU_SIZE, name=name)
        self.busy_cycles = max(0, int(busy_cycles))
        self.op_counts: Dict[int, int] = {}
        self.mmio_reads = 0
        self.mmio_writes = 0
        self._forced_busy_polls = 0
        self.reset()

    def reset(self) -> None:
        self.regs = bytearray(12)  # [0..3]=A, [4..7]=B, [8..11]=R
        self.ftz_en = True
        self.err = False
        self._busy_remaining = 0
        self._forced_busy_polls = 0
        self.op_counts.clear()

    def force_busy_polls(self, count: int) -> None:
        """Force the next `count` FPU_STAT reads (or next command) to report BUSY."""
        self._forced_busy_polls = max(0, int(count))
        self._busy_remaining = max(self._busy_remaining, self._forced_busy_polls)

    def _get_u32(self, off: int) -> int:
        return int.from_bytes(self.regs[off:off + 4], "little")

    def _set_u32(self, off: int, val: int) -> None:
        self.regs[off:off + 4] = (val & 0xFFFFFFFF).to_bytes(4, "little")

    def read(self, addr: int) -> int:
        self.mmio_reads += 1
        offset = (addr - self.base) & 0x3F
        if 0x00 <= offset <= 0x0B:
            return self.regs[offset]
        if offset == REG_FPU_STAT:
            busy = STAT_BUSY if self._busy_remaining > 0 else 0x00
            if self._busy_remaining > 0:
                self._busy_remaining -= 1
            return (
                busy
                | (STAT_FTZ_ACTIVE if self.ftz_en else 0x00)
                | (STAT_ERR if self.err else 0x00)
            )
        if offset == REG_FPU_MAGIC:
            return FPU_MAGIC_VALUE
        if offset == REG_FPU_VER:
            return FPU_VER_VALUE
        if offset == REG_FPU_CTRL:
            return CTRL_FTZ_EN if self.ftz_en else 0x00
        return 0x00

    def write(self, addr: int, value: int) -> None:
        self.mmio_writes += 1
        offset = (addr - self.base) & 0x3F
        value &= 0xFF
        if 0x00 <= offset <= 0x07:
            self.regs[offset] = value
        elif offset == REG_FPU_CMD:
            self._execute(value)
        elif offset == REG_FPU_CTRL:
            self.ftz_en = bool(value & CTRL_FTZ_EN)
            if value & CTRL_CLEAR_ERR:
                self.err = False

    def _execute(self, cmd: int) -> None:
        if cmd == CMD_RESET:
            self.regs[:] = b"\x00" * 12
            self.ftz_en = True
            self.err = False
            self._busy_remaining = 0
            return

        if cmd > CMD_F32_ATAN2:
            self.err = True
            return

        self.err = False
        self.op_counts[cmd] = self.op_counts.get(cmd, 0) + 1
        if self._forced_busy_polls > 0:
            self._busy_remaining = self._forced_busy_polls
            self._forced_busy_polls = 0
        else:
            self._busy_remaining = self.busy_cycles

        a_u = self._get_u32(0)
        b_u = self._get_u32(4)
        a_i = _u32_to_i32(a_u)
        b_i = _u32_to_i32(b_u)
        a_f = _u32_to_f32(a_u, self.ftz_en)
        b_f = _u32_to_f32(b_u, self.ftz_en)

        # --- 32-bit Signed Integer Ops (0..4) ---
        if cmd == CMD_I32_NEG:
            self._set_u32(0, (-a_i) & 0xFFFFFFFF)

        elif cmd == CMD_I32_MUL:
            self._set_u32(0, (a_i * b_i) & 0xFFFFFFFF)

        elif cmd == CMD_I32_DIVMOD:
            if b_i == 0:
                q, r = 0, 0
            elif a_i == -0x80000000 and b_i == -1:
                q, r = -0x80000000, 0
            else:
                q = int(a_i / b_i)  # Truncates toward zero
                r = a_i - q * b_i
            self._set_u32(0, q)
            self._set_u32(8, r)

        elif cmd == CMD_I32_POW:
            if b_i < 0:
                res = 0
            else:
                res = 1
                base = a_i & 0xFFFFFFFF
                exp = b_i
                while exp > 0:
                    if exp & 1:
                        res = (res * base) & 0xFFFFFFFF
                    base = (base * base) & 0xFFFFFFFF
                    exp >>= 1
            self._set_u32(0, res)

        elif cmd == CMD_I32_CMP:
            cmp_res = 0xFFFF if a_i < b_i else (0x0001 if a_i > b_i else 0x0000)
            self._set_u32(8, cmp_res)

        # --- IEEE-754 Single-Precision Conversions & Core Ops (5..11) ---
        elif cmd == CMD_I32_TO_F32:
            self._set_u32(0, _f32_to_u32(float(a_i), self.ftz_en))

        elif cmd == CMD_F32_TO_I32:
            if math.isnan(a_f):
                res = 0
            elif math.isinf(a_f):
                res = -0x80000000 if a_f < 0.0 else 0x7FFFFFFF
            else:
                t = int(math.trunc(a_f))
                if t > 0x7FFFFFFF:
                    res = 0x7FFFFFFF
                elif t < -0x80000000:
                    res = -0x80000000
                else:
                    res = t
            self._set_u32(0, res)

        elif cmd == CMD_F32_ADD:
            if _is_neg_zero(a_f) and _is_neg_zero(b_f):
                self._set_u32(0, 0x80000000)
            else:
                self._set_u32(0, _f32_to_u32(a_f + b_f, self.ftz_en))

        elif cmd == CMD_F32_SUB:
            if _is_neg_zero(a_f) and (b_f == 0.0 and not _is_neg_zero(b_f)):
                self._set_u32(0, 0x80000000)
            else:
                self._set_u32(0, _f32_to_u32(a_f - b_f, self.ftz_en))

        elif cmd == CMD_F32_MUL:
            self._set_u32(0, _f32_to_u32(a_f * b_f, self.ftz_en))

        elif cmd == CMD_F32_DIV:
            if math.isnan(a_f) or math.isnan(b_f):
                self._set_u32(0, QNAN_BITS)
            elif b_f == 0.0:
                if a_f == 0.0:
                    self._set_u32(0, QNAN_BITS)
                else:
                    neg = (a_u ^ b_u) & 0x80000000
                    self._set_u32(0, neg | POS_INF_BITS)
            else:
                self._set_u32(0, _f32_to_u32(a_f / b_f, self.ftz_en))

        elif cmd == CMD_F32_CMP:
            if math.isnan(a_f) or math.isnan(b_f):
                cmp_res = 0x0000
            else:
                af = 0.0 if a_f == 0.0 else a_f
                bf = 0.0 if b_f == 0.0 else b_f
                cmp_res = 0xFFFF if af < bf else (0x0001 if af > bf else 0x0000)
            self._set_u32(8, cmp_res)

        # --- Roots, Powers & Transcendentals (12..21) ---
        elif cmd == CMD_F32_SQRT:
            if math.isnan(a_f) or a_f < 0.0:
                self._set_u32(0, QNAN_BITS)
            elif a_f == 0.0:
                self._set_u32(0, a_u & 0x80000000)
            else:
                self._set_u32(0, _f32_to_u32(math.sqrt(a_f), self.ftz_en))

        elif cmd == CMD_F32_POW_I:
            if b_i == 0:
                self._set_u32(0, _f32_to_u32(1.0, self.ftz_en))
            elif math.isnan(a_f):
                self._set_u32(0, QNAN_BITS)
            else:
                try:
                    res = a_f ** b_i
                except ZeroDivisionError:
                    sign_neg = (math.copysign(1.0, a_f) < 0.0) and ((b_i & 1) != 0)
                    res = -math.inf if sign_neg else math.inf
                except OverflowError:
                    sign_neg = (math.copysign(1.0, a_f) < 0.0) and ((b_i & 1) != 0)
                    res = -math.inf if sign_neg else math.inf
                self._set_u32(0, _f32_to_u32(res, self.ftz_en))

        elif cmd == CMD_F32_SIN:
            if math.isnan(a_f) or math.isinf(a_f):
                self._set_u32(0, QNAN_BITS)
            elif a_f == 0.0:
                self._set_u32(0, a_u & 0x80000000)
            else:
                self._set_u32(0, _f32_to_u32(math.sin(a_f), self.ftz_en))

        elif cmd == CMD_F32_COS:
            if math.isnan(a_f) or math.isinf(a_f):
                self._set_u32(0, QNAN_BITS)
            else:
                self._set_u32(0, _f32_to_u32(math.cos(a_f), self.ftz_en))

        elif cmd == CMD_F32_TAN:
            if math.isnan(a_f) or math.isinf(a_f):
                self._set_u32(0, QNAN_BITS)
            elif a_f == 0.0:
                self._set_u32(0, a_u & 0x80000000)
            else:
                self._set_u32(0, _f32_to_u32(math.tan(a_f), self.ftz_en))

        elif cmd == CMD_F32_EXP:
            if math.isnan(a_f):
                self._set_u32(0, QNAN_BITS)
            else:
                try:
                    res = math.exp(a_f)
                except OverflowError:
                    res = math.inf
                self._set_u32(0, _f32_to_u32(res, self.ftz_en))

        elif cmd == CMD_F32_LOG:
            if math.isnan(a_f) or a_f < 0.0:
                self._set_u32(0, QNAN_BITS)
            elif a_f == 0.0:
                self._set_u32(0, NEG_INF_BITS)
            else:
                self._set_u32(0, _f32_to_u32(math.log(a_f), self.ftz_en))

        elif cmd == CMD_F32_LOG10:
            if math.isnan(a_f) or a_f < 0.0:
                self._set_u32(0, QNAN_BITS)
            elif a_f == 0.0:
                self._set_u32(0, NEG_INF_BITS)
            else:
                self._set_u32(0, _f32_to_u32(math.log10(a_f), self.ftz_en))

        elif cmd == CMD_F32_ATAN:
            if math.isnan(a_f):
                self._set_u32(0, QNAN_BITS)
            elif a_f == 0.0:
                self._set_u32(0, a_u & 0x80000000)
            else:
                self._set_u32(0, _f32_to_u32(math.atan(a_f), self.ftz_en))

        elif cmd == CMD_F32_ATAN2:
            if math.isnan(a_f) or math.isnan(b_f):
                self._set_u32(0, QNAN_BITS)
            else:
                self._set_u32(0, _f32_to_u32(math.atan2(a_f, b_f), self.ftz_en))
