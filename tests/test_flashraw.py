import shutil
import struct
import pytest
from pathlib import Path
from conftest import AIM65TestHarness, DEFAULT_ROM_DIR

PROJECT_ROOT = Path(__file__).resolve().parent.parent
OS_SD_IMAGE = PROJECT_ROOT / "build" / "os_sd.img"


def _get_mem(aim65):
    for attr in ("mem", "memory", "bus"):
        if hasattr(aim65, attr):
            return getattr(aim65, attr)
    for sub in ("sim", "_sim", "machine"):
        obj = getattr(aim65, sub, None)
        if obj is not None:
            for attr in ("mem", "memory", "bus"):
                if hasattr(obj, attr):
                    return getattr(obj, attr)
    raise AttributeError("Cannot locate MemoryBus on AIM65TestHarness")


def _inject_fat16_root_file(img_path: Path, name83: str, data: bytes) -> None:
    """Write a small file (<= 1 cluster) into the root directory of a FAT16 image."""
    img = bytearray(img_path.read_bytes())
    bpb_lba = None
    for lba in range(0, 4096):
        sec = img[lba * 512:(lba + 1) * 512]
        if sec[54:62] == b"FAT16   ":
            bpb_lba = lba
            break
    assert bpb_lba is not None, "FAT16 BPB not found"

    sec = img[bpb_lba * 512:(bpb_lba + 1) * 512]
    bps = struct.unpack_from("<H", sec, 11)[0]
    spc = sec[13]
    rsvd = struct.unpack_from("<H", sec, 14)[0]
    nfats = sec[16]
    root_ents = struct.unpack_from("<H", sec, 17)[0]
    spf = struct.unpack_from("<H", sec, 22)[0]
    fat_start = bpb_lba + rsvd
    root_start = fat_start + nfats * spf
    root_secs = (root_ents * 32 + bps - 1) // bps
    data_start = root_start + root_secs
    clus_bytes = spc * bps
    assert len(data) <= clus_bytes, "Helper supports files up to 1 cluster"

    fat0_off = fat_start * bps
    free_clus = None
    for c in range(2, (spf * bps) // 2):
        val = struct.unpack_from("<H", img, fat0_off + c * 2)[0]
        if val == 0x0000:
            free_clus = c
            break
    assert free_clus is not None, "No free FAT16 cluster"

    for f in range(nfats):
        foff = (fat_start + f * spf) * bps + free_clus * 2
        struct.pack_into("<H", img, foff, 0xFFFF)

    data_lba = data_start + (free_clus - 2) * spc
    data_off = data_lba * bps
    img[data_off:data_off + clus_bytes] = data.ljust(clus_bytes, b"\x00")

    stem, _, ext = name83.upper().partition(".")
    raw_name = stem.ljust(8)[:8].encode("ascii") + ext.ljust(3)[:3].encode("ascii")

    ent_off = None
    for rsec in range(root_start, root_start + root_secs):
        base = rsec * bps
        for off in range(0, bps, 32):
            if img[base + off] in (0x00, 0xE5):
                ent_off = base + off
                break
        if ent_off is not None:
            break
    assert ent_off is not None, "Root directory full"

    entry = bytearray(32)
    entry[0:11] = raw_name
    entry[11] = 0x20
    struct.pack_into("<H", entry, 26, free_clus)
    struct.pack_into("<I", entry, 28, len(data))
    img[ent_off:ent_off + 32] = entry
    img_path.write_bytes(img)


def _make_raw_payload(base16: int, internal_n: int, external_n: int) -> bytes:
    """Build a small 65C816 .raw image with controlled internal vs external JSR targets."""
    buf = bytearray()
    for i in range(internal_n):
        target = (base16 + 0x20 + i * 2) & 0xFFFF
        buf.extend([0x20, target & 0xFF, (target >> 8) & 0xFF])  # JSR internal
    for i in range(external_n):
        target = (0xE000 + i * 3) & 0xFFFF
        buf.extend([0x20, target & 0xFF, (target >> 8) & 0xFF])  # JSR external
    buf.extend(b"\xEA" * 32)  # NOP padding
    buf.append(0x60)          # RTS
    return bytes(buf)


@pytest.mark.skipif(not OS_SD_IMAGE.exists(), reason="build/os_sd.img not built")
def test_flashraw_sst39vf040_protocol_and_readback(tmp_path):
    """Verify SST39VF040 SDP unlock, 4KB sector erase, byte program, DQ6 poll, relock, and readback."""
    sd_copy = tmp_path / "os_sd.img"
    shutil.copy2(str(OS_SD_IMAGE), str(sd_copy))

    target_addr = 0x260000
    payload = _make_raw_payload(base16=0x0000, internal_n=4, external_n=1)
    _inject_fat16_root_file(sd_copy, "TEST.RAW", payload)

    with AIM65TestHarness.from_rom_dir(str(DEFAULT_ROM_DIR), sd_image=str(sd_copy)) as aim65:
        mem = _get_mem(aim65)
        sec_off = target_addr - 0x200000
        # Pre-dirty target 4 KB sector so programming without erase would fail AND-check
        mem.flash[sec_off:sec_off + len(payload)] = b"\x00" * len(payload)
        mem.flash_chip.reset()

        aim65.boot()
        aim65.send(">")
        aim65.expect("SD>")

        aim65.send("FLASHRAW TEST.RAW 26:0000\r")
        aim65.expect("BURN TO FLASH (Y/N):", max_steps=20_000_000)
        aim65.send("Y")
        out = aim65.expect("SD>", max_steps=30_000_000)

        assert "VERIFY OK" in out, f"Expected VERIFY OK, got: {out!r}"
        assert mem.cpld.flash_wr_en is False, "CPLD flash_wr_en must be relocked after burn"

        chip = mem.flash_chip
        assert chip.protocol_errors == 0, f"SST39VF040 protocol errors: {chip.protocol_errors}"
        assert chip.sector_erases == 1, f"Expected 1 sector erase, got {chip.sector_erases}"
        assert chip.erased_sectors == [sec_off], f"Unexpected erased sectors: {chip.erased_sectors}"
        assert chip.bytes_programmed == sum(1 for b in payload if b != 0xFF)
        assert bytes(mem.flash[sec_off:sec_off + len(payload)]) == payload


@pytest.mark.skipif(not OS_SD_IMAGE.exists(), reason="build/os_sd.img not built")
def test_flashraw_warns_on_external_majority_and_aborts_safely(tmp_path):
    """Verify statistical JSR/JMP warning triggers on wrong load address and leaves Flash untouched on N."""
    sd_copy = tmp_path / "os_sd.img"
    shutil.copy2(str(OS_SD_IMAGE), str(sd_copy))

    payload = _make_raw_payload(base16=0x0000, internal_n=4, external_n=1)
    _inject_fat16_root_file(sd_copy, "WRONG.RAW", payload)

    with AIM65TestHarness.from_rom_dir(str(DEFAULT_ROM_DIR), sd_image=str(sd_copy)) as aim65:
        mem = _get_mem(aim65)
        mem.flash_chip.reset()

        aim65.boot()
        aim65.send(">")
        aim65.expect("SD>")

        aim65.send("FLASHRAW WRONG.RAW 26:8000\r")
        out_warn = aim65.expect("OVERRIDE & CONTINUE (Y/N):", max_steps=20_000_000)
        assert "WARN: MORE EXTERNAL" in out_warn
        aim65.send("N")
        out_abort = aim65.expect("SD>", max_steps=10_000_000)

        assert "ABORTED" in out_abort
        assert mem.flash_chip.sector_erases == 0
        assert mem.flash_chip.bytes_programmed == 0
        assert mem.cpld.flash_wr_en is False
