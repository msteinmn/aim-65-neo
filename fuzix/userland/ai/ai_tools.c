#include "ai.h"

#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <stdio.h> /* rename() prototype only; no stdio functions linked */
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <sys/utsname.h>
#include <sys/wait.h>
#include <unistd.h>

extern char **environ;

/* Shared static work buffers keep 65C816 Bank-0 C stack depth under 200 bytes. */
static char g_tool_path[AI_MAX_CWD];
static char g_tool_io[64];

static void print_preview_line(const char *prefix, const char *text)
{
    ai_sbuf_t sb;
    int count = 0;

    ai_sb_init(&sb, g_ai_tmp, sizeof(g_ai_tmp));
    ai_sb_puts(&sb, prefix);
    while (text && *text && count < 68) {
        char c = *text++;
        if (c == '\n') {
            ai_sb_puts(&sb, "\\n");
            count += 2;
        } else if (c == '\r') {
            /* skip */
        } else if (c == '\t') {
            ai_sb_puts(&sb, "\\t");
            count += 2;
        } else {
            ai_sb_putc(&sb, c);
            count++;
        }
    }
    if (text && *text)
        ai_sb_puts(&sb, "...");
    ai_sb_putc(&sb, '\n');
    ai_write_all(2, sb.dst, sb.len);
}

static size_t count_lines(const char *s)
{
    size_t lines = 0;
    int saw_any = 0;
    while (s && *s) {
        saw_any = 1;
        if (*s == '\n')
            lines++;
        s++;
    }
    if (saw_any && lines == 0)
        lines = 1;
    return lines;
}

/* ---------------- approval gate ---------------- */

static int confirm_tool(ai_cfg_t *cfg, int approve_bit)
{
    char ans[16];
    int rrc;
    char c;

    if (cfg->auto_yes || (cfg->approve_mask & approve_bit))
        return 1;

    if (!cfg->stdin_tty)
        return 0;

    ai_err_raw(cfg->plain, AI_CLR_YEL, "Allow? [y]es / [n]o / [a]lways / [q]uit turn: ", 0);

    g_ai_sigint = 0;
    rrc = ai_read_line_stdin(ans, sizeof(ans));
    if (rrc <= 0) {
        g_ai_sigint = 0;
        ai_write_all(2, "\n", 1U);
        return -1;
    }

    c = ans[0];
    if (c == 'y' || c == 'Y')
        return 1;
    if (c == 'a' || c == 'A') {
        cfg->approve_mask |= approve_bit;
        return 1;
    }
    if (c == 'q' || c == 'Q')
        return -1;
    return 0;
}

/* ---------------- run_shell ---------------- */

static int execv_capture(const char *prog, char *const argv[],
                         char *out, size_t out_cap,
                         int *rc_out, int *intr_out)
{
    int pfd[2];
    pid_t pid;
    int status = 0;
    int interrupted = 0;
    int killed = 0;
    char *scratch;
    size_t scratch_cap = 0;
    size_t head_cap;
    size_t tail_cap;
    size_t head_len = 0;
    size_t tail_len = 0;
    size_t tail_pos = 0;
    unsigned long total_bytes = 0UL;
    char *tail_buf;

    *rc_out = 1;
    *intr_out = 0;

    if (pipe(pfd) < 0) {
        ai_sbuf_t sb;
        ai_sb_init(&sb, out, out_cap);
        ai_sb_put_errno(&sb, "pipe", errno);
        return 0;
    }

    pid = fork();
    if (pid < 0) {
        int e = errno;
        ai_sbuf_t sb;
        close(pfd[0]);
        close(pfd[1]);
        ai_sb_init(&sb, out, out_cap);
        ai_sb_put_errno(&sb, "fork", e);
        return 0;
    }

    if (pid == 0) {
        int devnull;
        int sfd = ai_proto_get_fd();

        close(pfd[0]);
        if (sfd >= 0 && sfd != pfd[1])
            close(sfd);
        (void)dup2(pfd[1], 1);
        (void)dup2(pfd[1], 2);
        if (pfd[1] > 2)
            close(pfd[1]);

        devnull = open("/dev/null", O_RDONLY);
        if (devnull >= 0) {
            if (devnull != 0) {
                (void)dup2(devnull, 0);
                close(devnull);
            }
        }

        signal(SIGINT, SIG_DFL);
#ifdef AI_HOST_BUILD
        (void)prog;
        execvp(argv[0], argv);
#else
        execve(prog, argv, environ);
#endif
        _exit(127);
    }

    close(pfd[1]);

    scratch = ai_proto_scratch(&scratch_cap);
    head_cap = (out_cap > 96U) ? (out_cap - 96U) / 2U : (out_cap / 2U);
    if (head_cap > 450U)
        head_cap = 450U;
    tail_cap = head_cap;
    if (tail_cap > scratch_cap)
        tail_cap = scratch_cap;
    tail_buf = scratch;

    for (;;) {
        ssize_t n;
        if (g_ai_sigint && !killed) {
            g_ai_sigint = 0;
            interrupted = 1;
            killed = 1;
            (void)kill(pid, SIGINT);
        }
        n = read(pfd[0], g_tool_io, sizeof(g_tool_io));
        if (n < 0) {
            if (errno == EINTR) {
                if (!killed) {
                    g_ai_sigint = 0;
                    interrupted = 1;
                    killed = 1;
                    (void)kill(pid, SIGINT);
                }
                continue;
            }
            break;
        }
        if (n == 0)
            break;

        {
            ssize_t i;
            for (i = 0; i < n; i++) {
                char ch = g_tool_io[i];
                if (ch == '\0')
                    ch = ' ';
                total_bytes++;
                if (head_len < head_cap) {
                    out[head_len++] = ch;
                } else if (tail_cap > 0) {
                    tail_buf[tail_pos] = ch;
                    tail_pos = (tail_pos + 1U) % tail_cap;
                    if (tail_len < tail_cap)
                        tail_len++;
                }
            }
        }
    }
    close(pfd[0]);

    while (waitpid(pid, &status, 0) < 0) {
        if (errno == EINTR) {
            if (!killed) {
                g_ai_sigint = 0;
                interrupted = 1;
                killed = 1;
                (void)kill(pid, SIGINT);
            }
            continue;
        }
        break;
    }

    {
        size_t pos = head_len;
        if (tail_len > 0) {
            unsigned long dropped = total_bytes - (unsigned long)head_len - (unsigned long)tail_len;
            if (dropped > 0UL) {
                char note[44];
                ai_sbuf_t nb;
                size_t k;
                ai_sb_init(&nb, note, sizeof(note));
                ai_sb_puts(&nb, "\n...[truncated ");
                ai_sb_put_ulong(&nb, dropped);
                ai_sb_puts(&nb, " bytes]...\n");
                for (k = 0; k < nb.len && pos + 1 < out_cap; k++)
                    out[pos++] = note[k];
            }
            {
                size_t start = (tail_len == tail_cap) ? tail_pos : 0U;
                size_t k;
                for (k = 0; k < tail_len && pos + 1 < out_cap; k++)
                    out[pos++] = tail_buf[(start + k) % tail_cap];
            }
        }
        if (interrupted) {
            static const char inote[] = "\n[interrupted by user]";
            size_t k;
            for (k = 0; inote[k] && pos + 1 < out_cap; k++)
                out[pos++] = inote[k];
        }
        out[pos] = '\0';
    }

    if (WIFEXITED(status))
        *rc_out = WEXITSTATUS(status);
    else if (WIFSIGNALED(status))
        *rc_out = 128 + (status & 0x7F);
    else
        *rc_out = 1;

    *intr_out = interrupted;
    return (*rc_out == 0 && !interrupted) ? 1 : 0;
}

static int exec_shell_capture(const char *cmd, char *out, size_t out_cap,
                              int *rc_out, int *intr_out)
{
    char *sh_argv[4];
    sh_argv[0] = "sh";
    sh_argv[1] = "-c";
    sh_argv[2] = (char *)cmd;
    sh_argv[3] = NULL;
    return execv_capture("/bin/sh", sh_argv, out, out_cap, rc_out, intr_out);
}

/* ---------------- read_file ---------------- */

static int tool_read_file(const char *path, long start_line, int max_lines,
                          char *out, size_t out_cap, int *rc_out)
{
    int fd;
    ai_sbuf_t sb;
    ssize_t n;
    long cur_line = 1L;
    long end_line;
    int at_bol = 1;
    int checked_bytes = 0;
    int printed_lines = 0;

    if (start_line < 1L)
        start_line = 1L;
    if (max_lines < 1)
        max_lines = 80;
    if (max_lines > 200)
        max_lines = 200;
    end_line = start_line + (long)max_lines - 1L;

    ai_sb_init(&sb, out, out_cap);
    fd = open(path, O_RDONLY);
    if (fd < 0) {
        ai_sb_put_errno(&sb, path, errno);
        *rc_out = 1;
        return 0;
    }

    while ((n = read(fd, g_tool_io, sizeof(g_tool_io))) > 0) {
        ssize_t i;
        for (i = 0; i < n; i++) {
            unsigned char ch = (unsigned char)g_tool_io[i];
            if (checked_bytes < 512) {
                checked_bytes++;
                if (ch == 0) {
                    close(fd);
                    ai_sb_init(&sb, out, out_cap);
                    ai_sb_puts(&sb, "binary file rejected: ");
                    ai_sb_puts(&sb, path);
                    *rc_out = 1;
                    return 0;
                }
            }

            if (cur_line >= start_line && cur_line <= end_line) {
                if (at_bol) {
                    if (sb.len + 24U >= sb.cap) {
                        sb.truncated = 1;
                        break;
                    }
                    ai_sb_put_ulong(&sb, (unsigned long)cur_line);
                    ai_sb_puts(&sb, ": ");
                    at_bol = 0;
                    printed_lines++;
                }
                if (ch == '\r')
                    continue;
                if (sb.len + 20U >= sb.cap && ch != '\n') {
                    sb.truncated = 1;
                    break;
                }
                ai_sb_putc(&sb, (char)ch);
            }

            if (ch == '\n') {
                cur_line++;
                at_bol = 1;
                if (cur_line > end_line)
                    break;
            }
        }
        if (sb.truncated || cur_line > end_line)
            break;
    }
    close(fd);

    if (n < 0) {
        ai_sb_init(&sb, out, out_cap);
        ai_sb_put_errno(&sb, path, errno);
        *rc_out = 1;
        return 0;
    }

    if (sb.truncated)
        ai_sb_puts(&sb, "\n...[truncated]\n");
    else if (printed_lines == 0) {
        if (checked_bytes == 0) {
            ai_sb_puts(&sb, "(empty file)");
        } else {
            ai_sb_puts(&sb, "(no lines in range; file has ");
            ai_sb_put_ulong(&sb, (unsigned long)(at_bol ? cur_line - 1L : cur_line));
            ai_sb_puts(&sb, " lines)");
        }
    }

    *rc_out = 0;
    return 1;
}

/* ---------------- write_file ---------------- */

static int write_all_fd(int fd, const char *buf, size_t len)
{
    size_t done = 0;
    while (done < len) {
        ssize_t n = write(fd, buf + done, len - done);
        if (n < 0) {
            if (errno == EINTR)
                continue;
            return -1;
        }
        if (n == 0)
            return -1;
        done += (size_t)n;
    }
    return 0;
}

static int tool_write_file(const char *path, const char *text,
                           char *out, size_t out_cap, int *rc_out)
{
    int fd;
    size_t len = strlen(text);
    ai_sbuf_t sb;

    ai_sb_init(&sb, out, out_cap);
    fd = open(path, O_WRONLY | O_CREAT | O_TRUNC, 0644);
    if (fd < 0) {
        ai_sb_put_errno(&sb, path, errno);
        *rc_out = 1;
        return 0;
    }
    if (write_all_fd(fd, text, len) < 0) {
        int e = errno;
        close(fd);
        ai_sb_put_errno(&sb, path, e);
        *rc_out = 1;
        return 0;
    }
    if (close(fd) < 0) {
        ai_sb_put_errno(&sb, path, errno);
        *rc_out = 1;
        return 0;
    }

    ai_sb_puts(&sb, "wrote ");
    ai_sb_put_ulong(&sb, (unsigned long)len);
    ai_sb_puts(&sb, " bytes (");
    ai_sb_put_ulong(&sb, (unsigned long)count_lines(text));
    ai_sb_puts(&sb, " lines) to ");
    ai_sb_puts(&sb, path);
    *rc_out = 0;
    return 1;
}

/* ---------------- edit_file (streaming single-match patcher) ---------------- */

static void build_tmp_path(const char *path, char *tmp, size_t cap)
{
    const char *slash = strrchr(path, '/');
    size_t dlen;
    if (!slash) {
        ai_copy_str(tmp, cap, ".ai_edit.tmp");
        return;
    }
    dlen = (size_t)(slash - path + 1);
    if (dlen + 13U >= cap) {
        ai_copy_str(tmp, cap, "/tmp/.ai_edit.tmp");
        return;
    }
    memcpy(tmp, path, dlen);
    memcpy(tmp + dlen, ".ai_edit.tmp", 13U);
}

static int copy_fd_bytes(int sfd, int dfd, long limit, char *buf, size_t cap)
{
    long rem = limit;
    while (limit < 0L || rem > 0L) {
        size_t want = cap;
        ssize_t n;
        if (limit >= 0L && (long)want > rem)
            want = (size_t)rem;
        n = read(sfd, buf, want);
        if (n < 0) {
            if (errno == EINTR)
                continue;
            return -1;
        }
        if (n == 0)
            break;
        if (write_all_fd(dfd, buf, (size_t)n) < 0)
            return -1;
        if (limit >= 0L)
            rem -= (long)n;
    }
    return 0;
}

static int tool_edit_file(const char *path, const char *old_s, const char *new_s,
                          char *out, size_t out_cap, int *rc_out)
{
    size_t old_len = strlen(old_s);
    size_t new_len = strlen(new_s);
    size_t win_cap = 0;
    char *win = ai_proto_scratch(&win_cap);
    size_t fill = 0;
    long file_off = 0L;
    long line_no = 1L;
    long match_off = -1L;
    long match_line = 0L;
    int matches = 0;
    int sfd, dfd;
    ai_sbuf_t sb;

    ai_sb_init(&sb, out, out_cap);
    if (old_len == 0U || old_len + 64U > win_cap) {
        ai_sb_puts(&sb, "edit_file: invalid 'old' text length");
        *rc_out = 1;
        return 0;
    }

    sfd = open(path, O_RDONLY);
    if (sfd < 0) {
        ai_sb_put_errno(&sb, path, errno);
        *rc_out = 1;
        return 0;
    }

    for (;;) {
        ssize_t n = read(sfd, win + fill, win_cap - fill);
        size_t i;
        size_t keep;
        size_t advance;

        if (n < 0) {
            int e = errno;
            if (e == EINTR)
                continue;
            close(sfd);
            ai_sb_put_errno(&sb, path, e);
            *rc_out = 1;
            return 0;
        }

        fill += (size_t)n;
        if (fill >= old_len) {
            size_t limit = fill - old_len + 1U;
            long scan_line = line_no;
            for (i = 0; i < limit; i++) {
                if (win[i] == old_s[0] && memcmp(win + i, old_s, old_len) == 0) {
                    matches++;
                    if (matches == 1) {
                        match_off = file_off + (long)i;
                        match_line = scan_line;
                    } else {
                        break;
                    }
                }
                if (win[i] == '\n')
                    scan_line++;
            }
            if (matches > 1)
                break;
        }

        if (n == 0)
            break;

        keep = (old_len > 1U) ? (old_len - 1U) : 0U;
        if (fill > keep) {
            advance = fill - keep;
            for (i = 0; i < advance; i++) {
                if (win[i] == '\n')
                    line_no++;
            }
            if (keep > 0U)
                memmove(win, win + advance, keep);
            file_off += (long)advance;
            fill = keep;
        }
    }

    if (matches == 0) {
        close(sfd);
        ai_sb_puts(&sb, "edit_file: target string not found in ");
        ai_sb_puts(&sb, path);
        *rc_out = 1;
        return 0;
    }
    if (matches > 1) {
        close(sfd);
        ai_sb_puts(&sb, "edit_file: multiple matches found (provide more context)");
        *rc_out = 1;
        return 0;
    }

    if (lseek(sfd, (off_t)0, SEEK_SET) < 0) {
        int e = errno;
        close(sfd);
        ai_sb_put_errno(&sb, path, e);
        *rc_out = 1;
        return 0;
    }

    build_tmp_path(path, g_tool_path, sizeof(g_tool_path));
    dfd = open(g_tool_path, O_WRONLY | O_CREAT | O_TRUNC, 0644);
    if (dfd < 0) {
        int e = errno;
        close(sfd);
        ai_sb_put_errno(&sb, g_tool_path, e);
        *rc_out = 1;
        return 0;
    }

    if (copy_fd_bytes(sfd, dfd, match_off, win, win_cap) < 0 ||
        write_all_fd(dfd, new_s, new_len) < 0 ||
        lseek(sfd, (off_t)(match_off + (long)old_len), SEEK_SET) < 0 ||
        copy_fd_bytes(sfd, dfd, -1L, win, win_cap) < 0) {
        int e = errno;
        close(sfd);
        close(dfd);
        (void)unlink(g_tool_path);
        ai_sb_put_errno(&sb, path, e);
        *rc_out = 1;
        return 0;
    }

    close(sfd);
    if (close(dfd) < 0 || rename(g_tool_path, path) < 0) {
        int e = errno;
        (void)unlink(g_tool_path);
        ai_sb_put_errno(&sb, path, e);
        *rc_out = 1;
        return 0;
    }

    ai_sb_puts(&sb, "edited ");
    ai_sb_puts(&sb, path);
    ai_sb_puts(&sb, " at line ");
    ai_sb_put_ulong(&sb, (unsigned long)match_line);
    *rc_out = 0;
    return 1;
}

/* ---------------- list_dir ---------------- */

static int tool_ro_exec(const char *prog, const char *argv0,
                        const ai_msg_t *req, int ok_on_rc1,
                        char *out, size_t out_cap, int *rc_out)
{
    char *argv[12];
    int ac = 0;
    int intr = 0;
    int ok;

    argv[ac++] = (char *)argv0;
    if (!req->s[0]) {
        if (argv0[0] == 'l') {
            argv[ac++] = "-la";
            argv[ac++] = "--";
            argv[ac++] = (char *)(req->path[0] ? req->path : ".");
        } else {
            ai_copy_str(out, out_cap, "missing tool arguments");
            *rc_out = 2;
            return 0;
        }
    } else {
        size_t scap = 0;
        char *scratch = ai_proto_scratch(&scap);
        char *buf;
        size_t bcap;
        char *p;
        if (scap <= 512U) {
            ai_copy_str(out, out_cap, "scratch too small");
            *rc_out = 2;
            return 0;
        }
        buf = scratch + 512U;
        bcap = scap - 512U;
        ai_copy_str(buf, bcap, req->s);
        p = buf;
        while (*p && ac < 11) {
            argv[ac++] = p;
            while (*p && *p != '\f')
                p++;
            if (*p == '\f')
                *p++ = '\0';
        }
    }
    argv[ac] = NULL;

    ok = execv_capture(prog, argv, out, out_cap, rc_out, &intr);
    if (ok_on_rc1 && !intr && *rc_out == 1) {
        if (!out[0])
            ai_copy_str(out, out_cap, "(no matches)");
        return 1;
    }
    return ok;
}

/* ---------------- sys_info ---------------- */

static struct utsname g_uts;

static int tool_sys_info(char *out, size_t out_cap, int *rc_out)
{
    int sub_rc = 0;
    int sub_intr = 0;
    ai_sbuf_t sb;

    ai_sb_init(&sb, out, out_cap);

    if (uname(&g_uts) == 0) {
        ai_sb_puts(&sb, "OS: ");
        ai_sb_puts(&sb, g_uts.sysname);
        ai_sb_putc(&sb, ' ');
        ai_sb_puts(&sb, g_uts.release);
        ai_sb_putc(&sb, ' ');
        ai_sb_puts(&sb, g_uts.version);
        ai_sb_putc(&sb, ' ');
        ai_sb_puts(&sb, g_uts.machine);
        ai_sb_putc(&sb, '\n');
    }

    if (getcwd(g_tool_path, (int)sizeof(g_tool_path))) {
        ai_sb_puts(&sb, "CWD: ");
        ai_sb_puts(&sb, g_tool_path);
        ai_sb_putc(&sb, '\n');
    }

#ifndef AI_HOST_BUILD
    g_ai_tmp[0] = '\0';
    if (exec_shell_capture("/bin/date 2>/dev/null; /bin/free 2>/dev/null; /bin/fpu status 2>/dev/null",
                           g_ai_tmp, sizeof(g_ai_tmp), &sub_rc, &sub_intr) || g_ai_tmp[0]) {
        ai_sb_puts(&sb, g_ai_tmp);
    }
#else
    (void)sub_rc;
    (void)sub_intr;
#endif

    *rc_out = 0;
    return 1;
}

/* ---------------- dispatcher ---------------- */

int ai_tools_execute(ai_cfg_t *cfg, const ai_msg_t *req,
                     char *out, size_t out_cap,
                     int *ok_out, int *rc_out)
{
    const char *name = req->name;
    int intr = 0;
    ai_sbuf_t hb;

    *ok_out = 0;
    *rc_out = 1;
    if (out_cap > 0)
        out[0] = '\0';

    if (strcmp(name, "run_shell") == 0) {
        int ans;
        ai_err_line(cfg->plain, AI_CLR_YEL, "[TOOL] run_shell: ", req->s);
        ans = confirm_tool(cfg, AI_APPROVE_SHELL);
        if (ans < 0)
            return AI_TOOL_ABORT_TURN;
        if (ans == 0) {
            ai_copy_str(out, out_cap, cfg->stdin_tty ? "denied by user" : "denied (non-interactive; pass -y to allow)");
            return AI_TOOL_DONE;
        }
        *ok_out = exec_shell_capture(req->s, out, out_cap, rc_out, &intr);
        return AI_TOOL_DONE;
    }

    if (strcmp(name, "write_file") == 0) {
        int ans;
        size_t nbytes = strlen(req->s);
        size_t nlines = count_lines(req->s);
        ai_sb_init(&hb, g_ai_tmp, sizeof(g_ai_tmp));
        ai_sb_puts(&hb, req->path);
        ai_sb_puts(&hb, " (");
        ai_sb_put_ulong(&hb, (unsigned long)nbytes);
        ai_sb_puts(&hb, " bytes, ");
        ai_sb_put_ulong(&hb, (unsigned long)nlines);
        ai_sb_puts(&hb, " lines)");
        ai_err_line(cfg->plain, AI_CLR_YEL, "[TOOL] write_file: ", hb.dst);
        ans = confirm_tool(cfg, AI_APPROVE_WRITE);
        if (ans < 0)
            return AI_TOOL_ABORT_TURN;
        if (ans == 0) {
            ai_copy_str(out, out_cap, cfg->stdin_tty ? "denied by user" : "denied (non-interactive; pass -y to allow)");
            return AI_TOOL_DONE;
        }
        *ok_out = tool_write_file(req->path, req->s, out, out_cap, rc_out);
        return AI_TOOL_DONE;
    }

    if (strcmp(name, "edit_file") == 0) {
        int ans;
        ai_err_line(cfg->plain, AI_CLR_YEL, "[TOOL] edit_file: ", req->path);
        print_preview_line("  - ", req->s);
        print_preview_line("  + ", req->s2);
        ans = confirm_tool(cfg, AI_APPROVE_EDIT);
        if (ans < 0)
            return AI_TOOL_ABORT_TURN;
        if (ans == 0) {
            ai_copy_str(out, out_cap, cfg->stdin_tty ? "denied by user" : "denied (non-interactive; pass -y to allow)");
            return AI_TOOL_DONE;
        }
        *ok_out = tool_edit_file(req->path, req->s, req->s2, out, out_cap, rc_out);
        return AI_TOOL_DONE;
    }

    if (strcmp(name, "read_file") == 0) {
        ai_err_line(cfg->plain, AI_CLR_CYN, "[TOOL] read_file: ", req->path);
        *ok_out = tool_read_file(req->path, req->start_line, req->max_lines, out, out_cap, rc_out);
        return AI_TOOL_DONE;
    }

    {
        const char *prog = NULL;
        const char *argv0 = NULL;
        int ok_rc1 = 0;
        if (strcmp(name, "list_dir") == 0)      { prog = "/bin/ls";   argv0 = "ls"; }
        else if (strcmp(name, "grep") == 0)     { prog = "/bin/grep"; argv0 = "grep"; ok_rc1 = 1; }
        else if (strcmp(name, "find") == 0)     { prog = "/bin/find"; argv0 = "find"; }
        else if (strcmp(name, "sed") == 0)      { prog = "/bin/sed";  argv0 = "sed"; }
        else if (strcmp(name, "awk") == 0)      { prog = "/bin/awk";  argv0 = "awk"; }
        if (prog) {
            ai_sb_init(&hb, g_ai_tmp, sizeof(g_ai_tmp));
            ai_sb_puts(&hb, "[TOOL] ");
            ai_sb_puts(&hb, name);
            ai_sb_puts(&hb, ": ");
            ai_err_line(cfg->plain, AI_CLR_CYN, hb.dst, req->path[0] ? req->path : ".");
            *ok_out = tool_ro_exec(prog, argv0, req, ok_rc1, out, out_cap, rc_out);
            return AI_TOOL_DONE;
        }
    }

    if (strcmp(name, "sys_info") == 0) {
        ai_err_line(cfg->plain, AI_CLR_CYN, "[TOOL] ", "sys_info");
        *ok_out = tool_sys_info(out, out_cap, rc_out);
        return AI_TOOL_DONE;
    }

    ai_copy_str(out, out_cap, "unknown tool requested");
    return AI_TOOL_DONE;
}
