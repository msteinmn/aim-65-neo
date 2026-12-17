"""End-to-end verification of Flash Bank $27 FUZIX auto-boot, dual-boot SD, CRC16, formatters, and SD> FUZIX."""

from __future__ import annotations

from pathlib import Path
import shutil
import struct
import sys
import pytest

from aim65_neo_sim.cpu.cpu_65c816 import CPU65C816
from aim65_neo_sim.hal.neo import setup_neo
from aim65_neo_sim.hal.neo.uart_xr68m752 import MemoryConsoleAdapter
from aim65_neo_sim.memory import MemoryBus

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "tools"))
from build_dual_sd import build_dual_image

ROM_DIR = REPO_ROOT / "build" / "rom"
OS_SD_IMAGE = REPO_ROOT / "build" / "os_sd.img"
FUZIX_SD_IMAGE = REPO_ROOT / "build" / "fuzix_sd.img"
FUZIX_ROM = ROM_DIR / "Fuzix_ROM.raw"


def _run_cold_boot(
    sd_image: Path | None,
    *,
    preload_key: str = "",
    corrupt_bank27_offset: int | None = None,
    mon_script: list[tuple[str, str]] | None = None,
    cmds: list[str] | None = None,
    max_steps: int = 8_000_000,
) -> str:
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
            data = bytearray(p.read_bytes())
            if fname == "Fuzix_ROM.raw" and corrupt_bank27_offset is not None:
                data[corrupt_bank27_offset] ^= 0xFF
            bus.load_binary(bytes(data), addr)

    console = MemoryConsoleAdapter()
    devs = setup_neo(bus, sd_image=str(sd_image) if sd_image else None, console=console)
    via = devs["via"]
    kbd = devs.get("kbd")

    cpu = CPU65C816(bus)
    bus.set_cpu(cpu)
    cpu.irq_check = lambda: bool(via.irq_active or (kbd is not None and kbd.irq_active))
    cpu.reset()

    if preload_key:
        console.send_keys(preload_key)

    mon_idx = 0
    mon_pos = 0
    mon_script = mon_script or []
    cmd_idx = 0
    sent_login = False
    cmds = cmds or []

    cpu_step = cpu.step
    via_tick = via.tick
    full_text = console.full_text
    for step in range(max_steps):
        cycles = cpu_step()
        via_tick(cycles if cycles > 0 else 4)
        if step & 0x1FF:
            continue
        out = full_text()

        if mon_idx < len(mon_script):
            wait_for, send_txt = mon_script[mon_idx]
            idx = out.find(wait_for, mon_pos)
            if idx != -1:
                mon_pos = idx + len(wait_for)
                if send_txt:
                    console.send_keys(send_txt)
                mon_idx += 1
            continue

        if not cmds:
            if not mon_script:
                if "<" in out and "ROCKWELL AIM 65" in out:
                    break
            else:
                break
        else:
            if not sent_login and "login: " in out:
                console.send_keys("root\r")
                sent_login = True
            if cmd_idx < len(cmds) and out.count("# ") > cmd_idx:
                console.send_keys(cmds[cmd_idx])
                cmd_idx += 1
            if cmd_idx == len(cmds) and out.count("# ") > len(cmds):
                break
        if cpu.halted:
            break
    return console.full_text()


def _assert_dual_p2_preserved(img_path: Path, orig_p2_entry: bytes, expected_p1_flag: int) -> None:
    data = img_path.read_bytes()
    assert data[0x1CE:0x1DE] == orig_p2_entry, "MBR Partition 2 entry was altered by formatter"
    p2_start_lba = struct.unpack_from("<I", orig_p2_entry, 8)[0]
    p1_flag, _, _, _, p1_type, _, _, _, p1_start, p1_secs = struct.unpack_from("<BBBBBBBBII", data, 0x1BE)
    assert p1_flag == expected_p1_flag, f"Partition 1 active flag mismatch: 0x{p1_flag:02X}"
    assert p1_type == 0x06, f"Unexpected Partition 1 type: 0x{p1_type:02X}"
    assert p1_start == 2048, f"Unexpected Partition 1 start LBA: {p1_start}"
    assert p1_start + p1_secs <= p2_start_lba, (
        f"Partition 1 ({p1_start}+{p1_secs}) overlaps Partition 2 ({p2_start_lba})"
    )
    sb_magic = struct.unpack_from("<H", data, (p2_start_lba + 1) * 512)[0]
    assert sb_magic == 0x31C6, f"FUZIX superblock corrupted: 0x{sb_magic:04X}"


@pytest.mark.skipif(not FUZIX_ROM.is_file(), reason="build/rom/Fuzix_ROM.raw not built")
def test_flash_boot_falls_back_to_monitor_without_sd() -> None:
    out = _run_cold_boot(None, max_steps=1_000_000)
    assert "ROCKWELL AIM 65" in out and "<" in out, out


@pytest.mark.skipif(
    not (FUZIX_ROM.is_file() and OS_SD_IMAGE.is_file()),
    reason="Requires build/rom/Fuzix_ROM.raw and build/os_sd.img",
)
def test_flash_boot_falls_back_to_monitor_with_fat_sd(tmp_path: Path) -> None:
    fat_copy = tmp_path / "os_sd.img"
    shutil.copy2(OS_SD_IMAGE, fat_copy)
    out = _run_cold_boot(fat_copy, max_steps=2_000_000)
    assert "ROCKWELL AIM 65" in out and "<" in out, out


@pytest.mark.skipif(
    not (FUZIX_ROM.is_file() and FUZIX_SD_IMAGE.is_file()),
    reason="Requires build/rom/Fuzix_ROM.raw and build/fuzix_sd.img",
)
def test_flash_boot_escape_hatch_stays_in_monitor(tmp_path: Path) -> None:
    fz_copy = tmp_path / "fuzix_sd.img"
    shutil.copy2(FUZIX_SD_IMAGE, fz_copy)
    out = _run_cold_boot(fz_copy, preload_key="\x1b", max_steps=1_000_000)
    assert "ROCKWELL AIM 65" in out and "<" in out, out


@pytest.mark.skipif(
    not (FUZIX_ROM.is_file() and FUZIX_SD_IMAGE.is_file()),
    reason="Requires build/rom/Fuzix_ROM.raw and build/fuzix_sd.img",
)
def test_flash_boot_corrupt_crc_falls_back_to_monitor(tmp_path: Path) -> None:
    fz_copy = tmp_path / "fuzix_sd.img"
    shutil.copy2(FUZIX_SD_IMAGE, fz_copy)
    out = _run_cold_boot(fz_copy, corrupt_bank27_offset=0x0100, max_steps=5_000_000)
    assert "ROCKWELL AIM 65" in out and "<" in out, out
    assert "FUZIX version" not in out, out


@pytest.mark.skipif(
    not (FUZIX_ROM.is_file() and FUZIX_SD_IMAGE.is_file()),
    reason="Requires build/rom/Fuzix_ROM.raw and build/fuzix_sd.img",
)
def test_flash_boot_unpacks_bank27_and_mounts_root_automatically(tmp_path: Path) -> None:
    fz_copy = tmp_path / "fuzix_sd.img"
    shutil.copy2(FUZIX_SD_IMAGE, fz_copy)
    out = _run_cold_boot(fz_copy, cmds=["uname -a\r"], max_steps=25_000_000)
    assert "bootdev:" not in out, out
    assert "Mounting root fs (root_dev=1, ro): OK" in out, out
    assert "AIM-65 NEO FUZIX userland init" in out, out
    assert "Fuzix 0.5 0 neo" in out, out


@pytest.mark.skipif(
    not (FUZIX_ROM.is_file() and OS_SD_IMAGE.is_file() and FUZIX_SD_IMAGE.is_file()),
    reason="Requires Fuzix_ROM.raw, os_sd.img, and fuzix_sd.img",
)
def test_dual_sd_fuzix_active_auto_boots_hda2(tmp_path: Path) -> None:
    dual = tmp_path / "dual_fuzix.img"
    build_dual_image(OS_SD_IMAGE, FUZIX_SD_IMAGE, dual, active="fuzix")
    out = _run_cold_boot(
        dual,
        cmds=["uname -a\r", "cat /etc/mtab\r"],
        max_steps=30_000_000,
    )
    assert "bootdev:" not in out, out
    assert "Mounting root fs (root_dev=2, ro): OK" in out, out
    assert "Fuzix 0.5 0 neo" in out, out
    assert "/dev/hda2 / fuzix rw 0 0" in out, out


@pytest.mark.skipif(
    not (FUZIX_ROM.is_file() and OS_SD_IMAGE.is_file() and FUZIX_SD_IMAGE.is_file()),
    reason="Requires Fuzix_ROM.raw, os_sd.img, and fuzix_sd.img",
)
def test_dual_sd_fat_active_boots_monitor_and_sddos_fuzix_launches_hda2(tmp_path: Path) -> None:
    dual = tmp_path / "dual_fat.img"
    build_dual_image(OS_SD_IMAGE, FUZIX_SD_IMAGE, dual, active="fat")
    out = _run_cold_boot(
        dual,
        mon_script=[
            ("<", ">"),
            ("SD> ", "FUZIX\r"),
        ],
        cmds=["uname -a\r", "touch /tmp/rw_ok && ls /tmp/rw_ok\r"],
        max_steps=35_000_000,
    )
    assert "ROCKWELL AIM 65" in out, out
    assert "SD> " in out, out
    assert "Mounting root fs (root_dev=2, ro): OK" in out, out
    assert "Fuzix 0.5 0 neo" in out, out
    assert "/tmp/rw_ok" in out, out


@pytest.mark.skipif(
    not (FUZIX_ROM.is_file() and OS_SD_IMAGE.is_file() and FUZIX_SD_IMAGE.is_file()),
    reason="Requires Fuzix_ROM.raw, os_sd.img, and fuzix_sd.img",
)
@pytest.mark.slow
def test_dual_sd_init_preserves_fuzix_and_allows_fat_rw(tmp_path: Path) -> None:
    dual = tmp_path / "dual_init.img"
    build_dual_image(OS_SD_IMAGE, FUZIX_SD_IMAGE, dual, active="fat")
    orig_p2_entry = dual.read_bytes()[0x1CE:0x1DE]

    # Reformat FAT16 Partition 1 via SD> INIT, exercise FAT16 R/W, then boot FUZIX hda2
    out = _run_cold_boot(
        dual,
        mon_script=[
            ("<", ">"),
            ("SD> ", "INIT\r"),
            ("ERASE ALL? ", "Y"),
            ("SD> ", "MKDIR INITOK\r"),
            ("SD> ", "LS\r"),
            ("INITOK", ""),
            ("SD> ", "CD INITOK\r"),
            ("SD> ", "PWD\r"),
            ("/INITOK", ""),
            ("SD> ", "CD /\r"),
            ("SD> ", "RMDIR INITOK\r"),
            ("SD> ", "FUZIX\r"),
        ],
        cmds=["uname -a\r"],
        max_steps=45_000_000,
    )
    assert "READY" in out, out
    assert "INITOK" in out and "/INITOK" in out, out
    assert "Mounting root fs (root_dev=2, ro): OK" in out, out
    assert "Fuzix 0.5 0 neo" in out, out
    _assert_dual_p2_preserved(dual, orig_p2_entry, expected_p1_flag=0x80)


@pytest.mark.skipif(
    not (FUZIX_ROM.is_file() and OS_SD_IMAGE.is_file() and FUZIX_SD_IMAGE.is_file()),
    reason="Requires Fuzix_ROM.raw, os_sd.img, and fuzix_sd.img",
)
@pytest.mark.slow
def test_dual_sd_monitor8_format_preserves_fuzix_and_allows_fat_rw(tmp_path: Path) -> None:
    dual = tmp_path / "dual_mon8.img"
    build_dual_image(OS_SD_IMAGE, FUZIX_SD_IMAGE, dual, active="fat")
    orig_p2_entry = dual.read_bytes()[0x1CE:0x1DE]

    # Reformat FAT16 Partition 1 via Monitor '8', exercise FAT16 R/W, then boot explicit FUZIX 2
    out = _run_cold_boot(
        dual,
        mon_script=[
            ("<", "8"),
            ("ERASE ALL? ", "Y"),
            ("READY", ""),
            ("<", ">"),
            ("SD> ", "MKDIR MON8OK\r"),
            ("SD> ", "LS\r"),
            ("MON8OK", ""),
            ("SD> ", "CD MON8OK\r"),
            ("SD> ", "PWD\r"),
            ("/MON8OK", ""),
            ("SD> ", "CD /\r"),
            ("SD> ", "RMDIR MON8OK\r"),
            ("SD> ", "FUZIX 2\r"),
        ],
        cmds=["uname -a\r", "cat /etc/mtab\r"],
        max_steps=45_000_000,
    )
    assert "READY" in out, out
    assert "MON8OK" in out and "/MON8OK" in out, out
    assert "Mounting root fs (root_dev=2, ro): OK" in out, out
    assert "/dev/hda2 / fuzix rw 0 0" in out, out
    _assert_dual_p2_preserved(dual, orig_p2_entry, expected_p1_flag=0x80)


@pytest.mark.skipif(
    not (FUZIX_ROM.is_file() and OS_SD_IMAGE.is_file() and FUZIX_SD_IMAGE.is_file()),
    reason="Requires Fuzix_ROM.raw, os_sd.img, and fuzix_sd.img",
)
@pytest.mark.slow
def test_dual_sd_fuzix_rw_persists_across_reboot_and_preserves_fat16(tmp_path: Path) -> None:
    dual = tmp_path / "dual_rw.img"
    build_dual_image(OS_SD_IMAGE, FUZIX_SD_IMAGE, dual, active="fuzix")

    # Snapshot FAT16 Partition 1 bytes before any FUZIX read/write activity
    raw_before = dual.read_bytes()
    p1_start, p1_secs = struct.unpack_from("<II", raw_before, 0x1BE + 8)
    fat_before = raw_before[p1_start * 512 : (p1_start + p1_secs) * 512]

    # Boot 1: Create dir, write + append + copy + delete files on hda2, sync
    out1 = _run_cold_boot(
        dual,
        cmds=[
            "mkdir /tmp/rwtest\r",
            "echo HELLO_HDA2 > /tmp/rwtest/f1\r",
            "echo LINE_TWO >> /tmp/rwtest/f1\r",
            "cp /tmp/rwtest/f1 /tmp/rwtest/f2\r",
            "rm /tmp/rwtest/f2\r",
            "cat /tmp/rwtest/f1\r",
            "ls /tmp/rwtest\r",
            "sync\r",
        ],
        max_steps=45_000_000,
    )
    assert "Mounting root fs (root_dev=2, ro): OK" in out1, out1
    assert "HELLO_HDA2" in out1 and "LINE_TWO" in out1, out1

    # Boot 2: Cold-boot again and confirm FUZIX files persisted on hda2
    out2 = _run_cold_boot(
        dual,
        cmds=[
            "cat /tmp/rwtest/f1\r",
            "ls /tmp/rwtest\r",
            "cat /etc/mtab\r",
        ],
        max_steps=35_000_000,
    )
    assert "HELLO_HDA2" in out2 and "LINE_TWO" in out2, out2
    assert "/dev/hda2 / fuzix rw 0 0" in out2, out2

    # Confirm FAT16 Partition 1 is 100% bit-for-bit untouched by FUZIX R/W
    raw_after = dual.read_bytes()
    fat_after = raw_after[p1_start * 512 : (p1_start + p1_secs) * 512]
    assert fat_after == fat_before, "FUZIX hda2 writes modified FAT16 Partition 1"


@pytest.mark.skipif(
    not (FUZIX_ROM.is_file() and OS_SD_IMAGE.is_file() and FUZIX_SD_IMAGE.is_file()),
    reason="Requires Fuzix_ROM.raw, os_sd.img, and fuzix_sd.img",
)
@pytest.mark.slow
def test_dual_sd_fuzix_active_escape_hatch_accesses_sddos_and_reboots_fuzix(tmp_path: Path) -> None:
    dual = tmp_path / "dual_esc.img"
    build_dual_image(OS_SD_IMAGE, FUZIX_SD_IMAGE, dual, active="fuzix")
    out = _run_cold_boot(
        dual,
        preload_key="\x1b",
        mon_script=[
            ("<", ">"),
            ("SD> ", "LS\r"),
            ("MONITOR", ""),
            ("SD> ", "FUZIX\r"),
        ],
        cmds=["uname -a\r"],
        max_steps=40_000_000,
    )
    assert "ROCKWELL AIM 65" in out, out
    assert "BIN" in out and "MONITOR" in out, out
    assert "Mounting root fs (root_dev=2, ro): OK" in out, out
    assert "Fuzix 0.5 0 neo" in out, out


@pytest.mark.skipif(
    not (FUZIX_ROM.is_file() and OS_SD_IMAGE.is_file() and FUZIX_SD_IMAGE.is_file()),
    reason="Requires Fuzix_ROM.raw, os_sd.img, and fuzix_sd.img",
)
def test_sddos_fuzix_cmd_help_and_error_handling(tmp_path: Path) -> None:
    # 1. On FAT-only SD: HELP lists FUZIX, FUZIX and FUZIX 9 return SD ERR cleanly
    fat_copy = tmp_path / "os_only.img"
    shutil.copy2(OS_SD_IMAGE, fat_copy)
    out_fat = _run_cold_boot(
        fat_copy,
        mon_script=[
            ("<", ">"),
            ("SD> ", "HELP\r"),
            ("FUZIX", ""),
            ("SD> ", "FUZIX\r"),
            ("SD ERR", ""),
            ("SD> ", "FUZIX 9\r"),
            ("SD ERR", ""),
            ("SD> ", ""),
        ],
        max_steps=5_000_000,
    )
    assert "FUZIX" in out_fat, out_fat
    assert out_fat.count("SD ERR") >= 2, out_fat

    # 2. On dual-boot SD with corrupt Bank $27 CRC: SD> FUZIX returns SD ERR cleanly
    dual = tmp_path / "dual_badcrc.img"
    build_dual_image(OS_SD_IMAGE, FUZIX_SD_IMAGE, dual, active="fat")
    out_crc = _run_cold_boot(
        dual,
        corrupt_bank27_offset=0x0100,
        mon_script=[
            ("<", ">"),
            ("SD> ", "FUZIX\r"),
            ("SD ERR", ""),
            ("SD> ", ""),
        ],
        max_steps=6_000_000,
    )
    assert "SD ERR" in out_crc, out_crc
    assert "FUZIX version" not in out_crc, out_crc
