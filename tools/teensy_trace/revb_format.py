"""
Rev B IMXRT1062 (Teensy 4.1 NE) RawBusSample encoder/decoder and .neotrace file I/O.

Each bus cycle is stored as 20 bytes (5 x uint32 little-endian):
  lo_g6: GPIO6_PSR during SYS_PH2 == 0 (BA0-BA7 in bits 23:16)
  hi_g6: GPIO6_PSR during SYS_PH2 == 1 (D0-D7 [23:16], A0-A7 [31:24], A8-A9 [13:12])
  hi_g7: GPIO7_PSR during SYS_PH2 == 1 (A12-A15 [15:12], /T_CS [3], /ROM_CS [0], FLASH_A16..18 [10,17,16])
  hi_g8: GPIO8_PSR during SYS_PH2 == 1 (A10 [18], RWB [23], /OEB [22])
  hi_g9: GPIO9_PSR during SYS_PH2 == 1 (A11 [31], VPA [4], VDA [5], E_Flag [6], /RESB [8], RAM_CS0 [7])
"""
from __future__ import annotations

import json
import struct
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Tuple

SAMPLE_STRUCT = struct.Struct("<5I")
SAMPLE_SIZE = SAMPLE_STRUCT.size  # 20 bytes
MAGIC = b"NEOTRC01"


@dataclass
class DecodedCycle:
    idx: int
    addr24: int
    data: int
    bank_raw: int
    rwb: bool
    vpa: bool
    vda: bool
    emu: bool
    resb: bool
    rom_cs_n: bool
    ram_cs0_n: bool
    t_cs_n: bool
    flash_bank: int

    @property
    def cycle_type(self) -> str:
        if self.vpa and self.vda:
            return "OP"
        if self.vpa and not self.vda:
            return "OPR"
        if not self.vpa and self.vda:
            return "DAT"
        return "IO"


def pack_sample(
    addr24: int,
    data: int,
    rwb: bool = True,
    vpa: bool = False,
    vda: bool = False,
    emu: bool = False,
    resb: bool = True,
    rom_cs_n: bool = True,
    ram_cs0_n: bool = True,
    t_cs_n: bool = True,
    flash_bank: int = 0,
) -> bytes:
    """Pack a logical 65C816 bus cycle into the exact 20-byte Rev B RawBusSample."""
    bank = (addr24 >> 16) & 0xFF
    a0_7 = addr24 & 0xFF
    a8_9 = (addr24 >> 8) & 0x03
    a10 = (addr24 >> 10) & 0x01
    a11 = (addr24 >> 11) & 0x01
    a12 = (addr24 >> 12) & 0x01
    a13 = (addr24 >> 13) & 0x01
    a14 = (addr24 >> 14) & 0x01
    a15 = (addr24 >> 15) & 0x01

    lo_g6 = (bank << 16) | (a0_7 << 24) | (a8_9 << 12)
    hi_g6 = (1 << 2) | ((data & 0xFF) << 16) | (a0_7 << 24) | (a8_9 << 12)

    hi_g7 = (
        (a12 << 15)
        | (a13 << 14)
        | (a14 << 13)
        | (a15 << 12)
        | ((1 if t_cs_n else 0) << 3)
        | ((1 if rom_cs_n else 0) << 0)
        | (((flash_bank >> 0) & 1) << 10)
        | (((flash_bank >> 1) & 1) << 17)
        | (((flash_bank >> 2) & 1) << 16)
    )
    hi_g8 = (a10 << 18) | ((1 if rwb else 0) << 23) | ((0 if rwb else 1) << 22)
    hi_g9 = (
        (a11 << 31)
        | ((1 if vpa else 0) << 4)
        | ((1 if vda else 0) << 5)
        | ((1 if emu else 0) << 6)
        | ((1 if ram_cs0_n else 0) << 7)
        | ((1 if resb else 0) << 8)
    )
    return SAMPLE_STRUCT.pack(lo_g6, hi_g6, hi_g7, hi_g8, hi_g9)


def unpack_sample(raw: bytes, idx: int = 0) -> DecodedCycle:
    """Unpack a 20-byte Rev B RawBusSample into a DecodedCycle."""
    lo_g6, hi_g6, hi_g7, hi_g8, hi_g9 = SAMPLE_STRUCT.unpack(raw)

    bank_raw = (lo_g6 >> 16) & 0xFF
    data = (hi_g6 >> 16) & 0xFF
    a0_7 = (hi_g6 >> 24) & 0xFF
    a8_9 = (hi_g6 >> 12) & 0x03
    a10 = (hi_g8 >> 18) & 0x01
    a11 = (hi_g9 >> 31) & 0x01
    a12 = (hi_g7 >> 15) & 0x01
    a13 = (hi_g7 >> 14) & 0x01
    a14 = (hi_g7 >> 13) & 0x01
    a15 = (hi_g7 >> 12) & 0x01

    addr16 = (
        a0_7
        | (a8_9 << 8)
        | (a10 << 10)
        | (a11 << 11)
        | (a12 << 12)
        | (a13 << 13)
        | (a14 << 14)
        | (a15 << 15)
    )
    emu = bool((hi_g9 >> 6) & 1)
    eff_bank = 0x00 if emu else bank_raw
    addr24 = (eff_bank << 16) | addr16

    rwb = bool((hi_g8 >> 23) & 1)
    vpa = bool((hi_g9 >> 4) & 1)
    vda = bool((hi_g9 >> 5) & 1)
    ram_cs0_n = bool((hi_g9 >> 7) & 1)
    resb = bool((hi_g9 >> 8) & 1)
    t_cs_n = bool((hi_g7 >> 3) & 1)
    rom_cs_n = bool((hi_g7 >> 0) & 1)
    flash_bank = (
        (((hi_g7 >> 10) & 1) << 0)
        | (((hi_g7 >> 17) & 1) << 1)
        | (((hi_g7 >> 16) & 1) << 2)
    )
    return DecodedCycle(
        idx=idx,
        addr24=addr24,
        data=data,
        bank_raw=bank_raw,
        rwb=rwb,
        vpa=vpa,
        vda=vda,
        emu=emu,
        resb=resb,
        rom_cs_n=rom_cs_n,
        ram_cs0_n=ram_cs0_n,
        t_cs_n=t_cs_n,
        flash_bank=flash_bank,
    )


def save_neotrace(path: str | Path, raw_bytes: bytes, meta: Dict) -> None:
    hdr = json.dumps(meta, separators=(",", ":")).encode("utf-8")
    with open(path, "wb") as f:
        f.write(MAGIC)
        f.write(struct.pack("<I", len(hdr)))
        f.write(hdr)
        f.write(raw_bytes)


def load_neotrace(path: str | Path) -> Tuple[Dict, List[DecodedCycle]]:
    data = Path(path).read_bytes()
    if not data.startswith(MAGIC):
        raise ValueError(f"Invalid .neotrace file: {path}")
    hdr_len = struct.unpack("<I", data[8:12])[0]
    meta = json.loads(data[12 : 12 + hdr_len].decode("utf-8"))
    payload = data[12 + hdr_len :]
    count = len(payload) // SAMPLE_SIZE
    cycles = [
        unpack_sample(payload[i * SAMPLE_SIZE : (i + 1) * SAMPLE_SIZE], idx=i)
        for i in range(count)
    ]
    return meta, cycles
