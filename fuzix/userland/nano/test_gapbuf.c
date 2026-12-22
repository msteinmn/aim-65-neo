/*
 * test_gapbuf.c — Host C unit tests for FUZIX nano Phase 1 gap buffer.
 * Compile with: cc -std=c99 -Wall -Wextra -Werror -pedantic gapbuf.c test_gapbuf.c -o test_gapbuf
 */
#include "nano.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static int g_tests_run = 0;

#define ASSERT_TRUE(cond) do { \
    if (!(cond)) { \
        fprintf(stderr, "FAIL %s:%d: %s\n", __FILE__, __LINE__, #cond); \
        exit(1); \
    } \
} while (0)

#define ASSERT_EQ_U32(actual, expected) do { \
    uint32_t _a = (uint32_t)(actual); \
    uint32_t _e = (uint32_t)(expected); \
    if (_a != _e) { \
        fprintf(stderr, "FAIL %s:%d: %s == %lu (expected %lu)\n", \
                __FILE__, __LINE__, #actual, (unsigned long)_a, (unsigned long)_e); \
        exit(1); \
    } \
} while (0)

/* Verify all GapBuf structural invariants after every mutation. */
static void assert_invariants(const GapBuf *gb)
{
    uint32_t len = gb_len(gb);
    uint32_t i;
    uint16_t nl_total = 0U;
    uint16_t row = 0U;
    uint32_t line_start = 0UL;
    uint16_t top_r = 0U;
    uint32_t top_o = 0UL;

    ASSERT_TRUE(gb->gap_start <= gb->gap_end);
    ASSERT_TRUE(gb->gap_end <= gb->cap);
    ASSERT_TRUE(gb->line_count >= 1U);

    for (i = 0UL; i < len; i++) {
        char c = gb_char_at(gb, i);
        if (i < gb->gap_start && c == '\n') {
            row++;
            line_start = i + 1UL;
        }
        if (c == '\n') {
            nl_total++;
        }
    }
    ASSERT_EQ_U32(gb->line_count, (uint32_t)nl_total + 1UL);
    ASSERT_EQ_U32(gb->cur_row, row);
    ASSERT_EQ_U32(gb->cur_line_off, line_start);
    ASSERT_EQ_U32(gb->cur_col, gb->gap_start - line_start);

    for (i = 0UL; i < len && top_r < gb->top_row; i++) {
        if (gb_char_at(gb, i) == '\n') {
            top_r++;
            top_o = i + 1UL;
        }
    }
    ASSERT_EQ_U32(gb->top_row, top_r);
    ASSERT_EQ_U32(gb->top_off, top_o);
}

static void assert_text(const GapBuf *gb, const char *expected)
{
    static char tmp[4096];
    uint32_t len = gb_len(gb);
    uint32_t elen = (uint32_t)strlen(expected);

    assert_invariants(gb);
    ASSERT_EQ_U32(len, elen);
    ASSERT_TRUE(len < sizeof(tmp));
    ASSERT_EQ_U32(gb_copy_range(gb, 0UL, tmp, len), len);
    tmp[len] = '\0';
    if (strcmp(tmp, expected) != 0) {
        fprintf(stderr, "TEXT MISMATCH:\n  actual:   [%s]\n  expected: [%s]\n",
                tmp, expected);
        exit(1);
    }
}

static void load_str(GapBuf *gb, const char *s)
{
    uint8_t pcr = 0U;
    gb_clear(gb);
    gb_load_chunk(gb, s, (uint32_t)strlen(s), &pcr);
    gb_load_finish(gb, &pcr);
    assert_invariants(gb);
}

static void insert_str(GapBuf *gb, const char *s)
{
    while (*s) {
        ASSERT_TRUE(gb_insert_char(gb, *s) != REDRAW_NONE);
        s++;
    }
}

static void test_init_insert_delete_and_split(void)
{
    char mem[1024];
    GapBuf gb;

    gb_init(&gb, mem, sizeof(mem));
    assert_text(&gb, "");
    ASSERT_EQ_U32(gb.dirty, 0U);
    ASSERT_EQ_U32(gb_backspace(&gb), REDRAW_NONE);
    ASSERT_EQ_U32(gb_delete_char(&gb), REDRAW_NONE);

    insert_str(&gb, "Hello World");
    assert_text(&gb, "Hello World");
    ASSERT_EQ_U32(gb.dirty, 1U);
    ASSERT_EQ_U32(gb.cur_col, 11U);

    /* Move left 5 times (onto 'W' at col 6) and split line */
    for (int i = 0; i < 5; i++) {
        ASSERT_EQ_U32(gb_move_left(&gb), REDRAW_NAV);
    }
    ASSERT_EQ_U32(gb_backspace(&gb), REDRAW_LINE); /* delete space */
    assert_text(&gb, "HelloWorld");
    ASSERT_EQ_U32(gb_split_line(&gb), REDRAW_FROM_CUR);
    assert_text(&gb, "Hello\nWorld");
    ASSERT_EQ_U32(gb.cur_row, 1U);
    ASSERT_EQ_U32(gb.cur_col, 0U);

    /* Backspace at col 0 joins lines back */
    ASSERT_EQ_U32(gb_backspace(&gb), REDRAW_FROM_CUR);
    assert_text(&gb, "HelloWorld");
    ASSERT_EQ_U32(gb.cur_row, 0U);
    ASSERT_EQ_U32(gb.cur_col, 5U);

    /* Split again, move up to EOL, forward-delete joins */
    ASSERT_EQ_U32(gb_split_line(&gb), REDRAW_FROM_CUR);
    ASSERT_EQ_U32(gb_move_up(&gb), REDRAW_NAV);
    ASSERT_EQ_U32(gb_move_eol(&gb), REDRAW_NAV);
    ASSERT_EQ_U32(gb_delete_char(&gb), REDRAW_FROM_CUR);
    assert_text(&gb, "HelloWorld");

    /* Delete inside line */
    ASSERT_EQ_U32(gb_delete_char(&gb), REDRAW_LINE);
    assert_text(&gb, "Helloorld");
    g_tests_run++;
}

static void test_navigation_tabs_and_pref_col(void)
{
    char mem[1024];
    GapBuf gb;

    gb_init(&gb, mem, sizeof(mem));
    load_str(&gb, "0123456789\nhi\n\tX\tabcdef\nlast");
    ASSERT_EQ_U32(gb.line_count, 4U);

    /* Move to col 7 on line 0 */
    for (int i = 0; i < 7; i++) {
        ASSERT_EQ_U32(gb_move_right(&gb), REDRAW_NAV);
    }
    ASSERT_EQ_U32(gb.cur_col, 7U);
    ASSERT_EQ_U32(gb.pref_col, 7U);

    /* Down to short line "hi" clamps byte col to 2, preserves pref_col = 7 */
    ASSERT_EQ_U32(gb_move_down(&gb), REDRAW_NAV);
    ASSERT_EQ_U32(gb.cur_row, 1U);
    ASSERT_EQ_U32(gb.cur_col, 2U);
    ASSERT_EQ_U32(gb.pref_col, 7U);

    /* Down to "\tX\tabcdef": '\t'->vcol 4, 'X'->vcol 5, '\t'->vcol 8 (>7) -> byte col 2 */
    ASSERT_EQ_U32(gb_move_down(&gb), REDRAW_NAV);
    ASSERT_EQ_U32(gb.cur_row, 2U);
    ASSERT_EQ_U32(gb.cur_col, 2U);
    ASSERT_EQ_U32(gb_cur_visual_col(&gb), 5U);

    /* Back up to line 0 restores col 7 via pref_col */
    ASSERT_EQ_U32(gb_move_up(&gb), REDRAW_NAV);
    ASSERT_EQ_U32(gb_move_up(&gb), REDRAW_NAV);
    ASSERT_EQ_U32(gb.cur_row, 0U);
    ASSERT_EQ_U32(gb.cur_col, 7U);

    /* Tab expansion (4-col stops) vs literal tab */
    ASSERT_EQ_U32(gb_move_bol(&gb), REDRAW_NAV);
    ASSERT_EQ_U32(gb_insert_char(&gb, 'A'), REDRAW_LINE);
    ASSERT_EQ_U32(gb_insert_tab(&gb, 0U), REDRAW_LINE); /* 3 spaces to col 4 */
    ASSERT_EQ_U32(gb.cur_col, 4U);
    ASSERT_EQ_U32(gb_insert_tab(&gb, 1U), REDRAW_LINE); /* literal '\t' */
    ASSERT_EQ_U32(gb.cur_col, 5U);
    ASSERT_EQ_U32(gb_cur_visual_col(&gb), 8U);

    /* Goto line, BOF, EOF, PgUp, PgDn */
    ASSERT_EQ_U32(gb_goto_line(&gb, 4U), REDRAW_NAV);
    ASSERT_EQ_U32(gb.cur_row, 3U);
    ASSERT_EQ_U32(gb_goto_line(&gb, 999U), REDRAW_NAV);
    ASSERT_EQ_U32(gb.cur_row, 3U);
    ASSERT_EQ_U32(gb_goto_line(&gb, 0U), REDRAW_NAV);
    ASSERT_EQ_U32(gb.cur_row, 0U);
    ASSERT_EQ_U32(gb_page_down(&gb, 2U), REDRAW_NAV);
    ASSERT_EQ_U32(gb.cur_row, 2U);
    ASSERT_EQ_U32(gb_page_up(&gb, 10U), REDRAW_NAV);
    ASSERT_EQ_U32(gb.cur_row, 0U);
    ASSERT_EQ_U32(gb_move_eof(&gb), REDRAW_NAV);
    ASSERT_EQ_U32(gb.cur_row, 3U);
    ASSERT_EQ_U32(gb.cur_col, 4U);
    ASSERT_EQ_U32(gb_move_bof(&gb), REDRAW_NAV);
    ASSERT_EQ_U32(gb.cur_row, 0U);
    ASSERT_EQ_U32(gb.cur_col, 0U);
    g_tests_run++;
}

static void test_cut_copy_paste_chaining(void)
{
    char mem[1024];
    GapBuf gb;

    gb_init(&gb, mem, sizeof(mem));
    load_str(&gb, "line1\nline2\nline3\nline4");

    /* Consecutive ^K chains line1 + line2 */
    ASSERT_EQ_U32(gb_cut_line(&gb), REDRAW_FROM_CUR);
    assert_text(&gb, "line2\nline3\nline4");
    ASSERT_EQ_U32(gb_cut_line(&gb), REDRAW_FROM_CUR);
    assert_text(&gb, "line3\nline4");
    ASSERT_EQ_U32(gb.cut_len, 12U); /* "line1\nline2\n" */

    /* Move down to line4 and paste */
    ASSERT_EQ_U32(gb_move_down(&gb), REDRAW_NAV);
    ASSERT_EQ_U32(gb_paste(&gb), REDRAW_FROM_CUR);
    assert_text(&gb, "line3\nline1\nline2\nline4");
    ASSERT_EQ_U32(gb.cur_row, 3U);
    ASSERT_EQ_U32(gb.cur_col, 0U);

    /* M-6 mid-line copies full line; ^U duplicates cleanly */
    ASSERT_EQ_U32(gb_move_right(&gb), REDRAW_NAV);
    ASSERT_EQ_U32(gb_move_right(&gb), REDRAW_NAV);
    ASSERT_EQ_U32(gb_copy_line(&gb), REDRAW_NAV);
    ASSERT_EQ_U32(gb_paste(&gb), REDRAW_FROM_CUR);
    assert_text(&gb, "line3\nline1\nline2\nline4\nline4");

    /* Single-line buffer ^K then ^U round-trips cleanly without extra newline */
    load_str(&gb, "only_one");
    ASSERT_EQ_U32(gb_cut_line(&gb), REDRAW_FROM_CUR);
    assert_text(&gb, "");
    ASSERT_EQ_U32(gb_paste(&gb), REDRAW_FROM_CUR);
    assert_text(&gb, "only_one");
    g_tests_run++;
}

static void test_search_and_replace(void)
{
    char mem[1024];
    GapBuf gb;
    uint8_t wrapped = 0U;

    gb_init(&gb, mem, sizeof(mem));
    load_str(&gb, "foo bar foo\nbaz foo");

    /* Forward search (exclude cursor at 0) finds second "foo" at col 8 */
    ASSERT_EQ_U32(gb_search_forward(&gb, "foo", 3U, 0U, 1U, &wrapped), 1U);
    ASSERT_EQ_U32(wrapped, 0U);
    ASSERT_EQ_U32(gb.cur_row, 0U);
    ASSERT_EQ_U32(gb.cur_col, 8U);

    /* Next finds third "foo" on line 1 */
    ASSERT_EQ_U32(gb_search_forward(&gb, "foo", 3U, 0U, 1U, &wrapped), 1U);
    ASSERT_EQ_U32(wrapped, 0U);
    ASSERT_EQ_U32(gb.cur_row, 1U);
    ASSERT_EQ_U32(gb.cur_col, 4U);

    /* Next wraps around to offset 0 */
    ASSERT_EQ_U32(gb_search_forward(&gb, "foo", 3U, 0U, 1U, &wrapped), 1U);
    ASSERT_EQ_U32(wrapped, 1U);
    ASSERT_EQ_U32(gb.cur_row, 0U);
    ASSERT_EQ_U32(gb.cur_col, 0U);

    /* Miss leaves cursor unchanged */
    ASSERT_EQ_U32(gb_search_forward(&gb, "nope", 4U, 1U, 1U, &wrapped), 0U);
    ASSERT_EQ_U32(gb.cur_row, 0U);
    ASSERT_EQ_U32(gb.cur_col, 0U);

    /* Replace-All loop: replace "foo" with "foofoo" (longer; must not loop!) */
    ASSERT_EQ_U32(gb_move_bof(&gb), REDRAW_NONE);
    int count = 0;
    while (gb_search_forward(&gb, "foo", 3U, 1U, 0U, &wrapped)) {
        ASSERT_EQ_U32(gb_replace_at_cursor(&gb, 3U, "foofoo", 6U), 1U);
        count++;
        ASSERT_TRUE(count < 10);
    }
    ASSERT_EQ_U32(count, 3U);
    assert_text(&gb, "foofoo bar foofoo\nbaz foofoo");

    /* Replace with shorter string */
    ASSERT_EQ_U32(gb_move_bof(&gb), REDRAW_NAV);
    while (gb_search_forward(&gb, "foofoo", 6U, 1U, 0U, &wrapped)) {
        ASSERT_EQ_U32(gb_replace_at_cursor(&gb, 6U, "x", 1U), 1U);
    }
    assert_text(&gb, "x bar x\nbaz x");
    g_tests_run++;
}

static void test_load_crlf_binary_and_capacity(void)
{
    char mem[32];
    GapBuf gb;
    uint8_t pcr = 0U;
    /* Split CRLF across chunk boundary + embed NUL byte */
    const char c1[] = "ab\r";
    const char c2[] = {'\n', 'c', '\0', 'd', '\r', 'e'};

    gb_init(&gb, mem, sizeof(mem));
    gb_load_chunk(&gb, c1, 3UL, &pcr);
    gb_load_chunk(&gb, c2, sizeof(c2), &pcr);
    gb_load_finish(&gb, &pcr);

    ASSERT_EQ_U32(gb.crlf_source, 1U);
    ASSERT_EQ_U32(gb.binary_stripped, 1U);
    ASSERT_EQ_U32(gb.truncated, 0U);
    assert_text(&gb, "ab\ncd\ne");

    /* Fill to exact capacity and verify graceful refusal */
    gb_clear(&gb);
    for (int i = 0; i < 32; i++) {
        ASSERT_EQ_U32(gb_insert_char(&gb, 'Z'), REDRAW_LINE);
    }
    ASSERT_EQ_U32(gb_free_bytes(&gb), 0UL);
    ASSERT_EQ_U32(gb_insert_char(&gb, 'X'), REDRAW_NONE);
    ASSERT_EQ_U32(gb_split_line(&gb), REDRAW_NONE);
    ASSERT_EQ_U32(gb_replace_at_cursor(&gb, 0U, "A", 1U), 0U);
    assert_invariants(&gb);

    /* Loading > capacity truncates cleanly without overflow */
    pcr = 0U;
    gb_clear(&gb);
    gb_load_chunk(&gb, "0123456789012345678901234567890123456789", 40UL, &pcr);
    gb_load_finish(&gb, &pcr);
    ASSERT_EQ_U32(gb.truncated, 1U);
    ASSERT_EQ_U32(gb_len(&gb), 32UL);
    assert_invariants(&gb);
    g_tests_run++;
}

static void test_viewport_and_long_lines(void)
{
    char mem[2048];
    GapBuf gb;
    char long_line[260];

    memset(long_line, 'a', 250);
    long_line[250] = '\0';

    gb_init(&gb, mem, sizeof(mem));
    load_str(&gb, "L1\nL2\nL3\nL4\nL5\nL6\nL7\nL8\nL9\nL10");

    /* Viewport of 4 text rows x 40 cols */
    ASSERT_EQ_U32(gb_ensure_visible(&gb, 4U, 40U), 0U);
    ASSERT_EQ_U32(gb.top_row, 0U);

    ASSERT_EQ_U32(gb_goto_line(&gb, 8U), REDRAW_NAV);
    ASSERT_EQ_U32(gb_ensure_visible(&gb, 4U, 40U), 1U);
    ASSERT_EQ_U32(gb.top_row, 4U); /* rows 4,5,6,7 visible (cur_row=7) */
    assert_invariants(&gb);

    ASSERT_EQ_U32(gb_goto_line(&gb, 2U), REDRAW_NAV);
    ASSERT_EQ_U32(gb_ensure_visible(&gb, 4U, 40U), 1U);
    ASSERT_EQ_U32(gb.top_row, 1U);
    assert_invariants(&gb);

    /* Horizontal panning on 250-char line in 40-col viewport */
    load_str(&gb, long_line);
    ASSERT_EQ_U32(gb_move_eol(&gb), REDRAW_NAV);
    ASSERT_EQ_U32(gb.cur_col, 250U);
    ASSERT_EQ_U32(gb_ensure_visible(&gb, 10U, 40U), 1U);
    ASSERT_TRUE(gb.col_offset > 200U && gb.col_offset <= 250U);
    ASSERT_TRUE(gb_cur_visual_col(&gb) < (uint16_t)(gb.col_offset + 40U));

    ASSERT_EQ_U32(gb_move_bol(&gb), REDRAW_NAV);
    ASSERT_EQ_U32(gb_ensure_visible(&gb, 10U, 40U), 1U);
    ASSERT_EQ_U32(gb.col_offset, 0U);
    g_tests_run++;
}

static void test_large_chunked_gap_moves(void)
{
    static char mem[40000];
    static char line[200];
    GapBuf gb;
    uint32_t i;
    uint8_t pcr = 0U;

    gb_init(&gb, mem, sizeof(mem));
    memset(line, 'M', 100);
    line[100] = '\n';
    /* Load ~35 KiB (350 lines * 101 bytes = 35350 > 16384 GB_MOVE_CHUNK) */
    for (i = 0UL; i < 350UL; i++) {
        gb_load_chunk(&gb, line, 101UL, &pcr);
    }
    gb_load_finish(&gb, &pcr);
    ASSERT_EQ_U32(gb_len(&gb), 35350UL);
    ASSERT_EQ_U32(gb.line_count, 351U);
    ASSERT_EQ_U32(gb.gap_start, 0UL);

    /* Slide gap across > 32 KiB to EOF, insert, then slide back to BOF */
    ASSERT_EQ_U32(gb_move_eof(&gb), REDRAW_NAV);
    ASSERT_EQ_U32(gb.gap_start, 35350UL);
    ASSERT_EQ_U32(gb_insert_char(&gb, '!'), REDRAW_LINE);
    ASSERT_EQ_U32(gb_move_bof(&gb), REDRAW_NAV);
    ASSERT_EQ_U32(gb_insert_char(&gb, '@'), REDRAW_LINE);
    ASSERT_EQ_U32(gb_len(&gb), 35352UL);
    ASSERT_EQ_U32((unsigned char)gb_char_at(&gb, 0UL), (unsigned char)'@');
    ASSERT_EQ_U32((unsigned char)gb_char_at(&gb, 35351UL), (unsigned char)'!');
    assert_invariants(&gb);
    g_tests_run++;
}

static void test_noncontiguous_512k_multibank_pages(void)
{
    char *pages[16];
    GapBuf gb;
    char block[64];
    char check[64];
    uint32_t i;
    uint8_t pcr = 0U;
    uint8_t wrapped = 0U;

    /* Allocate 16 separate 32 KiB pages (512 KiB across 8 simulated non-contiguous banks) */
    for (i = 0UL; i < 16UL; i++) {
        pages[i] = (char *)malloc((size_t)GB_PAGE_SIZE);
        ASSERT_TRUE(pages[i] != NULL);
    }

    gb_init_pages(&gb, pages, 16U, 16UL * GB_PAGE_SIZE);
    ASSERT_EQ_U32(gb.cap, 524288UL);

    /* Load 300 KiB (4800 lines * 64 bytes = 307200 bytes spanning 10 pages / 5 banks!) */
    memset(block, 'K', 63);
    block[63] = '\n';
    for (i = 0UL; i < 4800UL; i++) {
        if (i == 4799UL) {
            memcpy(block, "NEEDLE_AT_300K", 14);
        }
        gb_load_chunk(&gb, block, 64UL, &pcr);
    }
    gb_load_finish(&gb, &pcr);
    ASSERT_EQ_U32(gb_len(&gb), 307200UL);
    ASSERT_EQ_U32(gb.line_count, 4801U);
    ASSERT_EQ_U32(gb.truncated, 0U);
    assert_invariants(&gb);

    /* Search across 10 non-contiguous pages to find NEEDLE_AT_300K */
    ASSERT_EQ_U32(gb_search_forward(&gb, "NEEDLE_AT_300K", 14U, 1U, 0U, &wrapped), 1U);
    ASSERT_EQ_U32(gb.cur_row, 4799U);
    ASSERT_EQ_U32(gb.cur_col, 0U);
    ASSERT_EQ_U32(gb_replace_at_cursor(&gb, 14U, "REPLACED_300KB!", 15U), 1U);
    ASSERT_EQ_U32(gb_len(&gb), 307201UL);

    /* Jump back to BOF (slides 300 KiB across 10 non-contiguous pages!), insert header */
    ASSERT_EQ_U32(gb_move_bof(&gb), REDRAW_NAV);
    ASSERT_EQ_U32(gb_insert_char(&gb, '#'), REDRAW_LINE);
    ASSERT_EQ_U32(gb_len(&gb), 307202UL);
    assert_invariants(&gb);

    /* Verify head & tail via gb_copy_range across page boundaries */
    ASSERT_EQ_U32(gb_copy_range(&gb, 0UL, check, 5UL), 5UL);
    check[5] = '\0';
    ASSERT_TRUE(strcmp(check, "#KKKK") == 0);
    ASSERT_EQ_U32(gb_copy_range(&gb, 307202UL - 65UL, check, 15UL), 15UL);
    check[15] = '\0';
    ASSERT_TRUE(strcmp(check, "REPLACED_300KB!") == 0);

    for (i = 0UL; i < 16UL; i++) {
        free(pages[i]);
    }
    g_tests_run++;
}

int main(void)
{
    test_init_insert_delete_and_split();
    test_navigation_tabs_and_pref_col();
    test_cut_copy_paste_chaining();
    test_search_and_replace();
    test_load_crlf_binary_and_capacity();
    test_viewport_and_long_lines();
    test_large_chunked_gap_moves();
    test_noncontiguous_512k_multibank_pages();
    printf("test_gapbuf: %d/8 test groups PASSED\n", g_tests_run);
    return 0;
}
