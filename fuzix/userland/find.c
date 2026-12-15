/* Compact POSIX-style find for AIM-65 NEO FUZIX */
#include <dirent.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>

static const char *name_pat = NULL;
static char type_filter = 0;

static int glob_match(const char *pat, const char *str)
{
    while (*pat) {
        if (*pat == '*') {
            pat++;
            if (!*pat)
                return 1;
            while (*str) {
                if (glob_match(pat, str))
                    return 1;
                str++;
            }
            return 0;
        } else if (*pat == '?') {
            if (!*str)
                return 0;
            pat++;
            str++;
        } else {
            if (*pat != *str)
                return 0;
            pat++;
            str++;
        }
    }
    return *str == '\0';
}

static const char *base_name(const char *p)
{
    const char *s = strrchr(p, '/');
    return (s && s[1]) ? (s + 1) : p;
}

static int matches(const char *path, const struct stat *st)
{
    if (type_filter) {
        unsigned int m = st->st_mode & S_IFMT;
        if (type_filter == 'f' && m != S_IFREG) return 0;
        if (type_filter == 'd' && m != S_IFDIR) return 0;
        if (type_filter == 'c' && m != S_IFCHR) return 0;
        if (type_filter == 'b' && m != S_IFBLK) return 0;
    }
    if (name_pat && !glob_match(name_pat, base_name(path)))
        return 0;
    return 1;
}

static void walk(const char *path)
{
    struct stat st;
    DIR *d;
    struct dirent *de;
    char child[256];
    size_t plen;

    if (stat(path, &st) < 0)
        return;
    if (matches(path, &st))
        printf("%s\n", path);
    if ((st.st_mode & S_IFMT) != S_IFDIR)
        return;

    d = opendir(path);
    if (!d)
        return;
    plen = strlen(path);
    while ((de = readdir(d)) != NULL) {
        if (de->d_name[0] == '.' &&
            (de->d_name[1] == '\0' || (de->d_name[1] == '.' && de->d_name[2] == '\0')))
            continue;
        if (plen + strlen(de->d_name) + 2 >= sizeof(child))
            continue;
        strcpy(child, path);
        if (plen > 0 && child[plen - 1] != '/')
            strcat(child, "/");
        strcat(child, de->d_name);
        walk(child);
    }
    closedir(d);
}

int main(int argc, char **argv)
{
    const char *roots[16];
    int nroots = 0, i;

    for (i = 1; i < argc; i++) {
        if (argv[i][0] == '-')
            break;
        if (nroots < 16)
            roots[nroots++] = argv[i];
    }
    if (nroots == 0)
        roots[nroots++] = ".";

    for (; i < argc; i++) {
        if (strcmp(argv[i], "-name") == 0 && i + 1 < argc) {
            name_pat = argv[++i];
        } else if (strcmp(argv[i], "-type") == 0 && i + 1 < argc) {
            type_filter = argv[++i][0];
        } else if (strcmp(argv[i], "-print") == 0) {
            /* default action */
        } else {
            fprintf(stderr, "find: unknown predicate %s\n", argv[i]);
            return 2;
        }
    }

    for (i = 0; i < nroots; i++)
        walk(roots[i]);
    return 0;
}
