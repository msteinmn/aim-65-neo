; =============================================================================
; buffer.s
;
; Multi-bank packed text buffer starting at FIRST_TEXT_BANK ($07) through
; LAST_TEXT_BANK ($1F).
;
; Each line is stored contiguously within a single bank as:
;   [1-byte length][length bytes of ASCII text]
;
; line_table[row] is a 3-byte descriptor at (line_table + row * 3):
;   +0..+1 : 16-bit byte offset within bank
;   +2     : 8-bit bank number ($07..$1F)
; =============================================================================

    #include "editor_defs.h"

    .section editor_code, text

    .public buffer_init
    .public buffer_clear
    .public buf_get_cur_len
    .public buf_clamp_col
    .public buf_insert_char
    .public buf_delete_char
    .public buf_backspace
    .public buf_split_line
    .public buf_cut_line
    .public buf_uncut_line
    .public buf_copy_line
    .public buf_search_forward
    .public buf_replace_at_cursor
    .public resolve_row_ptr
    .public get_bank_limit

    .extern line_count
    .extern line_table
    .extern buf_end_bank
    .extern buf_end_offset
    .extern mvn_stub
    .extern mvp_stub
    .extern cursor_row
    .extern cursor_col
    .extern top_line
    .extern dirty_flag
    .extern cur_entry
    .extern cur_bank
    .extern cur_offset
    .extern line_len_tmp
    .extern src_offset
    .extern dst_offset
    .extern copy_count
    .extern temp_char
    .extern temp_row
    .extern temp_col
    .extern cut_buffer
    .extern cut_len
    .extern search_buf
    .extern search_len
    .extern replace_buf
    .extern replace_len
    .extern current_filename


; =============================================================================
; Internal Helper: init_mv_stubs
; Initializes 6-byte self-modifying MVN / MVP trampolines in Bank $06 BSS:
;   +0: $8B        (PHB)
;   +1: $54/$44    (MVN / MVP)
;   +2: dst_bank
;   +3: src_bank
;   +4: $AB        (PLB)
;   +5: $60        (RTS)
; =============================================================================

init_mv_stubs:
    sep #0x20
    lda #0x8b                       ; PHB
    sta .word0 mvn_stub
    sta .word0 mvp_stub
    lda #0x54                       ; MVN
    sta .word0 (mvn_stub + 1)
    lda #0x44                       ; MVP
    sta .word0 (mvp_stub + 1)
    lda #0xab                       ; PLB
    sta .word0 (mvn_stub + 4)
    sta .word0 (mvp_stub + 4)
    lda #0x6b                       ; RTL
    sta .word0 (mvn_stub + 5)
    sta .word0 (mvp_stub + 5)
    rep #0x30
    rts


; =============================================================================
; Helper: get_bank_limit
; In:  A = 16-bit bank number ($07..$1F)
; Out: A = usable byte limit in that bank (BANK7_LIMIT for $07, EXT_BANK_LIMIT else)
; =============================================================================

get_bank_limit:
    cmp ##FIRST_TEXT_BANK
    bne gbl_ext$
    lda ##BANK7_LIMIT
    rts
gbl_ext$:
    lda ##EXT_BANK_LIMIT
    rts


; =============================================================================
; Helper: row_to_table_idx
; In:  A = 0-based row index (0 .. MAX_LINES - 1)
; Out: X = row * 3 (byte offset into line_table)
; =============================================================================

row_to_table_idx:
    sta .word0 cur_entry
    asl a
    clc
    adc .word0 cur_entry
    tax
    rts


; =============================================================================
; Helper: resolve_row_ptr
; In:  A = 0-based row index
; Out: cur_offset = 16-bit offset, cur_bank = 16-bit bank ($07..$1F),
;      line_len_tmp = 16-bit length of that line
; =============================================================================

resolve_row_ptr:
    rep #0x30
    jsr .kbank row_to_table_idx
    lda .word0 line_table,x
    sta .word0 cur_offset
    lda .word0 (line_table + 2),x
    and ##0x00ff
    sta .word0 cur_bank

    ldx .word0 cur_offset
    sep #0x20
    phb
    lda .word0 cur_bank
    pha
    plb
    lda abs:0,x
    plb
    rep #0x30
    and ##0x00ff
    sta .word0 line_len_tmp
    rts


; =============================================================================
; Helper: find_bank_tail_end
; Finds the end offset of all lines residing in `cur_bank`, starting at `row`
; (passed in A).
; Out: src_offset = 16-bit end offset in `cur_bank` (right after last line in `cur_bank`)
; =============================================================================

find_bank_tail_end:
    rep #0x30
    sta .word0 temp_row
fbte_loop$:
    lda .word0 temp_row
    cmp .word0 line_count
    bcs fbte_done$

    jsr .kbank row_to_table_idx
    lda .word0 (line_table + 2),x
    and ##0x00ff
    cmp .word0 cur_bank
    bne fbte_done$

    ; Advance src_offset past this line: offset + 1 + len
    lda .word0 line_table,x
    sta .word0 src_offset
    tax
    sep #0x20
    phb
    lda .word0 cur_bank
    pha
    plb
    lda abs:0,x
    plb
    rep #0x30
    and ##0x00ff
    inc a
    clc
    adc .word0 src_offset
    sta .word0 src_offset

    inc .word0 temp_row
    bra fbte_loop$

fbte_done$:
    rts


; =============================================================================
; Internal Helper: shift_bank_right
; Inserts `copy_count` bytes at `dst_offset` within `cur_bank` by shifting
; [dst_offset .. bank_tail_end - 1] right by `copy_count` using MVP.
; Updates buf_end_offset += copy_count if cur_bank == buf_end_bank.
; In:  cur_bank, cursor_row, dst_offset, copy_count (> 0)
; Out: Carry Clear = OK, Carry Set = bank full (limit exceeded)
; =============================================================================

shift_bank_right:
    rep #0x30
    lda .word0 cursor_row
    jsr .kbank find_bank_tail_end   ; src_offset = end of used bytes in cur_bank

    lda .word0 cur_bank
    jsr .kbank get_bank_limit
    sta .word0 temp_col             ; temp_col = max byte offset in cur_bank

    lda .word0 src_offset
    clc
    adc .word0 copy_count
    cmp .word0 temp_col
    bcc sbr_has_room$
    sec
    rts

sbr_has_room$:
    ; Bytes to move = src_offset - dst_offset
    lda .word0 src_offset
    sec
    sbc .word0 dst_offset
    bcc sbr_no_move$
    beq sbr_no_move$

    ; Patch mvp_stub bank operands (dst_bank, src_bank)
    sep #0x20
    lda .word0 cur_bank
    sta .word0 (mvp_stub + 2)
    sta .word0 (mvp_stub + 3)
    rep #0x30

    ldx .word0 src_offset
    dex                             ; X = highest source byte
    txa
    clc
    adc .word0 copy_count
    tay                             ; Y = highest dest byte

    lda .word0 src_offset
    sec
    sbc .word0 dst_offset
    dec a                           ; A = count - 1 for MVP

    jsl long:mvp_stub

sbr_no_move$:
    lda .word0 cur_bank
    cmp .word0 buf_end_bank
    bne sbr_ok$
    lda .word0 buf_end_offset
    clc
    adc .word0 copy_count
    sta .word0 buf_end_offset
sbr_ok$:
    clc
    rts


; =============================================================================
; Internal Helper: shift_bank_left
; Deletes `copy_count` bytes starting at `dst_offset` within `cur_bank` by
; shifting [dst_offset + copy_count .. bank_tail_end - 1] left using MVN.
; Updates buf_end_offset -= copy_count if cur_bank == buf_end_bank.
; In:  cur_bank, cursor_row, dst_offset, copy_count (> 0)
; =============================================================================

shift_bank_left:
    rep #0x30
    lda .word0 cursor_row
    jsr .kbank find_bank_tail_end   ; src_offset = end of used bytes in cur_bank
    lda .word0 src_offset
    pha                             ; Save bank_tail_end on stack

    lda .word0 dst_offset
    clc
    adc .word0 copy_count
    sta .word0 src_offset           ; Source = dst_offset + copy_count

    pla                             ; A = bank_tail_end
    sec
    sbc .word0 src_offset
    bcc sblf_no_move$
    beq sblf_no_move$

    dec a                           ; A = count - 1 for MVN
    pha                             ; Save count - 1

    sep #0x20
    lda .word0 cur_bank
    sta .word0 (mvn_stub + 2)
    sta .word0 (mvn_stub + 3)
    rep #0x30

    pla                             ; A = count - 1
    ldx .word0 src_offset           ; X = lowest source byte
    ldy .word0 dst_offset           ; Y = lowest dest byte
    jsl long:mvn_stub

sblf_no_move$:
    lda .word0 cur_bank
    cmp .word0 buf_end_bank
    bne sblf_done$
    lda .word0 buf_end_offset
    sec
    sbc .word0 copy_count
    sta .word0 buf_end_offset
sblf_done$:
    rts


; =============================================================================
; Internal Helper: adjust_bank_line_table_from
; Adjusts line_table[temp_row ..] for all contiguous rows in `cur_bank`
; by +copy_count (when temp_col == 0) or -copy_count (when temp_col == 1).
; =============================================================================

adjust_bank_line_table_from:
    rep #0x30
ablt_loop$:
    lda .word0 temp_row
    cmp .word0 line_count
    bcs ablt_done$

    jsr .kbank row_to_table_idx
    lda .word0 (line_table + 2),x
    and ##0x00ff
    cmp .word0 cur_bank
    bne ablt_done$                  ; Stop when reaching next bank

    lda .word0 temp_col
    bne ablt_sub$

    lda .word0 line_table,x
    clc
    adc .word0 copy_count
    sta .word0 line_table,x
    bra ablt_next$

ablt_sub$:
    lda .word0 line_table,x
    sec
    sbc .word0 copy_count
    sta .word0 line_table,x

ablt_next$:
    inc .word0 temp_row
    bra ablt_loop$

ablt_done$:
    rts


; =============================================================================
; buffer_init (Cold Start with Sample Text in Bank $07)
; =============================================================================

buffer_init:
    rep #0x30
    cld

    jsr .kbank init_mv_stubs

    lda ##FIRST_TEXT_BANK
    sta .word0 buf_end_bank
    lda ##TEXT_BASE_OFFSET
    sta .word0 buf_end_offset

    ; line_table[0] = (TEXT_BASE_OFFSET, FIRST_TEXT_BANK)
    sta .word0 line_table
    sep #0x20
    lda #FIRST_TEXT_BANK
    sta .word0 (line_table + 2)
    rep #0x30

    lda ##3
    sta .word0 line_count

    ; --- Pack sample_0 into line 0 ---
    ldx ##0
    ldy .word0 buf_end_offset
    iny
bi_s0_loop$:
    sep #0x20
    lda long:sample_0,x
    beq bi_s0_done$
    phb
    pha
    lda #FIRST_TEXT_BANK
    pha
    plb
    pla
    sta abs:0,y
    plb
    rep #0x30
    inx
    iny
    bra bi_s0_loop$
bi_s0_done$:
    rep #0x30
    sty .word0 buf_end_offset
    txa
    ldx .word0 line_table
    sep #0x20
    phb
    pha
    lda #FIRST_TEXT_BANK
    pha
    plb
    pla
    sta abs:0,x
    plb
    rep #0x30

    ; --- Pack sample_1 into line 1 (offset = 3) ---
    lda .word0 buf_end_offset
    sta .word0 (line_table + 3)
    sep #0x20
    lda #FIRST_TEXT_BANK
    sta .word0 (line_table + 5)
    rep #0x30

    ldx ##0
    ldy .word0 buf_end_offset
    iny
bi_s1_loop$:
    sep #0x20
    lda long:sample_1,x
    beq bi_s1_done$
    phb
    pha
    lda #FIRST_TEXT_BANK
    pha
    plb
    pla
    sta abs:0,y
    plb
    rep #0x30
    inx
    iny
    bra bi_s1_loop$
bi_s1_done$:
    rep #0x30
    sty .word0 buf_end_offset
    txa
    ldx .word0 (line_table + 3)
    sep #0x20
    phb
    pha
    lda #FIRST_TEXT_BANK
    pha
    plb
    pla
    sta abs:0,x
    plb
    rep #0x30

    ; --- Pack sample_2 into line 2 (offset = 6) ---
    lda .word0 buf_end_offset
    sta .word0 (line_table + 6)
    sep #0x20
    lda #FIRST_TEXT_BANK
    sta .word0 (line_table + 8)
    rep #0x30

    ldx ##0
    ldy .word0 buf_end_offset
    iny
bi_s2_loop$:
    sep #0x20
    lda long:sample_2,x
    beq bi_s2_done$
    phb
    pha
    lda #FIRST_TEXT_BANK
    pha
    plb
    pla
    sta abs:0,y
    plb
    rep #0x30
    inx
    iny
    bra bi_s2_loop$
bi_s2_done$:
    rep #0x30
    sty .word0 buf_end_offset
    txa
    ldx .word0 (line_table + 6)
    sep #0x20
    phb
    pha
    lda #FIRST_TEXT_BANK
    pha
    plb
    pla
    sta abs:0,x
    plb
    rep #0x30

    stz .word0 cursor_row
    stz .word0 top_line
    stz .word0 cursor_col
    stz .word0 dirty_flag
    stz .word0 cut_len
    stz .word0 search_len
    stz .word0 replace_len
    stz .word0 current_filename
    rts


; =============================================================================
; buffer_clear (Single Empty Line for Ctrl-R)
; =============================================================================

buffer_clear:
    rep #0x30
    jsr .kbank init_mv_stubs

    lda ##FIRST_TEXT_BANK
    sta .word0 buf_end_bank
    lda ##TEXT_BASE_OFFSET
    sta .word0 line_table
    sta .word0 dst_offset

    sep #0x20
    lda #FIRST_TEXT_BANK
    sta .word0 (line_table + 2)

    phb
    lda #FIRST_TEXT_BANK
    pha
    plb
    ldx .word0 dst_offset
    lda #0
    sta abs:0,x
    plb
    rep #0x30

    lda ##(TEXT_BASE_OFFSET + 1)
    sta .word0 buf_end_offset
    lda ##1
    sta .word0 line_count

    stz .word0 cursor_row
    stz .word0 top_line
    stz .word0 cursor_col
    stz .word0 dirty_flag
    stz .word0 current_filename
    rts


; =============================================================================
; buf_get_cur_len / buf_clamp_col
; =============================================================================

buf_get_cur_len:
    rep #0x30
    lda .word0 cursor_row
    jsr .kbank resolve_row_ptr
    lda .word0 line_len_tmp
    rts

buf_clamp_col:
    jsr .kbank buf_get_cur_len
    lda .word0 cursor_col
    cmp .word0 line_len_tmp
    bcc clamp_ok$
    lda .word0 line_len_tmp
    sta .word0 cursor_col
clamp_ok$:
    rts


; =============================================================================
; buf_insert_char (In: A = char)
; =============================================================================

buf_insert_char:
    rep #0x30
    and ##0x00ff
    sta .word0 temp_char

    jsr .kbank buf_get_cur_len
    lda .word0 line_len_tmp
    cmp ##MAX_LINE_LEN
    bcs bic_done$

    ; dst_offset = cur_offset + 1 + cursor_col
    lda .word0 cur_offset
    clc
    adc ##1
    adc .word0 cursor_col
    sta .word0 dst_offset

    lda ##1
    sta .word0 copy_count
    jsr .kbank shift_bank_right
    bcs bic_done$

    ; Write character at dst_offset and increment line length byte at cur_offset
    ldx .word0 dst_offset
    ldy .word0 cur_offset
    sep #0x20
    lda .word0 temp_char
    pha
    phb
    lda .word0 cur_bank
    pha
    plb
    lda 2,s
    sta abs:0,x
    lda abs:0,y
    inc a
    sta abs:0,y
    plb
    pla
    rep #0x30

    ; Shift line_table[cursor_row + 1 ..] in cur_bank += 1
    lda .word0 cursor_row
    inc a
    sta .word0 temp_row
    lda ##1
    sta .word0 copy_count
    stz .word0 temp_col
    jsr .kbank adjust_bank_line_table_from

    inc .word0 cursor_col
    lda ##1
    sta .word0 dirty_flag

bic_done$:
    rts


; =============================================================================
; buf_delete_char (Delete at cursor_col, or join next line if at EOL)
; =============================================================================

buf_delete_char:
    rep #0x30
    jsr .kbank buf_get_cur_len
    lda .word0 cursor_col
    cmp .word0 line_len_tmp
    bcs bdc_check_join$

    ; Delete 1 char inside current line at cur_offset + 1 + cursor_col
    lda .word0 cur_offset
    clc
    adc ##1
    adc .word0 cursor_col
    sta .word0 dst_offset

    lda ##1
    sta .word0 copy_count
    jsr .kbank shift_bank_left

    ldy .word0 cur_offset
    sep #0x20
    phb
    lda .word0 cur_bank
    pha
    plb
    lda abs:0,y
    dec a
    sta abs:0,y
    plb
    rep #0x30

    lda .word0 cursor_row
    inc a
    sta .word0 temp_row
    lda ##1
    sta .word0 copy_count
    sta .word0 temp_col               ; subtract 1
    jsr .kbank adjust_bank_line_table_from

    lda ##1
    sta .word0 dirty_flag
    rts

bdc_check_join$:
    ; Join line[cursor_row + 1] onto line[cursor_row] if next line exists
    lda .word0 cursor_row
    inc a
    cmp .word0 line_count
    bcc bdc_has_next$
    brl bdc_done$
bdc_has_next$:

    ; Resolve next line's (offset, bank, length)
    jsr .kbank row_to_table_idx
    lda .word0 line_table,x
    sta .word0 src_offset
    lda .word0 (line_table + 2),x
    and ##0x00ff
    sta .word0 temp_col             ; temp_col = next line's bank

    ldx .word0 src_offset
    sep #0x20
    phb
    lda .word0 temp_col
    pha
    plb
    lda abs:0,x
    plb
    rep #0x30
    and ##0x00ff
    sta .word0 temp_char            ; temp_char = next_len

    ; Check combined length <= MAX_LINE_LEN
    clc
    adc .word0 line_len_tmp
    cmp ##(MAX_LINE_LEN + 1)
    bcc bdc_len_ok$
    brl bdc_done$
bdc_len_ok$:

    ; Case A: Both lines are in the same bank -> fast in-place 1-byte header removal
    lda .word0 temp_col
    cmp .word0 cur_bank
    bne bdc_cross_bank_join$

    ; Update current line length = line_len_tmp + next_len
    sep #0x20
    lda .word0 temp_char
    clc
    adc .word0 line_len_tmp
    ldy .word0 cur_offset
    phb
    pha
    lda .word0 cur_bank
    pha
    plb
    pla
    sta abs:0,y
    plb
    rep #0x30

    ; Erase next line's 1-byte length header at src_offset
    lda .word0 src_offset
    sta .word0 dst_offset
    lda ##1
    sta .word0 copy_count
    jsr .kbank shift_bank_left

    ; Remove 3-byte slot line_table[cursor_row + 1] and subtract 1 from offsets in cur_bank
    lda .word0 cursor_row
    inc a
    sta .word0 temp_row
bdc_tbl_shift$:
    lda .word0 temp_row
    inc a
    cmp .word0 line_count
    bcs bdc_tbl_done$
    lda .word0 temp_row
    jsr .kbank row_to_table_idx     ; X = temp_row * 3
    lda .word0 (line_table + 5),x
    and ##0x00ff
    cmp .word0 cur_bank
    bne bdc_tbl_copy_other_bank$

    lda .word0 (line_table + 3),x
    dec a
    sta .word0 line_table,x
    sep #0x20
    lda .word0 (line_table + 5),x
    sta .word0 (line_table + 2),x
    rep #0x30
    inc .word0 temp_row
    bra bdc_tbl_shift$

bdc_tbl_copy_other_bank$:
    lda .word0 (line_table + 3),x
    sta .word0 line_table,x
    sep #0x20
    lda .word0 (line_table + 5),x
    sta .word0 (line_table + 2),x
    rep #0x30
    inc .word0 temp_row
    bra bdc_tbl_shift$

bdc_tbl_done$:
    dec .word0 line_count
    lda ##1
    sta .word0 dirty_flag
    rts

bdc_cross_bank_join$:
    ; Case B: Next line is in next bank -> append its chars to current line, then delete next line
    lda .word0 temp_char
    beq bdc_cross_del_next$

    sta .word0 copy_count
    lda .word0 cur_offset
    clc
    adc ##1
    adc .word0 line_len_tmp
    sta .word0 dst_offset
    jsr .kbank shift_bank_right
    bcs bdc_done$

    ; Copy temp_char bytes from (temp_col:src_offset+1) to (cur_bank:dst_offset)
    ldy ##0
bdc_cross_copy$:
    cpy .word0 temp_char
    beq bdc_cross_upd_len$

    ldx .word0 src_offset
    sep #0x20
    phb
    lda .word0 temp_col
    pha
    plb
    lda abs:1,x
    plb

    ldx .word0 dst_offset
    phb
    pha
    lda .word0 cur_bank
    pha
    plb
    pla
    sta abs:0,x
    plb
    rep #0x30

    inc .word0 src_offset
    inc .word0 dst_offset
    iny
    bra bdc_cross_copy$

bdc_cross_upd_len$:
    sep #0x20
    lda .word0 line_len_tmp
    clc
    adc .word0 temp_char
    ldy .word0 cur_offset
    phb
    pha
    lda .word0 cur_bank
    pha
    plb
    pla
    sta abs:0,y
    plb
    rep #0x30

bdc_cross_del_next$:
    ; Remove line_table[cursor_row + 1] slot
    lda .word0 cursor_row
    inc a
    sta .word0 temp_row
bdc_cross_tbl$:
    lda .word0 temp_row
    inc a
    cmp .word0 line_count
    bcs bdc_cross_done$
    lda .word0 temp_row
    jsr .kbank row_to_table_idx     ; X = temp_row * 3
    lda .word0 (line_table + 3),x
    sta .word0 line_table,x
    sep #0x20
    lda .word0 (line_table + 5),x
    sta .word0 (line_table + 2),x
    rep #0x30
    inc .word0 temp_row
    bra bdc_cross_tbl$

bdc_cross_done$:
    dec .word0 line_count
    lda ##1
    sta .word0 dirty_flag

bdc_done$:
    rts


; =============================================================================
; buf_backspace
; =============================================================================

buf_backspace:
    rep #0x30
    lda .word0 cursor_col
    beq bbs_join_prev$
    dec .word0 cursor_col
    jsr .kbank buf_delete_char
    rts

bbs_join_prev$:
    lda .word0 cursor_row
    beq bbs_done$
    dec .word0 cursor_row
    jsr .kbank buf_get_cur_len
    lda .word0 line_len_tmp
    sta .word0 cursor_col
    jsr .kbank buf_delete_char
bbs_done$:
    rts


; =============================================================================
; buf_split_line (Enter / CR)
; =============================================================================

buf_split_line:
    rep #0x30
    lda .word0 line_count
    cmp ##MAX_LINES
    bcc bsl_count_ok$
    brl bsl_done$
bsl_count_ok$:

    jsr .kbank buf_get_cur_len

    ; Insert 1 byte at cur_offset + 1 + cursor_col within cur_bank
    lda .word0 cur_offset
    clc
    adc ##1
    adc .word0 cursor_col
    sta .word0 dst_offset

    lda ##1
    sta .word0 copy_count
    jsr .kbank shift_bank_right
    bcc bsl_has_room$
    brl bsl_done$

bsl_has_room$:
    ; New line length = line_len_tmp - cursor_col
    lda .word0 line_len_tmp
    sec
    sbc .word0 cursor_col
    sta .word0 temp_char

    ; Write new lengths to current line (cursor_col) and new line (temp_char)
    ldx .word0 cur_offset
    ldy .word0 dst_offset
    sep #0x20
    lda .word0 cursor_col
    pha
    lda .word0 temp_char
    pha
    phb
    lda .word0 cur_bank
    pha
    plb
    lda 3,s
    sta abs:0,x
    lda 2,s
    sta abs:0,y
    plb
    pla
    pla
    rep #0x30

    ; Shift line_table[cursor_row + 1 .. line_count - 1] up by 1 3-byte slot
    ; (and add +1 to offsets that belong to cur_bank)
    lda .word0 line_count
    sta .word0 temp_row
bsl_tbl_loop$:
    lda .word0 temp_row
    dec a
    cmp .word0 cursor_row
    beq bsl_tbl_insert$
    jsr .kbank row_to_table_idx     ; X = (temp_row - 1) * 3

    lda .word0 (line_table + 2),x
    and ##0x00ff
    cmp .word0 cur_bank
    bne bsl_tbl_no_inc$

    lda .word0 line_table,x
    inc a
    sta .word0 (line_table + 3),x
    sep #0x20
    lda .word0 (line_table + 2),x
    sta .word0 (line_table + 5),x
    rep #0x30
    dec .word0 temp_row
    bra bsl_tbl_loop$

bsl_tbl_no_inc$:
    lda .word0 line_table,x
    sta .word0 (line_table + 3),x
    sep #0x20
    lda .word0 (line_table + 2),x
    sta .word0 (line_table + 5),x
    rep #0x30
    dec .word0 temp_row
    bra bsl_tbl_loop$

bsl_tbl_insert$:
    ; Insert (dst_offset, cur_bank) at line_table[cursor_row + 1]
    lda .word0 cursor_row
    inc a
    jsr .kbank row_to_table_idx
    lda .word0 dst_offset
    sta .word0 line_table,x
    sep #0x20
    lda .word0 cur_bank
    sta .word0 (line_table + 2),x
    rep #0x30

    inc .word0 line_count
    inc .word0 cursor_row
    stz .word0 cursor_col
    lda ##1
    sta .word0 dirty_flag

bsl_done$:
    rts


; =============================================================================
; buf_copy_line (M-6) / buf_cut_line (Ctrl-K) / buf_uncut_line (Ctrl-U)
; =============================================================================

buf_copy_line:
    rep #0x30
    jsr .kbank buf_get_cur_len
    lda .word0 line_len_tmp
    sta .word0 cut_len
    beq bcl_done$

    ldx .word0 cur_offset
    inx
    stx .word0 src_offset
    ldy ##0
    sep #0x20
bcl_loop$:
    cpy .word0 cut_len
    beq bcl_end$
    ldx .word0 src_offset
    phb
    lda .word0 cur_bank
    pha
    plb
    lda abs:0,x
    plb
    sta .word0 cut_buffer,y
    rep #0x30
    inc .word0 src_offset
    sep #0x20
    iny
    bra bcl_loop$
bcl_end$:
    rep #0x30
bcl_done$:
    lda ##1
    rts

buf_cut_line:
    rep #0x30
    jsr .kbank buf_copy_line

    lda .word0 line_count
    cmp ##1
    bne bcut_remove_row$

    ; Only 1 line in buffer: empty it in place
    lda .word0 line_len_tmp
    beq bcut_ret$
    sta .word0 copy_count
    lda .word0 cur_offset
    inc a
    sta .word0 dst_offset
    jsr .kbank shift_bank_left

    ldx .word0 cur_offset
    sep #0x20
    phb
    lda .word0 cur_bank
    pha
    plb
    lda #0
    sta abs:0,x
    plb
    rep #0x30
    stz .word0 cursor_col
    lda ##1
    sta .word0 dirty_flag
bcut_ret$:
    lda ##3
    rts

bcut_remove_row$:
    ; Remove entire packed record (line_len_tmp + 1 bytes) from cur_bank
    lda .word0 cur_offset
    sta .word0 dst_offset
    lda .word0 line_len_tmp
    inc a
    sta .word0 copy_count
    jsr .kbank shift_bank_left

    ; Shift line_table[cursor_row + 1 ..] down by 1 3-byte slot
    lda .word0 cursor_row
    sta .word0 temp_row
bcut_tbl_loop$:
    lda .word0 temp_row
    inc a
    cmp .word0 line_count
    bcs bcut_tbl_done$
    lda .word0 temp_row
    jsr .kbank row_to_table_idx     ; X = temp_row * 3

    lda .word0 (line_table + 5),x
    and ##0x00ff
    cmp .word0 cur_bank
    bne bcut_tbl_other_bank$

    lda .word0 (line_table + 3),x
    sec
    sbc .word0 copy_count
    sta .word0 line_table,x
    sep #0x20
    lda .word0 (line_table + 5),x
    sta .word0 (line_table + 2),x
    rep #0x30
    inc .word0 temp_row
    bra bcut_tbl_loop$

bcut_tbl_other_bank$:
    lda .word0 (line_table + 3),x
    sta .word0 line_table,x
    sep #0x20
    lda .word0 (line_table + 5),x
    sta .word0 (line_table + 2),x
    rep #0x30
    inc .word0 temp_row
    bra bcut_tbl_loop$

bcut_tbl_done$:
    dec .word0 line_count
    lda .word0 cursor_row
    cmp .word0 line_count
    bcc bcut_clamp$
    dec .word0 cursor_row
bcut_clamp$:
    stz .word0 cursor_col
    lda ##1
    sta .word0 dirty_flag
    lda ##3
    rts

buf_uncut_line:
    rep #0x30
    lda .word0 line_count
    cmp ##MAX_LINES
    bcc bun_count_ok$
    brl bun_done$
bun_count_ok$:

    jsr .kbank buf_get_cur_len
    lda .word0 cur_offset
    sta .word0 dst_offset

    ; Reserve cut_len + 1 bytes at cur_offset in cur_bank
    lda .word0 cut_len
    inc a
    sta .word0 copy_count
    jsr .kbank shift_bank_right
    bcc bun_has_room$
    brl bun_done$
bun_has_room$:

    ; Write cut_len and cut_buffer bytes into cur_bank at dst_offset
    ldx .word0 dst_offset
    sep #0x20
    lda .word0 cut_len
    phb
    pha
    lda .word0 cur_bank
    pha
    plb
    pla
    sta abs:0,x
    plb

    ldy ##0
bun_copy$:
    cpy .word0 cut_len
    beq bun_tbl$
    lda .word0 cut_buffer,y
    phb
    pha
    lda .word0 cur_bank
    pha
    plb
    pla
    sta abs:1,x
    plb
    inx
    iny
    bra bun_copy$

bun_tbl$:
    rep #0x30
    ; Shift line_table[cursor_row .. line_count - 1] up by 1 3-byte slot
    lda .word0 line_count
    sta .word0 temp_row
bun_tbl_loop$:
    lda .word0 temp_row
    cmp .word0 cursor_row
    beq bun_tbl_ins$
    dec a
    jsr .kbank row_to_table_idx     ; X = (temp_row - 1) * 3

    lda .word0 (line_table + 2),x
    and ##0x00ff
    cmp .word0 cur_bank
    bne bun_tbl_other_bank$

    lda .word0 line_table,x
    clc
    adc .word0 copy_count
    sta .word0 (line_table + 3),x
    sep #0x20
    lda .word0 (line_table + 2),x
    sta .word0 (line_table + 5),x
    rep #0x30
    dec .word0 temp_row
    bra bun_tbl_loop$

bun_tbl_other_bank$:
    lda .word0 line_table,x
    sta .word0 (line_table + 3),x
    sep #0x20
    lda .word0 (line_table + 2),x
    sta .word0 (line_table + 5),x
    rep #0x30
    dec .word0 temp_row
    bra bun_tbl_loop$

bun_tbl_ins$:
    lda .word0 cursor_row
    jsr .kbank row_to_table_idx
    lda .word0 dst_offset
    sta .word0 line_table,x
    sep #0x20
    lda .word0 cur_bank
    sta .word0 (line_table + 2),x
    rep #0x30

    inc .word0 line_count
    inc .word0 cursor_row
    stz .word0 cursor_col
    lda ##1
    sta .word0 dirty_flag

bun_done$:
    lda ##3
    rts


; =============================================================================
; buf_search_forward / buf_replace_at_cursor (Multi-bank 3-byte line_table)
; =============================================================================

buf_search_forward:
    rep #0x30
    lda .word0 search_len
    beq bsf_not_found$

    lda .word0 cursor_row
    sta .word0 temp_row
    lda .word0 cursor_col
    inc a
    sta .word0 temp_col

bsf_row_loop$:
    lda .word0 temp_row
    cmp .word0 line_count
    bcs bsf_not_found$

    jsr .kbank resolve_row_ptr

bsf_col_loop$:
    lda .word0 temp_col
    clc
    adc .word0 search_len
    cmp .word0 line_len_tmp
    beq bsf_try_match$
    bcs bsf_next_row$

bsf_try_match$:
    lda .word0 cur_offset
    clc
    adc ##1
    adc .word0 temp_col
    sta .word0 src_offset

    ldy ##0
    sep #0x20
bsf_cmp$:
    cpy .word0 search_len
    beq bsf_matched$
    ldx .word0 src_offset
    phb
    lda .word0 cur_bank
    pha
    plb
    lda abs:0,x
    plb
    cmp .word0 search_buf,y
    bne bsf_mismatch$
    rep #0x30
    inc .word0 src_offset
    sep #0x20
    iny
    bra bsf_cmp$

bsf_mismatch$:
    rep #0x30
    inc .word0 temp_col
    bra bsf_col_loop$

bsf_matched$:
    rep #0x30
    lda .word0 temp_row
    sta .word0 cursor_row
    lda .word0 temp_col
    sta .word0 cursor_col
    clc
    rts

bsf_next_row$:
    inc .word0 temp_row
    stz .word0 temp_col
    bra bsf_row_loop$

bsf_not_found$:
    sec
    rts

buf_replace_at_cursor:
    rep #0x30
    lda .word0 search_len
brac_del$:
    beq brac_ins$
    pha
    jsr .kbank buf_delete_char
    pla
    dec a
    bra brac_del$

brac_ins$:
    lda ##0
brac_ins_loop$:
    cmp .word0 replace_len
    bcs brac_done$
    pha
    tax
    sep #0x20
    lda .word0 replace_buf,x
    rep #0x30
    and ##0x00ff
    jsr .kbank buf_insert_char
    pla
    inc a
    bra brac_ins_loop$

brac_done$:
    rts


; =============================================================================
; Sample Lines
; =============================================================================

sample_0:
    .asciz "AIM-65 65C816 Editor - Multi-Bank Buffer"
sample_1:
    .asciz "Spans Banks $07-$1F (1.5+ MB) with fast MVN/MVP."
sample_2:
    .asciz "Ready."
