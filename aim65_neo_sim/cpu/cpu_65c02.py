"""
NWasm65-Sim CPU Core — WDC W65C02S
Milestone 2 (Fixed): Correct Addressing Mode Offsets
"""
from __future__ import annotations
from typing import TYPE_CHECKING, Callable, Optional

# --- CRITICAL FIX: Import ALL Addressing Mode Constants ---
from ..config.opcodes_65c02 import (
    REVERSE_OPCODES,
    MODE_SIZE,
    # Flags
    FLAG_C, FLAG_Z, FLAG_I, FLAG_D, FLAG_B, FLAG_U, FLAG_V, FLAG_N,
    # Vectors & Stack
    STACK_PAGE, RESET_VECTOR_LO,
    # Addressing Modes (Strings)
    IMP, ACC, IMM, ZP, ZPX, ZPY, ABS, ABX, ABY,
    IND, IDX, IDY, ZPI, REL, ZPR, AIX
)

if TYPE_CHECKING:
    from ..memory import MemoryBus


# Processor status flag masks are now imported above,
# but if your code references them locally without prefix,
# ensure they are accessible.
# If you previously defined them inside cpu_65c02.py, REMOVE those definitions
# to avoid conflict/shadowing, OR keep them if they are identical.
# Given the error, they were likely missing from imports.

class HaltReason:
    NONE = "running"
    WAI = "WAI encountered – waiting for interrupt (halted)"
    STP = "STP encountered – stopped"
    ILLEGAL_OPCODE = "Illegal opcode"
    BAD_RESET_VECTOR = "Reset vector points to uninitialized memory"
    MAX_STEPS = "Maximum step count exceeded"
    BREAKPOINT = "Breakpoint hit"


class CPU65C02:
    """WDC W65C02S processor core."""

    def __init__(self, mem: MemoryBus) -> None:
        self.single_step_enabled = False
        # Default AIM-65 User RAM range for single-stepping
        self.ss_range_start = 0x0200
        self.ss_range_end   = 0x9FFF
        self.mem = mem
        # Registers
        self.a: int = 0x00
        self.x: int = 0x00
        self.y: int = 0x00
        self.sp: int = 0xFF
        self.pc: int = 0x0000
        self.p: int = FLAG_U | FLAG_I
        # Execution state
        self.halted: bool = False
        self.halt_reason: str = HaltReason.NONE
        self.step_count: int = 0

    def reset(self) -> None:
        self.a = 0x00
        self.x = 0x00
        self.y = 0x00
        self.sp = 0xFF
        self.p = FLAG_U | FLAG_I
        self.halted = False
        self.halt_reason = HaltReason.NONE
        self.step_count = 0

        lo = self.mem.read(RESET_VECTOR_LO)
        hi = self.mem.read(RESET_VECTOR_LO + 1)
        self.pc = (hi << 8) | lo

        if self.pc == 0x0000 and self.mem.read(0x0000) == 0x00:
            self._halt(HaltReason.BAD_RESET_VECTOR)

    def _push(self, value: int) -> None:
        addr = STACK_PAGE | (self.sp & 0xFF)
        self.mem.write(addr, value & 0xFF)
        self.sp = (self.sp - 1) & 0xFF

    def _pop(self) -> int:
        self.sp = (self.sp + 1) & 0xFF
        addr = STACK_PAGE | (self.sp & 0xFF)
        return self.mem.read(addr)

    def _push_word(self, value: int) -> None:
        self._push((value >> 8) & 0xFF)
        self._push(value & 0xFF)

    def _pop_word(self) -> int:
        lo = self._pop()
        hi = self._pop()
        return (hi << 8) | lo

    def _set_nz(self, value: int) -> None:
        value &= 0xFF
        self.p = (self.p & ~(FLAG_N | FLAG_Z)) | \
                 (FLAG_N if value & 0x80 else 0) | \
                 (FLAG_Z if value == 0 else 0)

    def _get_flag(self, mask: int) -> bool:
        return bool(self.p & mask)

    def _set_flag(self, mask: int, val: bool) -> None:
        if val:
            self.p |= mask
        else:
            self.p &= ~mask

    # ------------------------------------------------------------------
    #  Addressing Mode Resolution (FIXED OFFSETS)
    # ------------------------------------------------------------------
    def _resolve_addr(self, mode: str) -> int:
        """Return effective address. Assumes self.pc points to OPCODE."""
        if mode == ZP:
            return self.mem.read(self.pc + 1) & 0xFF
        elif mode == ZPX:
            return (self.mem.read(self.pc + 1) + self.x) & 0xFF
        elif mode == ZPY:
            return (self.mem.read(self.pc + 1) + self.y) & 0xFF
        elif mode == ABS:
            lo = self.mem.read(self.pc + 1)
            hi = self.mem.read(self.pc + 2)
            return (hi << 8) | lo
        elif mode == ABX:
            base_lo = self.mem.read(self.pc + 1)
            base_hi = self.mem.read(self.pc + 2)
            return ((base_hi << 8) | base_lo) + self.x & 0xFFFF
        elif mode == ABY:
            base_lo = self.mem.read(self.pc + 1)
            base_hi = self.mem.read(self.pc + 2)
            return ((base_hi << 8) | base_lo) + self.y & 0xFFFF
        elif mode == IDX:
            zp = (self.mem.read(self.pc + 1) + self.x) & 0xFF
            lo = self.mem.read(zp)
            hi = self.mem.read((zp + 1) & 0xFF)
            return (hi << 8) | lo
        elif mode == IDY:
            zp = self.mem.read(self.pc + 1) & 0xFF
            lo = self.mem.read(zp)
            hi = self.mem.read((zp + 1) & 0xFF)
            return ((hi << 8) | lo) + self.y & 0xFFFF
        elif mode == ZPI:
            zp = self.mem.read(self.pc + 1) & 0xFF
            lo = self.mem.read(zp)
            hi = self.mem.read((zp + 1) & 0xFF)
            return (hi << 8) | lo
        elif mode == IND:
            lo_addr = self.mem.read(self.pc + 1)
            hi_addr = self.mem.read(self.pc + 2)
            ptr = (hi_addr << 8) | lo_addr
            lo = self.mem.read(ptr)
            hi = self.mem.read((ptr + 1) & 0xFFFF)
            return (hi << 8) | lo
        elif mode == AIX:
            base_lo = self.mem.read(self.pc + 1)
            base_hi = self.mem.read(self.pc + 2)
            ptr = ((base_hi << 8) | base_lo) + self.x & 0xFFFF
            lo = self.mem.read(ptr)
            hi = self.mem.read((ptr + 1) & 0xFFFF)
            return (hi << 8) | lo
        elif mode == REL:
            # Operand is at PC+1. Target is PC+2 + Offset.
            offset = self.mem.read(self.pc + 1)
            if offset & 0x80:
                offset -= 256
            return (self.pc + 2 + offset) & 0xFFFF
        elif mode == ZPR:
            # BBR/BBS: ZP Addr at PC+1, Offset at PC+2.
            # We only resolve the branch target here.
            offset = self.mem.read(self.pc + 2)
            if offset & 0x80:
                offset -= 256
            return (self.pc + 3 + offset) & 0xFFFF
        else:
            raise ValueError(f"Unhandled addressing mode: {mode}")

    def _operand_size(self, mode: str) -> int:
        return MODE_SIZE.get(mode, 1) - 1

    def step(self) -> None:
        if self.halted:
            return

        # Save the PC of the instruction ABOUT TO BE EXECUTED
        current_pc = self.pc

        opcode = self.mem.read(current_pc)
        lookup = REVERSE_OPCODES.get(opcode)

        if lookup is None:
            self._halt(f"{HaltReason.ILLEGAL_OPCODE}: ${opcode:02X} at ${current_pc:04X}")
            return

        mnemonic, mode = lookup
        operand_bytes = self._operand_size(mode)
        next_pc = (current_pc + 1 + operand_bytes) & 0xFFFF

        handler = getattr(self, f"_op_{mnemonic}", None)
        if handler is None:
            self._halt(f"{HaltReason.ILLEGAL_OPCODE}: No handler for {mnemonic}")
            return

        try:
            new_pc = handler(mode, next_pc)
            if new_pc is not None:
                self.pc = new_pc
            else:
                self.pc = next_pc
        except Exception as e:
            self._halt(f"Execution error at ${current_pc:04X}: {e}")
            return

        self.step_count += 1

        # --- SINGLE STEP LOGIC ---
        if self.single_step_enabled:
            # Check if the INSTRUCTION WE JUST EXECUTED was in the user range.
            # This ensures we stop AFTER executing any instruction in RAM,
            # regardless of where the PC points next.
            if self.ss_range_start <= current_pc <= self.ss_range_end:
                self._trigger_nmi()

    def _trigger_nmi(self) -> None:
        """
        Simulate the Hardware NMI Trigger.
        Pushes PCH, PCL, P (with B=0) onto stack and jumps to NMI Vector ($FFFA/$FFFB).
        """
        # print(f"[DBG SINGLE-STEP] Option detected, in _trigger_nmi")

        # 1. Save Return Address (Current PC)
        ret_addr = self.pc
        print(f"[DBG NMI] Pushing RetAddr=${ret_addr:04X}")
        # 2. Push High Byte then Low Byte
        self._push((ret_addr >> 8) & 0xFF)
        self._push(ret_addr & 0xFF)

        # 3. Push Status Register
        # For NMI, Break Flag (B) is pushed as 0 (unlike BRK which pushes 1).
        # Interrupt Disable (I) is NOT automatically set by NMI on 6502/65C02?
        # Actually, NMI does NOT disable interrupts. It just vectors.
        # However, standard behavior: Push P as-is.
        status_for_stack = self.p | FLAG_U # Ensure U is set
        # Do NOT set FLAG_B for NMI.
        self._push(status_for_stack)

        # 4. Fetch NMI Vector ($FFFA/$FFFB)
        lo = self.mem.read(0xFFFA)
        hi = self.mem.read(0xFFFB)

        nmi_addr = (hi << 8) | lo

        # 5. Jump to Handler
        self.pc = nmi_addr

    def _halt(self, reason: str) -> None:
        self.halted = True
        self.halt_reason = reason

    # --- LDA/LDX/LDY/STA/STX/STY/STZ ---
    def _op_LDA(self, mode: str, next_pc: int) -> None:
        if mode == IMM:
            self.a = self.mem.read(self.pc + 1)
        else:
            addr = self._resolve_addr(mode)
            self.a = self.mem.read(addr)
        self._set_nz(self.a)

    def _op_LDX(self, mode: str, next_pc: int) -> None:
        if mode == IMM:
            self.x = self.mem.read(self.pc + 1)
        else:
            addr = self._resolve_addr(mode)
            self.x = self.mem.read(addr)
        self._set_nz(self.x)

    def _op_LDY(self, mode: str, next_pc: int) -> None:
        if mode == IMM:
            self.y = self.mem.read(self.pc + 1)
        else:
            addr = self._resolve_addr(mode)
            self.y = self.mem.read(addr)
        self._set_nz(self.y)

    def _op_STA(self, mode: str, next_pc: int) -> None:
        addr = self._resolve_addr(mode)
        self.mem.write(addr, self.a)

    def _op_STX(self, mode: str, next_pc: int) -> None:
        addr = self._resolve_addr(mode)
        self.mem.write(addr, self.x)

    def _op_STY(self, mode: str, next_pc: int) -> None:
        addr = self._resolve_addr(mode)
        self.mem.write(addr, self.y)

    def _op_STZ(self, mode: str, next_pc: int) -> None:
        addr = self._resolve_addr(mode)
        self.mem.write(addr, 0x00)

    # --- Transfer ---
    def _op_TAX(self, mode: str, next_pc: int) -> None:
        self.x = self.a
        self._set_nz(self.x)

    def _op_TAY(self, mode: str, next_pc: int) -> None:
        self.y = self.a
        self._set_nz(self.y)

    def _op_TXA(self, mode: str, next_pc: int) -> None:
        self.a = self.x
        self._set_nz(self.a)

    def _op_TYA(self, mode: str, next_pc: int) -> None:
        self.a = self.y
        self._set_nz(self.a)

    def _op_TSX(self, mode: str, next_pc: int) -> None:
        self.x = self.sp
        self._set_nz(self.x)

    def _op_TXS(self, mode: str, next_pc: int) -> None:
        self.sp = self.x

    # --- Inc/Dec ---
    def _op_INC(self, mode: str, next_pc: int) -> None:
        if mode == ACC:
            self.a = (self.a + 1) & 0xFF
            self._set_nz(self.a)
        else:
            addr = self._resolve_addr(mode)
            val = (self.mem.read(addr) + 1) & 0xFF
            self.mem.write(addr, val)
            self._set_nz(val)

    def _op_DEC(self, mode: str, next_pc: int) -> None:
        if mode == ACC:
            self.a = (self.a - 1) & 0xFF
            self._set_nz(self.a)
        else:
            addr = self._resolve_addr(mode)
            val = (self.mem.read(addr) - 1) & 0xFF
            self.mem.write(addr, val)
            self._set_nz(val)

    def _op_INX(self, mode: str, next_pc: int) -> None:
        self.x = (self.x + 1) & 0xFF
        self._set_nz(self.x)

    def _op_INY(self, mode: str, next_pc: int) -> None:
        self.y = (self.y + 1) & 0xFF
        self._set_nz(self.y)

    def _op_DEX(self, mode: str, next_pc: int) -> None:
        self.x = (self.x - 1) & 0xFF
        self._set_nz(self.x)

    def _op_DEY(self, mode: str, next_pc: int) -> None:
        self.y = (self.y - 1) & 0xFF
        self._set_nz(self.y)

    # --- Arithmetic ---
    def _op_ADC(self, mode: str, next_pc: int) -> None:
        if mode == IMM:
            operand = self.mem.read(self.pc + 1)
        else:
            addr = self._resolve_addr(mode)
            operand = self.mem.read(addr)

        if self._get_flag(FLAG_D):
            al = (self.a & 0x0F) + (operand & 0x0F) + (1 if self._get_flag(FLAG_C) else 0)
            ah = (self.a >> 4) + (operand >> 4)
            if al > 9:
                al += 6
            if al > 0x0F:
                ah += 1
            result = ((ah & 0x0F) << 4) | (al & 0x0F)
            if ah > 9:
                ah += 6
            self._set_flag(FLAG_V, bool(((self.a ^ result) & (operand ^ result)) & 0x80))
            self._set_flag(FLAG_C, ah > 0x0F)
            result = ((ah & 0x0F) << 4) | (al & 0x0F)
            self.a = result & 0xFF
            self._set_nz(self.a)
        else:
            carry = 1 if self._get_flag(FLAG_C) else 0
            result = self.a + operand + carry
            self._set_flag(FLAG_C, result > 0xFF)
            self._set_flag(FLAG_V, bool(((self.a ^ result) & (operand ^ result)) & 0x80))
            self.a = result & 0xFF
            self._set_nz(self.a)

    def _op_SBC(self, mode: str, next_pc: int) -> None:
        if mode == IMM:
            operand = self.mem.read(self.pc + 1)
        else:
            addr = self._resolve_addr(mode)
            operand = self.mem.read(addr)

        if self._get_flag(FLAG_D):
            al = (self.a & 0x0F) - (operand & 0x0F) - (0 if self._get_flag(FLAG_C) else 1)
            ah = (self.a >> 4) - (operand >> 4)
            if al & 0x10:
                al -= 6
            if al & 0x10:
                ah -= 1
            if ah & 0x10:
                ah -= 6
            result = ((ah & 0x0F) << 4) | (al & 0x0F)
            self._set_flag(FLAG_C, (self.a >= operand + (0 if self._get_flag(FLAG_C) else 1)))
            self._set_flag(FLAG_V, bool(((self.a ^ operand) & (self.a ^ result)) & 0x80))
            self.a = result & 0xFF
            self._set_nz(self.a)
        else:
            borrow = 0 if self._get_flag(FLAG_C) else 1
            result = self.a - operand - borrow
            self._set_flag(FLAG_C, result >= 0)
            self._set_flag(FLAG_V, bool(((self.a ^ operand) & (self.a ^ result)) & 0x80))
            self.a = result & 0xFF
            self._set_nz(self.a)

    # --- Logic ---
    def _op_AND(self, mode: str, next_pc: int) -> None:
        if mode == IMM:
            operand = self.mem.read(self.pc + 1)
        else:
            addr = self._resolve_addr(mode)
            operand = self.mem.read(addr)
        self.a = (self.a & operand) & 0xFF
        self._set_nz(self.a)

    def _op_ORA(self, mode: str, next_pc: int) -> None:
        if mode == IMM:
            operand = self.mem.read(self.pc + 1)
        else:
            addr = self._resolve_addr(mode)
            operand = self.mem.read(addr)
        self.a = (self.a | operand) & 0xFF
        self._set_nz(self.a)

    def _op_EOR(self, mode: str, next_pc: int) -> None:
        if mode == IMM:
            operand = self.mem.read(self.pc + 1)
        else:
            addr = self._resolve_addr(mode)
            operand = self.mem.read(addr)
        self.a = (self.a ^ operand) & 0xFF
        self._set_nz(self.a)

    # --- Shifts/Rots ---
    def _op_ASL(self, mode: str, next_pc: int) -> None:
        if mode == ACC:
            self._set_flag(FLAG_C, bool(self.a & 0x80))
            self.a = (self.a << 1) & 0xFF
            self._set_nz(self.a)
        else:
            addr = self._resolve_addr(mode)
            val = self.mem.read(addr)
            self._set_flag(FLAG_C, bool(val & 0x80))
            val = (val << 1) & 0xFF
            self.mem.write(addr, val)
            self._set_nz(val)

    def _op_LSR(self, mode: str, next_pc: int) -> None:
        if mode == ACC:
            self._set_flag(FLAG_C, bool(self.a & 0x01))
            self.a = (self.a >> 1) & 0xFF
            self._set_nz(self.a)
        else:
            addr = self._resolve_addr(mode)
            val = self.mem.read(addr)
            self._set_flag(FLAG_C, bool(val & 0x01))
            val = (val >> 1) & 0xFF
            self.mem.write(addr, val)
            self._set_nz(val)

    def _op_ROL(self, mode: str, next_pc: int) -> None:
        old_c = 1 if self._get_flag(FLAG_C) else 0
        if mode == ACC:
            self._set_flag(FLAG_C, bool(self.a & 0x80))
            self.a = ((self.a << 1) | old_c) & 0xFF
            self._set_nz(self.a)
        else:
            addr = self._resolve_addr(mode)
            val = self.mem.read(addr)
            self._set_flag(FLAG_C, bool(val & 0x80))
            val = ((val << 1) | old_c) & 0xFF
            self.mem.write(addr, val)
            self._set_nz(val)

    def _op_ROR(self, mode: str, next_pc: int) -> None:
        old_c = 0x80 if self._get_flag(FLAG_C) else 0
        if mode == ACC:
            self._set_flag(FLAG_C, bool(self.a & 0x01))
            self.a = ((self.a >> 1) | old_c) & 0xFF
            self._set_nz(self.a)
        else:
            addr = self._resolve_addr(mode)
            val = self.mem.read(addr)
            self._set_flag(FLAG_C, bool(val & 0x01))
            val = ((val >> 1) | old_c) & 0xFF
            self.mem.write(addr, val)
            self._set_nz(val)

    # --- Compare ---
    def _op_CMP(self, mode: str, next_pc: int) -> None:
        if mode == IMM:
            operand = self.mem.read(self.pc + 1)
        else:
            addr = self._resolve_addr(mode)
            operand = self.mem.read(addr)
        result = (self.a - operand) & 0xFF
        self._set_flag(FLAG_C, self.a >= operand)
        self._set_nz(result)

    def _op_CPX(self, mode: str, next_pc: int) -> None:
        if mode == IMM:
            operand = self.mem.read(self.pc + 1)
        else:
            addr = self._resolve_addr(mode)
            operand = self.mem.read(addr)
        result = (self.x - operand) & 0xFF
        self._set_flag(FLAG_C, self.x >= operand)
        self._set_nz(result)

    def _op_CPY(self, mode: str, next_pc: int) -> None:
        if mode == IMM:
            operand = self.mem.read(self.pc + 1)
        else:
            addr = self._resolve_addr(mode)
            operand = self.mem.read(addr)
        result = (self.y - operand) & 0xFF
        self._set_flag(FLAG_C, self.y >= operand)
        self._set_nz(result)

    # --- BIT ---
    def _op_BIT(self, mode: str, next_pc: int) -> None:
        if mode == IMM:
            operand = self.mem.read(self.pc + 1)
            self._set_flag(FLAG_Z, (self.a & operand) == 0)
        else:
            addr = self._resolve_addr(mode)
            operand = self.mem.read(addr)
            self._set_flag(FLAG_Z, (self.a & operand) == 0)
            self._set_flag(FLAG_N, bool(operand & 0x80))
            self._set_flag(FLAG_V, bool(operand & 0x40))

    # --- Flags ---
    def _op_CLC(self, mode: str, next_pc: int) -> None:
        self._set_flag(FLAG_C, False)

    def _op_SEC(self, mode: str, next_pc: int) -> None:
        self._set_flag(FLAG_C, True)

    def _op_CLD(self, mode: str, next_pc: int) -> None:
        self._set_flag(FLAG_D, False)

    def _op_SED(self, mode: str, next_pc: int) -> None:
        self._set_flag(FLAG_D, True)

    def _op_CLI(self, mode: str, next_pc: int) -> None:
        self._set_flag(FLAG_I, False)

    def _op_SEI(self, mode: str, next_pc: int) -> None:
        self._set_flag(FLAG_I, True)

    def _op_CLV(self, mode: str, next_pc: int) -> None:
        self._set_flag(FLAG_V, False)

    # --- Stack ---
    def _op_PHA(self, mode: str, next_pc: int) -> None:
        self._push(self.a)

    def _op_PHP(self, mode: str, next_pc: int) -> None:
        self._push(self.p | FLAG_B | FLAG_U)

    def _op_PHX(self, mode: str, next_pc: int) -> None:
        self._push(self.x)

    def _op_PHY(self, mode: str, next_pc: int) -> None:
        self._push(self.y)

    def _op_PLA(self, mode: str, next_pc: int) -> None:
        self.a = self._pop()
        self._set_nz(self.a)

    def _op_PLP(self, mode: str, next_pc: int) -> None:
        self.p = (self._pop() & ~FLAG_B) | FLAG_U

    def _op_PLX(self, mode: str, next_pc: int) -> None:
        self.x = self._pop()
        self._set_nz(self.x)

    def _op_PLY(self, mode: str, next_pc: int) -> None:
        self.y = self._pop()
        self._set_nz(self.y)

    # --- Branches ---
    def _do_branch(self, condition: bool, next_pc: int) -> Optional[int]:
        if condition:
            return self._resolve_addr(REL)
        return None

    def _op_BCC(self, mode: str, next_pc: int) -> Optional[int]:
        return self._do_branch(not self._get_flag(FLAG_C), next_pc)

    def _op_BCS(self, mode: str, next_pc: int) -> Optional[int]:
        return self._do_branch(self._get_flag(FLAG_C), next_pc)

    def _op_BEQ(self, mode: str, next_pc: int) -> Optional[int]:
        return self._do_branch(self._get_flag(FLAG_Z), next_pc)

    def _op_BNE(self, mode: str, next_pc: int) -> Optional[int]:
        return self._do_branch(not self._get_flag(FLAG_Z), next_pc)

    def _op_BMI(self, mode: str, next_pc: int) -> Optional[int]:
        return self._do_branch(self._get_flag(FLAG_N), next_pc)

    def _op_BPL(self, mode: str, next_pc: int) -> Optional[int]:
        return self._do_branch(not self._get_flag(FLAG_N), next_pc)

    def _op_BVC(self, mode: str, next_pc: int) -> Optional[int]:
        return self._do_branch(not self._get_flag(FLAG_V), next_pc)

    def _op_BVS(self, mode: str, next_pc: int) -> Optional[int]:
        return self._do_branch(self._get_flag(FLAG_V), next_pc)

    def _op_BRA(self, mode: str, next_pc: int) -> Optional[int]:
        return self._resolve_addr(REL)

    # --- Jumps/Calls ---
    def _op_JMP(self, mode: str, next_pc: int) -> Optional[int]:
        if mode == ABS:
            lo = self.mem.read(self.pc + 1)
            hi = self.mem.read(self.pc + 2)
            return (hi << 8) | lo
        else:
            return self._resolve_addr(mode)

    def _op_JSR(self, mode: str, next_pc: int) -> Optional[int]:
        self._push_word((self.pc + 2) & 0xFFFF)
        lo = self.mem.read(self.pc + 1)
        hi = self.mem.read(self.pc + 2)
        return (hi << 8) | lo

    def _op_RTS(self, mode: str, next_pc: int) -> Optional[int]:
        addr = self._pop_word()
        return (addr + 1) & 0xFFFF

        # --- Interrupt Ops ---

    def _op_BRK(self, mode: str, next_pc: int) -> Optional[int]:
        """
        Execute BRK instruction.
        Pushes PCH, PCL, P (with B set). Sets I flag.
        Jumps to IRQ Vector ($FFFE/$FFFF).
        Returns the vector address.
        """
        # 1. Save Return Address (PC already points to next instr due to step() logic)
        # In your step(), next_pc is calculated as pc + 1 + operand_size.
        # For BRK (IMP), operand_size=0? Or 1?
        # Standard 6502: BRK is 1 byte. Next PC is PC+1.
        # Your step() calculates next_pc = (self.pc + 1 + operand_bytes).
        # If MODE_SIZE[IMP] is 1, then operand_bytes might be 0 or 1 depending on impl.
        # Let's assume 'next_pc' passed to handler IS the correct return address.

        ret_addr = next_pc

        # 2. Push Return Address (High Byte First, then Low Byte)
        self._push((ret_addr >> 8) & 0xFF)
        self._push(ret_addr & 0xFF)

        # 3. Push Status Register with B flag SET
        status_for_stack = self.p | FLAG_B | FLAG_U
        self._push(status_for_stack)

        # 4. Set I flag (Disable Interrupts)
        self._set_flag(FLAG_I, True)

        # 5. Fetch IRQ Vector ($FFFE/$FFFF)
        lo = self.mem.read(0xFFFE)
        hi = self.mem.read(0xFFFF)

        irq_addr = (hi << 8) | lo

        # DEBUG: Uncomment to verify BRK vectors correctly
        # print(f"[DBG BRK] Jumping to IRQ Vector ${irq_addr:04X}")

        # 6. RETURN the vector address
        return irq_addr

    def _op_RTI(self, mode: str, next_pc: int) -> Optional[int]:
        """
        Return from Interrupt.
        Returns the new PC address to be assigned by the caller.
        """
        # 1. Pull Status Register
        pulled_p = self._pop()

        # 2. Restore P, ensuring B is cleared (since it's not a real latch)
        # Also ensure U is set (unused bit)
        self.p = (pulled_p & ~FLAG_B) | FLAG_U

        # 3. Pull PC (Low then High)
        pcl = self._pop()
        pch = self._pop()

        new_pc = (pch << 8) | pcl

        # DEBUG: Print what we are returning
        # print(f"[DEBUG RTI] Returning PC=${new_pc:04X}")

        # 4. RETURN the address instead of setting self.pc
        return new_pc

    def _op_WAI(self, mode: str, next_pc: int) -> None:
        self._halt(HaltReason.WAI)

    def _op_STP(self, mode: str, next_pc: int) -> None:
        self._halt(HaltReason.STP)

    def _op_NOP(self, mode: str, next_pc: int) -> None:
        pass

    # --- TRB/TSB ---
    def _op_TRB(self, mode: str, next_pc: int) -> None:
        addr = self._resolve_addr(mode)
        val = self.mem.read(addr)
        self._set_flag(FLAG_Z, (self.a & val) == 0)
        self.mem.write(addr, val & (~self.a & 0xFF))

    def _op_TSB(self, mode: str, next_pc: int) -> None:
        addr = self._resolve_addr(mode)
        val = self.mem.read(addr)
        self._set_flag(FLAG_Z, (self.a & val) == 0)
        self.mem.write(addr, val | self.a)

    # --- Rockwell Bit Manipulation Helpers ---
    def _do_rmb(self, bit: int) -> None:
        addr = self._resolve_addr(ZP)
        val = self.mem.read(addr)
        self.mem.write(addr, val & ~(1 << bit) & 0xFF)

    def _do_smb(self, bit: int) -> None:
        addr = self._resolve_addr(ZP)
        val = self.mem.read(addr)
        self.mem.write(addr, val | (1 << bit))

    def _do_bbr(self, bit: int, next_pc: int) -> Optional[int]:
        zp_addr = self.mem.read(self.pc + 1) & 0xFF
        val = self.mem.read(zp_addr)
        if not (val & (1 << bit)):
            offset = self.mem.read(self.pc + 2)
            if offset & 0x80:
                offset -= 256
            return (self.pc + 3 + offset) & 0xFFFF
        return None

    def _do_bbs(self, bit: int, next_pc: int) -> Optional[int]:
        zp_addr = self.mem.read(self.pc + 1) & 0xFF
        val = self.mem.read(zp_addr)
        if val & (1 << bit):
            offset = self.mem.read(self.pc + 2)
            if offset & 0x80:
                offset -= 256
            return (self.pc + 3 + offset) & 0xFFFF
        return None


# Generate RMB/SMB/BBR/BBS methods
for _bit in range(8):
    setattr(CPU65C02, f"_op_RMB{_bit}",
            lambda self, mode, npc, b=_bit: self._do_rmb(b))
    setattr(CPU65C02, f"_op_SMB{_bit}",
            lambda self, mode, npc, b=_bit: self._do_smb(b))
    setattr(CPU65C02, f"_op_BBR{_bit}",
            lambda self, mode, npc, b=_bit: self._do_bbr(b, npc))
    setattr(CPU65C02, f"_op_BBS{_bit}",
            lambda self, mode, npc, b=_bit: self._do_bbs(b, npc))
