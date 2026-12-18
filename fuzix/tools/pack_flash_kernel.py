#!/usr/bin/env python3
"""Pack fuzix/build/fuzix.hex into a 64 KiB Flash Bank $27 image (build/rom/Fuzix_ROM.raw).

Binary layout in Flash Bank $27 ($270000-$27FFFF):
  Offset 0x0000 (16 bytes) - Header:
    +0x00  4s  magic       = b"FZ81"
    +0x04  B   version     = 1
    +0x05  B   seg_count   = number of Bank 0 copy-to-RAM segments
    +0x06  H   entry_addr  = Bank 0 entry point from $FFFC/$FFFD (_b0_reset)
    +0x08  H   crc16       = CRC16-CCITT (0x1021, init 0xFFFF) over packed Bank 0 payload bytes
    +0x0A  H   reserved    = 0
    +0x0C  I   total_bytes = sum of all Bank 0 segment lengths

  Offset 0x0010 (8 bytes per segment):
    +0x00  H   flash_off   = source offset in Bank $27
    +0x02  H   ram_dst     = destination address in Bank 0 SRAM
    +0x04  H   length      = byte length
    +0x06  H   mvn_count   = length - 1 (direct 65C816 MVN accumulator count)

  Followed by:
    - Packed Bank 0 copy-to-RAM payloads (trampolines, cdata, switch, vectors)
    - XIP Bank $27 code/idata/init_table placed at their exact linked offsets ($27:1000..$27:FFFF)
    - Unused gaps 0xFF-padded to 65,536 bytes.
"""
from __future__ import annotations

import argparse
import struct
from pathlib import Path

BANK_SIZE = 65536
BANK27_BASE = 0x270000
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


def parse_intel_hex(hex_path: Path) -> tuple[dict[int, int], dict[int, int]]:
    bank0: dict[int, int] = {}
    bank27: dict[int, int] = {}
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
                val = int(line[9 + 2 * i : 11 + 2 * i], 16)
                if 0x000000 <= full_addr <= 0x00FFFF:
                    bank0[full_addr] = val
                elif BANK27_BASE <= full_addr < BANK27_BASE + BANK_SIZE:
                    bank27[full_addr - BANK27_BASE] = val
                else:
                    raise ValueError(
                        f"{hex_path}:{lineno}: address ${full_addr:06X} outside Bank $00 / Bank $27"
                    )
        elif rtype == 0x04:
            base = int(line[9:13], 16) << 16
        elif rtype == 0x01:
            break
    if not bank0:
        raise ValueError(f"{hex_path}: no Bank 0 data records found")
    return bank0, bank27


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


def pack_rom(
    bank0: dict[int, int], bank27: dict[int, int]
) -> tuple[bytes, list[tuple[int, int, int]], int, int]:
    if 0xFFFC not in bank0 or 0xFFFD not in bank0:
        raise ValueError("Intel HEX image is missing reset vector at $FFFC/$FFFD")
    entry_addr = bank0[0xFFFC] | (bank0[0xFFFD] << 8)
    segments = coalesce_segments(bank0)
    if len(segments) > 255:
        raise ValueError(f"Too many segments ({len(segments)})")

    payload_offset = HEADER_SIZE + len(segments) * SEG_ENTRY_SIZE
    total_payload = sum(len(p) for _, p in segments)
    packed_end = payload_offset + total_payload
    if packed_end > BANK_SIZE:
        raise ValueError(f"Packed Bank 0 payload ({packed_end} bytes) exceeds 64 KiB Flash bank")

    if bank27:
        xip_min = min(bank27)
        if packed_end > xip_min:
            raise ValueError(
                f"Packed Bank 0 payload ends at $27:{packed_end:04X}, overlapping XIP code at $27:{xip_min:04X}"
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

    for off, val in bank27.items():
        rom[off] = val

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


def verify_rom(rom: bytes, expected_bank0: dict[int, int], expected_bank27: dict[int, int]) -> None:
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
    assert unpacked == expected_bank0, "Unpacked Bank 0 RAM image does not match input HEX"
    assert entry_addr == (unpacked[0xFFFC] | (unpacked[0xFFFD] << 8)), "Entry vector mismatch"

    for off, val in expected_bank27.items():
        assert rom[off] == val, f"XIP Flash mismatch at $27:{off:04X}"


def main() -> int:
    repo_root = Path(__file__).resolve().parents[2]
    ap = argparse.ArgumentParser(description="Pack fuzix.hex into 64 KiB Flash Bank $27 ROM image")
    ap.add_argument("--in", dest="hex_in", type=Path, default=repo_root / "fuzix" / "build" / "fuzix.hex")
    ap.add_argument("--out", dest="rom_out", type=Path, default=repo_root / "build" / "rom" / "Fuzix_ROM.raw")
    args = ap.parse_args()

    bank0, bank27 = parse_intel_hex(args.hex_in)
    rom, meta, entry_addr, crc = pack_rom(bank0, bank27)
    verify_rom(rom, bank0, bank27)

    args.rom_out.parent.mkdir(parents=True, exist_ok=True)
    args.rom_out.write_bytes(rom)

    print(f"[OK] Packed {args.hex_in} -> {args.rom_out} ({len(rom)} bytes, Bank $27)")
    print(
        f"     Entry: $00:{entry_addr:04X}, Bank0 Segs: {len(meta)}, "
        f"Bank0 Copy: {sum(m[2] for m in meta)} bytes, XIP Flash: {len(bank27)} bytes, CRC16: 0x{crc:04X}"
    )
    for idx, (foff, dst, length) in enumerate(meta):
        print(f"     [{idx}] $27:{foff:04X} -> $00:{dst:04X}..${dst + length - 1:04X} ({length} bytes)")
    if bank27:
        print(
            f"     [XIP] $27:{min(bank27):04X}..$27:{max(bank27):04X} "
            f"({len(bank27)} bytes, {BANK_SIZE - 1 - max(bank27)} bytes free at top of Bank $27)"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
