"""
NWasm65-Sim Memory Bus
Supports:
1. Legacy AIM-65: 64 KB RAM/Flash address space ($0000-$FFFF)
2. AIM-65 NEO: Linear 24-bit architecture:
   - $000000 - $1FFFFF (Banks $00-$1F): 2 MB uninterrupted SRAM
   - $200000 - $27FFFF (Banks $20-$27): 512 KB Flash
   - $00A000 - $00AFFF: Bank 0-only I/O & Shared Monitor RAM window
   - $00E000 - $00FFFF: CPLD Boot Overlay (Option A: reads from Flash $20E000
     with write-through to Bank 0 SRAM until RAM_EN_E000=1; write-protected
     when MON_WP=1)
"""
from __future__ import annotations
from typing import List, Tuple, Optional
from .hal.base import HALDevice

MemoryDevice = HALDevice

FLASH_BASE = 0x200000
FLASH_SIZE = 512 * 1024       # $200000 - $27FFFF (Banks $20-$27)
SRAM_SIZE  = 2 * 1024 * 1024  # $000000 - $1FFFFF (Banks $00-$1F)


class NEOCPLDState:
    """Models the linear NEO CPLD softswitch registers ($00A000-$00A07F)."""
    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        # Config Reg 1 ($00A000-$00A03F)
        self.ram_en_e000: bool = False  # Bit 0: 0 = read $00E000-$00FFFF from Flash $20E000; 1 = SRAM
        self.mon_wp: bool = False       # Bit 1: 1 = write-protect $00E000-$00FFFF SRAM

        # Config Reg 2 ($00A040-$00A07F)
        self.flash_wr_en: bool = False  # Bit 0: Flash program/erase enable
        self.step_nmi_en: bool = False  # Bit 1: Hardware single-step NMI enable
        self.brk_trap_en: bool = False  # Bit 2: BRK trap enable
        self.slow_mode_en: bool = False # Bit 3: Slow clock mode enable

    def write_config(self, addr: int, value: int) -> None:
        """Decode writes to $00A000-$00A07F according to A7 and A6."""
        a7 = bool(addr & 0x80)
        a6 = bool(addr & 0x40)

        if not a7 and not a6:
            # $00A000 - $00A03F: Config Reg 1
            self.ram_en_e000 = bool(value & 0x01)
            self.mon_wp      = bool(value & 0x02)

        elif not a7 and a6:
            # $00A040 - $00A07F: Config Reg 2
            self.flash_wr_en  = bool(value & 0x01)
            self.step_nmi_en  = bool(value & 0x02)
            self.brk_trap_en  = bool(value & 0x04)
            self.slow_mode_en = bool(value & 0x08)



class SST39VF040State:
    """Strict SST39VF040 (512 KB, 4 KB sectors) Software Data Protection state machine."""
    IDLE = 0
    UNLOCK1 = 1       # Saw 5555=AA
    UNLOCK2 = 2       # Saw 2AAA=55
    PROGRAM = 3       # Saw 5555=A0 -> next write programs byte
    ERASE_SETUP = 4   # Saw 5555=80
    ERASE_U1 = 5      # Saw 5555=AA after 80
    ERASE_U2 = 6      # Saw 2AAA=55 after 80 -> next write 30H erases 4 KB sector

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.state = self.IDLE
        self.poll_reads_left = 0
        self.toggle_bit = 0x00
        self.sector_erases = 0
        self.bytes_programmed = 0
        self.protocol_errors = 0
        self.erased_sectors = []

    def read_byte(self, flash: bytearray, offset: int) -> int:
        if self.poll_reads_left > 0:
            self.poll_reads_left -= 1
            self.toggle_bit ^= 0x40  # DQ6 toggle
            return (flash[offset] & 0xBF) | self.toggle_bit
        return flash[offset]

    def write_byte(self, flash: bytearray, offset: int, value: int) -> None:
        cmd_addr = offset & 0x7FFF
        if self.state == self.IDLE:
            if cmd_addr == 0x5555 and value == 0xAA:
                self.state = self.UNLOCK1
            else:
                self.protocol_errors += 1
        elif self.state == self.UNLOCK1:
            if cmd_addr == 0x2AAA and value == 0x55:
                self.state = self.UNLOCK2
            else:
                self.protocol_errors += 1
                self.state = self.IDLE
        elif self.state == self.UNLOCK2:
            if cmd_addr == 0x5555 and value == 0xA0:
                self.state = self.PROGRAM
            elif cmd_addr == 0x5555 and value == 0x80:
                self.state = self.ERASE_SETUP
            else:
                self.protocol_errors += 1
                self.state = self.IDLE
        elif self.state == self.PROGRAM:
            # Flash programming can only clear 1 -> 0 bits
            flash[offset] &= value
            self.bytes_programmed += 1
            self.poll_reads_left = 2
            self.state = self.IDLE
        elif self.state == self.ERASE_SETUP:
            if cmd_addr == 0x5555 and value == 0xAA:
                self.state = self.ERASE_U1
            else:
                self.protocol_errors += 1
                self.state = self.IDLE
        elif self.state == self.ERASE_U1:
            if cmd_addr == 0x2AAA and value == 0x55:
                self.state = self.ERASE_U2
            else:
                self.protocol_errors += 1
                self.state = self.IDLE
        elif self.state == self.ERASE_U2:
            if value == 0x30:
                sec_base = offset & ~0x0FFF
                flash[sec_base:sec_base + 0x1000] = b"\xFF" * 0x1000
                self.sector_erases += 1
                self.erased_sectors.append(sec_base)
                self.poll_reads_left = 2
            else:
                self.protocol_errors += 1
            self.state = self.IDLE


class MemoryBus:
    def __init__(self, system: str = "aim65") -> None:
        self.system = system.lower()
        self.cpu = None

        if self.system == "neo":
            self.ram = bytearray(SRAM_SIZE)                 # 2 MB SRAM ($000000-$1FFFFF)
            self.flash = bytearray([0xFF] * FLASH_SIZE)     # 512 KB Flash ($200000-$27FFFF)
            self.flash_chip = SST39VF040State()
            self.cpld = NEOCPLDState()
            self.addr_mask = 0xFFFFFF
        else:
            self.ram = bytearray(0x10000)                   # 64 KB RAM
            self.flash = bytearray([0xFF] * 0x10000)        # 64 KB Flash overlay
            self.cpld = None
            self.addr_mask = 0xFFFF

        self.devices: List[Tuple[int, int, HALDevice]] = []

    def set_cpu(self, cpu) -> None:
        """Attach CPU instance."""
        self.cpu = cpu

    def reset(self) -> None:
        """Reset CPLD state and registered HAL devices."""
        if self.cpld is not None:
            self.cpld.reset()
        for _, _, dev in self.devices:
            dev.reset()

    def load_binary(self, data: bytes, address: int) -> None:
        if not data:
            return

        if self.system == "neo":
            addr_24 = address & self.addr_mask

            # 1. Load into 512 KB Flash ($200000 - $27FFFF)
            if FLASH_BASE <= addr_24 < (FLASH_BASE + FLASH_SIZE):
                flash_off = addr_24 - FLASH_BASE
                end_idx = min(flash_off + len(data), FLASH_SIZE)
                actual_len = end_idx - flash_off
                if actual_len > 0:
                    self.flash[flash_off:end_idx] = data[:actual_len]

            # 2. Direct load into 2 MB SRAM ($000000 - $1FFFFF)
            elif addr_24 < SRAM_SIZE:
                end_idx = min(addr_24 + len(data), SRAM_SIZE)
                actual_len = end_idx - addr_24
                if actual_len > 0:
                    self.ram[addr_24:end_idx] = data[:end_idx - addr_24]
        else:
            addr_16 = address & 0xFFFF
            is_rom_region = (0x6000 <= addr_16 < 0x8000) or (addr_16 >= 0xB000)
            end_idx = min(addr_16 + len(data), 0x10000)
            actual_len = end_idx - addr_16
            if actual_len > 0:
                if is_rom_region:
                    self.flash[addr_16:end_idx] = data[:actual_len]
                else:
                    self.ram[addr_16:end_idx] = data[:actual_len]

    def register_device(self, device: HALDevice) -> None:
        s = device.base & self.addr_mask
        e = (device.base + device.size - 1) & self.addr_mask
        self.devices.append((s, e, device))

    def _find_device(self, addr: int) -> Optional[HALDevice]:
        # Direct 24-bit match only (no cross-bank $xxA000 mirroring on NEO)
        for start, end, dev in self.devices:
            if start <= addr <= end:
                return dev
        return None

    def read(self, addr: int) -> int:
        addr &= self.addr_mask

        # 1. Hardware peripherals (registered in Bank $00: $00A000-$00AFFF)
        dev = self._find_device(addr)
        if dev:
            val = dev.read(addr)
            return 0xFF if val is None else (val & 0xFF)

        if self.system == "neo":
            # A. Bank 0 Monitor Boot Overlay ($00E000 - $00FFFF)
            if 0x00E000 <= addr <= 0x00FFFF:
                if not self.cpld.ram_en_e000:
                    # Read from Flash Bank $20 ($20E000-$20FFFF -> flash offset $00E000-$00FFFF)
                    return self.flash[addr]
                return self.ram[addr]

            # B. 2 MB Linear SRAM ($000000 - $1FFFFF, full 64 KB banks $01-$1F)
            if addr < SRAM_SIZE:
                return self.ram[addr]

            # C. 512 KB Flash ($200000 - $27FFFF)
            if FLASH_BASE <= addr < (FLASH_BASE + FLASH_SIZE):
                return self.flash_chip.read_byte(self.flash, addr - FLASH_BASE)

            return 0xFF

        else:
            # Classic AIM-65 (64 KB)
            if (0x6000 <= addr < 0x8000) or (addr >= 0xB000):
                return self.flash[addr]
            return self.ram[addr]

    def write(self, addr: int, value: int) -> None:
        if value is None:
            value = 0
        addr &= self.addr_mask
        value &= 0xFF

        # 1. Hardware peripherals
        dev = self._find_device(addr)
        if dev:
            dev.write(addr, value)
            return

        if self.system == "neo":
            # A. Bank 0 CPLD Softswitch write ($00A000 - $00A07F only)
            if 0x00A000 <= addr <= 0x00A07F:
                self.cpld.write_config(addr, value)
                return

            # B. Bank 0 Monitor Window ($00E000 - $00FFFF):
            #    Write-through allowed during boot overlay (ram_en_e000=0) or when unlocked (mon_wp=0).
            #    Blocked when mon_wp=1.
            if 0x00E000 <= addr <= 0x00FFFF:
                if not self.cpld.mon_wp:
                    self.ram[addr] = value
                return

            # C. 2 MB Linear SRAM ($000000 - $1FFFFF, full 64 KB banks $01-$1F)
            if addr < SRAM_SIZE:
                self.ram[addr] = value
                return

            # D. 512 KB Flash ($200000 - $27FFFF): ignore writes unless flash_wr_en is active
            if FLASH_BASE <= addr < (FLASH_BASE + FLASH_SIZE):
                if self.cpld.flash_wr_en:
                    self.flash_chip.write_byte(self.flash, addr - FLASH_BASE, value)
                return

        else:
            # Classic AIM-65
            self.ram[addr] = value
