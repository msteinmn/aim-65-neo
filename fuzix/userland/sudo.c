#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>

int main(int argc, char **argv)
{
    if (argc < 2) {
        fprintf(stderr, "Usage: sudo <command> [args...]\n");
        return 2;
    }
    if (geteuid() != 0) {
        fprintf(stderr, "sudo: must be setuid root\n");
        return 1;
    }
    if (setgid(0) < 0 || setuid(0) < 0) {
        perror("sudo: setuid");
        return 1;
    }
    execvp(argv[1], &argv[1]);
    perror(argv[1]);
    return 127;
}
