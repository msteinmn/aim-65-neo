"""
NWasm65-Sim CPU Core — WDC W65C816
Supports both Emulation Mode (E=1) and Native Mode (E=0) with independent
24-bit Program Bank (PBR), Data Bank (DBR), and Direct Page (D) registers.
"""
from __future__ import annotations
from typing import TYPE_CHECKING, Optional

from ..config import (
    REVERSE_OPCODES_65C816, MODE_SIZE_65C816,
    IMP, ACC, IMM, ZP, ZPX, ZPY, ABS, ABX, ABY,
    IND, IDX, IDY, ZPI, REL, REL_LONG, ZPR, AIX,
    ABS_LONG, ABX_LONG, IDL, IDY_LONG, SR, SRI_Y, BMR, PEA_ABS, PHK_IM,
    STACK_PAGE, RESET_VECTOR_LO, RESET_VECTOR_HI,
    NMI_VECTOR_LO, NMI_VECTOR_HI, IRQ_VECTOR_LO, IRQ_VECTOR_HI,
    COP_VECTOR_LO, COP_VECTOR_HI,
    NATIVE_COP_LO, NATIVE_COP_HI, NATIVE_BRK_LO, NATIVE_BRK_HI,
    NATIVE_NMI_LO, NATIVE_NMI_HI,
    FLAG_C, FLAG_Z, FLAG_I, FLAG_D, FLAG_N, FLAG_V,
    FLAG_X, FLAG_M, FLAG_E, FLAG_B, FLAG_U
)

if TYPE_CHECKING:
    from ..memory import MemoryBus


class HaltReason:
    NONE = "running"
    WAI = "WAI encountered"
    STP = "STP encountered"
    ILLEGAL_OPCODE = "Illegal opcode"
    BAD_RESET_VECTOR = "Bad reset vector"
    MAX_STEPS = "Max steps exceeded"
    BREAKPOINT = "Breakpoint hit"


class CPU65C816:
    """WDC W65C816 processor core."""

    def __init__(self, mem: MemoryBus) -> None:
        self.stack_depth = 0
        self.mem = mem
        self.single_step_enabled = False
        self.ss_range_start = 0x0200
        self.ss_range_end = 0x9FFF

        # Registers
        self.a: int = 0x0000
        self.x: int = 0x0000
        self.y: int = 0x0000
        self.sp: int = 0x01FF
        self.dp: int = 0x0000
        self.pc: int = 0x000000      # 24-bit: (PBR << 16) | PC16
        self.p: int = FLAG_I | FLAG_X | FLAG_M
        self.db: int = 0x00          # 8-bit Data Bank Register (DBR)
        self.e: bool = True          # Emulation mode flag (E=1 on reset)

        # State
        self.halted: bool = False
        self.halt_reason: str = HaltReason.NONE
        self.step_count: int = 0
        self.irq_check = None
        self._cpld = getattr(mem, "cpld", None)
        self._dispatch_table = self._build_dispatch_table()

    def _build_dispatch_table(self) -> list:
        m_imm = {"LDA", "ADC", "SBC", "AND", "ORA", "EOR", "CMP", "BIT"}
        x_imm = {"LDX", "LDY", "CPX", "CPY"}
        table = [None] * 256
        for opcode in range(256):
            lookup = REVERSE_OPCODES_65C816.get(opcode)
            if lookup is None:
                continue
            mnemonic, mode = lookup
            handler = getattr(self, f"_op_{mnemonic}", None)
            if mode == IMM:
                if mnemonic in m_imm:
                    kind = 1  # 2 operand bytes when M=0 (native 16-bit A), else 1
                    base = 1
                elif mnemonic in x_imm:
                    kind = 2  # 2 operand bytes when X=0 (native 16-bit X/Y), else 1
                    base = 1
                else:
                    kind = 0
                    base = MODE_SIZE_65C816.get(mode, 1) - 1
            else:
                kind = 0
                base = MODE_SIZE_65C816.get(mode, 1) - 1
            table[opcode] = (handler, mode, base, kind, mnemonic)
        return table

    @property
    def _in_emulation_mode(self) -> bool:
        return self.e

    @property
    def is_native_mode(self) -> bool:
        return not self.e

    @property
    def pbr(self) -> int:
        return (self.pc >> 16) & 0xFF

    @property
    def is_accumulator_16bit(self) -> bool:
        if self.is_native_mode:
            return (self.p & FLAG_M) == 0
        return False

    @property
    def is_index_16bit(self) -> bool:
        if self.is_native_mode:
            return (self.p & FLAG_X) == 0
        return False

    def reset(self) -> None:
        if hasattr(self.mem, "reset"):
            self.mem.reset()

        self.e = True
        self.p = FLAG_I | FLAG_X | FLAG_M
        self.a = 0x0000
        self.x = 0x0000
        self.y = 0x0000
        self.sp = 0x01FF
        self.dp = 0x0000
        self.db = 0x00
        self.pc = 0x000000
        self.halted = False
        self.halt_reason = HaltReason.NONE
        self.step_count = 0

        lo = self.mem.read(RESET_VECTOR_LO)
        hi = self.mem.read(RESET_VECTOR_HI)
        self.pc = (hi << 8) | lo

        if self.pc == 0x0000 and self.mem.read(0x0000) == 0x00:
            self._halt(HaltReason.BAD_RESET_VECTOR)

    def _push_8(self, value: int) -> None:
        if self.e:
            addr = 0x0100 | (self.sp & 0xFF)
            self.mem.write(addr, value & 0xFF)
            self.sp = 0x0100 | ((self.sp - 1) & 0xFF)
        else:
            addr = self.sp & 0xFFFF
            self.mem.write(addr, value & 0xFF)
            self.sp = (self.sp - 1) & 0xFFFF

    def _pop_8(self) -> int:
        if self.e:
            self.sp = 0x0100 | ((self.sp + 1) & 0xFF)
            addr = self.sp
        else:
            self.sp = (self.sp + 1) & 0xFFFF
            addr = self.sp
        val = self.mem.read(addr)
        if val is None:
            print(f"[ERROR] Read returned None from stack address ${addr:04X} (SP=${self.sp:04X})")
            return 0xFF
        return val & 0xFF

    def _push_16(self, value: int) -> None:
        self._push_8((value >> 8) & 0xFF)
        self._push_8(value & 0xFF)

    def _pop_16(self) -> int:
        lo = self._pop_8()
        hi = self._pop_8()
        return (hi << 8) | lo

    def _set_nz_8(self, value: int) -> None:
        value &= 0xFF
        self.p = (self.p & ~(FLAG_N | FLAG_Z)) | \
                 (FLAG_N if value & 0x80 else 0) | \
                 (FLAG_Z if value == 0 else 0)

    def _set_nz_16(self, value: int) -> None:
        value &= 0xFFFF
        self.p = (self.p & ~(FLAG_N | FLAG_Z)) | \
                 (FLAG_N if value & 0x8000 else 0) | \
                 (FLAG_Z if value == 0 else 0)

    def _get_flag(self, mask: int) -> bool:
        return bool(self.p & mask)

    def _set_flag(self, mask: int, val: bool) -> None:
        if val:
            self.p |= mask
        else:
            self.p &= ~mask

    def _dp_addr(self, offset: int) -> int:
        """Compute Direct Page address in Bank $00 (with page wrap in Emulation Mode if DL==0)."""
        if self.e and (self.dp & 0xFF) == 0:
            return (self.dp & 0xFF00) | (offset & 0xFF)
        return (self.dp + offset) & 0xFFFF

    def _read_dp_16(self, offset: int) -> int:
        lo_addr = self._dp_addr(offset)
        hi_addr = self._dp_addr(offset + 1)
        return (self.mem.read(hi_addr) << 8) | self.mem.read(lo_addr)

    def _read_dp_24(self, offset: int) -> int:
        lo = self.mem.read(self._dp_addr(offset))
        mid = self.mem.read(self._dp_addr(offset + 1))
        hi = self.mem.read(self._dp_addr(offset + 2))
        return (hi << 16) | (mid << 8) | lo

    def _data_bank_addr(self, addr_16: int) -> int:
        """Combine 16-bit offset with Data Bank Register (DBR), preserved in both Native and Emulation Mode."""
        return (addr_16 & 0xFFFF) | ((self.db & 0xFF) << 16)

    def _prog_bank_addr(self, addr_16: int) -> int:
        """Combine 16-bit target with Program Bank Register (PBR), preserved in both Native and Emulation Mode."""
        return (addr_16 & 0xFFFF) | (self.pc & 0xFF0000)

    def _pc_offset(self, delta: int) -> int:
        """Read sequential instruction bytes within the current 64 KB Program Bank."""
        return (self.pc & 0xFF0000) | (((self.pc & 0xFFFF) + delta) & 0xFFFF)

    def _resolve_addr(self, mode: str) -> int:
        """Resolve effective data address."""
        x_val = (self.x & 0xFF) if not self.is_index_16bit else (self.x & 0xFFFF)
        y_val = (self.y & 0xFF) if not self.is_index_16bit else (self.y & 0xFFFF)

        if mode == ZP:
            return self._dp_addr(self.mem.read(self._pc_offset(1)))
        elif mode == ZPX:
            return self._dp_addr(self.mem.read(self._pc_offset(1)) + x_val)
        elif mode == ZPY:
            return self._dp_addr(self.mem.read(self._pc_offset(1)) + y_val)
        elif mode == ABS:
            lo = self.mem.read(self._pc_offset(1))
            hi = self.mem.read(self._pc_offset(2))
            return self._data_bank_addr((hi << 8) | lo)
        elif mode == ABX:
            base = (self.mem.read(self._pc_offset(2)) << 8) | self.mem.read(self._pc_offset(1))
            if self.e:
                return (base + x_val) & 0xFFFF
            return (((self.db << 16) | base) + x_val) & 0xFFFFFF
        elif mode == ABY:
            base = (self.mem.read(self._pc_offset(2)) << 8) | self.mem.read(self._pc_offset(1))
            if self.e:
                return (base + y_val) & 0xFFFF
            return (((self.db << 16) | base) + y_val) & 0xFFFFFF
        elif mode == IDX:
            dp_off = (self.mem.read(self._pc_offset(1)) + x_val) & (0xFF if self.e else 0xFFFF)
            ptr_16 = self._read_dp_16(dp_off)
            return self._data_bank_addr(ptr_16)
        elif mode == IDY:
            dp_off = self.mem.read(self._pc_offset(1))
            base = self._read_dp_16(dp_off)
            if self.e:
                return (base + y_val) & 0xFFFF
            return (((self.db << 16) | base) + y_val) & 0xFFFFFF
        elif mode == ZPI:
            dp_off = self.mem.read(self._pc_offset(1))
            return self._data_bank_addr(self._read_dp_16(dp_off))
        elif mode == IND:
            ptr = (self.mem.read(self._pc_offset(2)) << 8) | self.mem.read(self._pc_offset(1))
            lo = self.mem.read(ptr)
            hi = self.mem.read((ptr + 1) & 0xFFFF)
            return self._prog_bank_addr((hi << 8) | lo)
        elif mode == AIX:
            ptr_base = (self.mem.read(self._pc_offset(2)) << 8) | self.mem.read(self._pc_offset(1))
            ptr = (ptr_base + x_val) & 0xFFFF
            lo = self.mem.read(self._prog_bank_addr(ptr))
            hi = self.mem.read(self._prog_bank_addr((ptr + 1) & 0xFFFF))
            return self._prog_bank_addr((hi << 8) | lo)
        elif mode == REL:
            offset = self.mem.read(self._pc_offset(1))
            if offset & 0x80:
                offset -= 256
            return self._prog_bank_addr(((self.pc & 0xFFFF) + 2 + offset) & 0xFFFF)
        elif mode == REL_LONG:
            offset = (self.mem.read(self._pc_offset(2)) << 8) | self.mem.read(self._pc_offset(1))
            if offset & 0x8000:
                offset -= 0x10000
            return self._prog_bank_addr(((self.pc & 0xFFFF) + 3 + offset) & 0xFFFF)
        elif mode == ZPR:
            offset = self.mem.read(self._pc_offset(2))
            if offset & 0x80:
                offset -= 256
            return self._prog_bank_addr(((self.pc & 0xFFFF) + 3 + offset) & 0xFFFF)
        elif mode == ABS_LONG:
            lo = self.mem.read(self._pc_offset(1))
            mid = self.mem.read(self._pc_offset(2))
            hi = self.mem.read(self._pc_offset(3))
            return (hi << 16) | (mid << 8) | lo
        elif mode == ABX_LONG:
            base = (self.mem.read(self._pc_offset(3)) << 16) | (self.mem.read(self._pc_offset(2)) << 8) | self.mem.read(self._pc_offset(1))
            return (base + x_val) & 0xFFFFFF
        elif mode == IDL:
            dp_off = self.mem.read(self._pc_offset(1))
            return self._read_dp_24(dp_off)
        elif mode == IDY_LONG:
            dp_off = self.mem.read(self._pc_offset(1))
            base = self._read_dp_24(dp_off)
            return (base + y_val) & 0xFFFFFF
        elif mode == SR:
            offset = self.mem.read(self._pc_offset(1)) & 0xFF
            return ((self.sp & 0xFFFF) + offset) & 0xFFFF
        elif mode == SRI_Y:
            offset = self.mem.read(self._pc_offset(1)) & 0xFF
            base_sp = ((self.sp & 0xFFFF) + offset) & 0xFFFF
            lo = self.mem.read(base_sp)
            hi = self.mem.read((base_sp + 1) & 0xFFFF)
            ptr_16 = (hi << 8) | lo
            return (((self.db << 16) | ptr_16) + y_val) & 0xFFFFFF
        else:
            raise ValueError(f"Unhandled addressing mode: {mode}")

    def _operand_size(self, mode: str, mnemonic: str = "") -> int:
        if mode == IMM:
            if mnemonic in ("LDA", "ADC", "SBC", "AND", "ORA", "EOR", "CMP", "BIT"):
                return 2 if self.is_accumulator_16bit else 1
            if mnemonic in ("LDX", "LDY", "CPX", "CPY"):
                return 2 if self.is_index_16bit else 1
        return MODE_SIZE_65C816.get(mode, 1) - 1

    def _read_operand_8(self, mode: str) -> int:
        if mode == IMM:
            return self.mem.read(self._pc_offset(1))
        addr = self._resolve_addr(mode)
        return self.mem.read(addr & 0xFFFFFF)

    def _read_operand_16(self, mode: str) -> int:
        if mode == IMM:
            lo = self.mem.read(self._pc_offset(1))
            hi = self.mem.read(self._pc_offset(2))
            return (hi << 8) | lo
        addr = self._resolve_addr(mode)
        lo = self.mem.read(addr & 0xFFFFFF)
        hi = self.mem.read((addr + 1) & 0xFFFFFF)
        return (hi << 8) | lo

    def _service_irq(self) -> None:
        if self.e:
            self._push_8((self.pc >> 8) & 0xFF)
            self._push_8(self.pc & 0xFF)
            self._push_8(self.p & ~0x10)
            self.p = (self.p | FLAG_I) & ~FLAG_D
            lo = self.mem.read(0x00FFFE)
            hi = self.mem.read(0x00FFFF)
            self.pc = (hi << 8) | lo
        else:
            self._push_8((self.pc >> 16) & 0xFF)
            self._push_8((self.pc >> 8) & 0xFF)
            self._push_8(self.pc & 0xFF)
            self._push_8(self.p)
            self.p = (self.p | FLAG_I) & ~FLAG_D
            lo = self.mem.read(0x00FFEE)
            hi = self.mem.read(0x00FFEF)
            self.pc = (hi << 8) | lo

    def step(self) -> int:
        if self.halted:
            return 0

        p = self.p
        irq_fn = self.irq_check
        if irq_fn is not None and not (p & FLAG_I) and irq_fn():
            self._service_irq()
            self.step_count += 1
            return 7

        current_pc = self.pc
        opcode = self.mem.read(current_pc & 0xFFFFFF)
        entry = self._dispatch_table[opcode]

        if entry is None:
            self._halt(f"{HaltReason.ILLEGAL_OPCODE}: ${opcode:02X} at ${current_pc:06X}")
            return 0

        handler, mode, operand_bytes, kind, mnemonic = entry
        if kind and not self.e:
            if kind == 1:
                if not (p & FLAG_M):
                    operand_bytes = 2
            elif not (p & FLAG_X):
                operand_bytes = 2

        next_pc = (current_pc & 0xFF0000) | (((current_pc & 0xFFFF) + 1 + operand_bytes) & 0xFFFF)

        if handler is None:
            self._halt(f"{HaltReason.ILLEGAL_OPCODE}: No handler for {mnemonic}")
            return 0

        self._last_step_cycles = 4
        self._last_step_units = 1
        try:
            new_pc = handler(mode, next_pc)
            self.pc = new_pc if new_pc is not None else next_pc
        except Exception as e:
            self._halt(f"Execution error at ${current_pc:06X}: {e}")
            return 0

        self.step_count += self._last_step_units

        cpld = self._cpld
        if self.single_step_enabled or (cpld is not None and cpld.step_nmi_en):
            in_bank0_user = (self.ss_range_start <= current_pc <= self.ss_range_end)
            in_ext_sram = (0x010000 <= current_pc <= 0x1FFFFF)
            if in_bank0_user or in_ext_sram:
                self._trigger_nmi()
        return self._last_step_cycles

    def _trigger_nmi(self) -> None:
        ret_addr = self.pc
        if self.e:
            self._push_8((ret_addr >> 8) & 0xFF)
            self._push_8(ret_addr & 0xFF)
            self._push_8(self.p | FLAG_U)
            lo = self.mem.read(NMI_VECTOR_LO)
            hi = self.mem.read(NMI_VECTOR_HI)
            self.pc = ((hi << 8) | lo) & 0xFFFF
        else:
            self._push_8((ret_addr >> 16) & 0xFF)
            self._push_16(ret_addr & 0xFFFF)
            self._push_8(self.p)
            lo = self.mem.read(NATIVE_NMI_LO)
            hi = self.mem.read(NATIVE_NMI_HI)
            self.pc = ((hi << 8) | lo) & 0xFFFF  # PBR = $00

    def _halt(self, reason: str) -> None:
        self.halted = True
        self.halt_reason = reason

    # ==================================================================
    # INSTRUCTION IMPLEMENTATIONS
    # ==================================================================

    def _op_LDA(self, mode: str, next_pc: int) -> None:
        if self.is_accumulator_16bit:
            self.a = self._read_operand_16(mode)
            self._set_nz_16(self.a)
        else:
            val = self._read_operand_8(mode)
            self.a = (self.a & 0xFF00) | val
            self._set_nz_8(val)

    def _op_LDX(self, mode: str, next_pc: int) -> None:
        if self.is_index_16bit:
            self.x = self._read_operand_16(mode)
            self._set_nz_16(self.x)
        else:
            self.x = self._read_operand_8(mode) & 0xFF
            self._set_nz_8(self.x)

    def _op_LDY(self, mode: str, next_pc: int) -> None:
        if self.is_index_16bit:
            self.y = self._read_operand_16(mode)
            self._set_nz_16(self.y)
        else:
            self.y = self._read_operand_8(mode) & 0xFF
            self._set_nz_8(self.y)

    def _op_STA(self, mode: str, next_pc: int) -> None:
        addr = self._resolve_addr(mode) & 0xFFFFFF
        if self.is_accumulator_16bit:
            self.mem.write(addr, self.a & 0xFF)
            self.mem.write((addr + 1) & 0xFFFFFF, (self.a >> 8) & 0xFF)
        else:
            self.mem.write(addr, self.a & 0xFF)

    def _op_STX(self, mode: str, next_pc: int) -> None:
        addr = self._resolve_addr(mode) & 0xFFFFFF
        if self.is_index_16bit:
            self.mem.write(addr, self.x & 0xFF)
            self.mem.write((addr + 1) & 0xFFFFFF, (self.x >> 8) & 0xFF)
        else:
            self.mem.write(addr, self.x & 0xFF)

    def _op_STY(self, mode: str, next_pc: int) -> None:
        addr = self._resolve_addr(mode) & 0xFFFFFF
        if self.is_index_16bit:
            self.mem.write(addr, self.y & 0xFF)
            self.mem.write((addr + 1) & 0xFFFFFF, (self.y >> 8) & 0xFF)
        else:
            self.mem.write(addr, self.y & 0xFF)

    def _op_STZ(self, mode: str, next_pc: int) -> None:
        addr = self._resolve_addr(mode) & 0xFFFFFF
        self.mem.write(addr, 0x00)
        if self.is_accumulator_16bit:
            self.mem.write((addr + 1) & 0xFFFFFF, 0x00)

    def _op_TAX(self, mode: str, next_pc: int) -> None:
        if self.is_index_16bit:
            self.x = self.a & 0xFFFF
            self._set_nz_16(self.x)
        else:
            self.x = self.a & 0xFF
            self._set_nz_8(self.x)

    def _op_TAY(self, mode: str, next_pc: int) -> None:
        if self.is_index_16bit:
            self.y = self.a & 0xFFFF
            self._set_nz_16(self.y)
        else:
            self.y = self.a & 0xFF
            self._set_nz_8(self.y)

    def _op_TXA(self, mode: str, next_pc: int) -> None:
        if self.is_accumulator_16bit:
            self.a = self.x & 0xFFFF
            self._set_nz_16(self.a)
        else:
            self.a = (self.a & 0xFF00) | (self.x & 0xFF)
            self._set_nz_8(self.a)

    def _op_TYA(self, mode: str, next_pc: int) -> None:
        if self.is_accumulator_16bit:
            self.a = self.y & 0xFFFF
            self._set_nz_16(self.a)
        else:
            self.a = (self.a & 0xFF00) | (self.y & 0xFF)
            self._set_nz_8(self.a)

    def _op_TSX(self, mode: str, next_pc: int) -> None:
        if self.is_index_16bit:
            self.x = self.sp & 0xFFFF
            self._set_nz_16(self.x)
        else:
            self.x = self.sp & 0xFF
            self._set_nz_8(self.x)

    def _op_TXS(self, mode: str, next_pc: int) -> None:
        if self.e:
            self.sp = 0x0100 | (self.x & 0xFF)
        elif self.is_index_16bit:
            self.sp = self.x & 0xFFFF
        else:
            # Native Mode with 8-bit X (X=1): TXS only updates SL, preserving SH!
            self.sp = (self.sp & 0xFF00) | (self.x & 0xFF)

    def _op_TCD(self, mode: str, next_pc: int) -> None:
        self.dp = self.a & 0xFFFF
        self._set_nz_16(self.dp)

    def _op_TDC(self, mode: str, next_pc: int) -> None:
        self.a = self.dp & 0xFFFF
        self._set_nz_16(self.a)

    def _op_TCS(self, mode: str, next_pc: int) -> None:
        if self.e:
            self.sp = 0x0100 | (self.a & 0xFF)
        else:
            self.sp = self.a & 0xFFFF

    def _op_TSC(self, mode: str, next_pc: int) -> None:
        self.a = self.sp & 0xFFFF
        self._set_nz_16(self.a)

    def _op_TXY(self, mode: str, next_pc: int) -> None:
        if self.is_index_16bit:
            self.y = self.x & 0xFFFF
            self._set_nz_16(self.y)
        else:
            self.y = self.x & 0xFF
            self._set_nz_8(self.y)

    def _op_TYX(self, mode: str, next_pc: int) -> None:
        if self.is_index_16bit:
            self.x = self.y & 0xFFFF
            self._set_nz_16(self.x)
        else:
            self.x = self.y & 0xFF
            self._set_nz_8(self.x)

    def _op_XBA(self, mode: str, next_pc: int) -> None:
        lo = self.a & 0xFF
        hi = (self.a >> 8) & 0xFF
        self.a = (lo << 8) | hi
        self._set_nz_8(hi)

    def _op_INC(self, mode: str, next_pc: int) -> None:
        if mode == ACC:
            if self.is_accumulator_16bit:
                self.a = (self.a + 1) & 0xFFFF
                self._set_nz_16(self.a)
            else:
                lo = (self.a + 1) & 0xFF
                self.a = (self.a & 0xFF00) | lo
                self._set_nz_8(lo)
        else:
            addr = self._resolve_addr(mode) & 0xFFFFFF
            if self.is_accumulator_16bit:
                val = (self.mem.read(addr) | (self.mem.read((addr + 1) & 0xFFFFFF) << 8))
                val = (val + 1) & 0xFFFF
                self.mem.write(addr, val & 0xFF)
                self.mem.write((addr + 1) & 0xFFFFFF, (val >> 8) & 0xFF)
                self._set_nz_16(val)
            else:
                val = (self.mem.read(addr) + 1) & 0xFF
                self.mem.write(addr, val)
                self._set_nz_8(val)

    def _op_DEC(self, mode: str, next_pc: int) -> None:
        if mode == ACC:
            if self.is_accumulator_16bit:
                self.a = (self.a - 1) & 0xFFFF
                self._set_nz_16(self.a)
            else:
                lo = (self.a - 1) & 0xFF
                self.a = (self.a & 0xFF00) | lo
                self._set_nz_8(lo)
        else:
            addr = self._resolve_addr(mode) & 0xFFFFFF
            if self.is_accumulator_16bit:
                val = (self.mem.read(addr) | (self.mem.read((addr + 1) & 0xFFFFFF) << 8))
                val = (val - 1) & 0xFFFF
                self.mem.write(addr, val & 0xFF)
                self.mem.write((addr + 1) & 0xFFFFFF, (val >> 8) & 0xFF)
                self._set_nz_16(val)
            else:
                val = (self.mem.read(addr) - 1) & 0xFF
                self.mem.write(addr, val)
                self._set_nz_8(val)

    def _op_INX(self, mode: str, next_pc: int) -> None:
        if self.is_index_16bit:
            self.x = (self.x + 1) & 0xFFFF
            self._set_nz_16(self.x)
        else:
            self.x = (self.x + 1) & 0xFF
            self._set_nz_8(self.x)

    def _op_INY(self, mode: str, next_pc: int) -> None:
        if self.is_index_16bit:
            self.y = (self.y + 1) & 0xFFFF
            self._set_nz_16(self.y)
        else:
            self.y = (self.y + 1) & 0xFF
            self._set_nz_8(self.y)

    def _op_DEX(self, mode: str, next_pc: int) -> None:
        if self.is_index_16bit:
            self.x = (self.x - 1) & 0xFFFF
            self._set_nz_16(self.x)
        else:
            self.x = (self.x - 1) & 0xFF
            self._set_nz_8(self.x)

    def _op_DEY(self, mode: str, next_pc: int) -> None:
        if self.is_index_16bit:
            self.y = (self.y - 1) & 0xFFFF
            self._set_nz_16(self.y)
        else:
            self.y = (self.y - 1) & 0xFF
            self._set_nz_8(self.y)

    def _op_ADC(self, mode: str, next_pc: int) -> None:
        if self.is_accumulator_16bit:
            operand = self._read_operand_16(mode)
            carry = 1 if self._get_flag(FLAG_C) else 0
            result = self.a + operand + carry
            self._set_flag(FLAG_C, result > 0xFFFF)
            self._set_flag(FLAG_V, bool(((self.a ^ result) & (operand ^ result)) & 0x8000))
            self.a = result & 0xFFFF
            self._set_nz_16(self.a)
        else:
            a_lo = self.a & 0xFF
            operand = self._read_operand_8(mode)
            carry = 1 if self._get_flag(FLAG_C) else 0
            result = a_lo + operand + carry
            self._set_flag(FLAG_C, result > 0xFF)
            self._set_flag(FLAG_V, bool(((a_lo ^ result) & (operand ^ result)) & 0x80))
            res_8 = result & 0xFF
            self.a = (self.a & 0xFF00) | res_8
            self._set_nz_8(res_8)

    def _op_SBC(self, mode: str, next_pc: int) -> None:
        if self.is_accumulator_16bit:
            operand = self._read_operand_16(mode)
            borrow = 0 if self._get_flag(FLAG_C) else 1
            result = self.a - operand - borrow
            self._set_flag(FLAG_C, result >= 0)
            self._set_flag(FLAG_V, bool(((self.a ^ operand) & (self.a ^ result)) & 0x8000))
            self.a = result & 0xFFFF
            self._set_nz_16(self.a)
        else:
            a_lo = self.a & 0xFF
            operand = self._read_operand_8(mode)
            borrow = 0 if self._get_flag(FLAG_C) else 1
            result = a_lo - operand - borrow
            self._set_flag(FLAG_C, result >= 0)
            self._set_flag(FLAG_V, bool(((a_lo ^ operand) & (a_lo ^ result)) & 0x80))
            res_8 = result & 0xFF
            self.a = (self.a & 0xFF00) | res_8
            self._set_nz_8(res_8)

    def _op_AND(self, mode: str, next_pc: int) -> None:
        if self.is_accumulator_16bit:
            self.a = (self.a & self._read_operand_16(mode)) & 0xFFFF
            self._set_nz_16(self.a)
        else:
            res = (self.a & self._read_operand_8(mode)) & 0xFF
            self.a = (self.a & 0xFF00) | res
            self._set_nz_8(res)

    def _op_ORA(self, mode: str, next_pc: int) -> None:
        if self.is_accumulator_16bit:
            self.a = (self.a | self._read_operand_16(mode)) & 0xFFFF
            self._set_nz_16(self.a)
        else:
            res = (self.a | self._read_operand_8(mode)) & 0xFF
            self.a = (self.a & 0xFF00) | res
            self._set_nz_8(res)

    def _op_EOR(self, mode: str, next_pc: int) -> None:
        if self.is_accumulator_16bit:
            self.a = (self.a ^ self._read_operand_16(mode)) & 0xFFFF
            self._set_nz_16(self.a)
        else:
            res = (self.a ^ self._read_operand_8(mode)) & 0xFF
            self.a = (self.a & 0xFF00) | res
            self._set_nz_8(res)

    def _op_ASL(self, mode: str, next_pc: int) -> None:
        if mode == ACC:
            if self.is_accumulator_16bit:
                self._set_flag(FLAG_C, bool(self.a & 0x8000))
                self.a = (self.a << 1) & 0xFFFF
                self._set_nz_16(self.a)
            else:
                lo = self.a & 0xFF
                self._set_flag(FLAG_C, bool(lo & 0x80))
                lo = (lo << 1) & 0xFF
                self.a = (self.a & 0xFF00) | lo
                self._set_nz_8(lo)
        else:
            addr = self._resolve_addr(mode) & 0xFFFFFF
            if self.is_accumulator_16bit:
                val = self.mem.read(addr) | (self.mem.read((addr + 1) & 0xFFFFFF) << 8)
                self._set_flag(FLAG_C, bool(val & 0x8000))
                val = (val << 1) & 0xFFFF
                self.mem.write(addr, val & 0xFF)
                self.mem.write((addr + 1) & 0xFFFFFF, (val >> 8) & 0xFF)
                self._set_nz_16(val)
            else:
                val = self.mem.read(addr)
                self._set_flag(FLAG_C, bool(val & 0x80))
                val = (val << 1) & 0xFF
                self.mem.write(addr, val)
                self._set_nz_8(val)

    def _op_LSR(self, mode: str, next_pc: int) -> None:
        if mode == ACC:
            if self.is_accumulator_16bit:
                self._set_flag(FLAG_C, bool(self.a & 0x0001))
                self.a = (self.a >> 1) & 0xFFFF
                self._set_nz_16(self.a)
            else:
                lo = self.a & 0xFF
                self._set_flag(FLAG_C, bool(lo & 0x01))
                lo = (lo >> 1) & 0xFF
                self.a = (self.a & 0xFF00) | lo
                self._set_nz_8(lo)
        else:
            addr = self._resolve_addr(mode) & 0xFFFFFF
            if self.is_accumulator_16bit:
                val = self.mem.read(addr) | (self.mem.read((addr + 1) & 0xFFFFFF) << 8)
                self._set_flag(FLAG_C, bool(val & 0x0001))
                val = (val >> 1) & 0xFFFF
                self.mem.write(addr, val & 0xFF)
                self.mem.write((addr + 1) & 0xFFFFFF, (val >> 8) & 0xFF)
                self._set_nz_16(val)
            else:
                val = self.mem.read(addr)
                self._set_flag(FLAG_C, bool(val & 0x01))
                val = (val >> 1) & 0xFF
                self.mem.write(addr, val)
                self._set_nz_8(val)

    def _op_ROL(self, mode: str, next_pc: int) -> None:
        old_c = 1 if self._get_flag(FLAG_C) else 0
        if mode == ACC:
            if self.is_accumulator_16bit:
                self._set_flag(FLAG_C, bool(self.a & 0x8000))
                self.a = ((self.a << 1) | old_c) & 0xFFFF
                self._set_nz_16(self.a)
            else:
                lo = self.a & 0xFF
                self._set_flag(FLAG_C, bool(lo & 0x80))
                lo = ((lo << 1) | old_c) & 0xFF
                self.a = (self.a & 0xFF00) | lo
                self._set_nz_8(lo)
        else:
            addr = self._resolve_addr(mode) & 0xFFFFFF
            if self.is_accumulator_16bit:
                val = self.mem.read(addr) | (self.mem.read((addr + 1) & 0xFFFFFF) << 8)
                self._set_flag(FLAG_C, bool(val & 0x8000))
                val = ((val << 1) | old_c) & 0xFFFF
                self.mem.write(addr, val & 0xFF)
                self.mem.write((addr + 1) & 0xFFFFFF, (val >> 8) & 0xFF)
                self._set_nz_16(val)
            else:
                val = self.mem.read(addr)
                self._set_flag(FLAG_C, bool(val & 0x80))
                val = ((val << 1) | old_c) & 0xFF
                self.mem.write(addr, val)
                self._set_nz_8(val)

    def _op_ROR(self, mode: str, next_pc: int) -> None:
        if mode == ACC:
            if self.is_accumulator_16bit:
                old_c = 0x8000 if self._get_flag(FLAG_C) else 0
                self._set_flag(FLAG_C, bool(self.a & 0x0001))
                self.a = ((self.a >> 1) | old_c) & 0xFFFF
                self._set_nz_16(self.a)
            else:
                lo = self.a & 0xFF
                old_c = 0x80 if self._get_flag(FLAG_C) else 0
                self._set_flag(FLAG_C, bool(lo & 0x01))
                lo = ((lo >> 1) | old_c) & 0xFF
                self.a = (self.a & 0xFF00) | lo
                self._set_nz_8(lo)
        else:
            addr = self._resolve_addr(mode) & 0xFFFFFF
            if self.is_accumulator_16bit:
                val = self.mem.read(addr) | (self.mem.read((addr + 1) & 0xFFFFFF) << 8)
                old_c = 0x8000 if self._get_flag(FLAG_C) else 0
                self._set_flag(FLAG_C, bool(val & 0x0001))
                val = ((val >> 1) | old_c) & 0xFFFF
                self.mem.write(addr, val & 0xFF)
                self.mem.write((addr + 1) & 0xFFFFFF, (val >> 8) & 0xFF)
                self._set_nz_16(val)
            else:
                val = self.mem.read(addr)
                old_c = 0x80 if self._get_flag(FLAG_C) else 0
                self._set_flag(FLAG_C, bool(val & 0x01))
                val = ((val >> 1) | old_c) & 0xFF
                self.mem.write(addr, val)
                self._set_nz_8(val)

    def _op_CMP(self, mode: str, next_pc: int) -> None:
        if self.is_accumulator_16bit:
            operand = self._read_operand_16(mode)
            result = (self.a - operand) & 0xFFFF
            self._set_flag(FLAG_C, self.a >= operand)
            self._set_nz_16(result)
        else:
            a_lo = self.a & 0xFF
            operand = self._read_operand_8(mode)
            result = (a_lo - operand) & 0xFF
            self._set_flag(FLAG_C, a_lo >= operand)
            self._set_nz_8(result)

    def _op_CPX(self, mode: str, next_pc: int) -> None:
        if self.is_index_16bit:
            operand = self._read_operand_16(mode)
            result = (self.x - operand) & 0xFFFF
            self._set_flag(FLAG_C, self.x >= operand)
            self._set_nz_16(result)
        else:
            x_lo = self.x & 0xFF
            operand = self._read_operand_8(mode)
            result = (x_lo - operand) & 0xFF
            self._set_flag(FLAG_C, x_lo >= operand)
            self._set_nz_8(result)

    def _op_CPY(self, mode: str, next_pc: int) -> None:
        if self.is_index_16bit:
            operand = self._read_operand_16(mode)
            result = (self.y - operand) & 0xFFFF
            self._set_flag(FLAG_C, self.y >= operand)
            self._set_nz_16(result)
        else:
            y_lo = self.y & 0xFF
            operand = self._read_operand_8(mode)
            result = (y_lo - operand) & 0xFF
            self._set_flag(FLAG_C, y_lo >= operand)
            self._set_nz_8(result)

    def _op_BIT(self, mode: str, next_pc: int) -> None:
        if mode == IMM:
            if self.is_accumulator_16bit:
                operand = self._read_operand_16(mode)
                self._set_flag(FLAG_Z, (self.a & operand) == 0)
            else:
                operand = self._read_operand_8(mode)
                self._set_flag(FLAG_Z, ((self.a & 0xFF) & operand) == 0)
        else:
            addr = self._resolve_addr(mode) & 0xFFFFFF
            if self.is_accumulator_16bit:
                operand = self.mem.read(addr) | (self.mem.read((addr + 1) & 0xFFFFFF) << 8)
                self._set_flag(FLAG_Z, (self.a & operand) == 0)
                self._set_flag(FLAG_N, bool(operand & 0x8000))
                self._set_flag(FLAG_V, bool(operand & 0x4000))
            else:
                operand = self.mem.read(addr)
                self._set_flag(FLAG_Z, ((self.a & 0xFF) & operand) == 0)
                self._set_flag(FLAG_N, bool(operand & 0x80))
                self._set_flag(FLAG_V, bool(operand & 0x40))

    def _op_TSB(self, mode: str, next_pc: int) -> None:
        addr = self._resolve_addr(mode) & 0xFFFFFF
        if self.is_accumulator_16bit:
            val = self.mem.read(addr) | (self.mem.read((addr + 1) & 0xFFFFFF) << 8)
            self._set_flag(FLAG_Z, (val & self.a) == 0)
            val |= self.a
            self.mem.write(addr, val & 0xFF)
            self.mem.write((addr + 1) & 0xFFFFFF, (val >> 8) & 0xFF)
        else:
            val = self.mem.read(addr)
            self._set_flag(FLAG_Z, (val & (self.a & 0xFF)) == 0)
            self.mem.write(addr, val | (self.a & 0xFF))

    def _op_TRB(self, mode: str, next_pc: int) -> None:
        addr = self._resolve_addr(mode) & 0xFFFFFF
        if self.is_accumulator_16bit:
            val = self.mem.read(addr) | (self.mem.read((addr + 1) & 0xFFFFFF) << 8)
            self._set_flag(FLAG_Z, (val & self.a) == 0)
            val &= ~self.a
            self.mem.write(addr, val & 0xFF)
            self.mem.write((addr + 1) & 0xFFFFFF, (val >> 8) & 0xFF)
        else:
            val = self.mem.read(addr)
            self._set_flag(FLAG_Z, (val & (self.a & 0xFF)) == 0)
            self.mem.write(addr, val & ~(self.a & 0xFF))

    def _op_CLC(self, mode: str, next_pc: int) -> None: self._set_flag(FLAG_C, False)
    def _op_SEC(self, mode: str, next_pc: int) -> None: self._set_flag(FLAG_C, True)
    def _op_CLD(self, mode: str, next_pc: int) -> None: self._set_flag(FLAG_D, False)
    def _op_SED(self, mode: str, next_pc: int) -> None: self._set_flag(FLAG_D, True)
    def _op_CLI(self, mode: str, next_pc: int) -> None: self._set_flag(FLAG_I, False)
    def _op_SEI(self, mode: str, next_pc: int) -> None: self._set_flag(FLAG_I, True)
    def _op_CLV(self, mode: str, next_pc: int) -> None: self._set_flag(FLAG_V, False)

    def _op_XCE(self, mode: str, next_pc: int) -> None:
        carry = self._get_flag(FLAG_C)
        old_e = self.e
        self._set_flag(FLAG_C, old_e)
        self.e = carry
        if self.e:
            # Entering Emulation Mode forces M=1, X=1, and locks SP high byte to $01
            self.p |= (FLAG_M | FLAG_X)
            self.sp = 0x0100 | (self.sp & 0xFF)
            self.x &= 0xFF
            self.y &= 0xFF

    def _op_PHA(self, mode: str, next_pc: int) -> None:
        if self.is_accumulator_16bit:
            self._push_16(self.a)
        else:
            self._push_8(self.a)

    def _op_PHP(self, mode: str, next_pc: int) -> None:
        self._push_8(self.p | (FLAG_B | FLAG_U if self.e else 0))

    def _op_PHX(self, mode: str, next_pc: int) -> None:
        if self.is_index_16bit:
            self._push_16(self.x)
        else:
            self._push_8(self.x)

    def _op_PHY(self, mode: str, next_pc: int) -> None:
        if self.is_index_16bit:
            self._push_16(self.y)
        else:
            self._push_8(self.y)

    def _op_PHB(self, mode: str, next_pc: int) -> None:
        self._push_8(self.db)

    def _op_PHK(self, mode: str, next_pc: int) -> None:
        self._push_8((self.pc >> 16) & 0xFF)

    def _op_PHD(self, mode: str, next_pc: int) -> None:
        self._push_16(self.dp)

    def _op_PLA(self, mode: str, next_pc: int) -> None:
        if self.is_accumulator_16bit:
            self.a = self._pop_16()
            self._set_nz_16(self.a)
        else:
            val = self._pop_8()
            self.a = (self.a & 0xFF00) | val
            self._set_nz_8(val)

    def _op_PLP(self, mode: str, next_pc: int) -> None:
        pulled = self._pop_8()
        if self.e:
            self.p = pulled | FLAG_M | FLAG_X
        else:
            self.p = pulled
            if not self.is_index_16bit:
                self.x &= 0xFF
                self.y &= 0xFF

    def _op_PLX(self, mode: str, next_pc: int) -> None:
        if self.is_index_16bit:
            self.x = self._pop_16()
            self._set_nz_16(self.x)
        else:
            self.x = self._pop_8()
            self._set_nz_8(self.x)

    def _op_PLY(self, mode: str, next_pc: int) -> None:
        if self.is_index_16bit:
            self.y = self._pop_16()
            self._set_nz_16(self.y)
        else:
            self.y = self._pop_8()
            self._set_nz_8(self.y)

    def _op_PLB(self, mode: str, next_pc: int) -> None:
        self.db = self._pop_8()
        self._set_nz_8(self.db)

    def _op_PLD(self, mode: str, next_pc: int) -> None:
        self.dp = self._pop_16()
        self._set_nz_16(self.dp)

    def _do_branch(self, condition: bool, next_pc: int) -> Optional[int]:
        if condition:
            return self._resolve_addr(REL)
        return None

    def _op_BCC(self, mode: str, next_pc: int) -> Optional[int]: return self._do_branch(not self._get_flag(FLAG_C), next_pc)
    def _op_BCS(self, mode: str, next_pc: int) -> Optional[int]: return self._do_branch(self._get_flag(FLAG_C), next_pc)
    def _op_BEQ(self, mode: str, next_pc: int) -> Optional[int]: return self._do_branch(self._get_flag(FLAG_Z), next_pc)
    def _op_BNE(self, mode: str, next_pc: int) -> Optional[int]: return self._do_branch(not self._get_flag(FLAG_Z), next_pc)
    def _op_BMI(self, mode: str, next_pc: int) -> Optional[int]: return self._do_branch(self._get_flag(FLAG_N), next_pc)
    def _op_BPL(self, mode: str, next_pc: int) -> Optional[int]: return self._do_branch(not self._get_flag(FLAG_N), next_pc)
    def _op_BVC(self, mode: str, next_pc: int) -> Optional[int]: return self._do_branch(not self._get_flag(FLAG_V), next_pc)
    def _op_BVS(self, mode: str, next_pc: int) -> Optional[int]: return self._do_branch(self._get_flag(FLAG_V), next_pc)
    def _op_BRA(self, mode: str, next_pc: int) -> Optional[int]: return self._resolve_addr(REL)
    def _op_BRL(self, mode: str, next_pc: int) -> Optional[int]: return self._resolve_addr(REL_LONG)

    def _op_JMP(self, mode: str, next_pc: int) -> Optional[int]:
        if mode == ABS:
            lo = self.mem.read(self._pc_offset(1))
            hi = self.mem.read(self._pc_offset(2))
            return self._prog_bank_addr((hi << 8) | lo)
        elif mode == ABS_LONG:
            lo = self.mem.read(self._pc_offset(1))
            mid = self.mem.read(self._pc_offset(2))
            hi = self.mem.read(self._pc_offset(3))
            return (hi << 16) | (mid << 8) | lo
        elif mode == IND:
            ptr = (self.mem.read(self._pc_offset(2)) << 8) | self.mem.read(self._pc_offset(1))
            lo = self.mem.read(ptr)
            hi = self.mem.read((ptr + 1) & 0xFFFF)
            return self._prog_bank_addr((hi << 8) | lo)
        elif mode == AIX:
            x_val = (self.x & 0xFF) if not self.is_index_16bit else (self.x & 0xFFFF)
            ptr_base = (self.mem.read(self._pc_offset(2)) << 8) | self.mem.read(self._pc_offset(1))
            ptr = (ptr_base + x_val) & 0xFFFF
            lo = self.mem.read(self._prog_bank_addr(ptr))
            hi = self.mem.read(self._prog_bank_addr((ptr + 1) & 0xFFFF))
            return self._prog_bank_addr((hi << 8) | lo)
        else:
            return self._resolve_addr(mode)

    def _op_JML(self, mode: str, next_pc: int) -> Optional[int]:
        if mode == ABS_LONG:
            lo = self.mem.read(self._pc_offset(1))
            mid = self.mem.read(self._pc_offset(2))
            hi = self.mem.read(self._pc_offset(3))
            return (hi << 16) | (mid << 8) | lo
        elif mode == IND:
            ptr = (self.mem.read(self._pc_offset(2)) << 8) | self.mem.read(self._pc_offset(1))
            lo = self.mem.read(ptr)
            mid = self.mem.read((ptr + 1) & 0xFFFF)
            hi = self.mem.read((ptr + 2) & 0xFFFF)
            return (hi << 16) | (mid << 8) | lo
        return self._resolve_addr(mode)

    def _op_JSR(self, mode: str, next_pc: int) -> Optional[int]:
        self.stack_depth += 1
        ret_16 = ((self.pc & 0xFFFF) + 2) & 0xFFFF
        if mode == ABS:
            self._push_16(ret_16)
            lo = self.mem.read(self._pc_offset(1))
            hi = self.mem.read(self._pc_offset(2))
            return self._prog_bank_addr((hi << 8) | lo)
        elif mode == AIX:
            self._push_16(ret_16)
            x_val = (self.x & 0xFF) if not self.is_index_16bit else (self.x & 0xFFFF)
            ptr_base = (self.mem.read(self._pc_offset(2)) << 8) | self.mem.read(self._pc_offset(1))
            ptr = (ptr_base + x_val) & 0xFFFF
            lo = self.mem.read(self._prog_bank_addr(ptr))
            hi = self.mem.read(self._prog_bank_addr((ptr + 1) & 0xFFFF))
            return self._prog_bank_addr((hi << 8) | lo)
        else:
            self._push_16(ret_16)
            return self._resolve_addr(mode)

    def _op_JSL(self, mode: str, next_pc: int) -> Optional[int]:
        self._push_8((self.pc >> 16) & 0xFF)
        self._push_16(((self.pc & 0xFFFF) + 3) & 0xFFFF)
        lo = self.mem.read(self._pc_offset(1))
        mid = self.mem.read(self._pc_offset(2))
        hi = self.mem.read(self._pc_offset(3))
        return (hi << 16) | (mid << 8) | lo

    def _op_RTS(self, mode: str, next_pc: int) -> Optional[int]:
        if self.stack_depth > 0:
            self.stack_depth -= 1
        addr = self._pop_16()
        return self._prog_bank_addr((addr + 1) & 0xFFFF)

    def _op_RTL(self, mode: str, next_pc: int) -> Optional[int]:
        lo = self._pop_8()
        mid = self._pop_8()
        hi = self._pop_8()
        return (hi << 16) | (((mid << 8) | lo) + 1) & 0xFFFF

    def _op_BRK(self, mode: str, next_pc: int) -> Optional[int]:
        ret_addr = next_pc
        if self.e:
            self._push_8((ret_addr >> 8) & 0xFF)
            self._push_8(ret_addr & 0xFF)
            self._push_8(self.p | FLAG_B | FLAG_U)
            self._set_flag(FLAG_I, True)
            self._set_flag(FLAG_D, False)
            lo = self.mem.read(IRQ_VECTOR_LO)
            hi = self.mem.read(IRQ_VECTOR_HI)
            return ((hi << 8) | lo) & 0xFFFF
        else:
            self._push_8((ret_addr >> 16) & 0xFF)
            self._push_16(ret_addr & 0xFFFF)
            self._push_8(self.p)
            self._set_flag(FLAG_I, True)
            self._set_flag(FLAG_D, False)
            lo = self.mem.read(NATIVE_BRK_LO)
            hi = self.mem.read(NATIVE_BRK_HI)
            return ((hi << 8) | lo) & 0xFFFF  # PBR = $00

    def _op_COP(self, mode: str, next_pc: int) -> Optional[int]:
        ret_addr = next_pc
        if self.e:
            self._push_8((ret_addr >> 8) & 0xFF)
            self._push_8(ret_addr & 0xFF)
            self._push_8(self.p | FLAG_B | FLAG_U)
            self._set_flag(FLAG_I, True)
            self._set_flag(FLAG_D, False)
            lo = self.mem.read(COP_VECTOR_LO)
            hi = self.mem.read(COP_VECTOR_HI)
            return ((hi << 8) | lo) & 0xFFFF
        else:
            self._push_8((ret_addr >> 16) & 0xFF)
            self._push_16(ret_addr & 0xFFFF)
            self._push_8(self.p)
            self._set_flag(FLAG_I, True)
            self._set_flag(FLAG_D, False)
            lo = self.mem.read(NATIVE_COP_LO)
            hi = self.mem.read(NATIVE_COP_HI)
            return ((hi << 8) | lo) & 0xFFFF  # PBR = $00

    def _op_RTI(self, mode: str, next_pc: int) -> Optional[int]:
        if self.e:
            pulled_p = self._pop_8()
            self.p = pulled_p | FLAG_M | FLAG_X
            pcl = self._pop_8()
            pch = self._pop_8()
            return ((pch << 8) | pcl) & 0xFFFF
        else:
            pulled_p = self._pop_8()
            self.p = pulled_p
            if not self.is_index_16bit:
                self.x &= 0xFF
                self.y &= 0xFF
            pcl = self._pop_8()
            pch = self._pop_8()
            pcb = self._pop_8()
            return (pcb << 16) | (pch << 8) | pcl

    def _op_WAI(self, mode: str, next_pc: int) -> None: self._halt(HaltReason.WAI)
    def _op_STP(self, mode: str, next_pc: int) -> None: self._halt(HaltReason.STP)
    def _op_NOP(self, mode: str, next_pc: int) -> None: pass
    def _op_WDM(self, mode: str, next_pc: int) -> None: pass

    def _can_fast_block_range(self, bank: int, start_off: int, count: int, is_write: bool) -> bool:
        """True only when [start_off .. start_off+count-1] in `bank` has zero I/O, overlay, or Flash FSM side effects."""
        if start_off < 0 or (start_off + count) > 0x10000:
            return False
        if getattr(self.mem, "system", "") != "neo":
            return False
        if bank == 0x00:
            # Never touch $00:A000-$00:FFFF (I/O peripherals $A000-$AFFF and CPLD overlay / MON_WP $E000-$FFFF)
            return (start_off + count) <= 0xA000
        if 0x01 <= bank <= 0x1F:
            return True
        if not is_write and 0x20 <= bank <= 0x27:
            fc = getattr(self.mem, "flash_chip", None)
            return fc is not None and fc.state == fc.IDLE and fc.poll_reads_left == 0
        return False

    def _op_MVP(self, mode: str, next_pc: int) -> Optional[int]:
        dest_bank = self.mem.read(self._pc_offset(1))
        src_bank = self.mem.read(self._pc_offset(2))
        self.db = dest_bank
        step_active = self.single_step_enabled or (
            getattr(self.mem, "cpld", None) is not None and self.mem.cpld.step_nmi_en
        )
        if not step_active and self.is_index_16bit:
            rem = (self.a & 0xFFFF) + 1
            max_chunk = 4096 if (self.p & FLAG_I) else 64
            x0 = self.x & 0xFFFF
            y0 = self.y & 0xFFFF
            n = min(rem, max_chunk, x0 + 1, y0 + 1)
            if n > 1:
                src_start = x0 - n + 1
                dst_start = y0 - n + 1
                no_overlap = (src_bank != dest_bank) or (dst_start + n <= src_start) or (src_start + n <= dst_start)
                if (
                    no_overlap
                    and self._can_fast_block_range(src_bank, src_start, n, is_write=False)
                    and self._can_fast_block_range(dest_bank, dst_start, n, is_write=True)
                ):
                    dst_base = (dest_bank << 16) + dst_start
                    if src_bank < 0x20:
                        src_base = (src_bank << 16) + src_start
                        self.mem.ram[dst_base : dst_base + n] = self.mem.ram[src_base : src_base + n]
                    else:
                        src_base = ((src_bank - 0x20) << 16) + src_start
                        self.mem.ram[dst_base : dst_base + n] = self.mem.flash[src_base : src_base + n]
                    self.x = (x0 - n) & 0xFFFF
                    self.y = (y0 - n) & 0xFFFF
                    self.a = (self.a - n) & 0xFFFF
                    self._last_step_cycles = 7 * n
                    self._last_step_units = n
                    return self.pc if self.a != 0xFFFF else None

        src_addr = (src_bank << 16) | (self.x & 0xFFFF)
        dest_addr = (dest_bank << 16) | (self.y & 0xFFFF)
        self.mem.write(dest_addr, self.mem.read(src_addr))
        idx_mask = 0xFFFF if self.is_index_16bit else 0xFF
        self.x = (self.x - 1) & idx_mask
        self.y = (self.y - 1) & idx_mask
        self.a = (self.a - 1) & 0xFFFF
        self._last_step_cycles = 7
        if self.a != 0xFFFF:
            return self.pc
        return None

    def _op_MVN(self, mode: str, next_pc: int) -> Optional[int]:
        dest_bank = self.mem.read(self._pc_offset(1))
        src_bank = self.mem.read(self._pc_offset(2))
        self.db = dest_bank
        step_active = self.single_step_enabled or (
            getattr(self.mem, "cpld", None) is not None and self.mem.cpld.step_nmi_en
        )
        if not step_active and self.is_index_16bit:
            rem = (self.a & 0xFFFF) + 1
            max_chunk = 4096 if (self.p & FLAG_I) else 64
            x0 = self.x & 0xFFFF
            y0 = self.y & 0xFFFF
            n = min(rem, max_chunk, 0x10000 - x0, 0x10000 - y0)
            if n > 1:
                # Forward-copy overlap check: if src_bank == dest_bank and x0 < y0 < x0 + n, MVN propagates bytes
                no_overlap = (src_bank != dest_bank) or not (x0 < y0 < x0 + n)
                if (
                    no_overlap
                    and self._can_fast_block_range(src_bank, x0, n, is_write=False)
                    and self._can_fast_block_range(dest_bank, y0, n, is_write=True)
                ):
                    dst_base = (dest_bank << 16) + y0
                    if src_bank < 0x20:
                        src_base = (src_bank << 16) + x0
                        self.mem.ram[dst_base : dst_base + n] = self.mem.ram[src_base : src_base + n]
                    else:
                        src_base = ((src_bank - 0x20) << 16) + x0
                        self.mem.ram[dst_base : dst_base + n] = self.mem.flash[src_base : src_base + n]
                    self.x = (x0 + n) & 0xFFFF
                    self.y = (y0 + n) & 0xFFFF
                    self.a = (self.a - n) & 0xFFFF
                    self._last_step_cycles = 7 * n
                    self._last_step_units = n
                    return self.pc if self.a != 0xFFFF else None

        src_addr = (src_bank << 16) | (self.x & 0xFFFF)
        dest_addr = (dest_bank << 16) | (self.y & 0xFFFF)
        self.mem.write(dest_addr, self.mem.read(src_addr))
        idx_mask = 0xFFFF if self.is_index_16bit else 0xFF
        self.x = (self.x + 1) & idx_mask
        self.y = (self.y + 1) & idx_mask
        self.a = (self.a - 1) & 0xFFFF
        self._last_step_cycles = 7
        if self.a != 0xFFFF:
            return self.pc
        return None

    def _op_PEI(self, mode: str, next_pc: int) -> None:
        dp_off = self.mem.read(self._pc_offset(1))
        self._push_16(self._read_dp_16(dp_off))

    def _op_PEA(self, mode: str, next_pc: int) -> None:
        lo = self.mem.read(self._pc_offset(1))
        hi = self.mem.read(self._pc_offset(2))
        self._push_16((hi << 8) | lo)

    def _op_PER(self, mode: str, next_pc: int) -> None:
        target = self._resolve_addr(REL_LONG)
        self._push_16(target & 0xFFFF)

    def _op_REP(self, mode: str, next_pc: int) -> None:
        mask = self.mem.read(self._pc_offset(1))
        if self.e:
            mask &= ~(FLAG_M | FLAG_X)
        self.p &= ~mask

    def _op_SEP(self, mode: str, next_pc: int) -> None:
        mask = self.mem.read(self._pc_offset(1))
        self.p |= mask
        if not self.is_index_16bit:
            self.x &= 0xFF
            self.y &= 0xFF
