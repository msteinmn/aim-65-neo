; THIS PROGRAM CONVERTS MNEMONIC INSTRUCTIONS INTO MACHINE
; CODE AND STORES IT ON THE DESIGNATED MEMORY AREA
; Phase 2 + Phase 3 update: Expanded mnemonic table past 64 entries,
; added 65C02 mnemonics/modes ((zp), JMP (abs,X), STZ, TRB, TSB, BRA),
; and added core 65C816 instructions (16-bit #HHHH, 24-bit long/JML/JSL,
; BRL, PEA/PEI, REP/SEP/COP, MVN/MVP, and 1-byte 65C816 transfers/pushes/pulls).

                #include "AIM-65-Monitor-RevB-equates.h"

                .section monitor_code, text

                .public MNEENT, PRPC

                .extern CRLF, BLANK, BLANK2, WRITAZ, READ_RUB, HEX, PACK
                .extern SADDR, CLR, DISASM, LDAY, OUTPUT, ADDIN
                .extern CGPC1, NUMA, NXTADD, OUTALL, WRAX

OPEXT           .equ AIM_P1_VAR+0x3B

TYPTR1:        .byte 0x00,0x02,0x00,0x08,0xF2,0xFF,0x80,0x07
             .byte 0xC0,0xE2,0xC0,0xC0,0xFF,0x00,0x00
             .byte 0xC0,0x80,0xFF,0xC0,0xC0,0xC0,0xC0,0x00
             .byte 0x00,0x00,0xC0,0xC0
TYPTR2:        .byte 0x08,0x00,0x10,0x80,0x40,0xC0,0x00,0xC4
             .byte 0x00,0x40,0x00,0x00,0xE4,0x20,0x80
             .byte 0x04,0x20,0xA0,0x04,0x00,0x00,0x00,0x02
             .byte 0x04,0x02,0x00,0x00
CORR:          .byte 0x00,0xFC,0x00,0x08,0x08,0xF8,0xFC,0xFC
             .byte 0x0C,0x10,0x04,0xF4,0x00,0x20,0x10
             .byte 0x05,0x30,0xFC,0x02,0x12,0xFA,0x0A,0x00
             .byte 0x82,0x00,0xF6,0x06
SIZEM:         .byte 0x00,0x00,0x0F,0x01,0x01,0x01,0x11,0x11
             .byte 0x02,0x02,0x11,0x11,0x02,0x12,0x00
             .byte 0x11,0x12,0x12,0x03,0x03,0x11,0x11,0xFE
             .byte 0x12,0xFF,0x01,0x11

STCODE:        .byte 0x00,0x08,0x10,0x18,0x20,0x28,0x30,0x38
             .byte 0x40,0x48,0x50,0x58,0x60,0x68,0x70,0x78
             .byte 0x80,0x88,0x90,0x98,0xAC,0xA8,0xB0,0xB8
             .byte 0xCC,0xC8,0xD0,0xD8,0xEC,0xE8,0xF0,0xF8
             .byte 0x0C,0x2C,0x4C,0x4C,0x8C,0xAC,0xCC,0xEC
             .byte 0x8A,0x9A,0xAA,0xBA,0xCA,0xDA,0xEA,0xFA
             .byte 0x0E,0x2E,0x4E,0x6E,0x8E,0xAE,0xCE,0xEE
             .byte 0x0D,0x2D,0x4D,0x6D,0x8D,0xAD,0xCD,0xED
             .byte 0xDA,0x5A,0xFA,0x7A,0x1A,0x3A,0x80,0x64
             .byte 0x14,0x04
             .byte 0x8B,0xAB,0x0B,0x2B,0x4B,0x6B,0xEB,0xFB
             .byte 0x5B,0x7B,0x1B,0x3B,0x9B,0xBB,0xCB,0xDB
             .byte 0xC6,0xE6,0x06,0xF4,0xCF,0x82,0x20,0x5A
             .byte 0x54,0x44,0x62,0x46

TYPTB:         .byte 13,13,12,13,14,13,12,13
             .byte 13,13,12,13,13,13,12,13
             .byte 15,13,12,13,9,13,12,13
             .byte 8,13,12,13,8,13,12,13
             .byte 15,6,11,11,4,10,8,8
             .byte 13,13,13,13,13,15,13,15
             .byte 7,7,7,7,5,9,3,3
             .byte 1,1,1,1,2,1,1,1
             .byte CR,CR,CR,CR,CR,CR,0x0C,0x0E
             .byte 0x0E,0x0E
             .byte CR,CR,CR,CR,CR,CR,CR,CR
             .byte CR,CR,CR,CR,CR,CR,CR,CR
             .byte 0x07,0x07,0x07,0x0E,0x0E,0x0F,0x0E,0x0E
             .byte 0x0F,0x0F,0x0F,0x07

MNEM_COUNT   .equ 102

MNEENT:      LDA SAVPC
             STA ADDR
             LDA SAVPC+1
             STA ADDR+1
             LDA SAVE_EMU
             BNE MNE_EMU$
             LDA SAVPBR
             STA ADDR_BANK
             BRA STARTM
MNE_EMU$     STZ ADDR_BANK
STARTM:      JSR CRLF
             STZ CODFLG
             JSR BLANK
             JSR WRITAZ
             JSR BLANK2
             JSR BLANK2
             JMP MNEM

MODEM:       STZ TMASK1
             STZ TMASK2
             JSR BLANK
             LDY TYPE
             BEQ MODEM_DONE$
             CPY #0x09
             BCS MODEM_HI$
             LDA #0x80
MODEM_LO$:   DEY
             BEQ MODEM_SET_LO$
             LSR A
             BRA MODEM_LO$
MODEM_SET_LO$:
             STA TMASK1
             BRA MODEM_DONE$
MODEM_HI$:   TYA
             SEC
             SBC #0x08
             TAY
             LDA #0x80
MODEM_HI_LP$:
             DEY
             BEQ MODEM_SET_HI$
             LSR A
             BRA MODEM_HI_LP$
MODEM_SET_HI$:
             STA TMASK2
MODEM_DONE$:
             LDY TYPE
             CPY #CR
             BNE RDADDR
             LDX #00
             JMP OPCOMP

RDADDR:      LDY #0x0A
             LDA #'Q'
CLRLUP$      STA ADFLD-1,Y
             DEY
             BNE CLRLUP$
             JSR READ_RUB
             CMP #0x20
             BEQ RDADDR
STORCH$      CMP #':'
             BEQ NEXT_RD$
             STA ADFLD,Y
             INY
             CPY #0x0A
             BCC NEXT_RD$
             JMP TRY56
NEXT_RD$     JSR READ_RUB
             CMP #0x20
             BNE STOR1$
             INC CODFLG
             BNE EVAL$
STOR1$       CMP #CR
             BNE STORCH$

EVAL$        STY TEMPX
             LDA ADFLD
             CMP #'#'
             BEQ HATCJ
             CMP #'['
             BEQ BRK_TRAMP
             CMP #'('
             BEQ PAR_TRAMP
             LDA TEMPX
             CMP #01
             BNE TRYZP
ACCUM        LDX #01
             JMP OPCOMP

BRK_TRAMP:   JMP BRACKET
PAR_TRAMP:   JMP PAREN

TRYZP:       CMP #0x02
             BNE TRY34
             LDA TYPE
             CMP #0x0C
             BNE ZPAGE
             LDX #02
             JMP OPCOMP

ZPAGE:       LDX #05
             JMP OPCOMP

HATCJ:       JMP HATCH

TRY34:       LDA #04
             CMP TEMPX
             BCC TRY56
             LDA ADFLD+2
             CMP #','
             BNE TRY34_XY$
             LDA ADFLD+3
             CMP #'S'
             BNE TRY34_XY$
             LDX #0x19
             JMP OPCOMP
TRY34_XY$:   LDX #02
             JSR XORYZ
             BEQ IS_XY$
             JMP ABSOL
IS_XY$:      BCC ZPX$
             LDX #03
             JMP OPCOMP

ZPX$         LDX #04
             JMP OPCOMP

TRY56:       LDA TYPE
             CMP #0x0F
             BNE TRY56_NORM$
             LDX #0x18
             JMP OPCOMP
TRY56_NORM$: LDA TEMPX
             CMP #0x08
             BEQ CHK_LONG8$
             CMP #0x06
             BEQ CHK_LONG6$
             JSR XORY
             BEQ IS_ABXY$
             JMP ERRORM
CHK_LONG8$:  LDA ADFLD+6
             CMP #','
             BNE ERR_TRAMP1
             LDA ADFLD+7
             CMP #'X'
             BNE ERR_TRAMP1
             LDX #0x13
             JMP OPCOMP
CHK_LONG6$:  JSR XORY
             BEQ IS_ABXY$
             LDX #0x12
             JMP OPCOMP
IS_ABXY$:    BCC ABSX$
             LDA #0x09
             CMP TYPE
             BNE ABSY1$
             LDX #0x0E
             JMP OPCOMP
ABSY1$       LDX #0x08
             JMP OPCOMP
ABSX$        LDX #0x09
             JMP OPCOMP

ERR_TRAMP1:  JMP ERRORM

BRACKET:     LDA ADFLD+3
             CMP #']'
             BNE ERR_TRAMP1
             LDA ADFLD+4
             CMP #','
             BEQ BRK_Y$
             CMP #CR
             BEQ BRK_NOY$
             CMP #'Q'
             BEQ BRK_NOY$
             JMP ERRORM
BRK_Y$:      LDA ADFLD+5
             CMP #'Y'
             BNE ERR_TRAMP1
             LDX #0x15
             JMP OPCOMP
BRK_NOY$:    LDX #0x14
             JMP OPCOMP

PAREN:       LDA ADFLD+3
             CMP #','
             BNE PAR_NOX_COMMA$
             LDA ADFLD+4
             CMP #'S'
             BEQ PAR_SRY$
             CMP #'X'
             BNE ERR_TRAMP2$
             LDA ADFLD+5
             CMP #')'
             BNE ERR_TRAMP2$
             BEQ INDX$
PAR_SRY$:    LDA ADFLD+5
             CMP #')'
             BNE ERR_TRAMP2$
             LDA ADFLD+6
             CMP #','
             BNE ERR_TRAMP2$
             LDA ADFLD+7
             CMP #'Y'
             BNE ERR_TRAMP2$
             LDX #0x1A
             JMP OPCOMP
PAR_NOX_COMMA$:
             CMP #'X'
             BNE TRYINY$
INDX$        LDX #0x0B
             JMP OPCOMP
TRYINY$      CMP #')'
             BNE TRYJMP$
             LDA ADFLD+4
             CMP #','
             BNE ZPIND$
             JSR XORY
             BNE ERR_TRAMP2$
             BCC ERR_TRAMP2$
             LDX #0x0A
             JMP OPCOMP
ZPIND$       LDA ADFLD+4
             CMP #CR
             BEQ ZPIND_OK$
             CMP #'Q'
             BEQ ZPIND_OK$
ERR_TRAMP2$: JMP ERRORM
ZPIND_OK$    LDX #0x0F
             JMP OPCOMP
TRYJMP$      LDA ADFLD+5
             CMP #')'
             BEQ JMPIND$
             CMP #','
             BNE ERR_TRAMP2$
             LDA ADFLD+6
             CMP #'X'
             BNE ERR_TRAMP2$
             LDA ADFLD+7
             CMP #')'
             BNE ERR_TRAMP2$
             LDA TYPE
             CMP #0x0B
             BNE ERR_TRAMP2$
             LDX #0x10
             JMP OPCOMP
JMPIND$      LDA TYPE
             CMP #0x0B
             BEQ JMPIND_OK$
             CMP #0x0E
             BNE ERR_TRAMP2$
             LDX #0x17
             JMP OPCOMP
JMPIND_OK$:  LDX #CR
             JMP OPCOMP

ABSOL        LDA TEMPX
             CMP #0x04
             BNE ABS_NORM$
             LDA TYPE
             CMP #0x0F
             BNE ABS_NORM$
             LDX #0x16
             JMP OPCOMP
ABS_NORM$:   LDA TYPE
             CMP #0x0C
             BNE ABSOL1$
             LDX #0x02
             JMP OPCOMP

ABSOL1$      LDX #0x0C
             JMP OPCOMP

HATCH:       LDA TEMPX
             CMP #0x05
             BNE HATCH_8$
             LDX #0x11
             JMP OPCOMP
HATCH_8$:    LDA TYPE
             CMP #01
             BEQ IMMED1$
             LDX #07
             JMP OPCOMP
IMMED1$      LDX #06
             JMP OPCOMP

ERRORM       LDY #0
             JSR KEP_MNEM
             JMP STARTM

OPCOMP:      LDA TYPTR1,X
             BEQ OPCMP1$
             AND TMASK1
             BNE VALID$
OPCMP1$      LDA TYPTR2,X
             AND TMASK2
             BEQ ERR_OPCOMP$
VALID$       CLC
             LDA CORR,X
             ADC OPCODE
             STA OPCODE
             LDA SIZEM,X
             CMP #00
             BEQ ONEBYT
             CMP #0x0F
             BEQ BRNCHC$
             CMP #0xFE
             BEQ BRLC$
             CMP #0xFF
             BEQ MVNC$
             STA TEMPA
             AND #0x0F
             TAY
             STA BYTESM
             INC BYTESM
             LDA TEMPA
             AND #0xF0
             LSR A
             LSR A
             LSR A
             LSR A
             TAX
             JSR CONVRT
             BCS ERR_OPCOMP$
             BCC STASH
ERR_OPCOMP$: JMP ERRORM
BRNCHC$      JMP BRCOMP
BRLC$        JMP BRLCOMP
MVNC$        JMP MVNCOMP

CONVRT:      LDA ADFLD,X
             JSR HEX
             BCS ERRFLG$
             INX
             LDA ADFLD,X
             INX
             JSR PACK
             BCS ERRFLG$
             STA OPEXT,Y
             DEY
             BNE CONVRT
             CLC
ERRFLG$      RTS

STASH:       LDA OPCODE
             STA OPEXT
             LDY #00
STSHLP:      LDA OPEXT,Y
             JSR SADDR
             INY
             CPY BYTESM
             BCC STSHLP
             JMP FORMDS

ONEBYT       LDA #01
             STA BYTESM
             BNE STASH

FORMDS       JSR CLR
             JSR CGPC1
             NOP
             NOP
             NOP
             NOP
             NOP
             JSR BLANK2
             JSR BLANK2
             BNE FORMD2$
             JSR DISASM
             JSR CRLF
             LDA CODFLG
             BEQ FORM1$
             JSR BLANK
             JSR PRPC
FORMD2$      LDX BYTESM
             LDY #00
DISPLY$      LDA #.byte0 ADDR
             JSR LDAY
             JSR NUMA
             JSR BLANK
             INY
             DEX
             BNE DISPLY$

FORM1$       LDY BYTESM
             JSR NXTADD
             JSR CGPC1
             JMP STARTM

BRCOMP:      LDA TEMPX
             CMP #02
             BNE COMPBR
             LDX #00
             LDY #01
             JSR CONVRT
             BCS ERRJMP
             LDA OPEXT+1
             STA OPCODE+1
             LDA #02
             STA BYTESM
             JMP STASH

COMPBR:      LDX #00
             LDY #02
             JSR CONVRT
             BCS ERRJMP
             LDA ADDR+1
             STA MOVAD+1
             LDA ADDR
             CLC
             ADC #02
             STA MOVAD
             BCC CMPBR1$
             INC MOVAD+1

CMPBR1$      SEC
             LDA OPEXT+1
             SBC MOVAD
             STA OPEXT+1
             LDA OPEXT+2
             SBC MOVAD+1
             CMP #00
             BEQ FORWRD
             CMP #0xFF
             BEQ BACKWD
ERRJMP       JMP ERRORM

BACKWD:      LDA OPEXT+1
             BMI OK
             BPL ERRJMP
FORWRD       LDA OPEXT+1
             BPL OK
             BMI ERRJMP
OK           LDA #02
             STA BYTESM
             JMP STASH

BRLCOMP:     LDX #00
             LDA ADFLD,X
             JSR HEX
             BCS ERRJMP
             INX
             LDA ADFLD,X
             INX
             JSR PACK
             BCS ERRJMP
             STA OPEXT+2
             LDA ADFLD,X
             JSR HEX
             BCS ERRJMP
             INX
             LDA ADFLD,X
             JSR PACK
             BCS ERRJMP
             STA OPEXT+1
             LDA #03
             STA BYTESM
             JMP STASH

MVNCOMP:     LDX #00
             LDA ADFLD,X
             JSR HEX
             BCS ERRJMP
             INX
             LDA ADFLD,X
             INX
             JSR PACK
             BCS ERRJMP
             STA OPEXT+1
             LDA ADFLD,X
             CMP #','
             BNE MVN_HEX2$
             INX
MVN_HEX2$:   LDA ADFLD,X
             JSR HEX
             BCS ERRJMP
             INX
             LDA ADFLD,X
             JSR PACK
             BCS ERRJMP
             STA OPEXT+2
             LDA #03
             STA BYTESM
             JMP STASH

XORY:        LDX #04
XORYZ:       LDA ADFLD,X
             CMP #','
             BNE XORY1$
             INX
             LDA ADFLD,X
XORY1$       CMP #'X'
             BEQ ISX$
             CMP #'Y'
XORYRT$      RTS
ISX$         CLC
             BCC XORYRT$

MNEM:        LDY #00
             STY OPCODE
             STY OPCODE+1
             STY OPCODE+2
             STY MOVAD
RDLUP$       JSR READ_RUB
             CMP #'*'
             BEQ STLOAD
             CMP #0x20
             BEQ RDLUP$
             CMP #CR
             BEQ RDLUP$
             AND #0x1F
             STA CH,Y
             TYA
             TAX
             INC CH,X
             INY
             CPY #03
             BNE RDLUP$

             LDY #03
OUTLUP$      LDA CH-1,Y
             LDX #05
INLUP$       LSR A
             ROR MOVAD
             ROR MOVAD+1
             DEX
             BNE INLUP$
             DEY
             BNE OUTLUP$

             LDX #MNEM_COUNT
SRCHLP$      LDA MOVAD
SRCHM$       CMP MNEML-1,X
             BEQ MATCH$
             DEX
             BNE SRCHM$
             BEQ MATCH1$
MATCH$       LDA MOVAD+1
             CMP MNEMR-1,X
             BEQ GOTIT
             DEX
             BNE SRCHLP$
MATCH1$      JMP ERRORM

GOTIT:       LDA TYPTB-1,X
             STA TYPE
             LDA STCODE-1,X
             STA OPCODE
             JMP MODEM

STLO         LDA #'*'
             JSR OUTPUT
STLOAD       JSR ADDIN
             BCS STLO
             JSR CGPC1
             JMP STARTM

M_ERROR:     .ascii " ERROR       ;"
             .byte 0xBB

KEP_MNEM:    LDA M_ERROR,Y
             PHA
             AND #0x7F
             JSR OUTPUT
             INY
             PLA
             BPL KEP_MNEM
             RTS

PRPC:        LDA SAVPBR
             JSR NUMA
             LDA #':'
             JSR OUTALL
             LDA SAVPC+1
             LDX SAVPC
             JSR WRAX
             LDA #0x20
             JMP OUTALL

MNEML:       .byte 0x1C,0x8A,0x1C,0x23,0x5D,0x8B,0x1B
             .byte 0xA1
             .byte 0x9D,0x8A,0x1D,0x23,0x9D,0x8B,0x1D,0xA1
             .byte 0,0x29,0x19,0xAE,0x69,0xA8,0x19,0x23
             .byte 0x24,0x53,0x1B,0x23,0x24,0x53,0x19,0xA1
             .byte 0,0x1A,0x5B,0x5B,0xA5,0x69,0x24,0x24
             .byte 0xAE,0xAE,0xA8,0xAD,0x29,0,0x7C,0
             .byte 0x15,0x9C,0x6D,0x9C,0xA5,0x69,0x29,0x53
             .byte 0x84,0x13,0x34,0x11,0xA5,0x69,0x23,0xA0
             .byte 0x8A,0x8A,0x8B,0x8B,0x53,0x29,0x1C,0xA5
             .byte 0xAC,0xAD
             .byte 0x8A,0x8B,0x8A,0x8B,0x8A,0x9D,0xC8,0xC9
             .byte 0xA9,0xA9,0xA9,0xAD,0xAE,0xAE,0xC0,0xA5
             .byte 0x99,0xA1,0x24,0x89,0x89,0x1C,0x5D,0x5B
             .byte 0x75,0x75,0x89,0xC1

MNEMR:       .byte 0xD8,0x62,0x5A,0x48,0x26,0x62,0x94
             .byte 0x88
             .byte 0x54,0x44,0xC8,0x54,0x68,0x44,0xE8,0x94
             .byte 0,0xB4,8,0x84,0x74,0xB4,0x28,0x6E
             .byte 0x74,0xF4,0xCC,0x4A,0x72,0xF2,0xA4,0x8A
             .byte 0,0xAA,0xA2,0xA2,0x74,0x74,0x74,0x72
             .byte 0x44,0x68,0xB2,0x32,0xB2,0,0x22,0
             .byte 0x1A,0x1A,0x26,0x26,0x72,0x72,0x88,0xC8
             .byte 0xC4,0xCA,0x26,0x48,0x44,0x44,0xA2,0xC8
             .byte 0x72,0x74,0x72,0x74,0xC4,0x84,0xC4,0x76
             .byte 0xC6,0x06
             .byte 0x46,0x46,0x4A,0x4A,0x58,0x5A,0xC4,0x0C
             .byte 0x0A,0x48,0x28,0x08,0x74,0xB2,0x94,0x62
             .byte 0xA2,0xA2,0x22,0x84,0x94,0xDA,0x1A,0x9A
             .byte 0xDE,0xE2,0xA6,0x5C
