"""
AIM-65 Display Subsystem — 6520 PIA + 5x DL1416 Intelligent Displays
HAL Device mapped at $AC00-$AC03

LOGIC: LAZY STREAMING WITH CURSOR-BASED NEWLINE DETECTION
1. Maintains a 20-char internal buffer.
2. Tracks Cursor Position via RB Bit 7 (Command Mode).
3. Output Strategy:
   - Visible Non-Space characters trigger a FLUSH.
   - Wrap-Around (Idx 0 after Idx > 0) triggers Newline IF visible.
   - CLEAR DETECTION: If buffer becomes all blanks, reset state.
   - CURSOR TRIGGER: If Cursor is turned ON at Index 0, force Newline
     (handles apps like BASIC that clear screen but don't immediately print).
"""
from __future__ import annotations
import sys

# Import the base class from the HAL package or Memory module
from ..base import HALDevice

# Hardware Constants
NUM_MODULES = 5
DIGITS_PER_MODULE = 4
PHYSICAL_WIDTH = NUM_MODULES * DIGITS_PER_MODULE  # 20

# PIA Register Offsets
REG_RA  = 0x00
REG_CRA = 0x01
REG_RB  = 0x02
REG_CRB = 0x03
CR_DDR_SELECT = 0x04


class AIM65Display(HALDevice):
    def __init__(self, base: int = 0xAC00, name: str = "AIM65_DISPLAY") -> None:
        # Store in private attributes to satisfy Abstract Properties if needed
        self._base = base & 0xFFFF
        self._size = 4       # PIA has 4 registers (0x00-0x03)
        self._name = name

        # PIA Registers
        self._ra: int = 0xFF
        self._cra: int = 0x00
        self._rb: int = 0x00
        self._crb: int = 0x00
        self._ddr_a: int = 0x00
        self._ddr_b: int = 0x00

        # Internal State: Simulated DL1416 RAM (20 chars)
        self._buffer: list[str] = [' '] * PHYSICAL_WIDTH

        # Cursor Tracking
        # -1 means no cursor is active. 0-19 means cursor is at that index.
        self._cursor_pos: int = -1

        # Streaming Tracker
        self._last_printed_idx: int = -1
        self._line_active: bool = False

    # ------------------------------------------------------------------
    # ABSTRACT PROPERTY IMPLEMENTATIONS
    # ------------------------------------------------------------------

    @property
    def base(self) -> int:
        return self._base

    @property
    def size(self) -> int:
        return self._size

    @property
    def name(self) -> str:
        return self._name

    @property
    def base_addr(self) -> int:
        return self._base

    # ------------------------------------------------------------------
    # DEVICE LOGIC
    # ------------------------------------------------------------------

    def read(self, addr: int) -> int:
        offset = (addr - self._base) & 0x03
        if offset == REG_RA:
            return self._ddr_a if not (self._cra & CR_DDR_SELECT) else self._ra
        elif offset == REG_CRA: return self._cra
        elif offset == REG_RB:
            return self._ddr_b if not (self._crb & CR_DDR_SELECT) else self._rb
        elif offset == REG_CRB: return self._crb
        return 0xFF

    def write(self, addr: int, value: int) -> None:
        offset = (addr - self._base) & 0x03
        value &= 0xFF

        if offset == REG_RA:
            if not (self._cra & CR_DDR_SELECT):
                self._ddr_a = value
            else:
                old_ra = self._ra
                self._ra = value
                # Detect Falling Edge of WR (Bit 7)
                if (old_ra & 0x80) and not (value & 0x80):
                    self._process_write_pulse()
        elif offset == REG_CRA: self._cra = value
        elif offset == REG_RB:
            if not (self._crb & CR_DDR_SELECT): self._ddr_b = value
            else: self._rb = value
        elif offset == REG_CRB: self._crb = value

    def reset(self) -> None:
        self._ra = 0xFF
        self._cra = 0x00
        self._rb = 0x00
        self._crb = 0x00
        self._ddr_a = 0x00
        self._ddr_b = 0x00
        self._buffer = [' '] * PHYSICAL_WIDTH
        self._cursor_pos = -1
        self._last_printed_idx = -1
        self._line_active = False

    def _decode_index_from_pa(self, pa_val: int) -> int:
        """Decode Global Index (0-19) from Port A Control Byte."""
        cs_bits = (pa_val >> 2) & 0x1F
        module = -1
        for i in range(5):
            if not (cs_bits & (1 << i)):
                module = i
                break
        if module == -1:
            return -1

        digit = pa_val & 0x03
        # Visual Index: Module 0 Left, Digit 3 Left-most on module
        visual_idx = (module * DIGITS_PER_MODULE) + (3 - digit)
        return visual_idx

    def _is_blank_char(self, char: str) -> bool:
        """Helper to determine if a char should be treated as 'blank' for clearing/output logic."""
        if char == ' ':
            return True
        ord_val = ord(char)
        # Treat Null, Control Chars, High Bit Garbage, AND '^' (Placeholder) as blank
        if ord_val < 0x20 or ord_val >= 0x7F:
            return True
        if char == '^':
            return True
        return False

    def _process_write_pulse(self) -> None:
        global_idx = self._decode_index_from_pa(self._ra)

        if global_idx < 0 or global_idx >= PHYSICAL_WIDTH:
            return

        raw_data = self._rb & 0x7F
        is_command = not bool(self._rb & 0x80) # Bit 7 = 0 means Command/Cursor

        # --- HANDLE CURSOR COMMANDS ---
        if is_command:
            # Check if Cursor is being turned ON (Bit 0 of data is 1)
            # Note: Some implementations might use other bits, but standard DL1416
            # uses Bit 0 for Cursor On/Off when Bit 7 is 0.
            if raw_data & 0x01:
                self._cursor_pos = global_idx

                # KEY LOGIC: If Cursor moves to Index 0, it signals start of new line context.
                # If we were previously active (printed something), force a newline now.
                # This handles BASIC clearing screen then placing cursor at 0 without printing.
                if global_idx == 0 and (self._line_active or self._last_printed_idx > -1):
                    sys.stderr.write("\n")
                    sys.stderr.flush()
                    # Reset state for the new line
                    self._line_active = False
                    self._last_printed_idx = -1
            else:
                # Cursor Off
                if self._cursor_pos == global_idx:
                    self._cursor_pos = -1

            # Return early; commands do not update text buffer
            return

        # --- HANDLE DATA WRITES ---

        # Determine character representation
        new_char = ' '
        if 0x20 <= raw_data <= 0x7E:
            new_char = chr(raw_data)
        elif raw_data == 0x7F:
             new_char = chr(0x7F) # DEL
        else:
             new_char = chr(raw_data) # Control char

        # 1. Update Internal Buffer
        self._buffer[global_idx] = new_char

        # 2. Logic Branch

        # CHECK FOR WRAP-AROUND FIRST
        # If we are writing to Index 0, and we had previously printed something beyond Index 0,
        # it implies a new logical line has started.
        if global_idx == 0 and self._last_printed_idx > 0:

            is_visible = (new_char != ' ') and (not self._is_blank_char(new_char))

            if is_visible:
                # Emit newline to separate the old partial line from the new one
                sys.stderr.write("\n")
                sys.stderr.flush()

                # Reset state to treat this as a fresh start
                self._line_active = True
                self._last_printed_idx = -1
            else:
                # Do NOT print newline. Just reset tracker.
                self._line_active = False
                self._last_printed_idx = -1

        # Is it a visible character?
        is_visible = (new_char != ' ') and (not self._is_blank_char(new_char))

        if is_visible:
            # --- VISIBLE CHARACTER ARRIVED ---

            # A. Check if we need to start a new line (initially)
            if not self._line_active:
                sys.stderr.write("\n")
                sys.stderr.flush()
                self._line_active = True
                self._last_printed_idx = -1

            # FIX FOR ISSUE A: Handle Overwrites
            if global_idx == self._last_printed_idx:
                sys.stderr.write(new_char)
                sys.stderr.flush()
            else:
                # Normal Flush Logic
                start_scan = self._last_printed_idx + 1
                end_scan = global_idx

                if start_scan <= end_scan:
                    segment = "".join(self._buffer[start_scan:end_scan + 1])
                    sys.stderr.write(segment)
                    sys.stderr.flush()

                self._last_printed_idx = global_idx

        else:
            # --- NON-VISIBLE / SPACE / CONTROL CHAR ARRIVED ---

            # C. Check if the entire buffer is now empty (Clear Detected)
            is_all_spaces = True
            for c in self._buffer:
                if not self._is_blank_char(c):
                    is_all_spaces = False
                    break

            if is_all_spaces:
                # Reset state for next line
                self._line_active = False
                self._last_printed_idx = -1

    def get_display_text(self) -> str:
        """Return the current virtual screen content."""
        return "".join(self._buffer)

    def force_newline(self) -> None:
        """
        External trigger to advance the terminal cursor to the next line.
        Used when the host application (e.g., BASIC) expects a line break
        upon user input (Enter) but does not perform a full display clear operation.
        """
        sys.stderr.write("\n")
        sys.stderr.flush()
        # Reset streaming state to ensure next character starts a fresh line context
        self._last_printed_idx = -1
        self._line_active = False
