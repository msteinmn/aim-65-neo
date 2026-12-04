"""
AIM-65 Keyboard Interface — MOS R6532 RIOT
HAL Device mapped at $A480-$A48F (Registers)
RAM ($A400-$A47F) is handled by main MemoryBus.

FEATURES:
- Interactive Host Terminal Input (Raw Mode).
- Full Keyboard Matrix with Shift Support.
- Maps Host 'Shift+Key' to AIM-65 Virtual Shift + Key.
"""
from __future__ import annotations
import sys
import select
from typing import Optional, Tuple, Dict

# Assuming HALDevice is in base.py or memory.py
from ..base import HALDevice

# Offsets relative to Base $A480
OFF_PA = 0x00   # $A480 (DRA2) - Column Strobe
OFF_DDRA = 0x01 # $A481
OFF_PB = 0x02   # $A482 (DRB2) - Row Sense
OFF_DDRB = 0x03 # $A483
OFF_T1CL = 0x08 # $A488
OFF_T1CH = 0x09 # $A489
OFF_T2CL = 0x0C # $A48C
OFF_T2CH = 0x0D # $A48D

# KEYBOARD MATRIX DEFINITION
# Rows: PB0 (Index 0) to PB7 (Index 7)
# Cols: PA0 (Index 0) to PA7 (Index 7)
KEYBOARD_MATRIX_COLS = [
    # Col 0 (PA0): Space, None, ., M, B, C, Z, None
    [' ', None, '.', 'M', 'B', 'C', 'Z', None],
    # Col 1 (PA1): None, LF, L, J, G, D, A, None
    [None, '\x0A', 'L', 'J', 'G', 'D', 'A', None],
    # Col 2 (PA2): None, Print, P, I, Y, R, W, ESC
    [None, '\x12', 'P', 'I', 'Y', 'R', 'W', '\x1b'],
    # Col 3 (PA3): Return, None, -, O, U, T, E, Q
    ['\x0D', None, '-', 'O', 'U', 'T', 'E', 'Q'],
    # Col 4 (PA4): Ctrl, None, :, 9, 7, 5, 3, 1
    ['\x03', None, ':', '9', '7', '5', '3', '1'],
    # Col 5 (PA5): Shift, None, 0, 8, 6, 4, 2, F3
    ['\x10', None, '0', '8', '6', '4', '2', '\x13'],
    # Col 6 (PA6): Shift, Del, ; (shifted: +), K, H, F, S, F2
    ['\x11', '\x7F', ';', 'K', 'H', 'F', 'S', '\x14'],
    # Col 7 (PA7): None, None, /, ,, N, V, X, F1
    [None, None, '/', ',', 'N', 'V', 'X', '\x15']
]

# SHIFT MAP
SHIFT_MAP = {
    '!': '1', '"': '2', '#': '3', '$': '4', '%': '5',
    '&': '6', "'": '7', '(': '8', ')': '9',
    '*': ':', '=': '-', '+': ';',
    '@': '\x0a', # LF
    '<': ',', '>': '.', '?': '/'
}

# Build Reverse Lookup: Char -> (Col, Row)
CHAR_TO_POS: Dict[str, Tuple[int, int]] = {}
for c_idx, col_data in enumerate(KEYBOARD_MATRIX_COLS):
    for r_idx, char_val in enumerate(col_data):
        if char_val is not None:
            CHAR_TO_POS[char_val] = (c_idx, r_idx)
            # Map uppercase/lowercase to same position
            if isinstance(char_val, str) and len(char_val) == 1 and char_val.isalpha():
                CHAR_TO_POS[char_val.upper()] = (c_idx, r_idx)
                CHAR_TO_POS[char_val.lower()] = (c_idx, r_idx)

class R6532(HALDevice):
    def __init__(self, base: int = 0xA480, name: str = "RIOT_KB", debug: bool = False) -> None:
        self._base = base & 0xFFFF
        self._size = 16 # Only registers are here; RAM is in MemoryBus
        self._name = name
        self._debug = debug

        self._regs: bytearray = bytearray(16)
        self._regs[OFF_DDRA] = 0xFF # PA Output (Columns)
        self._regs[OFF_DDRB] = 0x00 # PB Input (Rows)

        self._t1_expired: bool = False
        self._t2_expired: bool = False
        self._port_a_latch: int = 0xFF # Current column strobe value

        # Key State Machine
        self._active_key: Optional[Tuple[int, int]] = None # (col, row)
        self._key_pressed_cycles: int = 0
        self._virtual_shift: bool = False

        # For external injection if needed
        self.last_injected_char: Optional[str] = None

    @property
    def name(self) -> str: return self._name

    @property
    def base_addr(self) -> int: return self._base

    @property
    def size(self) -> int: return self._size

    @property
    def base(self) -> int: return self._base

    def _check_host_input(self) -> Optional[str]:
        """Non-blocking read from stdin."""
        try:
            if select.select([sys.stdin], [], [], 0) == ([sys.stdin], [], []):
                char = sys.stdin.read(1)

                # print(f"[RIOT DBG] STDIN READ: {repr(char)}", file=sys.stderr) # <--- ADD THIS

                # --- TRANSLATION LAYER ---
                lookup_char = None

                if char == '\n' or char == '\r':
                    lookup_char = '\x0d' # AIM-65 Return
                elif char in SHIFT_MAP:
                    self._virtual_shift = True
                    lookup_char = SHIFT_MAP[char]
                else:
                    self._virtual_shift = False
                    if char.isalpha():
                        lookup_char = char.upper()
                    else:
                        lookup_char = char

                # Find position
                pos = CHAR_TO_POS.get(lookup_char)
                if pos:
                    self._active_key = pos
                    self._key_pressed_cycles = 0

                    # *** FIX: Set last_injected_char for ALL valid keys ***
                    # This allows main.py to intercept specific keys like DEL/CR
                    self.last_injected_char = lookup_char

                    return lookup_char
                else:
                    if self._debug:
                        sys.stderr.write(f"[KB WARN] Unmapped Char: '{lookup_char}'\n")
                    return None

        except Exception:
            pass
        return None

    def read(self, addr: int) -> int:
        offset = (addr - self._base) & 0x0F

        if offset == OFF_PA:
            return self._regs[OFF_PA]

        elif offset == OFF_PB:
            # 1. Check Host Input
            if self._active_key is None:
                host_char = self._check_host_input()
                if host_char:
                    pos = CHAR_TO_POS.get(host_char)
                    if pos:
                        self._active_key = pos
                        self._key_pressed_cycles = 0

            # 2. Calculate Return Value (Default All High / No Key)
            result = 0xFF

            # 3. Handle Virtual Shift
            # If Shift is active, and we are scanning a Shift Column (5 or 6), pull Row 0 Low.
            if self._virtual_shift:
                # Check if current column is 5 or 6
                # Col 5 mask: Bit 5 is 0. Col 6 mask: Bit 6 is 0.
                is_shift_col = False
                if not (self._port_a_latch & (1 << 5)): is_shift_col = True
                if not (self._port_a_latch & (1 << 6)): is_shift_col = True

                if is_shift_col:
                    result &= ~(1 << 0) # Pull Row 0 (PB0) Low

            # 4. Handle Active Key
            if self._active_key is not None:
                key_col, key_row = self._active_key
                selected_col = -1

                # Determine which column is currently being scanned (lowest bit set in PA latch?
                # Actually, PA drives columns LOW. So we look for bits that are 0.)
                for i in range(8):
                    if not (self._port_a_latch & (1 << i)):
                        selected_col = i
                        break

                if selected_col == key_col:
                    result &= ~(1 << key_row) # Pull corresponding row low

                self._key_pressed_cycles += 1

                # Release after debounce period (simulate key lift)
                if self._key_pressed_cycles > 60:
                    self._active_key = None
                    self._virtual_shift = False

            return result

        elif offset == 5: # Interrupt Flag Register approximation
            val = 0
            if self._t1_expired or self._t2_expired:
                val |= 0x80 # Bit 7 Timer Flag
            return val

        elif offset < len(self._regs):
            return self._regs[offset]

        return 0xFF

    def write(self, addr: int, value: int) -> None:
        offset = (addr - self._base) & 0x0F
        value &= 0xFF

        if offset == OFF_PA:
            self._regs[OFF_PA] = value
            self._port_a_latch = value # Update scan state

        elif offset == OFF_T1CH: # $A489
            self._t1_expired = True

        elif offset == OFF_T2CH: # $A48D
            self._t2_expired = True

        elif offset < len(self._regs):
            self._regs[offset] = value

    def reset(self) -> None:
        self._regs = bytearray(16)
        self._regs[OFF_DDRA] = 0xFF
        self._regs[OFF_DDRB] = 0x00
        self._t1_expired = False
        self._t2_expired = False
        self._port_a_latch = 0xFF
        self._active_key = None
        self._key_pressed_cycles = 0
        self._virtual_shift = False
        self.last_injected_char = None
