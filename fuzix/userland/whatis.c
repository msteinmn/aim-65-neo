#include <unistd.h>
#include <stdio.h>
int main(int argc, char **argv) {
    char *args[64]; int i, n = 0;
    if (argc < 2) { fprintf(stderr, "usage: whatis page...\n"); return 1; }
    args[n++] = "man"; args[n++] = "-f";
    for (i = 1; i < argc && n < 62; i++) args[n++] = argv[i];
    args[n] = 0;
    execv("/bin/man", args);
    perror("whatis"); return 1;
}
