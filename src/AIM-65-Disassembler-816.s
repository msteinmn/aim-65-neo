; ============================================================================
; AIM-65 NEO - FULL 256-OPCODE 65C816 DISASSEMBLER MODULE
; ============================================================================
; ARCHITECTURE:
;   - Hosted in dedicated relocatable section `disasm816_rom` (Flash Bank $20,
;     relocatable to any flash bank via linker script without code changes).
;   - Far-callable via `JSL DISASM_ENTRY` from Bank $00 Monitor (`DISASM`).
;   - Executes in 65C816 Native Mode (E=0) with 8-bit A (M=1) and 16-bit X/Y
;     (X=0) for fast O(1) 256-entry table indexing.
;   - Sets `DBR = PBR` (`PHK / PLB`) on entry so all ROM lookup tables in the
;     module's own bank are accessed directly via `.kbank` / 16-bit indexing,
;     while Monitor variables in Bank $00 (`SAVPC`, `SAVPBR`, `SAVPS`,
;     `SAVE_EMU`) are accessed via `long:` and instruction bytes are fetched
;     via 24-bit indirect long `[dp:MON_PTR],Y`.
;   - Preserves caller's E-flag, M/X register widths, and DBR on exit.
;   - Leaves `dp:LENGTH` ($00EA) set to (instruction_byte_count - 1) (0..3)
;     so Monitor `K` and single-step trace advance `SAVPC` accurately.
; ============================================================================

                #include "AIM-65-Monitor-RevB-equates.h"

                .public DISASM_ENTRY
                .extern OUTALL_ENTRY

                .section disasm816_rom, root

; ----------------------------------------------------------------------------
; Addressing Mode Constants (0..26)
; ----------------------------------------------------------------------------
AM_IMP          .equ 0          ; Implied                   (1 byte)
AM_ACC          .equ 1          ; Accumulator: A            (1 byte)
AM_IMM8         .equ 2          ; Immediate 8-bit: #$nn     (2 bytes)
AM_IMMM         .equ 3          ; Immediate M-width         (2 or 3 bytes)
AM_IMMX         .equ 4          ; Immediate X-width         (2 or 3 bytes)
AM_IMM16        .equ 5          ; Immediate 16-bit: #$nnnn  (3 bytes - PEA)
AM_DP           .equ 6          ; Direct Page: $nn          (2 bytes)
AM_DPX          .equ 7          ; Direct Page,X: $nn,X      (2 bytes)
AM_DPY          .equ 8          ; Direct Page,Y: $nn,Y      (2 bytes)
AM_IND          .equ 9          ; DP Indirect: ($nn)        (2 bytes)
AM_INDX         .equ 10         ; DP Indexed Ind: ($nn,X)   (2 bytes)
AM_INDY         .equ 11         ; DP Ind Indexed: ($nn),Y   (2 bytes)
AM_INDL         .equ 12         ; DP Ind Long: [$nn]        (2 bytes)
AM_INDLY        .equ 13         ; DP Ind Long,Y: [$nn],Y    (2 bytes)
AM_SR           .equ 14         ; Stack Relative: $nn,S     (2 bytes)
AM_SRY          .equ 15         ; SR Ind Indexed: ($nn,S),Y (2 bytes)
AM_ABS          .equ 16         ; Absolute: $nnnn           (3 bytes)
AM_ABSX         .equ 17         ; Absolute,X: $nnnn,X       (3 bytes)
AM_ABSY         .equ 18         ; Absolute,Y: $nnnn,Y       (3 bytes)
AM_AIND         .equ 19         ; Abs Indirect: ($nnnn)     (3 bytes)
AM_AINDX        .equ 20         ; Abs Ind Ind: ($nnnn,X)    (3 bytes)
AM_AINDL        .equ 21         ; Abs Ind Long: [$nnnn]     (3 bytes)
AM_LONG         .equ 22         ; Absolute Long: $nnnnnn    (4 bytes)
AM_LONGX        .equ 23         ; Abs Long,X: $nnnnnn,X     (4 bytes)
AM_REL8         .equ 24         ; Relative 8-bit: $nnnn     (2 bytes)
AM_REL16        .equ 25         ; Relative 16-bit: $nnnn    (3 bytes)
AM_BMOV         .equ 26         ; Block Move: $dd,$ss       (3 bytes)

; ----------------------------------------------------------------------------
; Mnemonic Enum Indices (0..91)
; ----------------------------------------------------------------------------
MN_ADC          .equ 0
MN_AND          .equ 1
MN_ASL          .equ 2
MN_BCC          .equ 3
MN_BCS          .equ 4
MN_BEQ          .equ 5
MN_BIT          .equ 6
MN_BMI          .equ 7
MN_BNE          .equ 8
MN_BPL          .equ 9
MN_BRA          .equ 10
MN_BRK          .equ 11
MN_BRL          .equ 12
MN_BVC          .equ 13
MN_BVS          .equ 14
MN_CLC          .equ 15
MN_CLD          .equ 16
MN_CLI          .equ 17
MN_CLV          .equ 18
MN_CMP          .equ 19
MN_COP          .equ 20
MN_CPX          .equ 21
MN_CPY          .equ 22
MN_DEC          .equ 23
MN_DEX          .equ 24
MN_DEY          .equ 25
MN_EOR          .equ 26
MN_INC          .equ 27
MN_INX          .equ 28
MN_INY          .equ 29
MN_JML          .equ 30
MN_JMP          .equ 31
MN_JSL          .equ 32
MN_JSR          .equ 33
MN_LDA          .equ 34
MN_LDX          .equ 35
MN_LDY          .equ 36
MN_LSR          .equ 37
MN_MVN          .equ 38
MN_MVP          .equ 39
MN_NOP          .equ 40
MN_ORA          .equ 41
MN_PEA          .equ 42
MN_PEI          .equ 43
MN_PER          .equ 44
MN_PHA          .equ 45
MN_PHB          .equ 46
MN_PHD          .equ 47
MN_PHK          .equ 48
MN_PHP          .equ 49
MN_PHX          .equ 50
MN_PHY          .equ 51
MN_PLA          .equ 52
MN_PLB          .equ 53
MN_PLD          .equ 54
MN_PLP          .equ 55
MN_PLX          .equ 56
MN_PLY          .equ 57
MN_REP          .equ 58
MN_ROL          .equ 59
MN_ROR          .equ 60
MN_RTI          .equ 61
MN_RTL          .equ 62
MN_RTS          .equ 63
MN_SBC          .equ 64
MN_SEC          .equ 65
MN_SED          .equ 66
MN_SEI          .equ 67
MN_SEP          .equ 68
MN_STA          .equ 69
MN_STP          .equ 70
MN_STX          .equ 71
MN_STY          .equ 72
MN_STZ          .equ 73
MN_TAX          .equ 74
MN_TAY          .equ 75
MN_TCD          .equ 76
MN_TCS          .equ 77
MN_TDC          .equ 78
MN_TRB          .equ 79
MN_TSB          .equ 80
MN_TSC          .equ 81
MN_TSX          .equ 82
MN_TXA          .equ 83
MN_TXS          .equ 84
MN_TXY          .equ 85
MN_TYA          .equ 86
MN_TYX          .equ 87
MN_WAI          .equ 88
MN_WDM          .equ 89
MN_XBA          .equ 90
MN_XCE          .equ 91

; ============================================================================
; ENTRY POINT: DISASM_ENTRY (Far-callable via JSL)
; ----------------------------------------------------------------------------
; INPUT:  SAVPBR:SAVPC = 24-bit address of instruction to disassemble
;         SAVPS, SAVE_EMU = CPU status & emulation flag (for M/X immediate width)
; OUTPUT: Prints " BB:AAAA OP [B1 [B2 [B3]]]  MNE [OPERAND]" via OUTALL_ENTRY
;         dp:LENGTH = (instruction length in bytes - 1), i.e. 0, 1, 2, or 3
; ============================================================================
DISASM_ENTRY:
                ; Save caller E-flag, M/X width, and DBR (never execute in E=1 in Bank $20)
                PHP                     ; Save caller M/X flags (if E=0)
                CLC
                XCE                     ; Enter Native Mode (E=0) immediately; C = caller E-flag
                PHP                     ; Save caller E-flag (in C bit) on stack
                SEP #0x30               ; 8-bit Accumulator & Index Registers (M=1, X=1)
                PHB                     ; Save caller DBR
                PHK
                PLB                     ; Set DBR = PBR (our module's flash bank)

                ; Preserve caller's dp:MON_PTR ($00FB..$00FD) on hardware stack
                LDA dp:MON_PTR
                PHA
                LDA dp:MON_PTR+1
                PHA
                LDA dp:MON_PTR+2
                PHA

                ; Load 24-bit SAVPBR:SAVPC into dp:MON_PTR for [dp:MON_PTR],Y reads
                LDA long:SAVPC
                STA dp:MON_PTR
                LDA long:SAVPC+1
                STA dp:MON_PTR+1
                LDA long:SAVPBR
                STA dp:MON_PTR+2

                ; 1. Print leading space and "BB:AAAA "
                JSR .kbank PR_SPACE
                LDA long:SAVPBR
                JSR .kbank PR_HEX8
                LDA #':'
                JSR .kbank PR_CHAR
                LDA long:SAVPC+1
                JSR .kbank PR_HEX8
                LDA long:SAVPC
                JSR .kbank PR_HEX8
                JSR .kbank PR_SPACE

                ; 2. Fetch opcode byte at [MON_PTR],0 and look up mode & mnemonic
                LDY #0x0000
                LDA [dp:MON_PTR],Y
                STA long:OPCODE         ; Save opcode byte in Bank $00 MONRAM

                ; 16-bit index X = opcode (0x0000..0x00FF)
                LDA #0x00
                XBA
                LDA long:OPCODE
                TAX                     ; X = 0x0000..0x00FF

                LDA .kbank OPC_MODE,X
                STA long:FORMA          ; Save addressing mode enum (0..26)

                ; 3. Compute operand byte count (0..3) -> store in dp:LENGTH
                ;    For AM_IMMM / AM_IMMX, inspect SAVE_EMU and SAVPS (M/X bits)
                CMP #AM_IMMM
                BEQ DE_CHK_M$
                CMP #AM_IMMX
                BEQ DE_CHK_X$
                LDA #0x00
                XBA
                LDA long:FORMA
                TAY
                LDA .kbank MODE_LEN,Y
                BRA DE_SET_LEN$

DE_CHK_M$:      LDA long:SAVE_EMU
                BNE DE_LEN1$            ; E=1 -> 8-bit immediate (1 operand byte)
                LDA long:SAVPS
                AND #0x20               ; Bit 5 = M flag (0 = 16-bit A, 1 = 8-bit A)
                BNE DE_LEN1$
                LDA #0x02               ; 16-bit M -> 2 operand bytes
                BRA DE_SET_LEN$

DE_CHK_X$:      LDA long:SAVE_EMU
                BNE DE_LEN1$            ; E=1 -> 8-bit immediate (1 operand byte)
                LDA long:SAVPS
                AND #0x10               ; Bit 4 = X flag (0 = 16-bit X/Y, 1 = 8-bit X/Y)
                BNE DE_LEN1$
                LDA #0x02               ; 16-bit X -> 2 operand bytes
                BRA DE_SET_LEN$

DE_LEN1$:       LDA #0x01

DE_SET_LEN$:    STA dp:LENGTH           ; Store operand byte count (0..3)

                ; 4. Print raw instruction hex bytes (opcode + 0..3 operand bytes)
                ;    and pad hex column to fixed 12-char width (4 bytes * 3 chars)
                LDA long:OPCODE
                JSR .kbank PR_HEX8
                JSR .kbank PR_SPACE

                LDY #0x01
DE_HEX_LP$:     TYA
                DEC A
                CMP dp:LENGTH
                BCS DE_HEX_PAD$
                LDA [dp:MON_PTR],Y
                JSR .kbank PR_HEX8
                JSR .kbank PR_SPACE
                INY
                BRA DE_HEX_LP$

DE_HEX_PAD$:    CPY #0x04
                BCS DE_MNEM$
                JSR .kbank PR_SPACE
                JSR .kbank PR_SPACE
                JSR .kbank PR_SPACE
                INY
                BRA DE_HEX_PAD$

                ; 5. Print 3-letter ASCII mnemonic
DE_MNEM$:       JSR .kbank PR_SPACE
                REP #0x10               ; 16-bit X for MNEM_STR index (0..273)
                LDA #0x00
                XBA
                LDA long:OPCODE
                TAX
                LDA .kbank OPC_MNEM,X   ; Mnemonic index (0..91)
                STA long:MOVAD
                LDA #0x00
                STA long:MOVAD+1
                REP #0x20               ; 16-bit A
                LDA long:MOVAD
                ASL A
                CLC
                ADC long:MOVAD
                TAX                     ; X = idx * 3 (0..273)
                SEP #0x20               ; Back to 8-bit A

                LDA .kbank MNEM_STR,X
                JSR .kbank PR_CHAR
                INX
                LDA .kbank MNEM_STR,X
                JSR .kbank PR_CHAR
                INX
                LDA .kbank MNEM_STR,X
                JSR .kbank PR_CHAR

                ; 6. Format operand according to addressing mode (FORMA)
                SEP #0x10               ; Back to 8-bit X/Y
                LDA long:FORMA
                BEQ DE_DONE             ; AM_IMP -> no operand or trailing space

                JSR .kbank PR_SPACE
                LDA #0x00
                XBA
                LDA long:FORMA
                ASL A
                TAX                     ; X = mode * 2
                JMP (.kbank MODE_FMT_TBL,X)

DE_DONE:        ; Restore caller's dp:MON_PTR
                PLA
                STA dp:MON_PTR+2
                PLA
                STA dp:MON_PTR+1
                PLA
                STA dp:MON_PTR

                ; Restore caller's DBR, E-flag, and M/X widths
                PLB
                PLP                     ; Pull caller E-flag into C
                XCE                     ; Restore caller E-flag
                PLP                     ; Restore caller M/X widths (if E=0)
                RTL

; ============================================================================
; OPERAND FORMATTER HANDLERS (All jump back to DE_DONE)
; ============================================================================

FMT_ACC:        LDA #'A'
                JSR .kbank PR_CHAR
                JMP .kbank DE_DONE

FMT_IMM8:       LDA #'#'
                JSR .kbank PR_CHAR
                JSR .kbank PR_OP8
                JMP .kbank DE_DONE

FMT_IMMM:
FMT_IMMX:       LDA #'#'
                JSR .kbank PR_CHAR
                LDA dp:LENGTH
                CMP #0x02
                BEQ FMT_IMM_16$
                JSR .kbank PR_OP8
                JMP .kbank DE_DONE
FMT_IMM_16$:    JSR .kbank PR_OP16
                JMP .kbank DE_DONE

FMT_IMM16:      LDA #'#'
                JSR .kbank PR_CHAR
                JSR .kbank PR_OP16
                JMP .kbank DE_DONE

FMT_DP:         JSR .kbank PR_OP8
                JMP .kbank DE_DONE

FMT_DPX:        JSR .kbank PR_OP8
                JSR .kbank PR_COMMA_X
                JMP .kbank DE_DONE

FMT_DPY:        JSR .kbank PR_OP8
                JSR .kbank PR_COMMA_Y
                JMP .kbank DE_DONE

FMT_IND:        LDA #'('
                JSR .kbank PR_CHAR
                JSR .kbank PR_OP8
                LDA #')'
                JSR .kbank PR_CHAR
                JMP .kbank DE_DONE

FMT_INDX:       LDA #'('
                JSR .kbank PR_CHAR
                JSR .kbank PR_OP8
                JSR .kbank PR_COMMA_X
                LDA #')'
                JSR .kbank PR_CHAR
                JMP .kbank DE_DONE

FMT_INDY:       LDA #'('
                JSR .kbank PR_CHAR
                JSR .kbank PR_OP8
                LDA #')'
                JSR .kbank PR_CHAR
                JSR .kbank PR_COMMA_Y
                JMP .kbank DE_DONE

FMT_INDL:       LDA #'['
                JSR .kbank PR_CHAR
                JSR .kbank PR_OP8
                LDA #']'
                JSR .kbank PR_CHAR
                JMP .kbank DE_DONE

FMT_INDLY:      LDA #'['
                JSR .kbank PR_CHAR
                JSR .kbank PR_OP8
                LDA #']'
                JSR .kbank PR_CHAR
                JSR .kbank PR_COMMA_Y
                JMP .kbank DE_DONE

FMT_SR:         JSR .kbank PR_OP8
                LDA #','
                JSR .kbank PR_CHAR
                LDA #'S'
                JSR .kbank PR_CHAR
                JMP .kbank DE_DONE

FMT_SRY:        LDA #'('
                JSR .kbank PR_CHAR
                JSR .kbank PR_OP8
                LDA #','
                JSR .kbank PR_CHAR
                LDA #'S'
                JSR .kbank PR_CHAR
                LDA #')'
                JSR .kbank PR_CHAR
                JSR .kbank PR_COMMA_Y
                JMP .kbank DE_DONE

FMT_ABS:        JSR .kbank PR_OP16
                JMP .kbank DE_DONE

FMT_ABSX:       JSR .kbank PR_OP16
                JSR .kbank PR_COMMA_X
                JMP .kbank DE_DONE

FMT_ABSY:       JSR .kbank PR_OP16
                JSR .kbank PR_COMMA_Y
                JMP .kbank DE_DONE

FMT_AIND:       LDA #'('
                JSR .kbank PR_CHAR
                JSR .kbank PR_OP16
                LDA #')'
                JSR .kbank PR_CHAR
                JMP .kbank DE_DONE

FMT_AINDX:      LDA #'('
                JSR .kbank PR_CHAR
                JSR .kbank PR_OP16
                JSR .kbank PR_COMMA_X
                LDA #')'
                JSR .kbank PR_CHAR
                JMP .kbank DE_DONE

FMT_AINDL:      LDA #'['
                JSR .kbank PR_CHAR
                JSR .kbank PR_OP16
                LDA #']'
                JSR .kbank PR_CHAR
                JMP .kbank DE_DONE

FMT_LONG:       JSR .kbank PR_OP24
                JMP .kbank DE_DONE

FMT_LONGX:      JSR .kbank PR_OP24
                JSR .kbank PR_COMMA_X
                JMP .kbank DE_DONE

; Relative 8-bit branch target: (SAVPC + 2 + sign_ext(op1)) & $FFFF
FMT_REL8:       LDY #0x01
                LDA [dp:MON_PTR],Y
                STA long:MOVAD          ; Save signed 8-bit offset
                CMP #0x80
                LDA #0x00
                BCC REL8_POS$
                LDA #0xFF               ; Sign-extend negative byte to 16 bits
REL8_POS$:      STA long:MOVAD+1        ; High byte of sign-extended offset
                REP #0x20               ; 16-bit Accumulator
                LDA long:SAVPC
                CLC
                ADC #0x0002
                CLC
                ADC long:MOVAD
                STA long:MOVAD
                SEP #0x20               ; Back to 8-bit Accumulator
                LDA #'$'
                JSR .kbank PR_CHAR
                LDA long:MOVAD+1
                JSR .kbank PR_HEX8
                LDA long:MOVAD
                JSR .kbank PR_HEX8
                JMP .kbank DE_DONE

; Relative 16-bit target (BRL / PER): (SAVPC + 3 + op16) & $FFFF
FMT_REL16:      LDY #0x01
                LDA [dp:MON_PTR],Y
                STA long:MOVAD
                INY
                LDA [dp:MON_PTR],Y
                STA long:MOVAD+1
                REP #0x20               ; 16-bit Accumulator
                LDA long:SAVPC
                CLC
                ADC #0x0003
                CLC
                ADC long:MOVAD
                STA long:MOVAD
                SEP #0x20               ; Back to 8-bit Accumulator
                LDA #'$'
                JSR .kbank PR_CHAR
                LDA long:MOVAD+1
                JSR .kbank PR_HEX8
                LDA long:MOVAD
                JSR .kbank PR_HEX8
                JMP .kbank DE_DONE

; Block Move (MVN / MVP): op1 = dest bank, op2 = src bank -> "$dd,$ss"
FMT_BMOV:       LDA #'$'
                JSR .kbank PR_CHAR
                LDY #0x01
                LDA [dp:MON_PTR],Y
                JSR .kbank PR_HEX8
                LDA #','
                JSR .kbank PR_CHAR
                LDA #'$'
                JSR .kbank PR_CHAR
                LDY #0x0002
                LDA [dp:MON_PTR],Y
                JSR .kbank PR_HEX8
                JMP .kbank DE_DONE

; ============================================================================
; LOCAL OUTPUT & OPERAND FORMATTING HELPERS
; ============================================================================
PR_OP8:         LDA #'$'
                JSR .kbank PR_CHAR
                LDY #0x01
                LDA [dp:MON_PTR],Y
                JMP .kbank PR_HEX8

PR_OP16:        LDA #'$'
                JSR .kbank PR_CHAR
                LDY #0x0002
                LDA [dp:MON_PTR],Y
                JSR .kbank PR_HEX8
                LDY #0x01
                LDA [dp:MON_PTR],Y
                JMP .kbank PR_HEX8

PR_OP24:        LDA #'$'
                JSR .kbank PR_CHAR
                LDY #0x0003
                LDA [dp:MON_PTR],Y
                JSR .kbank PR_HEX8
                LDA #':'
                JSR .kbank PR_CHAR
                LDY #0x0002
                LDA [dp:MON_PTR],Y
                JSR .kbank PR_HEX8
                LDY #0x01
                LDA [dp:MON_PTR],Y
                JMP .kbank PR_HEX8

PR_COMMA_X:     LDA #','
                JSR .kbank PR_CHAR
                LDA #'X'
                JMP .kbank PR_CHAR

PR_COMMA_Y:     LDA #','
                JSR .kbank PR_CHAR
                LDA #'Y'
                JMP .kbank PR_CHAR

PR_SPACE:       LDA #' '
PR_CHAR:        PHX
                PHY
                JSL OUTALL_ENTRY
                PLY
                PLX
                RTS

PR_HEX8:        PHA
                LSR A
                LSR A
                LSR A
                LSR A
                JSR .kbank PR_NIB$
                PLA
                AND #0x0F
PR_NIB$:        CMP #0x0A
                BCC PR_DIG$
                ADC #0x06               ; 'A' - '0' - 10 - 1 (C=1)
PR_DIG$:        ADC #'0'
                BRA PR_CHAR

; ============================================================================
; LOOKUP TABLES
; ============================================================================

; Operand byte length per addressing mode (0..26); AM_IMMM/AM_IMMX handled dynamically
MODE_LEN:       .byte 0                 ; 0: AM_IMP
                .byte 0                 ; 1: AM_ACC
                .byte 1                 ; 2: AM_IMM8
                .byte 1                 ; 3: AM_IMMM (overridden dynamically)
                .byte 1                 ; 4: AM_IMMX (overridden dynamically)
                .byte 2                 ; 5: AM_IMM16
                .byte 1                 ; 6: AM_DP
                .byte 1                 ; 7: AM_DPX
                .byte 1                 ; 8: AM_DPY
                .byte 1                 ; 9: AM_IND
                .byte 1                 ; 10: AM_INDX
                .byte 1                 ; 11: AM_INDY
                .byte 1                 ; 12: AM_INDL
                .byte 1                 ; 13: AM_INDLY
                .byte 1                 ; 14: AM_SR
                .byte 1                 ; 15: AM_SRY
                .byte 2                 ; 16: AM_ABS
                .byte 2                 ; 17: AM_ABSX
                .byte 2                 ; 18: AM_ABSY
                .byte 2                 ; 19: AM_AIND
                .byte 2                 ; 20: AM_AINDX
                .byte 2                 ; 21: AM_AINDL
                .byte 3                 ; 22: AM_LONG
                .byte 3                 ; 23: AM_LONGX
                .byte 1                 ; 24: AM_REL8
                .byte 2                 ; 25: AM_REL16
                .byte 2                 ; 26: AM_BMOV

MODE_FMT_TBL:   .word .word0(DE_DONE)   ; 0: AM_IMP
                .word .word0(FMT_ACC)   ; 1: AM_ACC
                .word .word0(FMT_IMM8)  ; 2: AM_IMM8
                .word .word0(FMT_IMMM)  ; 3: AM_IMMM
                .word .word0(FMT_IMMX)  ; 4: AM_IMMX
                .word .word0(FMT_IMM16) ; 5: AM_IMM16
                .word .word0(FMT_DP)    ; 6: AM_DP
                .word .word0(FMT_DPX)   ; 7: AM_DPX
                .word .word0(FMT_DPY)   ; 8: AM_DPY
                .word .word0(FMT_IND)   ; 9: AM_IND
                .word .word0(FMT_INDX)  ; 10: AM_INDX
                .word .word0(FMT_INDY)  ; 11: AM_INDY
                .word .word0(FMT_INDL)  ; 12: AM_INDL
                .word .word0(FMT_INDLY) ; 13: AM_INDLY
                .word .word0(FMT_SR)    ; 14: AM_SR
                .word .word0(FMT_SRY)   ; 15: AM_SRY
                .word .word0(FMT_ABS)   ; 16: AM_ABS
                .word .word0(FMT_ABSX)  ; 17: AM_ABSX
                .word .word0(FMT_ABSY)  ; 18: AM_ABSY
                .word .word0(FMT_AIND)  ; 19: AM_AIND
                .word .word0(FMT_AINDX) ; 20: AM_AINDX
                .word .word0(FMT_AINDL) ; 21: AM_AINDL
                .word .word0(FMT_LONG)  ; 22: AM_LONG
                .word .word0(FMT_LONGX) ; 23: AM_LONGX
                .word .word0(FMT_REL8)  ; 24: AM_REL8
                .word .word0(FMT_REL16) ; 25: AM_REL16
                .word .word0(FMT_BMOV)  ; 26: AM_BMOV

; 3-Character Mnemonic Strings (92 * 3 = 276 bytes, indexed by MN_*)
MNEM_STR:       .ascii "ADC"            ; 0
                .ascii "AND"            ; 1
                .ascii "ASL"            ; 2
                .ascii "BCC"            ; 3
                .ascii "BCS"            ; 4
                .ascii "BEQ"            ; 5
                .ascii "BIT"            ; 6
                .ascii "BMI"            ; 7
                .ascii "BNE"            ; 8
                .ascii "BPL"            ; 9
                .ascii "BRA"            ; 10
                .ascii "BRK"            ; 11
                .ascii "BRL"            ; 12
                .ascii "BVC"            ; 13
                .ascii "BVS"            ; 14
                .ascii "CLC"            ; 15
                .ascii "CLD"            ; 16
                .ascii "CLI"            ; 17
                .ascii "CLV"            ; 18
                .ascii "CMP"            ; 19
                .ascii "COP"            ; 20
                .ascii "CPX"            ; 21
                .ascii "CPY"            ; 22
                .ascii "DEC"            ; 23
                .ascii "DEX"            ; 24
                .ascii "DEY"            ; 25
                .ascii "EOR"            ; 26
                .ascii "INC"            ; 27
                .ascii "INX"            ; 28
                .ascii "INY"            ; 29
                .ascii "JML"            ; 30
                .ascii "JMP"            ; 31
                .ascii "JSL"            ; 32
                .ascii "JSR"            ; 33
                .ascii "LDA"            ; 34
                .ascii "LDX"            ; 35
                .ascii "LDY"            ; 36
                .ascii "LSR"            ; 37
                .ascii "MVN"            ; 38
                .ascii "MVP"            ; 39
                .ascii "NOP"            ; 40
                .ascii "ORA"            ; 41
                .ascii "PEA"            ; 42
                .ascii "PEI"            ; 43
                .ascii "PER"            ; 44
                .ascii "PHA"            ; 45
                .ascii "PHB"            ; 46
                .ascii "PHD"            ; 47
                .ascii "PHK"            ; 48
                .ascii "PHP"            ; 49
                .ascii "PHX"            ; 50
                .ascii "PHY"            ; 51
                .ascii "PLA"            ; 52
                .ascii "PLB"            ; 53
                .ascii "PLD"            ; 54
                .ascii "PLP"            ; 55
                .ascii "PLX"            ; 56
                .ascii "PLY"            ; 57
                .ascii "REP"            ; 58
                .ascii "ROL"            ; 59
                .ascii "ROR"            ; 60
                .ascii "RTI"            ; 61
                .ascii "RTL"            ; 62
                .ascii "RTS"            ; 63
                .ascii "SBC"            ; 64
                .ascii "SEC"            ; 65
                .ascii "SED"            ; 66
                .ascii "SEI"            ; 67
                .ascii "SEP"            ; 68
                .ascii "STA"            ; 69
                .ascii "STP"            ; 70
                .ascii "STX"            ; 71
                .ascii "STY"            ; 72
                .ascii "STZ"            ; 73
                .ascii "TAX"            ; 74
                .ascii "TAY"            ; 75
                .ascii "TCD"            ; 76
                .ascii "TCS"            ; 77
                .ascii "TDC"            ; 78
                .ascii "TRB"            ; 79
                .ascii "TSB"            ; 80
                .ascii "TSC"            ; 81
                .ascii "TSX"            ; 82
                .ascii "TXA"            ; 83
                .ascii "TXS"            ; 84
                .ascii "TXY"            ; 85
                .ascii "TYA"            ; 86
                .ascii "TYX"            ; 87
                .ascii "WAI"            ; 88
                .ascii "WDM"            ; 89
                .ascii "XBA"            ; 90
                .ascii "XCE"            ; 91

; 256-Entry Opcode -> Mnemonic Table ($00..$FF)
OPC_MNEM:
                ; $00-$0F
                .byte MN_BRK, MN_ORA, MN_COP, MN_ORA, MN_TSB, MN_ORA, MN_ASL, MN_ORA
                .byte MN_PHP, MN_ORA, MN_ASL, MN_PHD, MN_TSB, MN_ORA, MN_ASL, MN_ORA
                ; $10-$1F
                .byte MN_BPL, MN_ORA, MN_ORA, MN_ORA, MN_TRB, MN_ORA, MN_ASL, MN_ORA
                .byte MN_CLC, MN_ORA, MN_INC, MN_TCS, MN_TRB, MN_ORA, MN_ASL, MN_ORA
                ; $20-$2F
                .byte MN_JSR, MN_AND, MN_JSL, MN_AND, MN_BIT, MN_AND, MN_ROL, MN_AND
                .byte MN_PLP, MN_AND, MN_ROL, MN_PLD, MN_BIT, MN_AND, MN_ROL, MN_AND
                ; $30-$3F
                .byte MN_BMI, MN_AND, MN_AND, MN_AND, MN_BIT, MN_AND, MN_ROL, MN_AND
                .byte MN_SEC, MN_AND, MN_DEC, MN_TSC, MN_BIT, MN_AND, MN_ROL, MN_AND
                ; $40-$4F
                .byte MN_RTI, MN_EOR, MN_WDM, MN_EOR, MN_MVP, MN_EOR, MN_LSR, MN_EOR
                .byte MN_PHA, MN_EOR, MN_LSR, MN_PHK, MN_JMP, MN_EOR, MN_LSR, MN_EOR
                ; $50-$5F
                .byte MN_BVC, MN_EOR, MN_EOR, MN_EOR, MN_MVN, MN_EOR, MN_LSR, MN_EOR
                .byte MN_CLI, MN_EOR, MN_PHY, MN_TCD, MN_JML, MN_EOR, MN_LSR, MN_EOR
                ; $60-$6F
                .byte MN_RTS, MN_ADC, MN_PER, MN_ADC, MN_STZ, MN_ADC, MN_ROR, MN_ADC
                .byte MN_PLA, MN_ADC, MN_ROR, MN_RTL, MN_JMP, MN_ADC, MN_ROR, MN_ADC
                ; $70-$7F
                .byte MN_BVS, MN_ADC, MN_ADC, MN_ADC, MN_STZ, MN_ADC, MN_ROR, MN_ADC
                .byte MN_SEI, MN_ADC, MN_PLY, MN_TDC, MN_JMP, MN_ADC, MN_ROR, MN_ADC
                ; $80-$8F
                .byte MN_BRA, MN_STA, MN_BRL, MN_STA, MN_STY, MN_STA, MN_STX, MN_STA
                .byte MN_DEY, MN_BIT, MN_TXA, MN_PHB, MN_STY, MN_STA, MN_STX, MN_STA
                ; $90-$9F
                .byte MN_BCC, MN_STA, MN_STA, MN_STA, MN_STY, MN_STA, MN_STX, MN_STA
                .byte MN_TYA, MN_STA, MN_TXS, MN_TXY, MN_STZ, MN_STA, MN_STZ, MN_STA
                ; $A0-$AF
                .byte MN_LDY, MN_LDA, MN_LDX, MN_LDA, MN_LDY, MN_LDA, MN_LDX, MN_LDA
                .byte MN_TAY, MN_LDA, MN_TAX, MN_PLB, MN_LDY, MN_LDA, MN_LDX, MN_LDA
                ; $B0-$BF
                .byte MN_BCS, MN_LDA, MN_LDA, MN_LDA, MN_LDY, MN_LDA, MN_LDX, MN_LDA
                .byte MN_CLV, MN_LDA, MN_TSX, MN_TYX, MN_LDY, MN_LDA, MN_LDX, MN_LDA
                ; $C0-$CF
                .byte MN_CPY, MN_CMP, MN_REP, MN_CMP, MN_CPY, MN_CMP, MN_DEC, MN_CMP
                .byte MN_INY, MN_CMP, MN_DEX, MN_WAI, MN_CPY, MN_CMP, MN_DEC, MN_CMP
                ; $D0-$DF
                .byte MN_BNE, MN_CMP, MN_CMP, MN_CMP, MN_PEI, MN_CMP, MN_DEC, MN_CMP
                .byte MN_CLD, MN_CMP, MN_PHX, MN_STP, MN_JML, MN_CMP, MN_DEC, MN_CMP
                ; $E0-$EF
                .byte MN_CPX, MN_SBC, MN_SEP, MN_SBC, MN_CPX, MN_SBC, MN_INC, MN_SBC
                .byte MN_INX, MN_SBC, MN_NOP, MN_XBA, MN_CPX, MN_SBC, MN_INC, MN_SBC
                ; $F0-$FF
                .byte MN_BEQ, MN_SBC, MN_SBC, MN_SBC, MN_PEA, MN_SBC, MN_INC, MN_SBC
                .byte MN_SED, MN_SBC, MN_PLX, MN_XCE, MN_JSR, MN_SBC, MN_INC, MN_SBC

; 256-Entry Opcode -> Addressing Mode Table ($00..$FF)
OPC_MODE:
                ; $00-$0F
                .byte AM_IMM8, AM_INDX, AM_IMM8, AM_SR,   AM_DP,   AM_DP,   AM_DP,   AM_INDL
                .byte AM_IMP,  AM_IMMM, AM_ACC,  AM_IMP,  AM_ABS,  AM_ABS,  AM_ABS,  AM_LONG
                ; $10-$1F
                .byte AM_REL8, AM_INDY, AM_IND,  AM_SRY,  AM_DP,   AM_DPX,  AM_DPX,  AM_INDLY
                .byte AM_IMP,  AM_ABSY, AM_ACC,  AM_IMP,  AM_ABS,  AM_ABSX, AM_ABSX, AM_LONGX
                ; $20-$2F
                .byte AM_ABS,  AM_INDX, AM_LONG, AM_SR,   AM_DP,   AM_DP,   AM_DP,   AM_INDL
                .byte AM_IMP,  AM_IMMM, AM_ACC,  AM_IMP,  AM_ABS,  AM_ABS,  AM_ABS,  AM_LONG
                ; $30-$3F
                .byte AM_REL8, AM_INDY, AM_IND,  AM_SRY,  AM_DPX,  AM_DPX,  AM_DPX,  AM_INDLY
                .byte AM_IMP,  AM_ABSY, AM_ACC,  AM_IMP,  AM_ABSX, AM_ABSX, AM_ABSX, AM_LONGX
                ; $40-$4F
                .byte AM_IMP,  AM_INDX, AM_IMM8, AM_SR,   AM_BMOV, AM_DP,   AM_DP,   AM_INDL
                .byte AM_IMP,  AM_IMMM, AM_ACC,  AM_IMP,  AM_ABS,  AM_ABS,  AM_ABS,  AM_LONG
                ; $50-$5F
                .byte AM_REL8, AM_INDY, AM_IND,  AM_SRY,  AM_BMOV, AM_DPX,  AM_DPX,  AM_INDLY
                .byte AM_IMP,  AM_ABSY, AM_IMP,  AM_IMP,  AM_LONG, AM_ABSX, AM_ABSX, AM_LONGX
                ; $60-$6F
                .byte AM_IMP,  AM_INDX, AM_REL16,AM_SR,   AM_DP,   AM_DP,   AM_DP,   AM_INDL
                .byte AM_IMP,  AM_IMMM, AM_ACC,  AM_IMP,  AM_AIND, AM_ABS,  AM_ABS,  AM_LONG
                ; $70-$7F
                .byte AM_REL8, AM_INDY, AM_IND,  AM_SRY,  AM_DPX,  AM_DPX,  AM_DPX,  AM_INDLY
                .byte AM_IMP,  AM_ABSY, AM_IMP,  AM_IMP,  AM_AINDX,AM_ABSX, AM_ABSX, AM_LONGX
                ; $80-$8F
                .byte AM_REL8, AM_INDX, AM_REL16,AM_SR,   AM_DP,   AM_DP,   AM_DP,   AM_INDL
                .byte AM_IMP,  AM_IMMM, AM_IMP,  AM_IMP,  AM_ABS,  AM_ABS,  AM_ABS,  AM_LONG
                ; $90-$9F
                .byte AM_REL8, AM_INDY, AM_IND,  AM_SRY,  AM_DPX,  AM_DPX,  AM_DPY,  AM_INDLY
                .byte AM_IMP,  AM_ABSY, AM_IMP,  AM_IMP,  AM_ABS,  AM_ABSX, AM_ABSX, AM_LONGX
                ; $A0-$AF
                .byte AM_IMMX, AM_INDX, AM_IMMX, AM_SR,   AM_DP,   AM_DP,   AM_DP,   AM_INDL
                .byte AM_IMP,  AM_IMMM, AM_IMP,  AM_IMP,  AM_ABS,  AM_ABS,  AM_ABS,  AM_LONG
                ; $B0-$BF
                .byte AM_REL8, AM_INDY, AM_IND,  AM_SRY,  AM_DPX,  AM_DPX,  AM_DPY,  AM_INDLY
                .byte AM_IMP,  AM_ABSY, AM_IMP,  AM_IMP,  AM_ABSX, AM_ABSX, AM_ABSY, AM_LONGX
                ; $C0-$CF
                .byte AM_IMMX, AM_INDX, AM_IMM8, AM_SR,   AM_DP,   AM_DP,   AM_DP,   AM_INDL
                .byte AM_IMP,  AM_IMMM, AM_IMP,  AM_IMP,  AM_ABS,  AM_ABS,  AM_ABS,  AM_LONG
                ; $D0-$DF
                .byte AM_REL8, AM_INDY, AM_IND,  AM_SRY,  AM_IND,  AM_DPX,  AM_DPX,  AM_INDLY
                .byte AM_IMP,  AM_ABSY, AM_IMP,  AM_IMP,  AM_AINDL,AM_ABSX, AM_ABSX, AM_LONGX
                ; $E0-$EF
                .byte AM_IMMX, AM_INDX, AM_IMM8, AM_SR,   AM_DP,   AM_DP,   AM_DP,   AM_INDL
                .byte AM_IMP,  AM_IMMM, AM_IMP,  AM_IMP,  AM_ABS,  AM_ABS,  AM_ABS,  AM_LONG
                ; $F0-$FF
                .byte AM_REL8, AM_INDY, AM_IND,  AM_SRY,  AM_IMM16,AM_DPX,  AM_DPX,  AM_INDLY
                .byte AM_IMP,  AM_ABSY, AM_IMP,  AM_IMP,  AM_AINDX,AM_ABSX, AM_ABSX, AM_LONGX
