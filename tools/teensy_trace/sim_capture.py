"""
Simulator-backed bus capture and persistent live terminal session for AIM-65 NEO.
Supports both non-intrusive live trigger arming (while typing in terminal) and Reset & Capture.
"""
from __future__ import annotations

import threading
import time
from collections import deque
from pathlib import Path
from typing import Deque, Dict, List, Optional, Tuple

from aim65_neo_sim.testing import AIM65TestHarness

from .revb_format import pack_sample, save_neotrace


class LiveSimSession:
    """Persistent AIM65TestHarness instance supporting interactive terminal + live bus trigger."""

    def __init__(self, repo_root: Path) -> None:
        self.repo_root = repo_root
        self.lock = threading.Lock()
        self.harness: Optional[AIM65TestHarness] = None
        self.orig_read = None
        self.orig_write = None

        # Current instruction tracking for VPA/VDA reconstruction
        self._cur_pc = 0
        self._op_fetched = False

        # Live armed trigger state
        self.armed = False
        self.arm_max_samples = 2048
        self.arm_pre_samples = 128
        self.arm_trigger_addr: Optional[int] = None
        self.arm_trigger_type = "ANY"
        self.arm_label = ""
        self._ring: Deque[bytes] = deque()
        self._triggered = False
        self._trig_pos = 0
        self._post_remaining = 0
        self._capture_seq = 0
        self.latest_capture: Optional[Tuple[int, Dict, bytes]] = None

        self._ensure_started(boot=True)

    def _ensure_started(self, boot: bool = True) -> None:
        if self.harness is not None:
            return
        rom_dir = self.repo_root / "build" / "rom"
        sd_img = self.repo_root / "build" / "os_sd.img"
        if not sd_img.is_file():
            sd_img = self.repo_root / "sdcard.img"
        sd_arg = str(sd_img) if sd_img.is_file() else None
        self.harness = AIM65TestHarness.from_rom_dir(str(rom_dir), sd_image=sd_arg)
        self.harness.__enter__()
        self.orig_read = self.harness.mem.read
        self.orig_write = self.harness.mem.write
        if boot:
            self.harness.boot()

    def _is_emu(self) -> bool:
        cpu = self.harness.cpu
        for attr in ("emulation_mode", "emulation", "emu", "e_flag", "e", "E"):
            if hasattr(cpu, attr):
                return bool(getattr(cpu, attr))
        return False

    def _step_one(self) -> None:
        """Advance CPU by 1 instruction + tick VIA exactly like AIM65TestHarness.step()."""
        assert self.harness is not None
        cpu = self.harness.cpu
        self._cur_pc = ((getattr(cpu, "pb", 0) & 0xFF) << 16) | (cpu.pc & 0xFFFF)
        if self._is_emu():
            self._cur_pc &= 0xFFFF
        self._op_fetched = False
        cpu.step()
        self.harness.via.tick(4)

    def _install_tap(self) -> None:
        assert self.harness is not None
        orig_r = self.orig_read
        orig_w = self.orig_write

        def tapped_read(addr: int) -> int:
            val = orig_r(addr)
            if self.armed:
                self._record_cycle(addr, val, True)
            return val

        def tapped_write(addr: int, val: int) -> None:
            if self.armed:
                self._record_cycle(addr, val, False)
            orig_w(addr, val)

        self.harness.mem.read = tapped_read  # type: ignore[method-assign]
        self.harness.mem.write = tapped_write  # type: ignore[method-assign]

    def _remove_tap(self) -> None:
        if self.harness is not None and self.orig_read is not None:
            self.harness.mem.read = self.orig_read  # type: ignore[method-assign]
            self.harness.mem.write = self.orig_write  # type: ignore[method-assign]

    def _record_cycle(self, addr: int, val: int, rwb: bool) -> None:
        if not self.armed or self.harness is None:
            return
        cpu = self.harness.cpu
        addr24 = addr & 0xFFFFFF
        emu = self._is_emu()
        if emu:
            addr24 &= 0xFFFF

        pc24 = self._cur_pc
        if rwb and not self._op_fetched and addr24 == pc24:
            vpa, vda = True, True
            self._op_fetched = True
        elif rwb and (pc24 < addr24 <= pc24 + 3):
            vpa, vda = True, False
        else:
            vpa, vda = False, True

        mem = self.harness.mem
        rom_ovl = False
        for attr in ("rom_overlay", "boot_overlay", "overlay_enabled", "boot_rom_enabled"):
            if hasattr(mem, attr):
                rom_ovl = bool(getattr(mem, attr))
                break
        rom_cs_n = not (
            (0x200000 <= addr24 <= 0x27FFFF)
            or (rom_ovl and 0x00E000 <= addr24 <= 0x00FFFF and rwb)
        )
        t_cs_n = not (0x00A840 <= addr24 <= 0x00A87F)
        ram_cs0_n = not ((0x000000 <= addr24 <= 0x07FFFF) and rom_cs_n and t_cs_n)
        fbank = (addr24 >> 16) & 0x07 if not rom_cs_n else 0

        raw = pack_sample(
            addr24=addr24, data=val & 0xFF, rwb=rwb, vpa=vpa, vda=vda,
            emu=emu, resb=True, rom_cs_n=rom_cs_n, ram_cs0_n=ram_cs0_n,
            t_cs_n=t_cs_n, flash_bank=fbank,
        )

        if not self._triggered:
            self._ring.append(raw)
            while len(self._ring) > self.arm_pre_samples:
                self._ring.popleft()

            if self.arm_trigger_addr is None:
                self._triggered = True
                self._trig_pos = len(self._ring) - 1
                self._post_remaining = max(0, self.arm_max_samples - len(self._ring))
            else:
                tt = self.arm_trigger_type
                type_ok = (
                    tt == "ANY"
                    or (tt == "OP" and vpa and vda)
                    or (tt == "R" and rwb)
                    or (tt == "W" and not rwb)
                )
                t24 = self.arm_trigger_addr & 0xFFFFFF
                addr_match = (addr24 == t24) or (
                    (addr24 & 0xFFFF) == (t24 & 0xFFFF)
                    and (addr24 & 0xFFFF) >= 0xE000
                    and (addr24 >> 16) in (0x00, 0x20)
                    and (t24 >> 16) in (0x00, 0x20)
                )
                if type_ok and addr_match:
                    self._triggered = True
                    self._trig_pos = len(self._ring) - 1
                    self._post_remaining = max(0, self.arm_max_samples - len(self._ring))

            if self._triggered and self._post_remaining == 0:
                self._finalize_armed_capture(mode="LIVE_TRIGGER")
        else:
            self._ring.append(raw)
            self._post_remaining -= 1
            if self._post_remaining <= 0 or len(self._ring) >= self.arm_max_samples:
                self._finalize_armed_capture(mode="LIVE_TRIGGER")

    def _finalize_armed_capture(self, mode: str) -> Tuple[Dict, bytes]:
        raw_bytes = b"".join(self._ring)
        meta = {
            "source": "simulator",
            "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
            "clock_mhz": 4.0,
            "count": len(self._ring),
            "trig_idx": self._trig_pos if self._triggered else 0,
            "triggered": self._triggered,
            "trigger_addr": f"{self.arm_trigger_addr:06X}" if self.arm_trigger_addr is not None else "IMMEDIATE",
            "trigger_label": self.arm_label,
            "trigger_type": self.arm_trigger_type,
            "cmd": mode,
        }
        self.armed = False
        self._remove_tap()
        self._capture_seq += 1
        self.latest_capture = (self._capture_seq, meta, raw_bytes)
        return meta, raw_bytes

    def _read_console_text(self) -> str:
        if self.harness is None:
            return ""
        fn = getattr(self.harness.console, "full_text", None)
        raw = str(fn() if callable(fn) else (fn or ""))
        buf: List[str] = []
        col = 0
        prev_cr = False
        for ch in raw:
            code = ord(ch)
            if code == 0x0D:  # CR
                buf.append(chr(0x0A))
                col = len(buf)
                prev_cr = True
                continue
            if code == 0x0A:  # LF
                if not prev_cr:
                    buf.append(chr(0x0A))
                    col = len(buf)
                prev_cr = False
                continue
            prev_cr = False
            if code == 0x08:  # BS
                if col > 0 and buf[col - 1] != chr(0x0A):
                    col -= 1
            elif code == 0x7F:  # DEL
                if col > 0 and buf[col - 1] != chr(0x0A):
                    col -= 1
                    buf.pop(col)
            else:
                if col < len(buf) and buf[col] != chr(0x0A):
                    buf[col] = ch
                else:
                    buf.insert(col, ch)
                col += 1
        while len(buf) > col and buf[-1] == " ":
            buf.pop()
        return "".join(buf)[-16000:]

    def get_status(self) -> Dict:
        with self.lock:
            self._ensure_started(boot=True)
            return {
                "text": self._read_console_text(),
                "armed": self.armed,
                "arm_label": self.arm_label,
                "capture_seq": self._capture_seq,
            }

    def arm_live(
        self,
        max_samples: int = 2048,
        pre_samples: int = 128,
        trigger_addr: Optional[int] = None,
        trigger_type: str = "ANY",
        label: str = "",
    ) -> Dict:
        """Arm the bus capture ring buffer on the running machine without resetting."""
        with self.lock:
            self._ensure_started(boot=True)
            self.arm_max_samples = max_samples
            self.arm_pre_samples = max(1, pre_samples)
            self.arm_trigger_addr = trigger_addr
            self.arm_trigger_type = trigger_type
            self.arm_label = label or (f"${trigger_addr:06X}" if trigger_addr is not None else "IMMEDIATE")
            self._ring.clear()
            self._triggered = False
            self._trig_pos = 0
            self._post_remaining = 0
            self.armed = True
            self._install_tap()

            # If immediate trigger (no trigger_addr), run enough steps right now to fill buffer
            if trigger_addr is None:
                assert self.harness is not None
                for _ in range(max_samples * 2):
                    if not self.armed or self.harness.cpu.halted:
                        break
                    self._step_one()
                if self.armed:
                    self._finalize_armed_capture(mode="LIVE_IMMEDIATE")

            return {
                "armed": self.armed,
                "arm_label": self.arm_label,
                "capture_seq": self._capture_seq,
            }

    def disarm(self) -> Dict:
        with self.lock:
            self.armed = False
            self._remove_tap()
            return {"armed": False, "capture_seq": self._capture_seq}

    def reset_machine(self) -> str:
        with self.lock:
            self._ensure_started(boot=False)
            assert self.harness is not None
            was_armed = self.armed
            if not was_armed:
                self._remove_tap()
            self.harness.boot()
            return self._read_console_text()

    def send_keys(self, text: str, steps: int = 25000) -> Dict:
        with self.lock:
            self._ensure_started(boot=True)
            assert self.harness is not None
            if text:
                self.harness.send(text)
            for _ in range(steps):
                if self.harness.cpu.halted:
                    break
                self._step_one()
            return {
                "text": self._read_console_text(),
                "armed": self.armed,
                "arm_label": self.arm_label,
                "capture_seq": self._capture_seq,
            }

    def capture(
        self,
        max_samples: int = 2048,
        pre_samples: int = 128,
        trigger_addr: Optional[int] = None,
        trigger_type: str = "ANY",
        send_cmd: Optional[str] = None,
        reset_first: bool = True,
        label: str = "",
    ) -> Tuple[Dict, bytes]:
        """Reset & Capture (or boot + send_cmd & capture) synchronously."""
        with self.lock:
            self._ensure_started(boot=False)
            assert self.harness is not None

            if send_cmd:
                self._remove_tap()
                self.harness.boot()
            elif reset_first:
                self._remove_tap()
                self.harness.reset(clear_sram=True)

            # Arm tap
            self.arm_max_samples = max_samples
            self.arm_pre_samples = max(1, pre_samples)
            self.arm_trigger_addr = trigger_addr
            self.arm_trigger_type = trigger_type
            self.arm_label = label or (f"${trigger_addr:06X}" if trigger_addr is not None else "COLD_BOOT")
            self._ring.clear()
            self._triggered = trigger_addr is None
            self._trig_pos = 0
            self._post_remaining = max_samples if self._triggered else 0
            self.armed = True
            self._install_tap()

            if send_cmd:
                self.harness.send(send_cmd + "\r")

            max_steps = 500_000 if trigger_addr is not None else max(max_samples * 4, 25_000)
            for _ in range(max_steps):
                if not self.armed or self.harness.cpu.halted:
                    break
                self._step_one()

            if self.armed:
                meta, raw = self._finalize_armed_capture(mode=send_cmd or ("RESET_CAPTURE" if reset_first else "LIVE_CAPTURE"))
            else:
                assert self.latest_capture is not None
                _, meta, raw = self.latest_capture

            # If we reset_first and paused mid-boot right after capturing, finish booting to prompt
            # so the interactive terminal is ready at '<' for the user!
            if reset_first and not send_cmd:
                for _ in range(250_000):
                    ut = getattr(self.harness.console, "unconsumed_text", ""); ut = ut() if callable(ut) else ut
                    if "<" in str(ut) or self.harness.cpu.halted:
                        break
                    if self._read_console_text().rstrip().endswith("<"):
                        break
                    self._step_one()

            return meta, raw


def capture_from_simulator(
    repo_root: Path,
    max_samples: int = 2048,
    pre_samples: int = 128,
    trigger_addr: Optional[int] = None,
    trigger_type: str = "ANY",
    send_cmd: Optional[str] = None,
) -> Tuple[Dict, bytes]:
    sess = LiveSimSession(repo_root)
    return sess.capture(
        max_samples=max_samples,
        pre_samples=pre_samples,
        trigger_addr=trigger_addr,
        trigger_type=trigger_type,
        send_cmd=send_cmd,
        reset_first=True,
    )
