"""
Integration & HAL tests for the AIM-65 NEO Parallel RP2040 I2C-to-SPI Display.
Runs under both `pytest` and `python3 -m unittest`.
"""
from __future__ import annotations

import subprocess
import unittest
from pathlib import Path

from aim65_neo_sim.hal.neo.uart_xr68m752 import (
    MemoryConsoleAdapter,
    RP2040DisplayDevice,
    SC18IM704Bridge,
    XR68M752,
)

REPO_ROOT = Path(__file__).resolve().parents[1]

# XR68M752 register addresses ($A900 = Chan A, $A908 = Chan B)
UARTA_THR_RHR = 0xA900
UARTA_LSR     = 0xA905
UARTB_THR_RHR = 0xA908
UARTB_IER_DLM = 0xA909
UARTB_LCR     = 0xA90B
UARTB_LSR     = 0xA90D


def _tx_b(uart: XR68M752, payload: bytes | list[int]) -> None:
    for b in payload:
        assert uart.read(UARTB_LSR) & 0x20, "UART_B THRE should be ready"
        uart.write(UARTB_THR_RHR, b)


def _rx_b(uart: XR68M752) -> int:
    assert uart.read(UARTB_LSR) & 0x01, "Expected byte in UART_B RHR"
    return uart.read(UARTB_THR_RHR)


def _flush_b(uart: XR68M752) -> int:
    """Replicates fixed FLUSH_B_FAR (re-reading LSR on every iteration)."""
    flushed = 0
    while uart.read(UARTB_LSR) & 0x01:
        _ = uart.read(UARTB_THR_RHR)
        flushed += 1
    return flushed


class TestRP2040DisplayIntegration(unittest.TestCase):
    def setUp(self) -> None:
        self.console = MemoryConsoleAdapter()
        self.uart = XR68M752(console=self.console, host_terminal=False)

    def test_startup_ok_flush_and_115200_388khz_upgrade(self) -> None:
        # Simulate SC18IM704 hardware power-on "OK" (0x4F, 0x4B -> both odd bit 0 = 1)
        self.uart.chan_b.rx_fifo.extend([0x4F, 0x4B])
        self.assertEqual(_flush_b(self.uart), 2)
        self.assertEqual(self.uart.read(UARTB_LSR) & 0x01, 0)

        # Send INIT_UART_FAR Step 3 upgrade: I2CCLKL=$0A, I2CCLKH=$09, BRG0=$30, BRG1=$00
        _tx_b(
            self.uart,
            [ord("W"), 0x07, 0x0A, 0x08, 0x09, 0x00, 0x30, 0x01, 0x00, ord("P")],
        )
        self.assertEqual(self.uart.i2c_bridge.internal_regs[0x07], 0x0A)
        self.assertEqual(self.uart.i2c_bridge.internal_regs[0x08], 0x09)
        self.assertEqual(self.uart.i2c_bridge.internal_regs[0x00], 0x30)
        self.assertEqual(self.uart.i2c_bridge.internal_regs[0x01], 0x00)

        # Switch XR68M752 Channel B divisor to 115,200 bps (DLL=4, DLM=0)
        self.uart.write(UARTB_LCR, 0x83)
        self.uart.write(UARTB_THR_RHR, 0x04)
        self.uart.write(UARTB_IER_DLM, 0x00)
        self.uart.write(UARTB_LCR, 0x03)
        self.assertEqual(self.uart.chan_b.dll, 0x04)
        self.assertEqual(self.uart.chan_b.dlm, 0x00)

    def test_boot_probe_nack_when_display_absent(self) -> None:
        # Default XR68M752 has no 0x42 slave attached -> I2CSTAT must report NACK (0xF1)
        _tx_b(self.uart, [ord("S"), 0x84, 0x01, 0x0C, ord("P")])
        _tx_b(self.uart, [ord("R"), 0x0A, ord("P")])
        stat = _rx_b(self.uart)
        self.assertEqual(stat, SC18IM704Bridge.I2C_STAT_NACK_ADDR)

    def test_boot_probe_ack_parallel_mirror_and_status_read(self) -> None:
        disp = self.uart.attach_rp2040_display()

        # 1. Boot probe sends Form Feed (0x0C) to 0x42 ($84) and checks I2CSTAT == 0xF0
        _tx_b(self.uart, [ord("S"), 0x84, 0x01, 0x0C, ord("P")])
        _tx_b(self.uart, [ord("R"), 0x0A, ord("P")])
        self.assertEqual(_rx_b(self.uart), SC18IM704Bridge.I2C_STAT_OK)
        self.assertEqual(disp.clear_count, 1)

        # 2. Simulate Monitor OUTTTY writing banner + prompt in parallel to Chan A and 0x42
        banner = "  ROCKWELL AIM 65\r\n<"
        for ch in banner.encode("ascii"):
            self.uart.write(UARTA_THR_RHR, ch)
            _tx_b(self.uart, [ord("S"), 0x84, 0x01, ch, ord("P")])

        self.assertEqual(self.console.full_text(), banner)
        self.assertEqual(disp.text(strip_ff=True), banner)

        # 3. Optional status read at 0x85 returns free space in 16-byte units
        _tx_b(self.uart, [ord("S"), 0x85, 0x01, ord("P")])
        free_units = _rx_b(self.uart)
        self.assertGreater(free_units, 200)

    def test_rtc_coexistence_with_display_stream(self) -> None:
        disp = self.uart.attach_rp2040_display()

        # Write "TIME: " to RP2040 display (0x42)
        for ch in b"TIME: ":
            _tx_b(self.uart, [ord("S"), 0x84, 0x01, ch, ord("P")])

        # Set DS3231M Hours register ($02) = $19 BCD via 0x68 ($D0/$D1), then read it back
        _tx_b(self.uart, [ord("S"), 0xD0, 0x02, 0x02, 0x19, ord("P")])
        _tx_b(self.uart, [ord("S"), 0xD0, 0x01, 0x02, ord("P")])
        _tx_b(self.uart, [ord("S"), 0xD1, 0x01, ord("P")])
        bcd_hour = _rx_b(self.uart)
        self.assertEqual(bcd_hour, 0x19)

        # Continue writing "19:00\r\n" to RP2040 display (0x42)
        for ch in b"19:00\r\n":
            _tx_b(self.uart, [ord("S"), 0x84, 0x01, ch, ord("P")])

        self.assertEqual(disp.text(), "TIME: 19:00\r\n")

    def test_assembled_monitor_and_uart_listings(self) -> None:
        uart_lst = REPO_ROOT / "build/obj/AIM-65-UART.lst"
        mon_lst = REPO_ROOT / "build/obj/AIM-65-Monitor-RevB.lst"
        if not (uart_lst.exists() and mon_lst.exists()):
            self.skipTest("Monitor object listings not built yet")

        u_txt = uart_lst.read_text(encoding="utf-8", errors="replace")
        m_txt = mon_lst.read_text(encoding="utf-8", errors="replace")

        self.assertIn("INIT_UART_FAR", u_txt)
        self.assertIn("FBF_LOOP$", u_txt)
        self.assertIn("RP2040_ADDR_W", u_txt)
        self.assertIn("DISP_EN", m_txt)
        self.assertIn("I2C_WRITE_BYTE", m_txt)

    def test_rp2040_cpp_host_simulation_binary(self) -> None:
        sim_bin = REPO_ROOT / "build/rp2040_jtag/test_djtag_sim"
        if not sim_bin.exists():
            subprocess.run(
                ["make", "rp2040-jtag-host"],
                cwd=REPO_ROOT,
                check=True,
                capture_output=True,
                text=True,
            )
        res = subprocess.run(
            [str(sim_bin)],
            cwd=REPO_ROOT,
            check=True,
            capture_output=True,
            text=True,
        )
        self.assertIn("[PASS]", res.stdout)
        self.assertIn("VT100 grid verified", res.stdout)


if __name__ == "__main__":
    unittest.main()
