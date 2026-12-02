; =============================================================================
; vars.s
;
; Editor variables in Bank $06 BSS (accessed via abs: addressing).
; =============================================================================

    #include "editor_defs.h"

    .section editor_bss, bss

    .public temp_char
    .public temp_row
    .public temp_col
    .public dec_value
    .public dec_digit
    .public char_count
    .public cur_entry
    .public cur_bank
    .public cur_offset
    .public line_count
    .public line_table
    .public cursor_row
    .public cursor_col
    .public dirty_flag
    .public redraw_mode
    .public line_len_tmp

    .public src_offset
    .public dst_offset
    .public copy_count

    .public top_line
    .public cut_len
    .public cut_buffer
    .public search_len
    .public search_buf
    .public search_row
    .public search_col
    .public search_lines_left
    .public search_max_col
    .public replace_len
    .public replace_buf
    .public repl_delta
    .public goto_buf
    .public current_filename
    .public mread_row

    .public buf_end_bank
    .public buf_end_offset
    .public mvn_stub
    .public mvp_stub

; 3 bytes per line entry: [offset_lo, offset_hi, bank]
line_table:         .space (MAX_LINES * 3)
buf_end_bank:       .space 2
buf_end_offset:     .space 2

; 6-byte RAM trampolines for dynamic-bank MVN / MVP (phb / mvn dst,src / plb / rts)
mvn_stub:           .space 6
mvp_stub:           .space 6

temp_char:          .space 2
temp_row:           .space 2
temp_col:           .space 2
dec_value:          .space 2
dec_digit:          .space 2
char_count:         .space 2

cur_entry:          .space 2
cur_bank:           .space 2
cur_offset:         .space 2

cursor_row:         .space 2
cursor_col:         .space 2
dirty_flag:         .space 2
redraw_mode:        .space 2
line_len_tmp:       .space 2

src_offset:         .space 2
dst_offset:         .space 2
copy_count:         .space 2

line_count:         .space 2

top_line:           .space 2

cut_len:            .space 2
cut_buffer:         .space MAX_LINE_LEN

search_len:         .space 2
search_buf:         .space MAX_LINE_LEN
search_row:         .space 2
search_col:         .space 2
search_lines_left:  .space 2
search_max_col:     .space 2

replace_len:        .space 2
replace_buf:        .space MAX_LINE_LEN
repl_delta:         .space 2

goto_buf:           .space 4

current_filename:   .space 16       ; NUL-terminated active filename (empty = "[New Buffer]")

mread_row:          .space 2
