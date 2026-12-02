; ============================================================================
; AIM-65 NEO & SD-DOS SHARED VARIABLES
; ============================================================================
; 1. BANK 0 DIRECT PAGE ($00:00D0 - $00:00FA)
;    - $0000-$00D6: BASIC Zero Page + executable CHRGET ($00BF-$00D6)
;    - $00D7-$00DE: BASIC FP/math scratch & guard band (untouched)
;    - $00DF-$00FA: AIM-65 Text Editor Zero Page variables
;    - $00F4-$00FA: AIM-65 NEO / SD-DOS pointers (overlaps Editor STRING[9..15],
;                   never active during BASIC or Monitor M/D/L commands)
; ============================================================================

; Export AIM-65 NEO & SD-DOS Zero Page symbols
                .public DST_PTR, SRC_PTR, ZP_ENT_PTR, MON_PTR, MREAD_REM

; Export Text Editor Zero Page symbols
                .public NOWLN, BOTLN, TEXT, END, SAVE, OLDLEN, LENGTH, STRING

                .section direct_page, bss

; --- Guard Band ($00D0 - $00DE, 15 bytes) protecting BASIC CHRGET ($00BF-$00D6) ---
                .space 15

; --- Text Editor Zero Page Variables ($00DF - $00FA) ---
NOWLN:          .space 2          ; $00DF-$00E0: Current editor line pointer
BOTLN:          .space 2          ; $00E1-$00E2: Last active line so far
TEXT:           .space 2          ; $00E3-$00E4: Text buffer start
END:            .space 2          ; $00E5-$00E6: Text buffer end
SAVE:           .space 2          ; $00E7-$00E8: Used by replace command
OLDLEN:         .space 1          ; $00E9:       Original string/line length
LENGTH:         .space 1          ; $00EA:       New string/line length
STRING:         .space 9          ; $00EB-$00F3: Find/replace string workspace (first 9 bytes)

; --- AIM-65 NEO / SD-DOS Pointers ($00F4 - $00FA, overlaps upper STRING) ---
DST_PTR:        .space 2          ; $00F4-$00F5: 2-byte pointer
SRC_PTR:        .space 3          ; $00F6-$00F8: 3-byte 24-bit long pointer ([dp:SRC_PTR],Y)
ZP_ENT_PTR:     .space 2          ; $00F9-$00FA: 2-byte pointer to current entry in DIR_BUF
MON_PTR:        .space 3          ; $00FB-$00FD: 3-byte 24-bit long pointer for Monitor ([dp:MON_PTR],Y)
MREAD_REM:      .space 1          ; $00FE: Remaining chars in current editor line
