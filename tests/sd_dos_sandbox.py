"""
Isolated 65C816 Driver Sandbox for testing AIM-65 SD-DOS low-level SPI,
sector, directory, and stream routines prior to and during 16-bit refactoring.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Union

from aim65_neo_sim.config import FLAG_C, FLAG_I, FLAG_M, FLAG_N, FLAG_V, FLAG_X, FLAG_Z
from aim65_neo_sim.cpu.cpu_65c816 import HaltReason
from aim65_neo_sim.listing_parser import load_sd_dos_symbols
from aim65_neo_sim.testing import AIM65TestHarness

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SD_LST = REPO_ROOT / "build" / "obj" / "AIM-65-SD-DOS.lst"
DEFAULT_LINK_MAP = REPO_ROOT / "build" / "rom" / "aim65_neo.txt"

TRAMPOLINE_STOP_ADDR = 0x000200  # Bank $00 scratch address holding STP ($DB)
OPCODE_STP = 0xDB
OPCODE_RTL = 0x6B


@dataclass
class CallResult:
    """Captured CPU state and SPI TX activity immediately upon subroutine return."""
    a: int
    x: int
    y: int
    p: int
    sp: int
    dbr: int
    dpr: int
    pc: int
    e: bool
    steps: int
    tx_log: List[dict]

    @property
    def a8(self) -> int:
        return self.a & 0xFF

    @property
    def x8(self) -> int:
        return self.x & 0xFF

    @property
    def y8(self) -> int:
        return self.y & 0xFF

    @property
    def carry(self) -> bool:
        return bool(self.p & FLAG_C)

    @property
    def zero(self) -> bool:
        return bool(self.p & FLAG_Z)

    @property
    def negative(self) -> bool:
        return bool(self.p & FLAG_N)

    @property
    def overflow(self) -> bool:
        return bool(self.p & FLAG_V)

    @property
    def tx_bytes(self) -> List[int]:
        return [entry["tx"] for entry in self.tx_log]


class DriverSandbox:
    """
    Deterministic execution sandbox around AIM65TestHarness for unit-testing
    Bank $20 SD-DOS assembly routines in Native or Emulation mode.
    """

    def __init__(
        self,
        harness: AIM65TestHarness,
        lst_path: Path = DEFAULT_SD_LST,
        map_path: Path = DEFAULT_LINK_MAP,
    ) -> None:
        self.harness = harness
        self.cpu = harness.cpu
        self.mem = harness.mem
        self.sd = harness.sd
        self.symbols: Dict[str, int] = load_sd_dos_symbols(str(lst_path), str(map_path))
        self._rtl_gadget_addr24: int = self._find_bank20_rtl_gadget()

    def _find_bank20_rtl_gadget(self) -> int:
        """Locate an RTL ($6B) instruction inside Bank $20 SD-DOS ROM to bridge near RTS calls."""
        if "DUMP_RTS2" in self.symbols:
            cand = self.symbols["DUMP_RTS2"] + 1  # SYS_EXIT = PLB ($AB), RTL ($6B)
            if self.mem.read(cand) == OPCODE_RTL:
                return cand
        for off in range(0x0000, 0x4000):
            addr = 0x200000 + off
            if self.mem.read(addr) == OPCODE_RTL:
                return addr
        raise RuntimeError("Could not locate an RTL ($6B) gadget in Bank $20 SD-DOS ROM")

    def sym(self, name: str) -> int:
        """Return the 24-bit runtime address of a code or BSS/DP symbol."""
        if name not in self.symbols:
            raise KeyError(f"Symbol {name!r} not found in SD-DOS listing or linker map")
        return self.symbols[name]

    @property
    def bss_bank(self) -> int:
        return (self.sym("FAT_DIR_SEC_BUF") >> 16) & 0xFF

    def set_card_present(self, present: bool) -> None:
        """Drive VIA Port A Bit 6 ($A80F, Schmitt-inverted CD: 1=present, 0=absent)."""
        via = getattr(self.harness, "via", None)
        if via is not None:
            via.set_sd_card_present(present)

    def reset(self, boot_monitor: bool = False) -> None:
        """Reset machine state (optionally running Monitor cold boot to initialize UART/RAM)."""
        if boot_monitor:
            self.harness.boot()
        else:
            self.harness.reset(clear_sram=True)
        self.set_card_present(True)
        if not boot_monitor:
            # Low-level unit tests bypass Monitor RSET; seed IRQ-maintained state
            self.write_u8("SD_CARD_PRESENT", 1)

    # --- Memory, Symbol & Sector Helpers ---

    def write_sym(self, name: str, data: Union[bytes, bytearray, Sequence[int]], offset: int = 0) -> None:
        self.harness.write_mem(self.sym(name) + offset, data)

    def read_sym(self, name: str, length: int = 1, offset: int = 0) -> bytes:
        return self.harness.read_mem(self.sym(name) + offset, length)

    def write_u8(self, name_or_addr: Union[str, int], val: int, offset: int = 0) -> None:
        addr = self.sym(name_or_addr) if isinstance(name_or_addr, str) else name_or_addr
        self.harness.write_mem(addr + offset, [val & 0xFF])

    def read_u8(self, name_or_addr: Union[str, int], offset: int = 0) -> int:
        addr = self.sym(name_or_addr) if isinstance(name_or_addr, str) else name_or_addr
        return self.harness.read_mem(addr + offset, 1)[0]

    def write_u16(self, name_or_addr: Union[str, int], val: int, offset: int = 0) -> None:
        addr = self.sym(name_or_addr) if isinstance(name_or_addr, str) else name_or_addr
        self.harness.write_mem(addr + offset, [val & 0xFF, (val >> 8) & 0xFF])

    def read_u16(self, name_or_addr: Union[str, int], offset: int = 0) -> int:
        addr = self.sym(name_or_addr) if isinstance(name_or_addr, str) else name_or_addr
        raw = self.harness.read_mem(addr + offset, 2)
        return raw[0] | (raw[1] << 8)

    def write_ptr24(self, name_or_addr: Union[str, int], addr24: int) -> None:
        addr = self.sym(name_or_addr) if isinstance(name_or_addr, str) else name_or_addr
        self.harness.write_mem(
            addr,
            [addr24 & 0xFF, (addr24 >> 8) & 0xFF, (addr24 >> 16) & 0xFF],
        )

    def write_sector(self, sector_num: int, data: bytes) -> None:
        """Write a raw 512-byte sector directly into the backing VirtualSDCard image."""
        assert len(data) <= 512
        padded = data.ljust(512, b"\x00")
        f = self.sd.card.image_file
        if f is None:
            raise RuntimeError("No SD image mounted in VirtualSDCard")
        f.seek(sector_num * 512)
        f.write(padded)
        f.flush()

    def read_sector(self, sector_num: int) -> bytes:
        """Read a raw 512-byte sector directly from the backing VirtualSDCard image."""
        f = self.sd.card.image_file
        if f is None:
            raise RuntimeError("No SD image mounted in VirtualSDCard")
        f.seek(sector_num * 512)
        return f.read(512)

    # --- Subroutine Invocation ---

    def _push8(self, sp: int, val: int, emulation: bool) -> int:
        if emulation:
            addr = 0x0100 | (sp & 0xFF)
            self.mem.write(addr, val & 0xFF)
            return 0x0100 | ((sp - 1) & 0xFF)
        self.mem.write(sp & 0xFFFF, val & 0xFF)
        return (sp - 1) & 0xFFFF

    def call(
        self,
        target: Union[str, int],
        *,
        a: int = 0x0000,
        x: int = 0x0000,
        y: int = 0x0000,
        dbr: Optional[int] = None,
        dpr: int = 0x0000,
        sp: int = 0x01FF,
        emulation: bool = False,
        m8: bool = True,
        x8: bool = True,
        carry: bool = False,
        far: Optional[bool] = None,
        clear_tx_log: bool = True,
        max_steps: int = 200_000,
    ) -> CallResult:
        """
        Invoke an SD-DOS routine by symbol name or 24-bit address and capture registers/flags.

        - `far=True`  : Target ends with RTL (default when target name ends with `_ENTRY`).
        - `far=False` : Target ends with near RTS inside Bank $20 (default for internal `SD_*` helpers).
                        Automatically bridges RTS -> Bank $20 RTL gadget -> Bank $00 STP trap.
        - `dbr`       : Defaults to $00 for `far=True` (since `SYS_ENTER` switches DBR -> $1F and
                        restores caller DBR) and to `bss_bank` ($1F) for internal `far=False` routines.
        """
        if isinstance(target, str):
            addr24 = self.sym(target)
            is_far = (target.endswith("_ENTRY") or target.startswith("SD_API_")) if far is None else far
        else:
            addr24 = target & 0xFFFFFF
            is_far = bool(far)

        if dbr is None:
            dbr = 0x00 if is_far else self.bss_bank

        if clear_tx_log:
            self.sd.tx_log.clear()

        # Plant STP ($DB) sentinel at TRAMPOLINE_STOP_ADDR ($00:0200)
        self.mem.write(TRAMPOLINE_STOP_ADDR, OPCODE_STP)

        # Configure CPU state
        self.cpu.halted = False
        self.cpu.halt_reason = HaltReason.NONE
        self.cpu.single_step_enabled = False
        self.cpu.e = emulation

        p = FLAG_I
        if emulation:
            p |= FLAG_M | FLAG_X
        else:
            if m8:
                p |= FLAG_M
            if x8:
                p |= FLAG_X
        if carry:
            p |= FLAG_C

        self.cpu.p = p
        self.cpu.a = (a & 0xFF) if (emulation or m8) else (a & 0xFFFF)
        self.cpu.x = (x & 0xFF) if (emulation or x8) else (x & 0xFFFF)
        self.cpu.y = (y & 0xFF) if (emulation or x8) else (y & 0xFFFF)
        self.cpu.db = dbr & 0xFF
        self.cpu.dp = dpr & 0xFFFF

        # Build return frame on stack:
        # JSL pushes PBR, PCH, PCL of (return_addr - 1)
        ret_far = (TRAMPOLINE_STOP_ADDR - 1) & 0xFFFFFF
        cur_sp = sp & 0xFFFF
        cur_sp = self._push8(cur_sp, (ret_far >> 16) & 0xFF, emulation)
        cur_sp = self._push8(cur_sp, (ret_far >> 8) & 0xFF, emulation)
        cur_sp = self._push8(cur_sp, ret_far & 0xFF, emulation)

        if not is_far:
            # JSR pushes PCH, PCL of (rtl_gadget_16 - 1) within Bank $20
            ret_near = ((self._rtl_gadget_addr24 & 0xFFFF) - 1) & 0xFFFF
            cur_sp = self._push8(cur_sp, (ret_near >> 8) & 0xFF, emulation)
            cur_sp = self._push8(cur_sp, ret_near & 0xFF, emulation)

        self.cpu.sp = cur_sp
        self.cpu.pc = addr24

        start_steps = self.cpu.step_count
        steps = 0
        while steps < max_steps and not self.cpu.halted:
            self.cpu.step()
            steps += 1

        if not self.cpu.halted:
            raise AssertionError(
                f"Sandbox call to {target!r} (${addr24:06X}) timed out after {max_steps} steps "
                f"(PC=${self.cpu.pc:06X}, A=${self.cpu.a:04X}, X=${self.cpu.x:04X}, "
                f"Y=${self.cpu.y:04X}, P=${self.cpu.p:02X}, SP=${self.cpu.sp:04X})"
            )

        if self.cpu.halt_reason != HaltReason.STP:
            raise AssertionError(
                f"Sandbox call to {target!r} halted unexpectedly: {self.cpu.halt_reason} "
                f"at PC=${self.cpu.pc:06X}"
            )

        return CallResult(
            a=self.cpu.a,
            x=self.cpu.x,
            y=self.cpu.y,
            p=self.cpu.p,
            sp=self.cpu.sp,
            dbr=self.cpu.db,
            dpr=self.cpu.dp,
            pc=self.cpu.pc,
            e=self.cpu.e,
            steps=self.cpu.step_count - start_steps,
            tx_log=list(self.sd.tx_log),
        )
