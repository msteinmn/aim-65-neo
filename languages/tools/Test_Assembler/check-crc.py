#!/usr/bin/env python3
import struct
from pathlib import Path

IMG_PATH = Path("sdcard.img")
REF_PATH = Path("aim65_orig_8k.bin")  # Replace with your reference 8K binary filename
OUT_BIN  = Path("mon_assembled_8k.bin")

def extract_obj_from_sd(img_bytes: bytes, target_name: str = "obj.o") -> bytes:
    for off in range(0, 3 * 512, 32):
        ent = img_bytes[off : off + 32]
        if ent[11] & 1:
            name = ent[:11].decode("ascii", errors="ignore").strip()
            if name == target_name:
                sect, length = struct.unpack("<HH", ent[12:16])
                print(f"Found {name} at sector 0x{sect:04X}, length {length} bytes")
                return img_bytes[sect * 512 : sect * 512 + length]
    raise FileNotFoundError(f"{target_name} not found in sdcard.img")

def parse_kim1_to_8k(obj_bytes: bytes, base: int = 0xE000, size: int = 0x2000) -> bytearray:
    rom = bytearray([0x00] * size)
    text = obj_bytes.decode("ascii", errors="ignore").replace("\r", "\n")
    records = 0
    for line in text.splitlines():
        line = line.strip()
        if not line.startswith(";"):
            continue
        # KIM-1 record format: ;LLAAAA[DD...DD]CCCC
        byte_count = int(line[1:3], 16)
        if byte_count == 0:
            break  # End-of-file record (;00...)
        addr = int(line[3:7], 16)
        data_hex = line[7 : 7 + byte_count * 2]
        for i in range(byte_count):
            b = int(data_hex[i * 2 : i * 2 + 2], 16)
            if base <= addr + i < base + size:
                rom[(addr + i) - base] = b
        records += 1
    print(f"Parsed {records} KIM-1 records into {size}-byte ROM image (${base:04X}..${base+size-1:04X})")
    return rom

def calc_sums(buf: bytes) -> dict:
    add16 = sum(buf) & 0xFFFF
    crc_ccitt = 0xFFFF
    crc_xmodem = 0x0000
    crc_arc = 0x0000
    for b in buf:
        crc_ccitt ^= (b << 8)
        crc_xmodem ^= (b << 8)
        crc_arc ^= b
        for _ in range(8):
            crc_ccitt = ((crc_ccitt << 1) ^ 0x1021) & 0xFFFF if (crc_ccitt & 0x8000) else (crc_ccitt << 1) & 0xFFFF
            crc_xmodem = ((crc_xmodem << 1) ^ 0x1021) & 0xFFFF if (crc_xmodem & 0x8000) else (crc_xmodem << 1) & 0xFFFF
            crc_arc = ((crc_arc >> 1) ^ 0xA001) if (crc_arc & 1) else (crc_arc >> 1)
    return {
        "ADD16": add16,
        "CRC-CCITT": crc_ccitt,
        "CRC-XMODEM": crc_xmodem,
        "CRC-ARC": crc_arc,
    }

img = IMG_PATH.read_bytes()
obj_raw = extract_obj_from_sd(img, "obj.o")
assembled_8k = parse_kim1_to_8k(obj_raw)
OUT_BIN.write_bytes(assembled_8k)

print("\nAssembled 8K binary checksums/CRCs:")
for k, v in calc_sums(assembled_8k).items():
    print(f"  {k:10s} = ${v:04X}")

if REF_PATH.exists():
    ref_8k = REF_PATH.read_bytes()
    print(f"\nReference 8K binary ({REF_PATH}, {len(ref_8k)} bytes) checksums/CRCs:")
    for k, v in calc_sums(ref_8k).items():
        print(f"  {k:10s} = ${v:04X}")

    diffs = [i for i in range(min(len(assembled_8k), len(ref_8k))) if assembled_8k[i] != ref_8k[i]]
    if not diffs and len(assembled_8k) == len(ref_8k):
        print("\nEXACT MATCH: 8,192 / 8,192 bytes identical!")
    else:
        print(f"\nFound {len(diffs)} differing bytes. First 15 differences:")
        for idx in diffs[:15]:
            addr = 0xE000 + idx
            print(f"  ${addr:04X}: assembled=${assembled_8k[idx]:02X}  ref=${ref_8k[idx]:02X}")
