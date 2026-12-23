#include "ai.h"

#include <errno.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <sys/types.h>
#include <sys/socket.h>
#include <netinet/in.h>

#ifdef AI_HOST_BUILD
#include <netdb.h>
#else
#include <neo_tls.h>
#endif

/* Static buffers keep 65C816 C stack usage minimal inside a single 64 KB bank. */
static int    g_sock_fd = -1;
/* TX and RX never overlap, so one 4 KB line buffer serves both. */
static char   g_line_buf[AI_MAX_LINE];
static char   g_rx_chunk[128];
static char   g_err_buf[224];
char          g_ai_tmp[256];
static size_t g_rx_pos = 0;
static size_t g_rx_len = 0;

/* ---------------- small string, sbuf & POSIX fd I/O helpers ---------------- */

static char ascii_lower(char c)
{
    if (c >= 'A' && c <= 'Z')
        return (char)(c + ('a' - 'A'));
    return c;
}

int ai_streq_nocase(const char *a, const char *b)
{
    while (*a && *b) {
        if (ascii_lower(*a) != ascii_lower(*b))
            return 0;
        a++;
        b++;
    }
    return (*a == '\0' && *b == '\0');
}

void ai_copy_str(char *dst, size_t cap, const char *src)
{
    size_t i = 0;
    if (cap == 0)
        return;
    if (!src) {
        dst[0] = '\0';
        return;
    }
    while (src[i] && i + 1 < cap) {
        dst[i] = src[i];
        i++;
    }
    dst[i] = '\0';
}

void ai_sb_init(ai_sbuf_t *sb, char *dst, size_t cap)
{
    sb->dst = dst;
    sb->cap = cap;
    sb->len = 0;
    sb->truncated = 0;
    if (cap > 0)
        dst[0] = '\0';
}

void ai_sb_putc(ai_sbuf_t *sb, char c)
{
    if (sb->len + 1 < sb->cap) {
        sb->dst[sb->len++] = c;
        sb->dst[sb->len] = '\0';
    } else {
        sb->truncated = 1;
    }
}

void ai_sb_puts(ai_sbuf_t *sb, const char *s)
{
    while (s && *s)
        ai_sb_putc(sb, *s++);
}

void ai_sb_put_ulong(ai_sbuf_t *sb, unsigned long v)
{
    char tmp[16];
    int n = 0;
    if (v == 0UL) {
        ai_sb_putc(sb, '0');
        return;
    }
    while (v > 0UL && n < (int)sizeof(tmp)) {
        tmp[n++] = (char)('0' + (v % 10UL));
        v /= 10UL;
    }
    while (n > 0)
        ai_sb_putc(sb, tmp[--n]);
}

void ai_sb_put_long(ai_sbuf_t *sb, long v)
{
    unsigned long uv;
    if (v < 0L) {
        ai_sb_putc(sb, '-');
        uv = (unsigned long)(-(v + 1L)) + 1UL;
    } else {
        uv = (unsigned long)v;
    }
    ai_sb_put_ulong(sb, uv);
}

void ai_sb_put_errno(ai_sbuf_t *sb, const char *prefix, int err)
{
    const char *msg = NULL;
    ai_sb_puts(sb, prefix);
    ai_sb_puts(sb, ": ");
    switch (err) {
    case ENOENT:  msg = "no such file or directory"; break;
    case EACCES:  msg = "permission denied"; break;
    case EPERM:   msg = "operation not permitted"; break;
    case EEXIST:  msg = "file exists"; break;
    case EISDIR:  msg = "is a directory"; break;
    case ENOTDIR: msg = "not a directory"; break;
    case ENOSPC:  msg = "no space left on device"; break;
    case EINVAL:  msg = "invalid argument"; break;
    case EIO:     msg = "I/O error"; break;
    case ENOMEM:  msg = "out of memory"; break;
    case EMFILE:  msg = "too many open files"; break;
    case EBUSY:   msg = "device or resource busy"; break;
    default:      break;
    }
    if (msg) {
        ai_sb_puts(sb, msg);
    } else {
        ai_sb_puts(sb, "error ");
        ai_sb_put_long(sb, (long)err);
    }
}

void ai_write_all(int fd, const char *buf, size_t len)
{
    size_t done = 0;
    while (done < len) {
        ssize_t n = write(fd, buf + done, len - done);
        if (n < 0) {
            if (errno == EINTR)
                continue;
            return;
        }
        if (n == 0)
            return;
        done += (size_t)n;
    }
}

int ai_read_line_stdin(char *dst, size_t cap)
{
    size_t len = 0;
    char ch;

    if (cap == 0)
        return 0;
    dst[0] = '\0';

    for (;;) {
        ssize_t n;
        if (g_ai_sigint)
            return AI_MSG_ERR_INTR;
        n = read(0, &ch, 1U);
        if (n < 0) {
            if (errno == EINTR || g_ai_sigint)
                return AI_MSG_ERR_INTR;
            return 0;
        }
        if (n == 0)
            return (len > 0) ? 1 : 0;
        if (ch == '\n')
            return 1;
        if (ch == '\r')
            continue;
        if (len + 1 < cap) {
            dst[len++] = ch;
            dst[len] = '\0';
        }
    }
}

static const char *clr_seq(int clr)
{
    switch (clr) {
    case AI_CLR_RED: return "\x1b[31m";
    case AI_CLR_GRN: return "\x1b[32m";
    case AI_CLR_YEL: return "\x1b[33m";
    case AI_CLR_CYN: return "\x1b[36m";
    case AI_CLR_DIM: return "\x1b[2m";
    default:         return "";
    }
}

void ai_err_raw(int plain, int clr, const char *text, int newline)
{
    ai_sbuf_t sb;
    const char *seq = plain ? "" : clr_seq(clr);

    ai_sb_init(&sb, g_err_buf, sizeof(g_err_buf));
    if (seq[0])
        ai_sb_puts(&sb, seq);
    ai_sb_puts(&sb, text);
    if (seq[0])
        ai_sb_puts(&sb, "\x1b[0m");
    if (newline)
        ai_sb_putc(&sb, '\n');
    ai_write_all(2, sb.dst, sb.len);
}

void ai_err_line(int plain, int clr, const char *prefix, const char *text)
{
    ai_sbuf_t sb;
    const char *seq = plain ? "" : clr_seq(clr);

    ai_sb_init(&sb, g_err_buf, sizeof(g_err_buf));
    if (seq[0])
        ai_sb_puts(&sb, seq);
    if (prefix && prefix[0])
        ai_sb_puts(&sb, prefix);
    ai_sb_puts(&sb, text);
    if (seq[0])
        ai_sb_puts(&sb, "\x1b[0m");
    ai_sb_putc(&sb, '\n');
    ai_write_all(2, sb.dst, sb.len);
}

/* ---------------- TCP connect ---------------- */

static int parse_ipv4_net(const char *s, uint32_t *out)
{
    uint8_t oct[4];
    int idx = 0;
    const char *p = s;

    if (!s || !*s)
        return 0;

    for (idx = 0; idx < 4; idx++) {
        unsigned int val = 0;
        int digits = 0;
        while (*p >= '0' && *p <= '9') {
            val = val * 10U + (unsigned int)(*p - '0');
            if (val > 255U)
                return 0;
            digits++;
            p++;
        }
        if (digits == 0)
            return 0;
        oct[idx] = (uint8_t)val;
        if (idx < 3) {
            if (*p != '.')
                return 0;
            p++;
        }
    }
    if (*p != '\0')
        return 0;
    memcpy(out, oct, 4);
    return 1;
}

int ai_connect(const char *host, uint16_t port)
{
    uint32_t ip_net = 0;
    struct sockaddr_in sin;
    int fd;

    if (!parse_ipv4_net(host, &ip_net)) {
#ifdef AI_HOST_BUILD
        struct hostent *he = gethostbyname(host);
        if (!he || !he->h_addr_list || !he->h_addr_list[0])
            return -1;
        memcpy(&ip_net, he->h_addr_list[0], 4);
#else
        if (neo_resolve(host, &ip_net) < 0)
            return -1;
#endif
    }

    fd = socket(AF_INET, SOCK_STREAM, 0);
    if (fd < 0)
        return -1;

    memset(&sin, 0, sizeof(sin));
    sin.sin_family = AF_INET;
    sin.sin_addr.s_addr = ip_net;
    sin.sin_port = htons(port);

    if (connect(fd, (struct sockaddr *)&sin, sizeof(sin)) < 0) {
        close(fd);
        return -1;
    }
    return fd;
}

void ai_proto_init(int fd)
{
    g_sock_fd = fd;
    g_rx_pos = 0;
    g_rx_len = 0;
}

int ai_proto_get_fd(void)
{
    return g_sock_fd;
}

char *ai_proto_scratch(size_t *cap_out)
{
    if (cap_out)
        *cap_out = sizeof(g_line_buf);
    return g_line_buf;
}

/* ---------------- TX helpers ---------------- */

static int send_all(const char *buf, size_t len)
{
    size_t sent = 0;
    while (sent < len) {
        size_t chunk = len - sent;
        ssize_t n;
        if (chunk > 240U)
            chunk = 240U;
        n = send(g_sock_fd, buf + sent, chunk, 0);
        if (n < 0) {
            if (errno == EINTR)
                return AI_MSG_ERR_INTR;
            return AI_MSG_ERR_IO;
        }
        if (n == 0)
            return AI_MSG_ERR_IO;
        sent += (size_t)n;
    }
    return 0;
}

static void jb_put_json_str(ai_sbuf_t *jb, const char *s, size_t reserve_tail)
{
    static const char hex[] = "0123456789abcdef";
    ai_sb_putc(jb, '"');
    while (s && *s) {
        unsigned char c = (unsigned char)*s++;
        if (jb->len + reserve_tail + 7U >= jb->cap) {
            jb->truncated = 1;
            break;
        }
        switch (c) {
        case '"':  ai_sb_putc(jb, '\\'); ai_sb_putc(jb, '"');  break;
        case '\\': ai_sb_putc(jb, '\\'); ai_sb_putc(jb, '\\'); break;
        case '\b': ai_sb_putc(jb, '\\'); ai_sb_putc(jb, 'b');  break;
        case '\f': ai_sb_putc(jb, '\\'); ai_sb_putc(jb, 'f');  break;
        case '\n': ai_sb_putc(jb, '\\'); ai_sb_putc(jb, 'n');  break;
        case '\r': ai_sb_putc(jb, '\\'); ai_sb_putc(jb, 'r');  break;
        case '\t': ai_sb_putc(jb, '\\'); ai_sb_putc(jb, 't');  break;
        default:
            if (c < 0x20U) {
                ai_sb_puts(jb, "\\u00");
                ai_sb_putc(jb, hex[(c >> 4) & 0x0FU]);
                ai_sb_putc(jb, hex[c & 0x0FU]);
            } else if (c >= 0x80U) {
                ai_sb_putc(jb, '?');
            } else {
                ai_sb_putc(jb, (char)c);
            }
            break;
        }
    }
    ai_sb_putc(jb, '"');
}

int ai_proto_send_hello(const ai_cfg_t *cfg, const char *cwd)
{
    ai_sbuf_t jb;
    ai_sb_init(&jb, g_line_buf, sizeof(g_line_buf));
    ai_sb_puts(&jb, "{\"t\":\"hello\",\"v\":");
    ai_sb_put_long(&jb, (long)AI_PROTO_VERSION);
    ai_sb_puts(&jb, ",\"mode\":");
    jb_put_json_str(&jb, cfg->agent_mode ? "agent" : "chat", 512U);
    ai_sb_puts(&jb, ",\"model\":");
    jb_put_json_str(&jb, cfg->model[0] ? cfg->model : "default", 384U);
    ai_sb_puts(&jb, ",\"cols\":");
    ai_sb_put_long(&jb, (long)cfg->cols);
    ai_sb_puts(&jb, ",\"think\":");
    ai_sb_puts(&jb, cfg->show_think ? "true" : "false");
    ai_sb_puts(&jb, ",\"cwd\":");
    jb_put_json_str(&jb, (cwd && cwd[0]) ? cwd : "/", 4U);
    ai_sb_puts(&jb, "}\n");
    return send_all(jb.dst, jb.len);
}

int ai_proto_send_user(const char *text, int *truncated_out)
{
    ai_sbuf_t jb;
    ai_sb_init(&jb, g_line_buf, sizeof(g_line_buf));
    ai_sb_puts(&jb, "{\"t\":\"user\",\"text\":");
    jb_put_json_str(&jb, text, 4U);
    ai_sb_puts(&jb, "}\n");
    if (truncated_out)
        *truncated_out = jb.truncated;
    return send_all(jb.dst, jb.len);
}

int ai_proto_send_cmd(const char *op, const char *arg)
{
    ai_sbuf_t jb;
    ai_sb_init(&jb, g_line_buf, sizeof(g_line_buf));
    ai_sb_puts(&jb, "{\"t\":\"cmd\",\"op\":");
    jb_put_json_str(&jb, op, 320U);
    if (arg && arg[0]) {
        ai_sb_puts(&jb, ",\"arg\":");
        jb_put_json_str(&jb, arg, 4U);
    }
    ai_sb_puts(&jb, "}\n");
    return send_all(jb.dst, jb.len);
}

int ai_proto_send_tool_res(const char *id, int ok, int rc, const char *out)
{
    ai_sbuf_t jb;
    ai_sb_init(&jb, g_line_buf, sizeof(g_line_buf));
    ai_sb_puts(&jb, "{\"t\":\"tool_res\",\"id\":");
    jb_put_json_str(&jb, id ? id : "", 64U);
    ai_sb_puts(&jb, ",\"ok\":");
    ai_sb_puts(&jb, ok ? "true" : "false");
    ai_sb_puts(&jb, ",\"rc\":");
    ai_sb_put_long(&jb, (long)rc);
    ai_sb_puts(&jb, ",\"out\":");
    jb_put_json_str(&jb, out ? out : "", 4U);
    ai_sb_puts(&jb, "}\n");
    return send_all(jb.dst, jb.len);
}

int ai_proto_send_cancel(void)
{
    static const char msg[] = "{\"t\":\"cancel\"}\n";
    return send_all(msg, sizeof(msg) - 1U);
}

int ai_proto_send_bye(void)
{
    static const char msg[] = "{\"t\":\"bye\"}\n";
    return send_all(msg, sizeof(msg) - 1U);
}

/* ---------------- RX line reader & flat NDJSON parser ---------------- */

static int rx_read_line(char *dst, size_t cap)
{
    size_t out = 0;

    for (;;) {
        while (g_rx_pos < g_rx_len) {
            char c = g_rx_chunk[g_rx_pos++];
            if (c == '\n') {
                if (out > 0 && dst[out - 1] == '\r')
                    out--;
                dst[out] = '\0';
                return 1;
            }
            if (out + 1 < cap)
                dst[out++] = c;
        }

        g_rx_pos = 0;
        g_rx_len = 0;

        if (g_ai_sigint)
            return AI_MSG_ERR_INTR;

        {
            ssize_t n = recv(g_sock_fd, g_rx_chunk, sizeof(g_rx_chunk), 0);
            if (n < 0) {
                if (errno == EINTR || g_ai_sigint)
                    return AI_MSG_ERR_INTR;
                return AI_MSG_ERR_IO;
            }
            if (n == 0) {
                if (out > 0) {
                    dst[out] = '\0';
                    return 1;
                }
                return AI_MSG_EOF;
            }
            g_rx_pos = 0;
            g_rx_len = (size_t)n;
        }
    }
}

static void skip_ws(const char **pp)
{
    const char *p = *pp;
    while (*p == ' ' || *p == '\t' || *p == '\r' || *p == '\n')
        p++;
    *pp = p;
}

static int hex_val(char c)
{
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'f') return c - 'a' + 10;
    if (c >= 'A' && c <= 'F') return c - 'A' + 10;
    return -1;
}

static int parse_u16_hex(const char *p, uint16_t *out)
{
    int h0, h1, h2, h3;
    if (!p[0] || !p[1] || !p[2] || !p[3])
        return 0;
    h0 = hex_val(p[0]);
    h1 = hex_val(p[1]);
    h2 = hex_val(p[2]);
    h3 = hex_val(p[3]);
    if (h0 < 0 || h1 < 0 || h2 < 0 || h3 < 0)
        return 0;
    *out = (uint16_t)(((uint16_t)h0 << 12) | ((uint16_t)h1 << 8) |
                      ((uint16_t)h2 << 4)  |  (uint16_t)h3);
    return 1;
}

static int parse_json_string(const char **pp, char *dst, size_t cap)
{
    const char *p = *pp;
    size_t out = 0;

    skip_ws(&p);
    if (*p != '"')
        return -1;
    p++;

    while (*p && *p != '"') {
        char ch = *p++;
        if (ch == '\\' && *p) {
            char e = *p++;
            switch (e) {
            case '"':  ch = '"';  break;
            case '\\': ch = '\\'; break;
            case '/':  ch = '/';  break;
            case 'b':  ch = '\b'; break;
            case 'f':  ch = '\f'; break;
            case 'n':  ch = '\n'; break;
            case 'r':  ch = '\r'; break;
            case 't':  ch = '\t'; break;
            case 'u': {
                uint16_t cp = 0;
                if (parse_u16_hex(p, &cp)) {
                    p += 4;
                    if (cp >= 0xD800U && cp <= 0xDBFFU &&
                        p[0] == '\\' && p[1] == 'u') {
                        uint16_t low = 0;
                        if (parse_u16_hex(p + 2, &low) &&
                            low >= 0xDC00U && low <= 0xDFFFU) {
                            p += 6;
                        }
                        ch = '?';
                    } else if (cp >= 0x20U && cp < 0x7FU) {
                        ch = (char)cp;
                    } else if (cp == 0x2018U || cp == 0x2019U) {
                        ch = '\'';
                    } else if (cp == 0x201CU || cp == 0x201DU) {
                        ch = '"';
                    } else if (cp == 0x2013U || cp == 0x2014U) {
                        ch = '-';
                    } else if (cp == 0x00A0U) {
                        ch = ' ';
                    } else if (cp == '\n' || cp == '\r' || cp == '\t') {
                        ch = (char)cp;
                    } else {
                        ch = '?';
                    }
                } else {
                    ch = '?';
                }
                break;
            }
            default:
                ch = e;
                break;
            }
        }
        if (dst && out + 1 < cap)
            dst[out++] = ch;
    }

    if (*p != '"')
        return -1;
    p++;
    if (dst && cap > 0)
        dst[out] = '\0';
    *pp = p;
    return 0;
}

static long parse_json_long(const char **pp)
{
    const char *p = *pp;
    int neg = 0;
    long v = 0L;

    skip_ws(&p);
    if (*p == '-') {
        neg = 1;
        p++;
    }
    while (*p >= '0' && *p <= '9') {
        v = v * 10L + (long)(*p - '0');
        p++;
    }
    if (*p == '.') {
        p++;
        while (*p >= '0' && *p <= '9') p++;
    }
    if (*p == 'e' || *p == 'E') {
        p++;
        if (*p == '+' || *p == '-') p++;
        while (*p >= '0' && *p <= '9') p++;
    }
    *pp = p;
    return neg ? -v : v;
}

static void skip_json_value(const char **pp)
{
    const char *p = *pp;
    int depth = 0;

    skip_ws(&p);
    if (*p == '"') {
        (void)parse_json_string(&p, NULL, 0);
        *pp = p;
        return;
    }
    if (*p == '{' || *p == '[') {
        do {
            if (*p == '"') {
                (void)parse_json_string(&p, NULL, 0);
                continue;
            }
            if (*p == '{' || *p == '[')
                depth++;
            else if (*p == '}' || *p == ']')
                depth--;
            p++;
        } while (*p && depth > 0);
        *pp = p;
        return;
    }
    while (*p && *p != ',' && *p != '}')
        p++;
    *pp = p;
}

static void parse_ndjson_msg(const char *line, ai_msg_t *msg)
{
    const char *p = line;
    char key[20];
    char type_str[16];

    memset(msg, 0, sizeof(*msg));
    msg->type = AI_MSG_UNKNOWN;
    msg->key_ok = 1;
    type_str[0] = '\0';

    skip_ws(&p);
    if (*p != '{')
        return;
    p++;

    for (;;) {
        skip_ws(&p);
        if (*p == '}' || *p == '\0')
            break;
        if (*p == ',') {
            p++;
            continue;
        }
        if (parse_json_string(&p, key, sizeof(key)) < 0)
            break;
        skip_ws(&p);
        if (*p != ':')
            break;
        p++;
        skip_ws(&p);

        if (strcmp(key, "t") == 0) {
            (void)parse_json_string(&p, type_str, sizeof(type_str));
            if (strcmp(type_str, "ready") == 0)      msg->type = AI_MSG_READY;
            else if (strcmp(type_str, "delta") == 0) msg->type = AI_MSG_DELTA;
            else if (strcmp(type_str, "think") == 0) msg->type = AI_MSG_THINK;
            else if (strcmp(type_str, "tool") == 0)  msg->type = AI_MSG_TOOL;
            else if (strcmp(type_str, "done") == 0)  msg->type = AI_MSG_DONE;
            else if (strcmp(type_str, "info") == 0)  msg->type = AI_MSG_INFO;
            else if (strcmp(type_str, "err") == 0)   msg->type = AI_MSG_ERR;
        } else if (strcmp(key, "s") == 0 || strcmp(key, "cmd") == 0 ||
                   strcmp(key, "text") == 0 || strcmp(key, "old") == 0) {
            (void)parse_json_string(&p, msg->s, sizeof(msg->s));
        } else if (strcmp(key, "new") == 0) {
            (void)parse_json_string(&p, msg->s2, sizeof(msg->s2));
        } else if (strcmp(key, "provider") == 0) {
            (void)parse_json_string(&p, msg->provider, sizeof(msg->provider));
        } else if (strcmp(key, "model") == 0) {
            (void)parse_json_string(&p, msg->model, sizeof(msg->model));
        } else if (strcmp(key, "mode") == 0) {
            (void)parse_json_string(&p, msg->mode, sizeof(msg->mode));
        } else if (strcmp(key, "id") == 0) {
            (void)parse_json_string(&p, msg->id, sizeof(msg->id));
        } else if (strcmp(key, "name") == 0) {
            (void)parse_json_string(&p, msg->name, sizeof(msg->name));
        } else if (strcmp(key, "path") == 0) {
            (void)parse_json_string(&p, msg->path, sizeof(msg->path));
        } else if (strcmp(key, "key_ok") == 0) {
            if (strncmp(p, "true", 4) == 0) { msg->key_ok = 1; p += 4; }
            else if (strncmp(p, "false", 5) == 0) { msg->key_ok = 0; p += 5; }
            else skip_json_value(&p);
        } else if (strcmp(key, "code") == 0) {
            msg->code = (int)parse_json_long(&p);
        } else if (strcmp(key, "in_tok") == 0) {
            msg->in_tok = parse_json_long(&p);
        } else if (strcmp(key, "out_tok") == 0) {
            msg->out_tok = parse_json_long(&p);
        } else if (strcmp(key, "ms") == 0) {
            msg->ms = parse_json_long(&p);
        } else if (strcmp(key, "start") == 0) {
            msg->start_line = parse_json_long(&p);
        } else if (strcmp(key, "lines") == 0) {
            msg->max_lines = (int)parse_json_long(&p);
        } else {
            skip_json_value(&p);
        }
    }
}

int ai_proto_recv(ai_msg_t *msg)
{
    for (;;) {
        int rc = rx_read_line(g_line_buf, sizeof(g_line_buf));
        if (rc <= 0)
            return rc;
        if (g_line_buf[0] == '\0')
            continue;
        parse_ndjson_msg(g_line_buf, msg);
        return msg->type;
    }
}
