/*
 * main.c — FUZIX /bin/nano entry point, CLI parsing, and complete key dispatch.
 */
#include "nano.h"

#include <stdlib.h>
#include <string.h>
#include <unistd.h>

static char       *g_text_buf = NULL;
static EditorState g_ed;

#if defined(__CALYPSI__)
/* Matches struct neo_mb_info written at base_bank:$0000 by neo_exec_load_extra() */
typedef struct {
    uint16_t magic;
    uint8_t  total_banks;
    uint8_t  code_banks;
    uint8_t  ram_banks;
    uint8_t  flags;
    uint16_t reloc_cached;
    uint8_t  phys_bank[16];
    uint8_t  pad[4];
} NeoMbInfo;

static char *g_mb_pages[NANO_MAX_PAGES];

static uint8_t init_multibank_buffer(GapBuf *gb)
{
    uint32_t base_addr = ((uint32_t)(uintptr_t)&g_ed) & 0x00FF0000UL;
    const volatile NeoMbInfo *mb = (const volatile NeoMbInfo *)(uintptr_t)base_addr;
    uint8_t cb;
    uint8_t rb;
    uint8_t i;
    uint8_t num_pages = 0U;

    if (mb->magic != 0x424DU) {
        return 0U;
    }
    cb = mb->code_banks;
    rb = mb->ram_banks;
    if (cb == 0U || rb == 0U ||
        (uint16_t)cb + (uint16_t)rb > (uint16_t)mb->total_banks ||
        mb->total_banks > 16U) {
        return 0U;
    }
    for (i = 0U; i < rb && (uint16_t)num_pages + 2U <= (uint16_t)NANO_MAX_PAGES; i++) {
        uint8_t pb = mb->phys_bank[cb + i];
        uint32_t baddr;
        if (pb == 0U) {
            break;
        }
        baddr = ((uint32_t)pb) << 16;
        g_mb_pages[num_pages++] = (char *)(uintptr_t)(baddr | 0x0000UL);
        g_mb_pages[num_pages++] = (char *)(uintptr_t)(baddr | 0x8000UL);
    }
    if (num_pages == 0U) {
        return 0U;
    }
    gb_init_pages(gb, g_mb_pages, num_pages, (uint32_t)num_pages * (uint32_t)GB_PAGE_SIZE);
    return 1U;
}
#endif

/*
 * Allocate the largest gap buffer that still leaves >= 2 KiB of heap/stack
 * headroom in a single-bank FUZIX 0x5243 process.
 */
static char *alloc_text_buffer(uint32_t *cap_out)
{
    static const uint32_t candidates[] = {
        (uint32_t)NANO_BUF_CAP,
        20480UL,
        16384UL,
        12288UL,
        10240UL,
        8192UL,
        4096UL
    };
    uint32_t prev_tried = 0UL;
    uint8_t i;

    for (i = 0U; i < (uint8_t)(sizeof(candidates) / sizeof(candidates[0])); i++) {
        uint32_t cap = candidates[i];
        char *buf;
        void *guard;

        if (cap > (uint32_t)NANO_BUF_CAP || cap == prev_tried) {
            continue;
        }
        prev_tried = cap;
        buf = (char *)malloc((size_t)cap);
        if (buf == NULL) {
            continue;
        }
        guard = malloc(2048U);
        if (guard != NULL) {
            free(guard);
            *cap_out = cap;
            return buf;
        }
        free(buf);
    }
    *cap_out = 0UL;
    return NULL;
}

static void fmt_replaced_msg(EditorState *ed, uint16_t count)
{
    char msg[40];
    char digits[8];
    uint8_t n = 0U;
    uint16_t pos = 0U;
    static const char p1[] = "[ Replaced ";
    static const char p2[] = " occurrence(s) ]";
    const char *s;

    for (s = p1; *s != '\0'; s++) {
        msg[pos++] = *s;
    }
    if (count == 0U) {
        digits[n++] = '0';
    } else {
        while (count > 0U && n < (uint8_t)sizeof(digits)) {
            digits[n++] = (char)('0' + (count % 10U));
            count = (uint16_t)(count / 10U);
        }
    }
    while (n > 0U) {
        msg[pos++] = digits[--n];
    }
    for (s = p2; *s != '\0' && pos < (uint16_t)(sizeof(msg) - 1U); s++) {
        msg[pos++] = *s;
    }
    msg[pos] = '\0';
    view_set_message(ed, msg);
}

/* ^O WriteOut: returns 1 if saved, 0 if cancelled or error */
static uint8_t cmd_write_out(EditorState *ed)
{
    char path[NANO_PATH_MAX];

    if (!view_prompt_line(ed, "File Name to Write", ed->filename,
                          path, (uint16_t)(sizeof(path) - 1U), 0U, 1U)) {
        view_set_message(ed, "[ Cancelled ]");
        return 0U;
    }
    return file_save(ed, path);
}

/* ^R Read File */
static void cmd_read_file(EditorState *ed)
{
    char path[NANO_PATH_MAX];

    if (!view_prompt_line(ed, "File to Insert", NULL,
                          path, (uint16_t)(sizeof(path) - 1U), 0U, 0U) ||
        path[0] == '\0') {
        view_set_message(ed, "[ Cancelled ]");
        ed->redraw_mode = REDRAW_NAV;
        return;
    }
    file_insert(ed, path);
    ed->redraw_mode = REDRAW_FULL;
}

/* ^W Where Is (forward search with wrap-around & remembered default) */
static void cmd_search(EditorState *ed)
{
    GapBuf *gb = &ed->gb;
    char query[NANO_PROMPT_MAX + 1];
    uint16_t qlen;
    uint8_t wrapped = 0U;

    if (!view_prompt_line(ed, "Search", gb->search_len ? gb->search_buf : NULL,
                          query, (uint16_t)NANO_PROMPT_MAX, 0U, 0U)) {
        view_set_message(ed, "[ Cancelled ]");
        ed->redraw_mode = REDRAW_NAV;
        return;
    }
    qlen = (uint16_t)strlen(query);
    if (qlen == 0U) {
        ed->redraw_mode = REDRAW_NAV;
        return;
    }
    memcpy(gb->search_buf, query, (size_t)qlen + 1U);
    gb->search_len = qlen;

    if (gb_search_forward(gb, gb->search_buf, gb->search_len, 0U, 1U, &wrapped)) {
        view_center_cursor(ed);
        if (wrapped) {
            view_set_message(ed, "[ Search Wrapped ]");
        }
    } else {
        view_set_message(ed, "[ Not found ]");
        ed->redraw_mode = REDRAW_NAV;
    }
}

/* M-w Repeat last search immediately */
static void cmd_search_repeat(EditorState *ed)
{
    GapBuf *gb = &ed->gb;
    uint8_t wrapped = 0U;

    if (gb->search_len == 0U) {
        cmd_search(ed);
        return;
    }
    if (gb_search_forward(gb, gb->search_buf, gb->search_len, 0U, 1U, &wrapped)) {
        view_center_cursor(ed);
        if (wrapped) {
            view_set_message(ed, "[ Search Wrapped ]");
        }
    } else {
        view_set_message(ed, "[ Not found ]");
        ed->redraw_mode = REDRAW_NAV;
    }
}

static uint16_t pos_append_str(char *dst, uint16_t pos, uint16_t cap, const char *s)
{
    while (*s != '\0' && pos < cap) {
        dst[pos++] = *s++;
    }
    dst[pos] = '\0';
    return pos;
}

static uint16_t pos_append_u32(char *dst, uint16_t pos, uint16_t cap, uint32_t val)
{
    char tmp[12];
    uint8_t n = 0U;
    if (val == 0UL) {
        tmp[n++] = '0';
    } else {
        while (val > 0UL && n < (uint8_t)sizeof(tmp)) {
            tmp[n++] = (char)('0' + (val % 10UL));
            val /= 10UL;
        }
    }
    while (n > 0U && pos < cap) {
        dst[pos++] = tmp[--n];
    }
    dst[pos] = '\0';
    return pos;
}

/* ^C Cursor & Buffer Position */
static void cmd_cursor_pos(EditorState *ed)
{
    GapBuf *gb = &ed->gb;
    char msg[NANO_MSG_MAX + 1];
    uint16_t p = 0U;
    uint32_t total = gb_len(gb);
    uint32_t pct = (gb->line_count > 0U)
                   ? (((uint32_t)(gb->cur_row + 1U) * 100UL) / (uint32_t)gb->line_count)
                   : 100UL;

    p = pos_append_str(msg, p, (uint16_t)NANO_MSG_MAX, "[ Line ");
    p = pos_append_u32(msg, p, (uint16_t)NANO_MSG_MAX, (uint32_t)gb->cur_row + 1UL);
    p = pos_append_str(msg, p, (uint16_t)NANO_MSG_MAX, "/");
    p = pos_append_u32(msg, p, (uint16_t)NANO_MSG_MAX, (uint32_t)gb->line_count);
    p = pos_append_str(msg, p, (uint16_t)NANO_MSG_MAX, " (");
    p = pos_append_u32(msg, p, (uint16_t)NANO_MSG_MAX, pct);
    p = pos_append_str(msg, p, (uint16_t)NANO_MSG_MAX, "%), Col ");
    p = pos_append_u32(msg, p, (uint16_t)NANO_MSG_MAX, (uint32_t)gb_cur_visual_col(gb) + 1UL);
    p = pos_append_str(msg, p, (uint16_t)NANO_MSG_MAX, ", Byte ");
    p = pos_append_u32(msg, p, (uint16_t)NANO_MSG_MAX, gb->gap_start);
    p = pos_append_str(msg, p, (uint16_t)NANO_MSG_MAX, "/");
    p = pos_append_u32(msg, p, (uint16_t)NANO_MSG_MAX, total);
    p = pos_append_str(msg, p, (uint16_t)NANO_MSG_MAX, " (Cap ");
    p = pos_append_u32(msg, p, (uint16_t)NANO_MSG_MAX, gb->cap / 1024UL);
    pos_append_str(msg, p, (uint16_t)NANO_MSG_MAX, "kB) ]");

    view_set_message(ed, msg);
    ed->redraw_mode = REDRAW_NAV;
}

/* ^\ Search and Replace ([Y]es / [N]o / [A]ll / [Esc] Cancel) */
static void cmd_replace(EditorState *ed)
{
    GapBuf *gb = &ed->gb;
    char query[NANO_PROMPT_MAX + 1];
    char repl[NANO_PROMPT_MAX + 1];
    uint16_t qlen;
    uint16_t rlen;
    uint16_t count = 0U;
    uint8_t replace_all = 0U;
    uint8_t include_cur = 1U;

    if (!view_prompt_line(ed, "Search (to replace)",
                          gb->search_len ? gb->search_buf : NULL,
                          query, (uint16_t)NANO_PROMPT_MAX, 0U, 0U)) {
        view_set_message(ed, "[ Cancelled ]");
        ed->redraw_mode = REDRAW_NAV;
        return;
    }
    qlen = (uint16_t)strlen(query);
    if (qlen == 0U) {
        ed->redraw_mode = REDRAW_NAV;
        return;
    }
    memcpy(gb->search_buf, query, (size_t)qlen + 1U);
    gb->search_len = qlen;

    if (!view_prompt_line(ed, "Replace with", NULL,
                          repl, (uint16_t)NANO_PROMPT_MAX, 0U, 0U)) {
        view_set_message(ed, "[ Cancelled ]");
        ed->redraw_mode = REDRAW_NAV;
        return;
    }
    rlen = (uint16_t)strlen(repl);
    memcpy(gb->replace_buf, repl, (size_t)rlen + 1U);
    gb->replace_len = rlen;

    while (gb_search_forward(gb, gb->search_buf, gb->search_len,
                             include_cur, 0U, NULL)) {
        uint8_t choice;
        if (!replace_all) {
            ed->redraw_mode = REDRAW_FULL;
            view_refresh(ed);
            choice = view_prompt_replace_confirm(ed);
            if (choice == 0U) {
                break;
            }
            if (choice == 'N') {
                include_cur = 0U;
                continue;
            }
            if (choice == 'A') {
                replace_all = 1U;
            }
        }
        if (!gb_replace_at_cursor(gb, gb->search_len, gb->replace_buf, gb->replace_len)) {
            view_set_message(ed, "[ Buffer full during replace ]");
            ed->redraw_mode = REDRAW_FULL;
            return;
        }
        count++;
        /* After replacement, cursor sits right after inserted text -> include_cur = 1 */
        include_cur = 1U;
    }

    fmt_replaced_msg(ed, count);
    ed->redraw_mode = REDRAW_FULL;
}

/* ^_ / M-g Go to line number */
static void cmd_goto_line(EditorState *ed)
{
    char num[8];
    long target;

    if (!view_prompt_line(ed, "Enter line number", NULL,
                          num, 5U, 1U, 0U) || num[0] == '\0') {
        ed->redraw_mode = REDRAW_NAV;
        return;
    }
    target = atol(num);
    if (target < 1L) {
        target = 1L;
    } else if (target > 65535L) {
        target = 65535L;
    }
    gb_goto_line(&ed->gb, (uint16_t)target);
    view_center_cursor(ed);
}

/* ^X Exit (with dirty buffer confirmation) */
static void cmd_exit(EditorState *ed)
{
    uint8_t ans;

    if (!ed->gb.dirty) {
        ed->quit_requested = 1U;
        return;
    }

    ans = view_prompt_yn(ed, "Save modified buffer? (Y/N/^C): ");
    if (ans == 'N') {
        ed->quit_requested = 1U;
    } else if (ans == 'Y') {
        if (cmd_write_out(ed)) {
            ed->quit_requested = 1U;
        } else {
            ed->redraw_mode = REDRAW_FULL;
        }
    } else {
        view_set_message(ed, "[ Cancelled ]");
        ed->redraw_mode = REDRAW_FULL;
    }
}

static void dispatch_key(EditorState *ed, uint16_t key)
{
    GapBuf *gb = &ed->gb;
    uint8_t mode = REDRAW_NONE;

    if (ed->status_msg[0] != '\0') {
        view_clear_message(ed);
        mode = REDRAW_NAV;
    }

    switch (key) {
        case KEY_CTRL_X:
            cmd_exit(ed);
            return;

        case KEY_CTRL_O:
            cmd_write_out(ed);
            ed->redraw_mode = REDRAW_NAV;
            return;

        case KEY_CTRL_R:
            cmd_read_file(ed);
            return;

        case KEY_CTRL_W:
            cmd_search(ed);
            return;

        case KEY_META_W:
            cmd_search_repeat(ed);
            return;

        case KEY_CTRL_C:
            cmd_cursor_pos(ed);
            return;

        case KEY_CTRL_G:
            view_show_help(ed);
            return;

        case KEY_CTRL_BACKSLASH:
            cmd_replace(ed);
            return;

        case KEY_CTRL_UNDERSCORE:
        case KEY_META_G:
            cmd_goto_line(ed);
            return;

        case KEY_CTRL_L:
            term_detect_size(&ed->term);
            ed->redraw_mode = REDRAW_FULL;
            return;

        case KEY_UP:
        case KEY_CTRL_P:
            mode = gb_move_up(gb);
            break;

        case KEY_DOWN:
        case KEY_CTRL_N:
            mode = gb_move_down(gb);
            break;

        case KEY_LEFT:
        case KEY_CTRL_B:
            mode = gb_move_left(gb);
            break;

        case KEY_RIGHT:
        case KEY_CTRL_F:
            mode = gb_move_right(gb);
            break;

        case KEY_CTRL_A:
        case KEY_HOME:
            mode = gb_move_bol(gb);
            break;

        case KEY_CTRL_E:
        case KEY_END:
            mode = gb_move_eol(gb);
            break;

        case KEY_CTRL_Y:
        case KEY_PGUP:
            mode = gb_page_up(gb, ed->term.text_rows);
            break;

        case KEY_CTRL_V:
        case KEY_PGDN:
            mode = gb_page_down(gb, ed->term.text_rows);
            break;

        case KEY_META_LT:
            mode = gb_move_bof(gb);
            break;

        case KEY_META_GT:
            mode = gb_move_eof(gb);
            break;

        case KEY_CR:
        case KEY_LF:
            mode = ed->auto_indent ? gb_split_line_indent(gb) : gb_split_line(gb);
            break;

        case KEY_META_I:
            ed->auto_indent = ed->auto_indent ? 0U : 1U;
            view_set_message(ed, ed->auto_indent ? "[ Auto-indent ON ]" : "[ Auto-indent OFF ]");
            ed->redraw_mode = REDRAW_NAV;
            return;

        case KEY_META_D:
            ed->save_crlf = ed->save_crlf ? 0U : 1U;
            view_set_message(ed, ed->save_crlf ? "[ DOS (CRLF) format ON ]" : "[ Unix (LF) format ]");
            ed->redraw_mode = REDRAW_NAV;
            return;

        case KEY_BS:
        case KEY_DEL_BS:
            mode = gb_backspace(gb);
            break;

        case KEY_CTRL_D:
        case KEY_DEL:
            mode = gb_delete_char(gb);
            break;

        case KEY_TAB:
            mode = gb_insert_tab(gb, ed->literal_tabs);
            break;

        case KEY_CTRL_K:
            mode = gb_cut_line(gb);
            break;

        case KEY_META_6:
            mode = gb_copy_line(gb);
            view_set_message(ed, "[ Copied line ]");
            mode = REDRAW_NAV;
            break;

        case KEY_CTRL_U:
            mode = gb_paste(gb);
            break;

        default:
            if (key >= 0x20U && key <= 0x7EU) {
                mode = gb_insert_char(gb, (char)key);
                if (mode == REDRAW_NONE) {
                    view_set_message(ed, "[ Buffer full ]");
                    mode = REDRAW_NAV;
                }
            }
            break;
    }

    if (mode > ed->redraw_mode) {
        ed->redraw_mode = mode;
    }
}

int main(int argc, char **argv)
{
    uint16_t start_line = 0U;
    const char *file_arg = NULL;
    int i;

    {
        uint8_t have_mb = 0U;
        memset(&g_ed, 0, sizeof(g_ed));
#if defined(__CALYPSI__)
        have_mb = init_multibank_buffer(&g_ed.gb);
#endif
        if (!have_mb) {
            uint32_t buf_cap = 0UL;
            g_text_buf = alloc_text_buffer(&buf_cap);
            if (g_text_buf == NULL) {
                static const char oom[] = "nano: out of memory\n";
                (void)write(STDERR_FILENO, oom, sizeof(oom) - 1U);
                return 1;
            }
            gb_init(&g_ed.gb, g_text_buf, buf_cap);
        }
    }

    for (i = 1; i < argc; i++) {
        if (strcmp(argv[i], "-T") == 0) {
            g_ed.literal_tabs = 1U;
        } else if (strcmp(argv[i], "-i") == 0) {
            g_ed.auto_indent = 1U;
        } else if (strcmp(argv[i], "-D") == 0) {
            g_ed.save_crlf = 1U;
        } else if (argv[i][0] == '+' && argv[i][1] >= '0' && argv[i][1] <= '9') {
            long ln = atol(argv[i] + 1);
            if (ln > 0L) {
                start_line = (ln > 65535L) ? 65535U : (uint16_t)ln;
            }
        } else if (file_arg == NULL) {
            file_arg = argv[i];
        }
    }

    if (file_arg != NULL) {
        file_load(&g_ed, file_arg);
    }
    if (start_line > 1U) {
        gb_goto_line(&g_ed.gb, start_line);
    }

    if (term_init(&g_ed.term) < 0) {
        static const char err[] = "nano: stdin/stdout must be a terminal\n";
        (void)write(STDERR_FILENO, err, sizeof(err) - 1U);
        if (g_text_buf != NULL) { free(g_text_buf); }
        return 1;
    }

    view_init(&g_ed);
    if (start_line > 1U) {
        view_center_cursor(&g_ed);
    }
    term_clear_screen(&g_ed.term);

    while (!g_ed.quit_requested) {
        uint16_t key;
        uint8_t batch = 0U;

        if (term_consume_resize_flag()) {
            term_detect_size(&g_ed.term);
            g_ed.redraw_mode = REDRAW_FULL;
        }
        view_refresh(&g_ed);
        key = term_read_key(&g_ed.term);
        if (key == KEY_NONE) {
            continue;
        }
        dispatch_key(&g_ed, key);

        /*
         * Paste-batching: while additional bytes are already queued in the
         * TTY RX buffer, drain up to 64 keys before redrawing so pasted blocks
         * do not overflow FUZIX's small kernel RX ring.
         */
        while (!g_ed.quit_requested && batch < 64U) {
            uint16_t next_k = term_read_key_nonblock(&g_ed.term);
            if (next_k == KEY_NONE) {
                break;
            }
            dispatch_key(&g_ed, next_k);
            batch++;
        }
    }

    term_exit(&g_ed.term);
    if (g_text_buf != NULL) { free(g_text_buf); }
    return 0;
}
