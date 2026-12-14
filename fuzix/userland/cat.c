#include "fuzix_sys.h"

static char io_buf[128];

static void puts_err(const char *s)
{
    int n = 0;
    while (s[n])
        n++;
    if (n > 0)
        write(2, s, n);
}

static void copy_fd(int fd)
{
    int n;
    while ((n = read(fd, io_buf, sizeof(io_buf))) > 0)
        write(1, io_buf, n);
}

int main(int argc, char **argv)
{
    int i, fd;
    if (argc < 2) {
        copy_fd(0);
        return 0;
    }
    for (i = 1; i < argc; i++) {
        fd = open(argv[i], O_RDONLY, 0);
        if (fd < 0) {
            puts_err("cat: cannot open ");
            puts_err(argv[i]);
            puts_err("\r\n");
            return 1;
        }
        copy_fd(fd);
        close(fd);
    }
    return 0;
}
