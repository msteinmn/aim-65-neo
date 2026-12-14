#!/usr/bin/env python3
"""Build a dual-boot AIM-65 NEO SD card image (Partition 1 = FAT16 SD-DOS, Partition 2 = FUZIX 0.5).

Partition 1 (FAT16, type 0x06) mounts natively in macOS Finder and SD-DOS.
Partition 2 (FUZIX, type 0x7F) is silently ignored by macOS and boots as /dev/hda2 under FUZIX.
Use --active fat (default) to cold-boot Monitor/SD-DOS (and launch FUZIX via "SD> FUZIX"),
or --active fuzix to cold-boot FUZIX automatically (hold ESC at reset for Monitor/SD-DOS).
"""
from __future__ import annotations

import argparse
import struct
from pathlib import Path

SECTOR = 512


def _read_part1(img_path: Path) -> tuple[int, int, int, bytes]:
    data = img_path.read_bytes()
    if len(data) < SECTOR or data[510:512] != b"\x55\xaa":
        raise ValueError(f"{img_path}: missing MBR 0x55AA signature")
    _boot, _sh, _ss, _sc, ptype, _eh, _es, _ec, start_lba, num_secs = struct.unpack_from(
        "<BBBBBBBBII", data, 0x1BE
    )
    if ptype == 0 or num_secs == 0:
        raise ValueError(f"{img_path}: empty Partition 1")
    end_byte = (start_lba + num_secs) * SECTOR
    if end_byte > len(data):
        raise ValueError(f"{img_path}: partition extends past EOF")
    return ptype, start_lba, num_secs, data[start_lba * SECTOR : end_byte]


def build_dual_image(
    fat_img: Path,
    fuzix_img: Path,
    out_img: Path,
    active: str = "fat",
) -> None:
    fat_type, fat_start, fat_secs, fat_payload = _read_part1(fat_img)
    fz_type, _fz_start, fz_secs, fz_payload = _read_part1(fuzix_img)

    # Place FUZIX partition immediately after FAT16 partition (aligned to 2048 sectors)
    fz_start = ((fat_start + fat_secs + 2047) // 2048) * 2048
    total_secs = fz_start + fz_secs

    mbr = bytearray(SECTOR)
    mbr[0:2] = bytes([0x90, 0xFE])  # NOP; BRA -2
    fat_flag = 0x80 if active == "fat" else 0x00
    fz_flag = 0x80 if active == "fuzix" else 0x00

    # Partition 1: FAT16 (SD-DOS & macOS Finder)
    struct.pack_into(
        "<BBBBBBBBII",
        mbr,
        0x1BE,
        fat_flag, 0x20, 0x21, 0x00, fat_type, 0xFE, 0xFF, 0x00, fat_start, fat_secs,
    )
    # Partition 2: FUZIX 0.5 rootfs (/dev/hda2)
    struct.pack_into(
        "<BBBBBBBBII",
        mbr,
        0x1CE,
        fz_flag, 0x00, 0x01, 0x00, fz_type, 0x00, 0x01, 0x00, fz_start, fz_secs,
    )
    struct.pack_into("<H", mbr, 510, 0xAA55)

    out_img.parent.mkdir(parents=True, exist_ok=True)
    with out_img.open("wb") as f:
        f.truncate(total_secs * SECTOR)
        f.seek(0)
        f.write(mbr)
        f.seek(fat_start * SECTOR)
        f.write(fat_payload)
        f.seek(fz_start * SECTOR)
        f.write(fz_payload)

    print(
        f"[OK] Built dual-boot SD image: {out_img} ({(total_secs * SECTOR) // 1024} KiB, active={active})\n"
        f"     Part 1 (FAT16  0x{fat_type:02X}, flag=0x{fat_flag:02X}): LBA {fat_start}..{fat_start + fat_secs - 1} ({fat_secs} sectors)\n"
        f"     Part 2 (FUZIX  0x{fz_type:02X}, flag=0x{fz_flag:02X}): LBA {fz_start}..{fz_start + fz_secs - 1} ({fz_secs} sectors, hda2)"
    )


def main() -> int:
    repo = Path(__file__).resolve().parents[1]
    ap = argparse.ArgumentParser(description="Build dual-boot FAT16 + FUZIX SD card image")
    ap.add_argument("--fat", type=Path, default=repo / "build" / "os_sd.img")
    ap.add_argument("--fuzix", type=Path, default=repo / "build" / "fuzix_sd.img")
    ap.add_argument("--out", type=Path, default=repo / "build" / "dual_sd.img")
    ap.add_argument("--active", choices=("fat", "fuzix"), default="fat",
                    help="Default cold-boot partition (default: fat)")
    args = ap.parse_args()
    build_dual_image(args.fat, args.fuzix, args.out, active=args.active)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
