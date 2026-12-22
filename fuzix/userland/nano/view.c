/*
 * view.c — Dynamic viewport renderer, 5-level incremental redraw engine,
 * horizontal scrolling with overflow markers, and adaptive status/help bars.
 */
#include "nano.h"
#include <string.h>

typedef struct {
    const char *key;
    const char *label;
} HelpItem;

static const HelpItem HELP_ROW1_ITEMS[] = {
    {"^O",  "Write"},
    {"^R",  "Read"},
    {"^W",  "Where"},
    {"^\\", "Repl"},
    {"^K",  "Cut"},
    {"M-6", "Copy"},
    {"^U",  "Paste"},
    {"^X",  "Exit"}
};

static const HelpItem HELP_ROW2_ITEMS[] = {
    {"^_",  "GoTo"},
    {"^D",  "Del"},
    {"^L",  "Draw"},
    {"^A",  "Home"},
    {"^E",  "End"},
    {"^Y",  "PrevPg"},
    {"^V",  "NextPg"}
};

/* -------------------------------------------------------------------------
 * Small string-builder helpers (avoids pulling snprintf into 65C816 binary)
 * ------------------------------------------------------------------------- */

static uint16_t sb_append_str(char *dst, uint16_t pos, uint16_t cap,
                              const char *s)
{
    while (*s != '\0' && pos < cap) {
        dst[pos++] = *s++;
    }
    return pos;
}

static uint16_t sb_append_u16_pad(char *dst, uint16_t pos, uint16_t cap,
                                  uint16_t val, uint8_t width)
{
    char tmp[6];
    uint8_t n = 0U;

    if (val == 0U) {
        tmp[n++] = '0';
    } else {
        while (val > 0U && n < (uint8_t)sizeof(tmp)) {
            tmp[n++] = (char)('0' + (val % 10U));
            val = (uint16_t)(val / 10U);
        }
    }
    while (n < width && pos < cap) {
        dst[pos++] = '0';
        width--;
    }
    while (n > 0U && pos < cap) {
        dst[pos++] = tmp[--n];
    }
    return pos;
}

/* -------------------------------------------------------------------------
 * Single text row rendering (with tab expansion & horizontal panning)
 * ------------------------------------------------------------------------- */

static void view_draw_row(EditorState *ed, uint16_t screen_row,
                          uint32_t line_off, uint8_t has_line)
{
    TermState *ts = &ed->term;
    const GapBuf *gb = &ed->gb;
    char cells[NANO_MAX_COLS];
    uint16_t cols = ts->cols;
    uint16_t col_off = gb->col_offset;
    uint16_t rendered = 0U;
    uint8_t has_right = 0U;
    uint8_t has_left = 0U;

    term_move(ts, screen_row, 0U);
    if (!has_line) {
        term_clear_eol(ts);
        return;
    }

    {
        uint32_t total = gb_len(gb);
        uint32_t p = line_off;
        uint16_t vcol = 0U;
        uint16_t tw = gb->tab_width ? (uint16_t)gb->tab_width : (uint16_t)NANO_TAB_WIDTH;

        while (p < total) {
            char c = gb_char_at(gb, p);
            char glyph[8];
            uint8_t glen = 0U;
            uint8_t g;

            if (c == '\n') {
                break;
            }
            p++;

            if (c == '\t') {
                uint16_t sp = (uint16_t)(tw - (vcol % tw));
                if (sp > (uint16_t)sizeof(glyph)) {
                    sp = (uint16_t)sizeof(glyph);
                }
                for (g = 0U; g < (uint8_t)sp; g++) {
                    glyph[glen++] = ' ';
                }
            } else if ((unsigned char)c < 0x20U || (unsigned char)c == 0x7FU) {
                glyph[glen++] = '^';
                glyph[glen++] = (char)((c == 0x7F) ? '?' : (c + '@'));
            } else {
                glyph[glen++] = c;
            }

            for (g = 0U; g < glen; g++) {
                if (vcol < col_off) {
                    has_left = 1U;
                } else if (vcol < (uint16_t)(col_off + cols)) {
                    cells[vcol - col_off] = glyph[g];
                    rendered = (uint16_t)(vcol - col_off + 1U);
                } else {
                    has_right = 1U;
                    break;
                }
                vcol++;
            }
            if (has_right) {
                break;
            }
        }
    }

    if (rendered > 0U) {
        uint16_t start = 0U;
        uint16_t end = rendered;

        if (col_off > 0U && has_left) {
            term_reverse_on(ts);
            term_putc(ts, '<');
            term_reverse_off(ts);
            start = 1U;
        }
        if (has_right && cols >= 2U && end >= cols) {
            end = (uint16_t)(cols - 1U);
        }
        if (end > start) {
            term_putn(ts, cells + start, (uint16_t)(end - start));
        }
        if (has_right && cols >= 2U) {
            term_reverse_on(ts);
            term_putc(ts, '$');
            term_reverse_off(ts);
            rendered = cols;
        }
    }

    if (rendered < cols) {
        term_clear_eol(ts);
    }
}

/* -------------------------------------------------------------------------
 * Adaptive Status Bar (row = rows - 3)
 * ------------------------------------------------------------------------- */

void view_draw_status(EditorState *ed)
{
    TermState *ts = &ed->term;
    const GapBuf *gb = &ed->gb;
    char bar[NANO_MAX_COLS];
    uint16_t cols = ts->cols;
    uint16_t status_row = (uint16_t)(ts->rows - 3U);
    uint16_t pos = 0U;

    term_move(ts, status_row, 0U);
    term_reverse_on(ts);

    if (ed->status_msg[0] != '\0') {
        pos = sb_append_str(bar, pos, cols, " ");
        pos = sb_append_str(bar, pos, cols, ed->status_msg);
    } else if (cols < 34U) {
        /* Ultra-compact status for very narrow panes */
        pos = sb_append_str(bar, pos, cols, " L");
        pos = sb_append_u16_pad(bar, pos, cols, (uint16_t)(gb->cur_row + 1U), 1U);
        pos = sb_append_str(bar, pos, cols, "/");
        pos = sb_append_u16_pad(bar, pos, cols, gb->line_count, 1U);
        pos = sb_append_str(bar, pos, cols, " C");
        pos = sb_append_u16_pad(bar, pos, cols, (uint16_t)(gb_cur_visual_col(gb) + 1U), 1U);
        if (gb->dirty) {
            pos = sb_append_str(bar, pos, cols, " *");
        }
    } else {
        const char *fname = (ed->filename[0] != '\0') ? ed->filename : "[New Buffer]";
        uint16_t fn_len = (uint16_t)strlen(fname);
        uint16_t mem_kb = (uint16_t)((gb_len(gb) + 1023UL) / 1024UL);
        uint16_t cap_kb = (uint16_t)(gb->cap / 1024UL);
        uint16_t reserve_mem = (cols >= 76U) ? 17U : ((cols >= 72U) ? 13U : 0U);

        pos = sb_append_str(bar, pos, cols, " Ln ");
        pos = sb_append_u16_pad(bar, pos, cols, (uint16_t)(gb->cur_row + 1U), 4U);
        pos = sb_append_str(bar, pos, cols, "/");
        pos = sb_append_u16_pad(bar, pos, cols, gb->line_count, 4U);
        pos = sb_append_str(bar, pos, cols, "  Col ");
        pos = sb_append_u16_pad(bar, pos, cols, (uint16_t)(gb_cur_visual_col(gb) + 1U), 3U);

        if (cols >= 72U) {
            if (ed->save_crlf) {
                pos = sb_append_str(bar, pos, cols, gb->dirty ? " [Mod][DOS]" : "      [DOS]");
            } else {
                pos = sb_append_str(bar, pos, cols, gb->dirty ? "  [Modified]" : "            ");
            }
        } else {
            pos = sb_append_str(bar, pos, cols, gb->dirty ? " [Mod]" : "      ");
        }

        if (cols >= 50U && (uint16_t)(pos + 10U + reserve_mem) <= cols) {
            uint16_t avail;
            pos = sb_append_str(bar, pos, cols, "  File: ");
            avail = (uint16_t)(cols - pos - reserve_mem);
            if (fn_len <= avail) {
                pos = sb_append_str(bar, pos, (uint16_t)(cols - reserve_mem), fname);
            } else if (avail > 3U) {
                pos = sb_append_str(bar, pos, (uint16_t)(cols - reserve_mem), "...");
                pos = sb_append_str(bar, pos, (uint16_t)(cols - reserve_mem),
                                    fname + (fn_len - (avail - 3U)));
            }
        }

        if (reserve_mem >= 17U && (uint16_t)(pos + reserve_mem) <= cols) {
            pos = sb_append_str(bar, pos, cols, "  Mem: ");
            pos = sb_append_u16_pad(bar, pos, cols, mem_kb, 3U);
            pos = sb_append_str(bar, pos, cols, "/");
            pos = sb_append_u16_pad(bar, pos, cols, cap_kb, 3U);
            pos = sb_append_str(bar, pos, cols, "kB");
        } else if (reserve_mem > 0U && (uint16_t)(pos + reserve_mem) <= cols) {
            pos = sb_append_str(bar, pos, cols, "  Mem: ");
            pos = sb_append_u16_pad(bar, pos, cols, mem_kb, 3U);
            pos = sb_append_str(bar, pos, cols, "kB");
        }
    }

    if (pos > 0U) {
        term_putn(ts, bar, pos);
    }
    if (pos < cols) {
        term_clear_eol(ts);
    }
    term_reverse_off(ts);
}

/* -------------------------------------------------------------------------
 * Adaptive 2-Line Shortcut Help Bar (rows = rows - 2, rows - 1)
 * ------------------------------------------------------------------------- */

static void view_draw_help_line(TermState *ts, uint16_t row,
                                const HelpItem *items, uint8_t count,
                                uint16_t max_cols)
{
    uint16_t col = 0U;
    uint16_t slot;
    uint8_t i;

    term_move(ts, row, 0U);

    slot = (count > 0U) ? (uint16_t)(max_cols / (uint16_t)count) : max_cols;
    if (slot < 9U) {
        slot = 9U;
    }

    for (i = 0U; i < count; i++) {
        uint16_t klen = (uint16_t)strlen(items[i].key);
        uint16_t llen = (uint16_t)strlen(items[i].label);
        uint16_t need = (uint16_t)(klen + 1U + llen);
        uint16_t target;

        if ((uint16_t)(col + klen) > max_cols) {
            break;
        }
        term_reverse_on(ts);
        term_putn(ts, items[i].key, klen);
        term_reverse_off(ts);
        col = (uint16_t)(col + klen);

        if (col < max_cols) {
            term_putc(ts, ' ');
            col++;
        }
        if (col < max_cols) {
            uint16_t take = ((uint16_t)(max_cols - col) < llen)
                            ? (uint16_t)(max_cols - col) : llen;
            term_putn(ts, items[i].label, take);
            col = (uint16_t)(col + take);
        }

        target = (uint16_t)((uint16_t)(i + 1U) * slot);
        if (target > max_cols) {
            target = max_cols;
        }
        if (need + 1U > slot && col < max_cols) {
            term_putc(ts, ' ');
            col++;
        } else {
            while (col < target) {
                term_putc(ts, ' ');
                col++;
            }
        }
    }

    if (col < max_cols) {
        term_clear_eol(ts);
    }
}

void view_draw_help(EditorState *ed)
{
    TermState *ts = &ed->term;
    uint16_t cols = ts->cols;
    /* Keep bottom-right cell untouched on final row to avoid VT100 auto-wrap */
    uint16_t safe_last = (cols > 1U) ? (uint16_t)(cols - 1U) : cols;

    view_draw_help_line(ts, (uint16_t)(ts->rows - 2U),
                        HELP_ROW1_ITEMS,
                        (uint8_t)(sizeof(HELP_ROW1_ITEMS) / sizeof(HELP_ROW1_ITEMS[0])),
                        cols);
    view_draw_help_line(ts, (uint16_t)(ts->rows - 1U),
                        HELP_ROW2_ITEMS,
                        (uint8_t)(sizeof(HELP_ROW2_ITEMS) / sizeof(HELP_ROW2_ITEMS[0])),
                        safe_last);
}

/* -------------------------------------------------------------------------
 * Public View Lifecycle & 5-Level Incremental Refresh
 * ------------------------------------------------------------------------- */

void view_init(EditorState *ed)
{
    ed->gb.top_row = 0U;
    ed->gb.top_off = 0UL;
    ed->gb.col_offset = 0U;
    ed->redraw_mode = REDRAW_FULL;
}

void view_set_message(EditorState *ed, const char *msg)
{
    uint16_t n = 0U;
    while (msg != NULL && msg[n] != '\0' && n < (uint16_t)NANO_MSG_MAX) {
        ed->status_msg[n] = msg[n];
        n++;
    }
    ed->status_msg[n] = '\0';
}

void view_clear_message(EditorState *ed)
{
    ed->status_msg[0] = '\0';
}

static void view_position_cursor(EditorState *ed)
{
    uint16_t srow = (uint16_t)(ed->gb.cur_row - ed->gb.top_row);
    uint16_t vcol = gb_cur_visual_col(&ed->gb);
    uint16_t scol = (vcol >= ed->gb.col_offset)
                    ? (uint16_t)(vcol - ed->gb.col_offset) : 0U;

    if (scol >= ed->term.cols) {
        scol = (uint16_t)(ed->term.cols - 1U);
    }
    term_move(&ed->term, srow, scol);
}

void view_full_redraw(EditorState *ed)
{
    TermState *ts = &ed->term;
    GapBuf *gb = &ed->gb;
    uint16_t r;
    uint32_t off = gb->top_off;
    uint8_t has_line = 1U;

    term_cursor_hide(ts);

    for (r = 0U; r < ts->text_rows; r++) {
        uint8_t has_next = 0U;
        view_draw_row(ed, r, off, has_line);
        if (has_line) {
            off = gb_next_line_off(gb, off, &has_next);
            has_line = has_next;
        }
    }

    view_draw_status(ed);
    view_draw_help(ed);
    view_position_cursor(ed);
    term_cursor_show(ts);
    term_flush(ts);
}

void view_refresh(EditorState *ed)
{
    TermState *ts = &ed->term;
    GapBuf *gb = &ed->gb;
    uint16_t prev_top = gb->top_row;
    uint16_t prev_col_off = gb->col_offset;
    uint8_t scrolled;

    scrolled = gb_ensure_visible(gb, ts->text_rows, ts->cols);
    if (scrolled) {
        /*
         * Fast 1-line VT100 hardware scroll (DECSTBM): avoids redrawing all
         * text_rows + help bar when stepping 1 line past the viewport edge.
         */
        if (ed->redraw_mode <= REDRAW_NAV &&
            gb->col_offset == prev_col_off &&
            ts->text_rows >= 2U &&
            (gb->top_row == (uint16_t)(prev_top + 1U) ||
             prev_top == (uint16_t)(gb->top_row + 1U))) {
            term_cursor_hide(ts);
            /* Set scroll region to text rows 1..text_rows */
            term_putn(ts, "\x1b[1;", 4U);
            term_put_u32(ts, (uint32_t)ts->text_rows);
            term_putc(ts, 'r');
            if (gb->top_row == (uint16_t)(prev_top + 1U)) {
                /* Scroll text viewport UP by 1 line, draw only new bottom row */
                term_move(ts, (uint16_t)(ts->text_rows - 1U), 0U);
                term_putc(ts, '\n');
                view_draw_row(ed, (uint16_t)(ts->text_rows - 1U), gb->cur_line_off, 1U);
            } else {
                /* Scroll text viewport DOWN by 1 line (Reverse Index), draw only row 0 */
                term_move(ts, 0U, 0U);
                term_putn(ts, "\x1bM", 2U);
                view_draw_row(ed, 0U, gb->top_off, 1U);
            }
            /* Restore full-screen scroll region */
            term_putn(ts, "\x1b[r", 3U);
            view_draw_status(ed);
            view_position_cursor(ed);
            term_cursor_show(ts);
            term_flush(ts);
            ed->redraw_mode = REDRAW_NONE;
            return;
        }
        ed->redraw_mode = REDRAW_FULL;
    }

    switch (ed->redraw_mode) {
        case REDRAW_FULL:
            view_full_redraw(ed);
            break;

        case REDRAW_FROM_CUR: {
            uint16_t start_srow = (uint16_t)(gb->cur_row - gb->top_row);
            uint32_t off = gb->cur_line_off;
            uint16_t r;
            uint8_t has_line = 1U;

            if (start_srow > 0U) {
                start_srow--;
                off = gb_prev_line_off(gb, off);
            }

            term_cursor_hide(ts);
            for (r = start_srow; r < ts->text_rows; r++) {
                uint8_t has_next = 0U;
                view_draw_row(ed, r, off, has_line);
                if (has_line) {
                    off = gb_next_line_off(gb, off, &has_next);
                    has_line = has_next;
                }
            }
            view_draw_status(ed);
            view_position_cursor(ed);
            term_cursor_show(ts);
            term_flush(ts);
            break;
        }

        case REDRAW_LINE: {
            uint16_t srow = (uint16_t)(gb->cur_row - gb->top_row);
            term_cursor_hide(ts);
            view_draw_row(ed, srow, gb->cur_line_off, 1U);
            view_draw_status(ed);
            view_position_cursor(ed);
            term_cursor_show(ts);
            term_flush(ts);
            break;
        }

        case REDRAW_NAV:
            term_cursor_hide(ts);
            view_draw_status(ed);
            view_position_cursor(ed);
            term_cursor_show(ts);
            term_flush(ts);
            break;

        case REDRAW_NONE:
        default:
            view_position_cursor(ed);
            term_flush(ts);
            break;
    }

    ed->redraw_mode = REDRAW_NONE;
}

/* -------------------------------------------------------------------------
 * Interactive Status-Row Prompts (Search, Replace, GoTo, WriteOut, Read, Y/N)
 * ------------------------------------------------------------------------- */

static void view_draw_prompt_bar(EditorState *ed, const char *prefix,
                                 const char *input, uint16_t input_len)
{
    TermState *ts = &ed->term;
    uint16_t cols = ts->cols;
    uint16_t status_row = (uint16_t)(ts->rows - 3U);
    uint16_t plen = (uint16_t)strlen(prefix);
    uint16_t show_plen = plen;
    uint16_t avail;
    uint16_t start = 0U;
    uint16_t show_ilen;
    uint16_t cursor_col;

    if (show_plen >= cols) {
        show_plen = (cols > 4U) ? (uint16_t)(cols - 4U) : 0U;
    }
    avail = (uint16_t)(cols - show_plen);
    /* Leave 1 cell for cursor when possible */
    if (avail > 1U && input_len >= avail) {
        start = (uint16_t)(input_len - (avail - 1U));
        show_ilen = (uint16_t)(avail - 1U);
    } else {
        show_ilen = (input_len < avail) ? input_len : avail;
    }

    term_cursor_hide(ts);
    term_move(ts, status_row, 0U);
    term_reverse_on(ts);
    if (show_plen > 0U) {
        term_putn(ts, prefix, show_plen);
    }
    if (show_ilen > 0U) {
        term_putn(ts, input + start, show_ilen);
    }
    if ((uint16_t)(show_plen + show_ilen) < cols) {
        term_clear_eol(ts);
    }
    term_reverse_off(ts);

    cursor_col = (uint16_t)(show_plen + show_ilen);
    if (cursor_col >= cols) {
        cursor_col = (uint16_t)(cols - 1U);
    }
    term_move(ts, status_row, cursor_col);
    term_cursor_show(ts);
    term_flush(ts);
}

uint8_t view_prompt_line(EditorState *ed, const char *label,
                         const char *default_val, char *out_buf,
                         uint16_t max_len, uint8_t digits_only,
                         uint8_t prefill)
{
    char prefix[128];
    uint16_t ppos = 0U;
    uint16_t ilen = 0U;
    uint16_t dlen = (default_val != NULL) ? (uint16_t)strlen(default_val) : 0U;

    if (max_len == 0U) {
        return 0U;
    }

    ppos = sb_append_str(prefix, ppos, (uint16_t)(sizeof(prefix) - 1U), " ");
    ppos = sb_append_str(prefix, ppos, (uint16_t)(sizeof(prefix) - 1U), label);
    if (!prefill && dlen > 0U) {
        uint16_t show_d = (dlen > 24U) ? 24U : dlen;
        ppos = sb_append_str(prefix, ppos, (uint16_t)(sizeof(prefix) - 1U), " [");
        while (show_d > 0U && ppos < (uint16_t)(sizeof(prefix) - 4U)) {
            prefix[ppos++] = default_val[dlen - show_d];
            show_d--;
        }
        ppos = sb_append_str(prefix, ppos, (uint16_t)(sizeof(prefix) - 1U), "]");
    }
    ppos = sb_append_str(prefix, ppos, (uint16_t)(sizeof(prefix) - 1U), ": ");
    prefix[ppos] = '\0';

    if (prefill && dlen > 0U) {
        uint16_t copy = (dlen < max_len) ? dlen : max_len;
        memcpy(out_buf, default_val, (size_t)copy);
        ilen = copy;
    }
    out_buf[ilen] = '\0';

    for (;;) {
        uint16_t key;
        view_draw_prompt_bar(ed, prefix, out_buf, ilen);
        key = term_read_key(&ed->term);
        if (key == KEY_NONE) {
            return 0U;
        }
        if (key == KEY_ESC || key == KEY_CTRL_C) {
            return 0U;
        }
        if (key == KEY_CR || key == KEY_LF) {
            if (!prefill && ilen == 0U && dlen > 0U) {
                uint16_t copy = (dlen < max_len) ? dlen : max_len;
                memcpy(out_buf, default_val, (size_t)copy);
                out_buf[copy] = '\0';
            } else {
                out_buf[ilen] = '\0';
            }
            return 1U;
        }
        if (key == KEY_BS || key == KEY_DEL_BS) {
            if (ilen > 0U) {
                ilen--;
                out_buf[ilen] = '\0';
            }
            continue;
        }
        if (key == KEY_CTRL_U) {
            ilen = 0U;
            out_buf[0] = '\0';
            continue;
        }
        if (digits_only) {
            if (key >= '0' && key <= '9' && ilen < max_len) {
                out_buf[ilen++] = (char)key;
                out_buf[ilen] = '\0';
            }
        } else if (key >= 0x20U && key <= 0x7EU && ilen < max_len) {
            out_buf[ilen++] = (char)key;
            out_buf[ilen] = '\0';
        }
    }
}

uint8_t view_prompt_yn(EditorState *ed, const char *prompt)
{
    TermState *ts = &ed->term;
    uint16_t cols = ts->cols;
    uint16_t status_row = (uint16_t)(ts->rows - 3U);
    uint16_t plen = (uint16_t)strlen(prompt);
    uint16_t show = (plen + 1U < cols) ? plen : (uint16_t)(cols - 1U);

    term_move(ts, status_row, 0U);
    term_reverse_on(ts);
    term_putc(ts, ' ');
    if (show > 0U) {
        term_putn(ts, prompt, show);
    }
    if ((uint16_t)(show + 1U) < cols) {
        term_clear_eol(ts);
    }
    term_reverse_off(ts);
    term_move(ts, status_row, (uint16_t)(show + 1U < cols ? show + 1U : cols - 1U));
    term_cursor_show(ts);
    term_flush(ts);

    for (;;) {
        uint16_t key = term_read_key(ts);
        if (key == KEY_NONE || key == KEY_ESC || key == KEY_CTRL_C) {
            return 0U;
        }
        if (key == 'y' || key == 'Y') {
            return 'Y';
        }
        if (key == 'n' || key == 'N') {
            return 'N';
        }
    }
}

uint8_t view_prompt_replace_confirm(EditorState *ed)
{
    static const char msg_long[]  = " Replace this instance?  [Y]es  [N]o  [A]ll  [Esc] Cancel";
    static const char msg_short[] = " Replace? [Y]es [N]o [A]ll [Esc]";
    TermState *ts = &ed->term;
    uint16_t cols = ts->cols;
    uint16_t status_row = (uint16_t)(ts->rows - 3U);
    const char *msg = (cols >= 60U) ? msg_long : msg_short;
    uint16_t mlen = (uint16_t)strlen(msg);
    uint16_t show = (mlen < cols) ? mlen : cols;

    term_cursor_hide(ts);
    term_move(ts, status_row, 0U);
    term_reverse_on(ts);
    if (show > 0U) {
        term_putn(ts, msg, show);
    }
    if (show < cols) {
        term_clear_eol(ts);
    }
    term_reverse_off(ts);
    view_position_cursor(ed);
    term_cursor_show(ts);
    term_flush(ts);

    for (;;) {
        uint16_t key = term_read_key(ts);
        if (key == KEY_NONE || key == KEY_ESC || key == KEY_CTRL_C ||
            key == 'q' || key == 'Q') {
            return 0U;
        }
        if (key == 'y' || key == 'Y' || key == KEY_CR || key == KEY_LF) {
            return 'Y';
        }
        if (key == 'n' || key == 'N') {
            return 'N';
        }
        if (key == 'a' || key == 'A') {
            return 'A';
        }
    }
}

/* -------------------------------------------------------------------------
 * Viewport Centering & Built-in ^G Help Overlay
 * ------------------------------------------------------------------------- */

void view_center_cursor(EditorState *ed)
{
    GapBuf *gb = &ed->gb;
    uint16_t half = (uint16_t)(ed->term.text_rows / 2U);
    uint16_t target_top = (gb->cur_row > half) ? (uint16_t)(gb->cur_row - half) : 0U;
    uint16_t r = gb->cur_row;
    uint32_t off = gb->cur_line_off;

    while (r > target_top) {
        off = gb_prev_line_off(gb, off);
        r--;
    }
    gb->top_row = r;
    gb->top_off = off;
    ed->redraw_mode = REDRAW_FULL;
}

void view_show_help(EditorState *ed)
{
    static const char *const HELP_LINES[] = {
        "AIM-65 NEO FUZIX nano — Keybinding Reference",
        "",
        "  Arrows / ^B ^F ^P ^N    Move cursor (Left/Right/Up/Down)",
        "  ^A / Home,  ^E / End    Beginning / end of line",
        "  ^Y / PgUp,  ^V / PgDn   Previous / next page",
        "  M-< / M->               Start / end of file",
        "  ^_ / M-g                Go to line number",
        "  ^D / Delete             Delete char under cursor",
        "  ^K                      Cut line (consecutive ^K appends)",
        "  M-6                     Copy current line",
        "  ^U                      Paste (uncut) cut buffer",
        "  ^W / M-w                Search forward / repeat last search",
        "  ^\\                      Search and replace (Y/N/A/Esc)",
        "  ^O / ^R                 WriteOut (save) / Read (insert) file",
        "  ^C                      Show cursor & buffer position",
        "  ^L                      Re-detect terminal size & redraw",
        "  M-i / M-d               Toggle auto-indent / DOS (CRLF) save",
        "  ^X                      Exit (prompts to save if modified)"
    };
    TermState *ts = &ed->term;
    uint16_t r;
    uint16_t nlines = (uint16_t)(sizeof(HELP_LINES) / sizeof(HELP_LINES[0]));

    term_cursor_hide(ts);
    for (r = 0U; r < ts->text_rows; r++) {
        term_move(ts, r, 0U);
        if (r < nlines) {
            uint16_t len = (uint16_t)strlen(HELP_LINES[r]);
            if (len > ts->cols) {
                len = ts->cols;
            }
            if (len > 0U) {
                term_putn(ts, HELP_LINES[r], len);
            }
        }
        term_clear_eol(ts);
    }
    view_set_message(ed, "[ Press any key to return to editor ]");
    view_draw_status(ed);
    view_clear_message(ed);
    term_cursor_show(ts);
    term_flush(ts);

    (void)term_read_key(ts);
    ed->redraw_mode = REDRAW_FULL;
}
