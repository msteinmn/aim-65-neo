/*
 * file_io.c — POSIX file load, insert (^R), and save (^O) for FUZIX nano.
 *
 * Uses 512-byte I/O chunks matching FUZIX blk512 blocks and avoids stdio/snprintf
 * to keep the single-bank 0x5243 binary compact.
 */
#include "nano.h"

#include <errno.h>
#include <fcntl.h>
#include <string.h>
#include <unistd.h>

#define FILE_IO_CHUNK 512U

static void copy_path(char *dst, uint16_t cap, const char *src)
{
    uint16_t i = 0U;
    if (cap == 0U) {
        return;
    }
    while (src != NULL && src[i] != '\0' && (uint16_t)(i + 1U) < cap) {
        dst[i] = src[i];
        i++;
    }
    dst[i] = '\0';
}

static uint16_t fmt_str(char *dst, uint16_t pos, uint16_t cap, const char *s)
{
    while (*s != '\0' && pos < cap) {
        dst[pos++] = *s++;
    }
    dst[pos] = '\0';
    return pos;
}

static uint16_t fmt_u32(char *dst, uint16_t pos, uint16_t cap, uint32_t val)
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

static int write_all_chunks(int fd, const char *buf, uint32_t len)
{
    uint32_t off = 0UL;

    while (off < len) {
        uint32_t rem = len - off;
        size_t chunk = (rem > (uint32_t)FILE_IO_CHUNK)
                       ? (size_t)FILE_IO_CHUNK : (size_t)rem;
        ssize_t w = write(fd, buf + off, chunk);
        if (w > 0) {
            off += (uint32_t)w;
        } else if (w < 0 && errno == EINTR) {
            continue;
        } else {
            return -1;
        }
    }
    return 0;
}

uint8_t file_load(EditorState *ed, const char *path)
{
    int fd;
    char chunk[FILE_IO_CHUNK];
    uint8_t pending_cr = 0U;
    char msg[NANO_MSG_MAX + 1];
    uint16_t pos = 0U;

    copy_path(ed->filename, (uint16_t)sizeof(ed->filename), path);
    fd = open(path, O_RDONLY);
    if (fd < 0) {
        if (errno == ENOENT) {
            view_set_message(ed, "[ New File ]");
            return 1U;
        }
        pos = fmt_str(msg, pos, (uint16_t)NANO_MSG_MAX, "[ Error opening file: errno ");
        pos = fmt_u32(msg, pos, (uint16_t)NANO_MSG_MAX, (uint32_t)errno);
        fmt_str(msg, pos, (uint16_t)NANO_MSG_MAX, " ]");
        view_set_message(ed, msg);
        return 0U;
    }

    gb_clear(&ed->gb);
    for (;;) {
        ssize_t n = read(fd, chunk, sizeof(chunk));
        if (n > 0) {
            gb_load_chunk(&ed->gb, chunk, (uint32_t)n, &pending_cr);
            if (ed->gb.truncated) {
                break;
            }
        } else if (n == 0) {
            break;
        } else if (errno != EINTR) {
            close(fd);
            gb_load_finish(&ed->gb, &pending_cr);
            view_set_message(ed, "[ Read error ]");
            return 0U;
        }
    }
    close(fd);
    gb_load_finish(&ed->gb, &pending_cr);
    if (ed->gb.crlf_source) {
        ed->save_crlf = 1U;
    }

    if (ed->gb.truncated) {
        view_set_message(ed, "[ Truncated: buffer full ]");
    } else if (ed->gb.binary_stripped) {
        view_set_message(ed, "[ Stripped NUL bytes ]");
    } else {
        uint32_t tot = gb_len(&ed->gb);
        uint32_t lcnt;
        if (tot == 0UL) {
            lcnt = 0UL;
        } else if (gb_char_at(&ed->gb, tot - 1UL) == '\n' && ed->gb.line_count > 1U) {
            lcnt = (uint32_t)(ed->gb.line_count - 1U);
        } else {
            lcnt = (uint32_t)ed->gb.line_count;
        }
        pos = fmt_str(msg, pos, (uint16_t)NANO_MSG_MAX, "[ Read ");
        pos = fmt_u32(msg, pos, (uint16_t)NANO_MSG_MAX, lcnt);
        fmt_str(msg, pos, (uint16_t)NANO_MSG_MAX, " lines ]");
        view_set_message(ed, msg);
    }
    return 1U;
}

uint8_t file_insert(EditorState *ed, const char *path)
{
    int fd;
    char chunk[FILE_IO_CHUNK];
    uint8_t pending_cr = 0U;
    uint16_t lines_added = 0U;
    uint32_t bytes_added = 0UL;
    char msg[NANO_MSG_MAX + 1];
    uint16_t pos = 0U;

    /* If buffer is completely empty, clean, and unnamed, load as active file */
    if (gb_len(&ed->gb) == 0UL && !ed->gb.dirty && ed->filename[0] == '\0') {
        return file_load(ed, path);
    }

    fd = open(path, O_RDONLY);
    if (fd < 0) {
        pos = fmt_str(msg, pos, (uint16_t)NANO_MSG_MAX, "[ Cannot open ");
        pos = fmt_str(msg, pos, (uint16_t)(NANO_MSG_MAX - 16U), path);
        pos = fmt_str(msg, pos, (uint16_t)NANO_MSG_MAX, ": errno ");
        pos = fmt_u32(msg, pos, (uint16_t)NANO_MSG_MAX, (uint32_t)errno);
        fmt_str(msg, pos, (uint16_t)NANO_MSG_MAX, " ]");
        view_set_message(ed, msg);
        return 0U;
    }

    ed->gb.truncated = 0U;
    for (;;) {
        ssize_t n = read(fd, chunk, sizeof(chunk));
        if (n > 0) {
            bytes_added += gb_insert_chunk(&ed->gb, chunk, (uint32_t)n,
                                           &pending_cr, &lines_added);
            if (ed->gb.truncated) {
                break;
            }
        } else if (n == 0) {
            break;
        } else if (errno != EINTR) {
            close(fd);
            view_set_message(ed, "[ Read error ]");
            return 0U;
        }
    }
    close(fd);
    bytes_added += gb_insert_chunk(&ed->gb, NULL, 0UL, &pending_cr, &lines_added);

    if (ed->gb.truncated) {
        view_set_message(ed, "[ Inserted (truncated: buffer full) ]");
    } else {
        pos = fmt_str(msg, pos, (uint16_t)NANO_MSG_MAX, "[ Inserted ");
        pos = fmt_u32(msg, pos, (uint16_t)NANO_MSG_MAX, (uint32_t)lines_added + 1UL);
        pos = fmt_str(msg, pos, (uint16_t)NANO_MSG_MAX, " lines (");
        pos = fmt_u32(msg, pos, (uint16_t)NANO_MSG_MAX, bytes_added);
        fmt_str(msg, pos, (uint16_t)NANO_MSG_MAX, " B) ]");
        view_set_message(ed, msg);
    }
    return 1U;
}

uint8_t file_save(EditorState *ed, const char *path)
{
    int fd;
    char chunk[FILE_IO_CHUNK];
    uint32_t total = gb_len(&ed->gb);
    uint32_t off = 0UL;
    uint32_t written_bytes = total;
    uint8_t add_nl = 0U;
    uint32_t line_cnt = 0UL;
    char msg[NANO_MSG_MAX + 1];
    uint16_t pos = 0U;

    if (path == NULL || path[0] == '\0') {
        view_set_message(ed, "[ Cancelled: empty filename ]");
        return 0U;
    }

    fd = open(path, O_WRONLY | O_CREAT | O_TRUNC, 0644);
    if (fd < 0) {
        pos = fmt_str(msg, pos, (uint16_t)NANO_MSG_MAX, "[ Error writing: errno ");
        pos = fmt_u32(msg, pos, (uint16_t)NANO_MSG_MAX, (uint32_t)errno);
        fmt_str(msg, pos, (uint16_t)NANO_MSG_MAX, " ]");
        view_set_message(ed, msg);
        return 0U;
    }

    written_bytes = 0UL;
    /* Stream paged buffer through Bank-0 chunk[] so FUZIX write() stays in Bank 0 */
    if (!ed->save_crlf) {
        while (off < total) {
            uint32_t n = gb_copy_range(&ed->gb, off, chunk, (uint32_t)FILE_IO_CHUNK);
            if (n == 0UL) {
                break;
            }
            if (write_all_chunks(fd, chunk, n) < 0) {
                int e = errno;
                close(fd);
                pos = fmt_str(msg, pos, (uint16_t)NANO_MSG_MAX, "[ Write failed: errno ");
                pos = fmt_u32(msg, pos, (uint16_t)NANO_MSG_MAX, (uint32_t)e);
                fmt_str(msg, pos, (uint16_t)NANO_MSG_MAX, " ]");
                view_set_message(ed, msg);
                return 0U;
            }
            off += n;
            written_bytes += n;
        }
    } else {
        char out[FILE_IO_CHUNK];
        uint16_t olen = 0U;
        while (off < total) {
            uint32_t n = gb_copy_range(&ed->gb, off, chunk, (uint32_t)FILE_IO_CHUNK);
            uint32_t i;
            if (n == 0UL) {
                break;
            }
            for (i = 0UL; i < n; i++) {
                if (chunk[i] == '\n') {
                    if (olen + 2U > (uint16_t)sizeof(out)) {
                        if (write_all_chunks(fd, out, (uint32_t)olen) < 0) {
                            int e = errno;
                            close(fd);
                            pos = fmt_str(msg, pos, (uint16_t)NANO_MSG_MAX, "[ Write failed: errno ");
                            pos = fmt_u32(msg, pos, (uint16_t)NANO_MSG_MAX, (uint32_t)e);
                            fmt_str(msg, pos, (uint16_t)NANO_MSG_MAX, " ]");
                            view_set_message(ed, msg);
                            return 0U;
                        }
                        written_bytes += (uint32_t)olen;
                        olen = 0U;
                    }
                    out[olen++] = '\r';
                    out[olen++] = '\n';
                } else {
                    if (olen >= (uint16_t)sizeof(out)) {
                        if (write_all_chunks(fd, out, (uint32_t)olen) < 0) {
                            int e = errno;
                            close(fd);
                            pos = fmt_str(msg, pos, (uint16_t)NANO_MSG_MAX, "[ Write failed: errno ");
                            pos = fmt_u32(msg, pos, (uint16_t)NANO_MSG_MAX, (uint32_t)e);
                            fmt_str(msg, pos, (uint16_t)NANO_MSG_MAX, " ]");
                            view_set_message(ed, msg);
                            return 0U;
                        }
                        written_bytes += (uint32_t)olen;
                        olen = 0U;
                    }
                    out[olen++] = chunk[i];
                }
            }
            off += n;
        }
        if (olen > 0U) {
            if (write_all_chunks(fd, out, (uint32_t)olen) < 0) {
                int e = errno;
                close(fd);
                pos = fmt_str(msg, pos, (uint16_t)NANO_MSG_MAX, "[ Write failed: errno ");
                pos = fmt_u32(msg, pos, (uint16_t)NANO_MSG_MAX, (uint32_t)e);
                fmt_str(msg, pos, (uint16_t)NANO_MSG_MAX, " ]");
                view_set_message(ed, msg);
                return 0U;
            }
            written_bytes += (uint32_t)olen;
        }
    }

    /* Ensure non-empty text files end with a trailing newline (LF or CRLF) */
    if (total > 0UL && gb_char_at(&ed->gb, total - 1UL) != '\n') {
        const char *eol = ed->save_crlf ? "\r\n" : "\n";
        uint32_t elen = ed->save_crlf ? 2UL : 1UL;
        if (write_all_chunks(fd, eol, elen) < 0) {
            int e = errno;
            close(fd);
            pos = fmt_str(msg, pos, (uint16_t)NANO_MSG_MAX, "[ Write failed: errno ");
            pos = fmt_u32(msg, pos, (uint16_t)NANO_MSG_MAX, (uint32_t)e);
            fmt_str(msg, pos, (uint16_t)NANO_MSG_MAX, " ]");
            view_set_message(ed, msg);
            return 0U;
        }
        add_nl = 1U;
        written_bytes += elen;
    }

    if (close(fd) < 0) {
        pos = fmt_str(msg, pos, (uint16_t)NANO_MSG_MAX, "[ Close failed: errno ");
        pos = fmt_u32(msg, pos, (uint16_t)NANO_MSG_MAX, (uint32_t)errno);
        fmt_str(msg, pos, (uint16_t)NANO_MSG_MAX, " ]");
        view_set_message(ed, msg);
        return 0U;
    }

    if (path != ed->filename) {
        copy_path(ed->filename, (uint16_t)sizeof(ed->filename), path);
    }
    ed->gb.dirty = 0U;

    if (total == 0UL) {
        line_cnt = 0UL;
    } else if (add_nl) {
        line_cnt = (uint32_t)ed->gb.line_count;
    } else {
        line_cnt = (ed->gb.line_count > 0U) ? (uint32_t)(ed->gb.line_count - 1U) : 0UL;
    }

    pos = fmt_str(msg, pos, (uint16_t)NANO_MSG_MAX, "[ Wrote ");
    pos = fmt_u32(msg, pos, (uint16_t)NANO_MSG_MAX, line_cnt);
    pos = fmt_str(msg, pos, (uint16_t)NANO_MSG_MAX, " lines (");
    pos = fmt_u32(msg, pos, (uint16_t)NANO_MSG_MAX, written_bytes);
    fmt_str(msg, pos, (uint16_t)NANO_MSG_MAX, " B) ]");
    view_set_message(ed, msg);
    return 1U;
}
