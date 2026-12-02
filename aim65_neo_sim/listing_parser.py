"""
NWasm65-Sim Listing Parser
Parses assembler .lst files into a fast-lookup map and resolves symbol addresses
from Calypsi .lst files, linker map files (.txt), and SD-DOS BSS headers.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Dict, List, Optional


class ListingMap:
    """
    Maps memory addresses to source code lines.

    Supports standard assembler listing formats where the address is
    typically the first field on the line.
    """

    def __init__(self) -> None:
        self._map: Dict[int, str] = {}
        self._addr_pattern = re.compile(r'^[\s]*\$?([0-9A-Fa-f]{4,8})\b')

    @classmethod
    def from_file(cls, filepath: str) -> "ListingMap":
        """Parse a listing file and return a populated ListingMap."""
        instance = cls()

        try:
            with open(filepath, 'r', encoding='utf-8', errors='ignore') as f:
                for line_num, line in enumerate(f, 1):
                    instance._parse_line(line.strip(), line_num)
        except FileNotFoundError:
            raise ValueError(f"Listing file not found: {filepath}")
        except Exception as e:
            raise ValueError(f"Error reading listing file {filepath}: {e}")

        return instance

    def _parse_line(self, line: str, line_num: int) -> None:
        if not line:
            return

        match = self._addr_pattern.match(line)
        if not match:
            return

        hex_str = match.group(1)

        try:
            addr = int(hex_str, 16)
        except ValueError:
            return

        self._map[addr] = line

    def get_source(self, addr: int) -> str:
        return self._map.get(addr, "")

    def __len__(self) -> int:
        return len(self._map)

    def __contains__(self, addr: int) -> bool:
        return addr in self._map


_MAP_EQ_RE = re.compile(r"^\s+([A-Za-z_][A-Za-z0-9_$]*)\s*=\s*([0-9A-Fa-f]{6})\b")
_SECTION_RE = re.compile(r"^\s*\d+\s+\.section\s+([A-Za-z0-9_]+)\b")
_DIRECTIVES = {
    ".section", ".public", ".extern", ".macro", ".endm",
    ".byte", ".word", ".long", ".ascii", ".space", ".equ", ".equlab",
}
_HEX_LINE_RE = re.compile(r"^\s*(?:\d+|\\)\s+([0-9A-Fa-f]{6})(?:\s+[0-9a-f.]+(?=\s|$))?\s*(.*)$")
_TEXT_LINE_RE = re.compile(r"^\s*\d+\s+(.*)$")
_LABEL_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_$]*):(?:\s+(.*))?$")
_BSS_SPACE_RE = re.compile(
    r"^\s*([A-Za-z_][A-Za-z0-9_$]*)(?::\s*|\s+)\.space\s+(\d+|0x[0-9A-Fa-f]+)\b"
)


def parse_linker_map_symbols(map_filepath: str) -> Dict[str, int]:
    symbols: Dict[str, int] = {}
    with open(map_filepath, "r", encoding="utf-8", errors="ignore") as f:
        for line in f:
            m = _MAP_EQ_RE.match(line)
            if m:
                symbols[m.group(1)] = int(m.group(2), 16)
    return symbols


def parse_bss_header_offsets(header_filepath: str) -> Dict[str, int]:
    offsets: Dict[str, int] = {}
    cur_off = 0
    with open(header_filepath, "r", encoding="utf-8", errors="ignore") as f:
        for raw_line in f:
            line = raw_line.split(";", 1)[0].strip()
            if not line:
                continue
            m = _BSS_SPACE_RE.match(line)
            if m:
                offsets[m.group(1)] = cur_off
                cur_off += int(m.group(2), 0)
    return offsets


def _extract_label(code_part: str) -> Optional[str]:
    code = code_part.split(";", 1)[0].strip()
    if not code or code.startswith(("#", ".")):
        return None
    lm = _LABEL_RE.match(code)
    if not lm:
        return None
    tok = lm.group(1)
    after = (lm.group(2) or "").strip()
    after_tok = after.split()[0].lower() if after else ""
    if after_tok in (".equ", ".equlab", ".macro"):
        return None
    if tok in ("SYS_ENTER", "SYS_EXIT") or tok.lower() in _DIRECTIVES:
        return None
    return tok


def parse_symbols(
    filepath: str,
    base_addr: int = 0x200000,
    section_bases: Optional[Dict[str, int]] = None,
) -> Dict[str, int]:
    bases = dict(section_bases or {})
    symbols: Dict[str, int] = {}
    cur_section = "default"
    pending_labels: List[str] = []

    with open(filepath, "r", encoding="utf-8", errors="ignore") as f:
        for raw_line in f:
            sec_m = _SECTION_RE.match(raw_line)
            if sec_m:
                cur_section = sec_m.group(1)
                pending_labels.clear()
                continue

            hm = _HEX_LINE_RE.match(raw_line)
            if hm:
                offset = int(hm.group(1), 16)
                sec_base = bases.get(cur_section, base_addr)
                full_addr = sec_base + offset
                for pl in pending_labels:
                    symbols[pl] = full_addr
                pending_labels.clear()
                lbl = _extract_label(hm.group(2))
                if lbl:
                    symbols[lbl] = full_addr
                continue

            tm = _TEXT_LINE_RE.match(raw_line)
            if tm:
                lbl = _extract_label(tm.group(1))
                if lbl:
                    pending_labels.append(lbl)

    return symbols


def load_sd_dos_symbols(
    lst_path: str = "build/obj/AIM-65-SD-DOS.lst",
    map_path: str = "build/rom/aim65_neo.txt",
    bss_header_path: str = "include/SD-DOS-Variables.h",
) -> Dict[str, int]:
    root = Path(lst_path).resolve().parent.parent.parent
    hdr_file = Path(bss_header_path)
    if not hdr_file.is_file():
        hdr_file = root / "include" / "SD-DOS-Variables.h"

    map_syms = parse_linker_map_symbols(map_path)
    bss_offsets = parse_bss_header_offsets(str(hdr_file))

    bss_base = 0x1F0000
    if "SD_OUT_NAME" in map_syms and "SD_OUT_NAME" in bss_offsets:
        bss_base = map_syms["SD_OUT_NAME"] - bss_offsets["SD_OUT_NAME"]

    resolved: Dict[str, int] = {name: bss_base + off for name, off in bss_offsets.items()}

    # sd_dos_rom starts at $200000 (Bank20_SD_DOS); avoid anchoring on macro-expanded DUMP_ENTRY
    rom_base = (map_syms["DUMP_ENTRY"] & 0xFF0000) if "DUMP_ENTRY" in map_syms else 0x200000

    rom_syms = parse_symbols(
        lst_path,
        base_addr=rom_base,
        section_bases={"sd_dos_rom": rom_base, "sd_dos_bss": bss_base},
    )
    resolved.update(rom_syms)
    resolved.update(map_syms)

    zp_lst = Path(lst_path).resolve().parent / "zpage_shared.lst"
    if not zp_lst.is_file():
        zp_lst = root / "build" / "obj" / "zpage_shared.lst"
    if zp_lst.is_file():
        zp_raw = parse_symbols(str(zp_lst), base_addr=0, section_bases={"direct_page": 0})
        zp_base = 0x0000D0
        for anchor, off in zp_raw.items():
            if anchor in map_syms:
                zp_base = map_syms[anchor] - off
                break
        for name, off in zp_raw.items():
            resolved[name] = zp_base + off

    return resolved
