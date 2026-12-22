"""Tests for 32 MiB FUZIX superblock layout, multi-partition MBR/EBR, NMOUNTS=4, FAT16 bridge, and SD-Card Explorer."""
from __future__ import annotations

import importlib.util
import struct
from datetime import datetime, timezone
from pathlib import Path
import pytest

from tests.test_fuzix_flash_boot import (
    FUZIX_SD_IMAGE,
    OS_SD_IMAGE,
    ROM_DIR,
    _run_cold_boot,
    build_dual_image,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
EXPLORER_PATH = REPO_ROOT / "tools" / "SD-Card_explorer.py"
MK_SDCARD_PATH = REPO_ROOT / "fuzix" / "tools" / "mk_sdcard.py"
SECTOR = 512


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _make_minimal_fuzix_part(marker_name: str, marker_body: bytes, fsize: int = 64, isize: int = 4) -> bytes:
    """Create a minimal valid FUZIX blk512 filesystem containing /<marker_name>."""
    buf = bytearray(fsize * SECTOR)
    root_blk = isize
    file_blk = isize + 1
    free_blks = list(range(file_blk + 1, fsize))
    chain = [0] + free_blks[:49]

    # Superblock at block 1
    struct.pack_into("<HHHH", buf, SECTOR, 12742, isize, fsize, len(chain))
    for k, bno in enumerate(chain):
        struct.pack_into("<H", buf, SECTOR + 8 + 2 * k, bno)
    struct.pack_into("<h", buf, SECTOR + 108, 0)
    now = int(datetime(2026, 12, 22, 12, 0, 0, tzinfo=timezone.utc).timestamp())
    struct.pack_into("<BBI", buf, SECTOR + 210, 2, (now >> 32) & 0xFF, now & 0xFFFFFFFF)
    struct.pack_into("<HH", buf, SECTOR + 216, len(free_blks), (isize - 2) * 8 - 3)

    # Inode 1 (root dir) at block 2, slot 1
    ino1 = 2 * SECTOR + 64
    struct.pack_into("<HHHH4I", buf, ino1, 0o040755, 2, 0, 0, 96, now, now, now)
    struct.pack_into("<H", buf, ino1 + 24, root_blk)

    # Inode 2 (marker regular file) at block 2, slot 2
    ino2 = 2 * SECTOR + 128
    struct.pack_into("<HHHH4I", buf, ino2, 0o100644, 1, 0, 0, len(marker_body), now, now, now)
    struct.pack_into("<H", buf, ino2 + 24, file_blk)

    # Root directory entries: '.', '..', marker_name
    struct.pack_into("<H30s", buf, root_blk * SECTOR + 0, 1, b".")
    struct.pack_into("<H30s", buf, root_blk * SECTOR + 32, 1, b"..")
    struct.pack_into("<H30s", buf, root_blk * SECTOR + 64, 2, marker_name.encode("ascii"))

    # File data block
    buf[file_blk * SECTOR : file_blk * SECTOR + len(marker_body)] = marker_body
    return bytes(buf)


def test_mk_sdcard_bounds_and_built_image_superblock(tmp_path: Path) -> None:
    """Verify mk_sdcard rejects >65535 blocks and built 32 MiB images have clean s_fmod=2, valid s_time, and hda1..hda15."""
    mk = _load_module("mk_sdcard_under_test", MK_SDCARD_PATH)
    with pytest.raises(ValueError, match="65535"):
        mk.build_sd_image(tmp_path / "too_big.img", fs_blocks=65536)
    with pytest.raises(ValueError, match="65535"):
        mk.build_sd_image(tmp_path / "too_small.img", fs_blocks=32)

    if not FUZIX_SD_IMAGE.is_file():
        pytest.skip("build/fuzix_sd.img not built")

    ex = _load_module("sd_explorer_sb", EXPLORER_PATH)
    img = ex.Image(str(FUZIX_SD_IMAGE))
    assert len(img.vols) == 1
    fs = img.vols[0]
    assert fs.fstype == "fuzix"
    assert fs.fsize == 65535
    assert fs.fmod == 2, f"Expected clean s_fmod=2, got {fs.fmod}"
    assert fs.stime >= 1767225600, f"Expected valid >=2026 s_time, got {fs.stime}"
    assert fs.blockmap()["warnings"] == []

    root_names = {e["name"] for e in fs.listdir(fs.resolve("/"))}
    assert "init" in root_names
    assert "tty1" not in root_names and "hda1" not in root_names, f"Stray root dev nodes: {sorted(root_names)}"
    dev_names = {e["name"] for e in fs.listdir(fs.resolve("/dev"))}
    for n in range(1, 16):
        assert f"hda{n}" in dev_names, f"/dev/hda{n} missing from built FUZIX rootfs"
    assert "hda" in dev_names and "dosA" in dev_names and "dosB" in dev_names


def test_sd_card_explorer_four_primary_fuzix_partitions(tmp_path: Path) -> None:
    """Verify SD-Card Explorer recognizes all 4 primary FUZIX MBR partitions (hda1..hda4) and reads each volume."""
    ex = _load_module("sd_explorer_p4", EXPLORER_PATH)
    img_path = tmp_path / "four_primary_fuzix.img"
    raw = bytearray((16 + 4 * 64) * SECTOR)
    for i in range(4):
        lba = 16 + i * 64
        part = _make_minimal_fuzix_part(f"part{i+1}.txt", f"PRIMARY_{i+1}\n".encode("ascii"))
        struct.pack_into(
            "<BBBBBBBBII", raw, 446 + 16 * i, 0x80 if i == 0 else 0x00, 0, 1, 0, 0x7F, 0, 1, 0, lba, 64
        )
        raw[lba * SECTOR : (lba + 64) * SECTOR] = part
    raw[510:512] = b"\x55\xAA"
    img_path.write_bytes(raw)

    ex.IMG = ex.Image(str(img_path))
    assert len(ex.IMG.vols) == 4
    mp = ex.mbr_payload()
    assert mp["has_mbr"] is True
    assert [p["dev"] for p in mp["partitions"]] == ["hda1", "hda2", "hda3", "hda4"]
    assert [p["vol_id"] for p in mp["partitions"]] == [0, 1, 2, 3]
    assert all(p["is_fuzix"] and p["fstype"] == "fuzix" for p in mp["partitions"])

    for i, vol in enumerate(ex.IMG.vols):
        ino = vol.resolve(f"/part{i+1}.txt")
        assert ino is not None
        assert vol.read_file(ino) == f"PRIMARY_{i+1}\n".encode("ascii")


def test_sd_card_explorer_ebr_logical_partitions(tmp_path: Path) -> None:
    """Verify SD-Card Explorer follows chained EBRs (hda5, hda6) alongside 3 primary partitions (hda1..hda3)."""
    ex = _load_module("sd_explorer_ebr", EXPLORER_PATH)
    img_path = tmp_path / "ebr_fuzix.img"
    raw = bytearray(512 * SECTOR)

    for i in range(3):
        lba = 16 + i * 64
        part = _make_minimal_fuzix_part(f"p{i+1}.txt", f"PRI_{i+1}\n".encode("ascii"))
        struct.pack_into("<BBBBBBBBII", raw, 446 + 16 * i, 0, 0, 1, 0, 0x7F, 0, 1, 0, lba, 64)
        raw[lba * SECTOR : (lba + 64) * SECTOR] = part

    # MBR slot 4: Extended partition (0x05) at LBA 256, length 200
    struct.pack_into("<BBBBBBBBII", raw, 446 + 48, 0, 0, 1, 0, 0x05, 0, 1, 0, 256, 200)
    raw[510:512] = b"\x55\xAA"

    # EBR #1 at LBA 256 -> logical hda5 at LBA 257 (+1), next EBR at ext+80 (LBA 336)
    struct.pack_into("<BBBBBBBBII", raw, 256 * SECTOR + 446, 0, 0, 1, 0, 0x7F, 0, 1, 0, 1, 64)
    struct.pack_into("<BBBBBBBBII", raw, 256 * SECTOR + 462, 0, 0, 1, 0, 0x05, 0, 1, 0, 80, 80)
    raw[256 * SECTOR + 510 : 256 * SECTOR + 512] = b"\x55\xAA"
    raw[257 * SECTOR : (257 + 64) * SECTOR] = _make_minimal_fuzix_part("log5.txt", b"LOGICAL_5\n")

    # EBR #2 at LBA 336 -> logical hda6 at LBA 337 (+1), end of chain
    struct.pack_into("<BBBBBBBBII", raw, 336 * SECTOR + 446, 0, 0, 1, 0, 0x7F, 0, 1, 0, 1, 64)
    raw[336 * SECTOR + 510 : 336 * SECTOR + 512] = b"\x55\xAA"
    raw[337 * SECTOR : (337 + 64) * SECTOR] = _make_minimal_fuzix_part("log6.txt", b"LOGICAL_6\n")

    img_path.write_bytes(raw)
    ex.IMG = ex.Image(str(img_path))
    assert len(ex.IMG.vols) == 5

    mp = ex.mbr_payload()
    assert [p["dev"] for p in mp["partitions"]] == ["hda1", "hda2", "hda3", "hda4", "hda5", "hda6"]
    assert [p["vol_id"] for p in mp["partitions"]] == [0, 1, 2, None, 3, 4]
    assert mp["partitions"][3]["extended"] is True
    assert mp["partitions"][4]["logical"] is True and mp["partitions"][5]["logical"] is True

    assert ex.IMG.vols[3].read_file(ex.IMG.vols[3].resolve("/log5.txt")) == b"LOGICAL_5\n"
    assert ex.IMG.vols[4].read_file(ex.IMG.vols[4].resolve("/log6.txt")) == b"LOGICAL_6\n"


def test_sd_card_explorer_dual_sd_mixed_fat16_and_fuzix_dump(capsys: pytest.CaptureFixture[str]) -> None:
    """Verify SD-Card Explorer --dump handles mixed FAT16 (hda1) + 32 MiB FUZIX (hda2) dual_sd.img cleanly."""
    dual_img = REPO_ROOT / "build" / "dual_sd.img"
    if not dual_img.is_file():
        pytest.skip("build/dual_sd.img not built")

    ex = _load_module("sd_explorer_dual", EXPLORER_PATH)
    ex.do_dump(str(dual_img), None)
    out = capsys.readouterr().out
    assert "hda1 · MBR #1 · FAT16" in out
    assert "hda2 · MBR #2 · Fuzix" in out
    assert "fsize=65535" in out
    assert "fmod=2" in out


@pytest.mark.slow
def test_fuzix_primary_and_ebr_logical_partitions_mkfs_mount_swap_and_fat16(tmp_path: Path) -> None:
    """End-to-end FUZIX test: MBR hda1(FAT16)+hda2(root)+hda3(pri)+hda4(EBR->hda5,hda6,hda7), mkfs/fsck, NMOUNTS=4 swap, dosdir A, and host Explorer readback."""
    if not OS_SD_IMAGE.is_file() or not FUZIX_SD_IMAGE.is_file() or not (ROM_DIR / "Fuzix_ROM.raw").is_file():
        pytest.skip("ROMs or SD images not built")

    # 1. Start from a dual-boot SD image (hda1=FAT16, hda2=32 MiB FUZIX root active=0x80)
    sd_img = tmp_path / "multi_ebr.img"
    build_dual_image(OS_SD_IMAGE, FUZIX_SD_IMAGE, sd_img, active="fuzix")

    # 2. Append primary hda3 (256 sectors) + Extended hda4 containing logical hda5, hda6, hda7 (256 sectors each)
    orig_secs = sd_img.stat().st_size // SECTOR
    p3_start = ((orig_secs + 2047) // 2048) * 2048
    p_len = 256
    ext_start = p3_start + 512
    ebr_stride = 300
    ext_len = ebr_stride * 3
    total_secs = ext_start + ext_len

    with sd_img.open("r+b") as f:
        f.truncate(total_secs * SECTOR)

        # Read MBR and write slot 3 (hda3 = FUZIX 0x7F) + slot 4 (hda4 = Extended 0x05)
        f.seek(0)
        mbr = bytearray(f.read(SECTOR))
        struct.pack_into("<BBBBBBBBII", mbr, 0x1BE + 2 * 16, 0x00, 0, 1, 0, 0x7F, 0, 1, 0, p3_start, p_len)
        struct.pack_into("<BBBBBBBBII", mbr, 0x1BE + 3 * 16, 0x00, 0, 1, 0, 0x05, 0, 1, 0, ext_start, ext_len)
        mbr[510:512] = b"\x55\xAA"
        f.seek(0)
        f.write(mbr)

        # Write 3 chained EBRs for logical hda5, hda6, hda7
        for idx in range(3):
            ebr_lba = ext_start + idx * ebr_stride
            ebr = bytearray(SECTOR)
            # Entry 0: logical FUZIX partition starting at ebr_lba + 1
            struct.pack_into("<BBBBBBBBII", ebr, 0x1BE, 0x00, 0, 1, 0, 0x7F, 0, 1, 0, 1, p_len)
            # Entry 1: link to next EBR (offset relative to ext_start)
            if idx < 2:
                next_rel = (idx + 1) * ebr_stride
                struct.pack_into("<BBBBBBBBII", ebr, 0x1CE, 0x00, 0, 1, 0, 0x05, 0, 1, 0, next_rel, ebr_stride)
            ebr[510:512] = b"\x55\xAA"
            f.seek(ebr_lba * SECTOR)
            f.write(ebr)

    # 3. Boot FUZIX on the simulator and exercise mkfs, fsck, 4 concurrent mounts, NMOUNTS limit, FAT16 dos*, and umount/swap
    cmds = [
        "echo y | mkfs /dev/hda3 16 256 && echo MKFS3_OK\r",
        "echo y | mkfs /dev/hda5 16 256 && echo MKFS5_OK\r",
        "echo y | mkfs /dev/hda6 16 256 && echo MKFS6_OK\r",
        "echo y | mkfs /dev/hda7 16 256 && echo MKFS7_OK\r",
        "fsck -a /dev/hda3 && fsck -a /dev/hda5 && echo FSCK_OK\r",
        "mkdir /m3 /m5 /m6 /m7\r",
        "mount /dev/hda3 /m3 && mount /dev/hda5 /m5 && mount /dev/hda6 /m6 && echo M4_OK\r",
        "echo PRI_HDA3 > /m3/p3.txt && echo LOG_HDA5 > /m5/l5.txt && echo LOG_HDA6 > /m6/l6.txt\r",
        # 5th concurrent mount must fail (NMOUNTS = 4: /, /m3, /m5, /m6 already mounted)
        "mount /dev/hda7 /m7 && echo M5''_UNEXPECTED || echo M5_LIMIT_OK\r",
        # FAT16 via dosdir/doswrite/dosread/dosdel must still work when all 4 NMOUNTS slots are full
        "dosdir A && echo PT_FAT_OK > /tmp/ptf.txt && doswrite A PTFAT.TXT /tmp/ptf.txt && dosread A PTFAT.TXT && dosdel A PTFAT.TXT && echo FAT_NO_SLOT_OK\r",
        # Unmount /dev/hda6, swap in /dev/hda7, write a file, then sync & cleanly unmount all extra volumes
        "sync && umount /dev/hda6 && mount /dev/hda7 /m7 && echo LOG_HDA7 > /m7/l7.txt && echo SWAP_OK\r",
        "cat /m3/p3.txt /m5/l5.txt /m7/l7.txt\r",
        "sync && umount /dev/hda7 && umount /dev/hda5 && umount /dev/hda3 && echo ALL_UMOUNT_OK\r",
    ]
    out = _run_cold_boot(sd_img, cmds=cmds, max_steps=160_000_000)

    # Boot scan must discover hda1..hda3 + EBR logical hda5..hda7
    for dev in ("hda1", "hda2", "hda3", "hda5", "hda6", "hda7"):
        assert dev in out, f"Expected kernel MBR/EBR scan to find {dev}:\n{out}"

    for marker in (
        "MKFS3_OK",
        "MKFS5_OK",
        "MKFS6_OK",
        "MKFS7_OK",
        "FSCK_OK",
        "M4_OK",
        "M5_LIMIT_OK",
        "PT_FAT_OK",
        "FAT_NO_SLOT_OK",
        "SWAP_OK",
        "PRI_HDA3",
        "LOG_HDA5",
        "LOG_HDA7",
        "ALL_UMOUNT_OK",
    ):
        assert marker in out, f"Missing {marker} in FUZIX session output:\n{out}"
    assert "M5_UNEXPECTED" not in out, f"5th concurrent mount unexpectedly succeeded:\n{out}"

    # 4. Read the mutated SD image back with host tools/SD-Card_explorer.py
    ex = _load_module("sd_explorer_roundtrip", EXPLORER_PATH)
    ex.IMG = ex.Image(str(sd_img))
    mp = ex.mbr_payload()
    by_dev = {p["dev"]: p for p in mp["partitions"]}
    assert set(by_dev) >= {"hda1", "hda2", "hda3", "hda4", "hda5", "hda6", "hda7"}
    assert by_dev["hda1"]["fstype"] == "fat16"
    assert by_dev["hda4"]["extended"] is True

    expected_files = {
        "hda3": ("/p3.txt", b"PRI_HDA3\n"),
        "hda5": ("/l5.txt", b"LOG_HDA5\n"),
        "hda6": ("/l6.txt", b"LOG_HDA6\n"),
        "hda7": ("/l7.txt", b"LOG_HDA7\n"),
    }
    for dev, (fpath, content) in expected_files.items():
        vid = by_dev[dev]["vol_id"]
        assert vid is not None, f"SD-Card Explorer did not decode {dev}"
        vol = ex.IMG.vols[vid]
        assert vol.fstype == "fuzix"
        assert vol.fmod == 2, f"Expected clean unmount (s_fmod=2) on {dev}, got {vol.fmod}"
        ino = vol.resolve(fpath)
        assert ino is not None, f"{fpath} missing on {dev}"
        assert vol.read_file(ino) == content
