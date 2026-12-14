#!/usr/bin/env python3
"""Pack fuzix/build/fuzix.hex into a 64 KiB Flash Bank $27 image (build/rom/Fuzix_ROM.raw).

Binary layout in Flash Bank $27 ($270000-$27FFFF):
  Offset 0x0000 (16 bytes) - Header:
    +0x00  4s  magic       = b"FZ81"
    +0x04  B   version     = 1
    +0x05  B   seg_count   = number of segments
    +0x06  H   entry_addr  = Bank 0 entry point from $FFFC/$FFFD
    +0x08  H   crc16       = CRC16-CCITT (0x1021, init 0xFFFF) over all payload bytes
    +0x0A  H   reserved    = 0
    +0x0C  I   total_bytes = sum of all segment lengths

  Offset 0x0010 (8 bytes per segment):
    +0x00  H   flash_off   = source offset in Bank $27
    +0x02  H   ram_dst     = destination address in Bank 0 SRAM
    +0x04  H   length      = byte length
    +0x06  H   mvn_count   = length - 1 (direct 65C816 MVN accumulator count)

  Followed by packed segment payloads, 0xFF-padded to 65,536 bytes.
"""
from __future__ import annotations

import argparse
import struct
from pathlib import Path

BANK_SIZE = 65536
MAGIC = b"FZ81"
VERSION = 1
HEADER_SIZE = 16
SEG_ENTRY_SIZE = 8
IO_START = 0xA000
IO_END = 0xB000  # exclusive


def crc16_ccitt(data: bytes, init: int = 0xFFFF) -> int:
    crc = init
    for b in data:
        crc ^= b << 8
        for _ in range(8):
            if crc & 0x8000:
                crc = ((crc << 1) ^ 0x1021) & 0xFFFF
            else:
                crc = (crc << 1) & 0xFFFF
    return crc


def parse_intel_hex(hex_path: Path) -> dict[int, int]:
    mem: dict[int, int] = {}
    base = 0
    for lineno, raw in enumerate(hex_path.read_text(encoding="utf-8").splitlines(), 1):
        line = raw.strip()
        if not line:
            continue
        if not line.startswith(":"):
            raise ValueError(f"{hex_path}:{lineno}: invalid Intel HEX line")
        count = int(line[1:3], 16)
        addr = int(line[3:7], 16)
        rtype = int(line[7:9], 16)
        if rtype == 0x00:
            for i in range(count):
                full_addr = base + addr + i
                if full_addr > 0xFFFF:
                    raise ValueError(f"{hex_path}:{lineno}: address ${full_addr:06X} outside Bank 0")
                mem[full_addr] = int(line[9 + 2 * i : 11 + 2 * i], 16)
        elif rtype == 0x04:
            base = int(line[9:13], 16) << 16
        elif rtype == 0x01:
            break
    if not mem:
        raise ValueError(f"{hex_path}: no data records found")
    return mem


def coalesce_segments(mem: dict[int, int]) -> list[tuple[int, bytes]]:
    addrs = sorted(mem)
    segments: list[tuple[int, bytes]] = []
    start = prev = addrs[0]
    buf = bytearray([mem[start]])
    for a in addrs[1:]:
        if a == prev + 1:
            buf.append(mem[a])
        else:
            segments.append((start, bytes(buf)))
            start = a
            buf = bytearray([mem[a]])
        prev = a
    segments.append((start, bytes(buf)))

    for dst, payload in segments:
        end = dst + len(payload)
        if dst < IO_END and end > IO_START:
            raise ValueError(
                f"Segment ${dst:04X}..${end - 1:04X} overlaps Bank 0 I/O (${IO_START:04X}..${IO_END - 1:04X})"
            )
    return segments


def pack_rom(mem: dict[int, int]) -> tuple[bytes, list[tuple[int, int, int]], int, int]:
    if 0xFFFC not in mem or 0xFFFD not in mem:
        raise ValueError("Intel HEX image is missing reset vector at $FFFC/$FFFD")
    entry_addr = mem[0xFFFC] | (mem[0xFFFD] << 8)
    segments = coalesce_segments(mem)
    if len(segments) > 255:
        raise ValueError(f"Too many segments ({len(segments)})")

    payload_offset = HEADER_SIZE + len(segments) * SEG_ENTRY_SIZE
    total_payload = sum(len(p) for _, p in segments)
    if payload_offset + total_payload > BANK_SIZE:
        raise ValueError(
            f"Packed kernel ({payload_offset + total_payload} bytes) exceeds 64 KiB Flash bank"
        )

    rom = bytearray([0xFF] * BANK_SIZE)
    all_payload = bytearray()
    table_meta: list[tuple[int, int, int]] = []

    cur_off = payload_offset
    for idx, (dst, payload) in enumerate(segments):
        length = len(payload)
        struct.pack_into(
            "<HHHH",
            rom,
            HEADER_SIZE + idx * SEG_ENTRY_SIZE,
            cur_off,
            dst,
            length,
            length - 1,
        )
        rom[cur_off : cur_off + length] = payload
        all_payload.extend(payload)
        table_meta.append((cur_off, dst, length))
        cur_off += length

    crc = crc16_ccitt(bytes(all_payload))
    struct.pack_into(
        "<4sBBHHHI",
        rom,
        0,
        MAGIC,
        VERSION,
        len(segments),
        entry_addr,
        crc,
        0,
        total_payload,
    )
    return bytes(rom), table_meta, entry_addr, crc


def verify_rom(rom: bytes, expected_mem: dict[int, int]) -> None:
    assert len(rom) == BANK_SIZE, f"ROM size {len(rom)} != {BANK_SIZE}"
    magic, version, seg_count, entry_addr, crc, reserved, total_bytes = struct.unpack_from("<4sBBHHHI", rom, 0)
    assert magic == MAGIC, f"Bad magic: {magic!r}"
    assert version == VERSION, f"Bad version: {version}"
    assert reserved == 0, f"Non-zero reserved field: {reserved}"

    unpacked: dict[int, int] = {}
    all_payload = bytearray()
    for i in range(seg_count):
        flash_off, ram_dst, length, mvn_count = struct.unpack_from(
            "<HHHH", rom, HEADER_SIZE + i * SEG_ENTRY_SIZE
        )
        assert mvn_count == length - 1, f"Segment {i}: bad mvn_count"
        chunk = rom[flash_off : flash_off + length]
        all_payload.extend(chunk)
        for j, b in enumerate(chunk):
            unpacked[ram_dst + j] = b

    assert len(all_payload) == total_bytes, "Payload byte count mismatch"
    assert crc16_ccitt(bytes(all_payload)) == crc, "CRC16 mismatch"
    assert unpacked == expected_mem, "Unpacked RAM image does not match input HEX"
    assert entry_addr == (unpacked[0xFFFC] | (unpacked[0xFFFD] << 8)), "Entry vector mismatch"


def main() -> int:
    repo_root = Path(__file__).resolve().parents[2]
    ap = argparse.ArgumentParser(description="Pack fuzix.hex into 64 KiB Flash Bank $27 ROM image")
    ap.add_argument("--in", dest="hex_in", type=Path, default=repo_root / "fuzix" / "build" / "fuzix.hex")
    ap.add_argument("--out", dest="rom_out", type=Path, default=repo_root / "build" / "rom" / "Fuzix_ROM.raw")
    args = ap.parse_args()

    mem = parse_intel_hex(args.hex_in)
    rom, meta, entry_addr, crc = pack_rom(mem)
    verify_rom(rom, mem)

    args.rom_out.parent.mkdir(parents=True, exist_ok=True)
    args.rom_out.write_bytes(rom)

    print(f"[OK] Packed {args.hex_in} -> {args.rom_out} ({len(rom)} bytes, Bank $27)")
    print(f"     Entry: ${entry_addr:04X}, Segments: {len(meta)}, Payload: {sum(m[2] for m in meta)} bytes, CRC16: 0x{crc:04X}")
    for idx, (foff, dst, length) in enumerate(meta):
        print(f"     [{idx}] $27:{foff:04X} -> $00:{dst:04X}..${dst + length - 1:04X} ({length} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
