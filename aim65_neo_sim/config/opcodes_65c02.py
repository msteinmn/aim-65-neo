"""
NWasm65-Sim Configuration for WDC W65C02S
Defines Flags, Addressing Modes, Opcode Map, and Memory Constants.
"""
from __future__ import annotations

# ----------------------------------------------------------------------
# Processor Status Flag Masks (65C02)
# ----------------------------------------------------------------------
FLAG_C = 0x01
FLAG_Z = 0x02
FLAG_I = 0x04
FLAG_D = 0x08
FLAG_B = 0x10
FLAG_U = 0x20  # Unused bit, always 1 on 65C02
FLAG_V = 0x40
FLAG_N = 0x80

# ----------------------------------------------------------------------
# Addressing Mode Constants
# ----------------------------------------------------------------------
IMP = "IMPLICIT"       # No operand
ACC = "ACCUMULATOR"    # Operand is A register
IMM = "IMMEDIATE"      # #Value
ZP = "ZERO PAGE"       # $LL
ZPX = "ZERO PAGE,X"    # $LL,X
ZPY = "ZERO PAGE,Y"    # $LL,Y
ABS = "ABSOLUTE"       # $HHLL
ABX = "ABSOLUTE,X"     # $HHLL,X
ABY = "ABSOLUTE,Y"     # $HHLL,Y
IND = "INDIRECT"       # ($HHLL)
IDX = "(INDEX,X)"      # ($LL,X)
IDY = "(INDEX),Y"      # ($LL),Y
ZPI = "ZERO PAGE IND"  # ($LL) - Zero Page Indirect (No Y)
REL = "RELATIVE"       # Branch offset (signed byte)
ZPR = "ZP RELATIVE"    # BBR/BBS specific: ZP Addr + Rel Offset
AIX = "ABS INDIRECT,X" # ($HHLL,X) - Used by some 65C02 variants/clones

# ----------------------------------------------------------------------
# Mode Size Mapping (Bytes consumed by operand + opcode)
# Value = Total Bytes (Opcode + Operands)
# ----------------------------------------------------------------------
MODE_SIZE = {
    IMP: 1,
    ACC: 1,
    IMM: 2,
    ZP: 2,
    ZPX: 2,
    ZPY: 2,
    ABS: 3,
    ABX: 3,
    ABY: 3,
    IND: 3,
    IDX: 2,
    IDY: 2,
    ZPI: 2,
    REL: 2,
    ZPR: 3,
    AIX: 3,
}

# ----------------------------------------------------------------------
# Vector Addresses & Stack Page
# ----------------------------------------------------------------------
STACK_PAGE = 0x0100
RESET_VECTOR_LO = 0xFFFC
RESET_VECTOR_HI = 0xFFFD
NMI_VECTOR_LO = 0xFFFA
NMI_VECTOR_HI = 0xFFFB
IRQ_VECTOR_LO = 0xFFFE
IRQ_VECTOR_HI = 0xFFFF

# ----------------------------------------------------------------------
# Reverse Opcode Map: Hex Code -> (Mnemonic, Addressing Mode)
# ----------------------------------------------------------------------
REVERSE_OPCODES = {
    # --- Standard 6502/65C02 Instructions ---
    0x00: ("BRK", IMP),
    0x01: ("ORA", IDX),
    0x05: ("ORA", ZP),
    0x06: ("ASL", ZP),
    0x08: ("PHP", IMP),
    0x09: ("ORA", IMM),
    0x0A: ("ASL", ACC),
    0x0D: ("ORA", ABS),
    0x0E: ("ASL", ABS),

    0x10: ("BPL", REL),
    0x11: ("ORA", IDY),
    0x15: ("ORA", ZPX),
    0x16: ("ASL", ZPX),
    0x18: ("CLC", IMP),
    0x19: ("ORA", ABY),
    0x1D: ("ORA", ABX),
    0x1E: ("ASL", ABX),

    0x20: ("JSR", ABS),
    0x21: ("AND", IDX),
    0x24: ("BIT", ZP),
    0x25: ("AND", ZP),
    0x26: ("ROL", ZP),
    0x28: ("PLP", IMP),
    0x29: ("AND", IMM),
    0x2A: ("ROL", ACC),
    0x2C: ("BIT", ABS),
    0x2D: ("AND", ABS),
    0x2E: ("ROL", ABS),

    0x30: ("BMI", REL),
    0x31: ("AND", IDY),
    0x35: ("AND", ZPX),
    0x36: ("ROL", ZPX),
    0x38: ("SEC", IMP),
    0x39: ("AND", ABY),
    0x3D: ("AND", ABX),
    0x3E: ("ROL", ABX),

    0x40: ("RTI", IMP),
    0x41: ("EOR", IDX),
    0x45: ("EOR", ZP),
    0x46: ("LSR", ZP),
    0x48: ("PHA", IMP),
    0x49: ("EOR", IMM),
    0x4A: ("LSR", ACC),
    0x4C: ("JMP", ABS),
    0x4D: ("EOR", ABS),
    0x4E: ("LSR", ABS),

    0x50: ("BVC", REL),
    0x51: ("EOR", IDY),
    0x55: ("EOR", ZPX),
    0x56: ("LSR", ZPX),
    0x58: ("CLI", IMP),
    0x59: ("EOR", ABY),
    0x5D: ("EOR", ABX),
    0x5E: ("LSR", ABX),

    0x60: ("RTS", IMP),
    0x61: ("ADC", IDX),
    0x65: ("ADC", ZP),
    0x66: ("ROR", ZP),
    0x68: ("PLA", IMP),
    0x69: ("ADC", IMM),
    0x6A: ("ROR", ACC),
    0x6C: ("JMP", IND),
    0x6D: ("ADC", ABS),
    0x6E: ("ROR", ABS),

    0x70: ("BVS", REL),
    0x71: ("ADC", IDY),
    0x75: ("ADC", ZPX),
    0x76: ("ROR", ZPX),
    0x78: ("SEI", IMP),
    0x79: ("ADC", ABY),
    0x7D: ("ADC", ABX),
    0x7E: ("ROR", ABX),

    0x81: ("STA", IDX),
    0x84: ("STY", ZP),
    0x85: ("STA", ZP),
    0x86: ("STX", ZP),
    0x88: ("DEY", IMP),
    0x8A: ("TXA", IMP),
    0x8C: ("STY", ABS),
    0x8D: ("STA", ABS),
    0x8E: ("STX", ABS),

    0x90: ("BCC", REL),
    0x91: ("STA", IDY),
    0x94: ("STY", ZPX),
    0x95: ("STA", ZPX),
    0x96: ("STX", ZPY),
    0x98: ("TYA", IMP),
    0x99: ("STA", ABY),
    0x9A: ("TXS", IMP),
    0x9D: ("STA", ABX),

    0xA0: ("LDY", IMM),
    0xA1: ("LDA", IDX),
    0xA2: ("LDX", IMM),
    0xA4: ("LDY", ZP),
    0xA5: ("LDA", ZP),
    0xA6: ("LDX", ZP),
    0xA8: ("TAY", IMP),
    0xA9: ("LDA", IMM),
    0xAA: ("TAX", IMP),
    0xAC: ("LDY", ABS),
    0xAD: ("LDA", ABS),
    0xAE: ("LDX", ABS),

    0xB0: ("BCS", REL),
    0xB1: ("LDA", IDY),
    0xB4: ("LDY", ZPX),
    0xB5: ("LDA", ZPX),
    0xB6: ("LDX", ZPY),
    0xB8: ("CLV", IMP),
    0xB9: ("LDA", ABY),
    0xBA: ("TSX", IMP),
    0xBC: ("LDY", ABX),
    0xBD: ("LDA", ABX),
    0xBE: ("LDX", ABY),

    0xC0: ("CPY", IMM),
    0xC1: ("CMP", IDX),
    0xC4: ("CPY", ZP),
    0xC5: ("CMP", ZP),
    0xC6: ("DEC", ZP),
    0xC8: ("INY", IMP),
    0xC9: ("CMP", IMM),
    0xCA: ("DEX", IMP),
    0xCC: ("CPY", ABS),
    0xCD: ("CMP", ABS),
    0xCE: ("DEC", ABS),

    0xD0: ("BNE", REL),
    0xD1: ("CMP", IDY),
    0xD5: ("CMP", ZPX),
    0xD6: ("DEC", ZPX),
    0xD8: ("CLD", IMP),
    0xD9: ("CMP", ABY),
    0xDD: ("CMP", ABX),
    0xDE: ("DEC", ABX),

    0xE0: ("CPX", IMM),
    0xE1: ("SBC", IDX),
    0xE4: ("CPX", ZP),
    0xE5: ("SBC", ZP),
    0xE6: ("INC", ZP),
    0xE8: ("INX", IMP),
    0xE9: ("SBC", IMM),
    0xEA: ("NOP", IMP),
    0xEC: ("CPX", ABS),
    0xED: ("SBC", ABS),
    0xEE: ("INC", ABS),

    0xF0: ("BEQ", REL),
    0xF1: ("SBC", IDY),
    0xF5: ("SBC", ZPX),
    0xF6: ("INC", ZPX),
    0xF8: ("SED", IMP),
    0xF9: ("SBC", ABY),
    0xFD: ("SBC", ABX),
    0xFE: ("INC", ABX),

    # --- 65C02 Specific Extensions (Rockwell/WDC) ---
    0x04: ("TSB", ZP),
    0x0C: ("TSB", ABS),
    0x14: ("TRB", ZP),
    0x1C: ("TRB", ABS),
    0x07: ("STZ", ZP),
    0x0F: ("STZ", ABS),
    0x17: ("STZ", ZPX),
    0x1F: ("STZ", ABX),
    0x80: ("BRA", REL),

    # RMB/SMB/BBR/BBS
    0x02: ("RMB0", ZP), 0x22: ("RMB1", ZP), 0x42: ("RMB2", ZP), 0x62: ("RMB3", ZP),
    0x82: ("RMB4", ZP), 0xC2: ("RMB6", ZP), 0xE2: ("RMB7", ZP),

    0x03: ("SMB0", ZP), 0x23: ("SMB1", ZP), 0x43: ("SMB2", ZP), 0x63: ("SMB3", ZP),
    0x83: ("SMB4", ZP), 0xA3: ("SMB5", ZP), 0xC3: ("SMB6", ZP), 0xE3: ("SMB7", ZP),

    0x0B: ("BBR0", ZPR), 0x2B: ("BBR1", ZPR), 0x4B: ("BBR2", ZPR), 0x6B: ("BBR3", ZPR),
    0x8B: ("BBR4", ZPR), 0xAB: ("BBR5", ZPR), 0xCB: ("BBR6", ZPR), 0xEB: ("BBR7", ZPR),

    0x0F: ("BBS0", ZPR), 0x2F: ("BBS1", ZPR), 0x4F: ("BBS2", ZPR), 0x6F: ("BBS3", ZPR),
    0x8F: ("BBS4", ZPR), 0xAF: ("BBS5", ZPR), 0xCF: ("BBS6", ZPR), 0xEF: ("BBS7", ZPR),

    0xDB: ("STP", IMP),
    0xFB: ("WAI", IMP),
}
