/*
 * nano.h — Shared constants, types, keycodes, and prototypes for FUZIX nano.
 *
 * Designed for Calypsi 65816 (24-bit pointers, 16-bit int) and host C99
 * testing. All buffer offsets and lengths use explicit uint32_t and 32 KiB
 * page tables so the gap buffer spans arbitrary non-contiguous MB81 RAM banks
 * (up to 512 KiB across 8 extra banks, or up to 1 MiB with 16 banks).
 */
#ifndef FUZIX_NANO_H
#define FUZIX_NANO_H

#include <stddef.h>
#include <stdint.h>

/* -------------------------------------------------------------------------
 * Compile-time limits & defaults
 * ------------------------------------------------------------------------- */
#ifndef NANO_BUF_CAP
#if defined(__CALYPSI__)
#define NANO_BUF_CAP        10240UL   /* 10 KiB fallback if linked single-bank without MB81 */
#else
#define NANO_BUF_CAP        524288UL  /* 512 KiB default on host (matches 8-bank MB81 target) */
#endif
#endif

/* 32 KiB logical pages keep every intra-page offset in 0..32767 (signed 16-bit safe) */
#define GB_PAGE_SHIFT       15U
#define GB_PAGE_SIZE        32768UL
#define GB_PAGE_MASK        0x7FFFUL
#define NANO_MAX_PAGES      32U       /* Up to 32 x 32 KiB = 1 MiB (16 banks) */

#define NANO_CUT_CAP        2048U     /* Multi-line cut/copy ring capacity */
#define NANO_PROMPT_MAX     80U       /* Max search/replace prompt input */
#define NANO_PATH_MAX       128U      /* Max path length (FUZIX 30-char names) */
#define NANO_MSG_MAX        80U       /* Transient status bar message */
#define NANO_OUTBUF_CAP     512U      /* Batched stdout buffer size */
#define NANO_PUSHBACK_CAP   16U       /* Startup CPR type-ahead queue */
#define NANO_TAB_WIDTH      4U        /* Default tab stop width */

#define NANO_DEFAULT_ROWS   24U
#define NANO_DEFAULT_COLS   80U
#define NANO_MIN_ROWS       6U
#define NANO_MAX_ROWS       200U
#define NANO_MIN_COLS       20U
#define NANO_MAX_COLS       255U

/* -------------------------------------------------------------------------
 * 5-level incremental redraw modes (carried over from Monitor view.s)
 * ------------------------------------------------------------------------- */
#define REDRAW_NONE         0U  /* Move hardware cursor only */
#define REDRAW_NAV          1U  /* Update status bar + cursor */
#define REDRAW_LINE         2U  /* Redraw active screen row + status bar */
#define REDRAW_FULL         3U  /* Redraw all text rows + status + help */
#define REDRAW_FROM_CUR     4U  /* Redraw from cursor row downward + status */

/* -------------------------------------------------------------------------
 * Virtual keycodes (ASCII 0x00..0xFF; extended keys >= 0x0100)
 * ------------------------------------------------------------------------- */
#define KEY_NONE            0x0000U
#define KEY_CTRL_A          0x0001U
#define KEY_CTRL_B          0x0002U
#define KEY_CTRL_C          0x0003U
#define KEY_CTRL_D          0x0004U
#define KEY_CTRL_E          0x0005U
#define KEY_CTRL_F          0x0006U
#define KEY_CTRL_G          0x0007U
#define KEY_BS              0x0008U
#define KEY_TAB             0x0009U
#define KEY_LF              0x000AU
#define KEY_CTRL_K          0x000BU
#define KEY_CTRL_L          0x000CU
#define KEY_CR              0x000DU
#define KEY_CTRL_N          0x000EU
#define KEY_CTRL_O          0x000FU
#define KEY_CTRL_P          0x0010U
#define KEY_CTRL_R          0x0012U
#define KEY_CTRL_U          0x0015U
#define KEY_CTRL_V          0x0016U
#define KEY_CTRL_W          0x0017U
#define KEY_CTRL_X          0x0018U
#define KEY_CTRL_Y          0x0019U
#define KEY_ESC             0x001BU
#define KEY_CTRL_BACKSLASH  0x001CU
#define KEY_CTRL_UNDERSCORE 0x001FU
#define KEY_DEL_BS          0x007FU

#define KEY_UP              0x0100U
#define KEY_DOWN            0x0101U
#define KEY_LEFT            0x0102U
#define KEY_RIGHT           0x0103U
#define KEY_HOME            0x0104U
#define KEY_END             0x0105U
#define KEY_PGUP            0x0106U
#define KEY_PGDN            0x0107U
#define KEY_DEL             0x0108U
#define KEY_META_6          0x0109U   /* M-6: Copy line */
#define KEY_META_G          0x010AU   /* M-g: Go to line */
#define KEY_META_LT         0x010BU   /* M-<: Start of file */
#define KEY_META_GT         0x010CU   /* M->: End of file */
#define KEY_META_W          0x010DU   /* M-w: Repeat last search */
#define KEY_META_I          0x010EU   /* M-i: Toggle auto-indent */
#define KEY_META_D          0x010FU   /* M-d: Toggle DOS CRLF save */

/* -------------------------------------------------------------------------
 * Core Gap Buffer structure
 * ------------------------------------------------------------------------- */
typedef struct {
    char     *pages[NANO_MAX_PAGES]; /* 32 KiB backing pages (may be non-contiguous banks) */
    uint8_t   num_pages;        /* Active page slots in pages[] */
    uint32_t  cap;              /* Total allocated capacity in bytes */
    uint32_t  gap_start;        /* Cursor logical offset & start of gap */
    uint32_t  gap_end;          /* Offset of first byte after gap */

    uint16_t  line_count;       /* Total lines (>= 1) */
    uint16_t  cur_row;          /* 0-based cursor line */
    uint16_t  cur_col;          /* 0-based byte column within cur_row */
    uint16_t  pref_col;         /* Preferred visual column across Up/Down */
    uint32_t  cur_line_off;     /* Logical byte offset of start of cur_row */

    uint32_t  top_off;          /* Logical byte offset of start of top_row */
    uint16_t  top_row;          /* 0-based first visible line */
    uint16_t  col_offset;       /* Horizontal scroll offset (visual cols) */

    uint8_t   tab_width;        /* Tab stop width (default NANO_TAB_WIDTH) */
    uint8_t   dirty;            /* 1 if modified since load/save */
    uint8_t   crlf_source;      /* 1 if loaded stream contained CRLF */
    uint8_t   truncated;        /* 1 if load hit capacity limit */
    uint8_t   binary_stripped;  /* 1 if NUL bytes were stripped on load */

    /* Cut / Copy buffer (line-oriented, supports consecutive ^K chaining) */
    char      cut_buf[NANO_CUT_CAP];
    uint16_t  cut_len;          /* Valid bytes in cut_buf */
    uint8_t   cut_chain;        /* 1 while consecutive ^K cuts are active */
    uint8_t   cut_truncated;    /* 1 if last cut/copy exceeded cut_buf */

    /* Remembered Search & Replace terms */
    char      search_buf[NANO_PROMPT_MAX + 1];
    uint16_t  search_len;
    char      replace_buf[NANO_PROMPT_MAX + 1];
    uint16_t  replace_len;
} GapBuf;

/* -------------------------------------------------------------------------
 * Terminal & Editor State (term.c / view.c / main.c)
 * ------------------------------------------------------------------------- */
typedef void (*NanoWriteFn)(const char *buf, uint16_t len, void *ctx);
typedef int  (*NanoGetcFn)(void *ctx, uint16_t timeout_ms);

typedef struct {
    uint16_t    rows;                         /* Active terminal height */
    uint16_t    cols;                         /* Active terminal width */
    uint16_t    text_rows;                    /* rows - 3 */
    uint8_t     raw_active;                   /* 1 if termios raw mode active */
    uint8_t     size_source;                  /* 1=CPR, 2=TIOCGWINSZ, 3=ENV, 4=DEF */

    /* Batched VT100 output buffer */
    char        out_buf[NANO_OUTBUF_CAP];
    uint16_t    out_len;
    NanoWriteFn write_fn;                     /* NULL -> write(STDOUT_FILENO, ...) */
    void       *write_ctx;
    NanoGetcFn  getc_fn;                      /* NULL -> term_stdin_getc */
    void       *getc_ctx;

    /* Type-ahead pushback queue preserved across startup/resize CPR probes */
    uint8_t     pb_buf[NANO_PUSHBACK_CAP];
    uint8_t     pb_head;
    uint8_t     pb_count;
} TermState;

typedef struct {
    GapBuf      gb;
    TermState   term;
    char        filename[NANO_PATH_MAX];
    char        status_msg[NANO_MSG_MAX + 1];
    uint8_t     redraw_mode;
    uint8_t     literal_tabs;                 /* -T CLI option */
    uint8_t     auto_indent;                  /* -i / M-i auto-indent */
    uint8_t     save_crlf;                    /* -D / M-d DOS CRLF save */
    uint8_t     quit_requested;
} EditorState;

/* -------------------------------------------------------------------------
 * Gap Buffer API (gapbuf.c)
 * ------------------------------------------------------------------------- */
void     gb_init(GapBuf *gb, char *backing, uint32_t cap);
void     gb_init_pages(GapBuf *gb, char *const *pages, uint8_t num_pages,
                       uint32_t cap);
void     gb_clear(GapBuf *gb);
uint32_t gb_len(const GapBuf *gb);
uint32_t gb_free_bytes(const GapBuf *gb);
char     gb_char_at(const GapBuf *gb, uint32_t pos);

uint32_t gb_load_chunk(GapBuf *gb, const char *src, uint32_t len,
                       uint8_t *pending_cr);
void     gb_load_finish(GapBuf *gb, uint8_t *pending_cr);

uint32_t gb_line_len_from(const GapBuf *gb, uint32_t line_off);
uint32_t gb_cur_line_len(const GapBuf *gb);
uint32_t gb_next_line_off(const GapBuf *gb, uint32_t line_off,
                          uint8_t *has_next);
uint32_t gb_prev_line_off(const GapBuf *gb, uint32_t line_off);
uint16_t gb_visual_col(const GapBuf *gb, uint32_t line_off,
                       uint16_t byte_col);
uint16_t gb_cur_visual_col(const GapBuf *gb);
uint16_t gb_byte_col_for_visual(const GapBuf *gb, uint32_t line_off,
                                uint32_t line_len, uint16_t target_vcol);

uint8_t  gb_move_left(GapBuf *gb);
uint8_t  gb_move_right(GapBuf *gb);
uint8_t  gb_move_up(GapBuf *gb);
uint8_t  gb_move_down(GapBuf *gb);
uint8_t  gb_move_bol(GapBuf *gb);
uint8_t  gb_move_eol(GapBuf *gb);
uint8_t  gb_page_up(GapBuf *gb, uint16_t page_rows);
uint8_t  gb_page_down(GapBuf *gb, uint16_t page_rows);
uint8_t  gb_move_bof(GapBuf *gb);
uint8_t  gb_move_eof(GapBuf *gb);
uint8_t  gb_goto_line(GapBuf *gb, uint16_t line_1based);

uint8_t  gb_ensure_visible(GapBuf *gb, uint16_t text_rows, uint16_t cols);

uint8_t  gb_insert_char(GapBuf *gb, char ch);
uint8_t  gb_insert_tab(GapBuf *gb, uint8_t literal_tab);
uint8_t  gb_split_line(GapBuf *gb);
uint8_t  gb_split_line_indent(GapBuf *gb);
uint8_t  gb_backspace(GapBuf *gb);
uint8_t  gb_delete_char(GapBuf *gb);

void     gb_reset_cut_chain(GapBuf *gb);
uint8_t  gb_copy_line(GapBuf *gb);
uint8_t  gb_cut_line(GapBuf *gb);
uint8_t  gb_paste(GapBuf *gb);

uint8_t  gb_search_forward(GapBuf *gb, const char *needle, uint16_t needle_len,
                           uint8_t include_cursor, uint8_t allow_wrap,
                           uint8_t *wrapped_out);
uint8_t  gb_replace_at_cursor(GapBuf *gb, uint16_t old_len,
                              const char *repl, uint16_t repl_len);

uint32_t gb_copy_range(const GapBuf *gb, uint32_t off, char *dst, uint32_t len);
uint32_t gb_insert_chunk(GapBuf *gb, const char *src, uint32_t len,
                         uint8_t *pending_cr, uint16_t *lines_added);

/* -------------------------------------------------------------------------
 * Terminal Engine API (term.c)
 * ------------------------------------------------------------------------- */
void     term_state_init(TermState *ts);
void     term_set_writer(TermState *ts, NanoWriteFn fn, void *ctx);
void     term_set_reader(TermState *ts, NanoGetcFn fn, void *ctx);
void     term_set_size(TermState *ts, uint16_t rows, uint16_t cols,
                       uint8_t source);

int      term_init(TermState *ts);
void     term_exit(TermState *ts);
uint8_t  term_detect_size(TermState *ts);
uint8_t  term_consume_resize_flag(void);

/* Buffered VT100 output primitives */
void     term_flush(TermState *ts);
void     term_putc(TermState *ts, char ch);
void     term_putn(TermState *ts, const char *s, uint16_t len);
void     term_puts(TermState *ts, const char *s);
void     term_put_u32(TermState *ts, uint32_t val);
void     term_put_dec_pad(TermState *ts, uint16_t val, uint8_t width);
void     term_move(TermState *ts, uint16_t row_0, uint16_t col_0);
void     term_clear_screen(TermState *ts);
void     term_clear_eol(TermState *ts);
void     term_reverse_on(TermState *ts);
void     term_reverse_off(TermState *ts);
void     term_cursor_hide(TermState *ts);
void     term_cursor_show(TermState *ts);

/* Input & pure testable decoders */
uint16_t term_read_key(TermState *ts);
uint16_t term_read_key_nonblock(TermState *ts);
uint8_t  term_parse_cpr_stream(NanoGetcFn getc_fn, void *ctx,
                               uint16_t *rows_out, uint16_t *cols_out,
                               uint8_t *pb_out, uint8_t *pb_len_out,
                               uint8_t pb_cap);
uint16_t term_decode_key_stream(NanoGetcFn getc_fn, void *ctx);

/* -------------------------------------------------------------------------
 * View / UI Renderer API (view.c)
 * ------------------------------------------------------------------------- */
void     view_init(EditorState *ed);
void     view_set_message(EditorState *ed, const char *msg);
void     view_clear_message(EditorState *ed);
void     view_refresh(EditorState *ed);
void     view_full_redraw(EditorState *ed);
void     view_draw_status(EditorState *ed);
void     view_draw_help(EditorState *ed);
void     view_center_cursor(EditorState *ed);
void     view_show_help(EditorState *ed);

/* Interactive status-row prompts (view.c) */
uint8_t  view_prompt_line(EditorState *ed, const char *label,
                          const char *default_val, char *out_buf,
                          uint16_t max_len, uint8_t digits_only,
                          uint8_t prefill);
uint8_t  view_prompt_yn(EditorState *ed, const char *prompt);
uint8_t  view_prompt_replace_confirm(EditorState *ed);

/* -------------------------------------------------------------------------
 * POSIX File I/O API (file_io.c)
 * ------------------------------------------------------------------------- */
uint8_t  file_load(EditorState *ed, const char *path);
uint8_t  file_insert(EditorState *ed, const char *path);
uint8_t  file_save(EditorState *ed, const char *path);

#endif /* FUZIX_NANO_H */
