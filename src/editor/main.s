; =============================================================================
; main.s
;
; Editor main loop and key dispatch for version 0.2c.
; =============================================================================

    #include "editor_defs.h"

    .section editor_code, text

    .public editor_main
    .public editor_warm

    .extern term_init
    .extern term_exit
    .extern buffer_init
    .extern buf_get_cur_len
    .extern buf_clamp_col
    .extern buf_insert_char
    .extern buf_delete_char
    .extern buf_backspace
    .extern buf_split_line
    .extern view_init
    .extern view_refresh
    .extern key_get
    .extern buf_cut_line
    .extern buf_uncut_line
    .extern buf_copy_line

    .extern cursor_row
    .extern cursor_col
    .extern line_count
    .extern line_len_tmp
    .extern redraw_mode
    .extern temp_char

    .extern buf_search_forward
    .extern view_prompt_search
    .extern draw_status_bar

    .extern buf_replace_at_cursor
    .extern view_prompt_replace
    .extern view_prompt_confirm
    .extern repl_delta

    .extern view_prompt_goto_line
    .extern view_confirm_discard

    .extern file_write_out, file_read_in


; =============================================================================
; editor_main (Cold Start - initializes sample buffer)
; =============================================================================

editor_main:
    rep #0x30               ; 16-bit A/X/Y
    cld                     ; binary mode
    jsr .kbank editor_init
    bra main_loop


; =============================================================================
; editor_warm (Warm Start - preserves buffer, cursor, and cut/search state)
; =============================================================================

editor_warm:
    rep #0x30               ; 16-bit A/X/Y
    cld                     ; binary mode

    ; Safety fallback: if line_count is 0 or out of bounds, run cold init
    lda .word0 line_count
    beq warm_cold_fallback$
    cmp ##(MAX_LINES + 1)
    bcs warm_cold_fallback$

    jsr .kbank term_init
    lda ##3
    sta .word0 redraw_mode  ; Force full screen redraw of preserved buffer
    bra main_loop

warm_cold_fallback$:
    jsr .kbank editor_init

main_loop:
    jsr .kbank view_refresh
    jsr .kbank key_get
    jsr .kbank editor_dispatch
    bcc main_loop

    jsr .kbank editor_exit

    rts


; =============================================================================
; editor_init
; =============================================================================

editor_init:
    jsr .kbank term_init
    jsr .kbank buffer_init
    jsr .kbank view_init
    rts


; =============================================================================
; editor_exit
; =============================================================================

editor_exit:
    jsr .kbank term_exit
    rts


; =============================================================================
; editor_dispatch
;
; In:
;   A = 16-bit key code from key_get
;
; Out:
;   Carry clear = continue editor loop
;   Carry set   = exit editor
; =============================================================================

editor_dispatch:
    rep #0x30

    cmp ##KEY_CTRL_X
    bne 1$
    brl exit_requested$
1$:
    cmp ##KEY_CTRL_L
    bne 2$
    brl redraw_requested$
2$:
    cmp ##KEY_UP
    bne 3$
    brl move_up$
3$:
    cmp ##KEY_DOWN
    bne 4$
    brl move_down$
4$:
    cmp ##KEY_LEFT
    beq to_left$
    cmp ##KEY_CTRL_B
    bne 5$
to_left$:
    brl move_left$
5$:
    cmp ##KEY_RIGHT
    beq to_right$
    cmp ##KEY_CTRL_F
    bne 6$
to_right$:
    brl move_right$
6$:
    cmp ##KEY_CTRL_A
    bne 7$
    brl move_bol$
7$:
    cmp ##KEY_CTRL_E
    bne 8$
    brl move_eol$
8$:
    cmp ##KEY_CTRL_Y
    beq to_page_up$
    cmp ##KEY_PGUP
    bne 9$
to_page_up$:
    brl page_up$
9$:
    cmp ##KEY_CTRL_V
    beq to_page_down$
    cmp ##KEY_PGDN
    bne 10$
to_page_down$:
    brl page_down$
10$:
    cmp ##KEY_CTRL_D
    bne 11$
    brl delete_char$
11$:
    cmp ##ASCII_CR
    bne 12$
    brl split_line$
12$:
    cmp ##ASCII_BS
    beq to_bs$
    cmp ##ASCII_DEL
    bne 13$
to_bs$:
    brl backspace_char$
13$:
    cmp ##ASCII_TAB
    bne 14$
    brl insert_tab$
14$:
    cmp ##KEY_CTRL_K
    bne 15$
    brl cut_line$
15$:
    cmp ##KEY_CTRL_U
    bne 16$
    brl uncut_line$
16$:
    cmp ##KEY_COPY_LINE
    bne 17$
    brl copy_line$
17$:
    cmp ##KEY_CTRL_W
    bne 18$
    brl search_where$
18$:
    cmp ##KEY_CTRL_BACKSLASH
    bne 19$
    brl search_replace$
19$:
    cmp ##KEY_CTRL_UNDERSCORE
    beq to_goto_line$
    cmp ##KEY_GOTO_LINE
    bne 20$
to_goto_line$:
    brl goto_line$
20$:
    cmp ##KEY_CTRL_O
    bne 21$
    brl write_out$
21$:
    cmp ##KEY_CTRL_R
    bne 22$
    brl read_file$
22$:
    ; Check printable ASCII range ($20 .. $7E)
    cmp ##ASCII_PRINT_MIN
    bcc 23$
    cmp ##(ASCII_PRINT_MAX + 1)
    bcs 23$

    ; Insert printable character
    jsr .kbank buf_insert_char
    lda ##2
    sta .word0 redraw_mode
    clc
    rts

23$:
    brl unhandled$


; --- Exit / Full Redraw ---

exit_requested$:
    jsr .kbank view_confirm_discard
    bcc do_exit$
    lda ##3
    sta .word0 redraw_mode          ; Cancelled (^C/Esc): restore full screen
    clc
    rts
do_exit$:
    sec
    rts

redraw_requested$:
    lda ##3
    sta .word0 redraw_mode
    clc
    rts


; --- Cursor & Page Movement (redraw_mode = 1 updates status bar Ln/Col + cursor;
;     view_ensure_visible automatically upgrades to mode 3 if top_line scrolls) ---

move_up$:
    lda .word0 cursor_row
    beq nav_done$
    dec .word0 cursor_row
    jsr .kbank buf_clamp_col
    bra nav_done$

move_down$:
    lda .word0 cursor_row
    inc a
    cmp .word0 line_count
    bcs nav_done$
    sta .word0 cursor_row
    jsr .kbank buf_clamp_col
    bra nav_done$

page_up$:
    lda .word0 cursor_row
    beq nav_done$
    cmp ##TEXT_ROWS
    bcs page_up_sub$
    stz .word0 cursor_row
    jsr .kbank buf_clamp_col
    bra nav_done$
page_up_sub$:
    sec
    sbc ##TEXT_ROWS
    sta .word0 cursor_row
    jsr .kbank buf_clamp_col
    bra nav_done$

page_down$:
    lda .word0 cursor_row
    clc
    adc ##TEXT_ROWS
    cmp .word0 line_count
    bcc page_down_ok$
    lda .word0 line_count
    dec a
page_down_ok$:
    sta .word0 cursor_row
    jsr .kbank buf_clamp_col
    bra nav_done$

move_left$:
    lda .word0 cursor_col
    beq nav_done$
    dec .word0 cursor_col
    bra nav_done$

move_right$:
    jsr .kbank buf_get_cur_len      ; sets line_len_tmp
    lda .word0 cursor_col
    cmp .word0 line_len_tmp
    bcs nav_done$
    inc .word0 cursor_col
    bra nav_done$

move_bol$:
    lda ##0
    sta .word0 cursor_col
    bra nav_done$

move_eol$:
    jsr .kbank buf_get_cur_len      ; A = line_len_tmp
    sta .word0 cursor_col

nav_done$:
    lda ##1
    sta .word0 redraw_mode
    clc
    rts

copy_line$:
    jsr .kbank buf_copy_line
    sta .word0 redraw_mode
    clc
    rts


; --- Line Split, Deletion & Tab Expansion ---
delete_char$:
    lda .word0 line_count
    pha
    jsr .kbank buf_delete_char
    pla
    cmp .word0 line_count
    bne del_joined$
    lda ##2
    sta .word0 redraw_mode
    clc
    rts
del_joined$:
    lda ##4
    sta .word0 redraw_mode
    clc
    rts

cut_line$:
    jsr .kbank buf_cut_line
    sta .word0 redraw_mode
    clc
    rts

uncut_line$:
    jsr .kbank buf_uncut_line
    sta .word0 redraw_mode
    clc
    rts

split_line$:
    jsr .kbank buf_split_line
    lda ##4
    sta .word0 redraw_mode
    clc
    rts

backspace_char$:
    lda .word0 line_count
    pha
    jsr .kbank buf_backspace
    pla
    cmp .word0 line_count
    bne bs_joined$
    lda ##2
    sta .word0 redraw_mode
    clc
    rts
bs_joined$:
    lda ##4
    sta .word0 redraw_mode
    clc
    rts

insert_tab$:
    ; Insert spaces up to next TAB_WIDTH boundary (4 columns)
tab_loop$:
    lda ##ASCII_SPACE
    jsr .kbank buf_insert_char
    lda .word0 cursor_col
    and ##(TAB_WIDTH - 1)
    bne tab_loop$

    lda ##2
    sta .word0 redraw_mode
    clc
    rts


unhandled$:
    lda ##0
    sta .word0 redraw_mode
    clc
    rts


search_where$:
    jsr .kbank view_prompt_search
    bcs search_done$
    jsr .kbank buf_search_forward
search_done$:
    ; Always redraw full status bar (mode 3, or redraw_status + cursor)
    jsr .kbank draw_status_bar
    lda ##1
    sta .word0 redraw_mode
    clc
    rts


search_replace$:
    jsr .kbank view_prompt_search
    bcs repl_exit$

    jsr .kbank view_prompt_replace
    bcs repl_exit$

    ; Step cursor_col back by 1 (if > 0) so a match starting right at cursor_col is found
    lda .word0 cursor_col
    beq repl_init_mode$
    dec .word0 cursor_col

repl_init_mode$:
    stz .word0 repl_delta           ; repl_delta = 0 (interactive), 1 (Replace All)

repl_next_match$:
    jsr .kbank buf_search_forward
    bcs repl_exit$

    ; Refresh viewport so the match is visible on screen
    lda ##3
    sta .word0 redraw_mode
    jsr .kbank view_refresh

    ; If Replace All is active, skip prompt
    lda .word0 repl_delta
    bne repl_do_one$

    jsr .kbank view_prompt_confirm
    cmp ##0
    beq repl_exit$                  ; Esc / Cancel
    cmp ##2
    beq repl_next_match$            ; No -> skip to next match
    cmp ##3
    bne repl_do_one$

    ; User chose [A]ll
    lda ##1
    sta .word0 repl_delta

repl_do_one$:
    jsr .kbank buf_replace_at_cursor
    ; Adjust cursor_col back by 1 if > 0 because buf_search_forward starts at cursor_col + 1
    lda .word0 cursor_col
    beq repl_loop_cont$
    dec .word0 cursor_col
repl_loop_cont$:
    brl repl_next_match$

repl_exit$:
    lda ##3
    sta .word0 redraw_mode
    clc
    rts


goto_line$:
    jsr .kbank view_prompt_goto_line
    bcs goto_done$

    ; Clamp 1-based input A to [1 .. line_count]
    cmp ##1
    bcs goto_min_ok$
    lda ##1
goto_min_ok$:
    cmp .word0 line_count
    bcc goto_set$
    beq goto_set$
    lda .word0 line_count

goto_set$:
    dec a                           ; Convert 1-based line number to 0-based cursor_row
    sta .word0 cursor_row
    stz .word0 cursor_col

goto_done$:
    jsr .kbank draw_status_bar
    lda ##1
    sta .word0 redraw_mode
    clc
    rts

write_out$:
    jsr .kbank file_write_out
    lda ##3
    sta .word0 redraw_mode
    clc
    rts

read_file$:
    jsr .kbank view_confirm_discard
    bcs read_cancel$
    jsr .kbank file_read_in
read_cancel$:
    lda ##3
    sta .word0 redraw_mode
    clc
    rts
