#include "awk.h"
#include <errno.h>
#include <stdlib.h>
#include <string.h>
#include <sys/wait.h>
#include <unistd.h>

extern char **environ;

/* Static BSS VM stacks (keeps 65C816 Bank-0 hardware stack tiny) */
static awk_val_t g_vstack[AWK_MAX_STACK];
static int       g_sp = 0;

typedef struct {
    int       ret_pc;
    int       nlocals;
    awk_val_t locals[AWK_MAX_PARAMS];
} call_frame_t;

static call_frame_t g_frames[AWK_MAX_FRAMES];
static int          g_fp = 0;

typedef struct {
    char **keys;
    size_t count;
    size_t pos;
    int    var_sym;
} forin_iter_t;

static forin_iter_t g_iters[AWK_MAX_ITERS];
static int          g_ip = 0;

/* Buffered input reader state */
static int           g_in_fd = -1;
static unsigned char g_in_buf[512];
static size_t        g_in_pos = 0;
static size_t        g_in_len = 0;
static int           g_in_eof = 0;
char                 g_rec_buf[AWK_MAX_LINE];

/* LCG PRNG state for rand()/srand() */
static uint32_t g_rng_state = 1U;

static void push(awk_val_t v)
{
    if (g_sp >= AWK_MAX_STACK)
        awk_die("VM stack overflow");
    g_vstack[g_sp++] = v;
}

static awk_val_t pop(void)
{
    if (g_sp <= 0)
        awk_die("VM stack underflow");
    return g_vstack[--g_sp];
}

static awk_val_t *resolve_sym_ptr(int sym_idx)
{
    if (sym_idx < 0) {
        int slot = -(sym_idx + 1);
        if (g_fp <= 0 || slot >= AWK_MAX_PARAMS)
            awk_die("invalid local variable slot");
        return &g_frames[g_fp - 1].locals[slot];
    }
    return &g_syms[sym_idx].val;
}

void awk_vm_set_input(int fd, const char *filename)
{
    g_in_fd = fd;
    g_in_pos = 0;
    g_in_len = 0;
    g_in_eof = 0;
    val_free(&g_syms[BI_FILENAME].val);
    g_syms[BI_FILENAME].val = val_str(filename ? filename : "", filename ? strlen(filename) : 0);
    val_free(&g_syms[BI_FNR].val);
    g_syms[BI_FNR].val = val_num(AWK_I32_TO_N(0));
}

static int in_getc(int fd)
{
    if (g_in_pos >= g_in_len) {
        if (g_in_eof)
            return -1;
        for (;;) {
            ssize_t n = read(fd, g_in_buf, sizeof(g_in_buf));
            if (n < 0) {
                if (errno == EINTR)
                    continue;
                g_in_eof = 1;
                return -1;
            }
            if (n == 0) {
                g_in_eof = 1;
                return -1;
            }
            g_in_pos = 0;
            g_in_len = (size_t)n;
            break;
        }
    }
    return (int)g_in_buf[g_in_pos++];
}

/* Read one record according to RS (default '\n', single char, or "" paragraph mode). */
int awk_read_record(int fd, char *buf, size_t cap, size_t *len_out)
{
    char rs_tmp[16];
    size_t rslen = 0;
    const char *rs = val_to_str(&g_syms[BI_RS].val, "%.6g", rs_tmp, sizeof(rs_tmp), &rslen);
    size_t len = 0;
    int ch;

    if (fd < 0)
        return 0;

    if (rslen == 0) {
        /* Paragraph mode: skip leading blank lines, read until blank line or EOF */
        int prev_nl = 0;
        do {
            ch = in_getc(fd);
            if (ch < 0)
                return 0;
        } while (ch == '\n' || ch == '\r');

        for (;;) {
            if (ch == '\r') {
                ch = in_getc(fd);
                if (ch < 0) break;
                continue;
            }
            if (ch == '\n') {
                if (prev_nl)
                    break;
                prev_nl = 1;
                if (len + 1 < cap) buf[len++] = '\n';
            } else {
                prev_nl = 0;
                if (len + 1 < cap) buf[len++] = (char)ch;
            }
            ch = in_getc(fd);
            if (ch < 0) break;
        }
        while (len > 0 && buf[len - 1] == '\n')
            len--;
        buf[len] = '\0';
        *len_out = len;
        return 1;
    }

    {
        char sep = rs[0];
        int got_any = 0;
        for (;;) {
            ch = in_getc(fd);
            if (ch < 0)
                break;
            got_any = 1;
            if (ch == (unsigned char)sep)
                break;
            if (sep == '\n' && ch == '\r')
                continue;
            if (len + 1 < cap)
                buf[len++] = (char)ch;
        }
        if (!got_any && len == 0)
            return 0;
        buf[len] = '\0';
        *len_out = len;
        return 1;
    }
}

static int run_system_cmd(const char *cmd)
{
    pid_t pid;
    int status = 0;
    if (g_sandbox)
        awk_die("sandbox mode forbids system()");
    pid = fork();
    if (pid < 0)
        return -1;
    if (pid == 0) {
        char *argv[4];
        argv[0] = "sh";
        argv[1] = "-c";
        argv[2] = (char *)(cmd ? cmd : "");
        argv[3] = NULL;
        execve("/bin/sh", argv, environ);
        _exit(127);
    }
    while (waitpid(pid, &status, 0) < 0) {
        if (errno != EINTR)
            return -1;
    }
    if (WIFEXITED(status))
        return WEXITSTATUS(status);
    return 128 + (status & 0x7F);
}

static void free_iter_top(void)
{
    forin_iter_t *it;
    size_t i;
    if (g_ip <= 0)
        return;
    it = &g_iters[--g_ip];
    for (i = 0; i < it->count; i++)
        free(it->keys[i]);
    free(it->keys);
    it->keys = NULL;
    it->count = 0;
}

static awk_val_t call_builtin(int bid, int nargs)
{
    const char *conv = (g_syms[BI_CONVFMT].val.str) ? g_syms[BI_CONVFMT].val.str : "%.6g";
    char t1[64], t2[64];

    if (bid == FN_LENGTH) {
        if (nargs < 0) {
            /* Special encoding: array length */
            int asid = -(nargs + 1);
            return val_num(AWK_I32_TO_N((int32_t)g_syms[asid].arr.count));
        }
        if (nargs == 0) {
            awk_val_t v0 = awk_get_field(0);
            size_t n = 0;
            (void)val_to_str(&v0, conv, t1, sizeof(t1), &n);
            val_free(&v0);
            return val_num(AWK_I32_TO_N((int32_t)n));
        }
        {
            awk_val_t a = pop();
            size_t n = 0;
            (void)val_to_str(&a, conv, t1, sizeof(t1), &n);
            val_free(&a);
            return val_num(AWK_I32_TO_N((int32_t)n));
        }
    }

    if (bid == FN_SUBSTR) {
        awk_val_t vlen = (nargs >= 3) ? pop() : val_num(AWK_I32_TO_N(1000000L));
        awk_val_t vpos = (nargs >= 2) ? pop() : val_num(AWK_I32_TO_N(1));
        awk_val_t vstr = (nargs >= 1) ? pop() : val_str("", 0);
        size_t slen = 0;
        const char *s = val_to_str(&vstr, conv, t1, sizeof(t1), &slen);
        int32_t start = AWK_N_TO_I32(val_to_num(&vpos));
        int32_t count = AWK_N_TO_I32(val_to_num(&vlen));
        awk_val_t res;
        if (start < 1) start = 1;
        if (count < 0) count = 0;
        if ((size_t)(start - 1) >= slen || count == 0) {
            res = val_str("", 0);
        } else {
            size_t off = (size_t)(start - 1);
            size_t avail = slen - off;
            size_t take = ((size_t)count < avail) ? (size_t)count : avail;
            res = val_str(s + off, take);
        }
        val_free(&vlen);
        val_free(&vpos);
        val_free(&vstr);
        return res;
    }

    if (bid == FN_INDEX) {
        awk_val_t vn = (nargs >= 2) ? pop() : val_str("", 0);
        awk_val_t vh = (nargs >= 1) ? pop() : val_str("", 0);
        size_t hl = 0, nl = 0;
        const char *hs = val_to_str(&vh, conv, t1, sizeof(t1), &hl);
        const char *ns = val_to_str(&vn, conv, t2, sizeof(t2), &nl);
        int32_t pos = 0;
        if (nl == 0) {
            pos = 1;
        } else {
            const char *hit = strstr(hs, ns);
            if (hit)
                pos = (int32_t)(hit - hs) + 1;
        }
        val_free(&vn);
        val_free(&vh);
        return val_num(AWK_I32_TO_N(pos));
    }

    if (bid == FN_SPLIT) {
        awk_val_t vfs = (nargs >= 3) ? pop() : val_copy(&g_syms[BI_FS].val);
        awk_val_t vas = pop();
        awk_val_t vstr = pop();
        size_t sl = 0, fl = 0;
        const char *s = val_to_str(&vstr, conv, t1, sizeof(t1), &sl);
        const char *fs = val_to_str(&vfs, conv, t2, sizeof(t2), &fl);
        int asid = (int)AWK_N_TO_I32(val_to_num(&vas));
        int cnt = awk_do_split(s, &g_syms[asid].arr, fs);
        val_free(&vfs);
        val_free(&vas);
        val_free(&vstr);
        return val_num(AWK_I32_TO_N(cnt));
    }

    if (bid == FN_MATCH) {
        awk_val_t vpat = (nargs >= 2) ? pop() : val_str("", 0);
        awk_val_t vstr = (nargs >= 1) ? pop() : val_str("", 0);
        size_t sl = 0, pl = 0;
        const char *s = val_to_str(&vstr, conv, t1, sizeof(t1), &sl);
        const char *p = val_to_str(&vpat, conv, t2, sizeof(t2), &pl);
        int st = 0, ml = -1;
        if (awk_re_match(p, s, &st, &ml)) {
            val_free(&g_syms[BI_RSTART].val);
            val_free(&g_syms[BI_RLENGTH].val);
            g_syms[BI_RSTART].val = val_num(AWK_I32_TO_N(st));
            g_syms[BI_RLENGTH].val = val_num(AWK_I32_TO_N(ml));
        } else {
            st = 0;
            val_free(&g_syms[BI_RSTART].val);
            val_free(&g_syms[BI_RLENGTH].val);
            g_syms[BI_RSTART].val = val_num(AWK_I32_TO_N(0));
            g_syms[BI_RLENGTH].val = val_num(AWK_I32_TO_N(-1));
        }
        val_free(&vpat);
        val_free(&vstr);
        return val_num(AWK_I32_TO_N(st));
    }

    if (bid == FN_TOLOWER || bid == FN_TOUPPER) {
        awk_val_t v = (nargs >= 1) ? pop() : val_str("", 0);
        size_t sl = 0, i;
        const char *s = val_to_str(&v, conv, t1, sizeof(t1), &sl);
        awk_val_t r = val_str(s, sl);
        for (i = 0; i < r.len; i++) {
            char c = r.str[i];
            if (bid == FN_TOLOWER && c >= 'A' && c <= 'Z') r.str[i] = (char)(c - 'A' + 'a');
            if (bid == FN_TOUPPER && c >= 'a' && c <= 'z') r.str[i] = (char)(c - 'a' + 'A');
        }
        val_free(&v);
        return r;
    }

    if (bid == FN_SPRINTF) {
        int base = g_sp - nargs;
        size_t fl = 0, outl = 0;
        const char *fmt;
        char *out;
        awk_val_t res;
        int i;
        if (nargs < 1)
            return val_str("", 0);
        fmt = val_to_str(&g_vstack[base], conv, t1, sizeof(t1), &fl);
        out = awk_do_sprintf(fmt, &g_vstack[base + 1], nargs - 1, &outl);
        for (i = 0; i < nargs; i++)
            val_free(&g_vstack[base + i]);
        g_sp = base;
        res.flags = VAL_STR;
        res.num = AWK_I32_TO_N(0);
        res.str = out;
        res.len = outl;
        return res;
    }

    if (bid == FN_INT || bid == FN_SQRT || bid == FN_SIN ||
        bid == FN_COS || bid == FN_EXP || bid == FN_LOG) {
        awk_val_t v = (nargs >= 1) ? pop() : val_num(AWK_I32_TO_N(0));
        awk_num_t x = val_to_num(&v);
        awk_num_t r = x;
        val_free(&v);
        switch (bid) {
        case FN_INT:  r = AWK_TRUNC(x); break;
        case FN_SQRT: r = AWK_SQRT(x);  break;
        case FN_SIN:  r = AWK_SIN(x);   break;
        case FN_COS:  r = AWK_COS(x);   break;
        case FN_EXP:  r = AWK_EXP(x);   break;
        case FN_LOG:  r = AWK_LOG(x);   break;
        default: break;
        }
        return val_num(r);
    }

    if (bid == FN_ATAN2) {
        awk_val_t vx = (nargs >= 2) ? pop() : val_num(AWK_I32_TO_N(1));
        awk_val_t vy = (nargs >= 1) ? pop() : val_num(AWK_I32_TO_N(0));
        awk_num_t r = AWK_ATAN2(val_to_num(&vy), val_to_num(&vx));
        val_free(&vx);
        val_free(&vy);
        return val_num(r);
    }

    if (bid == FN_RAND) {
        uint32_t hi;
        g_rng_state = g_rng_state * 1664525UL + 1013904223UL;
        hi = (g_rng_state >> 8) & 0x00FFFFFFUL;
        return val_num(AWK_DIV(AWK_I32_TO_N((int32_t)hi), AWK_I32_TO_N(16777216L)));
    }

    if (bid == FN_SRAND) {
        uint32_t prev = g_rng_state;
        if (nargs >= 1) {
            awk_val_t v = pop();
            g_rng_state = (uint32_t)AWK_N_TO_I32(val_to_num(&v));
            val_free(&v);
        } else {
            g_rng_state = 1U;
        }
        return val_num(AWK_I32_TO_N((int32_t)(prev & 0x7FFFFFFFUL)));
    }

    if (bid == FN_CLOSE) {
        awk_val_t v = (nargs >= 1) ? pop() : val_str("", 0);
        size_t sl = 0;
        const char *s = val_to_str(&v, conv, t1, sizeof(t1), &sl);
        int rc = awk_out_close(s);
        val_free(&v);
        return val_num(AWK_I32_TO_N(rc));
    }

    if (bid == FN_SYSTEM) {
        awk_val_t v = (nargs >= 1) ? pop() : val_str("", 0);
        size_t sl = 0;
        const char *s = val_to_str(&v, conv, t1, sizeof(t1), &sl);
        int rc = run_system_cmd(s);
        val_free(&v);
        return val_num(AWK_I32_TO_N(rc));
    }

    return val_uninit();
}

awk_val_t awk_vm_run(int start_pc, int *did_next)
{
    int pc = start_pc;
    int saved_sp = g_sp;
    int saved_ip = g_ip;
    char t1[64], t2[64];

    if (did_next) *did_next = 0;

    while (pc >= 0 && pc < g_ncode) {
        awk_ins_t ins = g_code[pc++];
        const char *conv = (g_syms[BI_CONVFMT].val.str) ? g_syms[BI_CONVFMT].val.str : "%.6g";

        switch ((awk_op_t)ins.op) {
        case OP_NOP:
            break;

        case OP_HALT: {
            awk_val_t res = (g_sp > saved_sp) ? pop() : val_uninit();
            while (g_sp > saved_sp) { awk_val_t d = pop(); val_free(&d); }
            while (g_ip > saved_ip) free_iter_top();
            return res;
        }

        case OP_POP: {
            awk_val_t v = pop();
            val_free(&v);
            break;
        }

        case OP_DUP: {
            awk_val_t c = val_copy(&g_vstack[g_sp - 1]);
            push(c);
            break;
        }

        case OP_PUSH_NUM:
            push(val_num(g_consts[ins.a].num));
            break;

        case OP_PUSH_STR:
            push(val_str(g_consts[ins.a].str, g_consts[ins.a].len));
            break;

        case OP_PUSH_UNINIT:
            push(val_uninit());
            break;

        case OP_LOAD_SYM:
            push(val_copy(resolve_sym_ptr(ins.a)));
            break;

        case OP_STORE_SYM: {
            awk_val_t *dst = resolve_sym_ptr(ins.a);
            awk_val_t val = pop();
            val_free(dst);
            *dst = val_copy(&val);
            push(val);
            break;
        }

        case OP_LOAD_FIELD: {
            awk_val_t vi = pop();
            int idx = (int)AWK_N_TO_I32(val_to_num(&vi));
            val_free(&vi);
            push(awk_get_field(idx));
            break;
        }

        case OP_STORE_FIELD: {
            awk_val_t val = pop();
            awk_val_t vi = pop();
            int idx = (int)AWK_N_TO_I32(val_to_num(&vi));
            val_free(&vi);
            awk_set_field(idx, val_copy(&val));
            push(val);
            break;
        }

        case OP_LOAD_ARR: {
            awk_val_t vk = pop();
            size_t kl = 0;
            const char *k = val_to_str(&vk, conv, t1, sizeof(t1), &kl);
            awk_val_t *slot = arr_get_ref(&g_syms[ins.a].arr, k, 1);
            val_free(&vk);
            push(val_copy(slot));
            break;
        }

        case OP_STORE_ARR: {
            awk_val_t val = pop();
            awk_val_t vk = pop();
            size_t kl = 0;
            const char *k = val_to_str(&vk, conv, t1, sizeof(t1), &kl);
            awk_val_t *slot = arr_get_ref(&g_syms[ins.a].arr, k, 1);
            val_free(&vk);
            val_free(slot);
            *slot = val_copy(&val);
            push(val);
            break;
        }

        case OP_IN_ARR: {
            awk_val_t vk = pop();
            size_t kl = 0;
            const char *k = val_to_str(&vk, conv, t1, sizeof(t1), &kl);
            int hit = arr_has(&g_syms[ins.a].arr, k);
            val_free(&vk);
            push(val_num(AWK_I32_TO_N(hit)));
            break;
        }

        case OP_DEL_ARR: {
            awk_val_t vk = pop();
            size_t kl = 0;
            const char *k = val_to_str(&vk, conv, t1, sizeof(t1), &kl);
            arr_del(&g_syms[ins.a].arr, k);
            val_free(&vk);
            break;
        }

        case OP_DEL_ALL:
            arr_clear(&g_syms[ins.a].arr);
            break;

        case OP_ADD:
        case OP_SUB:
        case OP_MUL:
        case OP_DIV:
        case OP_MOD:
        case OP_POW: {
            awk_val_t vb = pop();
            awk_val_t va = pop();
            awk_num_t a = val_to_num(&va);
            awk_num_t b = val_to_num(&vb);
            awk_num_t r = AWK_I32_TO_N(0);
            val_free(&va);
            val_free(&vb);
            switch ((awk_op_t)ins.op) {
            case OP_ADD: r = AWK_ADD(a, b); break;
            case OP_SUB: r = AWK_SUB(a, b); break;
            case OP_MUL: r = AWK_MUL(a, b); break;
            case OP_DIV:
                if (AWK_CMP(b, AWK_I32_TO_N(0)) == 0) awk_die("division by zero");
                r = AWK_DIV(a, b);
                break;
            case OP_MOD:
                if (AWK_CMP(b, AWK_I32_TO_N(0)) == 0) awk_die("modulo by zero");
                r = AWK_FMOD(a, b);
                break;
            case OP_POW: r = AWK_POW(a, b); break;
            default: break;
            }
            push(val_num(r));
            break;
        }

        case OP_NEG: {
            awk_val_t va = pop();
            awk_num_t r = AWK_NEG(val_to_num(&va));
            val_free(&va);
            push(val_num(r));
            break;
        }

        case OP_POS: {
            awk_val_t va = pop();
            awk_num_t r = val_to_num(&va);
            val_free(&va);
            push(val_num(r));
            break;
        }

        case OP_NOT: {
            awk_val_t va = pop();
            int t = val_truthy(&va);
            val_free(&va);
            push(val_num(AWK_I32_TO_N(t ? 0 : 1)));
            break;
        }

        case OP_CONCAT: {
            awk_val_t vb = pop();
            awk_val_t va = pop();
            size_t la = 0, lb = 0;
            const char *sa = val_to_str(&va, conv, t1, sizeof(t1), &la);
            const char *sb = val_to_str(&vb, conv, t2, sizeof(t2), &lb);
            char *buf = (char *)awk_xmalloc(la + lb + 1);
            awk_val_t res;
            if (la > 0) memcpy(buf, sa, la);
            if (lb > 0) memcpy(buf + la, sb, lb);
            buf[la + lb] = '\0';
            val_free(&va);
            val_free(&vb);
            res.flags = VAL_STR;
            res.num = AWK_I32_TO_N(0);
            res.str = buf;
            res.len = la + lb;
            push(res);
            break;
        }

        case OP_JOIN_SUBSEP: {
            int n = ins.a;
            int base = g_sp - n;
            size_t ssl = 0;
            const char *ss = val_to_str(&g_syms[BI_SUBSEP].val, conv, t2, sizeof(t2), &ssl);
            size_t cap = 64, len = 0;
            char *buf = (char *)awk_xmalloc(cap);
            int i;
            awk_val_t res;
            for (i = 0; i < n; i++) {
                size_t pl = 0;
                const char *ps = val_to_str(&g_vstack[base + i], conv, t1, sizeof(t1), &pl);
                if (i > 0 && ssl > 0) {
                    while (len + ssl + 1 > cap) { cap *= 2; buf = (char *)awk_xrealloc(buf, cap); }
                    memcpy(buf + len, ss, ssl);
                    len += ssl;
                }
                while (len + pl + 1 > cap) { cap *= 2; buf = (char *)awk_xrealloc(buf, cap); }
                if (pl > 0) memcpy(buf + len, ps, pl);
                len += pl;
                val_free(&g_vstack[base + i]);
            }
            g_sp = base;
            buf[len] = '\0';
            res.flags = VAL_STR;
            res.num = AWK_I32_TO_N(0);
            res.str = buf;
            res.len = len;
            push(res);
            break;
        }

        case OP_EQ:
        case OP_NE:
        case OP_LT:
        case OP_LE:
        case OP_GT:
        case OP_GE: {
            awk_val_t vb = pop();
            awk_val_t va = pop();
            int c = val_compare(&va, &vb);
            int r = 0;
            val_free(&va);
            val_free(&vb);
            switch ((awk_op_t)ins.op) {
            case OP_EQ: r = (c == 0); break;
            case OP_NE: r = (c != 0); break;
            case OP_LT: r = (c < 0);  break;
            case OP_LE: r = (c <= 0); break;
            case OP_GT: r = (c > 0);  break;
            case OP_GE: r = (c >= 0); break;
            default: break;
            }
            push(val_num(AWK_I32_TO_N(r)));
            break;
        }

        case OP_MATCH:
        case OP_NMATCH: {
            awk_val_t vpat = pop();
            awk_val_t vstr = pop();
            size_t sl = 0, pl = 0;
            const char *s = val_to_str(&vstr, conv, t1, sizeof(t1), &sl);
            const char *p = val_to_str(&vpat, conv, t2, sizeof(t2), &pl);
            int hit = awk_re_match(p, s, NULL, NULL);
            if (ins.op == OP_NMATCH) hit = !hit;
            val_free(&vpat);
            val_free(&vstr);
            push(val_num(AWK_I32_TO_N(hit)));
            break;
        }

        case OP_JMP:
            pc = ins.a;
            break;

        case OP_JMP_FALSE: {
            awk_val_t v = pop();
            int t = val_truthy(&v);
            val_free(&v);
            if (!t) pc = ins.a;
            break;
        }

        case OP_JMP_TRUE: {
            awk_val_t v = pop();
            int t = val_truthy(&v);
            val_free(&v);
            if (t) pc = ins.a;
            break;
        }

        case OP_AND_SHORT: {
            awk_val_t v = pop();
            if (!val_truthy(&v)) {
                val_free(&v);
                push(val_num(AWK_I32_TO_N(0)));
                pc = ins.a;
            } else {
                val_free(&v);
            }
            break;
        }

        case OP_OR_SHORT: {
            awk_val_t v = pop();
            if (val_truthy(&v)) {
                val_free(&v);
                push(val_num(AWK_I32_TO_N(1)));
                pc = ins.a;
            } else {
                val_free(&v);
            }
            break;
        }

        case OP_PRINT: {
            int nargs = ins.a;
            int redir = ins.b;
            int fd = 1;
            const char *ofmt = (g_syms[BI_OFMT].val.str) ? g_syms[BI_OFMT].val.str : "%.6g";
            size_t ofs_l = 0, ors_l = 0;
            const char *ofs = val_to_str(&g_syms[BI_OFS].val, conv, t1, sizeof(t1), &ofs_l);
            const char *ors = val_to_str(&g_syms[BI_ORS].val, conv, t2, sizeof(t2), &ors_l);

            if (redir > 0) {
                awk_val_t vf = pop();
                char ft[64];
                size_t fl = 0;
                const char *fn = val_to_str(&vf, conv, ft, sizeof(ft), &fl);
                fd = awk_out_open(fn, redir == 2);
                val_free(&vf);
            }

            if (nargs == 0) {
                awk_val_t v0 = awk_get_field(0);
                char ft[64];
                size_t sl = 0;
                const char *s = val_to_str(&v0, ofmt, ft, sizeof(ft), &sl);
                awk_write_all(fd, s, sl);
                val_free(&v0);
            } else {
                int base = g_sp - nargs;
                int i;
                for (i = 0; i < nargs; i++) {
                    char ft[64];
                    size_t sl = 0;
                    const char *s = val_to_str(&g_vstack[base + i], ofmt, ft, sizeof(ft), &sl);
                    if (i > 0 && ofs_l > 0)
                        awk_write_all(fd, ofs, ofs_l);
                    awk_write_all(fd, s, sl);
                    val_free(&g_vstack[base + i]);
                }
                g_sp = base;
            }
            if (ors_l > 0)
                awk_write_all(fd, ors, ors_l);
            break;
        }

        case OP_PRINTF: {
            int nargs = ins.a;
            int redir = ins.b;
            int fd = 1;
            int base, i;
            size_t fl = 0, outl = 0;
            const char *fmt;
            char *out;

            if (redir > 0) {
                awk_val_t vf = pop();
                char ft[64];
                size_t fnl = 0;
                const char *fn = val_to_str(&vf, conv, ft, sizeof(ft), &fnl);
                fd = awk_out_open(fn, redir == 2);
                val_free(&vf);
            }
            base = g_sp - nargs;
            fmt = val_to_str(&g_vstack[base], conv, t1, sizeof(t1), &fl);
            out = awk_do_sprintf(fmt, &g_vstack[base + 1], nargs - 1, &outl);
            for (i = 0; i < nargs; i++)
                val_free(&g_vstack[base + i]);
            g_sp = base;
            awk_write_all(fd, out, outl);
            free(out);
            break;
        }

        case OP_NEXT: {
            if (did_next) *did_next = 1;
            while (g_sp > saved_sp) { awk_val_t d = pop(); val_free(&d); }
            while (g_ip > saved_ip) free_iter_top();
            return val_uninit();
        }

        case OP_EXIT: {
            g_exiting = 1;
            if (ins.a) {
                awk_val_t vc = pop();
                g_exit_code = (int)AWK_N_TO_I32(val_to_num(&vc));
                val_free(&vc);
            }
            while (g_sp > saved_sp) { awk_val_t d = pop(); val_free(&d); }
            while (g_ip > saved_ip) free_iter_top();
            return val_uninit();
        }

        case OP_BUILTIN:
            push(call_builtin(ins.a, ins.b));
            break;

        case OP_SUB_GSUB: {
            int is_gsub = (ins.b & 16) != 0;
            int kind = ins.b & 0x0F;
            int sid = ins.a;
            awk_val_t vidx = (kind == 2 || kind == 3) ? pop() : val_uninit();
            awk_val_t vrep = pop();
            awk_val_t vpat = pop();
            awk_val_t cur_val;
            size_t pl = 0, rl = 0, cl = 0;
            const char *pat = val_to_str(&vpat, conv, t1, sizeof(t1), &pl);
            const char *rep = val_to_str(&vrep, conv, t2, sizeof(t2), &rl);
            char ct[64];
            const char *cur_s;
            char *new_s = NULL;
            size_t new_len = 0;
            int cnt;
            char *key_dup = NULL;
            int fidx = 0;

            if (kind == 0) {
                cur_val = awk_get_field(0);
            } else if (kind == 1) {
                cur_val = val_copy(resolve_sym_ptr(sid));
            } else if (kind == 2) {
                fidx = (int)AWK_N_TO_I32(val_to_num(&vidx));
                cur_val = awk_get_field(fidx);
            } else {
                char kt[64];
                size_t kl = 0;
                const char *ks = val_to_str(&vidx, conv, kt, sizeof(kt), &kl);
                key_dup = awk_xstrndup(ks, kl);
                cur_val = val_copy(arr_get_ref(&g_syms[sid].arr, key_dup, 1));
            }

            cur_s = val_to_str(&cur_val, conv, ct, sizeof(ct), &cl);
            cnt = awk_do_sub(pat, rep, cur_s, is_gsub, &new_s, &new_len);
            if (cnt > 0) {
                awk_val_t nv;
                nv.flags = VAL_STR;
                nv.num = AWK_I32_TO_N(0);
                nv.str = new_s;
                nv.len = new_len;
                if (kind == 0) {
                    awk_set_field(0, nv);
                } else if (kind == 1) {
                    awk_val_t *dst = resolve_sym_ptr(sid);
                    val_free(dst);
                    *dst = nv;
                } else if (kind == 2) {
                    awk_set_field(fidx, nv);
                } else {
                    awk_val_t *slot = arr_get_ref(&g_syms[sid].arr, key_dup, 1);
                    val_free(slot);
                    *slot = nv;
                }
            } else {
                free(new_s);
            }

            if (key_dup) free(key_dup);
            val_free(&cur_val);
            val_free(&vidx);
            val_free(&vrep);
            val_free(&vpat);
            push(val_num(AWK_I32_TO_N(cnt)));
            break;
        }

        case OP_CALL: {
            awk_func_t *fn = &g_funcs[ins.a];
            int nargs = ins.b;
            int base = g_sp - nargs;
            call_frame_t *fr;
            int i;

            if (fn->addr < 0)
                awk_die2("call to undefined function", fn->name);
            if (g_fp >= AWK_MAX_FRAMES)
                awk_die("function call recursion too deep");
            fr = &g_frames[g_fp++];
            fr->ret_pc = pc;
            fr->nlocals = fn->nparams;
            for (i = 0; i < fn->nparams; i++) {
                if (i < nargs)
                    fr->locals[i] = g_vstack[base + i];
                else
                    fr->locals[i] = val_uninit();
            }
            for (i = fn->nparams; i < nargs; i++)
                val_free(&g_vstack[base + i]);
            g_sp = base;
            pc = fn->addr;
            break;
        }

        case OP_RET: {
            awk_val_t rv = pop();
            call_frame_t *fr;
            int i;
            if (g_fp <= 0)
                awk_die("return outside function");
            fr = &g_frames[--g_fp];
            for (i = 0; i < fr->nlocals; i++)
                val_free(&fr->locals[i]);
            pc = fr->ret_pc;
            push(rv);
            break;
        }

        case OP_FORIN_INIT: {
            awk_arr_t *arr = &g_syms[ins.a].arr;
            forin_iter_t *it;
            size_t b, k = 0;
            if (g_ip >= AWK_MAX_ITERS)
                awk_die("for-in nesting too deep");
            it = &g_iters[g_ip++];
            it->count = arr->count;
            it->pos = 0;
            it->var_sym = ins.b;
            it->keys = (arr->count > 0) ? (char **)awk_xmalloc(arr->count * sizeof(char *)) : NULL;
            if (arr->buckets) {
                for (b = 0; b < arr->nbuckets; b++) {
                    awk_hent_t *e;
                    for (e = arr->buckets[b]; e; e = e->next) {
                        if (k < it->count)
                            it->keys[k++] = awk_xstrndup(e->key, strlen(e->key));
                    }
                }
            }
            it->count = k;
            break;
        }

        case OP_FORIN_NEXT: {
            forin_iter_t *it = &g_iters[g_ip - 1];
            if (it->pos >= it->count) {
                pc = ins.a;
            } else {
                const char *key = it->keys[it->pos++];
                awk_val_t *dst = resolve_sym_ptr(it->var_sym);
                val_free(dst);
                *dst = val_str(key, strlen(key));
            }
            break;
        }

        case OP_FORIN_END:
            free_iter_top();
            break;

        case OP_GETLINE: {
            size_t rlen = 0;
            int ok = awk_read_record(g_in_fd, g_rec_buf, sizeof(g_rec_buf), &rlen);
            if (ok) {
                awk_num_t nr = AWK_ADD(val_to_num(&g_syms[BI_NR].val), AWK_I32_TO_N(1));
                awk_num_t fnr = AWK_ADD(val_to_num(&g_syms[BI_FNR].val), AWK_I32_TO_N(1));
                g_syms[BI_NR].val = val_num(nr);
                g_syms[BI_FNR].val = val_num(fnr);
                if (ins.a == 0) {
                    awk_set_record(g_rec_buf, rlen);
                } else {
                    awk_val_t *dst = resolve_sym_ptr(ins.b);
                    val_free(dst);
                    *dst = val_numstr(g_rec_buf, rlen);
                }
            }
            push(val_num(AWK_I32_TO_N(ok ? 1 : 0)));
            break;
        }

        case OP_INC_SYM: {
            int is_post = (ins.b & 2) != 0;
            awk_num_t delta = AWK_I32_TO_N((ins.b < 0) ? -1 : 1);
            awk_val_t *dst = resolve_sym_ptr(ins.a);
            awk_num_t oldv = val_to_num(dst);
            awk_num_t newv = AWK_ADD(oldv, delta);
            val_free(dst);
            *dst = val_num(newv);
            push(val_num(is_post ? oldv : newv));
            break;
        }

        case OP_INC_FIELD: {
            int is_post = (ins.b & 2) != 0;
            awk_num_t delta = AWK_I32_TO_N((ins.b < 0) ? -1 : 1);
            awk_val_t vi = pop();
            int fidx = (int)AWK_N_TO_I32(val_to_num(&vi));
            awk_val_t cur = awk_get_field(fidx);
            awk_num_t oldv = val_to_num(&cur);
            awk_num_t newv = AWK_ADD(oldv, delta);
            val_free(&vi);
            val_free(&cur);
            awk_set_field(fidx, val_num(newv));
            push(val_num(is_post ? oldv : newv));
            break;
        }

        case OP_INC_ARR: {
            int is_post = (ins.b & 2) != 0;
            awk_num_t delta = AWK_I32_TO_N((ins.b < 0) ? -1 : 1);
            awk_val_t vk = pop();
            size_t kl = 0;
            const char *k = val_to_str(&vk, conv, t1, sizeof(t1), &kl);
            awk_val_t *slot = arr_get_ref(&g_syms[ins.a].arr, k, 1);
            awk_num_t oldv = val_to_num(slot);
            awk_num_t newv = AWK_ADD(oldv, delta);
            val_free(&vk);
            val_free(slot);
            *slot = val_num(newv);
            push(val_num(is_post ? oldv : newv));
            break;
        }
        }
    }

    while (g_sp > saved_sp) { awk_val_t d = pop(); val_free(&d); }
    while (g_ip > saved_ip) free_iter_top();
    return val_uninit();
}

void awk_run_begin(void)
{
    int i;
    for (i = 0; i < g_nrules && !g_exiting; i++) {
        if (g_rules[i].kind == RULE_BEGIN && g_rules[i].act_addr >= 0) {
            awk_val_t r = awk_vm_run(g_rules[i].act_addr, NULL);
            val_free(&r);
        }
    }
}

void awk_run_record(void)
{
    int i;
    for (i = 0; i < g_nrules && !g_exiting; i++) {
        awk_rule_t *r = &g_rules[i];
        int matched = 0;
        int did_next = 0;

        if (r->kind == RULE_BEGIN || r->kind == RULE_END)
            continue;

        if (r->kind == RULE_RANGE) {
            if (!r->in_range) {
                awk_val_t v1 = awk_vm_run(r->pat1_addr, NULL);
                if (val_truthy(&v1)) {
                    r->in_range = 1;
                    matched = 1;
                }
                val_free(&v1);
            } else {
                matched = 1;
            }
            if (r->in_range) {
                awk_val_t v2 = awk_vm_run(r->pat2_addr, NULL);
                if (val_truthy(&v2))
                    r->in_range = 0;
                val_free(&v2);
            }
        } else if (r->pat1_addr < 0) {
            matched = 1;
        } else {
            awk_val_t v = awk_vm_run(r->pat1_addr, NULL);
            matched = val_truthy(&v);
            val_free(&v);
        }

        if (g_exiting)
            break;

        if (matched) {
            if (r->act_addr >= 0) {
                awk_val_t rv = awk_vm_run(r->act_addr, &did_next);
                val_free(&rv);
                if (did_next || g_exiting)
                    break;
            } else {
                /* Default action: print $0 */
                awk_val_t v0 = awk_get_field(0);
                char t1[64], t2[64];
                size_t l0 = 0, ol = 0;
                const char *ofmt = (g_syms[BI_OFMT].val.str) ? g_syms[BI_OFMT].val.str : "%.6g";
                const char *s0 = val_to_str(&v0, ofmt, t1, sizeof(t1), &l0);
                const char *ors = val_to_str(&g_syms[BI_ORS].val, "%.6g", t2, sizeof(t2), &ol);
                awk_write_all(1, s0, l0);
                if (ol > 0) awk_write_all(1, ors, ol);
                val_free(&v0);
            }
        }
    }
}

void awk_run_end(void)
{
    int i;
    int saved_exit = g_exiting;
    g_exiting = 0;
    for (i = 0; i < g_nrules && !g_exiting; i++) {
        if (g_rules[i].kind == RULE_END && g_rules[i].act_addr >= 0) {
            awk_val_t r = awk_vm_run(g_rules[i].act_addr, NULL);
            val_free(&r);
        }
    }
    if (saved_exit)
        g_exiting = 1;
}

void awk_assign_var_arg(const char *arg)
{
    const char *eq = strchr(arg, '=');
    char name[AWK_MAX_NAME];
    size_t nlen;
    int sid;
    if (!eq || eq == arg)
        awk_die2("invalid variable assignment", arg);
    nlen = (size_t)(eq - arg);
    if (nlen >= sizeof(name))
        nlen = sizeof(name) - 1;
    memcpy(name, arg, nlen);
    name[nlen] = '\0';
    sid = sym_find_or_add(name);
    val_free(&g_syms[sid].val);
    g_syms[sid].val = val_numstr(eq + 1, strlen(eq + 1));
}
