#include "fuzix_sys.h"

struct fuzix_dirent {
    unsigned short d_ino;
    char d_name[30];
};

static struct fuzix_dirent dbuf[8];

static void puts_out(const char *s)
{
    int n = 0;
    while (s[n] && n < 30)
        n++;
    if (n > 0)
        write(1, s, n);
}

static void list_dir(const char *path)
{
    int fd, n, count, i;
    fd = open(path, O_RDONLY, 0);
    if (fd < 0) {
        puts_out("ls: cannot open ");
        puts_out(path);
        write(1, "\r\n", 2);
        return;
    }
    while ((n = read(fd, dbuf, sizeof(dbuf))) > 0) {
        count = n / (int)sizeof(struct fuzix_dirent);
        for (i = 0; i < count; i++) {
            if (dbuf[i].d_ino == 0)
                continue;
            if (dbuf[i].d_name[0] == '.')
                continue;
            puts_out(dbuf[i].d_name);
            write(1, "\r\n", 2);
        }
    }
    close(fd);
}

int main(int argc, char **argv)
{
    int i;
    if (argc < 2) {
        list_dir(".");
    } else {
        for (i = 1; i < argc; i++)
            list_dir(argv[i]);
    }
    return 0;
}
