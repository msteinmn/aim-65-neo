; =============================================================================
; view.s
;
; Screen refresh, vertical viewport scrolling (top_line), and status/help bars.
;
; Redraw modes (redraw_mode):
;   0 = move hardware cursor only
;   1 = update Ln/Col in status bar + move hardware cursor (no text redraw)
;   2 = redraw active screen row + full status bar + move hardware cursor
;   3 = full screen redraw (rows 0..20, status bar, help bars) + move cursor
;   4 = redraw from active cursor row downward + status bar (for line split/join)
; =============================================================================

    #include "editor_defs.h"

    .section editor_code, text

    .public view_init
    .public view_refresh
    .public view_full_redraw
    .public view_prompt_search
    .public draw_status_bar
    .public view_prompt_replace
    .public view_prompt_confirm
    .public view_prompt_goto_line
    .public clear_help_bars
    .public view_confirm_discard

    .extern term_clear
    .extern term_move
    .extern term_clear_eol
    .extern term_putc
    .extern term_dec8
    .extern resolve_row_ptr

    .extern temp_row
    .extern temp_char
    .extern char_count
    .extern cur_bank
    .extern cur_offset
    .extern line_count
    .extern line_table
    .extern buf_end_bank
    .extern buf_end_offset
    .extern cursor_row
    .extern cursor_col
    .extern top_line
    .extern dirty_flag
    .extern redraw_mode
    .extern file_write_out

    .extern key_get
    .extern search_len
    .extern search_buf
    .extern temp_col

    .extern replace_buf
    .extern replace_len
    .extern dec_value, dec_digit

    .extern goto_buf
    .extern current_filename
    .extern line_len_tmp


; =============================================================================
; view_init
; =============================================================================

view_init:
    rep #0x30
    stz .word0 top_line
    lda ##3
    sta .word0 redraw_mode
    rts


; =============================================================================
; view_ensure_visible (local helper)
; =============================================================================

view_ensure_visible:
    rep #0x30

    lda .word0 cursor_row
    cmp .word0 top_line
    bcs check_bottom$

    sta .word0 top_line
    lda ##3
    sta .word0 redraw_mode
    rts

check_bottom$:
    lda .word0 top_line
    clc
    adc ##TEXT_ROWS
    sta .word0 temp_row

    lda .word0 cursor_row
    cmp .word0 temp_row
    bcc visible_ok$

    sec
    sbc ##(TEXT_ROWS - 1)
    sta .word0 top_line
    lda ##3
    sta .word0 redraw_mode

visible_ok$:
    rts


; =============================================================================
; view_refresh
; =============================================================================

view_refresh:
    rep #0x30

    jsr .kbank view_ensure_visible

    lda .word0 redraw_mode
    cmp ##4
    beq do_from_cur$

    cmp ##3
    beq do_full$

    cmp ##2
    beq do_line$

    cmp ##1
    beq do_nav$

    bra position_cursor$

do_from_cur$:
    lda .word0 cursor_row
    sec
    sbc .word0 top_line
    beq fc_start$
    dec a
fc_start$:
    tax
fc_loop$:
    stx .word0 temp_row
    jsr .kbank draw_row
    rep #0x30
    ldx .word0 temp_row
    inx
    cpx ##TEXT_ROWS
    bne fc_loop$

    jsr .kbank draw_status_bar
    bra position_cursor$

do_full$:
    jsr .kbank view_full_redraw
    bra done$

do_line$:
    lda .word0 cursor_row
    sec
    sbc .word0 top_line
    tax
    jsr .kbank draw_row
    jsr .kbank draw_status_bar
    bra position_cursor$

do_nav$:
    jsr .kbank draw_status_coords

position_cursor$:
    rep #0x30
    lda .word0 cursor_row
    sec
    sbc .word0 top_line
    ldx .word0 cursor_col
    jsr .kbank term_move

done$:
    rep #0x30
    lda ##0
    sta .word0 redraw_mode
    rts


; =============================================================================
; view_full_redraw
; =============================================================================

view_full_redraw:
    rep #0x30

    ldx ##0

row_loop$:
    stx .word0 temp_row

    jsr .kbank draw_row
    rep #0x30

    ldx .word0 temp_row
    inx
    cpx ##TEXT_ROWS
    bne row_loop$

    jsr .kbank draw_status_bar
    jsr .kbank draw_help_bar

    rep #0x30
    lda .word0 cursor_row
    sec
    sbc .word0 top_line
    ldx .word0 cursor_col
    jsr .kbank term_move
    rep #0x30

    rts


; =============================================================================
; draw_row
; In: X = zero-based screen row (0 .. TEXT_ROWS - 1), 16-bit
; =============================================================================

draw_row:
    rep #0x30

    stx .word0 temp_row

    txa
    ldx ##0
    jsr .kbank term_move
    rep #0x30

    lda .word0 temp_row
    clc
    adc .word0 top_line

    cmp .word0 line_count
    bcc draw_text$

    jsr .kbank term_clear_eol
    rep #0x30
    rts


draw_text$:
    ; Resolve 3-byte line_table[buffer_row] -> cur_offset, cur_bank, line_len_tmp
    jsr .kbank resolve_row_ptr

    lda .word0 line_len_tmp
    sta .word0 char_count
    beq line_done$

    ; First character is at base offset + 1
    lda .word0 cur_offset
    inc a
    sta .word0 cur_offset

char_loop$:
    ldx .word0 cur_offset

    sep #0x20

    phb
    lda .word0 cur_bank
    pha
    plb

    lda abs:0,x

    plb

    jsr .kbank term_putc

    rep #0x30

    inc .word0 cur_offset

    dec .word0 char_count
    bne char_loop$

line_done$:
    jsr .kbank term_clear_eol
    rep #0x30
    rts


; =============================================================================
; draw_status_coords (Supports 4-digit line numbers up to 8192)
; =============================================================================

draw_status_coords:
    sep #0x20
    lda #ASCII_ESC
    jsr .kbank term_putc
    lda #'['
    jsr .kbank term_putc
    lda #'7'
    jsr .kbank term_putc
    lda #'m'
    jsr .kbank term_putc

    ; Move to STATUS_ROW, col 4 and print 1-based cursor_row (4 digits)
    rep #0x30
    lda ##STATUS_ROW
    ldx ##4
    jsr .kbank term_move

    lda .word0 cursor_row
    inc a
    jsr .kbank print_dec16_4dig

    ; Move to STATUS_ROW, col 18 and print 1-based cursor_col (3 digits)
    rep #0x30
    lda ##STATUS_ROW
    ldx ##18
    jsr .kbank term_move

    sep #0x20
    lda .word0 cursor_col
    inc a
    jsr .kbank term_dec8

    lda #ASCII_ESC
    jsr .kbank term_putc
    lda #'['
    jsr .kbank term_putc
    lda #'0'
    jsr .kbank term_putc
    lda #'m'
    jsr .kbank term_putc

    rep #0x30
    rts


; =============================================================================
; draw_status_bar
; Renders: " Ln 0001/0003  Col 001  [Modified]  File: [New Buffer]  Mem: 001kB"
; =============================================================================

draw_status_bar:
    rep #0x30
    lda ##STATUS_ROW
    ldx ##0
    jsr .kbank term_move

    sep #0x20
    lda #ASCII_ESC
    jsr .kbank term_putc
    lda #'['
    jsr .kbank term_putc
    lda #'7'
    jsr .kbank term_putc
    lda #'m'
    jsr .kbank term_putc

    ldx ##0
    jsr .kbank print_zstr_status_ln

    ; Print 1-based cursor_row (4 digits)
    rep #0x30
    lda .word0 cursor_row
    inc a
    jsr .kbank print_dec16_4dig

    sep #0x20
    lda #'/'
    jsr .kbank term_putc

    ; Print line_count (4 digits)
    rep #0x30
    lda .word0 line_count
    jsr .kbank print_dec16_4dig

    sep #0x20
    ldx ##0
    jsr .kbank print_zstr_status_col

    ; Print 1-based cursor_col (3 digits)
    lda .word0 cursor_col
    inc a
    jsr .kbank term_dec8

    ; Show [Modified] if dirty_flag != 0
    rep #0x30
    lda .word0 dirty_flag
    beq status_clean$

    sep #0x20
    ldx ##0
    jsr .kbank print_zstr_mod
    bra status_filename$

status_clean$:
    sep #0x20
    ldx ##0
    jsr .kbank print_zstr_clean

status_filename$:
    sep #0x20
    ldx ##0
status_flbl_loop$:
    lda long:str_file_label,x
    beq status_fname_val$
    phx
    jsr .kbank term_putc
    plx
    inx
    bra status_flbl_loop$

status_fname_val$:
    lda .word0 current_filename
    beq status_new_buf$

    ldx ##0
status_fn_loop$:
    lda .word0 current_filename,x
    beq status_mem$
    phx
    jsr .kbank term_putc
    plx
    inx
    bra status_fn_loop$

status_new_buf$:
    ldx ##0
status_nb_loop$:
    lda long:str_new_buffer,x
    beq status_mem$
    phx
    jsr .kbank term_putc
    plx
    inx
    bra status_nb_loop$

status_mem$:
    ; Print "  Mem: "
    sep #0x20
    ldx ##0
status_mlbl_loop$:
    lda long:str_mem_label,x
    beq status_mem_val$
    phx
    jsr .kbank term_putc
    plx
    inx
    bra status_mlbl_loop$

status_mem_val$:
    ; Total kB = (buf_end_bank - FIRST_TEXT_BANK) * 64 + ceil(buf_end_offset / 1024)
    rep #0x30
    lda .word0 buf_end_bank
    sec
    sbc ##FIRST_TEXT_BANK
    asl a
    asl a
    asl a
    asl a
    asl a
    asl a                           ; * 64 KB per bank
    sta .word0 dec_value

    lda .word0 buf_end_offset
    clc
    adc ##1023
    xba
    and ##0x00ff
    lsr a
    lsr a                           ; ceil(buf_end_offset / 1024)
    clc
    adc .word0 dec_value

    jsr .kbank print_dec16_3or4dig

    sep #0x20
    lda #'k'
    jsr .kbank term_putc
    lda #'B'
    jsr .kbank term_putc

status_pad$:
    jsr .kbank term_clear_eol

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
    rts


; =============================================================================
; Decimal Print Helpers for 16-bit Row / kB Counts
; =============================================================================

; Prints 16-bit A as 4 zero-padded decimal digits (0000..9999)
print_dec16_4dig:
    rep #0x30
    sta .word0 dec_value

    ; Thousands
    ldy ##0
pd4_1000$:
    lda .word0 dec_value
    cmp ##1000
    bcc pd4_1000_out$
    sec
    sbc ##1000
    sta .word0 dec_value
    iny
    bra pd4_1000$
pd4_1000_out$:
    sep #0x20
    tya
    clc
    adc #'0'
    jsr .kbank term_putc
    rep #0x30

    ; Hundreds
    ldy ##0
pd4_100$:
    lda .word0 dec_value
    cmp ##100
    bcc pd4_100_out$
    sec
    sbc ##100
    sta .word0 dec_value
    iny
    bra pd4_100$
pd4_100_out$:
    sep #0x20
    tya
    clc
    adc #'0'
    jsr .kbank term_putc

    ; Remaining 0..99 via term_dec8? Print tens & ones directly
    lda .word0 dec_value
    ldy ##0
pd4_10$:
    cmp #10
    bcc pd4_10_out$
    sec
    sbc #10
    iny
    bra pd4_10$
pd4_10_out$:
    pha
    tya
    clc
    adc #'0'
    jsr .kbank term_putc
    pla
    clc
    adc #'0'
    jsr .kbank term_putc
    rep #0x30
    rts

; Prints 16-bit A as 3 digits (000..999) or 4 digits (1000..1600)
print_dec16_3or4dig:
    rep #0x30
    cmp ##1000
    bcc pd3_under_1000$
    jmp .kbank print_dec16_4dig

pd3_under_1000$:
    sta .word0 dec_value
    ldy ##0
pd3_100$:
    lda .word0 dec_value
    cmp ##100
    bcc pd3_100_out$
    sec
    sbc ##100
    sta .word0 dec_value
    iny
    bra pd3_100$
pd3_100_out$:
    sep #0x20
    tya
    clc
    adc #'0'
    jsr .kbank term_putc

    lda .word0 dec_value
    ldy ##0
pd3_10$:
    cmp #10
    bcc pd3_10_out$
    sec
    sbc #10
    iny
    bra pd3_10$
pd3_10_out$:
    pha
    tya
    clc
    adc #'0'
    jsr .kbank term_putc
    pla
    clc
    adc #'0'
    jsr .kbank term_putc
    rep #0x30
    rts


print_zstr_status_ln:
    lda long:str_status_ln,x
    beq 1$
    phx
    jsr .kbank term_putc
    plx
    inx
    bra print_zstr_status_ln
1$:
    rts

print_zstr_status_col:
    lda long:str_status_col,x
    beq 2$
    phx
    jsr .kbank term_putc
    plx
    inx
    bra print_zstr_status_col
2$:
    rts

print_zstr_mod:
    lda long:str_status_mod,x
    beq 3$
    phx
    jsr .kbank term_putc
    plx
    inx
    bra print_zstr_mod
3$:
    rts

print_zstr_clean:
    lda long:str_status_clean,x
    beq 4$
    phx
    jsr .kbank term_putc
    plx
    inx
    bra print_zstr_clean
4$:
    rts


; =============================================================================
; draw_help_bar / clear_help_bars / Prompts (unchanged)
; =============================================================================

draw_help_bar:
    rep #0x30
    lda ##HELP_ROW_1
    ldx ##0
    jsr .kbank term_move

    sep #0x20
    ldx ##0
help1_loop$:
    lda long:str_help_bar_1,x
    beq help1_done$
    phx
    jsr .kbank term_putc
    plx
    inx
    bra help1_loop$

help1_done$:
    jsr .kbank term_clear_eol

    rep #0x30
    lda ##HELP_ROW_2
    ldx ##0
    jsr .kbank term_move

    sep #0x20
    ldx ##0
help2_loop$:
    lda long:str_help_bar_2,x
    beq help2_done$
    phx
    jsr .kbank term_putc
    plx
    inx
    bra help2_loop$

help2_done$:
    jsr .kbank term_clear_eol
    rep #0x30
    rts

clear_help_bars:
    rep #0x30
    lda ##HELP_ROW_1
    ldx ##0
    jsr .kbank term_move
    jsr .kbank term_clear_eol

    rep #0x30
    lda ##HELP_ROW_2
    ldx ##0
    jsr .kbank term_move
    jsr .kbank term_clear_eol
    rep #0x30
    rts

view_prompt_search:
    rep #0x30
    lda ##STATUS_ROW
    ldx ##0
    jsr .kbank term_move

    sep #0x20
    lda #ASCII_ESC
    jsr .kbank term_putc
    lda #'['
    jsr .kbank term_putc
    lda #'7'
    jsr .kbank term_putc
    lda #'m'
    jsr .kbank term_putc

    ldx ##0
prompt_lbl_loop$:
    lda long:str_search_word,x
    beq prompt_check_bracket$
    phx
    jsr .kbank term_putc
    plx
    inx
    bra prompt_lbl_loop$

prompt_check_bracket$:
    rep #0x30
    lda .word0 search_len
    beq prompt_print_colon$

    sep #0x20
    lda #' '
    jsr .kbank term_putc
    lda #'['
    jsr .kbank term_putc

    ldx ##0
prompt_prev_loop$:
    cpx .word0 search_len
    beq prompt_close_bracket$
    lda .word0 search_buf,x
    phx
    jsr .kbank term_putc
    plx
    inx
    bra prompt_prev_loop$

prompt_close_bracket$:
    lda #']'
    jsr .kbank term_putc

prompt_print_colon$:
    sep #0x20
    lda #':'
    jsr .kbank term_putc
    lda #' '
    jsr .kbank term_putc

    jsr .kbank term_clear_eol
    rep #0x30

    stz .word0 temp_col

prompt_key_loop$:
    jsr .kbank key_get
    rep #0x30

    cmp ##ASCII_CR
    beq prompt_submit$

    cmp ##ASCII_ESC
    beq prompt_cancel$
    cmp ##KEY_CTRL_C
    beq prompt_cancel$

    cmp ##ASCII_BS
    beq prompt_bs$
    cmp ##ASCII_DEL
    beq prompt_bs$

    cmp ##ASCII_PRINT_MIN
    bcc prompt_key_loop$
    cmp ##(ASCII_PRINT_MAX + 1)
    bcs prompt_key_loop$

    ldx .word0 temp_col
    cpx ##60
    bcs prompt_key_loop$

    sep #0x20
    sta .word0 search_buf,x
    jsr .kbank term_putc
    rep #0x30

    inc .word0 temp_col
    bra prompt_key_loop$

prompt_bs$:
    lda .word0 temp_col
    beq prompt_key_loop$

    dec .word0 temp_col
    sep #0x20
    lda #ASCII_BS
    jsr .kbank term_putc
    lda #ASCII_SPACE
    jsr .kbank term_putc
    lda #ASCII_BS
    jsr .kbank term_putc
    rep #0x30
    bra prompt_key_loop$

prompt_submit$:
    jsr .kbank prompt_reset_attr
    lda .word0 temp_col
    beq prompt_check_prev$
    sta .word0 search_len
    clc
    rts

prompt_check_prev$:
    lda .word0 search_len
    beq prompt_empty_fail$
    clc
    rts

prompt_cancel$:
    jsr .kbank prompt_reset_attr
prompt_empty_fail$:
    sec
    rts

prompt_reset_attr:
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
    rts

view_prompt_replace:
    rep #0x30
    lda ##STATUS_ROW
    ldx ##0
    jsr .kbank term_move

    sep #0x20
    lda #ASCII_ESC
    jsr .kbank term_putc
    lda #'['
    jsr .kbank term_putc
    lda #'7'
    jsr .kbank term_putc
    lda #'m'
    jsr .kbank term_putc

    ldx ##0
rprompt_lbl_loop$:
    lda long:str_replace_prompt,x
    beq rprompt_lbl_done$
    phx
    jsr .kbank term_putc
    plx
    inx
    bra rprompt_lbl_loop$

rprompt_lbl_done$:
    jsr .kbank term_clear_eol
    rep #0x30

    stz .word0 temp_col

rprompt_key_loop$:
    jsr .kbank key_get
    rep #0x30

    cmp ##ASCII_CR
    beq rprompt_submit$
    cmp ##ASCII_ESC
    beq rprompt_cancel$
    cmp ##KEY_CTRL_C
    beq rprompt_cancel$
    cmp ##ASCII_BS
    beq rprompt_bs$
    cmp ##ASCII_DEL
    beq rprompt_bs$

    cmp ##ASCII_PRINT_MIN
    bcc rprompt_key_loop$
    cmp ##(ASCII_PRINT_MAX + 1)
    bcs rprompt_key_loop$

    ldx .word0 temp_col
    cpx ##60
    bcs rprompt_key_loop$

    sep #0x20
    sta .word0 replace_buf,x
    jsr .kbank term_putc
    rep #0x30

    inc .word0 temp_col
    bra rprompt_key_loop$

rprompt_bs$:
    lda .word0 temp_col
    beq rprompt_key_loop$
    dec .word0 temp_col
    sep #0x20
    lda #ASCII_BS
    jsr .kbank term_putc
    lda #ASCII_SPACE
    jsr .kbank term_putc
    lda #ASCII_BS
    jsr .kbank term_putc
    rep #0x30
    bra rprompt_key_loop$

rprompt_submit$:
    jsr .kbank prompt_reset_attr
    lda .word0 temp_col
    sta .word0 replace_len
    clc
    rts

rprompt_cancel$:
    jsr .kbank prompt_reset_attr
    sec
    rts

view_prompt_confirm:
    rep #0x30
    lda ##STATUS_ROW
    ldx ##0
    jsr .kbank term_move

    sep #0x20
    lda #ASCII_ESC
    jsr .kbank term_putc
    lda #'['
    jsr .kbank term_putc
    lda #'7'
    jsr .kbank term_putc
    lda #'m'
    jsr .kbank term_putc

    ldx ##0
cprompt_loop$:
    lda long:str_confirm_prompt,x
    beq cprompt_done$
    phx
    jsr .kbank term_putc
    plx
    inx
    bra cprompt_loop$

cprompt_done$:
    jsr .kbank term_clear_eol
    jsr .kbank prompt_reset_attr

    rep #0x30
    lda .word0 cursor_row
    sec
    sbc .word0 top_line
    ldx .word0 cursor_col
    jsr .kbank term_move

cprompt_wait$:
    jsr .kbank key_get
    rep #0x30

    cmp ##ASCII_ESC
    beq c_cancel$
    cmp ##KEY_CTRL_C
    beq c_cancel$
    cmp ##'q'
    beq c_cancel$
    cmp ##'Q'
    beq c_cancel$

    cmp ##'y'
    beq c_yes$
    cmp ##'Y'
    beq c_yes$
    cmp ##ASCII_CR
    beq c_yes$

    cmp ##'n'
    beq c_no$
    cmp ##'N'
    beq c_no$

    cmp ##'a'
    beq c_all$
    cmp ##'A'
    beq c_all$

    bra cprompt_wait$

c_cancel$:
    lda ##0
    rts
c_yes$:
    lda ##1
    rts
c_no$:
    lda ##2
    rts
c_all$:
    lda ##3
    rts

view_prompt_goto_line:
    rep #0x30
    lda ##STATUS_ROW
    ldx ##0
    jsr .kbank term_move

    sep #0x20
    lda #ASCII_ESC
    jsr .kbank term_putc
    lda #'['
    jsr .kbank term_putc
    lda #'7'
    jsr .kbank term_putc
    lda #'m'
    jsr .kbank term_putc

    ldx ##0
gprompt_lbl_loop$:
    lda long:str_goto_prompt,x
    beq gprompt_lbl_done$
    phx
    jsr .kbank term_putc
    plx
    inx
    bra gprompt_lbl_loop$

gprompt_lbl_done$:
    jsr .kbank term_clear_eol
    rep #0x30

    stz .word0 temp_col

gprompt_key_loop$:
    jsr .kbank key_get
    rep #0x30

    cmp ##ASCII_CR
    beq gprompt_submit$
    cmp ##ASCII_ESC
    beq to_gprompt_cancel$
    cmp ##KEY_CTRL_C
    bne 1$
to_gprompt_cancel$:
    brl gprompt_cancel$
1$:
    cmp ##ASCII_BS
    beq gprompt_bs$
    cmp ##ASCII_DEL
    beq gprompt_bs$

    cmp ##'0'
    bcc gprompt_key_loop$
    cmp ##('9' + 1)
    bcs gprompt_key_loop$

    ldx .word0 temp_col
    cpx ##4
    bcs gprompt_key_loop$

    sep #0x20
    sta .word0 goto_buf,x
    jsr .kbank term_putc
    rep #0x30

    inc .word0 temp_col
    bra gprompt_key_loop$

gprompt_bs$:
    lda .word0 temp_col
    beq gprompt_key_loop$
    dec .word0 temp_col
    sep #0x20
    lda #ASCII_BS
    jsr .kbank term_putc
    lda #ASCII_SPACE
    jsr .kbank term_putc
    lda #ASCII_BS
    jsr .kbank term_putc
    rep #0x30
    bra gprompt_key_loop$

gprompt_submit$:
    jsr .kbank prompt_reset_attr
    lda .word0 temp_col
    beq gprompt_fail$

    stz .word0 dec_value
    ldx ##0
gprompt_parse_loop$:
    cpx .word0 temp_col
    beq gprompt_parse_done$

    lda .word0 dec_value
    asl a
    sta .word0 dec_digit
    asl a
    asl a
    clc
    adc .word0 dec_digit
    sta .word0 dec_value

    lda .word0 goto_buf,x
    and ##0x00ff
    sec
    sbc ##'0'
    clc
    adc .word0 dec_value
    sta .word0 dec_value

    inx
    bra gprompt_parse_loop$

gprompt_parse_done$:
    lda .word0 dec_value
    clc
    rts

gprompt_cancel$:
    jsr .kbank prompt_reset_attr
gprompt_fail$:
    sec
    rts

view_confirm_discard:
    rep #0x30
    lda .word0 dirty_flag
    bne vcd_prompt$
    clc
    rts

vcd_prompt$:
    lda ##STATUS_ROW
    ldx ##0
    jsr .kbank term_move

    sep #0x20
    lda #ASCII_ESC
    jsr .kbank term_putc
    lda #'['
    jsr .kbank term_putc
    lda #'7'
    jsr .kbank term_putc
    lda #'m'
    jsr .kbank term_putc

    ldx ##0
vcd_msg_loop$:
    lda long:str_save_prompt,x
    beq vcd_msg_done$
    phx
    jsr .kbank term_putc
    plx
    inx
    bra vcd_msg_loop$

vcd_msg_done$:
    jsr .kbank term_clear_eol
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

vcd_wait_key$:
    jsr .kbank key_get
    rep #0x30

    cmp ##'Y'
    beq vcd_yes$
    cmp ##'y'
    beq vcd_yes$
    cmp ##'N'
    beq vcd_no$
    cmp ##'n'
    beq vcd_no$
    cmp ##KEY_CTRL_C
    beq vcd_cancel$
    cmp ##ASCII_ESC
    beq vcd_cancel$
    bra vcd_wait_key$

vcd_yes$:
    jsr .kbank file_write_out
    clc
    rts

vcd_no$:
    clc
    rts

vcd_cancel$:
    sec
    rts


; =============================================================================
; Status & Help Strings
; =============================================================================

str_status_ln:
    .asciz " Ln "

str_status_col:
    .asciz "  Col "

str_status_mod:
    .asciz "  [Modified]"

str_status_clean:
    .asciz "            "

str_search_word:
    .asciz "Search"

str_replace_prompt:
    .asciz "Replace with: "

str_goto_prompt:
    .asciz "Enter line number: "

str_confirm_prompt:
    .asciz "Replace this instance?  [Y]es  [N]o  [A]ll  [Esc] Cancel"

str_file_label:
    .asciz "  File: "

str_mem_label:
    .asciz "  Mem: "

str_new_buffer:
    .asciz "[New Buffer]"

str_save_prompt:
    .asciz "Save modified buffer? (Y/N/^C): "

str_help_bar_1:
    .asciz "^O Write  ^R Read  ^W Where  ^\\ Repl   ^K Cut    M-6 Copy   ^U Paste  ^X Exit"

str_help_bar_2:
    .asciz "^_ GoTo   ^D Del   ^L Draw   ^A Home   ^E End    ^Y PrevPg  ^V NextPg"
