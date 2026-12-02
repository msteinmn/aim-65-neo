; =============================================================================
; file_io.s
;
; File WriteOut (Ctrl-O via WHEREO / OUTALL) and fast O(N) streaming ReadFile
; (Ctrl-R via WHEREI / INALL) across Banks $07..$1E.
; =============================================================================

    #include "editor_defs.h"

    .section editor_code, text

    .public file_write_out
    .public file_read_in
    .public editor_mread_rewind
    .public editor_mread_getc

    ; Bank 0 Monitor entry points
    .extern WHEREO_ENTRY
    .extern WHEREI_ENTRY
    .extern OUTALL_ENTRY
    .extern INALL_ENTRY
    .extern IO_RESET_ENTRY

    ; Bank $20 SD-DOS entry points
    .extern SD_CLOSE_OUT_ENTRY
    .extern SD_CLOSE_IN_ENTRY

    ; Editor terminal, buffer & state symbols
    .extern term_move
    .extern term_putc
    .extern term_clear_eol
    .extern buffer_clear
    .extern resolve_row_ptr
    .extern get_bank_limit
    .extern clear_help_bars
    .extern SD_OUT_NAME
    .extern SD_IN_NAME

    .extern line_count
    .extern line_table
    .extern buf_end_bank
    .extern buf_end_offset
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
    .extern temp_row
    .extern temp_col
    .extern temp_char
    .extern current_filename
    .extern mread_row
    .extern MON_PTR, MREAD_REM, NOWLN


; =============================================================================
; file_write_out (Ctrl-O)
; =============================================================================

file_write_out:
    rep #0x30
    jsr .kbank prep_status_prompt

    sep #0x30
    phb
    lda #0x00
    pha
    plb                     ; DBR = $00 for Monitor
    jsl WHEREO_ENTRY
    plb                     ; restore DBR = $1F
    sta .word0 temp_char
    rep #0x30

    lda .word0 temp_char
    and ##0x00ff
    cmp ##'T'
    beq fwo_start_stream$
    cmp ##'U'
    beq fwo_start_stream$
    brl fwo_cleanup$

fwo_start_stream$:
    stz .word0 temp_row

fwo_line_loop$:
    lda .word0 temp_row
    cmp .word0 line_count
    bcs fwo_stream_done$

    ; Resolve 3-byte line_table[temp_row] -> cur_offset, cur_bank, line_len_tmp
    jsr .kbank resolve_row_ptr

    stz .word0 temp_col
fwo_char_loop$:
    lda .word0 temp_col
    cmp .word0 line_len_tmp
    bcs fwo_eol$

    clc
    adc .word0 cur_offset
    tay

    sep #0x20
    phb
    lda .word0 cur_bank
    pha
    plb
    lda abs:1,y
    pha                     ; save char to output
    lda #0x00
    pha
    plb                     ; DBR = $00 for Monitor OUTALL_ENTRY
    pla                     ; restore char in A

    sep #0x10
    jsl OUTALL_ENTRY
    plb                     ; restore DBR = $1F
    rep #0x30

    inc .word0 temp_col
    bra fwo_char_loop$

fwo_eol$:
    sep #0x30
    phb
    lda #0x00
    pha
    plb                     ; DBR = $00 for Monitor OUTALL_ENTRY
    lda #ASCII_CR
    jsl OUTALL_ENTRY
    lda #ASCII_LF
    jsl OUTALL_ENTRY
    plb                     ; restore DBR = $1F
    rep #0x30

    inc .word0 temp_row
    brl fwo_line_loop$

fwo_stream_done$:
    lda .word0 temp_char
    and ##0x00ff
    cmp ##'T'
    bne fwo_mark_clean$

    jsr .kbank capture_out_filename
    jsr .kbank sd_close_out_bank_call

fwo_mark_clean$:
    stz .word0 dirty_flag

fwo_cleanup$:
    sep #0x30
    phb
    lda #0x00
    pha
    plb                     ; DBR = $00 for Monitor IO_RESET_ENTRY
    jsl IO_RESET_ENTRY
    plb                     ; restore DBR = $1F
    rep #0x30
    rts


; =============================================================================
; file_read_in (Ctrl-R) — O(N) Direct Streaming into Banks $07..$1E
; =============================================================================

file_read_in:
    rep #0x30
    jsr .kbank prep_status_prompt

    sep #0x30
    phb
    lda #0x00
    pha
    plb                     ; DBR = $00 for Monitor WHEREI_ENTRY
    jsl WHEREI_ENTRY
    plb                     ; restore DBR = $1F
    sta .word0 temp_char
    rep #0x30

    lda .word0 temp_char
    and ##0x00ff
    cmp ##'T'
    beq fri_clear_buf$
    cmp ##'U'
    beq fri_clear_buf$
    brl fri_cleanup$

fri_clear_buf$:
    jsr .kbank buffer_clear

    lda .word0 temp_char
    and ##0x00ff
    cmp ##'T'
    bne fri_init_stream$
    jsr .kbank capture_in_filename

fri_init_stream$:
    lda ##FIRST_TEXT_BANK
    sta .word0 cur_bank
    lda ##TEXT_BASE_OFFSET
    sta .word0 cur_offset
    inc a
    sta .word0 dst_offset
    stz .word0 line_len_tmp
    stz .word0 temp_col             ; last_was_cr = 0
    lda ##1
    sta .word0 line_count

fri_read_loop$:
    sep #0x30
    phb
    lda #0x00
    pha
    plb                     ; DBR = $00 for Monitor INALL_ENTRY
    jsl INALL_ENTRY                 ; Returns next byte in 8-bit A ($1A = EOF)
    plb                     ; restore DBR = $1F
    rep #0x30
    and ##0x00ff

    ; Check EOF ($1A SUB or $00 NUL)
    cmp ##ASCII_SUB
    bne fri_not_sub$
    brl fri_eof$
fri_not_sub$:
    cmp ##0
    bne fri_not_nul$
    brl fri_eof$
fri_not_nul$:

    ; LF ($0A): skip if immediately preceded by CR (CRLF), else commit line (Unix LF)
    cmp ##ASCII_LF
    bne fri_check_cr$
    lda .word0 temp_col
    beq fri_lf_commit$
    stz .word0 temp_col
    bra fri_read_loop$
fri_lf_commit$:
    jsr .kbank fri_commit_and_next_line
    bcc fri_read_loop$
    brl fri_drain_eof$

fri_check_cr$:
    ; CR ($0D) -> finalize current line and remember CR for CRLF folding
    cmp ##ASCII_CR
    bne fri_not_eol$
    lda ##1
    sta .word0 temp_col
    jsr .kbank fri_commit_and_next_line
    bcc fri_read_loop$
    brl fri_drain_eof$              ; Buffer / line limit reached -> drain until EOF

fri_not_eol$:
    stz .word0 temp_col

fri_check_tab$:
    ; Expand TAB ($09) to spaces up to TAB_WIDTH boundary
    cmp ##ASCII_TAB
    bne fri_check_print$
fri_tab_loop$:
    lda ##ASCII_SPACE
    jsr .kbank fri_append_char
    lda .word0 line_len_tmp
    and ##(TAB_WIDTH - 1)
    bne fri_tab_loop$
    bra fri_read_loop$

fri_check_print$:
    cmp ##ASCII_PRINT_MIN
    bcc fri_read_loop$
    cmp ##(ASCII_PRINT_MAX + 1)
    bcs fri_read_loop$

    jsr .kbank fri_append_char
    bra fri_read_loop$

fri_drain_eof$:
    ; Drain remaining bytes from INALL until EOF so SD-DOS stream closes cleanly
    sep #0x30
    phb
    lda #0x00
    pha
    plb                     ; DBR = $00 for Monitor INALL_ENTRY
    jsl INALL_ENTRY
    plb                     ; restore DBR = $1F
    rep #0x30
    and ##0x00ff
    cmp ##ASCII_SUB
    beq fri_eof$
    cmp ##0
    beq fri_eof$
    bra fri_drain_eof$

fri_eof$:
    ; Finalize the last line's length header and update buf_end_bank / buf_end_offset
    ldx .word0 cur_offset
    sep #0x20
    lda .word0 line_len_tmp
    phb
    pha
    lda .word0 cur_bank
    pha
    plb
    pla
    sta abs:0,x
    plb
    rep #0x30

    lda .word0 cur_bank
    sta .word0 buf_end_bank
    lda .word0 dst_offset
    sta .word0 buf_end_offset

    ; If INFLG == 'T', close SD input stream
    lda .word0 temp_char
    and ##0x00ff
    cmp ##'T'
    bne fri_finish_state$

    jsr .kbank sd_close_in_bank_call

fri_finish_state$:
    stz .word0 cursor_row
    stz .word0 cursor_col
    stz .word0 top_line
    stz .word0 dirty_flag

fri_cleanup$:
    sep #0x30
    phb
    lda #0x00
    pha
    plb                     ; DBR = $00 for Monitor IO_RESET_ENTRY
    jsl IO_RESET_ENTRY
    plb                     ; restore DBR = $1F
    rep #0x30
    rts


; =============================================================================
; fri_append_char (In: A = ASCII char)
; =============================================================================

fri_append_char:
    ldx .word0 line_len_tmp
    cpx ##MAX_LINE_LEN
    bcs fac_done$

    ldx .word0 dst_offset
    sep #0x20
    phb
    pha
    lda .word0 cur_bank
    pha
    plb
    pla
    sta abs:0,x
    plb
    rep #0x30

    inc .word0 dst_offset
    inc .word0 line_len_tmp
fac_done$:
    rts


; =============================================================================
; fri_commit_and_next_line
; =============================================================================

fri_commit_and_next_line:
    ; Write length header of finished line
    ldx .word0 cur_offset
    sep #0x20
    lda .word0 line_len_tmp
    phb
    pha
    lda .word0 cur_bank
    pha
    plb
    pla
    sta abs:0,x
    plb
    rep #0x30

    ; Check if line_count < MAX_LINES
    lda .word0 line_count
    cmp ##MAX_LINES
    bcc fcn_check_bank$
    sec
    rts

fcn_check_bank$:
    ; Ensure current bank still has room for a full 252-byte line record
    lda .word0 cur_bank
    jsr .kbank get_bank_limit       ; A = BANK7_LIMIT ($A000) or EXT_BANK_LIMIT ($FF00)
    sec
    sbc ##(MAX_LINE_LEN + 2)
    cmp .word0 dst_offset
    bcs fcn_same_bank$

    ; Advance to next bank
    lda .word0 cur_bank
    inc a
    cmp ##(LAST_TEXT_BANK + 1)
    bcc fcn_next_bank_ok$
    sec
    rts

fcn_next_bank_ok$:
    sta .word0 cur_bank
    lda ##TEXT_BASE_OFFSET
    sta .word0 dst_offset

fcn_same_bank$:
    ; Record (dst_offset, cur_bank) into line_table[line_count] (3-byte entry)
    lda .word0 line_count
    sta .word0 cur_entry
    asl a
    clc
    adc .word0 cur_entry
    tax

    lda .word0 dst_offset
    sta .word0 cur_offset
    sta .word0 line_table,x
    inc a
    sta .word0 dst_offset

    sep #0x20
    lda .word0 cur_bank
    sta .word0 (line_table+2),x
    rep #0x30

    stz .word0 line_len_tmp
    inc .word0 line_count
    clc
    rts


; =============================================================================
; Local Helpers & Cross-Bank SD-DOS Wrappers
; =============================================================================

prep_status_prompt:
    rep #0x30
    jsr .kbank clear_help_bars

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

sd_close_out_bank_call:
    sep #0x30
    jsl long:SD_CLOSE_OUT_ENTRY
    rep #0x30
    rts

sd_close_in_bank_call:
    sep #0x30
    jsl long:SD_CLOSE_IN_ENTRY
    rep #0x30
    rts

capture_out_filename:
    sep #0x30
    ldx #0
    ldy #0
cof_loop$:
    lda long:SD_OUT_NAME,x
    cmp #' '
    beq cof_next$
    sta .word0 current_filename,y
    iny
cof_next$:
    inx
    cpx #8
    bne cof_chk_ext$
    lda long:SD_OUT_NAME,x
    cmp #' '
    beq cof_loop$
    lda #'.'
    sta .word0 current_filename,y
    iny
    bra cof_loop$
cof_chk_ext$:
    cpx #11
    bne cof_loop$
    lda #0
    sta .word0 current_filename,y
    rep #0x30
    rts

capture_in_filename:
    sep #0x30
    ldx #0
    ldy #0
cif_loop$:
    lda long:SD_IN_NAME,x
    cmp #' '
    beq cif_next$
    sta .word0 current_filename,y
    iny
cif_next$:
    inx
    cpx #8
    bne cif_chk_ext$
    lda long:SD_IN_NAME,x
    cmp #' '
    beq cif_loop$
    lda #'.'
    sta .word0 current_filename,y
    iny
    bra cif_loop$
cif_chk_ext$:
    cpx #11
    bne cif_loop$
    lda #0
    sta .word0 current_filename,y
    rep #0x30
    rts


; =============================================================================
; Fast MREAD Support for 6502 Emulation-Mode Assembler (IN=M)
; =============================================================================
; MREAD_REM ($00FE):
;   $FF     = inactive (fall back to classic Bank 0 line editor)
;   $01..FA = remaining chars on current line (hot path in E=1, no XCE)
;   $00     = end of current line -> emit CR and advance mread_row
; =============================================================================

editor_mread_rewind:
    clc
    xce                             ; Native mode; old E -> Carry
    php                             ; Save old E (in Carry)
    rep #0x30
    pha
    phx
    phy
    phb

    sep #0x20
    lda #.byte2 line_table
    pha
    plb                             ; DBR = $1F (editor_bss)
    rep #0x30

    lda .word0 line_count
    beq emr_inactive$

    stz .word0 mread_row
    jsr .kbank emr_prime_row
    bra emr_done$

emr_inactive$:
    sep #0x20
    lda #0xFF
    sta long:MREAD_REM

emr_done$:
    rep #0x30
    plb
    ply
    plx
    pla
    plp                             ; Restore old E into Carry
    xce                             ; Restore caller E mode
    rtl


; =============================================================================
; editor_mread_getc:
;   Called from Bank 0 MREAD in Emulation Mode (E=1, 8-bit A/X/Y).
;   Returns: Carry Clear + A = next char ($0D EOL, $00 EOF), X/Y preserved.
;            Carry Set if inactive (caller falls back to classic line editor).
; =============================================================================

editor_mread_getc:
    sep #0x30
    lda dp:MREAD_REM
    cmp #0xFF
    beq emg_classic$
    cmp #0x00
    beq emg_eol$
    dec dp:MREAD_REM
    lda [dp:MON_PTR]
    inc dp:MON_PTR
    bne emg_ok$
    inc dp:MON_PTR+1
emg_ok$:
    clc
    ora #0
    rtl

emg_classic$:
    phy
    ldy #0
    lda (dp:NOWLN),y
    inc dp:NOWLN
    bne emg_c_done$
    inc dp:NOWLN+1
emg_c_done$:
    ply
    ora #0
    rtl

emg_eol$:
    clc
    xce                             ; Native mode; old E -> Carry
    php                             ; Save old E (in Carry)
    rep #0x30
    phx
    phy
    phb

    sep #0x20
    lda #.byte2 line_table
    pha
    plb                             ; DBR = $1F (editor_bss)
    rep #0x30

    lda .word0 mread_row
    cmp .word0 line_count
    bcs emnl_eof$

    inc a
    sta .word0 mread_row
    cmp .word0 line_count
    bcs emnl_last_cr$

    jsr .kbank emr_prime_row
    bra emnl_ret_cr$

emnl_last_cr$:
    sep #0x20
    lda #0
    sta long:MREAD_REM

emnl_ret_cr$:
    lda ##ASCII_CR
    bra emnl_done$

emnl_eof$:
    lda ##0

emnl_done$:
    rep #0x30
    plb
    ply
    plx
    plp                             ; Restore old E into Carry
    xce                             ; Restore caller E mode
    clc
    ora #0
    rtl


; Internal helper (Native 16-bit, DBR=$1F):
; Loads line_table[mread_row] into MON_PTR ($00FB-$00FD) and MREAD_REM ($00FE).
emr_prime_row:
    lda .word0 mread_row
    sta .word0 cur_entry
    asl a
    clc
    adc .word0 cur_entry
    tax

    lda .word0 line_table,x         ; 16-bit offset of [len][chars...]
    tay                             ; Y = record offset
    inc a                           ; A = offset of first char (offset + 1)
    sta long:MON_PTR

    sep #0x20
    lda .word0 (line_table+2),x     ; bank byte
    sta long:(MON_PTR+2)

    phb
    pha
    plb                             ; DBR = text bank ($07..$1E)
    lda abs:0,y                     ; 1-byte line length
    plb                             ; DBR = $1F
    sta long:MREAD_REM
    rep #0x30
    rts
