#!/usr/bin/env python3
"""
dis6502_calypsi.py

Recursive-descent 6502 ROM disassembler targeting Calypsi as65816
projects (Bank 0 Native/Emulation Mode).

Features:
  - Calypsi as65816 syntax (.section, .extern, .equlab, dp:)
  - 0x hex formatting throughout
  - Byte-exact opcode width preservation (dp: vs 16-bit absolute) for CRC matching
  - Optional Monitor symbol map (ORIG_ADDR, LABEL [, NEW_TRAMPOLINE_ADDR]) that
    emits .extern declarations so the linker resolves live Monitor addresses
  - Unique section-based entry symbols (<SECTION>_START) in unified builds to avoid
    duplicate START collisions, while preserving START in --parity mode
  - Automatic .equlab placeholder generation (MON_Exxx) when unmapped or in --parity mode
  - Categorized .equlab tables (Zero Page + SD-DOS collision warnings, Page 1,
    System RAM, VIA/RIOT I/O)
  - Support for --entry, --data, --word-table, --rts-table (ADDR-1), and --op-table
  - Optional standalone Calypsi .scm linker file generation (--scm-out)
"""

import sys
import argparse
from collections import deque


# ============================================================
# 6502 Opcode Table
# ============================================================

OP = {}

def add(op, mn, mode, ln):
    OP[op] = (mn, mode, ln)


# Implied
for op, mn in [
    (0x00, "brk"), (0x08, "php"), (0x18, "clc"), (0x28, "plp"),
    (0x38, "sec"), (0x40, "rti"), (0x48, "pha"), (0x58, "cli"),
    (0x60, "rts"), (0x68, "pla"), (0x78, "sei"), (0x88, "dey"),
    (0x8A, "txa"), (0x98, "tya"), (0x9A, "txs"), (0xA8, "tay"),
    (0xAA, "tax"), (0xB8, "clv"), (0xBA, "tsx"), (0xC8, "iny"),
    (0xCA, "dex"), (0xD8, "cld"), (0xE8, "inx"), (0xEA, "nop"),
    (0xF8, "sed"),
]:
    add(op, mn, "IMP", 1)

# Accumulator
for op, mn in [
    (0x0A, "asl"),
    (0x2A, "rol"),
    (0x4A, "lsr"),
    (0x6A, "ror"),
]:
    add(op, mn, "ACC", 1)

# Immediate
for op, mn in [
    (0x09, "ora"), (0x29, "and"), (0x49, "eor"), (0x69, "adc"),
    (0xA0, "ldy"), (0xA2, "ldx"), (0xA9, "lda"), (0xC0, "cpy"),
    (0xC9, "cmp"), (0xE0, "cpx"), (0xE9, "sbc"),
]:
    add(op, mn, "IMM", 2)

# Zero Page
for op, mn in [
    (0x05, "ora"), (0x06, "asl"), (0x24, "bit"), (0x25, "and"),
    (0x26, "rol"), (0x45, "eor"), (0x46, "lsr"), (0x65, "adc"),
    (0x66, "ror"), (0x84, "sty"), (0x85, "sta"), (0x86, "stx"),
    (0xA4, "ldy"), (0xA5, "lda"), (0xA6, "ldx"), (0xC4, "cpy"),
    (0xC5, "cmp"), (0xC6, "dec"), (0xE4, "cpx"), (0xE5, "sbc"),
    (0xE6, "inc"),
]:
    add(op, mn, "ZP", 2)

# Zero Page,X
for op, mn in [
    (0x15, "ora"), (0x16, "asl"), (0x35, "and"), (0x36, "rol"),
    (0x55, "eor"), (0x56, "lsr"), (0x75, "adc"), (0x76, "ror"),
    (0x95, "sta"), (0xB4, "ldy"), (0xB5, "lda"), (0xD5, "cmp"),
    (0xD6, "dec"), (0xF5, "sbc"), (0xF6, "inc"),
]:
    add(op, mn, "ZPX", 2)

# Zero Page,Y
add(0x96, "stx", "ZPY", 2)
add(0xB6, "ldx", "ZPY", 2)

# Absolute
for op, mn in [
    (0x0D, "ora"), (0x0E, "asl"), (0x20, "jsr"), (0x2C, "bit"),
    (0x2D, "and"), (0x2E, "rol"), (0x4C, "jmp"), (0x4D, "eor"),
    (0x4E, "lsr"), (0x6D, "adc"), (0x6E, "ror"), (0x8C, "sty"),
    (0x8D, "sta"), (0x8E, "stx"), (0xAC, "ldy"), (0xAD, "lda"),
    (0xAE, "ldx"), (0xCD, "cmp"), (0xCE, "dec"), (0xEC, "cpx"),
    (0xED, "sbc"), (0xEE, "inc"),
]:
    add(op, mn, "ABS", 3)

# Absolute,X
for op, mn in [
    (0x1D, "ora"), (0x1E, "asl"), (0x3D, "and"), (0x3E, "rol"),
    (0x5D, "eor"), (0x5E, "lsr"), (0x7D, "adc"), (0x7E, "ror"),
    (0x9D, "sta"), (0xBC, "ldy"), (0xBD, "lda"), (0xDD, "cmp"),
    (0xDE, "dec"), (0xFD, "sbc"), (0xFE, "inc"),
]:
    add(op, mn, "ABX", 3)

# Absolute,Y
for op, mn in [
    (0x19, "ora"), (0x39, "and"), (0x59, "eor"), (0x79, "adc"),
    (0x99, "sta"), (0xB9, "lda"), (0xBE, "ldx"), (0xD9, "cmp"),
    (0xF9, "sbc"),
]:
    add(op, mn, "ABY", 3)

# Indirect
add(0x6C, "jmp", "IND", 3)

# (zp,X)
for op, mn in [
    (0x01, "ora"), (0x21, "and"), (0x41, "eor"), (0x61, "adc"),
    (0x81, "sta"), (0xA1, "lda"), (0xC1, "cmp"), (0xE1, "sbc"),
]:
    add(op, mn, "INX", 2)

# (zp),Y
for op, mn in [
    (0x11, "ora"), (0x31, "and"), (0x51, "eor"), (0x71, "adc"),
    (0x91, "sta"), (0xB1, "lda"), (0xD1, "cmp"), (0xF1, "sbc"),
]:
    add(op, mn, "INY", 2)

# Relative branches
for op, mn in [
    (0x10, "bpl"), (0x30, "bmi"), (0x50, "bvc"), (0x70, "bvs"),
    (0x90, "bcc"), (0xB0, "bcs"), (0xD0, "bne"), (0xF0, "beq"),
]:
    add(op, mn, "REL", 2)


# ============================================================
# Parsing & Formatting Helpers
# ============================================================

def parse_hex(s):
    s = s.strip().replace("$", "").replace("0x", "").replace("0X", "")
    return int(s, 16)


def parse_range(s):
    if "-" in s:
        a, b = s.split("-", 1)
        return parse_hex(a), parse_hex(b)
    v = parse_hex(s)
    return v, v


def s8(v):
    return v - 256 if v & 0x80 else v


def load_monitor_map(path):
    """
    Loads a 2-column Monitor symbol map file:
        ORIG_ADDR, LABEL
    Maps original Monitor ROM addresses to their public linker symbol names.
    """
    mapping = {}
    if not path:
        return mapping

    with open(path, "r") as f:
        for line_no, raw_line in enumerate(f, 1):
            line = raw_line.strip()
            if not line or line.startswith("#") or line.startswith(";"):
                continue
            for comment_char in ("#", ";"):
                if comment_char in line:
                    line = line.split(comment_char, 1)[0].strip()
            if not line:
                continue

            parts = [p.strip() for p in line.replace(",", " ").split() if p.strip()]
            if len(parts) < 2:
                print(
                    f"; WARNING: ignoring malformed map line {line_no}: {raw_line.strip()}",
                    file=sys.stderr,
                )
                continue

            orig_addr = parse_hex(parts[0])
            label = parts[1]
            mapping[orig_addr] = (label, orig_addr, True)

    return mapping


def is_sddos_zp_collision(zp_addr):
    return (0xD0 <= zp_addr <= 0xD6) or (0xFB <= zp_addr <= 0xFE)


def zp_symbol_name(addr):
    return f"ZP_{addr:02X}"


def page1_symbol_name(addr):
    return f"STK_{addr:04X}"


def io_symbol_name(addr):
    return f"IO_{addr:04X}"


# ============================================================
# Linker Script Generator
# ============================================================

def write_standalone_scm(scm_path, base, size, section_name):
    end_addr = base + size - 1
    content = f""";; Standalone Calypsi linker script generated by dis6502_calypsi.py
;; Target: Bank 0 ROM (0x{base:04X} - 0x{end_addr:04X})

(define memories
  '(
    (memory DirectPage
      (address (#x000000 . #x0000ff))
      (type ram)
      (qualifier near)
      (section direct_page))

    (memory HardwareStack
      (address (#x000100 . #x0001ff))
      (type ram)
      (qualifier near)
      (section stack))

    (memory Bank0RAM
      (address (#x000200 . #x009fff))
      (type ram)
      (qualifier near)
      (section data bss))

    (memory LanguageROM
      (address (#x{base:06x} . #x{end_addr:06x}))
      (type rom)
      (qualifier near)
      (section {section_name} root rodata data_init_table))
  )
)
"""
    with open(scm_path, "w") as f:
        f.write(content)


# ============================================================
# Main
# ============================================================

def main():
    ap = argparse.ArgumentParser(
        description="Recursive-descent 6502 ROM disassembler for Calypsi as65816."
    )

    ap.add_argument("binfile", help="raw binary ROM image, e.g. R3224.bin")
    ap.add_argument("base", help="ROM base address in hex, e.g. B000 or 0xB000")

    ap.add_argument(
        "--entry",
        action="append",
        default=[],
        help="additional code entry address in hex; may be used multiple times",
    )
    ap.add_argument(
        "--parity",
        action="store_true",
        help="emit .equlab with original 0xExxx addresses and START label for SHA-256 parity checks",
    )
    ap.add_argument(
        "--data",
        action="append",
        default=[],
        help="force raw byte range (e.g. DF4E-DFA7); may be used multiple times",
    )
    ap.add_argument(
        "--word-table",
        action="append",
        default=[],
        help="16-bit pointer table range (e.g. B010-B02F); targets are labeled and traced",
    )
    ap.add_argument(
        "--rts-table",
        action="append",
        default=[],
        help="16-bit RTS-trick (ADDR-1) jump table range; targets (word+1) are traced",
    )
    ap.add_argument(
        "--op-table",
        action="append",
        default=[],
        help="Range START-END (hex) of 3-byte [byte, rts_lo, rts_hi] operator dispatch tables",
    )
    ap.add_argument(
        "--noreturn-jsr",
        action="append",
        default=[],
        help="target address of JSR subroutines that do not return inline (e.g. p-code/dispatch interpreters)",
    )
    ap.add_argument(
        "--inline1-jsr",
        action="append",
        default=[],
        help="target address of JSR subroutines followed by 1 inline parameter byte that do not return",
    )
    ap.add_argument(
        "--monitor-map",
        default=None,
        help="optional 2- or 3-column map file: ORIG_ADDR, LABEL [, NEW_TRAMPOLINE_ADDR]",
    )
    ap.add_argument(
        "--section",
        default="rom_code",
        help="Calypsi .section name (default: rom_code)",
    )
    ap.add_argument(
        "--start-symbol",
        default=None,
        help="override public entry symbol name (default: START in --parity mode, else <SECTION>_START)",
    )
    ap.add_argument(
        "--scm-out",
        default=None,
        help="optional path to write a matching standalone Calypsi .scm linker script",
    )
    ap.add_argument(
        "--out",
        default=None,
        help="output assembly file; if omitted, output goes to stdout",
    )

    args = ap.parse_args()

    base = parse_hex(args.base)
    monitor_map = load_monitor_map(args.monitor_map)

    noreturn_jsrs = {parse_hex(a) for a in args.noreturn_jsr}
    inline1_jsrs  = {parse_hex(a) for a in args.inline1_jsr}

    with open(args.binfile, "rb") as f:
        rom = f.read()

    size = len(rom)
    rom_lo = base
    rom_hi = base + size - 1

    out = open(args.out, "w") if args.out else sys.stdout

    def emit(s=""):
        print(s, file=out)

    def in_rom_addr(addr):
        return rom_lo <= addr <= rom_hi

    def in_rom_off(off):
        return 0 <= off < size

    def addr_to_off(addr):
        return addr - base

    def off_to_addr(off):
        return base + off

    # --------------------------------------------------------
    # Parse Forced Data, Word Tables, and RTS Tables
    # --------------------------------------------------------

    forced_data = set()
    word_tables = {}  # offset -> (target_addr, is_rts_trick)

    for rng in args.data:
        start_addr, end_addr = parse_range(rng)
        if start_addr > end_addr:
            start_addr, end_addr = end_addr, start_addr
        for off in range(max(0, addr_to_off(start_addr)), min(size - 1, addr_to_off(end_addr)) + 1):
            forced_data.add(off)

    def register_pointer_tables(ranges, is_rts):
        extra_entries = []
        for rng in ranges:
            start_addr, end_addr = parse_range(rng)
            if start_addr > end_addr:
                start_addr, end_addr = end_addr, start_addr
            off = max(0, addr_to_off(start_addr))
            end_off = min(size - 2, addr_to_off(end_addr))
            while off <= end_off:
                raw_word = rom[off] | (rom[off + 1] << 8)
                target = (raw_word + 1) & 0xFFFF if is_rts else raw_word
                word_tables[off] = (target, is_rts)
                forced_data.add(off)
                forced_data.add(off + 1)
                if in_rom_addr(target):
                    extra_entries.append(target)
                off += 2
        return extra_entries

    table_entries = []
    table_entries.extend(register_pointer_tables(args.word_table, is_rts=False))
    table_entries.extend(register_pointer_tables(args.rts_table, is_rts=True))

    for rng in args.op_table:
        start_addr, end_addr = parse_range(rng)
        if start_addr > end_addr:
            start_addr, end_addr = end_addr, start_addr
        off = max(0, addr_to_off(start_addr))
        end_off = min(size - 3, addr_to_off(end_addr))
        while off <= end_off:
            raw_word = rom[off + 1] | (rom[off + 2] << 8)
            target = (raw_word + 1) & 0xFFFF
            forced_data.add(off)
            word_tables[off + 1] = (target, True)
            forced_data.add(off + 1)
            forced_data.add(off + 2)
            if in_rom_addr(target):
                table_entries.append(target)
            off += 3

    # --------------------------------------------------------
    # Entry Points & Label Tracking
    # --------------------------------------------------------

    entry_addrs = [base] + [parse_hex(e) for e in args.entry] + table_entries
    entry_offs = []
    for addr in entry_addrs:
        if in_rom_addr(addr):
            off = addr_to_off(addr)
            if off not in entry_offs:
                entry_offs.append(off)
    if not entry_offs:
        entry_offs = [0]

    if args.start_symbol:
        start_sym = args.start_symbol
    elif args.parity:
        start_sym = "START"
    else:
        start_sym = f"{args.section.upper()}_START"

    KNOWN_INTERNAL = {entry_offs[0]: start_sym}
    labels = set(entry_offs)
    conflicts = set()

    # External address collectors for .extern / .equlab generation
    zp_refs = set()
    page1_refs = set()
    ram_refs = set()
    io_refs = set()
    monitor_refs = set()

    def record_external_addr(addr, is_zp=False):
        if is_zp or (0x0000 <= addr <= 0x00FF):
            zp_refs.add(addr & 0xFF)
        elif 0x0100 <= addr <= 0x01FF:
            page1_refs.add(addr)
        elif 0xE000 <= addr <= 0xFFFF:
            monitor_refs.add(addr)
        elif (0xA000 <= addr <= 0xA3FF) or (0xA800 <= addr <= 0xAFFF):
            io_refs.add(addr)
        elif (0x0200 <= addr <= 0x9FFF) or (0xA400 <= addr <= 0xA7FF):
            ram_refs.add(addr)

    for target, _ in word_tables.values():
        if in_rom_addr(target):
            labels.add(addr_to_off(target))
        else:
            record_external_addr(target)

    def internal_label_name(off):
        if off in KNOWN_INTERNAL:
            return KNOWN_INTERNAL[off]
        return f"L_{off_to_addr(off):04X}"

    def monitor_label_name(addr):
        if addr in monitor_map:
            return monitor_map[addr][0]
        return f"MON_{addr:04X}"

    def ram_symbol_name(addr):
        if addr in monitor_map:
            return monitor_map[addr][0]
        return f"RAM_{addr:04X}"

    # --------------------------------------------------------
    # Recursive Code Traversal
    # --------------------------------------------------------

    code = {}
    is_code = bytearray(size)
    q = deque(entry_offs)

    while q:
        off = q.popleft()
        if not in_rom_off(off) or off in forced_data or off in code:
            continue
        if is_code[off]:
            conflicts.add(off)
            continue

        op = rom[off]
        if op not in OP:
            continue

        mn, mode, ln = OP[op]
        if off + ln > size:
            continue

        if any(is_code[off + i] for i in range(ln)):
            conflicts.add(off)
            continue

        code[off] = ln
        for i in range(ln):
            is_code[off + i] = 1

        fallthrough = True

        if mode in ("ZP", "ZPX", "ZPY", "INX", "INY"):
            record_external_addr(rom[off + 1], is_zp=True)

        elif mode == "REL":
            target_off = off + 2 + s8(rom[off + 1])
            if in_rom_off(target_off):
                labels.add(target_off)
                if target_off not in forced_data:
                    q.append(target_off)

        elif mode in ("ABS", "ABX", "ABY", "IND"):
            word = rom[off + 1] | (rom[off + 2] << 8)
            if in_rom_addr(word):
                target_off = addr_to_off(word)
                labels.add(target_off)
                if mn in ("jsr", "jmp") and mode == "ABS" and target_off not in forced_data:
                    q.append(target_off)
            else:
                record_external_addr(word, is_zp=False)

            if mn == "jsr" and mode == "ABS":
                if word in inline1_jsrs:
                    if in_rom_off(off + ln):
                        forced_data.add(off + ln)
                    fallthrough = False
                elif word in noreturn_jsrs:
                    fallthrough = False

            if mn == "jmp" or mode == "IND":
                fallthrough = False

        if mn in ("rts", "rti", "brk"):
            fallthrough = False

        if fallthrough:
            next_off = off + ln
            if in_rom_off(next_off) and next_off not in forced_data:
                q.append(next_off)

    # Suppress instructions split by an interior label
    suppress = set()
    for off, ln in code.items():
        if any(off < lab < off + ln for lab in labels):
            suppress.add(off)

    # --------------------------------------------------------
    # Operand & Line Formatters (Calypsi as65816 Syntax)
    # --------------------------------------------------------

    def format_abs_symbol(addr):
        if 0xE000 <= addr <= 0xFFFF:
            return monitor_label_name(addr)
        if in_rom_addr(addr):
            return internal_label_name(addr_to_off(addr))
        if 0x0000 <= addr <= 0x00FF:
            return zp_symbol_name(addr)
        if 0x0100 <= addr <= 0x01FF:
            return page1_symbol_name(addr)
        if (0xA000 <= addr <= 0xA3FF) or (0xA800 <= addr <= 0xAFFF):
            return io_symbol_name(addr)
        if (0x0200 <= addr <= 0x9FFF) or (0xA400 <= addr <= 0xA7FF):
            return ram_symbol_name(addr)
        return f"0x{addr:04X}"

    def format_instruction(off):
        op = rom[off]
        mn, mode, ln = OP[op]
        b = rom[off:off + ln]
        mn_u = mn.upper()

        if mode == "IMP":
            operand = ""
        elif mode == "ACC":
            operand = "A"
        elif mode == "IMM":
            operand = f"#0x{b[1]:02X}"
        elif mode == "ZP":
            operand = f"dp:{zp_symbol_name(b[1])}"
        elif mode == "ZPX":
            operand = f"dp:{zp_symbol_name(b[1])},X"
        elif mode == "ZPY":
            operand = f"dp:{zp_symbol_name(b[1])},Y"
        elif mode == "ABS":
            word = b[1] | (b[2] << 8)
            operand = format_abs_symbol(word)
        elif mode == "ABX":
            word = b[1] | (b[2] << 8)
            operand = f"{format_abs_symbol(word)},X"
        elif mode == "ABY":
            word = b[1] | (b[2] << 8)
            operand = f"{format_abs_symbol(word)},Y"
        elif mode == "IND":
            word = b[1] | (b[2] << 8)
            operand = f"({format_abs_symbol(word)})"
        elif mode == "INX":
            operand = f"(dp:{zp_symbol_name(b[1])},X)"
        elif mode == "INY":
            operand = f"(dp:{zp_symbol_name(b[1])}),Y"
        elif mode == "REL":
            target_off = off + 2 + s8(b[1])
            operand = (
                internal_label_name(target_off)
                if in_rom_off(target_off)
                else f"0x{off_to_addr(target_off):04X}"
            )
        else:
            operand = ""

        left = f"        {mn_u:<4} {operand}" if operand else f"        {mn_u}"
        byte_comment = " ".join(f"{x:02X}" for x in b)
        return f"{left:<36} ; {off_to_addr(off):04X}  {byte_comment}"

    def emit_data_chunk(start, end):
        i = start
        while i < end:
            if (i - 1) in word_tables:
                target, is_rts = word_tables[i - 1]
                sym = format_abs_symbol(target)
                expr = f"{sym}-1" if is_rts else sym
                line = f"        .byte 0x{rom[i]:02X}"
                emit(f"{line:<36} ; {off_to_addr(i):04X}  {rom[i]:02X}  (high byte of {expr})")
                i += 1
                continue

            if i in word_tables:
                target, is_rts = word_tables[i]
                sym = format_abs_symbol(target)
                expr = f"{sym}-1" if is_rts else sym
                if i + 1 >= end:
                    line = f"        .byte 0x{rom[i]:02X}"
                    emit(f"{line:<36} ; {off_to_addr(i):04X}  {rom[i]:02X}  (low byte of {expr})")
                    i += 1
                else:
                    byte_comment = f"{rom[i]:02X} {rom[i+1]:02X}"
                    line = f"        .word {expr}"
                    emit(f"{line:<36} ; {off_to_addr(i):04X}  {byte_comment}")
                    i += 2
                continue

            chunk_end = min(i + 16, end)
            # Stop chunk before any word table entry or label
            for k in range(i + 1, chunk_end):
                if k in word_tables:
                    chunk_end = k
                    break

            chunk = rom[i:chunk_end]
            hex_bytes = ", ".join(f"0x{b:02X}" for b in chunk)
            ascii_comment = "".join(chr(b) if 32 <= b <= 126 and b not in (42, 47, 92) else "." for b in chunk)
            emit(f"        .byte {hex_bytes:<63} ; {off_to_addr(i):04X}  {ascii_comment}")
            i = chunk_end

    # --------------------------------------------------------
    # Emit Header & Categorized .extern / .equlab Definitions
    # --------------------------------------------------------

    emit("; ============================================================================")
    emit("; Calypsi as65816 Disassembly (Bank 0)")
    emit("; Generated by dis6502_calypsi.py")
    emit("; ============================================================================")
    emit(f"; Input binary: {args.binfile}")
    emit(f"; Image size:   {size} bytes (0x{size:04X})")
    emit(f"; ROM range:    0x{rom_lo:04X} - 0x{rom_hi:04X}")
    emit()

    if conflicts:
        emit("; --- Disassembly Conflicts ---")
        for off in sorted(conflicts):
            emit(f"; WARNING: code/data overlap at 0x{off_to_addr(off):04X}")
        emit()

    # 1. Monitor Subroutine External Symbols / Parity Placeholders
    emit("; ============================================================================")
    emit("; MONITOR SUBROUTINE ENTRY POINTS (0xE000 - 0xFFFF)")
    if args.monitor_map:
        emit(f"; Mapped via: {args.monitor_map}")
    else:
        emit("; NOTE: No --monitor-map supplied. Placeholders preserve original addresses")
        emit(";       for CRC verification. Supply a map file to emit .extern declarations")
        emit(";       for linker resolution.")
    emit("; ============================================================================")
    if monitor_refs:
        needs_trampoline = []
        extern_lines = []
        equ_lines = []

        for addr in sorted(monitor_refs):
            if addr in monitor_map:
                lbl, target, has_tramp = monitor_map[addr]
                if not args.parity:
                    extern_lines.append(f"                .extern {lbl:<16} ; Orig 0x{addr:04X}")
                else:
                    equ_lines.append(f"{lbl:<16} .equlab 0x{addr:04X}      ; Named Monitor entry (parity mode)")
                    needs_trampoline.append((addr, lbl))
            else:
                lbl = monitor_label_name(addr)
                equ_lines.append(f"{lbl:<16} .equlab 0x{addr:04X}      ; UNMAPPED Monitor entry (placeholder)")
                needs_trampoline.append((addr, lbl))

        for line in extern_lines:
            emit(line)
        if extern_lines and equ_lines:
            emit()
        for line in equ_lines:
            emit(line)

        if needs_trampoline:
            emit(";")
            emit(f"; NOTE: {len(needs_trampoline)} Monitor call(s) still point to original 0xExxx addresses:")
            for addr, lbl in needs_trampoline:
                emit(f";   0x{addr:04X} -> {lbl}")
    emit()

    # 2. Zero Page Variables (0x0000 - 0x00FF)
    emit("; ============================================================================")
    emit("; ZERO PAGE VARIABLES (0x0000 - 0x00FF)")
    emit("; ============================================================================")
    if zp_refs:
        for addr in sorted(zp_refs):
            warn = "  ; WARNING: collides with AIM-65 NEO SD-DOS ZP!" if is_sddos_zp_collision(addr) else ""
            emit(f"{zp_symbol_name(addr):<16} .equlab 0x{addr:02X}{warn}")
    else:
        emit("; (None referenced)")
    emit()

    # 3. Page 1 Stack Variables (0x0100 - 0x01FF)
    if page1_refs:
        emit("; ============================================================================")
        emit("; PAGE 1 STACK ABSOLUTE REFERENCES (0x0100 - 0x01FF)")
        emit("; ============================================================================")
        for addr in sorted(page1_refs):
            emit(f"{page1_symbol_name(addr):<16} .equlab 0x{addr:04X}")
        emit()

    # 4. System / Monitor RAM Variables (0x0200 - 0x9FFF, 0xA400 - 0xA7FF)
    if ram_refs:
        emit("; ============================================================================")
        emit("; SYSTEM / MONITOR RAM VARIABLES (0x0200 - 0x9FFF, 0xA400 - 0xA7FF)")
        emit("; ============================================================================")
        for addr in sorted(ram_refs):
            emit(f"{ram_symbol_name(addr):<16} .equlab 0x{addr:04X}")
        emit()

    # 5. Hardware I/O Registers (0xA000 - 0xA3FF, 0xA800 - 0xAFFF)
    if io_refs:
        emit("; ============================================================================")
        emit("; HARDWARE I/O REGISTERS (VIA / RIOT: 0xA000 - 0xA3FF, 0xA800 - 0xAFFF)")
        emit("; ============================================================================")
        for addr in sorted(io_refs):
            emit(f"{io_symbol_name(addr):<16} .equlab 0x{addr:04X}")
        emit()

    # --------------------------------------------------------
    # Section & Processor Width Directives
    # --------------------------------------------------------

    emit("; ============================================================================")
    emit("; CODE & DATA SECTION")
    emit("; ============================================================================")
    emit(f"ROM_BASE         .equlab 0x{base:04X}")
    emit()
    emit(f"                .section {args.section}, root")
    emit(f"                .public {start_sym}")
    emit()

    # --------------------------------------------------------
    # Emit Disassembled Body
    # --------------------------------------------------------

    cur = 0
    while cur < size:
        if cur in labels:
            emit(f"{internal_label_name(cur)}:")

        if cur in code and cur not in suppress:
            ln = code[cur]
            if not any(cur < lab < cur + ln for lab in labels):
                emit(format_instruction(cur))
                cur += ln
                continue
            suppress.add(cur)

        start = cur
        end = cur
        while end < size:
            if end != start and (end in labels or (end in code and end not in suppress)):
                break
            end += 1

        emit_data_chunk(start, end)
        cur = end

    emit()
    emit("; End of disassembly")

    if args.out:
        out.close()
        print(f"Wrote {args.out}", file=sys.stderr)

    if args.scm_out:
        write_standalone_scm(args.scm_out, base, size, args.section)
        print(f"Wrote {args.scm_out}", file=sys.stderr)


if __name__ == "__main__":
    main()
