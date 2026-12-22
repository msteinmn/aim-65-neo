/*
 * test_term_view.c — Host C unit tests for FUZIX nano Phase 2 (term.c + view.c).
 * Tests CPR size parsing, type-ahead preservation, CSI/SS3/Meta key decoding,
 * dynamic screen layout (24x80, 40x120, 16x40), and horizontal scroll markers.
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

/* Mock byte input stream */
typedef struct {
    const unsigned char *data;
    size_t len;
    size_t pos;
} MockIn;

static int mock_getc(void *ctx, uint16_t timeout_ms)
{
    MockIn *m = (MockIn *)ctx;
    (void)timeout_ms;
    if (m->pos >= m->len) {
        return -1;
    }
    return (int)m->data[m->pos++];
}

/* Mock VT100 output capture */
typedef struct {
    char buf[16384];
    size_t len;
} MockOut;

static void mock_write(const char *s, uint16_t n, void *ctx)
{
    MockOut *o = (MockOut *)ctx;
    ASSERT_TRUE(o->len + n < sizeof(o->buf));
    memcpy(o->buf + o->len, s, n);
    o->len += n;
    o->buf[o->len] = '\0';
}

static void test_cpr_parser(void)
{
    uint16_t r = 0U, c = 0U;
    uint8_t pb[16];
    uint8_t pb_n = 0U;

    /* 1. Standard CPR reply 40x120 */
    {
        const unsigned char seq[] = "\x1b[40;120R";
        MockIn in = {seq, sizeof(seq) - 1U, 0U};
        ASSERT_EQ_U32(term_parse_cpr_stream(mock_getc, &in, &r, &c, pb, &pb_n, sizeof(pb)), 1U);
        ASSERT_EQ_U32(r, 40U);
        ASSERT_EQ_U32(c, 120U);
        ASSERT_EQ_U32(pb_n, 0U);
    }

    /* 2. Type-ahead bytes before CPR reply must be preserved */
    {
        const unsigned char seq[] = "ab\x1b[18;50R";
        MockIn in = {seq, sizeof(seq) - 1U, 0U};
        ASSERT_EQ_U32(term_parse_cpr_stream(mock_getc, &in, &r, &c, pb, &pb_n, sizeof(pb)), 1U);
        ASSERT_EQ_U32(r, 18U);
        ASSERT_EQ_U32(c, 50U);
        ASSERT_EQ_U32(pb_n, 2U);
        ASSERT_EQ_U32(pb[0], 'a');
        ASSERT_EQ_U32(pb[1], 'b');
    }

    /* 3. Empty stream (no CPR reply, e.g. /dev/tty5 LCD) -> clean failure */
    {
        const unsigned char seq[] = "";
        MockIn in = {seq, 0U, 0U};
        ASSERT_EQ_U32(term_parse_cpr_stream(mock_getc, &in, &r, &c, pb, &pb_n, sizeof(pb)), 0U);
        ASSERT_EQ_U32(pb_n, 0U);
    }

    /* 4. Size clamping check via term_set_size */
    {
        TermState ts;
        term_state_init(&ts);
        term_set_size(&ts, 2U, 10U, 1U);
        ASSERT_EQ_U32(ts.rows, NANO_MIN_ROWS);
        ASSERT_EQ_U32(ts.cols, NANO_MIN_COLS);
        ASSERT_EQ_U32(ts.text_rows, NANO_MIN_ROWS - 3U);

        term_set_size(&ts, 999U, 500U, 1U);
        ASSERT_EQ_U32(ts.rows, NANO_MAX_ROWS);
        ASSERT_EQ_U32(ts.cols, NANO_MAX_COLS);
    }

    g_tests_run++;
}

static void test_escape_key_decoder(void)
{
    const unsigned char seq[] =
        "\x1b[A"          /* KEY_UP */
        "\x1b[B"          /* KEY_DOWN */
        "\x1b[C"          /* KEY_RIGHT */
        "\x1b[D"          /* KEY_LEFT */
        "\x1b[H"          /* KEY_HOME */
        "\x1b[F"          /* KEY_END */
        "\x1b[1~"         /* KEY_HOME */
        "\x1b[3~"         /* KEY_DEL */
        "\x1b[4~"         /* KEY_END */
        "\x1b[5~"         /* KEY_PGUP */
        "\x1b[6~"         /* KEY_PGDN */
        "\x1b[1;5C"       /* modified CSI -> drained cleanly -> KEY_RIGHT */
        "\x1bOA"          /* SS3 KEY_UP */
        "\x1bOF"          /* SS3 KEY_END */
        "\x1b" "6"        /* KEY_META_6 */
        "\x1b" "g"        /* KEY_META_G */
        "\x1b" "<"        /* KEY_META_LT */
        "\x1b" ">"        /* KEY_META_GT */
        "Z"               /* 'Z' */
        "\x1b";           /* bare ESC at EOF */
    MockIn in = {seq, sizeof(seq) - 1U, 0U};

    ASSERT_EQ_U32(term_decode_key_stream(mock_getc, &in), KEY_UP);
    ASSERT_EQ_U32(term_decode_key_stream(mock_getc, &in), KEY_DOWN);
    ASSERT_EQ_U32(term_decode_key_stream(mock_getc, &in), KEY_RIGHT);
    ASSERT_EQ_U32(term_decode_key_stream(mock_getc, &in), KEY_LEFT);
    ASSERT_EQ_U32(term_decode_key_stream(mock_getc, &in), KEY_HOME);
    ASSERT_EQ_U32(term_decode_key_stream(mock_getc, &in), KEY_END);
    ASSERT_EQ_U32(term_decode_key_stream(mock_getc, &in), KEY_HOME);
    ASSERT_EQ_U32(term_decode_key_stream(mock_getc, &in), KEY_DEL);
    ASSERT_EQ_U32(term_decode_key_stream(mock_getc, &in), KEY_END);
    ASSERT_EQ_U32(term_decode_key_stream(mock_getc, &in), KEY_PGUP);
    ASSERT_EQ_U32(term_decode_key_stream(mock_getc, &in), KEY_PGDN);
    ASSERT_EQ_U32(term_decode_key_stream(mock_getc, &in), KEY_RIGHT);
    ASSERT_EQ_U32(term_decode_key_stream(mock_getc, &in), KEY_UP);
    ASSERT_EQ_U32(term_decode_key_stream(mock_getc, &in), KEY_END);
    ASSERT_EQ_U32(term_decode_key_stream(mock_getc, &in), KEY_META_6);
    ASSERT_EQ_U32(term_decode_key_stream(mock_getc, &in), KEY_META_G);
    ASSERT_EQ_U32(term_decode_key_stream(mock_getc, &in), KEY_META_LT);
    ASSERT_EQ_U32(term_decode_key_stream(mock_getc, &in), KEY_META_GT);
    ASSERT_EQ_U32(term_decode_key_stream(mock_getc, &in), 'Z');
    ASSERT_EQ_U32(term_decode_key_stream(mock_getc, &in), KEY_ESC);
    ASSERT_EQ_U32(term_decode_key_stream(mock_getc, &in), KEY_NONE);

    g_tests_run++;
}

static void test_view_dynamic_layouts_and_hscroll(void)
{
    static char backing[2048];
    static EditorState ed;
    MockOut out;
    uint8_t pcr = 0U;

    memset(&ed, 0, sizeof(ed));
    gb_init(&ed.gb, backing, sizeof(backing));
    term_state_init(&ed.term);
    term_set_writer(&ed.term, mock_write, &out);

    gb_load_chunk(&ed.gb, "alpha\nbeta\ngamma", 16UL, &pcr);
    gb_load_finish(&ed.gb, &pcr);
    strcpy(ed.filename, "/tmp/demo.s");

    /* 1. Large terminal 40x120 -> status row 38, help rows 39 & 40 */
    out.len = 0U;
    term_set_size(&ed.term, 40U, 120U, 1U);
    view_init(&ed);
    view_refresh(&ed);
    ASSERT_TRUE(strstr(out.buf, "\x1b[38;1H") != NULL);
    ASSERT_TRUE(strstr(out.buf, "\x1b[39;1H") != NULL);
    ASSERT_TRUE(strstr(out.buf, "\x1b[40;1H") != NULL);
    ASSERT_TRUE(strstr(out.buf, "File: /tmp/demo.s") != NULL);
    ASSERT_TRUE(strstr(out.buf, "Mem: ") != NULL);
    ASSERT_TRUE(strstr(out.buf, "^O") != NULL && strstr(out.buf, "^X") != NULL);

    /* 2. Narrow terminal 16x40 -> status row 14, help rows 15 & 16, compact bar */
    out.len = 0U;
    term_set_size(&ed.term, 16U, 40U, 1U);
    ed.redraw_mode = REDRAW_FULL;
    view_refresh(&ed);
    ASSERT_TRUE(strstr(out.buf, "\x1b[14;1H") != NULL);
    ASSERT_TRUE(strstr(out.buf, "\x1b[15;1H") != NULL);
    ASSERT_TRUE(strstr(out.buf, "\x1b[16;1H") != NULL);
    ASSERT_TRUE(strstr(out.buf, "Mem: ") == NULL); /* dropped on <72 cols */

    /* 3. Horizontal scrolling overflow indicators '<' and '$' */
    {
        char longline[120];
        memset(longline, 'X', 100);
        longline[100] = '\0';
        pcr = 0U;
        gb_clear(&ed.gb);
        gb_load_chunk(&ed.gb, longline, 100UL, &pcr);
        gb_load_finish(&ed.gb, &pcr);

        /* At col 0 of 40-col screen -> right overflow '$' marker */
        out.len = 0U;
        ed.redraw_mode = REDRAW_FULL;
        view_refresh(&ed);
        ASSERT_TRUE(strstr(out.buf, "\x1b[7m$\x1b[0m") != NULL);
        ASSERT_TRUE(strstr(out.buf, "\x1b[7m<\x1b[0m") == NULL);

        /* Move to col 50 -> both left '<' and right '$' markers visible */
        for (int i = 0; i < 50; i++) {
            gb_move_right(&ed.gb);
        }
        out.len = 0U;
        ed.redraw_mode = REDRAW_NAV;
        view_refresh(&ed);
        ASSERT_TRUE(ed.gb.col_offset > 0U);
        ASSERT_TRUE(strstr(out.buf, "\x1b[7m<\x1b[0m") != NULL);
        ASSERT_TRUE(strstr(out.buf, "\x1b[7m$\x1b[0m") != NULL);
    }

    /* 4. 1-line VT100 hardware scroll (DECSTBM) when stepping 1 line past viewport */
    {
        pcr = 0U;
        gb_clear(&ed.gb);
        gb_load_chunk(&ed.gb, "L1\nL2\nL3\nL4\nL5\nL6\nL7\nL8\nL9\nL10", 30UL, &pcr);
        gb_load_finish(&ed.gb, &pcr);
        term_set_size(&ed.term, 8U, 40U, 1U); /* text_rows = 5 */
        view_init(&ed);
        out.len = 0U;
        view_refresh(&ed);

        /* Move down to row 4 (last visible row), then 1 more to row 5 -> 1-line scroll! */
        for (int i = 0; i < 4; i++) {
            gb_move_down(&ed.gb);
        }
        ed.redraw_mode = REDRAW_NAV;
        view_refresh(&ed);

        out.len = 0U;
        gb_move_down(&ed.gb);
        ed.redraw_mode = REDRAW_NAV;
        view_refresh(&ed);
        ASSERT_TRUE(strstr(out.buf, "\x1b[1;5r") != NULL);
        ASSERT_TRUE(strstr(out.buf, "L6") != NULL);
        ASSERT_TRUE(strstr(out.buf, "\x1b[r") != NULL);
    }

    g_tests_run++;
}

int main(void)
{
    test_cpr_parser();
    test_escape_key_decoder();
    test_view_dynamic_layouts_and_hscroll();
    printf("test_term_view: %d/3 test groups PASSED\n", g_tests_run);
    return 0;
}
