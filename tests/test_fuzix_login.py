"""Multi-user login, /etc/passwd, UID/GID, and home directory verification."""

from __future__ import annotations

import shutil
from pathlib import Path

from aim65_neo_sim.cpu.cpu_65c816 import CPU65C816
from aim65_neo_sim.hal.neo import setup_neo
from aim65_neo_sim.hal.neo.uart_xr68m752 import MemoryConsoleAdapter
from aim65_neo_sim.memory import MemoryBus
from test_fuzix_flash_boot import FUZIX_SD_IMAGE, ROM_DIR


def _boot_and_drive(sd_image: Path, script: list[tuple[str, str]], max_steps: int = 35_000_000) -> str:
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
    via, kbd = devs["via"], devs.get("kbd")
    cpu = CPU65C816(bus)
    bus.set_cpu(cpu)
    cpu.irq_check = lambda: bool(via.irq_active or (kbd is not None and kbd.irq_active))
    cpu.reset()

    idx = 0
    seen_pos = 0
    for step in range(max_steps):
        cycles = cpu.step()
        via.tick(cycles if cycles > 0 else 4)
        if step & 0x3FF:
            continue
        out = con.full_text()
        if idx < len(script):
            expect, send = script[idx]
            pos = out.find(expect, seen_pos)
            if pos != -1:
                seen_pos = pos + len(expect)
                if send:
                    con.send_keys(send)
                idx += 1
        else:
            break
    return con.full_text()


def test_raw_login_root_and_neo_respawn(tmp_path: Path):
    img = tmp_path / "fuzix_sd.img"
    shutil.copy2(FUZIX_SD_IMAGE, img)
    out = _boot_and_drive(
        img,
        [
            ("login: ", "root\r"),
            ("# ", "id; pwd\r"),
            ("# ", "\x04"),
            ("login: ", "neo\r"),
            ("$ ", "id; pwd\r"),
            ("$ ", ""),
        ],
    )
    assert "uid=0(root)" in out, out
    assert "uid=100(neo)" in out, out
    assert "/home/neo" in out, out
