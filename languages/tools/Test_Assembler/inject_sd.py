#!/usr/bin/env python3
import argparse
import math
import struct
from pathlib import Path
from typing import Optional

SECTOR_SIZE = 512
DIR_SECTOR  = 0       # Root directory starts at Sector 0 (0x0000)
DIR_SECTORS = 3       # Sectors 0..2 = 48 x 32-byte entries; data starts at Sector 3
ENTRY_SIZE  = 32      # 32 bytes per directory entry

def clean_source(raw: bytes, strip_comments: bool) -> bytes:
    # Normalize line endings and expand TABs -> spaces (Rockwell Assembler rejects $09)
    text = raw.decode("latin-1").replace("\r\n", "\n").replace("\r", "\n").replace("\t", " ")

    out = []
    for line in text.split("\n"):
        if strip_comments:
            in_str = False
            cut = len(line)
            i = 0
            n = len(line)
            while i < n:
                ch = line[i]
                # AIM-65 immediate single-char literal #'X (consumes next char even if ' or ;)
                if not in_str and ch == "#" and i + 2 < n and line[i + 1] == "'":
                    i += 3
                    continue
                if ch == "'":
                    in_str = not in_str
                elif ch == ";" and not in_str:
                    cut = i
                    break
                i += 1
            line = line[:cut]
            # Preserve trailing space if line ends with #'  (immediate space literal)
            if line.endswith("#' "):
                line = line[:-1].rstrip(" ") + " "
            else:
                line = line.rstrip(" ")
            if not line.strip():
                continue

        out.append(line.encode("ascii"))
    return b"\r".join(out) + b"\r"

def format_aim_name(name: str) -> bytes:
    clean = name.strip()
    if len(clean) > 11:
        raise ValueError(f"Filename '{clean}' exceeds 11 characters.")
    return clean.ljust(11, " ").encode("ascii") + b"\x01"

def inject_file(img_path: str, src_path: str, aim_name: str, strip_comments: bool, out_path: Optional[str]):
    img_file = Path(img_path)
    img = bytearray(img_file.read_bytes())
    raw = Path(src_path).read_bytes()
    data = clean_source(raw, strip_comments)

    if out_path:
        Path(out_path).write_bytes(data.replace(b"\r", b"\n"))
        print(f"Wrote verification copy to '{out_path}' ({len(data)} bytes)")

    if len(data) > 0xFFFF:
        raise ValueError(
            f"Processed file is {len(data)} bytes (> 65535 byte 16-bit SD_FILE_LEN limit)."
        )

    name_field = format_aim_name(aim_name)
    dir_start = DIR_SECTOR * SECTOR_SIZE
    dir_end   = (DIR_SECTOR + DIR_SECTORS) * SECTOR_SIZE

    free_offset = None
    next_sector = 0x0003

    for off in range(dir_start, dir_end, ENTRY_SIZE):
        entry = img[off : off + ENTRY_SIZE]
        first = entry[0]
        status = entry[11]

        if first in (0x00, 0xE5, 0xFF) or status != 0x01:
            if free_offset is None:
                free_offset = off
            if first == 0x00:
                break
            continue

        start_sect, file_len = struct.unpack("<HH", entry[12:16])
        if 0 < start_sect < 0x8000:
            sect_count = max(1, math.ceil(file_len / SECTOR_SIZE))
            next_sector = max(next_sector, start_sect + sect_count)

        if entry[:11] == name_field[:11]:
            free_offset = off
            break

    if free_offset is None:
        raise RuntimeError("SD-DOS root directory is full!")

    write_pos = next_sector * SECTOR_SIZE
    padded_len = math.ceil(len(data) / SECTOR_SIZE) * SECTOR_SIZE
    if write_pos + padded_len > len(img):
        img.extend(b"\x00" * (write_pos + padded_len - len(img)))

    img[write_pos : write_pos + len(data)] = data
    if padded_len > len(data):
        img[write_pos + len(data) : write_pos + padded_len] = b"\x00" * (padded_len - len(data))

    new_entry = bytearray(ENTRY_SIZE)
    new_entry[:12] = name_field
    struct.pack_into("<HH", new_entry, 12, next_sector, len(data))
    img[free_offset : free_offset + ENTRY_SIZE] = new_entry

    img_file.write_bytes(img)
    slot_idx = (free_offset - dir_start) // ENTRY_SIZE
    print(
        f"Injected '{aim_name}' into Sector {free_offset // SECTOR_SIZE}, slot #{slot_idx}: "
        f"{len(data)} bytes (0x{len(data):04X}) at sector 0x{next_sector:04X}"
    )

if __name__ == "__main__":
    p = argparse.ArgumentParser(description="Inject AIM-65 source file into SD-DOS .img")
    p.add_argument("img", help="Path to SD card .img file")
    p.add_argument("src", help="Path to original .s source file")
    p.add_argument("name", help="Target filename inside SD-DOS (max 11 chars, e.g. MON.S)")
    p.add_argument("--strip", action="store_true", help="Strip ';' comments and blank lines")
    p.add_argument("--out", help="Write stripped source to this path on disk for verification")
    args = p.parse_args()
    inject_file(args.img, args.src, args.name, args.strip, args.out)
