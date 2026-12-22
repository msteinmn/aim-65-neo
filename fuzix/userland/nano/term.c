/*
 * term.c — POSIX termios raw mode, dynamic size probe (ESC[6n CPR +
 * TIOCGWINSZ + LINES/COLUMNS + 24x80 fallback), CSI/SS3/Meta escape parser,
 * and 1024-byte buffered VT100 output for FUZIX nano.
 */
#if defined(__linux__) && !defined(_DEFAULT_SOURCE)
#define _DEFAULT_SOURCE
#endif

#include "nano.h"

#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <termios.h>
#include <time.h>
#include <unistd.h>

#if !defined(__CALYPSI__)
#include <sys/select.h>
#endif

#define CPR_TIMEOUT_MS      300U
#define ESC_TIMEOUT_MS      50U

static TermState              *g_active_term = NULL;
static struct termios          g_orig_termios;
static struct termios          g_raw_block_termios;
static struct termios          g_raw_poll_termios;
static uint8_t                 g_poll_mode = 0U;
static volatile sig_atomic_t   g_resize_pending = 0;

/* -------------------------------------------------------------------------
 * Helpers: clamping, pushback queue, low-level write
 * ------------------------------------------------------------------------- */

static uint16_t clamp_u16(uint16_t v, uint16_t lo, uint16_t hi)
{
    if (v < lo) {
        return lo;
    }
    if (v > hi) {
        return hi;
    }
    return v;
}

static void pb_push(TermState *ts, uint8_t b)
{
    uint8_t idx;
    if (ts->pb_count >= (uint8_t)NANO_PUSHBACK_CAP) {
        return;
    }
    idx = (uint8_t)((ts->pb_head + ts->pb_count) % (uint8_t)NANO_PUSHBACK_CAP);
    ts->pb_buf[idx] = b;
    ts->pb_count++;
}

static int pb_pop(TermState *ts)
{
    uint8_t b;
    if (ts->pb_count == 0U) {
        return -1;
    }
    b = ts->pb_buf[ts->pb_head];
    ts->pb_head = (uint8_t)((ts->pb_head + 1U) % (uint8_t)NANO_PUSHBACK_CAP);
    ts->pb_count--;
    return (int)b;
}

static void raw_write_all(const char *buf, uint16_t len)
{
    uint16_t done = 0U;
    while (done < len) {
        ssize_t w = write(STDOUT_FILENO, buf + done, (size_t)(len - done));
        if (w > 0) {
            done = (uint16_t)(done + (uint16_t)w);
        } else if (w < 0 && errno == EINTR) {
            continue;
        } else {
            break;
        }
    }
}

static void set_poll_mode(TermState *ts, uint8_t want_poll)
{
    if (!ts->raw_active || g_poll_mode == want_poll) {
        return;
    }
    if (want_poll) {
        tcsetattr(STDIN_FILENO, TCSANOW, &g_raw_poll_termios);
    } else {
        tcsetattr(STDIN_FILENO, TCSANOW, &g_raw_block_termios);
    }
    g_poll_mode = want_poll;
}

/* -------------------------------------------------------------------------
 * Buffered VT100 output primitives
 * ------------------------------------------------------------------------- */

void term_state_init(TermState *ts)
{
    memset(ts, 0, sizeof(*ts));
    term_set_size(ts, NANO_DEFAULT_ROWS, NANO_DEFAULT_COLS, 4U);
}

void term_set_writer(TermState *ts, NanoWriteFn fn, void *ctx)
{
    ts->write_fn = fn;
    ts->write_ctx = ctx;
}

void term_set_reader(TermState *ts, NanoGetcFn fn, void *ctx)
{
    ts->getc_fn = fn;
    ts->getc_ctx = ctx;
}

void term_set_size(TermState *ts, uint16_t rows, uint16_t cols, uint8_t source)
{
    ts->rows = clamp_u16(rows, NANO_MIN_ROWS, NANO_MAX_ROWS);
    ts->cols = clamp_u16(cols, NANO_MIN_COLS, NANO_MAX_COLS);
    ts->text_rows = (uint16_t)(ts->rows - 3U);
    ts->size_source = source;
}

void term_flush(TermState *ts)
{
    if (ts->out_len == 0U) {
        return;
    }
    if (ts->write_fn) {
        ts->write_fn(ts->out_buf, ts->out_len, ts->write_ctx);
    } else {
        raw_write_all(ts->out_buf, ts->out_len);
    }
    ts->out_len = 0U;
}

void term_putc(TermState *ts, char ch)
{
    if (ts->out_len >= (uint16_t)NANO_OUTBUF_CAP) {
        term_flush(ts);
    }
    ts->out_buf[ts->out_len++] = ch;
}

void term_putn(TermState *ts, const char *s, uint16_t len)
{
    while (len > 0U) {
        uint16_t space = (uint16_t)(NANO_OUTBUF_CAP - ts->out_len);
        uint16_t chunk;
        if (space == 0U) {
            term_flush(ts);
            space = (uint16_t)NANO_OUTBUF_CAP;
        }
        chunk = (len < space) ? len : space;
        memcpy(ts->out_buf + ts->out_len, s, (size_t)chunk);
        ts->out_len = (uint16_t)(ts->out_len + chunk);
        s += chunk;
        len = (uint16_t)(len - chunk);
    }
}

void term_puts(TermState *ts, const char *s)
{
    uint16_t len = 0U;
    while (s[len] != '\0') {
        len++;
    }
    if (len > 0U) {
        term_putn(ts, s, len);
    }
}

void term_put_u32(TermState *ts, uint32_t val)
{
    char tmp[12];
    uint8_t n = 0U;

    if (val == 0UL) {
        term_putc(ts, '0');
        return;
    }
    while (val > 0UL && n < (uint8_t)sizeof(tmp)) {
        tmp[n++] = (char)('0' + (val % 10UL));
        val /= 10UL;
    }
    while (n > 0U) {
        term_putc(ts, tmp[--n]);
    }
}

void term_put_dec_pad(TermState *ts, uint16_t val, uint8_t width)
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
    while (n < width) {
        term_putc(ts, '0');
        width--;
    }
    while (n > 0U) {
        term_putc(ts, tmp[--n]);
    }
}

void term_move(TermState *ts, uint16_t row_0, uint16_t col_0)
{
    term_putn(ts, "\x1b[", 2U);
    term_put_u32(ts, (uint32_t)row_0 + 1UL);
    term_putc(ts, ';');
    term_put_u32(ts, (uint32_t)col_0 + 1UL);
    term_putc(ts, 'H');
}

void term_clear_screen(TermState *ts)
{
    term_putn(ts, "\x1b[2J", 4U);
}

void term_clear_eol(TermState *ts)
{
    term_putn(ts, "\x1b[K", 3U);
}

void term_reverse_on(TermState *ts)
{
    term_putn(ts, "\x1b[7m", 4U);
}

void term_reverse_off(TermState *ts)
{
    term_putn(ts, "\x1b[0m", 4U);
}

void term_cursor_hide(TermState *ts)
{
    term_putn(ts, "\x1b[?25l", 6U);
}

void term_cursor_show(TermState *ts)
{
    term_putn(ts, "\x1b[?25h", 6U);
}

/* -------------------------------------------------------------------------
 * Signal & atexit cleanup
 * ------------------------------------------------------------------------- */

static void term_atexit_cleanup(void)
{
    if (g_active_term != NULL && g_active_term->raw_active) {
        term_exit(g_active_term);
    }
}

static void term_fatal_sig(int sig)
{
    (void)sig;
    if (g_active_term != NULL && g_active_term->raw_active) {
        term_exit(g_active_term);
    }
    _exit(1);
}

#ifdef SIGWINCH
static void term_sigwinch(int sig)
{
    (void)sig;
    g_resize_pending = 1;
}
#endif

uint8_t term_consume_resize_flag(void)
{
    if (g_resize_pending) {
        g_resize_pending = 0;
        return 1U;
    }
    return 0U;
}

int term_init(TermState *ts)
{
    struct termios raw;

    term_state_init(ts);

    if (!isatty(STDIN_FILENO) || !isatty(STDOUT_FILENO)) {
        return -1;
    }
    if (tcgetattr(STDIN_FILENO, &g_orig_termios) < 0) {
        return -1;
    }

    raw = g_orig_termios;
#ifdef BRKINT
    raw.c_iflag &= (tcflag_t)~BRKINT;
#endif
#ifdef ICRNL
    raw.c_iflag &= (tcflag_t)~ICRNL;
#endif
#ifdef INPCK
    raw.c_iflag &= (tcflag_t)~INPCK;
#endif
#ifdef ISTRIP
    raw.c_iflag &= (tcflag_t)~ISTRIP;
#endif
#ifdef IXON
    raw.c_iflag &= (tcflag_t)~IXON;
#endif
#ifdef OPOST
    raw.c_oflag &= (tcflag_t)~OPOST;
#endif
#ifdef ECHO
    raw.c_lflag &= (tcflag_t)~ECHO;
#endif
#ifdef ICANON
    raw.c_lflag &= (tcflag_t)~ICANON;
#endif
#ifdef ISIG
    raw.c_lflag &= (tcflag_t)~ISIG;
#endif
#ifdef IEXTEN
    raw.c_lflag &= (tcflag_t)~IEXTEN;
#endif

    raw.c_cc[VMIN] = 1;
    raw.c_cc[VTIME] = 0;
    g_raw_block_termios = raw;

    g_raw_poll_termios = raw;
    g_raw_poll_termios.c_cc[VMIN] = 0;
    g_raw_poll_termios.c_cc[VTIME] = 1;

    if (tcsetattr(STDIN_FILENO, TCSANOW, &g_raw_block_termios) < 0) {
        return -1;
    }

    ts->raw_active = 1U;
    g_poll_mode = 0U;
    g_active_term = ts;

    atexit(term_atexit_cleanup);
    signal(SIGTERM, term_fatal_sig);
    signal(SIGHUP, term_fatal_sig);
#ifdef SIGWINCH
    signal(SIGWINCH, term_sigwinch);
#endif

    term_detect_size(ts);
    return 0;
}

void term_exit(TermState *ts)
{
    if (ts == NULL) {
        return;
    }
    if (ts->raw_active) {
        term_putn(ts, "\x1b[r", 3U); /* Reset VT100 scroll region */
        term_reverse_off(ts);
        term_cursor_show(ts);
        term_move(ts, (uint16_t)(ts->rows - 1U), 0U);
        term_putn(ts, "\r\n", 2U);
        term_flush(ts);

        tcsetattr(STDIN_FILENO, TCSANOW, &g_orig_termios);
        ts->raw_active = 0U;
        g_poll_mode = 0U;
        if (g_active_term == ts) {
            g_active_term = NULL;
        }
    }
}

/* -------------------------------------------------------------------------
 * Timed / blocking stdin reader (pushback-aware, FUZIX + POSIX portable)
 * ------------------------------------------------------------------------- */

static int term_stdin_getc(void *ctx, uint16_t timeout_ms)
{
    TermState *ts = (TermState *)ctx;
    unsigned char ch = 0U;
    int pb;

    pb = pb_pop(ts);
    if (pb >= 0) {
        return pb;
    }

    if (timeout_ms == 0U) {
        /* Blocking read */
        set_poll_mode(ts, 0U);
        for (;;) {
            ssize_t n = read(STDIN_FILENO, &ch, 1U);
            if (n == 1) {
                return (int)ch;
            }
            if (n < 0 && errno == EINTR) {
                if (g_resize_pending) {
                    return -1;
                }
                continue;
            }
            return -1;
        }
    }

#if !defined(__CALYPSI__)
    /* Host POSIX: exact millisecond timeout via select() */
    {
        fd_set rfds;
        struct timeval tv;
        int rc;

        FD_ZERO(&rfds);
        FD_SET(STDIN_FILENO, &rfds);
        tv.tv_sec = (time_t)(timeout_ms / 1000U);
        tv.tv_usec = (suseconds_t)((uint32_t)(timeout_ms % 1000U) * 1000UL);
        rc = select(STDIN_FILENO + 1, &rfds, NULL, NULL, &tv);
        if (rc > 0) {
            ssize_t n = read(STDIN_FILENO, &ch, 1U);
            if (n == 1) {
                return (int)ch;
            }
        }
        return -1;
    }
#else
    /*
     * FUZIX (no select/poll; VMIN=0 returns immediately when queue is empty).
     * Retry up to timeout_ms iterations with a brief spin (~4400 cycles/iter:
     * ~150-200 ms on 8 MHz 65C816 for 250 ms budget) and a 1-second wall-clock
     * guard in case VTIME blocks on future kernels.
     */
    {
        time_t t0 = time(NULL);
        uint16_t tries;
        volatile uint16_t spin;

        set_poll_mode(ts, 1U);
        for (tries = 0U; tries < timeout_ms; tries++) {
            ssize_t n = read(STDIN_FILENO, &ch, 1U);
            if (n == 1) {
                set_poll_mode(ts, 0U);
                return (int)ch;
            }
            if (n < 0 && errno != EAGAIN && errno != EINTR) {
                break;
            }
            if ((tries & 15U) == 15U) {
                if (time(NULL) != t0) {
                    break;
                }
            }
            for (spin = 0U; spin < 140U; spin++) {
                /* brief yield for serial / NEO-MUX reply */
            }
        }
        set_poll_mode(ts, 0U);
        return -1;
    }
#endif
}

/* -------------------------------------------------------------------------
 * Pure testable ANSI CPR parser (ESC [ <rows> ; <cols> R)
 * ------------------------------------------------------------------------- */

uint8_t term_parse_cpr_stream(NanoGetcFn getc_fn, void *ctx,
                              uint16_t *rows_out, uint16_t *cols_out,
                              uint8_t *pb_out, uint8_t *pb_len_out,
                              uint8_t pb_cap)
{
    uint8_t pb_len = 0U;
    uint8_t guard;

    if (pb_len_out) {
        *pb_len_out = 0U;
    }

    for (guard = 0U; guard < 32U; guard++) {
        int c = getc_fn(ctx, CPR_TIMEOUT_MS);
        int c2;
        uint32_t r = 0UL;
        uint32_t col = 0UL;
        uint8_t got_r = 0U;
        uint8_t got_c = 0U;

        if (c < 0) {
            break;
        }
        if (c != 0x1B) {
            /* Type-ahead byte typed before CPR reply arrived */
            if (pb_out && pb_len < pb_cap) {
                pb_out[pb_len++] = (uint8_t)c;
            }
            continue;
        }

        c2 = getc_fn(ctx, CPR_TIMEOUT_MS);
        if (c2 != '[') {
            if (pb_out && pb_len < pb_cap) {
                pb_out[pb_len++] = 0x1BU;
            }
            if (c2 >= 0 && pb_out && pb_len < pb_cap) {
                pb_out[pb_len++] = (uint8_t)c2;
            }
            continue;
        }

        /* Read decimal rows until ';' */
        for (;;) {
            int d = getc_fn(ctx, CPR_TIMEOUT_MS);
            if (d >= '0' && d <= '9') {
                if (r < 9999UL) {
                    r = r * 10UL + (uint32_t)(d - '0');
                }
                got_r = 1U;
            } else if (d == ';' && got_r) {
                break;
            } else {
                got_r = 0U;
                break;
            }
        }
        if (!got_r) {
            continue;
        }

        /* Read decimal cols until 'R' */
        for (;;) {
            int d = getc_fn(ctx, CPR_TIMEOUT_MS);
            if (d >= '0' && d <= '9') {
                if (col < 9999UL) {
                    col = col * 10UL + (uint32_t)(d - '0');
                }
                got_c = 1U;
            } else if (d == 'R' && got_c) {
                if (rows_out) {
                    *rows_out = (uint16_t)r;
                }
                if (cols_out) {
                    *cols_out = (uint16_t)col;
                }
                if (pb_len_out) {
                    *pb_len_out = pb_len;
                }
                return 1U;
            } else {
                break;
            }
        }
    }

    if (pb_len_out) {
        *pb_len_out = pb_len;
    }
    return 0U;
}

/* -------------------------------------------------------------------------
 * Dynamic terminal size detection (CPR -> TIOCGWINSZ -> ENV -> 24x80)
 * ------------------------------------------------------------------------- */

uint8_t term_detect_size(TermState *ts)
{
    uint16_t r = 0U;
    uint16_t c = 0U;
    uint8_t pb_tmp[NANO_PUSHBACK_CAP];
    uint8_t pb_n = 0U;
    uint8_t i;

    /* 1. Primary: ANSI Cursor Position Report (ESC 7, ESC[999;999H, ESC[6n) */
    if (ts->raw_active) {
        term_flush(ts);
        raw_write_all("\x1b" "7\x1b[999;999H\x1b[6n", 16U);
        if (term_parse_cpr_stream(term_stdin_getc, ts, &r, &c,
                                  pb_tmp, &pb_n, (uint8_t)sizeof(pb_tmp))) {
            raw_write_all("\x1b" "8", 2U);
            for (i = 0U; i < pb_n; i++) {
                pb_push(ts, pb_tmp[i]);
            }
            if (r > 0U && c > 0U) {
                term_set_size(ts, r, c, 1U);
                return 1U;
            }
        } else {
            raw_write_all("\x1b" "8", 2U);
            for (i = 0U; i < pb_n; i++) {
                pb_push(ts, pb_tmp[i]);
            }
        }
    }

    /* 2. Fallback 1: TIOCGWINSZ ioctl */
#ifdef TIOCGWINSZ
    {
        struct winsize ws;
        memset(&ws, 0, sizeof(ws));
        if (ioctl(STDOUT_FILENO, TIOCGWINSZ, &ws) == 0 &&
            ws.ws_row > 0 && ws.ws_col > 0) {
            term_set_size(ts, (uint16_t)ws.ws_row, (uint16_t)ws.ws_col, 2U);
            return 2U;
        }
    }
#endif

    /* 3. Fallback 2: $LINES and $COLUMNS environment variables */
    {
        const char *el = getenv("LINES");
        const char *ec = getenv("COLUMNS");
        int er = (el != NULL) ? atoi(el) : 0;
        int ecol = (ec != NULL) ? atoi(ec) : 0;
        if (er > 0 && ecol > 0) {
            term_set_size(ts, (uint16_t)er, (uint16_t)ecol, 3U);
            return 3U;
        }
    }

    /* 4. Fallback 3: Safe 24x80 default (matches standalone RP2040 LCD) */
    term_set_size(ts, NANO_DEFAULT_ROWS, NANO_DEFAULT_COLS, 4U);
    return 4U;
}

/* -------------------------------------------------------------------------
 * Pure testable CSI / SS3 / Meta escape-sequence key decoder
 * ------------------------------------------------------------------------- */

uint16_t term_decode_key_stream(NanoGetcFn getc_fn, void *ctx)
{
    int c;
    int c2;

    c = getc_fn(ctx, 0U);
    if (c < 0) {
        return KEY_NONE;
    }
    if (c != 0x1B) {
        return (uint16_t)(c & 0xFF);
    }

    /* Wait briefly for escape sequence continuation; bare ESC if timeout */
    c2 = getc_fn(ctx, ESC_TIMEOUT_MS);
    if (c2 < 0) {
        return KEY_ESC;
    }

    /* CSI sequence: ESC [ ... <final 0x40..0x7E> */
    if (c2 == '[') {
        uint16_t p1 = 0U;
        uint8_t has_p1 = 0U;
        uint8_t has_semi = 0U;
        int fin = -1;
        uint8_t count;

        for (count = 0U; count < 16U; count++) {
            int b = getc_fn(ctx, ESC_TIMEOUT_MS);
            if (b < 0) {
                return KEY_NONE;
            }
            if (b >= '0' && b <= '9') {
                if (!has_semi) {
                    p1 = (uint16_t)(p1 * 10U + (uint16_t)(b - '0'));
                    has_p1 = 1U;
                }
                continue;
            }
            if (b == ';') {
                has_semi = 1U;
                continue;
            }
            if (b >= 0x40 && b <= 0x7E) {
                fin = b;
                break;
            }
        }

        if (fin == '~' && has_p1) {
            switch (p1) {
                case 1U: case 7U: return KEY_HOME;
                case 3U:          return KEY_DEL;
                case 4U: case 8U: return KEY_END;
                case 5U:          return KEY_PGUP;
                case 6U:          return KEY_PGDN;
                default:          return KEY_NONE;
            }
        }
        switch (fin) {
            case 'A': return KEY_UP;
            case 'B': return KEY_DOWN;
            case 'C': return KEY_RIGHT;
            case 'D': return KEY_LEFT;
            case 'H': return KEY_HOME;
            case 'F': return KEY_END;
            default:  return KEY_NONE;
        }
    }

    /* SS3 sequence: ESC O <A/B/C/D/H/F> */
    if (c2 == 'O') {
        int c3 = getc_fn(ctx, ESC_TIMEOUT_MS);
        switch (c3) {
            case 'A': return KEY_UP;
            case 'B': return KEY_DOWN;
            case 'C': return KEY_RIGHT;
            case 'D': return KEY_LEFT;
            case 'H': return KEY_HOME;
            case 'F': return KEY_END;
            default:  return KEY_NONE;
        }
    }

    /* Meta / Alt keybindings */
    switch (c2) {
        case '6':           return KEY_META_6;
        case 'g': case 'G': return KEY_META_G;
        case '<':           return KEY_META_LT;
        case '>':           return KEY_META_GT;
        case 'w': case 'W': return KEY_META_W;
        case 'i': case 'I': return KEY_META_I;
        case 'd': case 'D': return KEY_META_D;
        case 0x1B:          return KEY_ESC;
        default:            return KEY_NONE;
    }
}

/* Non-blocking single-byte probe for draining pasted input before redraw */
static int term_stdin_getc_nowait(void *ctx, uint16_t timeout_ms)
{
    TermState *ts = (TermState *)ctx;
    unsigned char ch = 0U;
    int pb;

    if (timeout_ms != 0U) {
        return term_stdin_getc(ctx, timeout_ms);
    }
    pb = pb_pop(ts);
    if (pb >= 0) {
        return pb;
    }

#if !defined(__CALYPSI__)
    {
        fd_set rfds;
        struct timeval tv;
        FD_ZERO(&rfds);
        FD_SET(STDIN_FILENO, &rfds);
        tv.tv_sec = 0;
        tv.tv_usec = 0;
        if (select(STDIN_FILENO + 1, &rfds, NULL, NULL, &tv) > 0) {
            if (read(STDIN_FILENO, &ch, 1U) == 1) {
                return (int)ch;
            }
        }
        return -1;
    }
#else
    set_poll_mode(ts, 1U);
    {
        ssize_t n = read(STDIN_FILENO, &ch, 1U);
        set_poll_mode(ts, 0U);
        if (n == 1) {
            return (int)ch;
        }
    }
    return -1;
#endif
}

uint16_t term_read_key(TermState *ts)
{
    if (ts->getc_fn != NULL) {
        return term_decode_key_stream(ts->getc_fn, ts->getc_ctx);
    }
    return term_decode_key_stream(term_stdin_getc, ts);
}

uint16_t term_read_key_nonblock(TermState *ts)
{
    if (ts->getc_fn != NULL) {
        return term_decode_key_stream(ts->getc_fn, ts->getc_ctx);
    }
    return term_decode_key_stream(term_stdin_getc_nowait, ts);
}
