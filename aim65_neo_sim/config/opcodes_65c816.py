"""
NWasm65-Sim Configuration for WDC W65C816
Defines Flags, Addressing Modes, Opcode Map, and Memory Constants.
"""
from __future__ import annotations

# ----------------------------------------------------------------------
# Processor Status Flag Masks (65C816)
# ----------------------------------------------------------------------
FLAG_C = 0x01
FLAG_Z = 0x02
FLAG_I = 0x04
FLAG_D = 0x08
FLAG_X = 0x10  # Index Register Size (Native Mode) / Break Command (Emulation Mode)
FLAG_B = 0x10  # Break flag alias in Emulation Mode
FLAG_M = 0x20  # Accumulator/Memory Size (Native Mode) / Unused (Emulation Mode)
FLAG_U = 0x20  # Unused bit 5 alias in Emulation Mode
FLAG_E = 0x40  # Emulation Mode tracking mask
FLAG_V = 0x40  # Overflow (Bit 6)
FLAG_N = 0x80

# ----------------------------------------------------------------------
# Addressing Mode Constants
# ----------------------------------------------------------------------
IMP = "IMPLICIT"
ACC = "ACCUMULATOR"
IMM = "IMMEDIATE"
ZP = "ZERO PAGE"
ZPX = "ZERO PAGE,X"
ZPY = "ZERO PAGE,Y"
ABS = "ABSOLUTE"
ABX = "ABSOLUTE,X"
ABY = "ABSOLUTE,Y"
IND = "INDIRECT"
IDX = "(INDEX,X)"
IDY = "(INDEX),Y"
ZPI = "ZERO PAGE IND"
REL = "RELATIVE"
REL_LONG = "RELATIVE LONG"
ZPR = "ZP RELATIVE"
AIX = "ABS INDIRECT,X"

# 65C816 Specific Modes
ABS_LONG = "LONG ABSOLUTE"
ABX_LONG = "LONG ABS,X"
IDL = "LONG INDIRECT"
IDY_LONG = "LONG INDIRECT,Y"
SR = "STACK RELATIVE"
SRI_Y = "STACK RELATIVE,IY"
BMR = "BLOCK MOVE"
PEA_ABS = "PEA ABSOLUTE"
PHK_IM = "PHK IMPLICIT"

# ----------------------------------------------------------------------
# Mode Size Mapping (Default 8-bit M/X; 16-bit IMM adjusted dynamically in CPU/Tracer)
# ----------------------------------------------------------------------
MODE_SIZE_65C816 = {
    IMP: 1, ACC: 1, IMM: 2, ZP: 2, ZPX: 2, ZPY: 2,
    ABS: 3, ABX: 3, ABY: 3, IND: 3, IDX: 2, IDY: 2,
    ZPI: 2, REL: 2, REL_LONG: 3, ZPR: 3, AIX: 3,
    ABS_LONG: 4, ABX_LONG: 4, IDL: 2, IDY_LONG: 2,
    SR: 2, SRI_Y: 2, BMR: 3, PEA_ABS: 3, PHK_IM: 1,
}

# ----------------------------------------------------------------------
# Vectors & Stack
# ----------------------------------------------------------------------
STACK_PAGE = 0x0100
RESET_VECTOR_LO = 0xFFFC
RESET_VECTOR_HI = 0xFFFD
NMI_VECTOR_LO = 0xFFFA
NMI_VECTOR_HI = 0xFFFB
IRQ_VECTOR_LO = 0xFFFE
IRQ_VECTOR_HI = 0xFFFF
COP_VECTOR_LO = 0xFFF4
COP_VECTOR_HI = 0xFFF5
ABORT_VECTOR_LO = 0xFFF6
ABORT_VECTOR_HI = 0xFFF7

# Native Mode Vectors ($FFE4 - $FFEF)
NATIVE_COP_LO = 0xFFE4
NATIVE_COP_HI = 0xFFE5
NATIVE_BRK_LO = 0xFFE6
NATIVE_BRK_HI = 0xFFE7
NATIVE_ABORT_LO = 0xFFE8
NATIVE_ABORT_HI = 0xFFE9
NATIVE_NMI_LO = 0xFFEA
NATIVE_NMI_HI = 0xFFEB
NATIVE_IRQ_LO = 0xFFEE
NATIVE_IRQ_HI = 0xFFEF

# ----------------------------------------------------------------------
# Reverse Opcode Map (WDC W65C816)
# ----------------------------------------------------------------------
REVERSE_OPCODES_65C816 = {
    # Standard 6502 / 65C02 Instructions
    0x00: ("BRK", IMM), 0x01: ("ORA", IDX), 0x05: ("ORA", ZP), 0x06: ("ASL", ZP),
    0x08: ("PHP", IMP), 0x09: ("ORA", IMM), 0x0A: ("ASL", ACC), 0x0D: ("ORA", ABS),
    0x0E: ("ASL", ABS), 0x10: ("BPL", REL), 0x11: ("ORA", IDY), 0x15: ("ORA", ZPX),
    0x16: ("ASL", ZPX), 0x18: ("CLC", IMP), 0x19: ("ORA", ABY), 0x1D: ("ORA", ABX),
    0x1E: ("ASL", ABX), 0x20: ("JSR", ABS), 0x21: ("AND", IDX), 0x24: ("BIT", ZP),
    0x25: ("AND", ZP), 0x26: ("ROL", ZP), 0x28: ("PLP", IMP), 0x29: ("AND", IMM),
    0x2A: ("ROL", ACC), 0x2C: ("BIT", ABS), 0x2D: ("AND", ABS), 0x2E: ("ROL", ABS),
    0x30: ("BMI", REL), 0x31: ("AND", IDY), 0x35: ("AND", ZPX), 0x36: ("ROL", ZPX),
    0x38: ("SEC", IMP), 0x39: ("AND", ABY), 0x3D: ("AND", ABX), 0x3E: ("ROL", ABX),
    0x40: ("RTI", IMP), 0x41: ("EOR", IDX), 0x45: ("EOR", ZP), 0x46: ("LSR", ZP),
    0x48: ("PHA", IMP), 0x49: ("EOR", IMM), 0x4A: ("LSR", ACC), 0x4C: ("JMP", ABS),
    0x4D: ("EOR", ABS), 0x4E: ("LSR", ABS), 0x50: ("BVC", REL), 0x51: ("EOR", IDY),
    0x55: ("EOR", ZPX), 0x56: ("LSR", ZPX), 0x58: ("CLI", IMP), 0x59: ("EOR", ABY),
    0x5D: ("EOR", ABX), 0x5E: ("LSR", ABX), 0x60: ("RTS", IMP), 0x61: ("ADC", IDX),
    0x65: ("ADC", ZP), 0x66: ("ROR", ZP), 0x68: ("PLA", IMP), 0x69: ("ADC", IMM),
    0x6A: ("ROR", ACC), 0x6C: ("JMP", IND), 0x6D: ("ADC", ABS), 0x6E: ("ROR", ABS),
    0x70: ("BVS", REL), 0x71: ("ADC", IDY), 0x75: ("ADC", ZPX), 0x76: ("ROR", ZPX),
    0x78: ("SEI", IMP), 0x79: ("ADC", ABY), 0x7D: ("ADC", ABX), 0x7E: ("ROR", ABX),
    0x81: ("STA", IDX), 0x84: ("STY", ZP), 0x85: ("STA", ZP), 0x86: ("STX", ZP),
    0x88: ("DEY", IMP), 0x8A: ("TXA", IMP), 0x8C: ("STY", ABS), 0x8D: ("STA", ABS),
    0x8E: ("STX", ABS), 0x90: ("BCC", REL), 0x91: ("STA", IDY), 0x94: ("STY", ZPX),
    0x95: ("STA", ZPX), 0x96: ("STX", ZPY), 0x98: ("TYA", IMP), 0x99: ("STA", ABY),
    0x9A: ("TXS", IMP), 0x9D: ("STA", ABX), 0xA0: ("LDY", IMM), 0xA1: ("LDA", IDX),
    0xA2: ("LDX", IMM), 0xA4: ("LDY", ZP), 0xA5: ("LDA", ZP), 0xA6: ("LDX", ZP),
    0xA8: ("TAY", IMP), 0xA9: ("LDA", IMM), 0xAA: ("TAX", IMP), 0xAC: ("LDY", ABS),
    0xAD: ("LDA", ABS), 0xAE: ("LDX", ABS), 0xB0: ("BCS", REL), 0xB1: ("LDA", IDY),
    0xB4: ("LDY", ZPX), 0xB5: ("LDA", ZPX), 0xB6: ("LDX", ZPY), 0xB8: ("CLV", IMP),
    0xB9: ("LDA", ABY), 0xBA: ("TSX", IMP), 0xBC: ("LDY", ABX), 0xBD: ("LDA", ABX),
    0xBE: ("LDX", ABY), 0xC0: ("CPY", IMM), 0xC1: ("CMP", IDX), 0xC4: ("CPY", ZP),
    0xC5: ("CMP", ZP), 0xC6: ("DEC", ZP), 0xC8: ("INY", IMP), 0xC9: ("CMP", IMM),
    0xCA: ("DEX", IMP), 0xCC: ("CPY", ABS), 0xCD: ("CMP", ABS), 0xCE: ("DEC", ABS),
    0xD0: ("BNE", REL), 0xD1: ("CMP", IDY), 0xD5: ("CMP", ZPX), 0xD6: ("DEC", ZPX),
    0xD8: ("CLD", IMP), 0xD9: ("CMP", ABY), 0xDD: ("CMP", ABX), 0xDE: ("DEC", ABX),
    0xE0: ("CPX", IMM), 0xE1: ("SBC", IDX), 0xE4: ("CPX", ZP), 0xE5: ("SBC", ZP),
    0xE6: ("INC", ZP), 0xE8: ("INX", IMP), 0xE9: ("SBC", IMM), 0xEA: ("NOP", IMP),
    0xEC: ("CPX", ABS), 0xED: ("SBC", ABS), 0xEE: ("INC", ABS), 0xF0: ("BEQ", REL),
    0xF1: ("SBC", IDY), 0xF5: ("SBC", ZPX), 0xF6: ("INC", ZPX), 0xF8: ("SED", IMP),
    0xF9: ("SBC", ABY), 0xFD: ("SBC", ABX), 0xFE: ("INC", ABX),

    # 65C02 / 65C816 Extensions (WDC Standard Opcode Map)
    0x02: ("COP", IMM),
    0x03: ("ORA", SR),
    0x04: ("TSB", ZP),
    0x07: ("ORA", IDL),
    0x0B: ("PHD", IMP),
    0x0C: ("TSB", ABS),
    0x0F: ("ORA", ABS_LONG),
    0x12: ("ORA", ZPI),
    0x13: ("ORA", SRI_Y),
    0x14: ("TRB", ZP),
    0x17: ("ORA", IDY_LONG),
    0x1A: ("INC", ACC),
    0x1B: ("TCS", IMP),
    0x1C: ("TRB", ABS),
    0x1F: ("ORA", ABX_LONG),
    0x22: ("JSL", ABS_LONG),
    0x23: ("AND", SR),
    0x27: ("AND", IDL),
    0x2B: ("PLD", IMP),
    0x2F: ("AND", ABS_LONG),
    0x32: ("AND", ZPI),
    0x33: ("AND", SRI_Y),
    0x34: ("BIT", ZPX),
    0x37: ("AND", IDY_LONG),
    0x3A: ("DEC", ACC),
    0x3B: ("TSC", IMP),
    0x3C: ("BIT", ABX),
    0x3F: ("AND", ABX_LONG),
    0x42: ("WDM", IMM),
    0x43: ("EOR", SR),
    0x44: ("MVP", BMR),
    0x47: ("EOR", IDL),
    0x4B: ("PHK", PHK_IM),
    0x4F: ("EOR", ABS_LONG),
    0x52: ("EOR", ZPI),
    0x53: ("EOR", SRI_Y),
    0x54: ("MVN", BMR),
    0x57: ("EOR", IDY_LONG),
    0x5A: ("PHY", IMP),
    0x5B: ("TCD", IMP),
    0x5C: ("JML", ABS_LONG),
    0x5F: ("EOR", ABX_LONG),
    0x62: ("PER", REL_LONG),
    0x63: ("ADC", SR),
    0x64: ("STZ", ZP),
    0x67: ("ADC", IDL),
    0x6B: ("RTL", IMP),
    0x6F: ("ADC", ABS_LONG),
    0x72: ("ADC", ZPI),
    0x73: ("ADC", SRI_Y),
    0x74: ("STZ", ZPX),
    0x77: ("ADC", IDY_LONG),
    0x7A: ("PLY", IMP),
    0x7B: ("TDC", IMP),
    0x7C: ("JMP", AIX),
    0x7F: ("ADC", ABX_LONG),
    0x80: ("BRA", REL),
    0x82: ("BRL", REL_LONG),
    0x83: ("STA", SR),
    0x87: ("STA", IDL),
    0x89: ("BIT", IMM),
    0x8B: ("PHB", IMP),
    0x8F: ("STA", ABS_LONG),
    0x92: ("STA", ZPI),
    0x93: ("STA", SRI_Y),
    0x97: ("STA", IDY_LONG),
    0x9B: ("TXY", IMP),
    0x9C: ("STZ", ABS),
    0x9E: ("STZ", ABX),
    0x9F: ("STA", ABX_LONG),
    0xA3: ("LDA", SR),
    0xA7: ("LDA", IDL),
    0xAB: ("PLB", IMP),
    0xAF: ("LDA", ABS_LONG),
    0xB2: ("LDA", ZPI),
    0xB3: ("LDA", SRI_Y),
    0xB7: ("LDA", IDY_LONG),
    0xBB: ("TYX", IMP),
    0xBF: ("LDA", ABX_LONG),
    0xC2: ("REP", IMM),
    0xC3: ("CMP", SR),
    0xC7: ("CMP", IDL),
    0xCB: ("WAI", IMP),
    0xCF: ("CMP", ABS_LONG),
    0xD2: ("CMP", ZPI),
    0xD3: ("CMP", SRI_Y),
    0xD4: ("PEI", ZPI),
    0xD7: ("CMP", IDY_LONG),
    0xDA: ("PHX", IMP),
    0xDB: ("STP", IMP),
    0xDC: ("JML", IND),
    0xDF: ("CMP", ABX_LONG),
    0xE2: ("SEP", IMM),
    0xE3: ("SBC", SR),
    0xE7: ("SBC", IDL),
    0xEB: ("XBA", IMP),
    0xEF: ("SBC", ABS_LONG),
    0xF2: ("SBC", ZPI),
    0xF3: ("SBC", SRI_Y),
    0xF4: ("PEA", PEA_ABS),
    0xF7: ("SBC", IDY_LONG),
    0xFA: ("PLX", IMP),
    0xFB: ("XCE", IMP),
    0xFC: ("JSR", AIX),
    0xFF: ("SBC", ABX_LONG),
}
