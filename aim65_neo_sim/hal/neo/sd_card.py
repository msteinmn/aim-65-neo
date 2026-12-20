"""
AIM-65 NEO SD Card SPI Controller & Host File-Backed Virtual SD Card
Memory-mapped at $A0E0-$A0E3 via CPLD logic.
"""
from __future__ import annotations
import os
import sys
from collections import deque
from typing import Optional
from ..base import HALDevice

REG_SD_DATA       = 0x00  # $A0E0
REG_SD_STATUS_CTL = 0x01  # $A0E1
REG_SD_CLK_DIV    = 0x02  # $A0E2
REG_SD_FIFO_COUNT = 0x03  # $A0E3
REG_SD_STREAM     = 0x04  # $A0E4 (R: pop RX & auto-push $FF; W: push TX)
REG_SD_STREAM_HI  = 0x05  # $A0E5 (16-bit LDA/STA $A0E4 high-byte alias)

FIFO_DEPTH = 2  # Phase 2: 2-byte double buffer in CPLD


class VirtualSDCard:
    """
    Simulates a raw SDSC / SDHC Card in SPI Mode backed by a real host file.
    All block writes are committed directly to the host disk file with flush/fsync.
    """

    def __init__(self, image_path: Optional[str] = "sdcard.img", default_size_mb: int = 32) -> None:
        if not image_path:
            image_path = "sdcard.img"
        self.image_path = image_path
        self.image_file = None
        self.block_len = 512
        self.app_cmd = False
        self.in_idle = True

        # Buffers for command processing
        self.cmd_buffer = bytearray()
        self.resp_queue = deque()

        # Multi-byte transfer state
        # 0 = idle/command mode
        # 1 = waiting for 0xFE start token
        # 2 = receiving 512 data bytes + 2 CRC bytes
        self.write_state = 0
        self.write_sector_num = 0
        self.write_buffer = bytearray()

        if self.image_path:
            # If the file does not exist yet, create a blank image
            if not os.path.exists(self.image_path):
                print(f"[SD] Creating new {default_size_mb}MB disk image at {self.image_path}...", file=sys.stderr)
                with open(self.image_path, "wb") as f:
                    f.seek((default_size_mb * 1024 * 1024) - 1)
                    f.write(b"\0")

            # Open existing / newly created image in read/write binary mode
            self.image_file = open(self.image_path, "r+b")
            print(f"[SD] Mounted host image '{self.image_path}' ({os.path.getsize(self.image_path)} bytes)", file=sys.stderr)

    def close(self) -> None:
        if self.image_file:
            self.image_file.flush()
            os.fsync(self.image_file.fileno())
            self.image_file.close()
            self.image_file = None

    def reset(self) -> None:
        self.app_cmd = False
        self.in_idle = True
        self.cmd_buffer.clear()
        self.resp_queue.clear()
        self.write_state = 0
        self.write_buffer.clear()

    def exchange_byte(self, val: int) -> int:
        """Process 1 byte sent over MOSI, return 1 byte received over MISO."""
        # 1. Drain pending response bytes from previous commands
        if self.resp_queue:
            return self.resp_queue.popleft()

        # 2. Block Write handling (CMD24)
        if self.write_state == 1:
            # Waiting for Start Block Token ($FE)
            if val == 0xFE:
                self.write_state = 2
                self.write_buffer.clear()
            return 0xFF

        elif self.write_state == 2:
            self.write_buffer.append(val)
            if len(self.write_buffer) == self.block_len + 2:
                # 512 bytes data + 2 CRC bytes received
                if self.image_file:
                    seek_pos = self.write_sector_num * self.block_len
                    self.image_file.seek(seek_pos)
                    self.image_file.write(self.write_buffer[:self.block_len])
                    self.image_file.flush()
                    os.fsync(self.image_file.fileno())

                self.write_state = 0
                # Queue standard data response: Token 0x05, then busy 0x00, then 0xFF
                self.resp_queue.extend([0x05, 0x00, 0xFF])
                return 0xFF
            return 0xFF

        # 3. Command Frame Parsing (6-byte packets: [01xx_xxxx] [4-byte arg] [crc])
        # A valid SD SPI command MUST begin with bit 7=0 and bit 6=1 (0x40..0x7F)
        if not self.cmd_buffer:
            if (val & 0xC0) == 0x40:
                self.cmd_buffer.append(val)
            return 0xFF
        else:
            self.cmd_buffer.append(val)
            if len(self.cmd_buffer) == 6:
                self._process_command()
                self.cmd_buffer.clear()
                # Return the first response byte if ready, else 0xFF
                if self.resp_queue:
                    return self.resp_queue.popleft()
            return 0xFF

    def _process_command(self) -> None:
        cmd = self.cmd_buffer[0] & 0x3F
        # print(f"[SD DEBUG] CMD{cmd}: {[f'{b:02X}' for b in self.cmd_buffer]}")
        arg = (self.cmd_buffer[1] << 24) | (self.cmd_buffer[2] << 16) | \
              (self.cmd_buffer[3] << 8) | self.cmd_buffer[4]

        # 1 byte of $FF during 6th command byte + 1 byte NCR delay
        self.resp_queue.extend([0xFF, 0xFF])

        if self.app_cmd:
            self.app_cmd = False
            if cmd == 41:  # ACMD41: Initialize card
                self.in_idle = False
                self.resp_queue.append(0x00)  # Ready (R1 = 0)
                return
            else:
                self.resp_queue.append(0x04)  # Illegal command
                return

        if cmd == 0:  # CMD0: Reset / Go Idle
            self.in_idle = True
            self.resp_queue.append(0x01)  # R1: Idle

        elif cmd == 8:  # CMD8: Check voltage / pattern
            if self.in_idle:
                self.resp_queue.extend([0x01, 0x00, 0x00, 0x01, 0xAA])
            else:
                self.resp_queue.append(0x05)

        elif cmd == 9:  # CMD9: Send CSD (16-byte Card Specific Data, CSD v2.0)
            if self.in_idle:
                self.resp_queue.append(0x05)
            else:
                total_bytes = 32 * 1024 * 1024
                if self.image_file:
                    cur = self.image_file.tell()
                    self.image_file.seek(0, 2)
                    sz = self.image_file.tell()
                    self.image_file.seek(cur)
                    if sz > 0:
                        total_bytes = sz
                # CSD v2.0: capacity = (C_SIZE + 1) * 512 KiB
                c_size = max(0, (total_bytes // (512 * 1024)) - 1)
                csd = bytearray(16)
                csd[0] = 0x40  # CSD_STRUCTURE = 1 (CSD Version 2.0)
                csd[5] = 0x09  # READ_BL_LEN = 9 (512 bytes)
                csd[7] = (c_size >> 16) & 0x3F
                csd[8] = (c_size >> 8) & 0xFF
                csd[9] = c_size & 0xFF
                self.resp_queue.append(0x00)  # R1 Success
                self.resp_queue.append(0xFE)  # Start Data Token
                self.resp_queue.extend(csd)
                self.resp_queue.extend([0xFF, 0xFF])  # 2 CRC bytes

        elif cmd == 16:  # CMD16: Set Block Length (defaults to 512)
            self.block_len = arg if arg > 0 else 512
            self.resp_queue.append(0x00 if not self.in_idle else 0x01)

        elif cmd == 17:  # CMD17: Read Single Block
            self.resp_queue.append(0x00)  # R1 Success
            self.resp_queue.append(0xFE)  # Start Data Token
            block_data = bytearray(self.block_len)

            # SDHC/SDXC (CCS=1 in CMD58 OCR) uses direct 512-byte LBA block addressing
            sector_num = arg

            if self.image_file:
                self.image_file.seek(sector_num * self.block_len)
                raw = self.image_file.read(self.block_len)
                block_data[:len(raw)] = raw

            self.resp_queue.extend(block_data)
            self.resp_queue.extend([0xFF, 0xFF])  # 2 CRC bytes

        elif cmd == 24:  # CMD24: Write Single Block
            self.resp_queue.append(0x00)  # R1 Success
            # SDHC/SDXC (CCS=1 in CMD58 OCR) uses direct 512-byte LBA block addressing
            self.write_sector_num = arg
            self.write_state = 1  # Arm receiver for 0xFE token

        elif cmd == 55:  # CMD55: Next is ACMD
            self.app_cmd = True
            self.resp_queue.append(0x01 if self.in_idle else 0x00)

        elif cmd == 58:  # CMD58: Read OCR
            r1 = 0x01 if self.in_idle else 0x00
            self.resp_queue.extend([r1, 0xC0, 0xFF, 0x80, 0x00])

        else:
            self.resp_queue.append(0x04)  # Unknown


class SDControllerCPLD(HALDevice):
    def __init__(self, base: int = 0xA0E0, image_path: Optional[str] = None, name: str = "SD_CARD") -> None:
        super().__init__(base=base, size=8, name=name)
        self.tx_fifo: deque[int] = deque()
        self.rx_fifo: deque[int] = deque()
        self.enable_reg: bool = False
        self.cs_reg: bool = False
        self.sd_error: bool = False
        self.clk_div_reg: int = 9
        self.card = VirtualSDCard(image_path=image_path)
        self.tx_log: list[dict] = []
        self.injected_rx: deque[int] = deque()
        self.rx_empty_polls_remaining: int = 0
        self.tx_full_polls_remaining: int = 0
        self.busy_polls_remaining: int = 0

    def close(self) -> None:
        self.card.close()

    def reset(self) -> None:
        self.tx_fifo.clear()
        self.rx_fifo.clear()
        self.enable_reg = False
        self.cs_reg = False
        self.sd_error = False
        self.clk_div_reg = 9
        self.card.reset()
        self.tx_log.clear()
        self.injected_rx.clear()
        self.rx_empty_polls_remaining = 0
        self.tx_full_polls_remaining = 0
        self.busy_polls_remaining = 0

    def _step_spi_engine(self) -> None:
        # Run SPI clock whenever engine is enabled
        if not self.enable_reg:
            return

        while self.tx_fifo:
            tx_byte = self.tx_fifo.popleft()
            # If CS is asserted, card exchanges bytes; if CS is high, card ignores MOSI and returns 0xFF
            if self.cs_reg:
                rx_byte = self.card.exchange_byte(tx_byte)
            else:
                rx_byte = 0xFF

            if len(self.rx_fifo) < FIFO_DEPTH:
                self.rx_fifo.append(rx_byte)
            else:
                self.sd_error = True

    def read(self, addr: int) -> int:
        reg = addr - self.base
        if reg == REG_SD_DATA:
            if self.injected_rx:
                return self.injected_rx.popleft() & 0xFF
            if self.rx_fifo:
                return self.rx_fifo.popleft()
            return 0xFF

        elif reg in (REG_SD_STREAM, REG_SD_STREAM_HI):
            had_data = False
            if self.injected_rx:
                val = self.injected_rx.popleft() & 0xFF
                had_data = True
            elif self.rx_fifo:
                val = self.rx_fifo.popleft()
                had_data = True
            else:
                val = 0xFF

            if had_data and len(self.tx_fifo) < FIFO_DEPTH:
                self.tx_log.append({
                    "tx": 0xFF,
                    "cs": self.cs_reg,
                    "en": self.enable_reg,
                    "clk_div": self.clk_div_reg,
                })
                self.tx_fifo.append(0xFF)
                self._step_spi_engine()
            return val

        elif reg == REG_SD_STATUS_CTL:
            tx_empty = (len(self.tx_fifo) == 0)
            tx_full  = (len(self.tx_fifo) >= FIFO_DEPTH)
            rx_empty = (len(self.rx_fifo) == 0) and (not self.injected_rx)

            forced_busy = False
            if self.busy_polls_remaining > 0:
                self.busy_polls_remaining -= 1
                forced_busy = True

            if self.tx_full_polls_remaining > 0:
                self.tx_full_polls_remaining -= 1
                tx_full = True
                tx_empty = False

            if self.rx_empty_polls_remaining > 0:
                self.rx_empty_polls_remaining -= 1
                rx_empty = True

            irq_flag = (not rx_empty) or self.sd_error

            status = 0
            if irq_flag:        status |= (1 << 7)
            if tx_full:         status |= (1 << 6)
            if rx_empty:        status |= (1 << 5)
            if self.sd_error:   status |= (1 << 3)
            if forced_busy:     status |= (1 << 4)  # ST_BUSY = 0x10
            if self.cs_reg:     status |= (1 << 2)
            if self.enable_reg: status |= (1 << 1)
            if tx_empty:        status |= (1 << 0)
            return status

        elif reg == REG_SD_CLK_DIV:
            return self.clk_div_reg

        elif reg == REG_SD_FIFO_COUNT:
            rx_cnt = len(self.rx_fifo) & 0x0F
            tx_cnt = len(self.tx_fifo) & 0x0F
            return (rx_cnt << 4) | tx_cnt

        return 0xFF

    def write(self, addr: int, value: int) -> None:
        reg = addr - self.base
        value &= 0xFF

        if reg in (REG_SD_DATA, REG_SD_STREAM, REG_SD_STREAM_HI):
            self.tx_log.append({
                "tx": value,
                "cs": self.cs_reg,
                "en": self.enable_reg,
                "clk_div": self.clk_div_reg,
            })
            if len(self.tx_fifo) < FIFO_DEPTH:
                self.tx_fifo.append(value)
                self._step_spi_engine()
            else:
                self.sd_error = True

        elif reg == REG_SD_STATUS_CTL:
            prev_cs = self.cs_reg
            self.enable_reg = bool(value & 0x01)
            self.cs_reg     = bool(value & 0x02)
            if prev_cs and not self.cs_reg:
                self.card.resp_queue.clear()
                self.card.cmd_buffer.clear()

            # Bit 2 or Bit 3 clears error flag (matches CPLD Verilog)
            if value & 0x0C:
                self.sd_error = False

            # Bit 4 flushes FIFOs
            if value & 0x10:
                self.tx_fifo.clear()
                self.rx_fifo.clear()
                self.sd_error = False

            self._step_spi_engine()

        elif reg == REG_SD_CLK_DIV:
            self.clk_div_reg = value & 0x1F

    def inject_rx(self, values) -> None:
        for v in values:
            self.injected_rx.append(int(v) & 0xFF)

    def set_error_flag(self, active: bool = True) -> None:
        self.sd_error = bool(active)

    def force_rx_empty_polls(self, count: int) -> None:
        self.rx_empty_polls_remaining = max(0, int(count))

    def force_tx_full_polls(self, count: int) -> None:
        self.tx_full_polls_remaining = max(0, int(count))

    def force_busy_polls(self, count: int) -> None:
        self.busy_polls_remaining = max(0, int(count))
