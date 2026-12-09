"""
Tests for the CH9350L USB Keyboard HAL ($00:A080) and AIM-65 NEO integration.
Covers absent CH9350/keyboard, State 0/1 heartbeats, State 2/3/4 fixed frames,
dual-source UART_A + CH9350 operation, and IRQV4_FAR interrupt chaining.
"""
from __future__ import annotations

import unittest
from pathlib import Path

from aim65_neo_sim.hal.neo import setup_neo
from aim65_neo_sim.hal.neo.ch9350_kbd import (
    CH9350KeyboardDevice,
    build_state0_heartbeat,
    build_state0_kbd_frame,
    build_state2_frame,
)
from aim65_neo_sim.memory import MemoryBus

REPO_ROOT = Path(__file__).resolve().parents[1]


class TestCH9350KeyboardHAL(unittest.TestCase):
    def setUp(self) -> None:
        self.mem = MemoryBus(system="neo")
        self.hal = setup_neo(self.mem)
        self.kbd: CH9350KeyboardDevice = self.hal["kbd"]

    def test_empty_buffer_returns_ff_and_clears_irq(self) -> None:
        self.assertFalse(self.kbd.irq_active)
        self.assertEqual(self.mem.read(0xA080), 0xFF)
        self.assertEqual(self.mem.read(0xA0BF), 0xFF)

    def test_state2_fixed_11_byte_frame_on_bus(self) -> None:
        frame = build_state2_frame(0x02, [0x04])  # Left Shift + 'a'
        self.assertEqual(len(frame), 11)
        self.kbd.inject_raw_bytes(frame)
        self.assertTrue(self.kbd.irq_active)

        out = [self.mem.read(0xA080) for _ in range(11)]
        self.assertEqual(bytes(out), frame)
        self.assertFalse(self.kbd.irq_active)
        self.assertEqual(self.mem.read(0xA080), 0xFF)

    def test_state0_heartbeat_and_keyboard_frame_on_bus(self) -> None:
        hb = build_state0_heartbeat(0xAF)
        kf = build_state0_kbd_frame(0x00, [0x28], seq=1)  # Enter
        self.kbd.inject_raw_bytes(hb + kf)

        got = [self.mem.read(0xA080) for _ in range(len(hb) + len(kf))]
        self.assertEqual(bytes(got), hb + kf)

    def test_send_text_queues_press_and_release_frames(self) -> None:
        self.kbd.send_text("R")
        bytes_read = []
        while self.kbd.irq_active:
            bytes_read.append(self.mem.read(0xA080))
        self.assertEqual(len(bytes_read), 22)

    def test_no_ch9350_or_keyboard_connected_uart_a_works_normally(self) -> None:
        rom_dir = REPO_ROOT / "build/rom"
        if not (rom_dir / "aim65_neo.raw").exists():
            self.skipTest("ROM images not built yet (run make first)")

        from aim65_neo_sim.testing import AIM65TestHarness

        harness = AIM65TestHarness.from_rom_dir(str(rom_dir))
        harness.boot(max_steps=500_000)

        # Case 1: Unpopulated J7 (KBD_RX pulled HIGH by R153 -> $A080=$FF, no IRQ4B)
        self.assertFalse(harness.kbd.irq_active)
        self.assertEqual(harness.mem.read(0xA080), 0xFF)

        harness.console.clear_output()
        harness.send("R")
        out_r = harness.expect("PB:****", max_steps=300_000)
        self.assertIn("PB:****", out_r)

        harness.console.clear_output()
        harness.send("M0000\r")
        out_m = harness.expect("0000", max_steps=300_000)
        self.assertIn("0000", out_m)

        # Case 2: CH9350 module present in State 0/1 with NO USB keyboard plugged in
        # (periodic 0x82 heartbeats only) -> zero phantom characters, UART_A unaffected
        harness.console.clear_output()
        for status in (0xAF, 0xA0, 0xAF):
            harness.kbd.send_heartbeat(status)
        harness.send("R")
        out_hb = harness.expect("PB:****", max_steps=300_000)
        self.assertIn("PB:****", out_hb)
        self.assertFalse(harness.kbd.irq_active)

    def test_full_system_boot_standalone_keyboard_and_irqv4_chain(self) -> None:
        rom_dir = REPO_ROOT / "build/rom"
        if not (rom_dir / "aim65_neo.raw").exists():
            self.skipTest("ROM images not built yet (run make first)")

        from aim65_neo_sim.testing import AIM65TestHarness

        harness = AIM65TestHarness.from_rom_dir(str(rom_dir))
        harness.boot(max_steps=500_000)

        # Install a custom native-mode IRQV4_FAR handler at $00:0400 that increments $00:03F0
        # and tail-chains via JML to the saved IRQV4_FAR vector ($00:A4EA)
        orig_lo = harness.mem.read(0xA4EA)
        orig_hi = harness.mem.read(0xA4EB)
        orig_bk = harness.mem.read(0xA4EC)
        harness.mem.write(0x03F0, 0x00)
        stub = [
            0xE2, 0x20,                       # SEP #$20
            0xAF, 0xF0, 0x03, 0x00,           # LDA long:$0003F0
            0x1A,                             # INC A
            0x8F, 0xF0, 0x03, 0x00,           # STA long:$0003F0
            0x5C, orig_lo, orig_hi, orig_bk,  # JML orig IRQV4_FAR
        ]
        for i, b in enumerate(stub):
            harness.mem.write(0x0400 + i, b)
        harness.mem.write(0xA4EA, 0x00)
        harness.mem.write(0xA4EB, 0x04)
        harness.mem.write(0xA4EC, 0x00)

        harness.console.clear_output()

        # 1. Type 'R' via CH9350 State 2/3/4 frames (UART_A idle) -> Monitor register dump
        harness.send_kbd("R")
        out = harness.expect("PB:****", max_steps=300_000)
        self.assertIn("PB:****", out)
        # Verify IRQV4_FAR chain executed cleanly during IRQ4B handling
        self.assertGreater(harness.mem.read(0x03F0), 0)

        # 2. Type 'M0000' + Enter via CH9350 State 0/1 frames with interleaved 0x82 heartbeats
        harness.console.clear_output()
        harness.kbd.send_heartbeat(0xAF)
        harness.send_kbd("M0000\r", state0_mode=True)
        out2 = harness.expect("0000", max_steps=400_000)
        self.assertIn("0000", out2)


if __name__ == "__main__":
    unittest.main()
