; =============================================================================
; term.s
;
; Terminal output routines for a fixed 24x80 ANSI/VT-style terminal.
; =============================================================================

    #include "editor_defs.h"

    .section editor_code, text

    .public term_init
    .public term_exit
    .public term_putc
    .public term_move
    .public term_clear
    .public term_clear_eol
    .public term_dec8

    .extern mon_out
    .extern temp_row
    .extern temp_col
    .extern dec_value
    .extern dec_digit


; =============================================================================
; term_init
; =============================================================================

term_init:
    rep #0x30

    jsr .kbank term_clear

    lda ##0
    ldx ##0
    jsr .kbank term_move

    rts


; =============================================================================
; term_exit
; =============================================================================

term_exit:
    rep #0x30

    ; Reset attributes: ESC [ 0 m
    sep #0x20

    lda #ASCII_ESC
    jsr .kbank term_putc

    lda #'['
    jsr .kbank term_putc

    lda #'0'
    jsr .kbank term_putc

    lda #'m'
    jsr .kbank term_putc

    rep #0x30

    ; Move to bottom line.
    lda ##(ROWS - 1)
    ldx ##0
    jsr .kbank term_move

    ; Newline.
    sep #0x20

    lda #ASCII_CR
    jsr .kbank term_putc

    lda #ASCII_LF
    jsr .kbank term_putc

    rep #0x30

    rts


; =============================================================================
; term_putc
;
; In:
;   A low byte = character
;
; Preserves:
;   DB, P
;
; Clobbers:
;   A, X, Y
; =============================================================================

term_putc:
    jsr .kbank mon_out
    rts


; =============================================================================
; term_clear
;
; Send ESC [ 2 J
; =============================================================================

term_clear:
    sep #0x20

    lda #ASCII_ESC
    jsr .kbank term_putc

    lda #'['
    jsr .kbank term_putc

    lda #'2'
    jsr .kbank term_putc

    lda #'J'
    jsr .kbank term_putc

    rep #0x30

    rts


; =============================================================================
; term_clear_eol
;
; Send ESC [ K
; =============================================================================

term_clear_eol:
    sep #0x20

    lda #ASCII_ESC
    jsr .kbank term_putc

    lda #'['
    jsr .kbank term_putc

    lda #'K'
    jsr .kbank term_putc

    rep #0x30

    rts


; =============================================================================
; term_move
;
; In:
;   A = zero-based row, 16-bit
;   X = zero-based column, 16-bit
;
; Sends:
;   ESC [ row+1 ; col+1 H
;
; This version outputs row and column as three decimal digits with leading
; zeroes. Most terminals accept this.
; =============================================================================
;
term_move:
    sta .word0(temp_row)
    stx .word0(temp_col)

    sep #0x20

    lda #ASCII_ESC
    jsr .kbank term_putc

    lda #'['
    jsr .kbank term_putc

    lda .word0(temp_row)
    inc a
    jsr .kbank term_dec8

    lda #';'
    jsr .kbank term_putc

    lda .word0(temp_col)
    inc a
    jsr .kbank term_dec8

    lda #'H'
    jsr .kbank term_putc

    rep #0x30

    rts


; =============================================================================
; term_dec8
;
; In:
;   A = 8-bit value
;
; Output:
;   decimal value as three digits, with leading zeroes
;
; This routine expects to be called with M=0.
; It returns with M=0.
; =============================================================================

term_dec8:
    sta .word0 dec_value

    ; Hundreds digit.
    lda #0
    sta .word0 dec_digit

hundreds_loop$:
    lda .word0 dec_value
    cmp #100
    bcc hundreds_done$

    sbc #100
    sta .word0 dec_value
    inc .word0 dec_digit
    bra hundreds_loop$

hundreds_done$:
    lda .word0 dec_digit
    clc
    adc #'0'
    jsr .kbank term_putc

    ; Tens digit.
    lda #0
    sta .word0 dec_digit

tens_loop$:
    lda .word0 dec_value
    cmp #10
    bcc tens_done$

    sbc #10
    sta .word0 dec_value
    inc .word0 dec_digit
    bra tens_loop$

tens_done$:
    lda .word0 dec_digit
    clc
    adc #'0'
    jsr .kbank term_putc

    ; Ones digit.
    lda .word0 dec_value
    clc
    adc #'0'
    jsr .kbank term_putc

    rts
