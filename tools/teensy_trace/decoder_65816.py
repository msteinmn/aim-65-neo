"""
Full 256-opcode 65C816 bus-cycle decoder and subroutine timeline builder.
Uses VPA/VDA/E_Flag to infer exact instruction boundaries and 8/16-bit M/X widths.
"""
from __future__ import annotations

from typing import Dict, List, Optional, Tuple

from .revb_format import DecodedCycle
from .symbols import SymbolTable

# Addressing modes
IMP, ACC, IMM, DP, DPX, DPY, IND, INDX, INDY, INDL, INDLY = (
    "IMP", "ACC", "IMM", "DP", "DPX", "DPY", "IND", "INDX", "INDY", "INDL", "INDLY"
)
ABS, ABSX, ABSY, ABSL, ABSLX, AIND, AINDX, AINDL = (
    "ABS", "ABSX", "ABSY", "ABSL", "ABSLX", "AIND", "AINDX", "AINDL"
)
REL, RELL, SR, SRY, BM = "REL", "RELL", "SR", "SRY", "BM"

OPCODES: List[Tuple[str, str]] = [
    ("BRK", IMM), ("ORA", INDX), ("COP", IMM), ("ORA", SR), ("TSB", DP), ("ORA", DP), ("ASL", DP), ("ORA", INDL),
    ("PHP", IMP), ("ORA", IMM), ("ASL", ACC), ("PHD", IMP), ("TSB", ABS), ("ORA", ABS), ("ASL", ABS), ("ORA", ABSL),
    ("BPL", REL), ("ORA", INDY), ("ORA", IND), ("ORA", SRY), ("TRB", DP), ("ORA", DPX), ("ASL", DPX), ("ORA", INDLY),
    ("CLC", IMP), ("ORA", ABSY), ("INC", ACC), ("TCS", IMP), ("TRB", ABS), ("ORA", ABSX), ("ASL", ABSX), ("ORA", ABSLX),
    ("JSR", ABS), ("AND", INDX), ("JSL", ABSL), ("AND", SR), ("BIT", DP), ("AND", DP), ("ROL", DP), ("AND", INDL),
    ("PLP", IMP), ("AND", IMM), ("ROL", ACC), ("PLD", IMP), ("BIT", ABS), ("AND", ABS), ("ROL", ABS), ("AND", ABSL),
    ("BMI", REL), ("AND", INDY), ("AND", IND), ("AND", SRY), ("BIT", DPX), ("AND", DPX), ("ROL", DPX), ("AND", INDLY),
    ("SEC", IMP), ("AND", ABSY), ("DEC", ACC), ("TSC", IMP), ("BIT", ABSX), ("AND", ABSX), ("ROL", ABSX), ("AND", ABSLX),
    ("RTI", IMP), ("EOR", INDX), ("WDM", IMM), ("EOR", SR), ("MVP", BM), ("EOR", DP), ("LSR", DP), ("EOR", INDL),
    ("PHA", IMP), ("EOR", IMM), ("LSR", ACC), ("PHK", IMP), ("JMP", ABS), ("EOR", ABS), ("LSR", ABS), ("EOR", ABSL),
    ("BVC", REL), ("EOR", INDY), ("EOR", IND), ("EOR", SRY), ("MVN", BM), ("EOR", DPX), ("LSR", DPX), ("EOR", INDLY),
    ("CLI", IMP), ("EOR", ABSY), ("PHY", IMP), ("TCD", IMP), ("JML", ABSL), ("EOR", ABSX), ("LSR", ABSX), ("EOR", ABSLX),
    ("RTS", IMP), ("ADC", INDX), ("PER", RELL), ("ADC", SR), ("STZ", DP), ("ADC", DP), ("ROR", DP), ("ADC", INDL),
    ("PLA", IMP), ("ADC", IMM), ("ROR", ACC), ("RTL", IMP), ("JMP", AIND), ("ADC", ABS), ("ROR", ABS), ("ADC", ABSL),
    ("BVS", REL), ("ADC", INDY), ("ADC", IND), ("ADC", SRY), ("STZ", DPX), ("ADC", DPX), ("ROR", DPX), ("ADC", INDLY),
    ("SEI", IMP), ("ADC", ABSY), ("PLY", IMP), ("TDC", IMP), ("JMP", AINDX), ("ADC", ABSX), ("ROR", ABSX), ("ADC", ABSLX),
    ("BRA", REL), ("STA", INDX), ("BRL", RELL), ("STA", SR), ("STY", DP), ("STA", DP), ("STX", DP), ("STA", INDL),
    ("DEY", IMP), ("BIT", IMM), ("TXA", IMP), ("PHB", IMP), ("STY", ABS), ("STA", ABS), ("STX", ABS), ("STA", ABSL),
    ("BCC", REL), ("STA", INDY), ("STA", IND), ("STA", SRY), ("STY", DPX), ("STA", DPX), ("STX", DPY), ("STA", INDLY),
    ("TYA", IMP), ("STA", ABSY), ("TXS", IMP), ("TXY", IMP), ("STZ", ABS), ("STA", ABSX), ("STZ", ABSX), ("STA", ABSLX),
    ("LDY", IMM), ("LDA", INDX), ("LDX", IMM), ("LDA", SR), ("LDY", DP), ("LDA", DP), ("LDX", DP), ("LDA", INDL),
    ("TAY", IMP), ("LDA", IMM), ("TAX", IMP), ("PLB", IMP), ("LDY", ABS), ("LDA", ABS), ("LDX", ABS), ("LDA", ABSL),
    ("BCS", REL), ("LDA", INDY), ("LDA", IND), ("LDA", SRY), ("LDY", DPX), ("LDA", DPX), ("LDX", DPY), ("LDA", INDLY),
    ("CLV", IMP), ("LDA", ABSY), ("TSX", IMP), ("TYX", IMP), ("LDY", ABSX), ("LDA", ABSX), ("LDX", ABSY), ("LDA", ABSLX),
    ("CPY", IMM), ("CMP", INDX), ("REP", IMM), ("CMP", SR), ("CPY", DP), ("CMP", DP), ("DEC", DP), ("CMP", INDL),
    ("INY", IMP), ("CMP", IMM), ("DEX", IMP), ("WAI", IMP), ("CPY", ABS), ("CMP", ABS), ("DEC", ABS), ("CMP", ABSL),
    ("BNE", REL), ("CMP", INDY), ("CMP", IND), ("CMP", SRY), ("PEI", IND), ("CMP", DPX), ("DEC", DPX), ("CMP", INDLY),
    ("CLD", IMP), ("CMP", ABSY), ("PHX", IMP), ("STP", IMP), ("JML", AINDL), ("CMP", ABSX), ("DEC", ABSX), ("CMP", ABSLX),
    ("CPX", IMM), ("SBC", INDX), ("SEP", IMM), ("SBC", SR), ("CPX", DP), ("SBC", DP), ("INC", DP), ("SBC", INDL),
    ("INX", IMP), ("SBC", IMM), ("NOP", IMP), ("XBA", IMP), ("CPX", ABS), ("SBC", ABS), ("INC", ABS), ("SBC", ABSL),
    ("BEQ", REL), ("SBC", INDY), ("SBC", IND), ("SBC", SRY), ("PEA", ABS), ("SBC", DPX), ("INC", DPX), ("SBC", INDLY),
    ("SED", IMP), ("SBC", ABSY), ("PLX", IMP), ("XCE", IMP), ("JSR", AINDX), ("SBC", ABSX), ("INC", ABSX), ("SBC", ABSLX),
]


def _format_operand(mode: str, pc: int, opr: List[int]) -> Tuple[str, Optional[int]]:
    n = len(opr)
    if mode == IMP or n == 0:
        return "", None
    if mode == ACC:
        return "A", None
    val = sum(b << (8 * i) for i, b in enumerate(opr))
    if mode == IMM:
        return (f"#${val:04X}" if n >= 2 else f"#${val:02X}"), None
    if mode == DP:
        return f"${val:02X}", None
    if mode == DPX:
        return f"${val:02X},X", None
    if mode == DPY:
        return f"${val:02X},Y", None
    if mode == IND:
        return f"(${val:02X})", None
    if mode == INDX:
        return f"(${val:02X},X)", None
    if mode == INDY:
        return f"(${val:02X}),Y", None
    if mode == INDL:
        return f"[${val:02X}]", None
    if mode == INDLY:
        return f"[${val:02X}],Y", None
    if mode == SR:
        return f"${val:02X},S", None
    if mode == SRY:
        return f"(${val:02X},S),Y", None
    if mode == ABS:
        tgt = (pc & 0xFF0000) | (val & 0xFFFF)
        return f"${val:04X}", tgt
    if mode == ABSX:
        return f"${val:04X},X", None
    if mode == ABSY:
        return f"${val:04X},Y", None
    if mode == ABSL:
        return f"${val:06X}", val & 0xFFFFFF
    if mode == ABSLX:
        return f"${val:06X},X", None
    if mode == AIND:
        return f"(${val:04X})", None
    if mode == AINDX:
        return f"(${val:04X},X)", None
    if mode == AINDL:
        return f"[${val:04X}]", None
    if mode == REL:
        off = val - 0x100 if (val & 0x80) else val
        tgt = (pc & 0xFF0000) | ((pc + 2 + off) & 0xFFFF)
        return f"${tgt & 0xFFFF:04X}", tgt
    if mode == RELL:
        off = val - 0x10000 if (val & 0x8000) else val
        tgt = (pc & 0xFF0000) | ((pc + 3 + off) & 0xFFFF)
        return f"${tgt & 0xFFFF:04X}", tgt
    if mode == BM and n >= 2:
        return f"${opr[1]:02X},${opr[0]:02X}", None
    return " ".join(f"${b:02X}" for b in opr), None


def decode_trace(cycles: List[DecodedCycle], symbols: SymbolTable, trig_idx: int = 0) -> Dict:
    """Decode raw cycles into instruction list, cycle list, and subroutine flamegraph spans."""
    instructions: List[Dict] = []
    cycle_rows: List[Dict] = []
    cur: Optional[Dict] = None

    for c in cycles:
        region = symbols.region_for(c.addr24, c.rom_cs_n, c.ram_cs0_n, c.t_cs_n)
        sym = symbols.resolve(c.addr24, c.rom_cs_n)
        ctype = c.cycle_type

        cycle_rows.append({
            "idx": c.idx,
            "rel": c.idx - trig_idx,
            "addr": f"{(c.addr24 >> 16) & 0xFF:02X}:{c.addr24 & 0xFFFF:04X}",
            "addr24": c.addr24,
            "data": c.data,
            "rw": "R" if c.rwb else "W",
            "type": ctype,
            "emu": 1 if c.emu else 0,
            "resb": 1 if c.resb else 0,
            "rom_cs": 0 if c.rom_cs_n else 1,
            "ram_cs0": 0 if c.ram_cs0_n else 1,
            "t_cs": 0 if c.t_cs_n else 1,
            "region": region,
            "sym": sym or "",
        })

        if ctype == "OP":
            if cur is not None:
                _finalize_inst(cur, symbols)
                instructions.append(cur)
            mnem, mode = OPCODES[c.data]
            cur = {
                "idx": c.idx,
                "end_idx": c.idx,
                "rel": c.idx - trig_idx,
                "pc": c.addr24,
                "pc_str": f"{(c.addr24 >> 16) & 0xFF:02X}:{c.addr24 & 0xFFFF:04X}",
                "emu": c.emu,
                "rom_cs_n": c.rom_cs_n,
                "opcode": c.data,
                "mnem": mnem,
                "mode": mode,
                "opr": [],
                "bus": [],
                "sym": sym or "",
                "region": region,
            }
        elif cur is not None:
            cur["end_idx"] = c.idx
            if ctype == "OPR":
                cur["opr"].append(c.data)
            elif ctype == "DAT":
                rw = "R" if c.rwb else "W"
                cur["bus"].append(
                    f"{rw} {(c.addr24 >> 16) & 0xFF:02X}:{c.addr24 & 0xFFFF:04X}={c.data:02X}"
                    + (f" [{region}]" if region.startswith("IO/") else "")
                )

    if cur is not None:
        _finalize_inst(cur, symbols)
        instructions.append(cur)

    # Build subroutine flamegraph spans from JSR/JSL <-> RTS/RTL/RTI
    spans = _build_flamegraph(instructions, len(cycles))
    return {
        "cycles": cycle_rows,
        "instructions": instructions,
        "spans": spans,
        "trig_idx": trig_idx,
        "total_cycles": len(cycles),
    }


def _finalize_inst(inst: Dict, symbols: SymbolTable) -> None:
    op_str, tgt = _format_operand(inst["mode"], inst["pc"], inst["opr"])
    raw_bytes = [inst["opcode"]] + inst["opr"]
    inst["bytes"] = " ".join(f"{b:02X}" for b in raw_bytes)
    inst["text"] = f"{inst['mnem']} {op_str}".strip()
    inst["target"] = tgt
    note = ""
    if tgt is not None:
        tsym = symbols.resolve(tgt, rom_cs_n=(tgt < 0x200000 and not (0x00E000 <= tgt <= 0x00FFFF)))
        if tsym:
            note = f"-> {tsym}"
    elif inst["mnem"] in ("REP", "SEP") and inst["opr"]:
        m = inst["opr"][0]
        bits = [n for b, n in ((0x20, "M"), (0x10, "X"), (0x04, "I"), (0x08, "D")) if m & b]
        if bits:
            note = f"; {' '.join(bits)}"
    inst["note"] = note
    inst["cycles"] = inst["end_idx"] - inst["idx"] + 1
    inst["bus_str"] = " ".join(inst["bus"][:4])


def _build_flamegraph(instructions: List[Dict], total_cycles: int) -> List[Dict]:
    if not instructions:
        return []
    spans: List[Dict] = []

    def exact_sym(inst: Dict) -> Optional[str]:
        s = inst.get("sym") or ""
        return s if (s and "+" not in s) else None

    first = instructions[0]
    root_name = exact_sym(first) or f"ENTRY ${first['pc_str']}"
    stack: List[Dict] = [{
        "name": root_name,
        "start": first["idx"],
        "depth": 0,
        "pc": first["pc_str"],
    }]

    for inst in instructions:
        m = inst["mnem"]
        sym = exact_sym(inst)

        # Fall-through or JMP/JML into a new public subroutine at the same depth
        if sym and stack[-1]["name"] != sym and inst["idx"] > stack[-1]["start"]:
            top = stack.pop()
            top["end"] = inst["idx"] - 1
            if top["end"] >= top["start"]:
                spans.append(top)
            stack.append({
                "name": sym,
                "start": inst["idx"],
                "depth": len(stack),
                "pc": inst["pc_str"],
            })

        if m in ("JSR", "JSL"):
            note_sym = inst["note"][3:] if inst["note"].startswith("-> ") else None
            if note_sym and "+" in note_sym:
                note_sym = None
            tgt = inst.get("target")
            name = note_sym or (
                f"${(tgt >> 16) & 0xFF:02X}:{tgt & 0xFFFF:04X}" if tgt is not None else "sub"
            )
            stack.append({
                "name": name,
                "start": inst["idx"],
                "depth": len(stack),
                "pc": inst["pc_str"],
            })
        elif m in ("RTS", "RTL", "RTI") and len(stack) > 1:
            top = stack.pop()
            top["end"] = inst["end_idx"]
            spans.append(top)

    end_c = max(total_cycles - 1, instructions[-1]["end_idx"])
    while stack:
        top = stack.pop()
        top["end"] = end_c
        spans.append(top)

    spans.sort(key=lambda s: (s["depth"], s["start"]))
    return spans
