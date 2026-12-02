"""Shared FAT16 image staging and .PGZ inspection helpers for FOR-NEO tests."""

from pathlib import Path
import shutil
import struct
from typing import List, Tuple

from conftest import AIM65TestHarness, DEFAULT_ROM_DIR, DEFAULT_SD_IMG


def parse_pgz_records(data: bytes) -> Tuple[List[Tuple[int, bytes]], int]:
    """Parse a 'Z'-format 24-bit .PGZ binary into ([(addr, payload), ...], entry_addr)."""
    assert len(data) >= 7, f"PGZ too short ({len(data)} bytes)"
    assert data[0] == ord("Z"), f"Expected 'Z' header byte, got {data[0]!r}"
    pos = 1
    segments = []  # type: List[Tuple[int, bytes]]
    while pos + 6 <= len(data):
        addr = data[pos] | (data[pos + 1] << 8) | (data[pos + 2] << 16)
        size = data[pos + 3] | (data[pos + 4] << 8) | (data[pos + 5] << 16)
        pos += 6
        if size == 0:
            assert pos == len(data), f"Trailing {len(data) - pos} bytes after PGZ terminator"
            return segments, addr
        assert pos + size <= len(data), "Truncated PGZ segment payload"
        segments.append((addr, data[pos : pos + size]))
        pos += size
    raise AssertionError("PGZ missing terminating 0-length entry record")


def prepare_clean_sd(tmp_path: Path, img_name: str = "forneo_test.img") -> Path:
    """Create a clean FAT16 SD image in ~2 ms by clearing FAT tables and root directory."""
    sd_img = tmp_path / img_name
    shutil.copy2(str(DEFAULT_SD_IMG), str(sd_img))
    with sd_img.open("r+b") as f:
        fat1_off, num_fats, fat_sz, root_off, root_ents, _, _ = _fat16_geometry(f)
        f.seek(446 + 8)
        part_lba = struct.unpack("<I", f.read(4))[0]
        f.seek(part_lba * 512 + 21)
        media = f.read(1)[0]

        empty_fat = bytearray(fat_sz * 512)
        empty_fat[0:4] = bytes([media, 0xFF, 0xFF, 0xFF])
        for fi in range(num_fats):
            f.seek(fat1_off + fi * fat_sz * 512)
            f.write(empty_fat)

        f.seek(root_off)
        f.write(b"\x00" * (root_ents * 32))
    return sd_img


def _fat16_geometry(f) -> Tuple[int, int, int, int, int, int]:
    """Return (fat1_off, num_fats, fat_sz, root_off, root_ents, data_off, clus_bytes)."""
    f.seek(446 + 8)
    part_lba = struct.unpack("<I", f.read(4))[0]

    f.seek(part_lba * 512)
    vbr = f.read(512)
    bps = struct.unpack_from("<H", vbr, 11)[0]
    spc = vbr[13]
    rsvd = struct.unpack_from("<H", vbr, 14)[0]
    num_fats = vbr[16]
    root_ents = struct.unpack_from("<H", vbr, 17)[0]
    fat_sz = struct.unpack_from("<H", vbr, 22)[0]
    assert bps == 512, f"Unexpected BytesPerSec: {bps}"

    fat1_off = (part_lba + rsvd) * 512
    root_off = (part_lba + rsvd + num_fats * fat_sz) * 512
    root_secs = (root_ents * 32 + 511) // 512
    data_off = root_off + root_secs * 512
    clus_bytes = spc * 512
    return fat1_off, num_fats, fat_sz, root_off, root_ents, data_off, clus_bytes


def write_fat16_root_file(img_path: Path, name83: bytes, payload: bytes) -> None:
    """Write a file of arbitrary size (including >64 KB FORT.PGZ) into FAT16 root."""
    assert len(name83) == 11, f"Expected 11-byte 8.3 name, got {name83!r}"
    with img_path.open("r+b") as f:
        fat1_off, num_fats, fat_sz, root_off, root_ents, data_off, clus_bytes = _fat16_geometry(f)

        f.seek(fat1_off)
        fat = bytearray(f.read(fat_sz * 512))
        max_entries = len(fat) // 2
        needed = max(1, (len(payload) + clus_bytes - 1) // clus_bytes)

        clusters = []  # type: List[int]
        for c in range(2, max_entries):
            if struct.unpack_from("<H", fat, c * 2)[0] == 0:
                clusters.append(c)
                if len(clusters) == needed:
                    break
        assert len(clusters) == needed, "FAT16 volume full"

        for i, c in enumerate(clusters):
            nxt = clusters[i + 1] if i + 1 < needed else 0xFFFF
            struct.pack_into("<H", fat, c * 2, nxt)

        for fi in range(num_fats):
            f.seek(fat1_off + fi * fat_sz * 512)
            f.write(fat)

        for i, c in enumerate(clusters):
            chunk = payload[i * clus_bytes : (i + 1) * clus_bytes]
            f.seek(data_off + (c - 2) * clus_bytes)
            f.write(chunk)
            if len(chunk) < clus_bytes:
                f.write(b"\x00" * (clus_bytes - len(chunk)))

        f.seek(root_off)
        root_dir = bytearray(f.read(root_ents * 32))
        slot_off = None
        for off in range(0, len(root_dir), 32):
            if root_dir[off : off + 11] == name83:
                slot_off = off
                break
            if slot_off is None and root_dir[off] in (0x00, 0xE5):
                slot_off = off
        assert slot_off is not None, "FAT16 root directory full"

        entry = bytearray(32)
        entry[0:11] = name83
        entry[11] = 0x20
        struct.pack_into("<H", entry, 26, clusters[0])
        struct.pack_into("<I", entry, 28, len(payload))
        root_dir[slot_off : slot_off + 32] = entry

        f.seek(root_off)
        f.write(root_dir)


def read_fat16_root_file(img_path: Path, name83: bytes) -> bytes:
    """Read a file back from the FAT16 root directory of img_path."""
    assert len(name83) == 11, f"Expected 11-byte 8.3 name, got {name83!r}"
    with img_path.open("rb") as f:
        fat1_off, _, fat_sz, root_off, root_ents, data_off, clus_bytes = _fat16_geometry(f)

        f.seek(root_off)
        root_dir = f.read(root_ents * 32)
        first_clus = None
        file_size = None
        for off in range(0, len(root_dir), 32):
            if root_dir[off : off + 11] == name83:
                first_clus = struct.unpack_from("<H", root_dir, off + 26)[0]
                file_size = struct.unpack_from("<I", root_dir, off + 28)[0]
                break
        assert first_clus is not None and file_size is not None, f"{name83!r} not found in FAT16 root"
        if file_size == 0:
            return b""

        f.seek(fat1_off)
        fat = f.read(fat_sz * 512)

        out = bytearray()
        clus = first_clus
        while 2 <= clus < 0xFFF8 and len(out) < file_size:
            f.seek(data_off + (clus - 2) * clus_bytes)
            out.extend(f.read(clus_bytes))
            clus = struct.unpack_from("<H", fat, clus * 2)[0]

        return bytes(out[:file_size])
