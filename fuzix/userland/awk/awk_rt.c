#include "awk.h"
#include <errno.h>
#include <fcntl.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#define ARR_BUCKETS  16
#define RE_CACHE_SZ   8

/* Global VM/Compiler state */
awk_ins_t   g_code[AWK_MAX_CODE];
int         g_ncode = 0;
awk_const_t g_consts[AWK_MAX_CONSTS];
int         g_nconsts = 0;
awk_sym_t   g_syms[AWK_MAX_SYMS];
int         g_nsyms = 0;
awk_func_t  g_funcs[AWK_MAX_FUNCS];
int         g_nfuncs = 0;
awk_rule_t  g_rules[AWK_MAX_RULES];
int         g_nrules = 0;
int         g_sandbox = 0;
int         g_exiting = 0;
int         g_exit_code = 0;

/* Record & fields */
static awk_val_t g_fields[AWK_MAX_FIELDS + 1]; /* [0] is $0, [1..NF] are $1..$NF */
static int       g_nfields = 0;

/* Small LRU regex cache */
static awk_re_t  g_recache[RE_CACHE_SZ];
static int       g_recache_next = 0;

/* Output file redirection table */
typedef struct {
    char *path;
    int   fd;
} out_file_t;

static out_file_t g_outfiles[AWK_MAX_OUTFILES];

/* ---------------- POSIX I/O & Memory Helpers ---------------- */

void awk_write_all(int fd, const char *buf, size_t len)
{
    size_t off = 0;
    while (off < len) {
        ssize_t n = write(fd, buf + off, len - off);
        if (n < 0) {
            if (errno == EINTR)
                continue;
            return;
        }
        if (n == 0)
            return;
        off += (size_t)n;
    }
}

void awk_puts_fd(int fd, const char *s)
{
    if (s)
        awk_write_all(fd, s, strlen(s));
}

void awk_die(const char *msg)
{
    awk_puts_fd(2, "awk: ");
    awk_puts_fd(2, msg);
    awk_puts_fd(2, "\n");
    awk_out_close_all();
    exit(2);
}

void awk_die2(const char *a, const char *b)
{
    awk_puts_fd(2, "awk: ");
    awk_puts_fd(2, a);
    if (b) {
        awk_puts_fd(2, ": ");
        awk_puts_fd(2, b);
    }
    awk_puts_fd(2, "\n");
    awk_out_close_all();
    exit(2);
}

void *awk_xmalloc(size_t n)
{
    void *p = malloc(n ? n : 1);
    if (!p)
        awk_die("out of memory");
    return p;
}

void *awk_xrealloc(void *p, size_t n)
{
    void *q = realloc(p, n ? n : 1);
    if (!q)
        awk_die("out of memory");
    return q;
}

char *awk_xstrndup(const char *s, size_t n)
{
    char *p = (char *)awk_xmalloc(n + 1);
    if (n > 0 && s)
        memcpy(p, s, n);
    p[n] = '\0';
    return p;
}

/* ---------------- Value Operations ---------------- */

awk_val_t val_num(awk_num_t n)
{
    awk_val_t v;
    v.flags = VAL_NUM;
    v.num = n;
    v.str = NULL;
    v.len = 0;
    return v;
}

awk_val_t val_str(const char *s, size_t len)
{
    awk_val_t v;
    v.flags = VAL_STR;
    v.num = AWK_I32_TO_N(0);
    v.str = awk_xstrndup(s ? s : "", len);
    v.len = len;
    return v;
}

awk_val_t val_numstr(const char *s, size_t len)
{
    awk_val_t v;
    v.flags = VAL_STR | VAL_NUMSTR;
    v.num = AWK_I32_TO_N(0);
    v.str = awk_xstrndup(s ? s : "", len);
    v.len = len;
    if (awk_looks_numeric(v.str, &v.num))
        v.flags |= VAL_NUM;
    return v;
}

awk_val_t val_uninit(void)
{
    awk_val_t v;
    v.flags = VAL_NUM | VAL_STR | VAL_UNINIT;
    v.num = AWK_I32_TO_N(0);
    v.str = NULL;
    v.len = 0;
    return v;
}

awk_val_t val_copy(const awk_val_t *v)
{
    awk_val_t c = *v;
    if (v->str)
        c.str = awk_xstrndup(v->str, v->len);
    return c;
}

void val_free(awk_val_t *v)
{
    if (v->str) {
        free(v->str);
        v->str = NULL;
    }
    v->len = 0;
    v->flags = VAL_UNINIT;
}

awk_num_t val_to_num(const awk_val_t *v)
{
    if (v->flags & VAL_NUM)
        return v->num;
    if (v->str)
        return awk_str_to_num(v->str);
    return AWK_I32_TO_N(0);
}

const char *val_to_str(awk_val_t *v, const char *fmt, char *tmp, size_t tmp_cap, size_t *len_out)
{
    if (v->flags & VAL_UNINIT) {
        if (len_out) *len_out = 0;
        return "";
    }
    if ((v->flags & VAL_STR) && v->str) {
        if (len_out) *len_out = v->len;
        return v->str;
    }
    {
        size_t n = awk_fmt_num(v->num, fmt, tmp, tmp_cap);
        if (len_out) *len_out = n;
        return tmp;
    }
}

int val_truthy(const awk_val_t *v)
{
    if (v->flags & VAL_UNINIT)
        return 0;
    if ((v->flags & VAL_STR) && !(v->flags & VAL_NUM))
        return v->len > 0;
    if ((v->flags & VAL_NUM) && !(v->flags & VAL_STR))
        return AWK_CMP(v->num, AWK_I32_TO_N(0)) != 0;
    /* numstr: if numeric, test numeric != 0; else non-empty string */
    if (v->flags & VAL_NUM)
        return AWK_CMP(v->num, AWK_I32_TO_N(0)) != 0;
    return v->len > 0;
}

static int val_is_numeric_cmp(const awk_val_t *v)
{
    if (v->flags & VAL_UNINIT)
        return 1;
    if (v->flags & VAL_NUM)
        return 1;
    return 0;
}

int val_compare(awk_val_t *a, awk_val_t *b)
{
    if (val_is_numeric_cmp(a) && val_is_numeric_cmp(b) &&
        !((a->flags & VAL_UNINIT) && (b->flags & VAL_STR) && !(b->flags & VAL_NUM)) &&
        !((b->flags & VAL_UNINIT) && (a->flags & VAL_STR) && !(a->flags & VAL_NUM))) {
        return AWK_CMP(val_to_num(a), val_to_num(b));
    }
    {
        char ta[64], tb[64];
        size_t la = 0, lb = 0;
        const char *conv = (g_syms[BI_CONVFMT].val.str) ? g_syms[BI_CONVFMT].val.str : "%.6g";
        const char *sa = val_to_str(a, conv, ta, sizeof(ta), &la);
        const char *sb = val_to_str(b, conv, tb, sizeof(tb), &lb);
        size_t m = la < lb ? la : lb;
        int c = (m > 0) ? memcmp(sa, sb, m) : 0;
        if (c != 0)
            return c < 0 ? -1 : 1;
        return (la < lb) ? -1 : (la > lb) ? 1 : 0;
    }
}

/* ---------------- Symbols & Associative Arrays ---------------- */

int sym_find(const char *name)
{
    int i;
    for (i = 0; i < g_nsyms; i++) {
        if (strcmp(g_syms[i].name, name) == 0)
            return i;
    }
    return -1;
}

int sym_find_or_add(const char *name)
{
    int idx = sym_find(name);
    if (idx >= 0)
        return idx;
    if (g_nsyms >= AWK_MAX_SYMS)
        awk_die("too many variables");
    idx = g_nsyms++;
    memset(&g_syms[idx], 0, sizeof(g_syms[idx]));
    { size_t _n = strlen(name); if (_n >= AWK_MAX_NAME) _n = AWK_MAX_NAME - 1; memcpy(g_syms[idx].name, name, _n); g_syms[idx].name[_n] = '\0'; }
    g_syms[idx].val = val_uninit();
    return idx;
}

int func_find(const char *name)
{
    int i;
    for (i = 0; i < g_nfuncs; i++) {
        if (strcmp(g_funcs[i].name, name) == 0)
            return i;
    }
    return -1;
}

static unsigned int hash_str(const char *s)
{
    unsigned int h = 5381U;
    while (*s) {
        h = ((h << 5) + h) ^ (unsigned char)*s++;
    }
    return h;
}

awk_val_t *arr_get_ref(awk_arr_t *arr, const char *key, int create)
{
    unsigned int h;
    awk_hent_t *e;

    if (!arr->buckets) {
        if (!create)
            return NULL;
        arr->nbuckets = ARR_BUCKETS;
        arr->buckets = (awk_hent_t **)awk_xmalloc(arr->nbuckets * sizeof(awk_hent_t *));
        memset(arr->buckets, 0, arr->nbuckets * sizeof(awk_hent_t *));
    }
    h = hash_str(key) % (unsigned int)arr->nbuckets;
    for (e = arr->buckets[h]; e; e = e->next) {
        if (strcmp(e->key, key) == 0)
            return &e->val;
    }
    if (!create)
        return NULL;
    e = (awk_hent_t *)awk_xmalloc(sizeof(awk_hent_t));
    e->key = awk_xstrndup(key, strlen(key));
    e->val = val_uninit();
    e->next = arr->buckets[h];
    arr->buckets[h] = e;
    arr->count++;
    return &e->val;
}

int arr_has(const awk_arr_t *arr, const char *key)
{
    unsigned int h;
    awk_hent_t *e;
    if (!arr->buckets || arr->nbuckets == 0)
        return 0;
    h = hash_str(key) % (unsigned int)arr->nbuckets;
    for (e = arr->buckets[h]; e; e = e->next) {
        if (strcmp(e->key, key) == 0)
            return 1;
    }
    return 0;
}

void arr_del(awk_arr_t *arr, const char *key)
{
    unsigned int h;
    awk_hent_t **pp;
    if (!arr->buckets || arr->nbuckets == 0)
        return;
    h = hash_str(key) % (unsigned int)arr->nbuckets;
    pp = &arr->buckets[h];
    while (*pp) {
        awk_hent_t *e = *pp;
        if (strcmp(e->key, key) == 0) {
            *pp = e->next;
            free(e->key);
            val_free(&e->val);
            free(e);
            arr->count--;
            return;
        }
        pp = &e->next;
    }
}

void arr_clear(awk_arr_t *arr)
{
    size_t i;
    if (!arr->buckets)
        return;
    for (i = 0; i < arr->nbuckets; i++) {
        awk_hent_t *e = arr->buckets[i];
        while (e) {
            awk_hent_t *nx = e->next;
            free(e->key);
            val_free(&e->val);
            free(e);
            e = nx;
        }
        arr->buckets[i] = NULL;
    }
    arr->count = 0;
}

/* ---------------- Regex Cache & Match / Sub / Split ---------------- */

static void re_free_slot(awk_re_t *r)
{
    if (r->pat) {
        free(r->pat);
        r->pat = NULL;
    }
#ifdef AWK_HOST_BUILD
    if (r->ok) {
        regfree(&r->re);
        r->ok = 0;
    }
#else
    if (r->re) {
        free(r->re);
        r->re = NULL;
    }
#endif
}

static awk_re_t *re_compile_cached(const char *pat)
{
    int i;
    awk_re_t *slot;

    for (i = 0; i < RE_CACHE_SZ; i++) {
        if (g_recache[i].pat && strcmp(g_recache[i].pat, pat) == 0)
            return &g_recache[i];
    }
    slot = &g_recache[g_recache_next];
    g_recache_next = (g_recache_next + 1) % RE_CACHE_SZ;
    re_free_slot(slot);

#ifdef AWK_HOST_BUILD
    if (regcomp(&slot->re, pat, REG_EXTENDED) != 0)
        awk_die2("invalid regular expression", pat);
    slot->ok = 1;
#else
    slot->re = regcomp((char *)pat);
    if (!slot->re)
        awk_die2("invalid regular expression", pat);
#endif
    slot->pat = awk_xstrndup(pat, strlen(pat));
    return slot;
}

static int re_exec_at(awk_re_t *r, const char *text, int notbol, int *so_out, int *eo_out)
{
#ifdef AWK_HOST_BUILD
    regmatch_t pm[1];
    int eflags = notbol ? REG_NOTBOL : 0;
    if (regexec(&r->re, text, 1, pm, eflags) != 0)
        return 0;
    if (so_out) *so_out = (int)pm[0].rm_so;
    if (eo_out) *eo_out = (int)pm[0].rm_eo;
    return 1;
#else
    (void)notbol;
    if (!regexec(r->re, (char *)text))
        return 0;
    if (so_out) *so_out = (int)(r->re->startp[0] - (char *)text);
    if (eo_out) *eo_out = (int)(r->re->endp[0] - (char *)text);
    return 1;
#endif
}

int awk_re_match(const char *pat, const char *text, int *start_out, int *len_out)
{
    awk_re_t *r = re_compile_cached(pat ? pat : "");
    int so = 0, eo = 0;
    if (!re_exec_at(r, text ? text : "", 0, &so, &eo))
        return 0;
    if (start_out) *start_out = so + 1; /* 1-based for AWK match() */
    if (len_out)   *len_out = eo - so;
    return 1;
}

int awk_do_sub(const char *pat, const char *repl, const char *src, int is_gsub, char **out_str, size_t *out_len)
{
    awk_re_t *r = re_compile_cached(pat ? pat : "");
    const char *cur = src ? src : "";
    size_t slen = strlen(cur);
    size_t cap = slen + 64;
    char *buf = (char *)awk_xmalloc(cap);
    size_t len = 0;
    int count = 0;
    int notbol = 0;
    size_t pos = 0;

    while (pos <= slen) {
        int so = 0, eo = 0;
        const char *rp;
        if (!re_exec_at(r, cur + pos, notbol, &so, &eo))
            break;
        /* Copy prefix before match */
        if (so > 0) {
            while (len + (size_t)so + 1 > cap) { cap *= 2; buf = (char *)awk_xrealloc(buf, cap); }
            memcpy(buf + len, cur + pos, (size_t)so);
            len += (size_t)so;
        }
        /* Copy replacement expanding '&' and '\&' / '\\' */
        for (rp = repl ? repl : ""; *rp; rp++) {
            if (*rp == '\\' && (rp[1] == '&' || rp[1] == '\\')) {
                rp++;
                while (len + 2 > cap) { cap *= 2; buf = (char *)awk_xrealloc(buf, cap); }
                buf[len++] = *rp;
            } else if (*rp == '&') {
                size_t mlen = (size_t)(eo - so);
                while (len + mlen + 1 > cap) { cap *= 2; buf = (char *)awk_xrealloc(buf, cap); }
                if (mlen > 0)
                    memcpy(buf + len, cur + pos + (size_t)so, mlen);
                len += mlen;
            } else {
                while (len + 2 > cap) { cap *= 2; buf = (char *)awk_xrealloc(buf, cap); }
                buf[len++] = *rp;
            }
        }
        count++;
        pos += (size_t)eo;
        notbol = 1;

        if (!is_gsub)
            break;
        /* Prevent infinite loop on empty match */
        if (eo == so) {
            if (pos < slen) {
                while (len + 2 > cap) { cap *= 2; buf = (char *)awk_xrealloc(buf, cap); }
                buf[len++] = cur[pos++];
            } else {
                break;
            }
        }
    }

    /* Copy remainder */
    if (pos < slen) {
        size_t rem = slen - pos;
        while (len + rem + 1 > cap) { cap *= 2; buf = (char *)awk_xrealloc(buf, cap); }
        memcpy(buf + len, cur + pos, rem);
        len += rem;
    }
    buf[len] = '\0';
    *out_str = buf;
    *out_len = len;
    return count;
}

/* ---------------- Field Splitting & Record Management ---------------- */

static void clear_fields(void)
{
    int i;
    for (i = 0; i <= g_nfields && i <= AWK_MAX_FIELDS; i++)
        val_free(&g_fields[i]);
    g_nfields = 0;
}

static int split_into_cb(const char *str, size_t slen, const char *fs,
                         int to_array, awk_arr_t *arr)
{
    int nf = 0;
    size_t fslen = fs ? strlen(fs) : 0;

    if (to_array)
        arr_clear(arr);

    if (slen == 0)
        return 0;

    if (fslen == 0) {
        /* Empty FS: split into single characters */
        size_t i;
        for (i = 0; i < slen; i++) {
            nf++;
            if (to_array) {
                char kb[16];
                awk_val_t *slot;
                awk_fmt_num(AWK_I32_TO_N(nf), "%.6g", kb, sizeof(kb));
                slot = arr_get_ref(arr, kb, 1);
                val_free(slot);
                *slot = val_numstr(str + i, 1);
            } else if (nf <= AWK_MAX_FIELDS) {
                g_fields[nf] = val_numstr(str + i, 1);
            }
        }
        return nf;
    }

    if (fslen == 1 && fs[0] == ' ') {
        /* Default AWK whitespace splitting */
        size_t p = 0;
        while (p < slen) {
            size_t st;
            while (p < slen && (str[p] == ' ' || str[p] == '\t' || str[p] == '\n'))
                p++;
            if (p >= slen)
                break;
            st = p;
            while (p < slen && str[p] != ' ' && str[p] != '\t' && str[p] != '\n')
                p++;
            nf++;
            if (to_array) {
                char kb[16];
                awk_val_t *slot;
                awk_fmt_num(AWK_I32_TO_N(nf), "%.6g", kb, sizeof(kb));
                slot = arr_get_ref(arr, kb, 1);
                val_free(slot);
                *slot = val_numstr(str + st, p - st);
            } else if (nf <= AWK_MAX_FIELDS) {
                g_fields[nf] = val_numstr(str + st, p - st);
            }
        }
        return nf;
    }

    if (fslen == 1) {
        /* Exact single delimiter character */
        char sep = fs[0];
        size_t p = 0;
        for (;;) {
            size_t st = p;
            while (p < slen && str[p] != sep)
                p++;
            nf++;
            if (to_array) {
                char kb[16];
                awk_val_t *slot;
                awk_fmt_num(AWK_I32_TO_N(nf), "%.6g", kb, sizeof(kb));
                slot = arr_get_ref(arr, kb, 1);
                val_free(slot);
                *slot = val_numstr(str + st, p - st);
            } else if (nf <= AWK_MAX_FIELDS) {
                g_fields[nf] = val_numstr(str + st, p - st);
            }
            if (p >= slen)
                break;
            p++; /* skip sep */
        }
        return nf;
    }

    /* Multi-char FS: regular expression split */
    {
        awk_re_t *r = re_compile_cached(fs);
        size_t pos = 0;
        int notbol = 0;
        for (;;) {
            int so = 0, eo = 0;
            int hit = re_exec_at(r, str + pos, notbol, &so, &eo);
            if (!hit || (eo == so && pos == slen)) {
                nf++;
                if (to_array) {
                    char kb[16];
                    awk_val_t *slot;
                    awk_fmt_num(AWK_I32_TO_N(nf), "%.6g", kb, sizeof(kb));
                    slot = arr_get_ref(arr, kb, 1);
                    val_free(slot);
                    *slot = val_numstr(str + pos, slen - pos);
                } else if (nf <= AWK_MAX_FIELDS) {
                    g_fields[nf] = val_numstr(str + pos, slen - pos);
                }
                break;
            }
            if (eo == so) {
                /* Zero-length match: advance 1 char */
                nf++;
                if (to_array) {
                    char kb[16];
                    awk_val_t *slot;
                    awk_fmt_num(AWK_I32_TO_N(nf), "%.6g", kb, sizeof(kb));
                    slot = arr_get_ref(arr, kb, 1);
                    val_free(slot);
                    *slot = val_numstr(str + pos, 1);
                } else if (nf <= AWK_MAX_FIELDS) {
                    g_fields[nf] = val_numstr(str + pos, 1);
                }
                pos++;
                notbol = 1;
                continue;
            }
            nf++;
            if (to_array) {
                char kb[16];
                awk_val_t *slot;
                awk_fmt_num(AWK_I32_TO_N(nf), "%.6g", kb, sizeof(kb));
                slot = arr_get_ref(arr, kb, 1);
                val_free(slot);
                *slot = val_numstr(str + pos, (size_t)so);
            } else if (nf <= AWK_MAX_FIELDS) {
                g_fields[nf] = val_numstr(str + pos, (size_t)so);
            }
            pos += (size_t)eo;
            notbol = 1;
        }
        return nf;
    }
}

int awk_do_split(const char *str, awk_arr_t *arr, const char *fs)
{
    const char *s = str ? str : "";
    return split_into_cb(s, strlen(s), fs ? fs : " ", 1, arr);
}

void awk_set_record(const char *line, size_t len)
{
    const char *fs;
    char tmp[64];
    size_t flen = 0;

    clear_fields();
    g_fields[0] = val_numstr(line ? line : "", len);
    fs = val_to_str(&g_syms[BI_FS].val, "%.6g", tmp, sizeof(tmp), &flen);
    g_nfields = split_into_cb(g_fields[0].str, g_fields[0].len, fs, 0, NULL);
    if (g_nfields > AWK_MAX_FIELDS)
        g_nfields = AWK_MAX_FIELDS;
    val_free(&g_syms[BI_NF].val);
    g_syms[BI_NF].val = val_num(AWK_I32_TO_N(g_nfields));
}

awk_val_t awk_get_field(int idx)
{
    if (idx < 0)
        awk_die("negative field index");
    if (idx == 0) {
        if (g_fields[0].flags & VAL_UNINIT)
            return val_str("", 0);
        return val_copy(&g_fields[0]);
    }
    if (idx > g_nfields || idx > AWK_MAX_FIELDS)
        return val_uninit();
    return val_copy(&g_fields[idx]);
}

static void rebuild_dollar0(void)
{
    char tmp_ofs[64], tmp_f[64];
    size_t ofs_len = 0;
    const char *ofs = val_to_str(&g_syms[BI_OFS].val, "%.6g", tmp_ofs, sizeof(tmp_ofs), &ofs_len);
    const char *conv = (g_syms[BI_CONVFMT].val.str) ? g_syms[BI_CONVFMT].val.str : "%.6g";
    size_t cap = 64, len = 0;
    char *buf = (char *)awk_xmalloc(cap);
    int i;

    for (i = 1; i <= g_nfields; i++) {
        size_t fl = 0;
        const char *fs = val_to_str(&g_fields[i], conv, tmp_f, sizeof(tmp_f), &fl);
        if (i > 1 && ofs_len > 0) {
            while (len + ofs_len + 1 > cap) { cap *= 2; buf = (char *)awk_xrealloc(buf, cap); }
            memcpy(buf + len, ofs, ofs_len);
            len += ofs_len;
        }
        while (len + fl + 1 > cap) { cap *= 2; buf = (char *)awk_xrealloc(buf, cap); }
        if (fl > 0)
            memcpy(buf + len, fs, fl);
        len += fl;
    }
    buf[len] = '\0';
    val_free(&g_fields[0]);
    g_fields[0] = val_numstr(buf, len);
    free(buf);
}

void awk_set_field(int idx, awk_val_t v)
{
    if (idx < 0 || idx > AWK_MAX_FIELDS) {
        val_free(&v);
        awk_die("field index out of range");
    }
    if (idx == 0) {
        char tmp[64];
        size_t slen = 0;
        const char *conv = (g_syms[BI_CONVFMT].val.str) ? g_syms[BI_CONVFMT].val.str : "%.6g";
        const char *s = val_to_str(&v, conv, tmp, sizeof(tmp), &slen);
        char *dup = awk_xstrndup(s, slen);
        val_free(&v);
        awk_set_record(dup, slen);
        free(dup);
        return;
    }
    while (g_nfields < idx) {
        g_nfields++;
        g_fields[g_nfields] = val_uninit();
    }
    val_free(&g_fields[idx]);
    g_fields[idx] = v;
    val_free(&g_syms[BI_NF].val);
    g_syms[BI_NF].val = val_num(AWK_I32_TO_N(g_nfields));
    rebuild_dollar0();
}

/* ---------------- Output Redirection Table ---------------- */

int awk_out_open(const char *path, int append)
{
    int i, free_slot = -1;
    int flags, fd;

    if (g_sandbox)
        awk_die("sandbox mode forbids output redirection");
    if (!path || !path[0])
        awk_die("empty redirection filename");

    for (i = 0; i < AWK_MAX_OUTFILES; i++) {
        if (g_outfiles[i].path && strcmp(g_outfiles[i].path, path) == 0)
            return g_outfiles[i].fd;
        if (!g_outfiles[i].path && free_slot < 0)
            free_slot = i;
    }
    if (free_slot < 0)
        awk_die("too many open output files");

    flags = O_WRONLY | O_CREAT | (append ? O_APPEND : O_TRUNC);
    fd = open(path, flags, 0644);
    if (fd < 0)
        awk_die2("cannot open output file", path);

    g_outfiles[free_slot].path = awk_xstrndup(path, strlen(path));
    g_outfiles[free_slot].fd = fd;
    return fd;
}

int awk_out_close(const char *path)
{
    int i;
    if (!path)
        return -1;
    for (i = 0; i < AWK_MAX_OUTFILES; i++) {
        if (g_outfiles[i].path && strcmp(g_outfiles[i].path, path) == 0) {
            close(g_outfiles[i].fd);
            free(g_outfiles[i].path);
            g_outfiles[i].path = NULL;
            g_outfiles[i].fd = -1;
            return 0;
        }
    }
    return -1;
}

void awk_out_close_all(void)
{
    int i;
    for (i = 0; i < AWK_MAX_OUTFILES; i++) {
        if (g_outfiles[i].path) {
            close(g_outfiles[i].fd);
            free(g_outfiles[i].path);
            g_outfiles[i].path = NULL;
            g_outfiles[i].fd = -1;
        }
    }
}

/* ---------------- Runtime Init & Cleanup ---------------- */

static void init_builtin_sym(int idx, const char *name, awk_val_t v, int is_arr)
{
    memset(&g_syms[idx], 0, sizeof(g_syms[idx]));
    { size_t _n = strlen(name); if (_n >= AWK_MAX_NAME) _n = AWK_MAX_NAME - 1; memcpy(g_syms[idx].name, name, _n); g_syms[idx].name[_n] = '\0'; }
    g_syms[idx].is_arr = is_arr;
    g_syms[idx].val = v;
}

void awk_rt_init(void)
{
    int i;
    g_nsyms = BI_COUNT;
    init_builtin_sym(BI_FS,       "FS",       val_str(" ", 1),     0);
    init_builtin_sym(BI_OFS,      "OFS",      val_str(" ", 1),     0);
    init_builtin_sym(BI_RS,       "RS",       val_str("\n", 1),    0);
    init_builtin_sym(BI_ORS,      "ORS",      val_str("\n", 1),    0);
    init_builtin_sym(BI_OFMT,     "OFMT",     val_str("%.6g", 4),  0);
    init_builtin_sym(BI_CONVFMT,  "CONVFMT",  val_str("%.6g", 4),  0);
    init_builtin_sym(BI_SUBSEP,   "SUBSEP",   val_str("\034", 1),  0);
    init_builtin_sym(BI_NR,       "NR",       val_num(AWK_I32_TO_N(0)), 0);
    init_builtin_sym(BI_FNR,      "FNR",      val_num(AWK_I32_TO_N(0)), 0);
    init_builtin_sym(BI_NF,       "NF",       val_num(AWK_I32_TO_N(0)), 0);
    init_builtin_sym(BI_FILENAME, "FILENAME", val_str("", 0),      0);
    init_builtin_sym(BI_RSTART,   "RSTART",   val_num(AWK_I32_TO_N(0)), 0);
    init_builtin_sym(BI_RLENGTH,  "RLENGTH",  val_num(AWK_I32_TO_N(-1)), 0);
    init_builtin_sym(BI_ARGC,     "ARGC",     val_num(AWK_I32_TO_N(0)), 0);
    init_builtin_sym(BI_ARGV,     "ARGV",     val_uninit(),        1);

    for (i = 0; i <= AWK_MAX_FIELDS; i++)
        g_fields[i] = val_uninit();
    g_nfields = 0;
    for (i = 0; i < AWK_MAX_OUTFILES; i++) {
        g_outfiles[i].path = NULL;
        g_outfiles[i].fd = -1;
    }
}

void awk_rt_cleanup(void)
{
    int i;
    awk_out_close_all();
    clear_fields();
    for (i = 0; i < g_nsyms; i++) {
        val_free(&g_syms[i].val);
        arr_clear(&g_syms[i].arr);
        if (g_syms[i].arr.buckets) {
            free(g_syms[i].arr.buckets);
            g_syms[i].arr.buckets = NULL;
        }
    }
    for (i = 0; i < g_nconsts; i++) {
        if (g_consts[i].str) {
            free(g_consts[i].str);
            g_consts[i].str = NULL;
        }
    }
    for (i = 0; i < RE_CACHE_SZ; i++)
        re_free_slot(&g_recache[i]);
}
