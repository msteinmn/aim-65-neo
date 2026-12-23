/* Modernized single-bank ls / la for AIM-65 NEO FUZIX (and host C99 builds).
 * Invoked as "la" (hard link /bin/la -> /bin/ls): defaults to -la.
 * Supports: -l, -a, -A, -R, -d, -1, -C, -t, -S, -r, -f, -h, -F, -i, -n, -o, -g, -u.
 * Zero ctime/localtime bloat (pure integer UTC calendar math); stack-safe for 65C816.
 */
#include <dirent.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <time.h>
#include <unistd.h>

#define MAX_PATH     512
#define MAX_DEPTH     16
#define MAX_ID_CACHE  32
#define TERM_COLS     80

typedef struct {
    char          *name;
    unsigned long  ino;
    unsigned long  size;
    unsigned long  mtime;
    unsigned int   mode;
    unsigned int   nlink;
    unsigned int   uid;
    unsigned int   gid;
    unsigned int   rdev;
    int            stat_ok;
} ls_ent_t;

typedef struct {
    unsigned int id;
    char         name[16];
} id_ent_t;

/* Options */
static int opt_long    = 0; /* -l */
static int opt_all     = 0; /* -a */
static int opt_almost  = 0; /* -A */
static int opt_recur   = 0; /* -R */
static int opt_dirself = 0; /* -d */
static int opt_one     = 0; /* -1 */
static int opt_cols    = 0; /* -C */
static int opt_time    = 0; /* -t */
static int opt_size    = 0; /* -S */
static int opt_rev     = 0; /* -r */
static int opt_nosort  = 0; /* -f */
static int opt_human   = 0; /* -h */
static int opt_class   = 0; /* -F */
static int opt_ino     = 0; /* -i */
static int opt_numid   = 0; /* -n */
static int opt_nogrp   = 0; /* -o */
static int opt_noown   = 0; /* -g */
static int opt_atime   = 0; /* -u */

static unsigned long g_now = 0;
static int           g_exit = 0;
static int           g_printed_any = 0;

/* Static BSS scratch */
static char        g_path[MAX_PATH];
static struct stat g_st;
static id_ent_t    g_users[MAX_ID_CACHE];
static int         g_nusers = -1;
static id_ent_t    g_groups[MAX_ID_CACHE];
static int         g_ngroups = -1;

static char *xstrdup(const char *s)
{
    size_t n = strlen(s) + 1;
    char *p = (char *)malloc(n);
    if (!p) {
        fprintf(stderr, "ls: out of memory\n");
        exit(2);
    }
    memcpy(p, s, n);
    return p;
}

static void load_id_file(const char *path, id_ent_t *tab, int *count)
{
    FILE *fp;
    char line[128];
    *count = 0;
    fp = fopen(path, "r");
    if (!fp)
        return;
    while (*count < MAX_ID_CACHE && fgets(line, (int)sizeof(line), fp)) {
        char *c1 = strchr(line, ':');
        char *c2, *c3;
        unsigned long id = 0;
        const char *p;
        size_t nlen;
        if (!c1) continue;
        c2 = strchr(c1 + 1, ':');
        if (!c2) continue;
        c3 = strchr(c2 + 1, ':');
        if (!c3) continue;
        p = c2 + 1;
        if (p == c3) continue;
        while (p < c3 && *p >= '0' && *p <= '9') {
            id = id * 10UL + (unsigned long)(*p - '0');
            p++;
        }
        if (p != c3) continue;
        nlen = (size_t)(c1 - line);
        if (nlen >= sizeof(tab[0].name))
            nlen = sizeof(tab[0].name) - 1;
        memcpy(tab[*count].name, line, nlen);
        tab[*count].name[nlen] = '\0';
        tab[*count].id = (unsigned int)id;
        (*count)++;
    }
    fclose(fp);
}

static const char *lookup_uid(unsigned int uid, char *buf, size_t cap)
{
    int i;
    if (!opt_numid) {
        if (g_nusers < 0)
            load_id_file("/etc/passwd", g_users, &g_nusers);
        for (i = 0; i < g_nusers; i++) {
            if (g_users[i].id == uid)
                return g_users[i].name;
        }
    }
    (void)cap;
    sprintf(buf, "%u", uid);
    return buf;
}

static const char *lookup_gid(unsigned int gid, char *buf, size_t cap)
{
    int i;
    if (!opt_numid) {
        if (g_ngroups < 0)
            load_id_file("/etc/group", g_groups, &g_ngroups);
        for (i = 0; i < g_ngroups; i++) {
            if (g_groups[i].id == gid)
                return g_groups[i].name;
        }
    }
    (void)cap;
    sprintf(buf, "%u", gid);
    return buf;
}

static void fmt_mode(unsigned int m, char out[11])
{
    if (S_ISDIR(m))      out[0] = 'd';
    else if (S_ISCHR(m)) out[0] = 'c';
    else if (S_ISBLK(m)) out[0] = 'b';
#ifdef S_ISFIFO
    else if (S_ISFIFO(m)) out[0] = 'p';
#endif
#ifdef S_ISLNK
    else if (S_ISLNK(m)) out[0] = 'l';
#endif
    else                 out[0] = '-';

    out[1] = (m & 0400) ? 'r' : '-';
    out[2] = (m & 0200) ? 'w' : '-';
    out[3] = (m & 0100) ? ((m & 04000) ? 's' : 'x') : ((m & 04000) ? 'S' : '-');
    out[4] = (m & 0040) ? 'r' : '-';
    out[5] = (m & 0020) ? 'w' : '-';
    out[6] = (m & 0010) ? ((m & 02000) ? 's' : 'x') : ((m & 02000) ? 'S' : '-');
    out[7] = (m & 0004) ? 'r' : '-';
    out[8] = (m & 0002) ? 'w' : '-';
    out[9] = (m & 0001) ? ((m & 01000) ? 't' : 'x') : ((m & 01000) ? 'T' : '-');
    out[10] = '\0';
}

/* Pure integer UTC calendar conversion (Howard Hinnant civil_from_days). */
static void fmt_time(unsigned long ts, char out[32])
{
    static const char *mon_names[12] = {
        "Jan","Feb","Mar","Apr","May","Jun",
        "Jul","Aug","Sep","Oct","Nov","Dec"
    };
    unsigned long days = ts / 86400UL;
    unsigned long rem  = ts % 86400UL;
    unsigned int  hh   = (unsigned int)(rem / 3600UL);
    unsigned int  mm   = (unsigned int)((rem % 3600UL) / 60UL);
    long z = (long)days + 719468L;
    long era = (z >= 0 ? z : z - 146096L) / 146097L;
    unsigned long doe = (unsigned long)(z - era * 146097L);
    unsigned long yoe = (doe - doe / 1460UL + doe / 36524UL - doe / 146096UL) / 365UL;
    long y = (long)yoe + era * 400L;
    unsigned long doy = doe - (365UL * yoe + yoe / 4UL - yoe / 100UL);
    unsigned long mp  = (5UL * doy + 2UL) / 153UL;
    unsigned int  d   = (unsigned int)(doy - (153UL * mp + 2UL) / 5UL + 1UL);
    unsigned int  mo  = (unsigned int)(mp < 10UL ? mp + 3UL : mp - 9UL);
    int recent;

    if (mo <= 2)
        y += 1;

    /* Show HH:MM if within ~180 days of now, else YYYY. */
    recent = (g_now > 0 && ((ts <= g_now && g_now - ts < 15552000UL) || (ts > g_now && ts - g_now <= 3600UL)));
    if (y < 0) y = 0;
    if (y > 9999L) y = 9999L;
    if (recent)
        sprintf(out, "%s %2u %02u:%02u", mon_names[mo - 1], d, hh, mm);
    else
        sprintf(out, "%s %2u  %4ld", mon_names[mo - 1], d, y);
}

static void fmt_size_human(unsigned long sz, char out[24])
{
    static const char units[] = "KMGT";
    unsigned long val = sz;
    unsigned long rem = 0;
    int u = -1;

    if (sz < 1024UL) {
        sprintf(out, "%lu", sz);
        return;
    }
    while (val >= 1024UL && u < 3) {
        rem = val % 1024UL;
        val /= 1024UL;
        u++;
    }
    if (val < 10UL) {
        unsigned long tenths = (rem * 10UL + 512UL) / 1024UL;
        if (tenths >= 10UL) {
            val++;
            tenths = 0;
        }
        sprintf(out, "%lu.%lu%c", val, tenths, units[u]);
    } else {
        sprintf(out, "%lu%c", val, units[u]);
    }
}

static char classify_ch(const ls_ent_t *e)
{
    if (!opt_class || !e->stat_ok)
        return '\0';
    if (S_ISDIR(e->mode)) return '/';
#ifdef S_ISFIFO
    if (S_ISFIFO(e->mode)) return '|';
#endif
#ifdef S_ISLNK
    if (S_ISLNK(e->mode)) return '@';
#endif
    if (S_ISREG(e->mode) && (e->mode & 0111)) return '*';
    return '\0';
}

static int cmp_ent(const ls_ent_t *a, const ls_ent_t *b)
{
    int r = 0;
    if (opt_size) {
        if (a->size != b->size)
            r = (a->size > b->size) ? -1 : 1;
    } else if (opt_time) {
        if (a->mtime != b->mtime)
            r = (a->mtime > b->mtime) ? -1 : 1;
    }
    if (r == 0)
        r = strcmp(a->name, b->name);
    return opt_rev ? -r : r;
}

/* Iterative shell sort (Ciura gaps) — zero recursion on 65C816 Bank-0 stack. */
static void sort_ents(ls_ent_t *arr, size_t n)
{
    static const size_t gaps[] = { 301, 132, 57, 23, 10, 4, 1 };
    size_t g, i, j;

    if (opt_nosort || n < 2)
        return;
    for (g = 0; g < sizeof(gaps) / sizeof(gaps[0]); g++) {
        size_t gap = gaps[g];
        for (i = gap; i < n; i++) {
            ls_ent_t tmp = arr[i];
            j = i;
            while (j >= gap && cmp_ent(&arr[j - gap], &tmp) > 0) {
                arr[j] = arr[j - gap];
                j -= gap;
            }
            arr[j] = tmp;
        }
    }
}

static void fill_stat(ls_ent_t *e, const struct stat *st)
{
    e->ino     = (unsigned long)st->st_ino;
    e->size    = (st->st_size >= 0) ? (unsigned long)st->st_size : 0UL;
    e->mtime   = (unsigned long)(opt_atime ? st->st_atime : st->st_mtime);
    e->mode    = (unsigned int)st->st_mode;
    e->nlink   = (unsigned int)st->st_nlink;
    e->uid     = (unsigned int)st->st_uid;
    e->gid     = (unsigned int)st->st_gid;
    e->rdev    = (unsigned int)st->st_rdev;
    e->stat_ok = 1;
}

static void print_long_entry(const ls_ent_t *e)
{
    static char mbuf[11], tbuf[32], ubuf[24], gbuf[24], sbuf[24];
    const char *uname, *gname;
    char clf = classify_ch(e);
    if (opt_ino)
        printf("%5lu ", e->ino);

    fmt_mode(e->mode, mbuf);
    printf("%s %3u ", mbuf, e->nlink);

    if (!opt_noown) {
        uname = lookup_uid(e->uid, ubuf, sizeof(ubuf));
        printf("%-8s ", uname);
    }
    if (!opt_nogrp) {
        gname = lookup_gid(e->gid, gbuf, sizeof(gbuf));
        printf("%-8s ", gname);
    }

    if (S_ISCHR(e->mode) || S_ISBLK(e->mode)) {
        sprintf(sbuf, "%3u, %3u", (e->rdev >> 8) & 0xffU, e->rdev & 0xffU);
        printf("%8s ", sbuf);
    } else if (opt_human) {
        fmt_size_human(e->size, sbuf);
        printf("%6s ", sbuf);
    } else {
        printf("%8lu ", e->size);
    }

    fmt_time(e->mtime, tbuf);
    printf("%s %s", tbuf, e->name);
    if (clf)
        putchar(clf);
    putchar('\n');
}

static void print_entries(const ls_ent_t *ents, size_t n, int show_total)
{
    size_t i;

    if (opt_long) {
        if (show_total) {
            unsigned long blks = 0;
            for (i = 0; i < n; i++) {
                if (ents[i].stat_ok &&
                    !S_ISCHR(ents[i].mode) &&
                    !S_ISBLK(ents[i].mode)) {
                    blks += (ents[i].size + 511UL) / 512UL;
                }
            }
            printf("total %lu\n", blks);
        }
        for (i = 0; i < n; i++)
            print_long_entry(&ents[i]);
        return;
    }

    if (opt_cols && !opt_one && n > 0) {
        size_t maxw = 0, ncols, nrows, r, c;
        for (i = 0; i < n; i++) {
            size_t w = strlen(ents[i].name) + (classify_ch(&ents[i]) ? 1U : 0U);
            if (opt_ino) w += 6U;
            if (w > maxw) maxw = w;
        }
        maxw += 2U;
        ncols = (maxw < TERM_COLS) ? (TERM_COLS / maxw) : 1U;
        if (ncols < 1U) ncols = 1U;
        nrows = (n + ncols - 1U) / ncols;
        for (r = 0; r < nrows; r++) {
            for (c = 0; c < ncols; c++) {
                size_t idx = c * nrows + r;
                char clf;
                size_t len;
                if (idx >= n)
                    continue;
                clf = classify_ch(&ents[idx]);
                len = strlen(ents[idx].name) + (clf ? 1U : 0U);
                if (opt_ino) {
                    printf("%5lu ", ents[idx].ino);
                    len += 6U;
                }
                fputs(ents[idx].name, stdout);
                if (clf) putchar(clf);
                if (c + 1 < ncols && (c + 1) * nrows + r < n) {
                    size_t pad = (maxw > len) ? (maxw - len) : 1U;
                    while (pad--) putchar(' ');
                }
            }
            putchar('\n');
        }
        return;
    }

    for (i = 0; i < n; i++) {
        char clf = classify_ch(&ents[i]);
        if (opt_ino)
            printf("%5lu ", ents[i].ino);
        fputs(ents[i].name, stdout);
        if (clf) putchar(clf);
        putchar('\n');
    }
}

static void free_ents(ls_ent_t *ents, size_t n)
{
    size_t i;
    for (i = 0; i < n; i++)
        free(ents[i].name);
    free(ents);
}

static void list_dir_path(int show_header, int depth)
{
    DIR *d;
    struct dirent *de;
    ls_ent_t *ents = NULL;
    size_t n = 0, cap = 0, i;
    size_t saved_len;
    int need_stat = opt_long || opt_time || opt_size || opt_class || opt_recur;

    if (depth > MAX_DEPTH)
        return;

    d = opendir(g_path);
    if (!d) {
        fprintf(stderr, "ls: %s: cannot open directory\n", g_path);
        g_exit = 1;
        return;
    }

    saved_len = strlen(g_path);
    while ((de = readdir(d)) != NULL) {
        const char *nm = de->d_name;
        int is_dot = (nm[0] == '.' && (nm[1] == '\0' || (nm[1] == '.' && nm[2] == '\0')));
        ls_ent_t e;

        if (nm[0] == '.') {
            if (!opt_all && !(opt_almost && !is_dot))
                continue;
        }

        if (n >= cap) {
            size_t ncap = (cap == 0) ? 32 : cap * 2;
            ls_ent_t *tmp = (ls_ent_t *)realloc(ents, ncap * sizeof(ls_ent_t));
            if (!tmp) {
                fprintf(stderr, "ls: out of memory\n");
                closedir(d);
                free_ents(ents, n);
                exit(2);
            }
            ents = tmp;
            cap = ncap;
        }

        memset(&e, 0, sizeof(e));
        e.name = xstrdup(nm);
        e.ino  = (unsigned long)de->d_ino;

        if (need_stat) {
            size_t nlen = strlen(nm);
            int need_slash = (saved_len > 0 && g_path[saved_len - 1] != '/') ? 1 : 0;
            if (saved_len + (size_t)need_slash + nlen + 1 < sizeof(g_path)) {
                if (need_slash)
                    g_path[saved_len] = '/';
                memcpy(g_path + saved_len + need_slash, nm, nlen + 1);
                if (stat(g_path, &g_st) == 0)
                    fill_stat(&e, &g_st);
                g_path[saved_len] = '\0';
            }
        }
        ents[n++] = e;
    }
    closedir(d);

    sort_ents(ents, n);

    if (g_printed_any)
        putchar('\n');
    if (show_header || opt_recur)
        printf("%s:\n", g_path);
    print_entries(ents, n, 1);
    g_printed_any = 1;

    if (opt_recur) {
        for (i = 0; i < n; i++) {
            const char *nm = ents[i].name;
            size_t nlen;
            int need_slash;
            if (!ents[i].stat_ok || !S_ISDIR(ents[i].mode))
                continue;
            if (nm[0] == '.' && (nm[1] == '\0' || (nm[1] == '.' && nm[2] == '\0')))
                continue;
            nlen = strlen(nm);
            need_slash = (saved_len > 0 && g_path[saved_len - 1] != '/') ? 1 : 0;
            if (saved_len + (size_t)need_slash + nlen + 1 >= sizeof(g_path))
                continue;
            if (need_slash)
                g_path[saved_len] = '/';
            memcpy(g_path + saved_len + need_slash, nm, nlen + 1);
            list_dir_path(1, depth + 1);
            g_path[saved_len] = '\0';
        }
    }

    free_ents(ents, n);
}

static void usage(void)
{
    fprintf(stderr, "Usage: ls [-1ACFMRSadfghilnortu] [file...]\n");
    exit(2);
}

int main(int argc, char **argv)
{
    int i = 1;
    time_t now;
    ls_ent_t *files = NULL, *dirs = NULL;
    size_t nfiles = 0, ndirs = 0, k;

    /* Multi-call support: invoked as "la" defaults to -la. */
    if (argc > 0 && argv[0]) {
        const char *base = strrchr(argv[0], '/');
        base = base ? base + 1 : argv[0];
        if (strcmp(base, "la") == 0) {
            opt_long = 1;
            opt_all = 1;
        }
    }

    if (!opt_long) {
        if (isatty(1))
            opt_cols = 1;
        else
            opt_one = 1;
    }

    while (i < argc && argv[i][0] == '-' && argv[i][1] != '\0') {
        const char *arg = argv[i];
        size_t j;
        if (strcmp(arg, "--") == 0) {
            i++;
            break;
        }
        for (j = 1; arg[j] != '\0'; j++) {
            switch (arg[j]) {
            case 'l': opt_long = 1; opt_one = 0; opt_cols = 0; break;
            case '1': opt_one = 1; opt_long = 0; opt_cols = 0; break;
            case 'C': opt_cols = 1; opt_long = 0; opt_one = 0; break;
            case 'a': opt_all = 1; break;
            case 'A': opt_almost = 1; break;
            case 'R': opt_recur = 1; break;
            case 'd': opt_dirself = 1; break;
            case 't': opt_time = 1; opt_size = 0; break;
            case 'S': opt_size = 1; opt_time = 0; break;
            case 'r': opt_rev = 1; break;
            case 'f': opt_nosort = 1; opt_all = 1; opt_long = 0; break;
            case 'h': opt_human = 1; break;
            case 'F': opt_class = 1; break;
            case 'i': opt_ino = 1; break;
            case 'n': opt_numid = 1; opt_long = 1; opt_one = 0; opt_cols = 0; break;
            case 'o': opt_nogrp = 1; opt_long = 1; opt_one = 0; opt_cols = 0; break;
            case 'g': opt_noown = 1; opt_long = 1; opt_one = 0; opt_cols = 0; break;
            case 'u': opt_atime = 1; break;
            default:
                fprintf(stderr, "ls: invalid option -%c\n", arg[j]);
                usage();
                return 2;
            }
        }
        i++;
    }

    now = time(NULL);
    g_now = (now > 0) ? (unsigned long)now : 0UL;

    if (i >= argc) {
        if (opt_dirself) {
            ls_ent_t e;
            memset(&e, 0, sizeof(e));
            e.name = ".";
            if (stat(".", &g_st) == 0)
                fill_stat(&e, &g_st);
            print_entries(&e, 1, 0);
        } else {
            strcpy(g_path, ".");
            list_dir_path(0, 0);
        }
        return g_exit;
    }

    {
        size_t total_args = (size_t)(argc - i);
        files = (ls_ent_t *)calloc(total_args, sizeof(ls_ent_t));
        dirs  = (ls_ent_t *)calloc(total_args, sizeof(ls_ent_t));
        if (!files || !dirs) {
            fprintf(stderr, "ls: out of memory\n");
            return 2;
        }
        for (; i < argc; i++) {
            ls_ent_t e;
            memset(&e, 0, sizeof(e));
            if (stat(argv[i], &g_st) < 0) {
                fprintf(stderr, "ls: %s: No such file or directory\n", argv[i]);
                g_exit = 1;
                continue;
            }
            e.name = xstrdup(argv[i]);
            fill_stat(&e, &g_st);
            if (!opt_dirself && S_ISDIR(g_st.st_mode))
                dirs[ndirs++] = e;
            else
                files[nfiles++] = e;
        }

        if (nfiles > 0) {
            sort_ents(files, nfiles);
            print_entries(files, nfiles, 0);
            g_printed_any = 1;
        }
        if (ndirs > 0) {
            int show_hdr = (nfiles > 0 || ndirs > 1 || opt_recur) ? 1 : 0;
            sort_ents(dirs, ndirs);
            for (k = 0; k < ndirs; k++) {
                size_t len = strlen(dirs[k].name);
                if (len >= sizeof(g_path)) {
                    fprintf(stderr, "ls: path too long: %s\n", dirs[k].name);
                    g_exit = 1;
                    continue;
                }
                memcpy(g_path, dirs[k].name, len + 1);
                list_dir_path(show_hdr, 0);
            }
        }
        free_ents(files, nfiles);
        free_ents(dirs, ndirs);
    }

    return g_exit;
}
