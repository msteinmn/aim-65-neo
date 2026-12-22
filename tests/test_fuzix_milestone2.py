"""End-to-end verification tests for FUZIX Item 2 (2 MiB / 31 banks, RTC, 16 MiB FS, toolkit, FAT16 & reboot)."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
import pytest

from aim65_neo_sim.cpu.cpu_65c816 import CPU65C816
from aim65_neo_sim.hal.neo import setup_neo
from aim65_neo_sim.hal.neo.uart_xr68m752 import MemoryConsoleAdapter
from aim65_neo_sim.memory import MemoryBus
from tests.test_fuzix_flash_boot import (
    FUZIX_SD_IMAGE,
    OS_SD_IMAGE,
    ROM_DIR,
    _run_cold_boot,
    build_dual_image,
)
from tests.test_fuzix_userland import _run_userland_session

MAX_BOOT_STEPS = 25_000_000


@pytest.mark.slow
def test_m2_31bank_concurrency_16mib_fs_and_toolkit(tmp_path: Path) -> None:
    """Verify >16 concurrent children (31-bank / 2 MiB SRAM), 16 MiB df, and interactive/filter/find/expr tools."""
    cmds = [
        "echo TERM=$TERM",
        "df /",
        "echo alpha > /tmp/m2_a && echo beta > /tmp/m2_b",
        "diff /tmp/m2_a /tmp/m2_b || true",
        "find /tmp -name 'm2_*' -type f",
        r"expr 6 \* 7 + 8",
        "clear && echo CLEAR_OK",
        "chmem /bin/expr && ls -l /bin/vi /bin/ue /bin/less",
        "for i in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18; do sleep 1 & done; wait; echo P19_OK",
    ]
    out = _run_userland_session(tmp_path, cmds, max_steps=65_000_000)
    assert "2048KiB total RAM, 1984KiB available to processes (31 processes max)" in out, out
    assert "TERM=vt100" in out, out
    assert "65021" in out or "32254" in out or "30433" in out, out
    assert "/tmp/m2_a" in out and "/tmp/m2_b" in out, out
    assert "50" in out, out
    assert "CLEAR_OK" in out, out
    assert "/bin/vi" in out and "/bin/ue" in out and "/bin/less" in out, out
    assert "P19_OK" in out, out


@pytest.mark.slow
def test_m2_ds3231m_rtc_sync_and_date(tmp_path: Path) -> None:
    """Verify DS3231M hardware RTC syncs kernel tod via /dev/rtc at boot with exact month/year."""
    expected_year = str(datetime.now().year)
    expected_month = datetime.now().strftime("%b")
    cmds = [
        "date",
        "touch /tmp/rtc_stamp && ls -l /tmp/rtc_stamp /dev/rtc /etc/termcap",
        "echo RTC_CHECK_OK",
    ]
    out = _run_userland_session(tmp_path, cmds, max_steps=MAX_BOOT_STEPS)
    assert "RTC_CHECK_OK" in out, out
    assert "1970" not in out, f"Unexpected 1970 timestamp in output: {out}"
    assert expected_year in out and expected_month in out, f"Expected {expected_month} {expected_year} in: {out}"
    assert "/dev/rtc" in out and "/etc/termcap" in out, out


@pytest.mark.slow
def test_m2_dual_sd_fat16_dos_bridge_and_reboot_to_monitor(tmp_path: Path) -> None:
    """Verify dosdir/dosread/doswrite/dosdel against FAT16 Partition 1 on dual-boot SD and reboot -f to Monitor."""
    if not OS_SD_IMAGE.is_file() or not FUZIX_SD_IMAGE.is_file() or not (ROM_DIR / "Fuzix_ROM.raw").is_file():
        pytest.skip("ROMs or SD images not built")

    dual_img = tmp_path / "dual_m2.img"
    build_dual_image(OS_SD_IMAGE, FUZIX_SD_IMAGE, dual_img, active="fuzix")

    out = _run_cold_boot(
        dual_img,
        cmds=[
            "dosdir A\r",
            "echo M2_FAT_BRIDGE > /tmp/m2fat.txt\r",
            "doswrite A M2FAT.TXT /tmp/m2fat.txt\r",
            "dosread A M2FAT.TXT\r",
            "dosdel A M2FAT.TXT && echo DOS_RW_OK\r",
        ],
        max_steps=45_000_000,
    )
    assert "MONITOR.S" in out or "BIN" in out, out
    assert "M2_FAT_BRIDGE" in out, out
    assert "DOS_RW_OK" in out, out

    # Boot FAT-active dual SD -> Monitor -> SD> FUZIX -> run 'reboot -f' -> verify cold reset back to Monitor
    dual_fat = tmp_path / "dual_fat_reboot.img"
    build_dual_image(OS_SD_IMAGE, FUZIX_SD_IMAGE, dual_fat, active="fat")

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

    console = MemoryConsoleAdapter()
    devs = setup_neo(bus, sd_image=str(dual_fat), console=console)
    via = devs["via"]
    kbd = devs.get("kbd")
    cpu = CPU65C816(bus)
    bus.set_cpu(cpu)
    cpu.irq_check = lambda: bool(via.irq_active or (kbd is not None and kbd.irq_active))
    cpu.reset()

    stage = 0
    reboot_pos = 0
    for step in range(35_000_000):
        cycles = cpu.step()
        via.tick(cycles if cycles > 0 else 4)
        if step & 0x1FF:
            continue
        txt = console.full_text()
        if stage == 0 and "<" in txt:
            console.send_keys(">")
            stage = 1
        elif stage == 1 and "SD> " in txt:
            console.send_keys("FUZIX\r")
            stage = 2
        elif stage == 2 and "login: " in txt:
            console.send_keys("root\r")
            stage = 21
        elif stage == 21 and "# " in txt:
            reboot_pos = len(txt)
            console.send_keys("reboot -f\r")
            stage = 3
        elif stage == 3 and len(txt) > reboot_pos:
            tail = txt[reboot_pos:]
            if "ROCKWELL AIM 65" in tail and "<" in tail:
                break

    tail = console.full_text()[reboot_pos:]
    assert "ROCKWELL AIM 65" in tail and "<" in tail, f"Expected Monitor banner after reboot -f, got: {tail!r}"
