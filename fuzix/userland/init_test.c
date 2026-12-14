#include "fuzix_sys.h"

static int tty_fd;
static int status_word;

static void puts_tty(const char *s)
{
    int n = 0;
    while (s[n])
        n++;
    write(tty_fd, s, n);
}

int main(int argc, char **argv)
{
    int pid;
    (void)argc;
    (void)argv;

    tty_fd = open("/tty1", O_RDWR, 0);
    puts_tty("C_INIT_OK\r\n");

    pid = fork();
    if (pid == 0) {
        puts_tty("C_CHILD_OK\r\n");
        _exit(0);
    }
    waitpid(pid, &status_word, 0);
    puts_tty("C_FORK_OK\r\n");
    for (;;) {
        /* halt cleanly in test */
        __asm__(" wai");
    }
    return 0;
}
