; =============================================================================
; key.s
;
; Keyboard input and ANSI escape sequence decoder for version 0.3.
; =============================================================================

    #include "editor_defs.h"

    .section editor_code, text

    .public key_get
    .extern mon_in


; =============================================================================
; key_read_byte (local helper)
;
; Blocks until mon_in returns a non-zero byte in A (16-bit zero-extended).
; =============================================================================

key_read_byte:
    jsr .kbank mon_in
    cmp ##0
    beq key_read_byte
    rts


; =============================================================================
; key_get
;
; Out:
;   A = 16-bit ASCII key ($0001..$00FF) or virtual keycode ($0100..$0106)
; =============================================================================

key_get:
    jsr .kbank key_read_byte

    cmp ##ASCII_ESC
    bne done$

    ; Wait for second byte of escape sequence ('6', '[', or 'O')
    jsr .kbank key_read_byte
    cmp ##'6'
    beq ret_copy_line$
    cmp ##'g'
    beq ret_goto_line$
    cmp ##'G'
    beq ret_goto_line$
    cmp ##'['
    beq read_dir$
    cmp ##'O'
    beq read_dir$

    ; Unrecognized escape sequence: ignore and wait for next key
    bra key_get

ret_copy_line$:
    lda ##KEY_COPY_LINE
    rts

ret_goto_line$:
    lda ##KEY_GOTO_LINE
    rts

read_dir$:
    jsr .kbank key_read_byte
    cmp ##'A'
    beq ret_up$
    cmp ##'B'
    beq ret_down$
    cmp ##'C'
    beq ret_right$
    cmp ##'D'
    beq ret_left$
    cmp ##'3'
    beq check_del_tilde$
    cmp ##'5'
    beq check_pgup_tilde$
    cmp ##'6'
    beq check_pgdn_tilde$

    ; Ignore unknown CSI/SS3 sequences
    bra key_get

ret_up$:
    lda ##KEY_UP
    rts
ret_down$:
    lda ##KEY_DOWN
    rts
ret_right$:
    lda ##KEY_RIGHT
    rts
ret_left$:
    lda ##KEY_LEFT
    rts

done$:
    rts


check_del_tilde$:
    jsr .kbank key_read_byte
    cmp ##'~'
    bne to_key_get$
    lda ##KEY_CTRL_D
    rts

check_pgup_tilde$:
    jsr .kbank key_read_byte
    cmp ##'~'
    bne to_key_get$
    lda ##KEY_PGUP
    rts

check_pgdn_tilde$:
    jsr .kbank key_read_byte
    cmp ##'~'
    bne to_key_get$
    lda ##KEY_PGDN
    rts

to_key_get$:
    brl key_get
