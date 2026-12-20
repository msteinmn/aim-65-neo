"""Verify setuid /bin/su, /bin/sudo, and /bin/reboot -f permissions and behavior."""

from __future__ import annotations

import shutil
from collections import deque
from pathlib import Path

from aim65_neo_sim.cpu.cpu_65c816 import CPU65C816
from aim65_neo_sim.hal.neo import setup_neo
from aim65_neo_sim.hal.neo.uart_xr68m752 import ConsoleAdapter
from aim65_neo_sim.memory import MemoryBus
from test_fuzix_flash_boot import FUZIX_SD_IMAGE, ROM_DIR


class _RawConsole(ConsoleAdapter):
    def __init__(self):
        self.tx = bytearray()
        self.rx = deque()

    def on_tx(self, value: int) -> None:
        self.tx.append(value & 0xFF)

    def poll_rx(self, rx_fifo: deque) -> None:
        maxlen = rx_fifo.maxlen or 64
        while self.rx and len(rx_fifo) < maxlen:
            rx_fifo.append(self.rx.popleft())

    def send(self, text: str) -> None:
        self.rx.extend(text.encode("ascii"))

    def text(self) -> str:
        return self.tx.decode("latin1", errors="replace")


def test_su_sudo_and_reboot(tmp_path: Path) -> None:
    img = tmp_path / "fuzix_su_sd.img"
    shutil.copy2(FUZIX_SD_IMAGE, img)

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

    con = _RawConsole()
    devs = setup_neo(bus, sd_image=str(img), console=con)
    via = devs["via"]
    kbd = devs["kbd"]
    cpu = CPU65C816(bus)
    bus.set_cpu(cpu)
    cpu.irq_check = lambda: bool(via.irq_active or kbd.irq_active)
    cpu.reset()

    def step_until(pred, max_steps: int = 25_000_000) -> bool:
        for step in range(max_steps):
            cycles = cpu.step()
            via.tick(cycles if cycles > 0 else 4)
            if (step & 0x3FF) == 0 and pred():
                return True
        return pred()

    # Boot to login prompt and log in as unprivileged user 'neo'
    assert step_until(lambda: "login: " in con.text()), con.text()
    con.send("neo\r")
    assert step_until(lambda: "$ " in con.text()), con.text()

    def run_cmd(cmd: str, marker: str, max_steps: int = 20_000_000) -> str:
        start = len(con.text())
        con.send(f'{cmd}; echo {marker[:2]}""{marker[2:]}\r')
        assert step_until(lambda: marker in con.text()[start:], max_steps=max_steps), (
            f"Timeout waiting for {marker} after `{cmd}`:\n{con.text()[start:]}"
        )
        return con.text()[start:]

    # 1. Verify setuid permissions on /bin/su and /bin/sudo
    out = run_cmd("ls -l /bin/su /bin/sudo", "LS_DONE")
    assert "-rwsr-xr-x" in out, out

    # 2. Verify unprivileged 'neo' cannot reboot
    out = run_cmd("reboot -f; echo RC=$?", "REB_DENIED")
    assert "RC=0" not in out, out

    # 3. Verify 'sudo whoami' elevates to root
    out = run_cmd("sudo whoami", "SUDO_DONE")
    assert "root" in out, out

    # 4. Verify 'su root' elevates to root shell, then 'reboot -f' resets to AIM-65 Monitor
    start = len(con.text())
    con.send("su root\r")
    assert step_until(lambda: "# " in con.text()[start:]), con.text()[start:]
    out = run_cmd("whoami", "SU_WHOAMI")
    assert "root" in out, out

    start = len(con.text())
    con.send("reboot -f\r")
    assert step_until(
        lambda: "FUZIX version 0.5" in con.text()[start:] and "login: " in con.text()[start:],
        max_steps=20_000_000,
    ), f"Expected clean FUZIX reboot back to login prompt after root reboot -f:\n{con.text()[start:]}"
