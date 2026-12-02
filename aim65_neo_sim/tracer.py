"""
NWasm65-Sim Tracer
Handles instruction tracing, disassembly, and output formatting.
Updated for multi-CPU support (65C02 / 65C816).
"""
from __future__ import annotations
import sys
from typing import TextIO, Optional, Dict, Tuple, List

# We no longer import global REVERSE_OPCODES directly here.
# Instead, they are passed into the constructor.

class Tracer:
    """
    Generates execution traces for the simulator.

    Args:
        mem: MemoryBus instance.
        listing: ListingMap instance for source code correlation.
        output_file: File object or None (defaults to stderr).
        opcodes_map: Dictionary mapping Opcode -> (Mnemonic, Mode).
        mode_sizes: Dictionary mapping Mode -> Byte Count.
        cpu_name: String identifier ("65C02" or "65C816") for headers.
        addr_width: Integer (16 or 24) determining hex padding.
    """

    def __init__(
        self,
        mem,
        listing,
        output_file: Optional[TextIO] = None,
        opcodes_map: Optional[Dict[int, Tuple[str, str]]] = None,
        mode_sizes: Optional[Dict[str, int]] = None,
        cpu_name: str = "65C02",
        addr_width: int = 16
    ) -> None:
        self.mem = mem
        self.listing = listing
        self.output = output_file if output_file else sys.stderr

        # Default to empty maps if not provided (should be caught by main.py logic though)
        self.opcodes = opcodes_map or {}
        self.modes = mode_sizes or {}

        self.cpu_name = cpu_name.upper()
        self.addr_width = addr_width
        self._hex_fmt = f"${{pc:0{addr_width // 4}X}}" # e.g., $XXXX or $XXXXXX

    def close(self) -> None:
        if self.output and self.output is not sys.stderr:
            try:
                self.output.close()
            except Exception:
                pass

    def _format_addr(self, addr: int) -> str:
        """Format address according to CPU width."""
        if self.addr_width == 24:
            return f"${addr & 0xFFFFFF:06X}"
        else:
            return f"${addr & 0xFFFF:04X}"

    def write_header(
        self,
        rom_name: str,
        rom_size: int,
        load_addr: int,
        listing_name: str,
        num_symbols: int,
        start_pc: int,
        breakpoints: set,
        max_steps: int
    ) -> None:
        """Write simulation metadata header."""
        self.output.write("=" * 70 + "\n")
        self.output.write(f" NWASM65-SIM TRACE OUTPUT\n")
        self.output.write(f" CPU Core      : {self.cpu_name}\n")
        self.output.write(f" ROM Image     : {rom_name}\n")
        self.output.write(f" ROM Size      : {rom_size} bytes\n")
        self.output.write(f" Load Address  : {self._format_addr(load_addr)}\n")
        self.output.write(f" Listing File  : {listing_name}\n")
        self.output.write(f" Symbols Loaded: {num_symbols}\n")
        self.output.write(f" Start PC      : {self._format_addr(start_pc)}\n")
        self.output.write(f" Breakpoints   : {[self._format_addr(bp) for bp in sorted(breakpoints)]}\n")
        self.output.write(f" Max Steps     : {'Unlimited' if max_steps == 0 else max_steps}\n")
        self.output.write("=" * 70 + "\n")
        self.output.write(f"{'PC':<10} {'STEP':<8} {'BYTES':<15} {'MNEMONIC':<12} {'OPERAND':<10} {'SOURCE'}\n")
        self.output.write("-" * 70 + "\n")

    def trace_reset(self) -> None:
        """Log the initial reset state."""
        pc_str = self._format_addr(self.mem.read(0xFFFC) | (self.mem.read(0xFFFD) << 8)) \
                 if self.addr_width == 16 else \
                 self._format_addr(0) # Simplified for 816, usually handled by CPU.reset()

        # Note: In main.py, we call tracer.trace_reset() after cpu.reset().
        # So we can just log the current PC of the CPU if accessible,
        # but Tracer doesn't hold CPU ref. We rely on main.py passing info or
        # we skip detailed reset trace if not critical.
        pass

    def trace_instruction(
        self,
        pc: int,
        step_count: int,
        inst_bytes: bytes
    ) -> None:
        """
        Trace a single instruction execution.

        Args:
            pc: Program Counter BEFORE execution.
            step_count: Current step number.
            inst_bytes: Raw bytes of the instruction (Opcode + Operands).
        """
        if not inst_bytes:
            return

        opcode = inst_bytes[0]
        lookup = self.opcodes.get(opcode)

        mnemonic = "???"
        operand_str = ""
        source_line = ""

        if lookup:
            mnemonic, mode = lookup

            # Calculate operand display
            # We need to know how many bytes belong to the operand vs opcode
            total_size = len(inst_bytes)

            # Decode operands based on mode and available bytes
            operand_str = self._decode_operand(mode, inst_bytes, pc)

            # Lookup source line if listing is available
            if self.listing:
                source_line = self.listing.get_source(pc)
        else:
            # Unknown opcode
            mnemonic = f".BYTE ${opcode:02X}"
            operand_str = " ".join(f"{b:02X}" for b in inst_bytes[1:])
            if self.listing:
                source_line = self.listing.get_source(pc)

        # Format Bytes column
        bytes_hex = " ".join(f"{b:02X}" for b in inst_bytes)

        # Align columns roughly
        # PC (10 chars), STEP (8 chars), BYTES (15 chars), MNEM (12 chars), OPERAND (10 chars), SOURCE (rest)
        pc_str = self._format_addr(pc)
        step_str = f"{step_count:<8}"
        bytes_col = f"{bytes_hex:<15}"
        mnem_col = f"{mnemonic:<12}"
        oper_col = f"{operand_str:<10}"

        line = f"{pc_str:<10} {step_str} {bytes_col} {mnem_col} {oper_col} {source_line}"

        self.output.write(line + "\n")
        self.output.flush()

    def _decode_operand(self, mode: str, inst_bytes: bytes, pc: int) -> str:
        """Helper to format operand string based on addressing mode."""
        if len(inst_bytes) <= 1:
            return ""

        operands = inst_bytes[1:]

        if mode == "IMMEDIATE":
            if len(operands) >= 1:
                val = operands[0]
                # Check if 16-bit immediate (harder without M flag context in tracer alone,
                # but we can guess based on mode size or just show bytes)
                # For 65C816, IMM can be 1 or 2 bytes.
                # If MODE_SIZE says 3 bytes total (Op+2), it's likely 16-bit.
                # Let's look at our mode_sizes dict.
                expected_total = self.modes.get(mode, 2)
                actual_total = len(inst_bytes)

                if actual_total >= 3: # Op + 2 bytes
                    val16 = (operands[1] << 8) | operands[0]
                    return f"#${val16:04X}"
                else:
                    return f"#${val:02X}"

        elif mode == "ZERO PAGE":
            return f"${operands[0]:02X}"

        elif mode == "ZERO PAGE,X":
            return f"${operands[0]:02X},X"

        elif mode == "ZERO PAGE,Y":
            return f"${operands[0]:02X},Y"

        elif mode == "ABSOLUTE":
            if len(operands) >= 2:
                val = (operands[1] << 8) | operands[0]
                return f"${val:04X}"
            return "?"

        elif mode == "ABSOLUTE,X":
            if len(operands) >= 2:
                val = (operands[1] << 8) | operands[0]
                return f"${val:04X},X"
            return "?"

        elif mode == "ABSOLUTE,Y":
            if len(operands) >= 2:
                val = (operands[1] << 8) | operands[0]
                return f"${val:04X},Y"
            return "?"

        elif mode == "INDIRECT":
            if len(operands) >= 2:
                val = (operands[1] << 8) | operands[0]
                return f"(${val:04X})"
            return "?"

        elif mode == "(INDEX,X)":
            return f"(${operands[0]:02X},X)"

        elif mode == "(INDEX),Y":
            return f"(${operands[0]:02X}),Y"

        elif mode == "RELATIVE":
            offset = operands[0]
            if offset & 0x80:
                offset -= 256
            target = (pc + 2 + offset) & 0xFFFFFF if self.addr_width == 24 else (pc + 2 + offset) & 0xFFFF
            return f"${target:04X}" if self.addr_width==16 else f"${target:06X}"

        # --- 65C816 Specific Modes ---
        elif mode == "LONG ABSOLUTE":
            if len(operands) >= 3:
                bank = operands[2]
                low_mid = (operands[1] << 8) | operands[0]
                return f"${bank:02X}${low_mid:04X}"
            return "?"

        elif mode == "LONG ABS,X":
            if len(operands) >= 3:
                bank = operands[2]
                low_mid = (operands[1] << 8) | operands[0]
                return f"${bank:02X}${low_mid:04X},X"
            return "?"

        elif mode == "LONG INDIRECT":
            if len(operands) >= 2:
                ptr = (operands[1] << 8) | operands[0]
                return f"[${ptr:04X}]"
            return "?"

        elif mode == "STACK RELATIVE":
            return f"${operands[0]:02X},S"

        elif mode == "BLOCK MOVE":
             # MVP/MVN: Src Bank, Dst Bank
             if len(operands) >= 2:
                 return f"${operands[0]:02X},${operands[1]:02X}"
             return "?"

        else:
            # Fallback: Show raw hex
            return " ".join(f"{b:02X}" for b in operands)

    def trace_halt(self, reason: str, final_pc: int) -> None:
        """Log halt condition."""
        self.output.write("-" * 70 + "\n")
        self.output.write(f"HALTED: {reason}\n")
        self.output.write(f"Final PC: {self._format_addr(final_pc)}\n")
        self.output.write("=" * 70 + "\n")
        self.output.flush()

    def trace_max_steps(self, limit: int) -> None:
        """Log max steps reached."""
        self.output.write("-" * 70 + "\n")
        self.output.write(f"STOPPED: Maximum step count ({limit}) reached.\n")
        self.output.write("=" * 70 + "\n")
        self.output.flush()

    def dump_breakpoint_regions(self) -> None:
        """Optional: Dump memory around breakpoint for debugging."""
        pass
