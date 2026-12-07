"""
AIM-65 Monitor VIA — MOS 6522 Versatile Interface Adapter
HAL Device mapped at $A800-$A80F

SIMPLIFIED MODEL FOR BOOTSTRAP:
1. PB3 forced HIGH -> Routes I/O to Display/Keyboard, not TTY.
2. IFR Bits 1, 2, 3 (CA2, CB1, CB2) forced HIGH -> Prevents hangs in
   PRNDOT (Printer Strobe) and PAT23 (Printer Motor Home) loops.
3. Timers treated as INSTANT -> Prevents hangs in DELAY routines.
"""
from __future__ import annotations

# Import the base class.
# NOTE: Ensure this matches your actual project structure.
# If HALDevice is in hal/base.py:
from ..base import HALDevice


# Register Offsets
OFFSET_DRB  = 0x00
OFFSET_DRAH = 0x01
OFFSET_DDRB = 0x02
OFFSET_DDRA = 0x03
OFFSET_T1CL = 0x04
OFFSET_T1CH = 0x05
OFFSET_T1LL = 0x06
OFFSET_T1LH = 0x07
OFFSET_T2CL = 0x08
OFFSET_T2CH = 0x09
OFFSET_SR   = 0x0A
OFFSET_ACR  = 0x0B
OFFSET_PCR  = 0x0C
OFFSET_IFR  = 0x0D
OFFSET_IER  = 0x0E
OFFSET_DRAF = 0x0F

# Standard 6522 IFR/IER Bit Masks (Datasheet accurate)
FLAG_CA2    = 0x01  # Bit 0
FLAG_CA1    = 0x02  # Bit 1: SD Card Detect (Schmitt-inverted)
FLAG_SHIFT  = 0x04  # Bit 2
FLAG_CB2    = 0x08  # Bit 3
FLAG_CB1    = 0x10  # Bit 4
FLAG_TIMER2 = 0x20  # Bit 5
FLAG_TIMER1 = 0x40  # Bit 6
FLAG_IRQ    = 0x80  # Bit 7

class VIA6522(HALDevice):
    """Simplified 6522 VIA for AIM-65 Simulation."""

    def __init__(self, base: int, name: str = "", debug: bool = False) -> None:
        # Store values in PRIVATE attributes to satisfy Abstract Properties
        self._base = base
        self._size = 16       # VIA has 16 registers (0x00-0x0F)
        self._name = name
        self.debug = debug

        # Internal Registers
        self._regs: bytearray = bytearray(16)

        # Initialize Defaults
        self._regs[OFFSET_DDRB] = 0x00
        self._regs[OFFSET_DDRA] = 0x00

        # --- SIMULATION FLAGS ---
        # Force Display Mode (PB3 = 1)
        self.pb3_switch_high: bool = True

        # Force Handshake Signals High
        self.force_handshakes: bool = True

        # SD Card Detect on PA6 ($A80F bit 6, Schmitt-inverted: 1=present, 0=absent)
        self.sd_card_present: bool = True

        # Optional external GPIO input overrides & write observer for virtual peripherals
        self.ext_in_a: int = 0xFF
        self.ext_mask_a: int = 0x00
        self.ext_in_b: int = 0x00
        self.ext_mask_b: int = 0x00
        self.on_gpio_write = None

        # Timer 1 countdown state (active when T1CH written & IER bit 6 armed)
        self._t1_latch: int = 0xFFFF
        self._t1_counter: int = 0xFFFF
        self._t1_running: bool = False

        # Timer 2 countdown state (active when T2CH written in timed mode)
        self._t2_latch_lo: int = 0xFF
        self._t2_counter: int = 0xFFFF
        self._t2_running: bool = False

    # ------------------------------------------------------------------
    # ABSTRACT PROPERTY IMPLEMENTATIONS
    # These MUST be defined because the parent class requires them.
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

    # If your base class specifically asks for 'base_addr' instead of 'base':
    @property
    def base_addr(self) -> int:
        return self._base

    # ------------------------------------------------------------------
    # DEVICE LOGIC
    # ------------------------------------------------------------------

    def read(self, addr: int) -> int:
        # Use self.base (the property) for calculation
        offset = (addr - self.base) & 0x0F

        if offset == OFFSET_DRB:
            ddrb = self._regs[OFFSET_DDRB]
            latched_dr = self._regs[OFFSET_DRB]

            result = 0

            # Construct byte based on DDR
            for i in range(8):
                mask = 1 << i
                if ddrb & mask:
                    # Output: Return Latched Value
                    if latched_dr & mask:
                        result |= mask
                else:
                    # Input: Return Simulated Pin State

                    if self.ext_mask_b & mask:
                        if self.ext_in_b & mask:
                            result |= mask
                    elif i == 3:
                        # PB3: TTY/KB Switch
                        if self.pb3_switch_high:
                            result |= mask
                    # Other inputs default to 0 (Low)

            return result

        elif offset == OFFSET_DRAH or offset == OFFSET_DRAF:
            ddra = self._regs[OFFSET_DDRA]
            latched_da = self._regs[OFFSET_DRAH]

            result = 0
            for i in range(8):
                mask = 1 << i
                if ddra & mask:
                    if latched_da & mask:
                        result |= mask
                else:
                    if i == 6:
                        # PA6: Schmitt-inverted SD Card Detect (1 = present, 0 = absent)
                        if self.sd_card_present:
                            result |= mask
                    elif self.ext_mask_a & mask:
                        if self.ext_in_a & mask:
                            result |= mask
                    else:
                        # Keyboard Matrix Inputs: Return 0xFF (No Key Pressed)
                        result |= mask

            return result

        elif offset == OFFSET_T1CL:
            self._regs[OFFSET_IFR] &= ~FLAG_TIMER1
            return self._t1_counter & 0xFF

        elif offset == OFFSET_T2CL:
            self._regs[OFFSET_IFR] &= ~FLAG_TIMER2
            return self._t2_counter & 0xFF

        elif offset == OFFSET_T2CH:
            return (self._t2_counter >> 8) & 0xFF

        elif offset == OFFSET_IFR:
            val = self._regs[OFFSET_IFR] & 0x7F
            if self.force_handshakes:
                mask = FLAG_CA2 | FLAG_CB1 | FLAG_CB2 | FLAG_SHIFT
                if not self._t1_running:
                    mask |= FLAG_TIMER1
                if not self._t2_running and not (self._regs[OFFSET_IER] & FLAG_TIMER2):
                    mask |= FLAG_TIMER2
                val |= mask
            if (self._regs[OFFSET_IFR] & self._regs[OFFSET_IER] & 0x7F) != 0:
                val |= FLAG_IRQ
            return val

        else:
            return self._regs[offset]

    def write(self, addr: int, value: int) -> None:
        # Use self.base (the property) for calculation
        offset = (addr - self.base) & 0x0F
        value &= 0xFF

        # Standard register writes
        if offset == OFFSET_DRB:
            self._regs[OFFSET_DRB] = value
            if self.on_gpio_write is not None:
                self.on_gpio_write(self)
        elif offset == OFFSET_DRAH:
            self._regs[OFFSET_DRAH] = value
            self._regs[OFFSET_DRAF] = value
            if self.on_gpio_write is not None:
                self.on_gpio_write(self)
        elif offset == OFFSET_DRAF:
            self._regs[OFFSET_DRAF] = value
            self._regs[OFFSET_DRAH] = value
            if self.on_gpio_write is not None:
                self.on_gpio_write(self)
        elif offset == OFFSET_DDRB:
            self._regs[OFFSET_DDRB] = value
            if self.on_gpio_write is not None:
                self.on_gpio_write(self)
        elif offset == OFFSET_DDRA:
            self._regs[OFFSET_DDRA] = value
            if self.on_gpio_write is not None:
                self.on_gpio_write(self)
        elif offset == OFFSET_T1CL:
            self._regs[OFFSET_T1CL] = value
            self._regs[OFFSET_T1LL] = value
        elif offset == OFFSET_T1CH:
            self._regs[OFFSET_T1CH] = value
            self._regs[OFFSET_T1LH] = value
            self._t1_latch = (value << 8) | self._regs[OFFSET_T1LL]
            self._t1_counter = self._t1_latch
            self._regs[OFFSET_IFR] &= ~FLAG_TIMER1
            self._t1_running = True
        elif offset == OFFSET_T1LL:
            self._regs[OFFSET_T1LL] = value
        elif offset == OFFSET_T1LH:
            self._regs[OFFSET_T1LH] = value
        elif offset == OFFSET_T2CL:
            self._regs[OFFSET_T2CL] = value
            self._t2_latch_lo = value
        elif offset == OFFSET_T2CH:
            self._regs[OFFSET_T2CH] = value
            self._t2_counter = (value << 8) | self._t2_latch_lo
            self._regs[OFFSET_IFR] &= ~FLAG_TIMER2
            self._t2_running = True
        elif offset == OFFSET_SR:
            self._regs[OFFSET_SR] = value
        elif offset == OFFSET_ACR:
            self._regs[OFFSET_ACR] = value
        elif offset == OFFSET_PCR:
            self._regs[OFFSET_PCR] = value
        elif offset == OFFSET_IFR:
            # Writing 1s clears the corresponding IFR bits
            self._regs[OFFSET_IFR] &= ~(value & 0x7F)
        elif offset == OFFSET_IER:
            # Bit 7 = 1 sets enabled bits; Bit 7 = 0 clears enabled bits
            if value & 0x80:
                self._regs[OFFSET_IER] |= (value & 0x7F)
            else:
                self._regs[OFFSET_IER] &= ~(value & 0x7F)
        else:
            self._regs[offset] = value

    def reset(self) -> None:
        self._regs = bytearray(16)
        self._regs[OFFSET_DDRB] = 0x00
        self._regs[OFFSET_DDRA] = 0x00
        self.force_handshakes = True
        self._t1_latch = 0xFFFF
        self._t1_counter = 0xFFFF
        self._t1_running = False
        self._t2_latch_lo = 0xFF
        self._t2_counter = 0xFFFF
        self._t2_running = False

    def set_pb3_mode(self, display_mode: bool) -> None:
        self.pb3_switch_high = display_mode

    @property
    def irq_active(self) -> bool:
        return (self._regs[OFFSET_IFR] & self._regs[OFFSET_IER] & 0x7F) != 0

    def set_sd_card_present(self, present: bool) -> None:
        new_state = bool(present)
        old_state = self.sd_card_present
        self.sd_card_present = new_state
        if new_state != old_state:
            pcr_ca1_rising = bool(self._regs[OFFSET_PCR] & 0x01)
            if (new_state and pcr_ca1_rising) or ((not new_state) and (not pcr_ca1_rising)):
                self._regs[OFFSET_IFR] |= FLAG_CA1

    def tick(self, cycles: int = 4) -> None:
        if self._t1_running:
            self._t1_counter -= cycles
            if self._t1_counter <= 0:
                self._regs[OFFSET_IFR] |= FLAG_TIMER1
                if self._regs[OFFSET_ACR] & 0x40:
                    self._t1_counter += self._t1_latch + 2
                else:
                    self._t1_running = False

        if self._t2_running and (self._regs[OFFSET_ACR] & 0x20) == 0:
            self._t2_counter -= cycles
            if self._t2_counter <= 0:
                self._regs[OFFSET_IFR] |= FLAG_TIMER2
                self._t2_running = False
