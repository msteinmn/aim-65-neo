/*
 * test_file_prompts.c — Host C unit tests for Phase 3 (file_io.c + view prompts).
 */
#include "nano.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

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

static void assert_buf_eq(const GapBuf *gb, const char *expected)
{
    static char tmp[4096];
    uint32_t len = gb_len(gb);
    ASSERT_EQ_U32(len, (uint32_t)strlen(expected));
    gb_copy_range(gb, 0UL, tmp, len);
    tmp[len] = '\0';
    ASSERT_TRUE(strcmp(tmp, expected) == 0);
}

static void test_file_load_save_insert(const char *dir)
{
    static char backing[4096];
    static EditorState ed;
    char p1[256];
    char p2[256];
    FILE *fp;
    char disk[256];
    size_t n;

    ASSERT_TRUE(chdir(dir) == 0);
    snprintf(p1, sizeof(p1), "f1.txt");
    snprintf(p2, sizeof(p2), "f2.txt");

    /* Write a CRLF file to disk */
    fp = fopen(p1, "wb");
    ASSERT_TRUE(fp != NULL);
    fputs("one\r\ntwo\r\nthree", fp);
    fclose(fp);

    memset(&ed, 0, sizeof(ed));
    gb_init(&ed.gb, backing, sizeof(backing));
    term_state_init(&ed.term);

    /* Load CRLF file -> normalized to LF, clean dirty flag */
    ASSERT_EQ_U32(file_load(&ed, p1), 1U);
    ASSERT_EQ_U32(ed.gb.crlf_source, 1U);
    ASSERT_EQ_U32(ed.gb.dirty, 0U);
    assert_buf_eq(&ed.gb, "one\ntwo\nthree");

    /* Edit line 2 and save to p2 -> appends trailing LF */
    ASSERT_EQ_U32(gb_goto_line(&ed.gb, 2U), REDRAW_NAV);
    ASSERT_EQ_U32(gb_insert_char(&ed.gb, '*'), REDRAW_LINE);
    ASSERT_EQ_U32(ed.gb.dirty, 1U);
    ASSERT_EQ_U32(file_save(&ed, p2), 1U);
    ASSERT_EQ_U32(ed.gb.dirty, 0U);
    ASSERT_TRUE(strstr(ed.status_msg, "Wrote 3 lines") != NULL);

    fp = fopen(p2, "rb");
    ASSERT_TRUE(fp != NULL);
    n = fread(disk, 1, sizeof(disk) - 1, fp);
    fclose(fp);
    disk[n] = '\0';
    ASSERT_TRUE(strcmp(disk, "one\r\n*two\r\nthree\r\n") == 0);

    /* Insert p1 into a non-empty buffer at cursor */
    gb_clear(&ed.gb);
    ed.filename[0] = '\0';
    gb_insert_char(&ed.gb, 'A');
    gb_insert_char(&ed.gb, '\n');
    gb_insert_char(&ed.gb, 'Z');
    gb_goto_line(&ed.gb, 2U); /* before 'Z' */
    ASSERT_EQ_U32(file_insert(&ed, p1), 1U);
    assert_buf_eq(&ed.gb, "A\none\ntwo\nthreeZ");
    ASSERT_EQ_U32(ed.gb.dirty, 1U);

    /* Insert into empty unnamed buffer acts as file_load */
    gb_clear(&ed.gb);
    ed.filename[0] = '\0';
    ASSERT_EQ_U32(file_insert(&ed, p2), 1U);
    ASSERT_TRUE(strcmp(ed.filename, p2) == 0);
    ASSERT_EQ_U32(ed.gb.dirty, 0U);
    assert_buf_eq(&ed.gb, "one\n*two\nthree\n");

    /* Missing file -> [ New File ] */
    {
        char missing[256];
        snprintf(missing, sizeof(missing), "does_not_exist.txt");
        ASSERT_EQ_U32(file_load(&ed, missing), 1U);
        ASSERT_TRUE(strstr(ed.status_msg, "New File") != NULL);
    }

    g_tests_run++;
}

static void test_interactive_prompts(void)
{
    static char backing[1024];
    static EditorState ed;
    MockOut out;
    char res[81];

    memset(&ed, 0, sizeof(ed));
    gb_init(&ed.gb, backing, sizeof(backing));
    term_state_init(&ed.term);
    term_set_writer(&ed.term, mock_write, &out);

    /* 1. Prefilled prompt: Backspace last char, append '2', press CR */
    {
        const unsigned char seq[] = "\x7f" "2\r";
        MockIn in = {seq, sizeof(seq) - 1U, 0U};
        out.len = 0U;
        term_set_reader(&ed.term, mock_getc, &in);
        ASSERT_EQ_U32(view_prompt_line(&ed, "File Name", "test1", res, 80U, 0U, 1U), 1U);
        ASSERT_TRUE(strcmp(res, "test2") == 0);
    }

    /* 2. Default-in-brackets prompt: pressing CR immediately reuses default */
    {
        const unsigned char seq[] = "\r";
        MockIn in = {seq, sizeof(seq) - 1U, 0U};
        out.len = 0U;
        term_set_reader(&ed.term, mock_getc, &in);
        ASSERT_EQ_U32(view_prompt_line(&ed, "Search", "needle", res, 80U, 0U, 0U), 1U);
        ASSERT_TRUE(strcmp(res, "needle") == 0);
        ASSERT_TRUE(strstr(out.buf, "Search [needle]: ") != NULL);
    }

    /* 3. Digits-only GoTo prompt ignores letters, accepts digits */
    {
        const unsigned char seq[] = "a4x2\r";
        MockIn in = {seq, sizeof(seq) - 1U, 0U};
        out.len = 0U;
        term_set_reader(&ed.term, mock_getc, &in);
        ASSERT_EQ_U32(view_prompt_line(&ed, "Enter line number", NULL, res, 5U, 1U, 0U), 1U);
        ASSERT_TRUE(strcmp(res, "42") == 0);
    }

    /* 4. Cancel with Ctrl-C */
    {
        const unsigned char seq[] = "abc\x03";
        MockIn in = {seq, sizeof(seq) - 1U, 0U};
        out.len = 0U;
        term_set_reader(&ed.term, mock_getc, &in);
        ASSERT_EQ_U32(view_prompt_line(&ed, "Search", NULL, res, 80U, 0U, 0U), 0U);
    }

    /* 5. Y/N/^C confirmation prompt */
    {
        const unsigned char seq[] = "xyn\x03";
        MockIn in = {seq, sizeof(seq) - 1U, 0U};
        out.len = 0U;
        term_set_reader(&ed.term, mock_getc, &in);
        ASSERT_EQ_U32(view_prompt_yn(&ed, "Save? (Y/N/^C): "), 'Y');
        ASSERT_EQ_U32(view_prompt_yn(&ed, "Save? (Y/N/^C): "), 'N');
        ASSERT_EQ_U32(view_prompt_yn(&ed, "Save? (Y/N/^C): "), 0U);
    }

    /* 6. Replace confirmation prompt (Y/N/A/Esc) */
    {
        const unsigned char seq[] = "yna\x1b";
        MockIn in = {seq, sizeof(seq) - 1U, 0U};
        out.len = 0U;
        term_set_reader(&ed.term, mock_getc, &in);
        ASSERT_EQ_U32(view_prompt_replace_confirm(&ed), 'Y');
        ASSERT_EQ_U32(view_prompt_replace_confirm(&ed), 'N');
        ASSERT_EQ_U32(view_prompt_replace_confirm(&ed), 'A');
        ASSERT_EQ_U32(view_prompt_replace_confirm(&ed), 0U);
    }

    g_tests_run++;
}

int main(int argc, char **argv)
{
    const char *dir = (argc > 1) ? argv[1] : "/tmp";
    test_file_load_save_insert(dir);
    test_interactive_prompts();
    printf("test_file_prompts: %d/2 test groups PASSED\n", g_tests_run);
    return 0;
}
