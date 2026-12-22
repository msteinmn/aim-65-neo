/*
 * gapbuf.c — Bank-paged contiguous-logical gap-buffer text engine for FUZIX nano.
 *
 * Backing memory is addressed as an array of 32 KiB pages (pages[idx >> 15] +
 * (idx & 0x7FFF)). This eliminates the 65C816 64 KiB single-object limit and
 * allows non-contiguous FUZIX MB81 extra RAM banks (e.g. 8 banks = 16 pages =
 * 512 KiB) to behave as one flat editable buffer.
 *
 * Invariants maintained after every public call:
 *   1. 0 <= gap_start <= gap_end <= cap
 *   2. Logical length = gap_start + (cap - gap_end)
 *   3. Cursor logical offset == gap_start
 *   4. line_count == 1 + (number of '\n' bytes in logical text)
 *   5. cur_line_off == start of cur_row (0 or byte right after a '\n')
 *   6. cur_col == (uint16_t)(gap_start - cur_line_off), never past '\n'
 *   7. top_off == logical byte offset of top_row
 */
#include "nano.h"
#include <string.h>

#define GB_MOVE_CHUNK 16384UL

/* -------------------------------------------------------------------------
 * Paged raw-buffer primitives (every pointer offset is strictly 0..32767)
 * ------------------------------------------------------------------------- */

static char gb_raw_get(const GapBuf *gb, uint32_t raw_idx)
{
    return gb->pages[raw_idx >> GB_PAGE_SHIFT][(uint16_t)(raw_idx & GB_PAGE_MASK)];
}

static void gb_raw_set(GapBuf *gb, uint32_t raw_idx, char ch)
{
    gb->pages[raw_idx >> GB_PAGE_SHIFT][(uint16_t)(raw_idx & GB_PAGE_MASK)] = ch;
}

/* Move n bytes within the paged backing store (overlap-safe across banks). */
static void gb_raw_move(GapBuf *gb, uint32_t dst_raw, uint32_t src_raw, uint32_t n)
{
    if (n == 0UL || dst_raw == src_raw) {
        return;
    }
    if (dst_raw < src_raw) {
        while (n > 0UL) {
            uint16_t doff = (uint16_t)(dst_raw & GB_PAGE_MASK);
            uint16_t soff = (uint16_t)(src_raw & GB_PAGE_MASK);
            uint32_t drem = GB_PAGE_SIZE - (uint32_t)doff;
            uint32_t srem = GB_PAGE_SIZE - (uint32_t)soff;
            uint32_t chunk = n;

            if (drem < chunk) {
                chunk = drem;
            }
            if (srem < chunk) {
                chunk = srem;
            }
            if (chunk > GB_MOVE_CHUNK) {
                chunk = GB_MOVE_CHUNK;
            }
            memmove(gb->pages[dst_raw >> GB_PAGE_SHIFT] + doff,
                    gb->pages[src_raw >> GB_PAGE_SHIFT] + soff,
                    (size_t)chunk);
            dst_raw += chunk;
            src_raw += chunk;
            n -= chunk;
        }
    } else {
        dst_raw += n;
        src_raw += n;
        while (n > 0UL) {
            uint16_t dend = (uint16_t)(dst_raw & GB_PAGE_MASK);
            uint16_t send = (uint16_t)(src_raw & GB_PAGE_MASK);
            uint32_t drem = (dend == 0U) ? GB_PAGE_SIZE : (uint32_t)dend;
            uint32_t srem = (send == 0U) ? GB_PAGE_SIZE : (uint32_t)send;
            uint32_t chunk = n;

            if (drem < chunk) {
                chunk = drem;
            }
            if (srem < chunk) {
                chunk = srem;
            }
            if (chunk > GB_MOVE_CHUNK) {
                chunk = GB_MOVE_CHUNK;
            }
            dst_raw -= chunk;
            src_raw -= chunk;
            memmove(gb->pages[dst_raw >> GB_PAGE_SHIFT] + (uint16_t)(dst_raw & GB_PAGE_MASK),
                    gb->pages[src_raw >> GB_PAGE_SHIFT] + (uint16_t)(src_raw & GB_PAGE_MASK),
                    (size_t)chunk);
            n -= chunk;
        }
    }
}

/* Copy n bytes from paged backing store into a contiguous Bank-0 buffer. */
static void gb_raw_copy_out(const GapBuf *gb, uint32_t src_raw, char *dst, uint32_t n)
{
    while (n > 0UL) {
        uint16_t soff = (uint16_t)(src_raw & GB_PAGE_MASK);
        uint32_t srem = GB_PAGE_SIZE - (uint32_t)soff;
        uint32_t chunk = (n < srem) ? n : srem;
        if (chunk > GB_MOVE_CHUNK) {
            chunk = GB_MOVE_CHUNK;
        }
        memcpy(dst, gb->pages[src_raw >> GB_PAGE_SHIFT] + soff, (size_t)chunk);
        dst += chunk;
        src_raw += chunk;
        n -= chunk;
    }
}

/* Copy n bytes from a contiguous Bank-0 buffer into the paged backing store. */
static void gb_raw_copy_in(GapBuf *gb, uint32_t dst_raw, const char *src, uint32_t n)
{
    while (n > 0UL) {
        uint16_t doff = (uint16_t)(dst_raw & GB_PAGE_MASK);
        uint32_t drem = GB_PAGE_SIZE - (uint32_t)doff;
        uint32_t chunk = (n < drem) ? n : drem;
        if (chunk > GB_MOVE_CHUNK) {
            chunk = GB_MOVE_CHUNK;
        }
        memcpy(gb->pages[dst_raw >> GB_PAGE_SHIFT] + doff, src, (size_t)chunk);
        src += chunk;
        dst_raw += chunk;
        n -= chunk;
    }
}

/* Move the gap so that gap_start == pos (0 <= pos <= gb_len(gb)). */
static void gb_move_gap(GapBuf *gb, uint32_t pos)
{
    uint32_t delta;
    uint32_t len = gb_len(gb);

    if (pos > len) {
        pos = len;
    }
    if (pos == gb->gap_start) {
        return;
    }
    if (pos < gb->gap_start) {
        delta = gb->gap_start - pos;
        gb_raw_move(gb, gb->gap_end - delta, pos, delta);
        gb->gap_start = pos;
        gb->gap_end -= delta;
    } else {
        delta = pos - gb->gap_start;
        gb_raw_move(gb, gb->gap_start, gb->gap_end, delta);
        gb->gap_start += delta;
        gb->gap_end += delta;
    }
}

/* Recompute cur_row, cur_line_off, cur_col, pref_col from gap_start (page-fast). */
static void gb_sync_cursor_coords(GapBuf *gb)
{
    uint32_t pos = 0UL;
    uint16_t row = 0U;
    uint32_t line_start = 0UL;

    while (pos < gb->gap_start) {
        const char *pg = gb->pages[pos >> GB_PAGE_SHIFT];
        uint32_t rem = gb->gap_start - pos;
        uint16_t cnt = (rem > GB_PAGE_SIZE) ? (uint16_t)GB_PAGE_SIZE : (uint16_t)rem;
        uint16_t i;

        for (i = 0U; i < cnt; i++) {
            if (pg[i] == '\n') {
                row++;
                line_start = pos + (uint32_t)i + 1UL;
            }
        }
        pos += (uint32_t)cnt;
    }

    gb->cur_row = row;
    gb->cur_line_off = line_start;
    gb->cur_col = (uint16_t)(gb->gap_start - line_start);
    gb->pref_col = gb_cur_visual_col(gb);
}

/* Recompute top_off for top_row (clamping top_row if lines were deleted). */
static void gb_sync_top_off(GapBuf *gb)
{
    uint32_t pos = 0UL;
    uint32_t len = gb_len(gb);
    uint16_t r = 0U;

    if (gb->top_row >= gb->line_count) {
        gb->top_row = (gb->line_count > 0U) ? (uint16_t)(gb->line_count - 1U) : 0U;
    }
    while (r < gb->top_row && pos < len) {
        if (gb_char_at(gb, pos) == '\n') {
            r++;
        }
        pos++;
    }
    gb->top_row = r;
    gb->top_off = pos;
}

/* -------------------------------------------------------------------------
 * Lifecycle & inspection
 * ------------------------------------------------------------------------- */

void gb_init_pages(GapBuf *gb, char *const *pages, uint8_t num_pages,
                   uint32_t cap)
{
    uint8_t i;
    uint32_t max_cap;

    memset(gb, 0, sizeof(*gb));
    if (num_pages > (uint8_t)NANO_MAX_PAGES) {
        num_pages = (uint8_t)NANO_MAX_PAGES;
    }
    for (i = 0U; i < num_pages; i++) {
        gb->pages[i] = pages[i];
    }
    gb->num_pages = num_pages;
    max_cap = (uint32_t)num_pages * GB_PAGE_SIZE;
    if (cap > max_cap) {
        cap = max_cap;
    }
    gb->cap = cap;
    gb->gap_start = 0UL;
    gb->gap_end = cap;
    gb->line_count = 1U;
    gb->tab_width = (uint8_t)NANO_TAB_WIDTH;
}

void gb_init(GapBuf *gb, char *backing, uint32_t cap)
{
    char *pages[NANO_MAX_PAGES];
    uint8_t n = 0U;
    uint32_t off = 0UL;

    while (off < cap && n < (uint8_t)NANO_MAX_PAGES) {
        pages[n++] = backing + off;
        off += GB_PAGE_SIZE;
    }
    gb_init_pages(gb, pages, n, cap);
}

void gb_clear(GapBuf *gb)
{
    gb->gap_start = 0UL;
    gb->gap_end = gb->cap;
    gb->line_count = 1U;
    gb->cur_row = 0U;
    gb->cur_col = 0U;
    gb->pref_col = 0U;
    gb->cur_line_off = 0UL;
    gb->top_off = 0UL;
    gb->top_row = 0U;
    gb->col_offset = 0U;
    gb->dirty = 0U;
    gb->crlf_source = 0U;
    gb->truncated = 0U;
    gb->binary_stripped = 0U;
    gb->cut_chain = 0U;
}

uint32_t gb_len(const GapBuf *gb)
{
    return gb->gap_start + (gb->cap - gb->gap_end);
}

uint32_t gb_free_bytes(const GapBuf *gb)
{
    return gb->gap_end - gb->gap_start;
}

char gb_char_at(const GapBuf *gb, uint32_t pos)
{
    uint32_t raw = (pos < gb->gap_start) ? pos : (gb->gap_end + (pos - gb->gap_start));
    return gb_raw_get(gb, raw);
}

uint32_t gb_copy_range(const GapBuf *gb, uint32_t off, char *dst, uint32_t len)
{
    uint32_t total = gb_len(gb);
    uint32_t copied = 0UL;
    uint32_t first;
    uint32_t second;

    if (off >= total || len == 0UL) {
        return 0UL;
    }
    if (len > total - off) {
        len = total - off;
    }
    if (off < gb->gap_start) {
        first = gb->gap_start - off;
        if (first > len) {
            first = len;
        }
        gb_raw_copy_out(gb, off, dst, first);
        copied += first;
        dst += first;
        off += first;
        len -= first;
    }
    if (len > 0UL) {
        second = off - gb->gap_start;
        gb_raw_copy_out(gb, gb->gap_end + second, dst, len);
        copied += len;
    }
    return copied;
}

/* -------------------------------------------------------------------------
 * Streaming load helpers
 * ------------------------------------------------------------------------- */

static uint8_t gb_load_push_byte(GapBuf *gb, char ch)
{
    if (gb->gap_start >= gb->gap_end) {
        gb->truncated = 1U;
        return 0U;
    }
    gb_raw_set(gb, gb->gap_start, ch);
    gb->gap_start++;
    if (ch == '\n') {
        if (gb->line_count < 65535U) {
            gb->line_count++;
        }
    }
    return 1U;
}

uint32_t gb_load_chunk(GapBuf *gb, const char *src, uint32_t len,
                       uint8_t *pending_cr)
{
    uint32_t i;
    uint32_t written = 0UL;

    for (i = 0UL; i < len; i++) {
        unsigned char c = (unsigned char)src[i];

        if (*pending_cr) {
            *pending_cr = 0U;
            if (c == '\n') {
                gb->crlf_source = 1U;
                if (!gb_load_push_byte(gb, '\n')) {
                    break;
                }
                written++;
                continue;
            }
            if (!gb_load_push_byte(gb, '\n')) {
                break;
            }
            written++;
        }

        if (c == '\0') {
            gb->binary_stripped = 1U;
            continue;
        }
        if (c == '\r') {
            *pending_cr = 1U;
            continue;
        }
        if (!gb_load_push_byte(gb, (char)c)) {
            break;
        }
        written++;
    }
    return written;
}

void gb_load_finish(GapBuf *gb, uint8_t *pending_cr)
{
    if (*pending_cr) {
        *pending_cr = 0U;
        gb_load_push_byte(gb, '\n');
    }
    gb_move_gap(gb, 0UL);
    gb->cur_row = 0U;
    gb->cur_col = 0U;
    gb->pref_col = 0U;
    gb->cur_line_off = 0UL;
    gb->top_row = 0U;
    gb->top_off = 0UL;
    gb->col_offset = 0U;
    gb->dirty = 0U;
    gb->cut_chain = 0U;
}

/* -------------------------------------------------------------------------
 * Line & visual-column queries
 * ------------------------------------------------------------------------- */

uint32_t gb_line_len_from(const GapBuf *gb, uint32_t line_off)
{
    uint32_t total = gb_len(gb);
    uint32_t p = line_off;

    while (p < total && gb_char_at(gb, p) != '\n') {
        p++;
    }
    return p - line_off;
}

uint32_t gb_cur_line_len(const GapBuf *gb)
{
    return gb_line_len_from(gb, gb->cur_line_off);
}

uint32_t gb_next_line_off(const GapBuf *gb, uint32_t line_off,
                          uint8_t *has_next)
{
    uint32_t total = gb_len(gb);
    uint32_t p = line_off;

    while (p < total) {
        uint32_t raw;
        uint32_t seg_rem;
        uint16_t poff;
        uint32_t page_rem;
        uint16_t cnt;
        uint16_t i;
        const char *pg;

        if (p < gb->gap_start) {
            raw = p;
            seg_rem = gb->gap_start - p;
        } else {
            raw = gb->gap_end + (p - gb->gap_start);
            seg_rem = total - p;
        }
        poff = (uint16_t)(raw & GB_PAGE_MASK);
        page_rem = GB_PAGE_SIZE - (uint32_t)poff;
        cnt = (uint16_t)((seg_rem < page_rem) ? seg_rem : page_rem);
        pg = gb->pages[raw >> GB_PAGE_SHIFT] + poff;

        for (i = 0U; i < cnt; i++) {
            if (pg[i] == '\n') {
                if (has_next) {
                    *has_next = 1U;
                }
                return p + (uint32_t)i + 1UL;
            }
        }
        p += (uint32_t)cnt;
    }
    if (has_next) {
        *has_next = 0U;
    }
    return line_off;
}

uint32_t gb_prev_line_off(const GapBuf *gb, uint32_t line_off)
{
    uint32_t p;

    if (line_off == 0UL) {
        return 0UL;
    }
    p = line_off - 1UL;
    while (p > 0UL && gb_char_at(gb, p - 1UL) != '\n') {
        p--;
    }
    return p;
}

uint16_t gb_visual_col(const GapBuf *gb, uint32_t line_off, uint16_t byte_col)
{
    uint16_t vcol = 0U;
    uint16_t i;
    uint16_t tw = gb->tab_width ? (uint16_t)gb->tab_width : (uint16_t)NANO_TAB_WIDTH;

    for (i = 0U; i < byte_col; i++) {
        char c = gb_char_at(gb, line_off + (uint32_t)i);
        if (c == '\t') {
            vcol = (uint16_t)(vcol + (tw - (vcol % tw)));
        } else if ((unsigned char)c < 0x20U || (unsigned char)c == 0x7FU) {
            vcol = (uint16_t)(vcol + 2U);
        } else {
            vcol++;
        }
    }
    return vcol;
}

uint16_t gb_cur_visual_col(const GapBuf *gb)
{
    return gb_visual_col(gb, gb->cur_line_off, gb->cur_col);
}

uint16_t gb_byte_col_for_visual(const GapBuf *gb, uint32_t line_off,
                                uint32_t line_len, uint16_t target_vcol)
{
    uint16_t vcol = 0U;
    uint32_t i;
    uint16_t tw = gb->tab_width ? (uint16_t)gb->tab_width : (uint16_t)NANO_TAB_WIDTH;

    for (i = 0UL; i < line_len && i < 65535UL; i++) {
        uint16_t adv;
        char c;

        if (vcol >= target_vcol) {
            return (uint16_t)i;
        }
        c = gb_char_at(gb, line_off + i);
        if (c == '\t') {
            adv = (uint16_t)(tw - (vcol % tw));
        } else if ((unsigned char)c < 0x20U || (unsigned char)c == 0x7FU) {
            adv = 2U;
        } else {
            adv = 1U;
        }
        if ((uint16_t)(vcol + adv) > target_vcol) {
            return (uint16_t)i;
        }
        vcol = (uint16_t)(vcol + adv);
    }
    return (line_len > 65535UL) ? 65535U : (uint16_t)line_len;
}

/* -------------------------------------------------------------------------
 * Cursor movement
 * ------------------------------------------------------------------------- */

uint8_t gb_move_left(GapBuf *gb)
{
    gb->cut_chain = 0U;
    if (gb->gap_start == 0UL) {
        return REDRAW_NONE;
    }
    if (gb->cur_col > 0U) {
        gb_move_gap(gb, gb->gap_start - 1UL);
        gb->cur_col--;
    } else {
        uint32_t prev_off = gb_prev_line_off(gb, gb->cur_line_off);
        gb_move_gap(gb, gb->gap_start - 1UL);
        gb->cur_row--;
        gb->cur_line_off = prev_off;
        gb->cur_col = (uint16_t)(gb->gap_start - prev_off);
    }
    gb->pref_col = gb_cur_visual_col(gb);
    return REDRAW_NAV;
}

uint8_t gb_move_right(GapBuf *gb)
{
    uint32_t total = gb_len(gb);
    char ch;

    gb->cut_chain = 0U;
    if (gb->gap_start >= total) {
        return REDRAW_NONE;
    }
    ch = gb_char_at(gb, gb->gap_start);
    gb_move_gap(gb, gb->gap_start + 1UL);
    if (ch == '\n') {
        gb->cur_row++;
        gb->cur_line_off = gb->gap_start;
        gb->cur_col = 0U;
    } else {
        gb->cur_col++;
    }
    gb->pref_col = gb_cur_visual_col(gb);
    return REDRAW_NAV;
}

uint8_t gb_move_up(GapBuf *gb)
{
    uint32_t prev_off;
    uint32_t prev_len;
    uint16_t bcol;

    gb->cut_chain = 0U;
    if (gb->cur_row == 0U) {
        return REDRAW_NONE;
    }
    prev_off = gb_prev_line_off(gb, gb->cur_line_off);
    prev_len = (gb->cur_line_off - 1UL) - prev_off;
    bcol = gb_byte_col_for_visual(gb, prev_off, prev_len, gb->pref_col);

    gb_move_gap(gb, prev_off + (uint32_t)bcol);
    gb->cur_row--;
    gb->cur_line_off = prev_off;
    gb->cur_col = bcol;
    return REDRAW_NAV;
}

uint8_t gb_move_down(GapBuf *gb)
{
    uint8_t has_next = 0U;
    uint32_t next_off;
    uint32_t next_len;
    uint16_t bcol;

    gb->cut_chain = 0U;
    if (gb->cur_row + 1U >= gb->line_count) {
        return REDRAW_NONE;
    }
    next_off = gb_next_line_off(gb, gb->cur_line_off, &has_next);
    if (!has_next) {
        return REDRAW_NONE;
    }
    next_len = gb_line_len_from(gb, next_off);
    bcol = gb_byte_col_for_visual(gb, next_off, next_len, gb->pref_col);

    gb_move_gap(gb, next_off + (uint32_t)bcol);
    gb->cur_row++;
    gb->cur_line_off = next_off;
    gb->cur_col = bcol;
    return REDRAW_NAV;
}

uint8_t gb_move_bol(GapBuf *gb)
{
    gb->cut_chain = 0U;
    if (gb->cur_col == 0U) {
        gb->pref_col = 0U;
        return REDRAW_NONE;
    }
    gb_move_gap(gb, gb->cur_line_off);
    gb->cur_col = 0U;
    gb->pref_col = 0U;
    return REDRAW_NAV;
}

uint8_t gb_move_eol(GapBuf *gb)
{
    uint32_t llen;

    gb->cut_chain = 0U;
    llen = gb_cur_line_len(gb);
    if (llen > 65535UL) {
        llen = 65535UL;
    }
    if (gb->cur_col == (uint16_t)llen) {
        gb->pref_col = gb_cur_visual_col(gb);
        return REDRAW_NONE;
    }
    gb_move_gap(gb, gb->cur_line_off + llen);
    gb->cur_col = (uint16_t)llen;
    gb->pref_col = gb_cur_visual_col(gb);
    return REDRAW_NAV;
}

uint8_t gb_page_up(GapBuf *gb, uint16_t page_rows)
{
    uint16_t steps;
    uint32_t off;
    uint32_t llen;
    uint16_t bcol;

    gb->cut_chain = 0U;
    if (gb->cur_row == 0U || page_rows == 0U) {
        return REDRAW_NONE;
    }
    steps = (gb->cur_row > page_rows) ? page_rows : gb->cur_row;
    off = gb->cur_line_off;
    while (steps > 0U) {
        off = gb_prev_line_off(gb, off);
        gb->cur_row--;
        steps--;
    }
    llen = gb_line_len_from(gb, off);
    bcol = gb_byte_col_for_visual(gb, off, llen, gb->pref_col);
    gb_move_gap(gb, off + (uint32_t)bcol);
    gb->cur_line_off = off;
    gb->cur_col = bcol;
    return REDRAW_NAV;
}

uint8_t gb_page_down(GapBuf *gb, uint16_t page_rows)
{
    uint16_t max_steps;
    uint16_t steps;
    uint32_t off;
    uint32_t llen;
    uint16_t bcol;
    uint8_t has_next = 0U;

    gb->cut_chain = 0U;
    if (gb->cur_row + 1U >= gb->line_count || page_rows == 0U) {
        return REDRAW_NONE;
    }
    max_steps = (uint16_t)(gb->line_count - 1U - gb->cur_row);
    steps = (max_steps > page_rows) ? page_rows : max_steps;
    off = gb->cur_line_off;
    while (steps > 0U) {
        off = gb_next_line_off(gb, off, &has_next);
        if (!has_next) {
            break;
        }
        gb->cur_row++;
        steps--;
    }
    llen = gb_line_len_from(gb, off);
    bcol = gb_byte_col_for_visual(gb, off, llen, gb->pref_col);
    gb_move_gap(gb, off + (uint32_t)bcol);
    gb->cur_line_off = off;
    gb->cur_col = bcol;
    return REDRAW_NAV;
}

uint8_t gb_move_bof(GapBuf *gb)
{
    gb->cut_chain = 0U;
    if (gb->gap_start == 0UL) {
        return REDRAW_NONE;
    }
    gb_move_gap(gb, 0UL);
    gb->cur_row = 0U;
    gb->cur_line_off = 0UL;
    gb->cur_col = 0U;
    gb->pref_col = 0U;
    return REDRAW_NAV;
}

uint8_t gb_move_eof(GapBuf *gb)
{
    uint32_t total = gb_len(gb);

    gb->cut_chain = 0U;
    if (gb->gap_start == total) {
        return REDRAW_NONE;
    }
    gb_move_gap(gb, total);
    gb_sync_cursor_coords(gb);
    return REDRAW_NAV;
}

uint8_t gb_goto_line(GapBuf *gb, uint16_t line_1based)
{
    uint16_t target;
    uint32_t off;
    uint8_t has_next = 0U;

    gb->cut_chain = 0U;
    if (line_1based <= 1U) {
        target = 0U;
    } else if (line_1based > gb->line_count) {
        target = (uint16_t)(gb->line_count - 1U);
    } else {
        target = (uint16_t)(line_1based - 1U);
    }

    off = gb->cur_line_off;
    while (gb->cur_row < target) {
        off = gb_next_line_off(gb, off, &has_next);
        if (!has_next) {
            break;
        }
        gb->cur_row++;
    }
    while (gb->cur_row > target) {
        off = gb_prev_line_off(gb, off);
        gb->cur_row--;
    }

    gb_move_gap(gb, off);
    gb->cur_line_off = off;
    gb->cur_col = 0U;
    gb->pref_col = 0U;
    return REDRAW_NAV;
}

/* -------------------------------------------------------------------------
 * Viewport visibility (vertical top_row/top_off + horizontal col_offset)
 * ------------------------------------------------------------------------- */

uint8_t gb_ensure_visible(GapBuf *gb, uint16_t text_rows, uint16_t cols)
{
    uint8_t scrolled = 0U;
    uint16_t vcol;
    uint16_t step;

    if (text_rows == 0U) {
        text_rows = 1U;
    }
    if (cols == 0U) {
        cols = NANO_DEFAULT_COLS;
    }

    if (gb->cur_row < gb->top_row) {
        gb->top_row = gb->cur_row;
        gb->top_off = gb->cur_line_off;
        scrolled = 1U;
    } else if (gb->cur_row >= (uint16_t)(gb->top_row + text_rows)) {
        uint16_t new_top = (uint16_t)(gb->cur_row - text_rows + 1U);
        uint32_t off = gb->top_off;
        uint8_t has_next = 0U;

        while (gb->top_row < new_top) {
            off = gb_next_line_off(gb, off, &has_next);
            if (!has_next) {
                break;
            }
            gb->top_row++;
        }
        gb->top_off = off;
        scrolled = 1U;
    }

    vcol = gb_cur_visual_col(gb);
    step = (uint16_t)(cols / 4U);
    if (step < 8U) {
        step = (cols > 2U) ? (uint16_t)(cols / 2U) : 1U;
    }

    if (vcol < gb->col_offset) {
        if (vcol == 0U) {
            gb->col_offset = 0U;
        } else {
            gb->col_offset = (uint16_t)((vcol / step) * step);
        }
        scrolled = 1U;
    } else if (vcol >= (uint16_t)(gb->col_offset + cols)) {
        uint16_t needed = (uint16_t)(vcol - cols + 1U);
        gb->col_offset = (uint16_t)(((needed + step - 1U) / step) * step);
        scrolled = 1U;
    }

    return scrolled;
}

/* -------------------------------------------------------------------------
 * Editing operations
 * ------------------------------------------------------------------------- */

uint8_t gb_insert_char(GapBuf *gb, char ch)
{
    gb->cut_chain = 0U;
    if (gb->gap_start >= gb->gap_end) {
        return REDRAW_NONE;
    }
    if (ch == '\n') {
        return gb_split_line(gb);
    }
    gb_raw_set(gb, gb->gap_start, ch);
    gb->gap_start++;
    gb->cur_col++;
    gb->pref_col = gb_cur_visual_col(gb);
    gb->dirty = 1U;
    return REDRAW_LINE;
}

uint8_t gb_insert_tab(GapBuf *gb, uint8_t literal_tab)
{
    uint16_t vcol;
    uint16_t tw;
    uint16_t spaces;
    uint16_t i;

    gb->cut_chain = 0U;
    if (literal_tab) {
        return gb_insert_char(gb, '\t');
    }
    tw = gb->tab_width ? (uint16_t)gb->tab_width : (uint16_t)NANO_TAB_WIDTH;
    vcol = gb_cur_visual_col(gb);
    spaces = (uint16_t)(tw - (vcol % tw));
    if (gb_free_bytes(gb) < (uint32_t)spaces) {
        return REDRAW_NONE;
    }
    for (i = 0U; i < spaces; i++) {
        gb_raw_set(gb, gb->gap_start, ' ');
        gb->gap_start++;
        gb->cur_col++;
    }
    gb->pref_col = gb_cur_visual_col(gb);
    gb->dirty = 1U;
    return REDRAW_LINE;
}

uint8_t gb_split_line(GapBuf *gb)
{
    gb->cut_chain = 0U;
    if (gb->gap_start >= gb->gap_end || gb->line_count == 65535U) {
        return REDRAW_NONE;
    }
    gb_raw_set(gb, gb->gap_start, '\n');
    gb->gap_start++;
    gb->line_count++;
    gb->cur_row++;
    gb->cur_line_off = gb->gap_start;
    gb->cur_col = 0U;
    gb->pref_col = 0U;
    gb->dirty = 1U;
    return REDRAW_FROM_CUR;
}

uint8_t gb_split_line_indent(GapBuf *gb)
{
    char indent[64];
    uint16_t ilen = 0U;
    uint16_t i;
    uint8_t mode;

    while (ilen < gb->cur_col && ilen < (uint16_t)sizeof(indent)) {
        char c = gb_char_at(gb, gb->cur_line_off + (uint32_t)ilen);
        if (c == ' ' || c == '\t') {
            indent[ilen++] = c;
        } else {
            break;
        }
    }

    mode = gb_split_line(gb);
    if (mode == REDRAW_NONE || ilen == 0U) {
        return mode;
    }
    if (gb_free_bytes(gb) < (uint32_t)ilen) {
        ilen = (uint16_t)gb_free_bytes(gb);
    }
    for (i = 0U; i < ilen; i++) {
        gb_raw_set(gb, gb->gap_start, indent[i]);
        gb->gap_start++;
        gb->cur_col++;
    }
    gb->pref_col = gb_cur_visual_col(gb);
    return REDRAW_FROM_CUR;
}

uint8_t gb_backspace(GapBuf *gb)
{
    char removed;

    gb->cut_chain = 0U;
    if (gb->gap_start == 0UL) {
        return REDRAW_NONE;
    }
    removed = gb_raw_get(gb, gb->gap_start - 1UL);
    gb->gap_start--;
    gb->dirty = 1U;

    if (removed == '\n') {
        uint32_t prev_off = gb_prev_line_off(gb, gb->cur_line_off);
        gb->line_count--;
        gb->cur_row--;
        gb->cur_line_off = prev_off;
        gb->cur_col = (uint16_t)(gb->gap_start - prev_off);
        gb->pref_col = gb_cur_visual_col(gb);
        if (gb->cur_row < gb->top_row) {
            gb->top_row = gb->cur_row;
            gb->top_off = gb->cur_line_off;
            return REDRAW_FULL;
        }
        return REDRAW_FROM_CUR;
    }

    gb->cur_col--;
    gb->pref_col = gb_cur_visual_col(gb);
    return REDRAW_LINE;
}

uint8_t gb_delete_char(GapBuf *gb)
{
    char removed;

    gb->cut_chain = 0U;
    if (gb->gap_end >= gb->cap) {
        return REDRAW_NONE;
    }
    removed = gb_raw_get(gb, gb->gap_end);
    gb->gap_end++;
    gb->dirty = 1U;

    if (removed == '\n') {
        gb->line_count--;
        return REDRAW_FROM_CUR;
    }
    return REDRAW_LINE;
}

/* -------------------------------------------------------------------------
 * Cut (^K), Copy (M-6), Paste (^U)
 * ------------------------------------------------------------------------- */

void gb_reset_cut_chain(GapBuf *gb)
{
    gb->cut_chain = 0U;
}

static void gb_store_line_in_cut(GapBuf *gb, uint32_t line_off,
                                 uint32_t line_len, uint8_t append)
{
    uint16_t avail;
    uint16_t to_copy;

    if (!append) {
        gb->cut_len = 0U;
        gb->cut_truncated = 0U;
    }
    if (gb->cut_len >= (uint16_t)(NANO_CUT_CAP - 1U)) {
        gb->cut_truncated = 1U;
        return;
    }
    avail = (uint16_t)(NANO_CUT_CAP - 1U - gb->cut_len);
    if (line_len > (uint32_t)avail) {
        to_copy = avail;
        gb->cut_truncated = 1U;
    } else {
        to_copy = (uint16_t)line_len;
    }
    if (to_copy > 0U) {
        gb_copy_range(gb, line_off, gb->cut_buf + gb->cut_len, (uint32_t)to_copy);
        gb->cut_len = (uint16_t)(gb->cut_len + to_copy);
    }
    gb->cut_buf[gb->cut_len++] = '\n';
}

uint8_t gb_copy_line(GapBuf *gb)
{
    uint32_t llen = gb_cur_line_len(gb);

    gb->cut_chain = 0U;
    gb_store_line_in_cut(gb, gb->cur_line_off, llen, 0U);
    return REDRAW_NAV;
}

uint8_t gb_cut_line(GapBuf *gb)
{
    uint32_t llen = gb_cur_line_len(gb);
    uint32_t total = gb_len(gb);
    uint8_t has_nl = (gb->cur_line_off + llen < total) ? 1U : 0U;

    gb_store_line_in_cut(gb, gb->cur_line_off, llen, gb->cut_chain);
    gb->cut_chain = 1U;

    gb_move_gap(gb, gb->cur_line_off);
    gb->cur_col = 0U;
    gb->pref_col = 0U;

    if (llen == 0UL && !has_nl) {
        return REDRAW_NAV;
    }

    gb->gap_end += llen;
    if (has_nl) {
        gb->gap_end++;
        gb->line_count--;
    }
    gb->dirty = 1U;
    if (gb->top_row >= gb->line_count) {
        gb_sync_top_off(gb);
    }
    return REDRAW_FROM_CUR;
}

uint8_t gb_paste(GapBuf *gb)
{
    uint16_t insert_len;
    uint32_t llen;
    uint32_t total;
    uint16_t added_lines = 0U;
    uint16_t i;
    uint8_t empty_eof_line;

    gb->cut_chain = 0U;
    if (gb->cut_len == 0U) {
        return REDRAW_NONE;
    }

    gb_move_gap(gb, gb->cur_line_off);
    gb->cur_col = 0U;

    llen = gb_cur_line_len(gb);
    total = gb_len(gb);
    empty_eof_line = (llen == 0UL && gb->cur_line_off == total) ? 1U : 0U;

    insert_len = gb->cut_len;
    if (empty_eof_line && insert_len > 0U && gb->cut_buf[insert_len - 1U] == '\n') {
        insert_len--;
    }

    if (insert_len == 0U) {
        return REDRAW_NONE;
    }
    if (gb_free_bytes(gb) < (uint32_t)insert_len) {
        return REDRAW_NONE;
    }

    for (i = 0U; i < insert_len; i++) {
        if (gb->cut_buf[i] == '\n') {
            added_lines++;
        }
    }
    if ((uint32_t)gb->line_count + (uint32_t)added_lines > 65535UL) {
        return REDRAW_NONE;
    }

    gb_raw_copy_in(gb, gb->gap_start, gb->cut_buf, (uint32_t)insert_len);
    gb->gap_start += (uint32_t)insert_len;
    gb->line_count = (uint16_t)(gb->line_count + added_lines);
    gb->dirty = 1U;

    gb_sync_cursor_coords(gb);
    return REDRAW_FROM_CUR;
}

/* -------------------------------------------------------------------------
 * Search (^W) and Replace (^\)
 * ------------------------------------------------------------------------- */

static uint8_t gb_match_at(const GapBuf *gb, uint32_t pos,
                           const char *needle, uint16_t needle_len)
{
    uint16_t i;
    for (i = 0U; i < needle_len; i++) {
        if (gb_char_at(gb, pos + (uint32_t)i) != needle[i]) {
            return 0U;
        }
    }
    return 1U;
}

uint8_t gb_search_forward(GapBuf *gb, const char *needle, uint16_t needle_len,
                          uint8_t include_cursor, uint8_t allow_wrap,
                          uint8_t *wrapped_out)
{
    uint32_t total = gb_len(gb);
    uint32_t start;
    uint32_t max_pos;
    uint32_t pos;

    gb->cut_chain = 0U;
    if (wrapped_out) {
        *wrapped_out = 0U;
    }
    if (needle_len == 0U || (uint32_t)needle_len > total) {
        return 0U;
    }

    max_pos = total - (uint32_t)needle_len;
    start = include_cursor ? gb->gap_start : (gb->gap_start + 1UL);

    if (start <= max_pos) {
        for (pos = start; pos <= max_pos; pos++) {
            if (gb_match_at(gb, pos, needle, needle_len)) {
                gb_move_gap(gb, pos);
                gb_sync_cursor_coords(gb);
                return 1U;
            }
        }
    }

    if (allow_wrap && start > 0UL) {
        uint32_t limit = (start - 1UL < max_pos) ? (start - 1UL) : max_pos;
        for (pos = 0UL; pos <= limit; pos++) {
            if (gb_match_at(gb, pos, needle, needle_len)) {
                if (wrapped_out) {
                    *wrapped_out = 1U;
                }
                gb_move_gap(gb, pos);
                gb_sync_cursor_coords(gb);
                return 1U;
            }
        }
    }

    return 0U;
}

uint8_t gb_replace_at_cursor(GapBuf *gb, uint16_t old_len,
                             const char *repl, uint16_t repl_len)
{
    uint32_t avail_after = gb->cap - gb->gap_end;
    uint16_t i;
    uint16_t removed_nl = 0U;
    uint16_t added_nl = 0U;

    gb->cut_chain = 0U;
    if ((uint32_t)old_len > avail_after) {
        return 0U;
    }
    if (gb_free_bytes(gb) + (uint32_t)old_len < (uint32_t)repl_len) {
        return 0U;
    }

    for (i = 0U; i < old_len; i++) {
        if (gb_raw_get(gb, gb->gap_end + (uint32_t)i) == '\n') {
            removed_nl++;
        }
    }
    for (i = 0U; i < repl_len; i++) {
        if (repl[i] == '\n') {
            added_nl++;
        }
    }
    if ((uint32_t)gb->line_count - (uint32_t)removed_nl + (uint32_t)added_nl > 65535UL) {
        return 0U;
    }

    gb->gap_end += (uint32_t)old_len;
    if (repl_len > 0U) {
        gb_raw_copy_in(gb, gb->gap_start, repl, (uint32_t)repl_len);
        gb->gap_start += (uint32_t)repl_len;
    }
    gb->line_count = (uint16_t)(gb->line_count - removed_nl + added_nl);
    gb->dirty = 1U;
    gb_sync_cursor_coords(gb);
    return 1U;
}

/* -------------------------------------------------------------------------
 * Streaming insert at cursor (used by ^R Read File)
 * ------------------------------------------------------------------------- */

static uint8_t gb_ins_push_byte(GapBuf *gb, char ch, uint16_t *lines_added)
{
    if (gb->gap_start >= gb->gap_end) {
        gb->truncated = 1U;
        return 0U;
    }
    if (ch == '\n' && gb->line_count == 65535U) {
        gb->truncated = 1U;
        return 0U;
    }
    gb_raw_set(gb, gb->gap_start, ch);
    gb->gap_start++;
    gb->dirty = 1U;
    if (ch == '\n') {
        gb->line_count++;
        gb->cur_row++;
        gb->cur_line_off = gb->gap_start;
        gb->cur_col = 0U;
        if (lines_added) {
            (*lines_added)++;
        }
    } else {
        gb->cur_col++;
    }
    return 1U;
}

uint32_t gb_insert_chunk(GapBuf *gb, const char *src, uint32_t len,
                         uint8_t *pending_cr, uint16_t *lines_added)
{
    uint32_t i;
    uint32_t written = 0UL;

    gb->cut_chain = 0U;
    if (src == NULL && len == 0UL) {
        if (*pending_cr) {
            *pending_cr = 0U;
            if (gb_ins_push_byte(gb, '\n', lines_added)) {
                written++;
            }
        }
        gb->pref_col = gb_cur_visual_col(gb);
        return written;
    }

    for (i = 0UL; i < len; i++) {
        unsigned char c = (unsigned char)src[i];

        if (*pending_cr) {
            *pending_cr = 0U;
            if (c == '\n') {
                gb->crlf_source = 1U;
                if (!gb_ins_push_byte(gb, '\n', lines_added)) {
                    break;
                }
                written++;
                continue;
            }
            if (!gb_ins_push_byte(gb, '\n', lines_added)) {
                break;
            }
            written++;
        }

        if (c == '\0') {
            gb->binary_stripped = 1U;
            continue;
        }
        if (c == '\r') {
            *pending_cr = 1U;
            continue;
        }
        if (!gb_ins_push_byte(gb, (char)c, lines_added)) {
            break;
        }
        written++;
    }
    gb->pref_col = gb_cur_visual_col(gb);
    return written;
}
