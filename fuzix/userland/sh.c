#include "fuzix_sys.h"

static char line[128];
static char path_buf[64];
static char *argv_buf[16];
static char *envp_buf[1];
static int status_word;

static void puts_out(const char *s)
{
    int n = 0;
    while (s[n])
        n++;
    if (n > 0)
        write(1, s, n);
}

static int str_eq(const char *a, const char *b)
{
    while (*a && *b) {
        if (*a != *b)
            return 0;
        a++;
        b++;
    }
    return *a == *b;
}

static int has_slash(const char *s)
{
    while (*s) {
        if (*s == '/')
            return 1;
        s++;
    }
    return 0;
}

static void build_prefix_path(const char *prefix, const char *cmd, char *out)
{
    int i = 0;
    while (*prefix && i < 62)
        out[i++] = *prefix++;
    while (*cmd && i < 63)
        out[i++] = *cmd++;
    out[i] = 0;
}

static int parse_line(char *buf, char **av, int max_av)
{
    int ac = 0;
    char *p = buf;
    while (*p && ac < max_av - 1) {
        while (*p == ' ' || *p == '\t' || *p == '\r' || *p == '\n')
            p++;
        if (!*p)
            break;
        av[ac++] = p;
        while (*p && *p != ' ' && *p != '\t' && *p != '\r' && *p != '\n')
            p++;
        if (*p)
            *p++ = 0;
    }
    av[ac] = 0;
    return ac;
}

int main(int argc, char **argv)
{
    int fd, is_pid1, n, ac, pid;
    (void)argc;
    (void)argv;

    is_pid1 = 0;
    fd = open("/dev/tty1", O_RDWR, 0);
    if (fd < 0)
        fd = open("/tty1", O_RDWR, 0);
    if (fd == 0) {
        /* Booted directly as PID 1 without /init opening stdio first */
        is_pid1 = 1;
        dup2(0, 1);
        dup2(0, 2);
    } else if (fd > 0) {
        /* Inherited fds 0/1/2 from /init */
        close(fd);
    }

    puts_out("SH_READY\r\n");
    envp_buf[0] = 0;

    for (;;) {
        puts_out("$ ");
        n = read(0, line, sizeof(line) - 1);
        if (n <= 0)
            break;
        line[n] = 0;
        ac = parse_line(line, argv_buf, 16);
        if (ac == 0)
            continue;
        if (str_eq(argv_buf[0], "exit")) {
            puts_out("SH_BYE\r\n");
            break;
        }
        pid = fork();
        if (pid == 0) {
            if (has_slash(argv_buf[0])) {
                execve(argv_buf[0], argv_buf, envp_buf);
            } else {
                build_prefix_path("/bin/", argv_buf[0], path_buf);
                execve(path_buf, argv_buf, envp_buf);
                build_prefix_path("/", argv_buf[0], path_buf);
                execve(path_buf, argv_buf, envp_buf);
            }
            puts_out("exec failed: ");
            puts_out(argv_buf[0]);
            puts_out("\r\n");
            _exit(127);
        } else if (pid > 0) {
            waitpid(pid, &status_word, 0);
        } else {
            puts_out("fork failed\r\n");
        }
    }

    if (is_pid1) {
        for (;;)
            __asm__(" wai");
    }
    return 0;
}
