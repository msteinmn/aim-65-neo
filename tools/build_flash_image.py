#!/usr/bin/env python3
"""Assemble all AIM-65 NEO ROM banks into a single 512 KiB SST39VF040 Flash image."""
from __future__ import annotations

import argparse
from pathlib import Path

FLASH_BASE = 0x200000
FLASH_SIZE = 512 * 1024  # 8 x 64 KiB banks ($200000-$27FFFF)

# (filename, absolute 24-bit Flash address, max_size_bytes, required)
FLASH_MAP: list[tuple[str, int, int, bool]] = [
    ("aim65_neo.raw",         0x200000, 0x5000, True),   # Bank $20: SD-DOS
    ("Bank20_Editor.raw",     0x205000, 0x3000, True),   # Bank $20: Editor
    ("Bank20_MonitorAPI.raw", 0x208000, 0x1000, True),   # Bank $20: Monitor API
    ("Bank20_Disasm.raw",     0x209000, 0x1000, True),   # Bank $20: Disassembler
    ("Bank20_Mnemonic.raw",   0x20A000, 0x1000, True),   # Bank $20: Mnemonic Entry
    ("Bank20_LineEditor.raw", 0x20B000, 0x1000, True),   # Bank $20: Line Editor
    ("Bank20_Monitor.raw",    0x20E000, 0x2000, True),   # Bank $20: Monitor + Vectors
    ("Basic_ROM.raw",         0x21B000, 0x2000, True),   # Bank $21: BASIC
    ("Assembler_ROM.raw",     0x21D000, 0x1000, True),   # Bank $21: Assembler
    ("Forth_ROM.raw",         0x22B000, 0x2000, True),   # Bank $22: Forth
    ("Mathpack_ROM.raw",      0x22D000, 0x1000, True),   # Bank $22: Mathpack
    ("PL65_ROM.raw",          0x23B000, 0x2000, True),   # Bank $23: PL/65
    ("Pascal16K_ROM.raw",     0x244000, 0x4000, True),   # Bank $24: Pascal P2-P5
    ("PascalP6_ROM.raw",      0x24B000, 0x1000, True),   # Bank $24: Pascal P6
    ("Math_ROM.raw",          0x250000, 0x10000, True),  # Bank $25: Shared Math ROM
    # Bank $26 ($260000-$26FFFF): Reserved / Erased (0xFF) for user & FLASHRAW
    ("Fuzix_ROM.raw",         0x270000, 0x10000, True),  # Bank $27: FUZIX Kernel ROM
]


def main() -> int:
    repo_root = Path(__file__).resolve().parents[1]
    ap = argparse.ArgumentParser(description="Build 512 KiB SST39VF040 Flash image")
    ap.add_argument("--rom-dir", type=Path, default=repo_root / "build" / "rom")
    ap.add_argument("--out", type=Path, default=repo_root / "build" / "rom" / "aim65_neo_flash_512k.bin")
    args = ap.parse_args()

    image = bytearray([0xFF] * FLASH_SIZE)
    occupied: list[tuple[int, int, str]] = []

    for fname, addr, max_len, required in FLASH_MAP:
        p = args.rom_dir / fname
        if not p.is_file():
            if required:
                raise FileNotFoundError(f"Required ROM missing: {p}")
            continue
        data = p.read_bytes()
        if len(data) > max_len:
            raise ValueError(f"{fname} ({len(data)} bytes) exceeds slot limit ({max_len} bytes)")
        off = addr - FLASH_BASE
        end = off + len(data)
        if off < 0 or end > FLASH_SIZE:
            raise ValueError(f"{fname} @ ${addr:06X} out of 512 KiB Flash range")
        for o_start, o_end, o_name in occupied:
            if off < o_end and end > o_start:
                raise ValueError(f"Overlap between {fname} and {o_name}")
        image[off:end] = data
        occupied.append((off, end, fname))
        print(f"  ${addr:06X}..${addr + len(data) - 1:06X}  {len(data):6d} B  {fname}")

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_bytes(image)
    used = sum(e - s for s, e, _ in occupied)
    print(f"[OK] Wrote {args.out} ({len(image)} bytes total, {used} bytes populated, Bank $26 erased 0xFF)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
