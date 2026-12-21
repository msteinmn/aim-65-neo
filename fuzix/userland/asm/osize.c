/*
 *Inspect segment sizes in FUZIX 24-bit object files and POSIX/BSD ar archives.
 */

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <getopt.h>
#include <stdint.h>
#include <ctype.h>
#include <ar.h>

#include "obj.h"

static char *arg0;

static char segname[] = "ATDBZXSLsb123456789EFGHIJ?????PU";

static int do_osize_at(FILE *fp, off_t obj_off, const char *name)
{
    int i;
    static struct objhdr oh;

    if (obj_off > 0 && fseek(fp, obj_off, SEEK_SET) != 0) {
        fprintf(stderr, "%s: %s: seek failed.\n", arg0, name);
        return 1;
    }
    if (fread(&oh, sizeof(oh), 1, fp) != 1 ||
        oh.o_magic != MAGIC_OBJ) {
            fprintf(stderr, "%s: %s: not a valid object file.\n", arg0, name);
            return 1;
    }
    for (i = 0; i < OSEG; i++)
        if (i < 8 || oh.o_size[i])
            printf("%s: %c %4x\n", name, segname[i], oh.o_size[i]);
    return 0;
}

static void ar_clean_name(const char *raw, char *out, size_t osz)
{
    size_t n = 16;
    while (n > 0 && raw[n - 1] == ' ')
        n--;
    if (n > 0 && raw[n - 1] == '/')
        n--;
    if (n >= osz)
        n = osz - 1;
    memcpy(out, raw, n);
    out[n] = '\0';
}

static int do_osize_archive(FILE *fp, const char *arpath)
{
    static struct ar_hdr ah;
    char mname[64];
    static char label[512];
    char numbuf[16];
    off_t pos = SARMAG;
    int rc = 0;

    while (1) {
        unsigned long msize, extlen = 0;
        off_t mpos;
        int skip = 0;
        if (fseek(fp, pos, SEEK_SET) != 0)
            break;
        if (fread(&ah, sizeof(ah), 1, fp) != 1)
            break;
        if (ah.ar_fmag[0] != '`' || ah.ar_fmag[1] != '\n') {
            fprintf(stderr, "%s: %s: bad archive header.\n", arg0, arpath);
            return 1;
        }
        memcpy(numbuf, ah.ar_size, 10);
        numbuf[10] = '\0';
        msize = (unsigned long)atol(numbuf);
        pos += (off_t)sizeof(ah);
        mpos = pos;
        if (memcmp(ah.ar_name, "#1/", 3) == 0) {
            size_t rlen;
            memcpy(numbuf, ah.ar_name + 3, 13);
            numbuf[13] = '\0';
            extlen = (unsigned long)atol(numbuf);
            rlen = (extlen < sizeof(mname) - 1) ? (size_t)extlen : (sizeof(mname) - 1);
            if (rlen > 0 && fread(mname, rlen, 1, fp) != 1)
                break;
            mname[rlen] = '\0';
            mpos = pos + (off_t)extlen;
            if (strncmp(mname, "__.SYMDEF", 9) == 0)
                skip = 1;
        } else {
            ar_clean_name(ah.ar_name, mname, sizeof(mname));
            if (strncmp(mname, "__.SYMDEF", 9) == 0 || mname[0] == '\0' ||
                (ah.ar_name[0] == '/' && (ah.ar_name[1] == ' ' || ah.ar_name[1] == '/')) ||
                strncmp(mname, ".RANLIB", 7) == 0)
                skip = 1;
        }
        if (!skip && extlen <= msize) {
            snprintf(label, sizeof(label), "%s(%s)", arpath, mname);
            rc |= do_osize_at(fp, mpos, label);
        }
        pos += (off_t)msize;
        if (pos & 1)
            pos++;
    }
    return rc;
}

static int do_osize_file(FILE *fp, const char *name)
{
    char magic[SARMAG];
    if (fread(magic, SARMAG, 1, fp) == 1 && memcmp(magic, ARMAG, SARMAG) == 0)
        return do_osize_archive(fp, name);
    rewind(fp);
    return do_osize_at(fp, 0, name);
}

int main(int argc, char *argv[])
{
    int n = 1;
    int err = 0;

    arg0 = argv[0];

    if (argc == 1)
        err |= do_osize_at(stdin, 0, "-");
    else while (n < argc) {
        FILE *fp = fopen(argv[n], "r");
        if (fp == NULL) {
            perror(argv[n]);
            err |= 1;
        } else {
            err |= do_osize_file(fp, argv[n]);
            fclose(fp);
        }
        n++;
    }
    exit(err);
}
