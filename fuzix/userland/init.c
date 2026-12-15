#include "fuzix_sys.h"

static char *sh_argv[2];
static char *sh_envp[3];
static int status_word;
static char root_dev_path[12];
static char mtab_line[32];

static void copy_str(char *dst, const char *src)
{
    while ((*dst++ = *src++) != 0)
        ;
}

static void puts_out(const char *s)
{
    int n = 0;
    while (s[n])
        n++;
    if (n > 0)
        write(1, s, n);
}

int main(int argc, char **argv)
{
    int fd, pid;
    (void)argc;
    (void)argv;

    fd = open("/dev/tty1", O_RDWR, 0);
    if (fd < 0)
        fd = open("/tty1", O_RDWR, 0);
    if (fd >= 0) {
        if (fd != 0) {
            dup2(fd, 0);
            close(fd);
        }
        dup2(0, 1);
        dup2(0, 2);
    }

    copy_str(root_dev_path, "/dev/hda1");
    copy_str(mtab_line, "/dev/hda1 / fuzix rw 0 0\n");
    {
        int p;
        for (p = 0; p < 4; p++) {
            root_dev_path[8] = (char)('1' + p);
            if (umount(root_dev_path, 128) == 0) {
                mtab_line[8] = (char)('1' + p);
                fd = open("/etc/mtab", O_RDWR, 0);
                if (fd >= 0) {
                    write(fd, mtab_line, 25);
                    close(fd);
                }
                break;
            }
        }
        if (p == 4)
            umount("/hda1", 128);
    }

    /* Sync kernel wall-clock time from /dev/rtc (DS3231M) after root mount */
    pid = fork();
    if (pid == 0) {
        sh_argv[0] = "setdate";
        sh_argv[1] = 0;
        execve("/bin/setdate", sh_argv, sh_envp);
        _exit(0);
    }
    if (pid > 0) {
        while (waitpid(-1, &status_word, 0) != pid)
            ;
    }

    puts_out("\r\nAIM-65 NEO FUZIX userland init\r\n");
    sh_argv[0] = "-sh";
    sh_argv[1] = 0;
    sh_envp[0] = "PATH=/bin:/usr/bin:.";
    sh_envp[1] = "TERM=vt100";
    sh_envp[2] = 0;

    for (;;) {
        pid = fork();
        if (pid == 0) {
            execve("/bin/sh", sh_argv, sh_envp);
            execve("/sh", sh_argv, sh_envp);
            puts_out("init: cannot exec /bin/sh\r\n");
            _exit(1);
        }
        if (pid > 0) {
            while (waitpid(-1, &status_word, 0) != pid)
                ;
            puts_out("\r\ninit: respawning /bin/sh\r\n");
        }
    }
    return 0;
}
