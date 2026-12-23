#include "ai.h"

#include <string.h>

static int    g_cols = AI_DEFAULT_COLS;
static int    g_plain = 0;
static int    g_col = 0;
static int    g_at_line_start = 1;
static int    g_in_bold = 0;
static int    g_in_code = 0;
static int    g_in_fence = 0;
static int    g_in_heading = 0;
static int    g_in_think = 0;
static int    g_fence_skip_line = 0;
static int    g_pend_stars = 0;
static int    g_pend_ticks = 0;
static char   g_word[64];
static int    g_word_len = 0;
static char   g_out_buf[64];
static size_t g_out_len = 0;

static void out_flush(void)
{
    if (g_out_len > 0U) {
        ai_write_all(1, g_out_buf, g_out_len);
        g_out_len = 0U;
    }
}

static void raw_putc(char c)
{
    if (g_out_len >= sizeof(g_out_buf))
        out_flush();
    g_out_buf[g_out_len++] = c;
}

static void raw_puts(const char *s)
{
    while (s && *s)
        raw_putc(*s++);
}

static void style_apply(void)
{
    if (g_plain)
        return;
    raw_puts("\x1b[0m");
    if (g_in_think)
        raw_puts("\x1b[2m");
    else if (g_in_fence)
        raw_puts("\x1b[32m");
    else if (g_in_heading)
        raw_puts("\x1b[1;37m");
    else {
        if (g_in_bold)
            raw_puts("\x1b[1m");
        if (g_in_code)
            raw_puts("\x1b[36m");
    }
}

static void emit_newline(void)
{
    if (g_in_heading) {
        g_in_heading = 0;
        if (!g_plain)
            raw_puts("\x1b[0m");
    }
    raw_putc('\n');
    g_col = 0;
    g_at_line_start = 1;
    if (!g_in_fence && (g_in_bold || g_in_code || g_in_think))
        style_apply();
}

static void flush_word(void)
{
    int i;
    if (g_word_len == 0)
        return;

    if (!g_in_fence && g_col > 0 && g_col + g_word_len >= g_cols)
        emit_newline();

    for (i = 0; i < g_word_len; i++) {
        raw_putc(g_word[i]);
        g_col++;
        g_at_line_start = 0;
    }
    g_word_len = 0;
}

static void emit_visible_char(char c)
{
    if (c == '\r')
        return;

    if (c == '\n') {
        flush_word();
        emit_newline();
        return;
    }

    if (g_in_fence) {
        if (g_at_line_start) {
            if (!g_plain)
                style_apply();
            raw_puts("  ");
            g_col = 2;
            g_at_line_start = 0;
        }
        raw_putc(c);
        g_col++;
        return;
    }

    if (c == ' ' || c == '\t') {
        flush_word();
        if (c == '\t') {
            int spaces = 4 - (g_col % 4);
            while (spaces-- > 0) {
                if (g_col + 1 >= g_cols) {
                    emit_newline();
                    break;
                }
                raw_putc(' ');
                g_col++;
            }
            g_at_line_start = 0;
        } else {
            if (g_col + 1 >= g_cols) {
                emit_newline();
            } else {
                raw_putc(' ');
                g_col++;
                g_at_line_start = 0;
            }
        }
        return;
    }

    if (g_word_len + 1 >= (int)sizeof(g_word))
        flush_word();
    g_word[g_word_len++] = c;
}

static void flush_pending_stars(void)
{
    while (g_pend_stars > 0) {
        emit_visible_char('*');
        g_pend_stars--;
    }
}

static void flush_pending_ticks(void)
{
    while (g_pend_ticks > 0) {
        emit_visible_char('`');
        g_pend_ticks--;
    }
}

void ai_render_init(int cols, int plain)
{
    if (cols < 20)
        cols = AI_DEFAULT_COLS;
    if (cols > 200)
        cols = 200;
    g_cols = cols;
    g_plain = plain;
    ai_render_begin_turn();
}

void ai_render_begin_turn(void)
{
    g_col = 0;
    g_at_line_start = 1;
    g_in_bold = 0;
    g_in_code = 0;
    g_in_fence = 0;
    g_in_heading = 0;
    g_in_think = 0;
    g_fence_skip_line = 0;
    g_pend_stars = 0;
    g_pend_ticks = 0;
    g_word_len = 0;
    g_out_len = 0U;
}

static void process_char_md(char c)
{
    if (c == '\r')
        return;

    if (g_fence_skip_line) {
        if (c == '\n')
            g_fence_skip_line = 0;
        return;
    }

    if (c == '`') {
        flush_pending_stars();
        g_pend_ticks++;
        if (g_pend_ticks == 3) {
            g_pend_ticks = 0;
            flush_word();
            if (g_in_fence) {
                g_in_fence = 0;
                g_fence_skip_line = 1;
                if (!g_plain)
                    raw_puts("\x1b[0m");
                if (g_col > 0) {
                    raw_putc('\n');
                    g_col = 0;
                    g_at_line_start = 1;
                }
            } else {
                g_in_code = 0;
                g_in_bold = 0;
                g_in_fence = 1;
                g_fence_skip_line = 1;
                if (!g_at_line_start) {
                    raw_putc('\n');
                    g_col = 0;
                    g_at_line_start = 1;
                }
            }
        }
        return;
    }

    if (g_pend_ticks > 0) {
        if (!g_in_fence && g_pend_ticks == 1) {
            g_pend_ticks = 0;
            flush_word();
            g_in_code = !g_in_code;
            style_apply();
        } else {
            flush_pending_ticks();
        }
    }

    if (g_in_fence) {
        emit_visible_char(c);
        return;
    }

    if (!g_in_code && c == '*') {
        g_pend_stars++;
        if (g_pend_stars == 2) {
            g_pend_stars = 0;
            flush_word();
            g_in_bold = !g_in_bold;
            style_apply();
        }
        return;
    }

    if (g_pend_stars > 0)
        flush_pending_stars();

    if (!g_in_code && g_at_line_start && g_word_len == 0 && c == '#') {
        g_in_heading = 1;
        style_apply();
    }

    emit_visible_char(c);
}

void ai_render_text(const char *s)
{
    if (!s || !*s)
        return;
    if (g_in_think) {
        g_in_think = 0;
        if (!g_plain)
            raw_puts("\x1b[0m");
        if (g_col > 0)
            emit_newline();
    }
    if (g_plain) {
        while (*s)
            emit_visible_char(*s++);
    } else {
        while (*s)
            process_char_md(*s++);
    }
    out_flush();
}

void ai_render_think(const char *s)
{
    if (!s || !*s)
        return;
    if (!g_in_think) {
        g_in_think = 1;
        if (!g_plain)
            raw_puts("\x1b[2m[think] ");
        else
            raw_puts("[think] ");
        g_col += 8;
        g_at_line_start = 0;
    }
    while (*s)
        emit_visible_char(*s++);
    out_flush();
}

void ai_render_end_turn(void)
{
    flush_pending_ticks();
    flush_pending_stars();
    flush_word();
    if (!g_plain && (g_in_bold || g_in_code || g_in_fence || g_in_heading || g_in_think))
        raw_puts("\x1b[0m");
    if (g_col > 0)
        raw_putc('\n');
    g_col = 0;
    g_at_line_start = 1;
    g_in_bold = g_in_code = g_in_fence = g_in_heading = g_in_think = 0;
    g_fence_skip_line = 0;
    out_flush();
}
