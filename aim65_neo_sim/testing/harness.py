"""
AIM-65 NEO Headless Functional Test Harness.

Provides deterministic, bounded CPU execution and UART Channel A console
driving/matching for automated pytest / unittest suites.
"""
from __future__ import annotations
import os
import re
from typing import Dict, List, Optional, Pattern, Sequence, Tuple, Union

from ..cpu import CPU65C816, HaltReason
from ..hal.neo.via_6522 import VIA6522
from ..hal.neo import setup_neo
from ..hal.neo.teensy_fpu import TeensyFPUDevice
from ..hal.neo.uart_xr68m752 import MemoryConsoleAdapter, XR68M752
from ..hal.neo.ch9350_kbd import CH9350KeyboardDevice
from ..memory import MemoryBus

# Standard AIM-65 NEO Flash ROM layout ($200000 - $25FFFF)
DEFAULT_NEO_ROMS: List[Tuple[str, int]] = [
    ("aim65_neo.raw", 0x200000),
    ("Bank20_Editor.raw", 0x205000),
    ("Bank20_MonitorAPI.raw", 0x208000),
    ("Bank20_Disasm.raw", 0x209000),
    ("Bank20_Mnemonic.raw", 0x20A000),
    ("Bank20_LineEditor.raw", 0x20B000),
    ("Bank20_Monitor.raw", 0x20E000),
    ("Basic_ROM.raw", 0x21B000),
    ("Assembler_ROM.raw", 0x21D000),
    ("Forth_ROM.raw", 0x22B000),
    ("Mathpack_ROM.raw", 0x22D000),
    ("PL65_ROM.raw", 0x23B000),
    ("Pascal16K_ROM.raw", 0x244000),
    ("PascalP6_ROM.raw", 0x24B000),
    ("Math_ROM.raw", 0x250000),
]


class TestTimeoutError(AssertionError):
    """Raised when expected console output does not appear within the step budget."""


class AIM65TestHarness:
    """
    Headless test driver wrapping MemoryBus, CPU65C816, and AIM-65 NEO HAL devices.
    """

    def __init__(
        self,
        rom_specs: Sequence[Tuple[str, int]],
        sd_image: Optional[str] = None,
        batch_size: int = 500,
        enable_teensy_fpu: bool = True,
        teensy_busy_cycles: int = 0,
    ) -> None:
        self.batch_size = max(1, batch_size)
        self.console = MemoryConsoleAdapter()
        self.mem = MemoryBus(system="neo")
        self.cpu = CPU65C816(self.mem)
        self.mem.set_cpu(self.cpu)

        for path, addr in rom_specs:
            if not os.path.isfile(path):
                raise FileNotFoundError(f"ROM image not found: {path}")
            with open(path, "rb") as f:
                self.mem.load_binary(f.read(), addr)

        self.hal: Dict[str, object] = setup_neo(
            self.mem,
            sd_image=sd_image,
            console=self.console,
            enable_teensy_fpu=enable_teensy_fpu,
            teensy_busy_cycles=teensy_busy_cycles,
        )
        self.via: VIA6522 = self.hal["via"]  # type: ignore[assignment]
        self.kbd: CH9350KeyboardDevice = self.hal["kbd"]  # type: ignore[assignment]
        self.cpu.irq_check = lambda: bool(self.via.irq_active or self.kbd.irq_active)
        self.uart: XR68M752 = self.hal["uart"]  # type: ignore[assignment]
        self.sd = self.hal["sd"]
        self.teensy_fpu: Optional[TeensyFPUDevice] = self.hal.get("teensy_fpu")  # type: ignore[assignment]
        self._booted = False

    @classmethod
    def from_rom_dir(
        cls,
        rom_dir: str,
        sd_image: Optional[str] = None,
        rom_layout: Sequence[Tuple[str, int]] = DEFAULT_NEO_ROMS,
        batch_size: int = 500,
        enable_teensy_fpu: bool = True,
        teensy_busy_cycles: int = 0,
    ) -> AIM65TestHarness:
        """Instantiate harness from a directory containing the standard NEO .raw ROMs."""
        specs = [(os.path.join(rom_dir, fname), addr) for fname, addr in rom_layout]
        return cls(
            rom_specs=specs,
            sd_image=sd_image,
            batch_size=batch_size,
            enable_teensy_fpu=enable_teensy_fpu,
            teensy_busy_cycles=teensy_busy_cycles,
        )

    def reset(self, clear_sram: bool = True) -> None:
        """Reset SRAM, CPLD softswitches, UART/SD HALs, console buffers, and CPU."""
        if clear_sram:
            self.mem.ram[:] = b"\x00" * len(self.mem.ram)
        self.mem.reset()
        self.via.set_pb3_mode(False)  # Preserve headless UART TTY mode across reset
        self.console.reset()
        self.cpu.single_step_enabled = False
        self.cpu.reset()
        self._booted = False

    def boot(self, max_steps: int = 500_000) -> str:
        """Reset the machine and run until the initial Monitor '<' prompt appears."""
        self.reset(clear_sram=True)
        out = self.expect("<", max_steps=max_steps)
        self._booted = True
        return out

    def send_kbd(self, keys: Union[str, bytes], state0_mode: bool = False) -> None:
        """Enqueue USB HID keyboard frames into the CH9350 device ($00A080)."""
        self.kbd.send_text(keys, state0_mode=state0_mode)

    def send(self, keys: Union[str, bytes]) -> None:
        """Enqueue ASCII keystrokes into UART Channel A ('\\n' normalized to '\\r')."""
        self.console.send_keys(keys)

    def send_command(
        self,
        cmd: str,
        append_cr: bool = True,
        wait_prompt: bool = True,
        max_steps: int = 500_000,
    ) -> str:
        """
        Send a Monitor command and optionally run until the next '<' prompt.
        Returns all console output captured up through the prompt.
        """
        payload = cmd + ("\r" if append_cr else "")
        self.send(payload)
        if wait_prompt:
            return self.expect("<", max_steps=max_steps)
        return ""

    def step(self, instructions: int = 1) -> int:
        """Execute up to `instructions` CPU steps; returns actual instructions executed."""
        executed = 0
        cpu_step = self.cpu.step
        via_tick = self.via.tick
        cpu = self.cpu
        while executed < instructions and not cpu.halted:
            cycles = cpu_step()
            via_tick(cycles if cycles > 0 else 4)
            executed += 1
        return executed

    def expect(
        self,
        pattern: Union[str, Pattern[str]],
        max_steps: int = 500_000,
        regex: bool = False,
    ) -> str:
        """
        Advance the CPU until `pattern` matches unconsumed UART Channel A output.
        Consumes output up to the end of the match and returns the matched text slice.
        """
        compiled: Optional[Pattern[str]] = None
        if isinstance(pattern, re.Pattern):
            compiled = pattern
        elif regex:
            compiled = re.compile(pattern, re.DOTALL)

        steps_run = 0
        while True:
            text = self.console.unconsumed_text()
            if compiled is not None:
                m = compiled.search(text)
                if m is not None:
                    end_idx = m.end()
                    self.console.consume_chars(end_idx)
                    return text[:end_idx]
            else:
                assert isinstance(pattern, str)
                idx = text.find(pattern)
                if idx != -1:
                    end_idx = idx + len(pattern)
                    self.console.consume_chars(end_idx)
                    return text[:end_idx]

            if self.cpu.halted:
                raise TestTimeoutError(
                    self._format_diagnostic(
                        f"CPU halted ({self.cpu.halt_reason}) before matching {pattern!r}",
                        steps_run,
                    )
                )

            if steps_run >= max_steps:
                raise TestTimeoutError(
                    self._format_diagnostic(
                        f"Timed out after {steps_run} instructions waiting for {pattern!r}",
                        steps_run,
                    )
                )

            batch = min(self.batch_size, max_steps - steps_run)
            steps_run += self.step(batch)

    def read_mem(self, addr24: int, length: int = 1) -> bytes:
        """Read `length` bytes directly via the 24-bit MemoryBus."""
        return bytes(self.mem.read((addr24 + i) & 0xFFFFFF) for i in range(length))

    def write_mem(self, addr24: int, data: Union[bytes, bytearray, Sequence[int]]) -> None:
        """Write bytes directly via the 24-bit MemoryBus."""
        for i, b in enumerate(data):
            self.mem.write((addr24 + i) & 0xFFFFFF, b & 0xFF)


    def inject_sd_rx(self, values) -> None:
        self.sd.inject_rx(values)

    def set_sd_error(self, active: bool = True) -> None:
        self.sd.set_error_flag(active)

    def force_sd_rx_empty_polls(self, count: int) -> None:
        self.sd.force_rx_empty_polls(count)

    def force_sd_tx_full_polls(self, count: int) -> None:
        self.sd.force_tx_full_polls(count)

    def force_sd_busy_polls(self, count: int) -> None:
        self.sd.force_busy_polls(count)

    def force_fpu_busy_polls(self, count: int) -> None:
        if self.teensy_fpu is not None:
            self.teensy_fpu.force_busy_polls(count)

    @property
    def sd_tx_log(self):
        return self.sd.tx_log

    def close(self) -> None:
        """Close open host resources (such as mounted SD card image handles)."""
        sd_dev = self.hal.get("sd")
        if sd_dev is not None and hasattr(sd_dev, "close"):
            sd_dev.close()  # type: ignore[attr-defined]

    def __enter__(self) -> AIM65TestHarness:
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.close()

    def _format_diagnostic(self, headline: str, steps_run: int) -> str:
        c = self.cpu
        pbr = getattr(c, "pbr", (c.pc >> 16) & 0xFF)
        pc16 = c.pc & 0xFFFF
        a = getattr(c, "a", 0)
        x = getattr(c, "x", 0)
        y = getattr(c, "y", 0)
        sp = getattr(c, "sp", 0)
        dpr = getattr(c, "dpr", 0)
        dbr = getattr(c, "dbr", 0)
        p = getattr(c, "p", 0)
        emu = 1 if getattr(c, "e", getattr(c, "emulation_mode", False)) else 0

        recent_out = self.console.unconsumed_text()
        if len(recent_out) > 400:
            recent_out = "..." + recent_out[-400:]

        return (
            f"{headline}\n"
            f"  CPU State : PB:PC={pbr:02X}:{pc16:04X}  P={p:02X}  "
            f"A={a:04X} X={x:04X} Y={y:04X} SP={sp:04X} DBR={dbr:02X} DPR={dpr:04X} E={emu}\n"
            f"  TotalSteps: {c.step_count} (this wait: {steps_run})\n"
            f"  Unconsumed Console Output:\n"
            f"    {recent_out!r}"
        )
