; =============================================================================
; monwrap.s
;
; Monitor wrappers.
;
; Contract:
;   - mon_out and mon_in preserve DB.
;   - mon_out and mon_in preserve P.
;   - A/X/Y are clobbered.
;   - The monitor trampolines are called with 8-bit registers.
; =============================================================================

    #include "editor_defs.h"
    .extern OUTPUT_ENTRY, GETTTY_ENTRY

    .section editor_bss, bss

mon_temp:
    .space 2

    .section editor_code, text

    .public mon_out
    .public mon_in


; =============================================================================
; mon_out
;
; In:
;   A low byte = character to output
;
; Preserves:
;   DB, P
;
; Clobbers:
;   A, X, Y
; =============================================================================

mon_out:
    php
    phb
    sep #0x30
    pha                     ; save char in A
    lda #0x00
    pha
    plb                     ; DBR = $00 for Monitor
    pla                     ; restore char in A
    jsl long:OUTPUT_ENTRY

    clc                     ; Re-enter 65C816 Native Mode (E = 0)
    xce                     ; Must happen BEFORE plp so M/X bits can be 0!

    plb
    plp
    rts


; =============================================================================
; mon_in
;
; Out:
;   A = zero-extended 16-bit character
;
; Preserves:
;   DB, P
;
; Clobbers:
;   X, Y
; =============================================================================

mon_in:
    php
    phb
    sep #0x30
    lda #0x00
    pha
    plb                     ; DBR = $00 for Monitor
    jsl long:GETTTY_ENTRY

    clc                     ; Re-enter 65C816 Native Mode (E = 0)
    xce

    sep #0x30
    tax                     ; save returned character in X
    plb                     ; restore DBR = $1F (editor_bss)
    stx .word0 mon_temp            ; writes to Bank $1F

    plp

    lda .word0 mon_temp            ; reads from Bank $1F
    and ##0x00ff
    rts
