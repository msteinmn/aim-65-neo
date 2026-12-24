#include "awk.h"
#include <errno.h>
#include <fcntl.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

static void usage(void)
{
    awk_puts_fd(2, "Usage: awk [-S] [-F fs] [-v var=val]... [-f progfile | 'program'] [file...]\n");
    exit(2);
}

static char *read_entire_file(const char *path)
{
    int fd = open(path, O_RDONLY);
    size_t cap = 512, len = 0;
    char *buf;
    if (fd < 0)
        awk_die2("cannot open program file", path);
    buf = (char *)awk_xmalloc(cap);
    for (;;) {
        ssize_t n;
        if (len + 256 >= cap) {
            cap *= 2;
            buf = (char *)awk_xrealloc(buf, cap);
        }
        n = read(fd, buf + len, cap - len - 1);
        if (n < 0) {
            if (errno == EINTR) continue;
            close(fd);
            free(buf);
            awk_die2("read error", path);
        }
        if (n == 0)
            break;
        len += (size_t)n;
    }
    close(fd);
    buf[len] = '\0';
    return buf;
}

static int is_var_assign(const char *s)
{
    const char *eq = strchr(s, '=');
    const char *p;
    if (!eq || eq == s)
        return 0;
    if (!((s[0] >= 'a' && s[0] <= 'z') || (s[0] >= 'A' && s[0] <= 'Z') || s[0] == '_'))
        return 0;
    for (p = s + 1; p < eq; p++) {
        if (!((*p >= 'a' && *p <= 'z') || (*p >= 'A' && *p <= 'Z') ||
              (*p >= '0' && *p <= '9') || *p == '_'))
            return 0;
    }
    return 1;
}

static void process_fd(int fd, const char *fname)
{
    size_t rlen = 0;
    awk_vm_set_input(fd, fname);
    while (!g_exiting && awk_read_record(fd, g_rec_buf, sizeof(g_rec_buf), &rlen)) {
        awk_num_t nr  = AWK_ADD(val_to_num(&g_syms[BI_NR].val), AWK_I32_TO_N(1));
        awk_num_t fnr = AWK_ADD(val_to_num(&g_syms[BI_FNR].val), AWK_I32_TO_N(1));
        g_syms[BI_NR].val = val_num(nr);
        g_syms[BI_FNR].val = val_num(fnr);
        awk_set_record(g_rec_buf, rlen);
        awk_run_record();
    }
}

static int has_main_or_end_rules(int *has_main_out)
{
    int i, has_main = 0, has_end = 0;
    for (i = 0; i < g_nrules; i++) {
        if (g_rules[i].kind == RULE_MAIN || g_rules[i].kind == RULE_RANGE)
            has_main = 1;
        else if (g_rules[i].kind == RULE_END)
            has_end = 1;
    }
    if (has_main_out) *has_main_out = has_main;
    return has_main || has_end;
}

int main(int argc, char **argv)
{
    int i = 1;
    char *prog_buf = NULL;
    size_t prog_len = 0;
    const char *v_assigns[16];
    int nv_assigns = 0;
    const char *fs_arg = NULL;
    int has_main = 0;
    int need_input = 0;
    int nfiles = 0;

    awk_rt_init();

    while (i < argc && argv[i][0] == '-' && argv[i][1] != '\0') {
        const char *a = argv[i];
        if (strcmp(a, "--") == 0) {
            i++;
            break;
        }
        if (strcmp(a, "-S") == 0) {
            g_sandbox = 1;
            i++;
        } else if (a[1] == 'F') {
            if (a[2] != '\0') fs_arg = a + 2;
            else if (i + 1 < argc) fs_arg = argv[++i];
            else usage();
            i++;
        } else if (a[1] == 'v') {
            const char *va = (a[2] != '\0') ? (a + 2) : (i + 1 < argc ? argv[++i] : NULL);
            if (!va) usage();
            if (nv_assigns < 16)
                v_assigns[nv_assigns++] = va;
            i++;
        } else if (a[1] == 'f') {
            const char *pf = (a[2] != '\0') ? (a + 2) : (i + 1 < argc ? argv[++i] : NULL);
            char *chunk;
            size_t clen;
            if (!pf) usage();
            chunk = read_entire_file(pf);
            clen = strlen(chunk);
            prog_buf = (char *)awk_xrealloc(prog_buf, prog_len + clen + 2);
            if (prog_len > 0) prog_buf[prog_len++] = '\n';
            memcpy(prog_buf + prog_len, chunk, clen);
            prog_len += clen;
            prog_buf[prog_len] = '\0';
            free(chunk);
            i++;
        } else {
            awk_die2("unknown option", a);
        }
    }

    if (!prog_buf) {
        if (i >= argc)
            usage();
        prog_buf = awk_xstrndup(argv[i], strlen(argv[i]));
        i++;
    }

    /* Apply -F and -v before BEGIN */
    if (fs_arg) {
        /* Support common escape \t in -F */
        if (fs_arg[0] == '\\' && fs_arg[1] == 't' && fs_arg[2] == '\0') {
            val_free(&g_syms[BI_FS].val);
            g_syms[BI_FS].val = val_str("\t", 1);
        } else {
            val_free(&g_syms[BI_FS].val);
            g_syms[BI_FS].val = val_str(fs_arg, strlen(fs_arg));
        }
    }
    {
        int k;
        for (k = 0; k < nv_assigns; k++)
            awk_assign_var_arg(v_assigns[k]);
    }

    /* Populate ARGC / ARGV[0..n] */
    {
        int arg_idx = 0;
        awk_val_t *slot = arr_get_ref(&g_syms[BI_ARGV].arr, "0", 1);
        val_free(slot);
        *slot = val_str("awk", 3);
        arg_idx = 1;
        for (; i < argc; i++) {
            char kb[16];
            awk_fmt_num(AWK_I32_TO_N(arg_idx), "%.6g", kb, sizeof(kb));
            slot = arr_get_ref(&g_syms[BI_ARGV].arr, kb, 1);
            val_free(slot);
            *slot = val_str(argv[i], strlen(argv[i]));
            arg_idx++;
            nfiles++;
        }
        val_free(&g_syms[BI_ARGC].val);
        g_syms[BI_ARGC].val = val_num(AWK_I32_TO_N(arg_idx));
    }

    /* Parse program into bytecode */
    awk_parse_program(prog_buf);
    free(prog_buf);

    /* Run BEGIN blocks */
    awk_run_begin();

    /* Process input files (or stdin) if program has main/END rules */
    need_input = has_main_or_end_rules(&has_main);
    if (!g_exiting && (has_main || (need_input && nfiles > 0))) {
        int argc_n = (int)AWK_N_TO_I32(val_to_num(&g_syms[BI_ARGC].val));
        int any_file = 0;
        int k;

        for (k = 1; k < argc_n && !g_exiting; k++) {
            char kb[16];
            awk_val_t *slot;
            const char *arg;
            awk_fmt_num(AWK_I32_TO_N(k), "%.6g", kb, sizeof(kb));
            slot = arr_get_ref(&g_syms[BI_ARGV].arr, kb, 0);
            if (!slot || !slot->str || slot->len == 0)
                continue;
            arg = slot->str;
            if (is_var_assign(arg)) {
                awk_assign_var_arg(arg);
                continue;
            }
            any_file = 1;
            if (strcmp(arg, "-") == 0) {
                process_fd(0, "-");
            } else {
                int fd = open(arg, O_RDONLY);
                if (fd < 0)
                    awk_die2("cannot open input file", arg);
                process_fd(fd, arg);
                close(fd);
            }
        }
        if (!any_file && has_main && !g_exiting)
            process_fd(0, "");
    }

    /* Run END blocks (even if exit was called, matching POSIX awk) */
    awk_run_end();

    awk_rt_cleanup();
    return g_exit_code;
}
