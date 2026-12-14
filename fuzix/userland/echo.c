#include "fuzix_sys.h"

static void put_str(const char *s)
{
    int n = 0;
    while (s[n])
        n++;
    if (n > 0)
        write(1, s, n);
}

int main(int argc, char **argv)
{
    int i;
    for (i = 1; i < argc; i++) {
        if (i > 1)
            write(1, " ", 1);
        put_str(argv[i]);
    }
    write(1, "\r\n", 2);
    return 0;
}
