/* Modernized single-bank grep for AIM-65 NEO FUZIX (and host C99 builds).
 * Supports: -e PAT (up to 8), -F, -E, -i, -v, -n, -c, -l, -L, -q, -s,
 *           -H, -h, -r/-R, -m N, -w, -A N, -B N, -C N, --, and stdin '-'.
 * Stack-safe for 65C816 Bank-0: large buffers live in static BSS, and
 * recursive traversal mutates a single static path buffer in place.
 */
#include <ctype.h>
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <unistd.h>

#ifdef GREP_HOST_BUILD
#include <regex.h>
#else
#include <regexp.h>
#endif

#define MAX_PATS       8
#define MAX_LINE     1024
#define MAX_PATH      512
#define MAX_DEPTH      24
#define MAX_CTX         8
#define CTX_LINE_CAP  256
#define READ_BUF_CAP  512

typedef struct {
    const char *raw;
    char       *fixed;
    size_t      fixed_len;
#ifdef GREP_HOST_BUILD
    regex_t     re;
    int         re_compiled;
#else
    regexp     *re;
#endif
} grep_pat_t;

/* Options */
static int  opt_fixed   = 0;  /* -F */
static int  opt_icase   = 0;  /* -i */
static int  opt_invert  = 0;  /* -v */
static int  opt_lineno  = 0;  /* -n */
static int  opt_count   = 0;  /* -c */
static int  opt_list    = 0;  /* -l */
static int  opt_list_no = 0;  /* -L */
static int  opt_quiet   = 0;  /* -q */
static int  opt_silent  = 0;  /* -s */
static int  opt_fname   = 0;  /* 1 = -H always, -1 = -h never, 0 = auto */
static int  opt_recur   = 0;  /* -r / -R */
static int  opt_word    = 0;  /* -w */
static long opt_max     = 0;  /* -m N (0 = unlimited) */
static int  opt_before  = 0;  /* -B N */
static int  opt_after   = 0;  /* -A N */

static grep_pat_t g_pats[MAX_PATS];
static int        g_npats = 0;

/* Static BSS work buffers (keep Bank-0 stack tiny) */
static char          g_path[MAX_PATH];
static struct stat   g_st;
static unsigned char g_rbuf[READ_BUF_CAP];
static char          g_line[MAX_LINE];
static char          g_low[MAX_LINE];
static char          g_ctx[MAX_CTX][CTX_LINE_CAP];
static unsigned long g_ctx_no[MAX_CTX];

static int g_any_match = 0;
static int g_any_error = 0;
static int g_need_sep  = 0;

static void usage(void)
{
    fprintf(stderr,
        "Usage: grep [-EFGHHLRSchilnqsvw] [-e pat] [-m N] [-A|-B|-C N] [pattern] [file...]\n");
    exit(2);
}

static char ascii_low(char c)
{
    if (c >= 'A' && c <= 'Z')
        return (char)(c - 'A' + 'a');
    return c;
}

static int is_word_ch(unsigned char c)
{
    return (c >= 'a' && c <= 'z') ||
           (c >= 'A' && c <= 'Z') ||
           (c >= '0' && c <= '9') ||
           c == '_';
}

static void str_to_lower(char *dst, size_t cap, const char *src, size_t len)
{
    size_t i;
    if (len >= cap)
        len = cap - 1;
    for (i = 0; i < len; i++)
        dst[i] = ascii_low(src[i]);
    dst[len] = '\0';
}

static char *dup_lower_or_copy(const char *s, int lower)
{
    size_t n = strlen(s);
    char *p = (char *)malloc(n + 1);
    size_t i;
    if (!p) {
        fprintf(stderr, "grep: out of memory\n");
        exit(2);
    }
    for (i = 0; i < n; i++)
        p[i] = lower ? ascii_low(s[i]) : s[i];
    p[n] = '\0';
    return p;
}

static void add_pattern(const char *pat)
{
    if (g_npats >= MAX_PATS) {
        fprintf(stderr, "grep: too many patterns (max %d)\n", MAX_PATS);
        exit(2);
    }
    g_pats[g_npats++].raw = pat;
}

static void compile_patterns(void)
{
    int i;
    for (i = 0; i < g_npats; i++) {
        if (opt_fixed) {
            g_pats[i].fixed = dup_lower_or_copy(g_pats[i].raw, opt_icase);
            g_pats[i].fixed_len = strlen(g_pats[i].fixed);
        } else {
            char *tmp = dup_lower_or_copy(g_pats[i].raw, opt_icase);
#ifdef GREP_HOST_BUILD
            int rc = regcomp(&g_pats[i].re, tmp, REG_EXTENDED);
            free(tmp);
            if (rc != 0) {
                fprintf(stderr, "grep: invalid regular expression: %s\n", g_pats[i].raw);
                exit(2);
            }
            g_pats[i].re_compiled = 1;
#else
            g_pats[i].re = regcomp(tmp);
            free(tmp);
            if (!g_pats[i].re) {
                fprintf(stderr, "grep: invalid regular expression: %s\n", g_pats[i].raw);
                exit(2);
            }
#endif
        }
    }
}

static int word_ok(const char *buf, size_t start, size_t end)
{
    if (!opt_word)
        return 1;
    if (start > 0 && is_word_ch((unsigned char)buf[start - 1]))
        return 0;
    if (buf[end] != '\0' && is_word_ch((unsigned char)buf[end]))
        return 0;
    return 1;
}

static int match_fixed_one(const grep_pat_t *gp, const char *buf, size_t blen)
{
    const char *p = gp->fixed;
    size_t plen = gp->fixed_len;
    size_t pos = 0;

    if (plen == 0)
        return 1;
    while (pos + plen <= blen) {
        const char *hit = strstr(buf + pos, p);
        size_t off;
        if (!hit)
            return 0;
        off = (size_t)(hit - buf);
        if (word_ok(buf, off, off + plen))
            return 1;
        pos = off + 1;
    }
    return 0;
}

static int match_regex_one(grep_pat_t *gp, char *buf)
{
    char *cur = buf;
    for (;;) {
#ifdef GREP_HOST_BUILD
        regmatch_t pm[1];
        size_t start, end;
        int eflags = (cur == buf) ? 0 : REG_NOTBOL;
        if (regexec(&gp->re, cur, 1, pm, eflags) != 0)
            return 0;
        start = (size_t)(cur - buf) + (size_t)pm[0].rm_so;
        end   = (size_t)(cur - buf) + (size_t)pm[0].rm_eo;
        if (word_ok(buf, start, end))
            return 1;
        if (buf[end] == '\0')
            return 0;
        cur = buf + (end > start ? start + 1 : end + 1);
#else
        size_t start, end;
        if (!regexec(gp->re, cur))
            return 0;
        if (!opt_word)
            return 1;
        start = (size_t)(gp->re->startp[0] - buf);
        end   = (size_t)(gp->re->endp[0] - buf);
        if (word_ok(buf, start, end))
            return 1;
        if (buf[end] == '\0')
            return 0;
        cur = buf + (end > start ? start + 1 : end + 1);
#endif
    }
}

static int line_matches(char *line, size_t len)
{
    char *target = line;
    int i, hit = 0;

    if (opt_icase) {
        str_to_lower(g_low, sizeof(g_low), line, len);
        target = g_low;
    }
    for (i = 0; i < g_npats; i++) {
        if (opt_fixed) {
            if (match_fixed_one(&g_pats[i], target, len)) {
                hit = 1;
                break;
            }
        } else {
            if (match_regex_one(&g_pats[i], target)) {
                hit = 1;
                break;
            }
        }
    }
    return opt_invert ? !hit : hit;
}

static void print_prefix(const char *label, unsigned long lno, char sep, int show_name)
{
    if (show_name && label)
        printf("%s%c", label, sep);
    if (opt_lineno)
        printf("%lu%c", lno, sep);
}

static int grep_fd(int fd, const char *label, int show_name)
{
    size_t rpos = 0, rlen = 0;
    size_t llen = 0;
    unsigned long lno = 0;
    unsigned long matches = 0;
    int is_binary = 0;
    int checked_bin = 0;
    int ctx_count = 0;
    int ctx_head = 0;
    int after_rem = 0;
    unsigned long last_printed = 0;
    int eof_seen = 0;

    while (!eof_seen) {
        llen = 0;
        for (;;) {
            if (rpos >= rlen) {
                ssize_t n = read(fd, g_rbuf, sizeof(g_rbuf));
                if (n < 0) {
                    if (errno == EINTR)
                        continue;
                    if (!opt_silent)
                        fprintf(stderr, "grep: %s: read error\n", label ? label : "(stdin)");
                    g_any_error = 1;
                    return 0;
                }
                if (n == 0) {
                    eof_seen = 1;
                    break;
                }
                rpos = 0;
                rlen = (size_t)n;
                if (!checked_bin) {
                    size_t k;
                    checked_bin = 1;
                    for (k = 0; k < rlen; k++) {
                        if (g_rbuf[k] == 0) {
                            is_binary = 1;
                            break;
                        }
                    }
                }
            }
            {
                unsigned char ch = g_rbuf[rpos++];
                if (ch == '\n')
                    break;
                if (ch == '\r')
                    continue;
                if (ch == '\0') {
                    is_binary = 1;
                    continue;
                }
                if (llen + 1 < sizeof(g_line))
                    g_line[llen++] = (char)ch;
            }
        }

        if (eof_seen && llen == 0)
            break;

        g_line[llen] = '\0';
        lno++;

        if (line_matches(g_line, llen)) {
            matches++;
            g_any_match = 1;

            if (opt_quiet)
                exit(0);

            if (opt_list) {
                printf("%s\n", label ? label : "(standard input)");
                return 1;
            }
            if (opt_list_no)
                return 1;

            if (is_binary && !opt_count) {
                printf("Binary file %s matches\n", label ? label : "(standard input)");
                return 1;
            }

            if (!opt_count) {
                int j;
                if ((opt_before > 0 || opt_after > 0) && g_need_sep) {
                    unsigned long first_no = lno;
                    if (ctx_count > 0) {
                        int oldest = (ctx_head - ctx_count + MAX_CTX) % MAX_CTX;
                        if (g_ctx_no[oldest] > last_printed)
                            first_no = g_ctx_no[oldest];
                    }
                    if (last_printed == 0 || first_no > last_printed + 1)
                        printf("--\n");
                }
                if (opt_before > 0 && ctx_count > 0) {
                    int oldest = (ctx_head - ctx_count + MAX_CTX) % MAX_CTX;
                    for (j = 0; j < ctx_count; j++) {
                        int idx = (oldest + j) % MAX_CTX;
                        if (g_ctx_no[idx] > last_printed) {
                            print_prefix(label, g_ctx_no[idx], '-', show_name);
                            printf("%s\n", g_ctx[idx]);
                            last_printed = g_ctx_no[idx];
                        }
                    }
                    ctx_count = 0;
                }
                print_prefix(label, lno, ':', show_name);
                printf("%s\n", g_line);
                last_printed = lno;
                g_need_sep = 1;
                after_rem = opt_after;
            }

            if (opt_max > 0 && (long)matches >= opt_max)
                break;
        } else if (!opt_count && !opt_list && !opt_list_no && !opt_quiet && !is_binary) {
            if (after_rem > 0) {
                print_prefix(label, lno, '-', show_name);
                printf("%s\n", g_line);
                last_printed = lno;
                after_rem--;
            } else if (opt_before > 0) {
                size_t clen = llen < (CTX_LINE_CAP - 1) ? llen : (CTX_LINE_CAP - 1);
                memcpy(g_ctx[ctx_head], g_line, clen);
                g_ctx[ctx_head][clen] = '\0';
                g_ctx_no[ctx_head] = lno;
                ctx_head = (ctx_head + 1) % MAX_CTX;
                if (ctx_count < opt_before)
                    ctx_count++;
            }
        }
    }

    if (opt_list_no && matches == 0) {
        printf("%s\n", label ? label : "(standard input)");
    } else if (opt_count && !opt_quiet && !opt_list && !opt_list_no) {
        if (show_name && label)
            printf("%s:", label);
        printf("%lu\n", matches);
    }
    return matches > 0;
}

static void grep_file_path(const char *path, int show_name)
{
    int fd;
    if (strcmp(path, "-") == 0) {
        grep_fd(0, "(standard input)", show_name);
        return;
    }
    fd = open(path, O_RDONLY);
    if (fd < 0) {
        if (!opt_silent)
            fprintf(stderr, "grep: %s: cannot open\n", path);
        g_any_error = 1;
        return;
    }
    grep_fd(fd, path, show_name);
    close(fd);
}

static void grep_walk(int depth, int show_name)
{
    DIR *d;
    struct dirent *de;
    size_t saved_len;

    if (depth > MAX_DEPTH)
        return;
    if (stat(g_path, &g_st) < 0) {
        if (!opt_silent)
            fprintf(stderr, "grep: %s: cannot stat\n", g_path);
        g_any_error = 1;
        return;
    }
    if (S_ISREG(g_st.st_mode)) {
        grep_file_path(g_path, show_name);
        return;
    }
    if (!S_ISDIR(g_st.st_mode))
        return;

    d = opendir(g_path);
    if (!d) {
        if (!opt_silent)
            fprintf(stderr, "grep: %s: cannot open directory\n", g_path);
        g_any_error = 1;
        return;
    }
    saved_len = strlen(g_path);
    while ((de = readdir(d)) != NULL) {
        size_t nlen;
        int need_slash;
        if (de->d_name[0] == '.' &&
            (de->d_name[1] == '\0' || (de->d_name[1] == '.' && de->d_name[2] == '\0')))
            continue;
        nlen = strlen(de->d_name);
        need_slash = (saved_len > 0 && g_path[saved_len - 1] != '/') ? 1 : 0;
        if (saved_len + (size_t)need_slash + nlen + 1 >= sizeof(g_path))
            continue;
        if (need_slash)
            g_path[saved_len] = '/';
        memcpy(g_path + saved_len + need_slash, de->d_name, nlen + 1);
        grep_walk(depth + 1, show_name);
        g_path[saved_len] = '\0';
    }
    closedir(d);
}

static long parse_nonneg(const char *s, const char *flag)
{
    long v = 0;
    const char *p = s;
    if (!p || !*p) {
        fprintf(stderr, "grep: %s requires a numeric argument\n", flag);
        exit(2);
    }
    while (*p) {
        if (*p < '0' || *p > '9') {
            fprintf(stderr, "grep: invalid number '%s' for %s\n", s, flag);
            exit(2);
        }
        v = v * 10 + (*p - '0');
        p++;
    }
    return v;
}

int main(int argc, char **argv)
{
    int i = 1;
    int nfiles;
    int show_name;

    /* If invoked as fgrep, default to fixed literal mode. */
    if (argc > 0 && argv[0]) {
        const char *base = strrchr(argv[0], '/');
        base = base ? base + 1 : argv[0];
        if (strcmp(base, "fgrep") == 0)
            opt_fixed = 1;
    }

    while (i < argc && argv[i][0] == '-' && argv[i][1] != '\0') {
        const char *arg = argv[i];
        size_t j;
        if (strcmp(arg, "--") == 0) {
            i++;
            break;
        }
        for (j = 1; arg[j] != '\0'; j++) {
            char c = arg[j];
            const char *val;
            switch (c) {
            case 'E': /* Henry Spencer regex is already ERE */ break;
            case 'F': opt_fixed = 1; break;
            case 'i': opt_icase = 1; break;
            case 'v': opt_invert = 1; break;
            case 'n': opt_lineno = 1; break;
            case 'c': opt_count = 1; break;
            case 'l': opt_list = 1; opt_list_no = 0; break;
            case 'L': opt_list_no = 1; opt_list = 0; break;
            case 'q': opt_quiet = 1; break;
            case 's': opt_silent = 1; break;
            case 'H': opt_fname = 1; break;
            case 'h': opt_fname = -1; break;
            case 'r':
            case 'R': opt_recur = 1; break;
            case 'w': opt_word = 1; break;
            case 'e':
                if (arg[j + 1] != '\0') {
                    val = arg + j + 1;
                } else if (i + 1 < argc) {
                    val = argv[++i];
                } else {
                    usage();
                    return 2;
                }
                add_pattern(val);
                j = strlen(arg) - 1;
                break;
            case 'm':
            case 'A':
            case 'B':
            case 'C': {
                long n;
                char flg[3];
                flg[0] = '-'; flg[1] = c; flg[2] = '\0';
                if (arg[j + 1] != '\0') {
                    val = arg + j + 1;
                } else if (i + 1 < argc) {
                    val = argv[++i];
                } else {
                    usage();
                    return 2;
                }
                n = parse_nonneg(val, flg);
                if (c == 'm') {
                    opt_max = n;
                } else {
                    int cn = (n > MAX_CTX) ? MAX_CTX : (int)n;
                    if (c == 'A') opt_after = cn;
                    else if (c == 'B') opt_before = cn;
                    else { opt_before = cn; opt_after = cn; }
                }
                j = strlen(arg) - 1;
                break;
            }
            default:
                fprintf(stderr, "grep: invalid option -%c\n", c);
                usage();
                return 2;
            }
        }
        i++;
    }

    if (g_npats == 0) {
        if (i >= argc)
            usage();
        add_pattern(argv[i++]);
    }

    compile_patterns();

    nfiles = argc - i;
    if (opt_fname == 1)
        show_name = 1;
    else if (opt_fname == -1)
        show_name = 0;
    else
        show_name = (nfiles > 1 || opt_recur) ? 1 : 0;

    if (nfiles == 0) {
        if (opt_recur) {
            strcpy(g_path, ".");
            grep_walk(0, show_name);
        } else {
            grep_fd(0, NULL, show_name);
        }
    } else {
        for (; i < argc; i++) {
            if (strcmp(argv[i], "-") == 0) {
                grep_fd(0, "(standard input)", show_name);
                continue;
            }
            if (opt_recur) {
                size_t len = strlen(argv[i]);
                if (len >= sizeof(g_path)) {
                    if (!opt_silent)
                        fprintf(stderr, "grep: path too long: %s\n", argv[i]);
                    g_any_error = 1;
                    continue;
                }
                memcpy(g_path, argv[i], len + 1);
                grep_walk(0, show_name);
            } else {
                if (stat(argv[i], &g_st) == 0 && S_ISDIR(g_st.st_mode)) {
                    if (!opt_silent)
                        fprintf(stderr, "grep: %s: Is a directory\n", argv[i]);
                    g_any_error = 1;
                    continue;
                }
                grep_file_path(argv[i], show_name);
            }
        }
    }

    if (g_any_error && !g_any_match)
        return 2;
    return g_any_match ? 0 : 1;
}
