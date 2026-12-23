/* Modernized read-only POSIX-style find for AIM-65 NEO FUZIX (and host C99 builds).
 * Supports: -name, -iname, -path, -ipath, -type f|d|c|b|p, -maxdepth N, -mindepth N,
 *           -size [+|-]N[c|k|b], -empty, -print, -ls, -a/-and, ! / -not.
 * Stack-safe for 65C816 Bank-0: recursive walk mutates static g_path in place.
 */
#include <dirent.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/types.h>

#define MAX_ROOTS   16
#define MAX_PREDS   16
#define MAX_PATH   512
#define MAX_DEPTH   24

enum {
    PRED_NAME = 1,
    PRED_INAME,
    PRED_PATH,
    PRED_IPATH,
    PRED_TYPE,
    PRED_SIZE,
    PRED_EMPTY
};

typedef struct {
    int           kind;
    int           neg;
    const char   *str;
    char          type_ch;
    int           size_cmp; /* -1: <, 0: ==, 1: > */
    unsigned long size_bytes;
} pred_t;

static pred_t g_preds[MAX_PREDS];
static int    g_npreds = 0;
static int    g_maxdepth = -1;
static int    g_mindepth = 0;
static int    g_act_ls = 0;
static int    g_exit = 0;

/* Static BSS scratch (keeps Bank-0 call stack tiny during recursion) */
static char        g_path[MAX_PATH];
static struct stat g_st;

static char ascii_low(char c)
{
    if (c >= 'A' && c <= 'Z')
        return (char)(c - 'A' + 'a');
    return c;
}

static int ch_eq(char a, char b, int icase)
{
    if (icase)
        return ascii_low(a) == ascii_low(b);
    return a == b;
}

/* Iterative-safe glob matcher supporting *, ?, and [abc]/[!a-z] classes. */
static int glob_match(const char *pat, const char *str, int icase)
{
    const char *star_p = NULL;
    const char *star_s = NULL;

    while (*str) {
        if (*pat == '*') {
            star_p = pat++;
            star_s = str;
        } else if (*pat == '?') {
            pat++;
            str++;
        } else if (*pat == '[') {
            const char *p = pat + 1;
            int inv = 0, ok = 0;
            char sc = icase ? ascii_low(*str) : *str;
            if (*p == '!' || *p == '^') {
                inv = 1;
                p++;
            }
            while (*p && *p != ']') {
                char lo = icase ? ascii_low(*p) : *p;
                if (p[1] == '-' && p[2] && p[2] != ']') {
                    char hi = icase ? ascii_low(p[2]) : p[2];
                    if (sc >= lo && sc <= hi)
                        ok = 1;
                    p += 3;
                } else {
                    if (sc == lo)
                        ok = 1;
                    p++;
                }
            }
            if (*p == ']') {
                if (inv) ok = !ok;
                if (ok) {
                    pat = p + 1;
                    str++;
                    continue;
                }
            } else if (ch_eq('[', *str, icase)) {
                pat++;
                str++;
                continue;
            }
            if (star_p) {
                pat = star_p + 1;
                str = ++star_s;
            } else {
                return 0;
            }
        } else if (*pat == '\\' && pat[1]) {
            pat++;
            if (ch_eq(*pat, *str, icase)) {
                pat++;
                str++;
            } else if (star_p) {
                pat = star_p + 1;
                str = ++star_s;
            } else {
                return 0;
            }
        } else if (ch_eq(*pat, *str, icase)) {
            pat++;
            str++;
        } else if (star_p) {
            pat = star_p + 1;
            str = ++star_s;
        } else {
            return 0;
        }
    }
    while (*pat == '*')
        pat++;
    return *pat == '\0';
}

static const char *base_name(const char *p)
{
    const char *s = strrchr(p, '/');
    return (s && s[1]) ? (s + 1) : p;
}

static int is_dir_empty(const char *path)
{
    DIR *d = opendir(path);
    struct dirent *de;
    int empty = 1;
    if (!d)
        return 0;
    while ((de = readdir(d)) != NULL) {
        if (de->d_name[0] == '.' &&
            (de->d_name[1] == '\0' || (de->d_name[1] == '.' && de->d_name[2] == '\0')))
            continue;
        empty = 0;
        break;
    }
    closedir(d);
    return empty;
}

static int eval_pred(const pred_t *pr, const char *path, const struct stat *st)
{
    unsigned int m = (unsigned int)st->st_mode;
    unsigned long sz = (st->st_size >= 0) ? (unsigned long)st->st_size : 0UL;
    int r = 0;

    switch (pr->kind) {
    case PRED_NAME:
        r = glob_match(pr->str, base_name(path), 0);
        break;
    case PRED_INAME:
        r = glob_match(pr->str, base_name(path), 1);
        break;
    case PRED_PATH:
        r = glob_match(pr->str, path, 0);
        break;
    case PRED_IPATH:
        r = glob_match(pr->str, path, 1);
        break;
    case PRED_TYPE:
        if (pr->type_ch == 'f')      r = S_ISREG(m);
        else if (pr->type_ch == 'd') r = S_ISDIR(m);
        else if (pr->type_ch == 'c') r = S_ISCHR(m);
        else if (pr->type_ch == 'b') r = S_ISBLK(m);
#ifdef S_ISFIFO
        else if (pr->type_ch == 'p') r = S_ISFIFO(m);
#endif
#ifdef S_ISLNK
        else if (pr->type_ch == 'l') r = S_ISLNK(m);
#endif
        break;
    case PRED_SIZE:
        if (pr->size_cmp > 0)      r = (sz > pr->size_bytes);
        else if (pr->size_cmp < 0) r = (sz < pr->size_bytes);
        else                       r = (sz == pr->size_bytes);
        break;
    case PRED_EMPTY:
        if (S_ISREG(m))      r = (sz == 0UL);
        else if (S_ISDIR(m)) r = is_dir_empty(path);
        break;
    }
    return pr->neg ? !r : r;
}

static int matches_all(const char *path, const struct stat *st)
{
    int i;
    for (i = 0; i < g_npreds; i++) {
        if (!eval_pred(&g_preds[i], path, st))
            return 0;
    }
    return 1;
}

static void print_entry(const char *path, const struct stat *st)
{
    if (!g_act_ls) {
        printf("%s\n", path);
        return;
    }
    {
        unsigned int m = (unsigned int)st->st_mode;
        char mbuf[11];
        mbuf[0] = S_ISDIR(m) ? 'd' : S_ISCHR(m) ? 'c' : S_ISBLK(m) ? 'b' : '-';
        mbuf[1] = (m & 0400) ? 'r' : '-';
        mbuf[2] = (m & 0200) ? 'w' : '-';
        mbuf[3] = (m & 0100) ? 'x' : '-';
        mbuf[4] = (m & 0040) ? 'r' : '-';
        mbuf[5] = (m & 0020) ? 'w' : '-';
        mbuf[6] = (m & 0010) ? 'x' : '-';
        mbuf[7] = (m & 0004) ? 'r' : '-';
        mbuf[8] = (m & 0002) ? 'w' : '-';
        mbuf[9] = (m & 0001) ? 'x' : '-';
        mbuf[10] = '\0';
        printf("%5lu %s %2u %8lu %s\n",
               (unsigned long)st->st_ino, mbuf, (unsigned int)st->st_nlink,
               (st->st_size >= 0) ? (unsigned long)st->st_size : 0UL, path);
    }
}

static void walk(int depth)
{
    DIR *d;
    struct dirent *de;
    size_t saved_len;
    int is_dir;

    if (depth > MAX_DEPTH)
        return;
    if (stat(g_path, &g_st) < 0) {
        fprintf(stderr, "find: %s: cannot stat\n", g_path);
        g_exit = 1;
        return;
    }
    is_dir = S_ISDIR(g_st.st_mode);

    if (depth >= g_mindepth && matches_all(g_path, &g_st))
        print_entry(g_path, &g_st);

    if (!is_dir)
        return;
    if (g_maxdepth >= 0 && depth >= g_maxdepth)
        return;

    d = opendir(g_path);
    if (!d) {
        fprintf(stderr, "find: %s: cannot open directory\n", g_path);
        g_exit = 1;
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
        walk(depth + 1);
        g_path[saved_len] = '\0';
    }
    closedir(d);
}

static int parse_int(const char *s, int *out)
{
    long v = 0;
    if (!s || !*s) return 0;
    while (*s) {
        if (*s < '0' || *s > '9') return 0;
        v = v * 10 + (*s - '0');
        s++;
    }
    *out = (int)v;
    return 1;
}

static int parse_size_spec(const char *s, int *cmp_out, unsigned long *bytes_out)
{
    unsigned long v = 0, mult = 512UL;
    int cmp = 0;
    if (!s || !*s) return 0;
    if (*s == '+') { cmp = 1; s++; }
    else if (*s == '-') { cmp = -1; s++; }
    if (*s < '0' || *s > '9') return 0;
    while (*s >= '0' && *s <= '9') {
        v = v * 10UL + (unsigned long)(*s - '0');
        s++;
    }
    if (*s == 'c' && s[1] == '\0')      mult = 1UL;
    else if (*s == 'k' && s[1] == '\0') mult = 1024UL;
    else if (*s == 'b' && s[1] == '\0') mult = 512UL;
    else if (*s != '\0')                return 0;
    *cmp_out = cmp;
    *bytes_out = v * mult;
    return 1;
}

int main(int argc, char **argv)
{
    const char *roots[MAX_ROOTS];
    int nroots = 0, i;
    int pending_neg = 0;

    for (i = 1; i < argc; i++) {
        if (argv[i][0] == '-' || strcmp(argv[i], "!") == 0)
            break;
        if (nroots < MAX_ROOTS)
            roots[nroots++] = argv[i];
    }
    if (nroots == 0)
        roots[nroots++] = ".";

    for (; i < argc; i++) {
        const char *a = argv[i];
        if (strcmp(a, "-a") == 0 || strcmp(a, "-and") == 0) {
            continue;
        } else if (strcmp(a, "!") == 0 || strcmp(a, "-not") == 0) {
            pending_neg = !pending_neg;
            continue;
        } else if (strcmp(a, "-maxdepth") == 0 && i + 1 < argc) {
            if (!parse_int(argv[++i], &g_maxdepth)) {
                fprintf(stderr, "find: invalid -maxdepth %s\n", argv[i]);
                return 2;
            }
        } else if (strcmp(a, "-mindepth") == 0 && i + 1 < argc) {
            if (!parse_int(argv[++i], &g_mindepth)) {
                fprintf(stderr, "find: invalid -mindepth %s\n", argv[i]);
                return 2;
            }
        } else if (strcmp(a, "-print") == 0) {
            /* default */
        } else if (strcmp(a, "-ls") == 0) {
            g_act_ls = 1;
        } else {
            pred_t pr;
            memset(&pr, 0, sizeof(pr));
            pr.neg = pending_neg;
            pending_neg = 0;

            if (g_npreds >= MAX_PREDS) {
                fprintf(stderr, "find: too many predicates (max %d)\n", MAX_PREDS);
                return 2;
            }
            if (strcmp(a, "-name") == 0 && i + 1 < argc) {
                pr.kind = PRED_NAME;
                pr.str = argv[++i];
            } else if (strcmp(a, "-iname") == 0 && i + 1 < argc) {
                pr.kind = PRED_INAME;
                pr.str = argv[++i];
            } else if (strcmp(a, "-path") == 0 && i + 1 < argc) {
                pr.kind = PRED_PATH;
                pr.str = argv[++i];
            } else if (strcmp(a, "-ipath") == 0 && i + 1 < argc) {
                pr.kind = PRED_IPATH;
                pr.str = argv[++i];
            } else if (strcmp(a, "-type") == 0 && i + 1 < argc) {
                pr.kind = PRED_TYPE;
                pr.type_ch = argv[++i][0];
                if (!strchr("fdcbpl", pr.type_ch)) {
                    fprintf(stderr, "find: invalid -type %s\n", argv[i]);
                    return 2;
                }
            } else if (strcmp(a, "-size") == 0 && i + 1 < argc) {
                pr.kind = PRED_SIZE;
                if (!parse_size_spec(argv[++i], &pr.size_cmp, &pr.size_bytes)) {
                    fprintf(stderr, "find: invalid -size %s\n", argv[i]);
                    return 2;
                }
            } else if (strcmp(a, "-empty") == 0) {
                pr.kind = PRED_EMPTY;
            } else {
                fprintf(stderr, "find: unknown predicate %s\n", a);
                return 2;
            }
            g_preds[g_npreds++] = pr;
        }
    }

    if (pending_neg) {
        fprintf(stderr, "find: dangling negation operator\n");
        return 2;
    }

    for (i = 0; i < nroots; i++) {
        size_t len = strlen(roots[i]);
        if (len >= sizeof(g_path)) {
            fprintf(stderr, "find: path too long: %s\n", roots[i]);
            g_exit = 1;
            continue;
        }
        memcpy(g_path, roots[i], len + 1);
        walk(0);
    }
    return g_exit;
}
