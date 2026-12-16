"""
XR68M752 Dual UART (68 Mode / Motorola Bus Interface)
HAL Device mapped at $A900-$A9FF.

Hardware Mapping (AIM-65 NEO / CPLD Decoded):
  - Base Address: $A900, Size: 256 bytes (mirrored every 16 bytes).
  - A3 = 0 ($A900-$A907): Channel A (Host Terminal / Test Console Adapter)
  - A3 = 1 ($A908-$A90F): Channel B (Auxiliary Serial -> SC18IM704 I2C Bridge + DS3231M RTC)
  - A2:A0: Register select within the channel.

Implements:
  - Full 16C550 register compatibility with 64-byte TX/RX FIFOs.
  - Divisor latches (DLL, DLM, DLD) when LCR[7] = 1.
  - Enhanced feature mode (EFR, XON/XOFF) when LCR = 0xBF.
  - Pluggable ConsoleAdapter on Channel A (StdioConsoleAdapter or MemoryConsoleAdapter).
  - Generic serial peripheral sink on Channel B (default: SC18IM704 + DS3231M RTC).
"""
from __future__ import annotations
import os
import sys
import select
from collections import deque
from datetime import datetime, timedelta
from typing import Callable, Union
from ..base import HALDevice


class ConsoleAdapter:
    """Base interface for attaching a terminal or test harness to a UART channel."""

    def poll_rx(self, rx_fifo: deque) -> None:
        """Feed available input bytes into rx_fifo (up to its maxlen)."""
        raise NotImplementedError

    def on_tx(self, value: int) -> None:
        """Handle a byte transmitted by the CPU via THR."""
        raise NotImplementedError

    def reset(self) -> None:
        """Reset adapter buffers/state on UART reset."""
        pass


class StdioConsoleAdapter(ConsoleAdapter):
    """Non-blocking OS stdin/stdout terminal interface for interactive CLI sessions."""

    def poll_rx(self, rx_fifo: deque) -> None:
        maxlen = rx_fifo.maxlen or 64
        fd = sys.stdin.fileno()
        while len(rx_fifo) < maxlen:
            try:
                rlist, _, _ = select.select([fd], [], [], 0)
                if not rlist:
                    break
                data = os.read(fd, 1)
                if not data:
                    break

                b = data[0]
                # Map Enter (\n or \r) strictly to CR ($0D)
                if b in (0x0A, 0x0D):
                    byte_val = 0x0D
                else:
                    byte_val = b & 0x7F  # Strip high bit for 7-bit clean ASCII

                rx_fifo.append(byte_val)
            except Exception:
                break

    def on_tx(self, value: int) -> None:
        sys.stdout.write(chr(value & 0xFF))
        sys.stdout.flush()


class MemoryConsoleAdapter(ConsoleAdapter):
    """
    In-memory console stream adapter for automated headless functional tests.
    Stages input keystrokes and paces delivery into the 64-byte hardware RX FIFO
    while capturing all transmitted bytes for pattern matching.
    """

    def __init__(self, fifo_high_water: int = 16) -> None:
        self.fifo_high_water = fifo_high_water
        self.staged_rx: deque = deque()
        self.tx_buffer: bytearray = bytearray()
        self.match_offset: int = 0

    def send_keys(self, keys: Union[str, bytes]) -> None:
        """Queue keystrokes for delivery to the UART RX FIFO ('\\n' normalized to '\\r')."""
        if isinstance(keys, str):
            raw = keys.encode("ascii", errors="replace")
        else:
            raw = bytes(keys)

        for b in raw:
            if b == 0x0A:
                self.staged_rx.append(0x0D)
            else:
                self.staged_rx.append(b & 0x7F)

    def poll_rx(self, rx_fifo: deque) -> None:
        maxlen = rx_fifo.maxlen or 64
        limit = min(maxlen, self.fifo_high_water)
        while self.staged_rx and len(rx_fifo) < limit:
            rx_fifo.append(self.staged_rx.popleft())

    def on_tx(self, value: int) -> None:
        self.tx_buffer.append(value & 0xFF)

    def unconsumed_text(self) -> str:
        """Return captured output since match_offset decoded as clean 7-bit ASCII."""
        chunk = bytes(b & 0x7F for b in self.tx_buffer[self.match_offset:])
        return chunk.decode("ascii", errors="replace")

    def full_text(self) -> str:
        """Return entire captured console output decoded as clean 7-bit ASCII."""
        chunk = bytes(b & 0x7F for b in self.tx_buffer)
        return chunk.decode("ascii", errors="replace")

    def consume_chars(self, char_count: int) -> None:
        """Advance match_offset by char_count characters."""
        self.match_offset = min(len(self.tx_buffer), self.match_offset + char_count)

    def clear_output(self) -> None:
        """Clear captured output buffer and reset match cursor."""
        self.tx_buffer.clear()
        self.match_offset = 0

    def reset(self) -> None:
        self.staged_rx.clear()
        self.tx_buffer.clear()
        self.match_offset = 0


class I2CSlaveDevice:
    """Generic I2C target device attachable to SC18IM704Bridge."""

    def i2c_write(self, data: list[int]) -> None:
        raise NotImplementedError

    def i2c_read(self, count: int) -> list[int]:
        raise NotImplementedError


class DS3231MDevice(I2CSlaveDevice):
    """
    Simulates a Maxim/ADI DS3231M I2C Real-Time Clock (7-bit address 0x68 -> $D0/$D1).
    Tracks live host wall-clock time plus any offset programmed via I2C register writes.
    """

    def __init__(self) -> None:
        self.reg_ptr: int = 0x00
        self.regs: bytearray = bytearray(0x13)  # Registers $00..$12
        self.time_offset: timedelta = timedelta(0)
        self._sync_from_clock()

    @staticmethod
    def _to_bcd(val: int) -> int:
        return ((val // 10) << 4) | (val % 10)

    @staticmethod
    def _from_bcd(bcd: int) -> int:
        return ((bcd >> 4) & 0x0F) * 10 + (bcd & 0x0F)

    def _sync_from_clock(self) -> None:
        now = datetime.now() + self.time_offset
        self.regs[0x00] = self._to_bcd(now.second)
        self.regs[0x01] = self._to_bcd(now.minute)
        self.regs[0x02] = self._to_bcd(now.hour)
        self.regs[0x03] = now.isoweekday()  # 1..7
        self.regs[0x04] = self._to_bcd(now.day)
        self.regs[0x05] = self._to_bcd(now.month)
        self.regs[0x06] = self._to_bcd(now.year % 100)

    def _apply_regs_to_offset(self) -> None:
        try:
            sec = min(59, self._from_bcd(self.regs[0x00] & 0x7F))
            minute = min(59, self._from_bcd(self.regs[0x01] & 0x7F))
            hour = min(23, self._from_bcd(self.regs[0x02] & 0x3F))
            day = max(1, min(31, self._from_bcd(self.regs[0x04] & 0x3F)))
            month = max(1, min(12, self._from_bcd(self.regs[0x05] & 0x1F)))
            year = 2000 + self._from_bcd(self.regs[0x06])
            target = datetime(year, month, day, hour, minute, sec)
            self.time_offset = target - datetime.now()
        except ValueError:
            pass

    def i2c_write(self, data: list[int]) -> None:
        if not data:
            return
        self.reg_ptr = data[0] & 0x1F
        if len(data) > 1:
            self._sync_from_clock()
            wrote_time = False
            for b in data[1:]:
                if self.reg_ptr < len(self.regs):
                    self.regs[self.reg_ptr] = b & 0xFF
                    if self.reg_ptr <= 0x06:
                        wrote_time = True
                self.reg_ptr = (self.reg_ptr + 1) & 0x1F
            if wrote_time:
                self._apply_regs_to_offset()

    def i2c_read(self, count: int) -> list[int]:
        self._sync_from_clock()
        out: list[int] = []
        for _ in range(count):
            if self.reg_ptr < len(self.regs):
                out.append(self.regs[self.reg_ptr])
            else:
                out.append(0x00)
            self.reg_ptr = (self.reg_ptr + 1) & 0x1F
        return out


class RP2040DisplayDevice(I2CSlaveDevice):
    """
    Simulates the Feather RP2040 I2C-to-SPI Terminal Controller at 7-bit address 0x42.
    Captures raw ASCII/VT100 bytes written to 0x42 ($84) and returns 16-byte free
    ring-buffer units on status reads from 0x42 ($85).
    """

    I2C_ADDR = 0x42

    def __init__(self, ring_capacity: int = 4096) -> None:
        self.ring_capacity = ring_capacity
        self.rx_bytes: bytearray = bytearray()
        self.transactions: list[bytes] = []
        self.clear_count: int = 0

    def i2c_write(self, data: list[int]) -> None:
        if not data:
            return
        chunk = bytes(b & 0xFF for b in data)
        self.transactions.append(chunk)
        for b in chunk:
            if b == 0x0C:
                self.clear_count += 1
            self.rx_bytes.append(b)

    def i2c_read(self, count: int) -> list[int]:
        used = min(self.ring_capacity, len(self.rx_bytes))
        free_units = min(0xFF, (self.ring_capacity - used) >> 4)
        return [free_units] * count

    def text(self, strip_ff: bool = True) -> str:
        raw = bytes(b for b in self.rx_bytes if not (strip_ff and b == 0x0C))
        return raw.decode("ascii", errors="replace")

    def reset(self) -> None:
        self.rx_bytes.clear()
        self.transactions.clear()
        self.clear_count = 0


class SC18IM704Bridge:
    """
    Simulates an NXP SC18IM704 UART-to-I2C Master Bridge behind UART Channel B.
    Supports 'S' (Start/Repeated Start), 'P' (Stop), 'R' (Read reg), 'W' (Write reg).
    """

    I2C_STAT_OK = 0xF0
    I2C_STAT_NACK_ADDR = 0xF1

    def __init__(self) -> None:
        self.slaves: dict[int, I2CSlaveDevice] = {}
        self.internal_regs: bytearray = bytearray(0x0B)
        self.internal_regs[0x0A] = self.I2C_STAT_OK
        self._state: str = "IDLE"
        self._addr: int = 0
        self._count: int = 0
        self._payload: list[int] = []
        self._queued_ops: list[tuple[int, int, list[int]]] = []
        self._reg_reads: list[int] = []

    def attach_i2c_device(self, addr_7bit: int, device: I2CSlaveDevice) -> None:
        self.slaves[addr_7bit & 0x7F] = device

    def detach_i2c_device(self, addr_7bit: int) -> None:
        self.slaves.pop(addr_7bit & 0x7F, None)

    def reset(self) -> None:
        self._state = "IDLE"
        self._queued_ops.clear()
        self._payload.clear()
        self._reg_reads.clear()
        self.internal_regs[0x0A] = self.I2C_STAT_OK

    def on_tx_byte(self, byte: int) -> list[int]:
        b = byte & 0xFF

        if self._state == "IDLE":
            if b == ord("S"):
                self._queued_ops.clear()
                self._state = "ADDR"
            elif b == ord("R"):
                self._reg_reads.clear()
                self._state = "REG_R"
            elif b == ord("W"):
                self._state = "REG_W_ADDR"
            return []

        if self._state == "ADDR":
            self._addr = b
            self._state = "COUNT"
            return []

        if self._state == "COUNT":
            self._count = b
            self._payload = []
            if (self._addr & 0x01) == 0 and self._count > 0:
                self._state = "DATA"
            else:
                self._queued_ops.append((self._addr, self._count, []))
                self._state = "AFTER_OP"
            return []

        if self._state == "DATA":
            self._payload.append(b)
            if len(self._payload) >= self._count:
                self._queued_ops.append((self._addr, self._count, list(self._payload)))
                self._state = "AFTER_OP"
            return []

        if self._state == "AFTER_OP":
            if b == ord("S"):
                # Repeated Start
                self._state = "ADDR"
                return []
            if b == ord("P"):
                rx_bytes: list[int] = []
                status = self.I2C_STAT_OK
                for addr, count, data in self._queued_ops:
                    dev = self.slaves.get((addr >> 1) & 0x7F)
                    if dev is None:
                        status = self.I2C_STAT_NACK_ADDR
                        if addr & 0x01:
                            rx_bytes.extend([0xFF] * count)
                    elif addr & 0x01:
                        rx_bytes.extend(dev.i2c_read(count))
                    else:
                        dev.i2c_write(data)
                self.internal_regs[0x0A] = status
                self._queued_ops.clear()
                self._state = "IDLE"
                return rx_bytes
            # Unexpected framing byte -> resync to IDLE
            self._queued_ops.clear()
            self._state = "IDLE"
            return []

        if self._state == "REG_R":
            if b == ord("P"):
                out = list(self._reg_reads)
                self._reg_reads.clear()
                self._state = "IDLE"
                return out
            val = self.internal_regs[b] if b < len(self.internal_regs) else 0x00
            self._reg_reads.append(val)
            return []

        if self._state == "REG_W_ADDR":
            if b == ord("P"):
                self._state = "IDLE"
                return []
            self._addr = b
            self._state = "REG_W_VAL"
            return []

        if self._state == "REG_W_VAL":
            if self._addr < len(self.internal_regs):
                self.internal_regs[self._addr] = b
            self._state = "REG_W_ADDR"
            return []

        self._state = "IDLE"
        return []


class _UARTChannel:
    """Simulates a single XR68M752 UART channel with 64-byte FIFOs."""

    def __init__(self, name: str, console: ConsoleAdapter | None = None) -> None:
        self.name = name
        self.console: ConsoleAdapter | None = console
        self.tx_sink: Callable[[int], list[int]] | None = None

        self.rx_fifo: deque[int] = deque(maxlen=64)
        self.tx_fifo: deque[int] = deque(maxlen=64)

        # Standard 16550 Registers
        self.ier: int = 0x00
        self.lcr: int = 0x1D  # Reset default: 8 data bits, 1 stop bit, no parity
        self.mcr: int = 0x00
        self.spr: int = 0xFF

        # Baud Rate Divisors
        self.dll: int = 0x01
        self.dlm: int = 0x00
        self.dld: int = 0x00

        # Enhanced Registers
        self.efr: int = 0x00
        self.xon1: int = 0x00
        self.xon2: int = 0x00
        self.xoff1: int = 0x00
        self.xoff2: int = 0x00
        self.tcr: int = 0x0F
        self.tlr: int = 0x00

        # FIFO Control
        self.fifo_enabled: bool = False
        self.rx_trigger_level: int = 8
        self.tx_trigger_level: int = 8

    def reset(self) -> None:
        self.rx_fifo.clear()
        self.tx_fifo.clear()
        self.ier = 0x00
        self.lcr = 0x1D
        self.mcr = 0x00
        self.spr = 0xFF
        self.dll = 0x01
        self.dlm = 0x00
        self.dld = 0x00
        self.efr = 0x00
        self.tcr = 0x0F
        self.tlr = 0x00
        self.fifo_enabled = False
        if self.console is not None:
            self.console.reset()

    def _rts_asserted(self) -> bool:
        if (self.efr & 0x40) == 0:
            return True
        if (self.mcr & 0x02) == 0:
            return False
        halt_level = ((self.tcr >> 4) & 0x0F) * 4
        if halt_level > 0 and len(self.rx_fifo) >= halt_level:
            return False
        return True

    def poll_host_input(self) -> None:
        if self.console is not None and self._rts_asserted():
            self.console.poll_rx(self.rx_fifo)

    def read_reg(self, reg_offset: int) -> int:
        reg = reg_offset & 0x07

        # LCR is ALWAYS accessible at offset 3 in all modes
        if reg == 3:
            return self.lcr

        # 1. Enhanced Feature Register Access (LCR == 0xBF)
        if self.lcr == 0xBF:
            if reg == 2:
                return self.efr
            elif reg == 4:
                return self.xon1
            elif reg == 5:
                return self.xon2
            elif reg == 6:
                return self.xoff1
            elif reg == 7:
                return self.xoff2
            return 0x00

        # 2. Divisor Latch Access (LCR[7] == 1)
        if (self.lcr & 0x80) != 0:
            if reg == 0:
                return self.dll
            elif reg == 1:
                return self.dlm
            elif reg == 2:
                return self.dld
            # Regs 4..7 fall through to standard registers below

        # 3. Standard Operational Registers (LCR[7] == 0)
        if reg == 0:
            # RHR: Receive Holding Register
            self.poll_host_input()
            if self.rx_fifo:
                return self.rx_fifo.popleft()
            return 0xFF

        elif reg == 1:
            return self.ier

        elif reg == 2:
            # ISR: Interrupt Status Register
            self.poll_host_input()
            isr = 0x01
            if self.fifo_enabled:
                isr |= 0xC0
            if self.rx_fifo and (self.ier & 0x01):
                isr = (isr & ~0x0F) | 0x04
            elif (self.ier & 0x02):
                isr = (isr & ~0x0F) | 0x02
            return isr

        elif reg == 4:
            return self.mcr

        elif reg == 5:
            # LSR: Line Status Register
            self.poll_host_input()
            lsr = 0x60  # Bits 5 and 6 set (Transmitter empty)
            if len(self.rx_fifo) > 0:
                lsr |= 0x01
            return lsr

        elif reg == 6:
            if (self.efr & 0x10) and (self.mcr & 0x40):
                return self.tcr
            return 0xB0

        elif reg == 7:
            if (self.efr & 0x10) and (self.mcr & 0x40):
                return self.tlr
            return self.spr

        return 0xFF

    def write_reg(self, reg_offset: int, value: int) -> None:
        reg = reg_offset & 0x07
        value &= 0xFF

        # LCR is ALWAYS writable at offset 3 to allow changing modes!
        if reg == 3:
            self.lcr = value
            return

        # 1. Enhanced Feature Register Access (LCR == 0xBF)
        if self.lcr == 0xBF:
            if reg == 2:
                self.efr = value
            elif reg == 4:
                self.xon1 = value
            elif reg == 5:
                self.xon2 = value
            elif reg == 6:
                self.xoff1 = value
            elif reg == 7:
                self.xoff2 = value
            return

        # 2. Divisor Latch Access (LCR[7] == 1)
        if (self.lcr & 0x80) != 0:
            if reg == 0:
                self.dll = value
                return
            elif reg == 1:
                self.dlm = value
                return
            elif reg == 2:
                self.dld = value
                return

        # 3. Standard Operational Registers
        if reg == 0:
            # THR
            if self.console is not None:
                self.console.on_tx(value)
            elif self.tx_sink is not None:
                for rx_byte in self.tx_sink(value):
                    if len(self.rx_fifo) < 64:
                        self.rx_fifo.append(rx_byte & 0xFF)
            else:
                if len(self.tx_fifo) < 64:
                    self.tx_fifo.append(value)

        elif reg == 1:
            self.ier = value

        elif reg == 2:
            # FCR
            self.fifo_enabled = bool(value & 0x01)
            if value & 0x02:
                self.rx_fifo.clear()
            if value & 0x04:
                self.tx_fifo.clear()

        elif reg == 4:
            self.mcr = value

        elif reg == 6:
            if (self.efr & 0x10) and (self.mcr & 0x40):
                self.tcr = value

        elif reg == 7:
            if (self.efr & 0x10) and (self.mcr & 0x40):
                self.tlr = value
            else:
                self.spr = value


class XR68M752(HALDevice):
    """
    Exar XR68M752 Dual UART peripheral mapped at $A900-$A9FF.
    """

    def __init__(
        self,
        base: int = 0xA900,
        name: str = "XR68M752",
        console: ConsoleAdapter | None = None,
        host_terminal: bool = True,
    ) -> None:
        super().__init__(base=base, size=256, name=name)
        if console is None and host_terminal:
            console = StdioConsoleAdapter()

        # Channel A hosts the primary console; Channel B hosts the SC18IM704 I2C bridge
        self.chan_a = _UARTChannel("UART_A", console=console)
        self.chan_b = _UARTChannel("UART_B", console=None)

        self.i2c_bridge = SC18IM704Bridge()
        self.rtc = DS3231MDevice()
        self.display: RP2040DisplayDevice | None = None
        self.i2c_bridge.attach_i2c_device(0x68, self.rtc)  # DS3231M ($D0 write / $D1 read)
        self.chan_b.tx_sink = self.i2c_bridge.on_tx_byte

    def attach_rp2040_display(
        self, device: RP2040DisplayDevice | None = None
    ) -> RP2040DisplayDevice:
        """Attach a simulated RP2040 I2C terminal slave at 0x42."""
        if device is None:
            device = RP2040DisplayDevice()
        self.display = device
        self.i2c_bridge.attach_i2c_device(RP2040DisplayDevice.I2C_ADDR, device)
        return device

    def detach_rp2040_display(self) -> None:
        """Detach the simulated RP2040 I2C terminal slave at 0x42."""
        self.display = None
        self.i2c_bridge.detach_i2c_device(RP2040DisplayDevice.I2C_ADDR)

    def read(self, addr: int) -> int:
        offset = addr - self.base
        # In 68 Mode: A3 selects Channel (0 = Channel A, 1 = Channel B)
        # A2:A0 selects register within channel
        if (offset & 0x08) == 0:
            return self.chan_a.read_reg(offset & 0x07)
        else:
            return self.chan_b.read_reg(offset & 0x07)

    def write(self, addr: int, value: int) -> None:
        offset = addr - self.base
        if (offset & 0x08) == 0:
            self.chan_a.write_reg(offset & 0x07, value)
        else:
            self.chan_b.write_reg(offset & 0x07, value)

    def reset(self) -> None:
        self.chan_a.reset()
        self.chan_b.reset()
        self.i2c_bridge.reset()
        if self.display is not None:
            self.display.reset()


# Backward-compatibility alias
UART16550 = XR68M752
