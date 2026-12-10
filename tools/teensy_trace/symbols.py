"""
Repo-tree symbol & source resolver for AIM-65 NEO (Calypsi 65816).
Tracks ordered (object_file, section_name) placement chunks from build/rom/aim65_neo.txt
and pairs them 1-to-1 with .section blocks in build/obj/**/*.lst.
"""
from __future__ import annotations

import bisect
import re
from pathlib import Path
from typing import Dict, List, Optional, Tuple

MMIO_MAP: List[Tuple[int, int, str]] = [
    (0x00A000, 0x00A03F, "IO/CFG1"),
    (0x00A040, 0x00A07F, "IO/CFG2"),
    (0x00A080, 0x00A0BF, "IO/KBD"),
    (0x00A0E0, 0x00A0E7, "IO/SD"),
    (0x00A800, 0x00A83F, "IO/VIA"),
    (0x00A840, 0x00A87F, "IO/FPU"),
    (0x00A900, 0x00A9FF, "IO/UART"),
    (0x001020, 0x00105F, "MATH_DP"),
]

SYM_EQ_RE = re.compile(r"^\s+([A-Za-z_][A-Za-z0-9_.$]*)\s*=\s*([0-9a-fA-F]{4,6})\s*$")
DEFINE_RE = re.compile(r"^\s*#define\s+([A-Za-z_][A-Za-z0-9_]*)\s+(?:0x|\$)([0-9a-fA-F]+)")

MAP_IN_SEC_RE = re.compile(r"in section '([^']+)'")
MAP_SEC_HDR_RE = re.compile(r"^Section '([^']+)'")
MAP_PLACED_RE = re.compile(r"placed at address ([0-9a-fA-F]{4,6})-([0-9a-fA-F]{4,6})")
MAP_OBJ_RE = re.compile(r"^\((build/obj/[^ )]+)\.o\s+unit\s+\d+\s+section\s+index\s+(\d+)\)")

LST_SECTION_RE = re.compile(r"^\d+\s+\.section\s+([A-Za-z0-9_.$]+)", re.IGNORECASE)
LST_CODE_LBL_RE = re.compile(
    r"^\d+\s+([0-9a-fA-F]{6})\s+[0-9a-fA-F.]{2,16}\s+([A-Za-z_][A-Za-z0-9_.$]*):?(?:\s|$)"
)
LST_SOLO_LBL_RE = re.compile(r"^\d+\s+([A-Za-z_][A-Za-z0-9_.$]*):\s*(?:;.*)?$")
LST_ANY_OFFSET_RE = re.compile(r"^\d+\s+([0-9a-fA-F]{6})\s+")

MNEMONICS = {
    "ADC", "AND", "ASL", "BCC", "BCS", "BEQ", "BIT", "BMI", "BNE", "BPL", "BRA", "BRK",
    "BRL", "BVC", "BVS", "CLC", "CLD", "CLI", "CLV", "CMP", "COP", "CPX", "CPY", "DEC",
    "DEX", "DEY", "EOR", "INC", "INX", "INY", "JML", "JMP", "JSL", "JSR", "LDA", "LDX",
    "LDY", "LSR", "MVN", "MVP", "NOP", "ORA", "PEA", "PEI", "PER", "PHA", "PHB", "PHD",
    "PHK", "PHP", "PHX", "PHY", "PLA", "PLB", "PLD", "PLP", "PLX", "PLY", "REP", "ROL",
    "ROR", "RTI", "RTL", "RTS", "SBC", "SEC", "SED", "SEI", "SEP", "STA", "STP", "STX",
    "STY", "STZ", "TAX", "TAY", "TCD", "TCS", "TDC", "TRB", "TSB", "TSC", "TSX", "TXA",
    "TXS", "TXY", "TYA", "TYX", "WAI", "WDM", "XBA", "XCE",
}


class SymbolTable:
    def __init__(self, repo_root: Path) -> None:
        self.repo_root = repo_root
        self.addr_to_name: Dict[int, str] = {}
        self.name_to_addr: Dict[str, int] = {}
        self._lower_to_addr: Dict[str, int] = {}
        self._sorted_addrs: List[int] = []
        self.loaded_sources: List[str] = []
        self.load_defaults()

    def _add(self, name: str, addr: int, prefer: bool = False) -> None:
        addr &= 0xFFFFFF
        if not name or name.upper() in MNEMONICS or name.startswith("."):
            return
        existing = self.addr_to_name.get(addr)
        if existing is None or prefer or ("$" in existing and "$" not in name):
            self.addr_to_name[addr] = name
        if name not in self.name_to_addr or prefer:
            self.name_to_addr[name] = addr
            self._lower_to_addr[name.lower()] = addr

    def load_defaults(self) -> None:
        # Ordered list of (sec_idx, base_addr) per (obj_stem, section_name)
        sec_chunks: Dict[Tuple[str, str], List[Tuple[int, int]]] = {}
        in_defines_block = False

        # 1. Parse Calypsi linker map: build/rom/aim65_neo.txt
        map_file = self.repo_root / "build" / "rom" / "aim65_neo.txt"
        if map_file.is_file():
            cur_sec: Optional[str] = None
            cur_base: Optional[int] = None
            for line in map_file.read_text(encoding="utf-8", errors="replace").splitlines():
                stripped = line.strip()
                if not stripped:
                    cur_sec = None
                    cur_base = None
                    in_defines_block = False
                    continue

                if stripped == "Defines:":
                    in_defines_block = True
                    continue
                elif stripped in ("References:", "Referenced from:"):
                    in_defines_block = False
                    continue

                if not line.startswith(" ") and not line.startswith("\t") and not line.startswith("("):
                    in_defines_block = False
                    m_in = MAP_IN_SEC_RE.search(line)
                    m_hdr = MAP_SEC_HDR_RE.match(line)
                    if m_in:
                        cur_sec = m_in.group(1)
                        cur_base = None
                    elif m_hdr:
                        cur_sec = m_hdr.group(1)
                        cur_base = None

                m_pl = MAP_PLACED_RE.search(line)
                if m_pl and cur_sec:
                    cur_base = int(m_pl.group(1), 16)

                # Only match the block's OWN (build/obj/...o unit X section index Y) header line (unindented)
                if line.startswith("(") and cur_sec is not None and cur_base is not None:
                    m_obj = MAP_OBJ_RE.match(stripped)
                    if m_obj:
                        obj_stem = m_obj.group(1)
                        sec_idx = int(m_obj.group(2))
                        sec_chunks.setdefault((obj_stem, cur_sec), []).append((sec_idx, cur_base))

                if in_defines_block:
                    m_eq = SYM_EQ_RE.match(line)
                    if m_eq:
                        self._add(m_eq.group(1), int(m_eq.group(2), 16), prefer=True)

            self.loaded_sources.append(str(map_file.relative_to(self.repo_root)))

        # Sort each (obj_stem, sec_name) chunk list by Calypsi section index (2, 3, 4...)
        sec_bases_ordered: Dict[Tuple[str, str], List[int]] = {}
        for key, items in sec_chunks.items():
            items_sorted = sorted(items, key=lambda x: x[0])
            sec_bases_ordered[key] = [addr for _, addr in items_sorted]

        # 2. Parse generated C symbol headers
        for rel in ("build/calypsi/rom_syms.h", "build/calypsi/math_syms.h"):
            hp = self.repo_root / rel
            if hp.is_file():
                for line in hp.read_text(encoding="utf-8", errors="replace").splitlines():
                    m = DEFINE_RE.match(line)
                    if m:
                        self._add(m.group(1), int(m.group(2), 16), prefer=True)
                self.loaded_sources.append(rel)

        # 3. Parse ALL build/obj/**/*.lst files
        # Note: In Calypsi .lst files, multiple `.section foo` directives with the SAME name
        # in one assembly file are merged by the assembler into ONE object section (continuous offsets)!
        obj_dir = self.repo_root / "build" / "obj"
        lst_label_count = 0
        if obj_dir.is_dir():
            for lp in sorted(obj_dir.rglob("*.lst")):
                rel_stem = lp.relative_to(self.repo_root).with_suffix("").as_posix()
                cur_base: Optional[int] = None
                pending_solo: List[str] = []

                for line in lp.read_text(encoding="utf-8", errors="replace").splitlines():
                    ms = LST_SECTION_RE.match(line)
                    if ms:
                        sec_name = ms.group(1)
                        bases = sec_bases_ordered.get((rel_stem, sec_name))
                        cur_base = bases[0] if bases else None
                        pending_solo.clear()
                        continue

                    if cur_base is None:
                        continue

                    msolo = LST_SOLO_LBL_RE.match(line)
                    if msolo:
                        pending_solo.append(msolo.group(1))
                        continue

                    if pending_solo:
                        moff = LST_ANY_OFFSET_RE.match(line)
                        if moff:
                            addr = cur_base + int(moff.group(1), 16)
                            for lbl in pending_solo:
                                self._add(lbl, addr)
                                lst_label_count += 1
                            pending_solo.clear()

                    mc = LST_CODE_LBL_RE.match(line)
                    if mc:
                        off = int(mc.group(1), 16)
                        lbl = mc.group(2)
                        if lbl.upper() not in MNEMONICS:
                            self._add(lbl, cur_base + off)
                            lst_label_count += 1

            if lst_label_count:
                self.loaded_sources.append(f"build/obj/**/*.lst ({lst_label_count} labels)")

        self._sorted_addrs = sorted(self.addr_to_name.keys())

    def region_for(self, addr24: int, rom_cs_n: bool = True, ram_cs0_n: bool = True, t_cs_n: bool = True) -> str:
        if not t_cs_n or (0x00A840 <= addr24 <= 0x00A87F):
            return "IO/FPU"
        for lo, hi, tag in MMIO_MAP:
            if lo <= addr24 <= hi:
                return tag
        if not rom_cs_n or (0x200000 <= addr24 <= 0x27FFFF):
            return "FLASH"
        if not ram_cs0_n or (0x000000 <= addr24 <= 0x07FFFF):
            return "SRAM0"
        if 0x080000 <= addr24 <= 0x1FFFFF:
            return "SRAM+"
        return "UNMAP"

    def resolve(self, addr24: int, rom_cs_n: bool = True) -> Optional[str]:
        lookup = addr24 & 0xFFFFFF
        res = self._resolve_exact_or_near(lookup)
        if res and "+" not in res:
            return res
        if 0x00E000 <= lookup <= 0x00FFFF:
            alt = self._resolve_exact_or_near(0x200000 | (lookup & 0xFFFF))
            if alt and (res is None or "+" not in alt):
                return alt
        elif 0x20E000 <= lookup <= 0x20FFFF:
            alt = self._resolve_exact_or_near(lookup & 0xFFFF)
            if alt and (res is None or "+" not in alt):
                return alt
        return res

    def _resolve_exact_or_near(self, addr: int) -> Optional[str]:
        if addr in self.addr_to_name:
            return self.addr_to_name[addr]
        if not self._sorted_addrs:
            return None
        pos = bisect.bisect_right(self._sorted_addrs, addr) - 1
        if pos >= 0:
            base = self._sorted_addrs[pos]
            if (base >> 16) == (addr >> 16) and (addr - base) < 0x80:
                return f"{self.addr_to_name[base]}+${addr - base:X}"
        return None

    def lookup(self, text: str) -> Optional[int]:
        s = text.strip()
        if not s:
            return None
        s_sym = s.strip(":")
        if s_sym in self.name_to_addr:
            return self.name_to_addr[s_sym]
        low = s_sym.lower()
        if low in self._lower_to_addr:
            return self._lower_to_addr[low]
        cleaned = s.replace(":", "").replace("$", "").replace("0x", "").replace("0X", "")
        try:
            return int(cleaned, 16) & 0xFFFFFF
        except ValueError:
            return None
