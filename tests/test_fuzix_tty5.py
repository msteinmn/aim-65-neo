"""End-to-end verification of Phase 2 standalone console (/dev/tty5):
RP2040 80x24 VT100 I2C LCD ($42) + CH9350L USB keyboard ($A080 / IRQ4B),
shared $A400..$A61B SRAM, atomic UART B RTC coexistence, lazy SIGUSR1 spawn,
bank reclamation on logout, and clean FUZIX <-> Monitor IRQ transitions.
"""

from __future__ import annotations

import re
import shutil
from pathlib import Path

from aim65_neo_sim.cpu.cpu_65c816 import CPU65C816
from aim65_neo_sim.hal.neo import setup_neo
from aim65_neo_sim.hal.neo.uart_xr68m752 import MemoryConsoleAdapter
from aim65_neo_sim.memory import MemoryBus
from test_fuzix_flash_boot import FUZIX_SD_IMAGE, ROM_DIR


def _setup_system(sd_image: Path, attach_lcd: bool = True):
    bus = MemoryBus(system="neo")
    for fname, addr in [
        ("aim65_neo.raw", 0x200000),
        ("Bank20_Editor.raw", 0x205000),
        ("Bank20_MonitorAPI.raw", 0x208000),
        ("Bank20_Disasm.raw", 0x209000),
        ("Bank20_Mnemonic.raw", 0x20A000),
        ("Bank20_LineEditor.raw", 0x20B000),
        ("Bank20_Monitor.raw", 0x20E000),
        ("Math_ROM.raw", 0x250000),
        ("Fuzix_ROM.raw", 0x270000),
    ]:
        p = ROM_DIR / fname
        if p.is_file():
            bus.load_binary(p.read_bytes(), addr)

    con = MemoryConsoleAdapter()
    devs = setup_neo(bus, sd_image=str(sd_image), console=con)
    via = devs["via"]
    kbd = devs["kbd"]
    uart = next(d for d in devs.values() if hasattr(d, "attach_rp2040_display"))
    disp = uart.attach_rp2040_display() if attach_lcd else None

    cpu = CPU65C816(bus)
    bus.set_cpu(cpu)
    cpu.irq_check = lambda: bool(via.irq_active or kbd.irq_active)
    cpu.reset()
    return bus, cpu, via, kbd, uart, con, disp


def _step_until(cpu, via, pred, max_steps: int = 25_000_000) -> bool:
    for step in range(max_steps):
        cycles = cpu.step()
        via.tick(cycles if cycles > 0 else 4)
        if (step & 0x3FF) == 0 and pred():
            return True
    return pred()


def _parse_free_kib(text: str) -> int:
    """Extract the last reported free memory (KiB) from FUZIX `free` output."""
    matches = re.findall(r"Mem:\s*\d+\s+\d+\s+(\d+)", text)
    if not matches:
        # Fallback for FUZIX `free` tabular format (total used free)
        matches = re.findall(r"(?m)^\s*\d+\s+\d+\s+(\d+)\b", text)
    assert matches, f"Could not parse free KiB from:\n{text}"
    return int(matches[-1])


def test_tty5_absent_lcd_and_irq4b_drain(tmp_path: Path) -> None:
    """Without an RP2040 LCD attached, probe NACKs cleanly ($A4EE=0) and
    pre-existing CH9350 bytes / heartbeats are drained with zero IRQ storm."""
    img = tmp_path / "fuzix_sd.img"
    shutil.copy2(FUZIX_SD_IMAGE, img)
    bus, cpu, via, kbd, _, con, _ = _setup_system(img, attach_lcd=False)

    # Inject stale CH9350 bytes before boot to verify IRQ4B drain across handoff
    kbd.send_heartbeat(0xAF)
    kbd.send_text("Z")

    assert _step_until(cpu, via, lambda: "login: " in con.full_text()), con.full_text()
    out = con.full_text()
    assert "Console: /dev/tty5" not in out, out
    assert bus.ram[0x00A4EE] == 0x00, f"Expected DISP_EN=0, got {bus.ram[0x00A4EE]:#x}"
    assert not kbd.irq_active, "CH9350 IRQ4B remained asserted after boot"

    # Heartbeats while tty5 is unspawned must drain cleanly without waking tty5
    kbd.send_heartbeat(0xAF)
    con.send_keys("root\r")
    assert _step_until(cpu, via, lambda: "# " in con.full_text()), con.full_text()
    assert not kbd.irq_active, "CH9350 heartbeat left IRQ4B asserted"


def test_tty5_lazy_spawn_concurrent_io_rtc_and_bank_reclaim(tmp_path: Path) -> None:
    """Verify boot-time tee to RP2040 LCD, lazy SIGUSR1 spawn on first CH9350 key,
    concurrent tty1+tty5 sessions, atomic UART B RTC coexistence, bank reclamation
    on Ctrl-D logout, and re-wake on a second keypress."""
    img = tmp_path / "fuzix_sd.img"
    shutil.copy2(FUZIX_SD_IMAGE, img)
    bus, cpu, via, kbd, _, con, disp = _setup_system(img, attach_lcd=True)
    assert disp is not None

    # 1. Cold boot with RP2040 LCD attached: probe ACKs, DISP_EN=1, boot tee works
    assert _step_until(cpu, via, lambda: "login: " in con.full_text()), con.full_text()
    assert bus.ram[0x00A4EE] == 0x01, f"Expected DISP_EN=1, got {bus.ram[0x00A4EE]:#x}"
    assert "Console: /dev/tty5" in con.full_text(), con.full_text()
    assert disp.clear_count >= 1
    lcd_boot = disp.text(strip_ff=True)
    assert "Console: /dev/tty5" in lcd_boot, lcd_boot
    assert "login: " not in lcd_boot, "tty5 getty should not spawn before first keypress"

    # 2. Log into tty1 as root and record baseline free RAM (tty5 unspawned)
    con.send_keys("root\r")
    assert _step_until(cpu, via, lambda: "# " in con.full_text()), con.full_text()
    mark1 = len(con.full_text())
    con.send_keys("free; echo M''ARK_IDLE\r")
    assert _step_until(cpu, via, lambda: "MARK_IDLE" in con.full_text()[mark1:]), con.full_text()
    free_idle = _parse_free_kib(con.full_text()[mark1:])

    # 3. First CH9350 keypress wakes /dev/tty5 lazily via SIGUSR1
    kbd.send_text("\r")
    assert _step_until(cpu, via, lambda: "login: " in disp.text()), disp.text()

    # 4. Log in on tty5 as `neo` using State 0 + State 2 frames, run id & RTC date
    lcd_mark = len(disp.text())
    kbd.send_heartbeat(0xAF)
    kbd.send_text("neo\r", state0_mode=True)
    assert _step_until(cpu, via, lambda: "$ " in disp.text()[lcd_mark:]), disp.text()[lcd_mark:]

    # Concurrent tty1 command + tty5 command (also tests UART B LCD + DS3231M RTC locking)
    t1_mark = len(con.full_text())
    lcd_mark = len(disp.text())
    con.send_keys("free; echo T''TY1_ALIVE\r")
    kbd.send_text("id; date; echo T''TY5_OK\r")
    assert _step_until(
        cpu,
        via,
        lambda: "TTY1_ALIVE" in con.full_text()[t1_mark:]
        and "TTY5_OK" in disp.text()[lcd_mark:],
    ), f"TTY1:\n{con.full_text()[t1_mark:]}\nLCD:\n{disp.text()[lcd_mark:]}"

    t1_chunk = con.full_text()[t1_mark:]
    lcd_chunk = disp.text()[lcd_mark:]
    assert "uid=100(neo)" in lcd_chunk, lcd_chunk
    assert "TTY5_OK" not in t1_chunk, "tty5 output leaked onto tty1"
    assert "TTY1_ALIVE" not in lcd_chunk, "tty1 output leaked onto tty5"

    free_active = _parse_free_kib(t1_chunk)
    assert free_active <= free_idle - 60, (
        f"Expected active tty5 to consume >=60 KiB (MAP_SIZE=0xF000; idle={free_idle}, active={free_active})"
    )

    # 5. Logout on tty5 via Ctrl-D (HID 0x07 + Left Ctrl 0x01) -> bank reclaimed
    kbd.send_hid_report(0x01, [0x07])
    kbd.send_hid_report(0x00, [])
    # Let init reap the exited tty5 shell before checking free RAM on tty1
    _step_until(cpu, via, lambda: False, max_steps=1_500_000)

    t1_mark = len(con.full_text())
    con.send_keys("free; echo M''ARK_RECLAIMED\r")
    assert _step_until(
        cpu, via, lambda: "MARK_RECLAIMED" in con.full_text()[t1_mark:]
    ), con.full_text()[t1_mark:]
    free_after = _parse_free_kib(con.full_text()[t1_mark:])
    assert free_after >= free_idle, (
        f"Expected tty5 bank to be reclaimed (idle={free_idle}, active={free_active}, after={free_after})"
    )

    # 6. Verify a second keypress re-wakes /dev/tty5 cleanly
    lcd_mark = len(disp.text())
    kbd.send_text("\r")
    assert _step_until(
        cpu, via, lambda: "login: " in disp.text()[lcd_mark:]
    ), disp.text()[lcd_mark:]


def test_tty5_reboot_to_monitor_drains_irq4b_and_recovers_kbd(tmp_path: Path) -> None:
    """Rebooting from FUZIX back to Monitor drains pending CH9350 bytes in
    _b0_hard_reset and leaves Monitor's shared $A500 keyboard driver healthy."""
    img = tmp_path / "fuzix_sd.img"
    shutil.copy2(FUZIX_SD_IMAGE, img)
    bus, cpu, via, kbd, _, con, disp = _setup_system(img, attach_lcd=True)
    assert disp is not None

    assert _step_until(cpu, via, lambda: "login: " in con.full_text()), con.full_text()
    con.send_keys("root\r")
    assert _step_until(cpu, via, lambda: "# " in con.full_text()), con.full_text()

    # Queue reboot; once _b0_hard_reset switches back to E=1, send ESC for Monitor escape hatch
    t1_mark = len(con.full_text())
    con.send_keys("reboot -f\r")

    entered_emu = False
    drained_ok = False
    for step in range(15_000_000):
        cycles = cpu.step()
        via.tick(cycles if cycles > 0 else 4)
        if not entered_emu and cpu.e:
            entered_emu = True
            drained_ok = not kbd.irq_active
            con.send_keys("\x1b")
        if (step & 0x3FF) == 0 and entered_emu and "<" in con.full_text()[t1_mark:]:
            break

    assert entered_emu, "CPU never entered 6502 emulation reset on reboot"
    assert drained_ok, "CH9350 IRQ4B was still active after _b0_hard_reset"
    assert "<" in con.full_text()[t1_mark:], con.full_text()[t1_mark:]

    # Verify Monitor's CH9350 keyboard driver works immediately after FUZIX reboot
    mon_mark = len(con.full_text())
    kbd.send_text("R")
    assert _step_until(
        cpu, via, lambda: "PB:****" in con.full_text()[mon_mark:], max_steps=2_000_000
    ), con.full_text()[mon_mark:]


def test_tty5_hardware_timing_1byte_cpld_and_uartb_fifo(tmp_path: Path) -> None:
    """Cycle-accurate Rev B hardware timing verification (4 MHz PHI2):
    - Models the real 1-byte CPLD CH9350 latch ($00:A080) receiving bytes at
      115,200 bps (347 CPU cycles/byte), flagging any byte overrun.
    - Models the real 64-byte XR68M752 Channel B TX FIFO draining at 115,200 bps
      (347 CPU cycles/byte) with authentic THRE (bit 5 = 1 only when FIFO empty),
      flagging any TX FIFO overflow or SC18IM704 frame corruption.
    """
    from collections import deque
    from aim65_neo_sim.hal.neo.ch9350_kbd import _CHAR_TO_HID, build_state2_frame

    BYTE_CYCLES = 347  # 10 bits / 115,200 bps * 4.000 MHz = 347.2 cycles/byte

    img = tmp_path / "fuzix_sd.img"
    shutil.copy2(FUZIX_SD_IMAGE, img)
    bus, cpu, via, kbd, uart_dev, con, disp = _setup_system(img, attach_lcd=True)
    assert disp is not None

    # Boot to login prompt first, then engage cycle-accurate timing wrappers
    assert _step_until(cpu, via, lambda: "login: " in con.full_text()), con.full_text()
    con.send_keys("root\r")
    assert _step_until(cpu, via, lambda: "# " in con.full_text()), con.full_text()

    # --- 1. Cycle-accurate 1-byte CPLD CH9350 latch wrapper ---
    wire_q: deque[int] = deque()
    cpld_overruns = 0
    kbd_wire_accum = 0
    irq_assert_cycle = -1
    max_irq_latency = 0
    total_cycles = 0

    orig_kbd_read = kbd.read

    def timed_kbd_read(addr: int) -> int:
        nonlocal irq_assert_cycle, max_irq_latency
        if irq_assert_cycle >= 0:
            lat = total_cycles - irq_assert_cycle
            if lat > max_irq_latency:
                max_irq_latency = lat
            irq_assert_cycle = -1
        return orig_kbd_read(addr)

    kbd.read = timed_kbd_read  # type: ignore[method-assign]

    def enqueue_wire_text(text: str) -> None:
        for ch in text:
            if ch in _CHAR_TO_HID:
                usage, shifted = _CHAR_TO_HID[ch]
                mods = 0x02 if shifted else 0x00
                wire_q.extend(build_state2_frame(mods, [usage]))
                wire_q.extend(build_state2_frame(0x00, []))

    # --- 2. Cycle-accurate 64-byte XR68M752 Channel B TX FIFO wrapper ---
    tx_b_fifo: deque[int] = deque()
    tx_b_overruns = 0
    tx_b_accum = 0
    max_tx_b_depth = 0
    orig_uart_read = uart_dev.read
    orig_uart_write = uart_dev.write

    def timed_uart_read(addr: int) -> int:
        val = orig_uart_read(addr)
        if (addr & 0xFFFF) == 0xA90D:
            # Authentic XR68M752 LSR: THRE (bit 5) & TEMT (bit 6) are 0 while TX FIFO non-empty
            if tx_b_fifo:
                val &= ~0x60
        return val

    def timed_uart_write(addr: int, value: int) -> None:
        nonlocal tx_b_overruns, max_tx_b_depth
        if (addr & 0xFFFF) == 0xA908 and (getattr(uart_dev.chan_b, 'lcr', 0x03) & 0x80) == 0:
            if len(tx_b_fifo) >= 64:
                tx_b_overruns += 1
            else:
                tx_b_fifo.append(value & 0xFF)
                if len(tx_b_fifo) > max_tx_b_depth:
                    max_tx_b_depth = len(tx_b_fifo)
            return
        orig_uart_write(addr, value)

    uart_dev.read = timed_uart_read    # type: ignore[method-assign]
    uart_dev.write = timed_uart_write  # type: ignore[method-assign]

    def step_timed_until(pred, max_steps: int = 25_000_000) -> bool:
        nonlocal total_cycles, kbd_wire_accum, tx_b_accum, cpld_overruns, irq_assert_cycle
        for step in range(max_steps):
            cycles = cpu.step()
            c = cycles if cycles > 0 else 4
            total_cycles += c
            via.tick(c)

            # Clock CH9350 115,200 bps wire into 1-byte CPLD latch
            if wire_q:
                kbd_wire_accum += c
                if kbd_wire_accum >= BYTE_CYCLES:
                    kbd_wire_accum -= BYTE_CYCLES
                    nxt_byte = wire_q.popleft()
                    if kbd.irq_active:
                        cpld_overruns += 1
                        # True 1-byte CPLD latch: overwrite unread register instead of queuing
                        kbd._uart_rx.clear()
                    kbd._uart_rx.append(nxt_byte)
                    irq_assert_cycle = total_cycles

            # Clock XR68M752 Channel B 64-byte TX FIFO at 115,200 bps into SC18IM704
            if tx_b_fifo:
                tx_b_accum += c
                if tx_b_accum >= BYTE_CYCLES:
                    tx_b_accum -= BYTE_CYCLES
                    orig_uart_write(0xA908, tx_b_fifo.popleft())

            if (step & 0x3FF) == 0 and pred():
                return True
        return pred()

    # Wake /dev/tty5 on real 115,200 bps timed wire
    enqueue_wire_text("\r")
    assert step_timed_until(lambda: "login: " in disp.text()), disp.text()

    # Log in as neo & run a multi-command burst interleaving LCD bursts + DS3231M RTC (`date`)
    lcd_mark = len(disp.text())
    enqueue_wire_text("neo\r")
    assert step_timed_until(lambda: "$ " in disp.text()[lcd_mark:]), disp.text()[lcd_mark:]

    t1_mark = len(con.full_text())
    lcd_mark = len(disp.text())
    # Simultaneous heavy output on tty1 + long timed keystroke burst + RTC read on tty5
    con.send_keys("ls /bin; echo T''1_TIMED\r")
    enqueue_wire_text("id; date; echo H''W_TIMING_OK_0123456789\r")
    assert step_timed_until(
        lambda: "T1_TIMED" in con.full_text()[t1_mark:]
        and "HW_TIMING_OK_0123456789" in disp.text()[lcd_mark:]
    ), f"LCD:\n{disp.text()[lcd_mark:]}\noverruns={cpld_overruns}, tx_b_overruns={tx_b_overruns}"

    # Verify zero hardware overruns and sane FIFO depth
    assert cpld_overruns == 0, (
        f"1-byte CH9350 CPLD latch overran {cpld_overruns} time(s) at 115,200 bps "
        f"(max IRQ latency={max_irq_latency} cycles)"
    )
    assert tx_b_overruns == 0, f"XR68M752 Ch B 64B TX FIFO overran {tx_b_overruns} time(s)"
    assert 0 < max_tx_b_depth <= 64, f'Unexpected TX B FIFO peak depth: {max_tx_b_depth}'
    assert 0 < max_irq_latency < BYTE_CYCLES, (
        f'CH9350 IRQ latency {max_irq_latency} cycles ({max_irq_latency/4.0:.1f} us) '
        f'exceeded 115,200 bps byte period ({BYTE_CYCLES} cycles / 86.8 us)'
    )
    print(f'[HW-TIMING] max_irq_latency={max_irq_latency} cycles ({max_irq_latency/4.0:.1f} us), '
          f'max_tx_b_depth={max_tx_b_depth}/64, cpld_overruns={cpld_overruns}')
    assert "uid=100(neo)" in disp.text()[lcd_mark:]


def test_tty5_dual_bootdev_input_from_ch9350_and_lcd_tee(tmp_path: Path) -> None:
    """When booting without an auto-boot CMDLINE (stopping at `bootdev:`),
    the prompt is teed to the RP2040 LCD and typing `hda1\r` on the CH9350
    USB keyboard alone (zero UART A input) mounts root and starts /init
    without prematurely activating /dev/tty5."""
    from test_fuzix_boot import (
        BANNER_TEXT,
        _build_init_binary,
        _create_rootfs_sd_image,
        _ensure_fuzix_hex,
        _load_intel_hex,
        _lookup_syscalls,
    )

    hex_path = _ensure_fuzix_hex()
    syscalls = _lookup_syscalls()
    init_bin = _build_init_binary(syscalls, (BANNER_TEXT + "\r\n").encode("ascii"))
    sd_img = tmp_path / "fuzix_bootdev.img"
    _create_rootfs_sd_image(sd_img, init_bin)

    bus = MemoryBus(system="neo")
    con = MemoryConsoleAdapter()
    devs = setup_neo(bus, sd_image=str(sd_img), console=con)
    via = devs["via"]
    kbd = devs["kbd"]
    uart = next(d for d in devs.values() if hasattr(d, "attach_rp2040_display"))
    disp = uart.attach_rp2040_display()

    _load_intel_hex(hex_path, bus)
    cpu = CPU65C816(bus)
    bus.set_cpu(cpu)
    cpu.irq_check = lambda: bool(via.irq_active or kbd.irq_active)
    cpu.reset()
    cpu.pc = bus.ram[0xFFFC] | (bus.ram[0xFFFD] << 8)

    # 1. Run until `bootdev:` appears on BOTH UART A and the RP2040 LCD tee
    assert _step_until(
        cpu, via,
        lambda: "bootdev:" in con.full_text() and "bootdev:" in disp.text(),
        max_steps=2_000_000,
    ), f"UART:\n{con.full_text()}\nLCD:\n{disp.text()}"

    # 2. Answer `bootdev:` strictly from the CH9350 USB keyboard (UART A idle)
    kbd.send_text("hda1\r")
    assert _step_until(
        cpu, via,
        lambda: BANNER_TEXT in con.full_text() or cpu.halted,
        max_steps=2_000_000,
    ), f"UART:\n{con.full_text()}\nLCD:\n{disp.text()}"

    out_uart = con.full_text()
    out_lcd = disp.text(strip_ff=True)
    assert "Mounting root fs (root_dev=1, ro): OK" in out_uart, out_uart
    assert "Mounting root fs (root_dev=1, ro): OK" in out_lcd, out_lcd
    assert BANNER_TEXT in out_uart, out_uart
    assert not kbd.irq_active, "CH9350 IRQ4B remained asserted after bootdev input"
