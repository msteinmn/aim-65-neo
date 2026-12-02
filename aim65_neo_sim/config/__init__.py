"""
Configuration Package for NWasm65-Sim.
Aggregates Addressing Modes, Opcode Tables, and Hardware Constants.
"""
from __future__ import annotations

# ----------------------------------------------------------------------
# 1. Import 65C02 Specifics (Flags, Modes, Vectors)
# ----------------------------------------------------------------------
from .opcodes_65c02 import (
    # Opcodes & Sizes
    REVERSE_OPCODES as REVERSE_OPCODES_65C02,
    MODE_SIZE as MODE_SIZE_65C02,

    # Flags
    FLAG_C, FLAG_Z, FLAG_I, FLAG_D, FLAG_B, FLAG_U, FLAG_V, FLAG_N,

    # Vectors & Stack
    STACK_PAGE, RESET_VECTOR_LO, RESET_VECTOR_HI,
    NMI_VECTOR_LO, NMI_VECTOR_HI, IRQ_VECTOR_LO, IRQ_VECTOR_HI,

    # Addressing Modes
    IMP, ACC, IMM, ZP, ZPX, ZPY, ABS, ABX, ABY,
    IND, IDX, IDY, ZPI, REL, ZPR, AIX
)

# ----------------------------------------------------------------------
# 2. Import 65C816 Specifics
# ----------------------------------------------------------------------
try:
    from .opcodes_65c816 import (
        # Opcodes & Sizes
        REVERSE_OPCODES_65C816,
        MODE_SIZE_65C816,

        # 65C816 Specific Flags
        FLAG_X, FLAG_M, FLAG_E,

        # 65C816 Specific Addressing Modes
        REL_LONG, ABS_LONG, ABX_LONG, IDL, IDY_LONG, SR, SRI_Y, BMR, PEA_ABS, PHK_IM,

        # 65C816 Specific Vectors (Emulation & Native)
        COP_VECTOR_LO, COP_VECTOR_HI,
        ABORT_VECTOR_LO, ABORT_VECTOR_HI,
        NATIVE_COP_LO, NATIVE_COP_HI,
        NATIVE_BRK_LO, NATIVE_BRK_HI,
        NATIVE_ABORT_LO, NATIVE_ABORT_HI,
        NATIVE_NMI_LO, NATIVE_NMI_HI,
        NATIVE_IRQ_LO, NATIVE_IRQ_HI,
    )
    HAS_65C816_CONFIG = True
except ImportError as e:
    print(f"WARNING: Could not load 65C816 config: {e}", file=__import__('sys').stderr)
    HAS_65C816_CONFIG = False
    REVERSE_OPCODES_65C816 = {}
    MODE_SIZE_65C816 = {}
    FLAG_X = 0x10
    FLAG_M = 0x20
    FLAG_E = 0x40
    REL_LONG = "RELATIVE LONG"
    ABS_LONG = "LONG ABSOLUTE"
    ABX_LONG = "LONG ABS,X"
    IDL = "LONG INDIRECT"
    IDY_LONG = "LONG INDIRECT,Y"
    SR = "STACK RELATIVE"
    SRI_Y = "STACK RELATIVE,IY"
    BMR = "BLOCK MOVE"
    PEA_ABS = "PEA ABSOLUTE"
    PHK_IM = "PHK IMPLICIT"
    COP_VECTOR_LO = 0xFFF4
    COP_VECTOR_HI = 0xFFF5
    ABORT_VECTOR_LO = 0xFFF6
    ABORT_VECTOR_HI = 0xFFF7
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
# 3. Backward Compatibility Aliases
# ----------------------------------------------------------------------
REVERSE_OPCODES = REVERSE_OPCODES_65C02
MODE_SIZE = MODE_SIZE_65C02

# ----------------------------------------------------------------------
# 4. Explicit Export List (__all__)
# ----------------------------------------------------------------------
__all__ = [
    # Opcodes & Sizes
    'REVERSE_OPCODES_65C02', 'MODE_SIZE_65C02',
    'REVERSE_OPCODES_65C816', 'MODE_SIZE_65C816',
    'REVERSE_OPCODES', 'MODE_SIZE',

    # Flags (Shared)
    'FLAG_C', 'FLAG_Z', 'FLAG_I', 'FLAG_D', 'FLAG_B', 'FLAG_U', 'FLAG_V', 'FLAG_N',

    # Flags (816 Only)
    'FLAG_X', 'FLAG_M', 'FLAG_E',

    # Addressing Modes (Shared/6502)
    'IMP', 'ACC', 'IMM', 'ZP', 'ZPX', 'ZPY', 'ABS', 'ABX', 'ABY',
    'IND', 'IDX', 'IDY', 'ZPI', 'REL', 'ZPR', 'AIX',

    # Addressing Modes (816 Only)
    'REL_LONG', 'ABS_LONG', 'ABX_LONG', 'IDL', 'IDY_LONG', 'SR', 'SRI_Y', 'BMR', 'PEA_ABS', 'PHK_IM',

    # Vectors & Memory Layout
    'STACK_PAGE', 'RESET_VECTOR_LO', 'RESET_VECTOR_HI',
    'NMI_VECTOR_LO', 'NMI_VECTOR_HI',
    'IRQ_VECTOR_LO', 'IRQ_VECTOR_HI',
    'COP_VECTOR_LO', 'COP_VECTOR_HI',
    'ABORT_VECTOR_LO', 'ABORT_VECTOR_HI',
    'NATIVE_COP_LO', 'NATIVE_COP_HI',
    'NATIVE_BRK_LO', 'NATIVE_BRK_HI',
    'NATIVE_ABORT_LO', 'NATIVE_ABORT_HI',
    'NATIVE_NMI_LO', 'NATIVE_NMI_HI',
    'NATIVE_IRQ_LO', 'NATIVE_IRQ_HI',
]
