/*
 *Inspect symbols in FUZIX 24-bit object files and POSIX/BSD ar archives.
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
static int err;
static int show_debug = 1;
static int show_name;
static int show_undef;

static char segname[] = "ACDBZXSLsb123456789EFGHIJ?????PU";

static int do_nm_at(FILE *fp, off_t obj_off, long max_len, const char *name)
{
    static struct objhdr oh;
    off_t base;
    uint8_t type;
    int c;
    uint16_t addr;
    char symname[NAMELEN + 1];

    if (show_name)
        printf("%s:\n", name);
    if (obj_off > 0 && fseek(fp, obj_off, SEEK_SET)) {
        fprintf(stderr, "%s: %s: seek failed.\n", arg0, name);
        return 1;
    }
    if (fread(&oh, sizeof(oh), 1, fp) != 1 ||
        oh.o_magic != MAGIC_OBJ) {
            fprintf(stderr, "%s: %s: not a valid object file.\n", arg0, name);
            return 1;
    }
    base = oh.o_symbase;
    if (base == 0) {
        fprintf(stderr, "%s: %s: no symbols.\n", arg0, name);
        return 0;
    }
    if (fseek(fp, obj_off + base, SEEK_SET)) {
        fprintf(stderr, "%s: %s: truncated file ?\n", arg0, name);
        return 1;
    }
    while (1) {
        if (max_len >= 0 && base >= (off_t)max_len)
            return 0;
        if (base >= oh.o_dbgbase && show_debug == 0)
            break;
        c = fgetc(fp);
        if (c == EOF)
            return 0;
        type = (uint8_t)c;
        base++;
        if (fread(symname, NAMELEN, 1, fp) != 1)
            return 0;
        base += NAMELEN;
        symname[NAMELEN] = 0;
        addr = (uint16_t)(fgetc(fp) & 0xFF);
        addr |= (uint16_t)((fgetc(fp) & 0xFF) << 8);
        base += 2;
        c = segname[type & S_SEGMENT];
        if (!(type & S_UNKNOWN)) {
            if (show_undef)
                continue;
        } else {
            if (c != 'U')
                c = tolower(c);
            addr = 0;
        }
        printf("%04X %c %s\n", addr, c, symname);
    }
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

static int do_nm_archive(FILE *fp, const char *arpath)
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
            int saved = show_name;
            snprintf(label, sizeof(label), "%s(%s)", arpath, mname);
            show_name = 1;
            rc |= do_nm_at(fp, mpos, (long)(msize - extlen), label);
            show_name = saved;
        }
        pos += (off_t)msize;
        if (pos & 1)
            pos++;
    }
    return rc;
}

static int do_nm_file(FILE *fp, const char *name)
{
    char magic[SARMAG];
    if (fread(magic, SARMAG, 1, fp) == 1 && memcmp(magic, ARMAG, SARMAG) == 0)
        return do_nm_archive(fp, name);
    rewind(fp);
    printf("%s:\n", name);
    return do_nm_at(fp, 0, -1L, name);
}

int main(int argc, char *argv[])
{
    int opt;
    arg0 = argv[0];

    while ((opt = getopt(argc, argv, "oAug")) != -1) {
        switch (opt) {
            case 'o':
            case 'A':
                show_name = 1;
                break;
            case 'u':
                show_undef = 1;
                break;
            case 'g':
                show_debug = 0;
                break;
            default:
                fprintf(stderr, "%s: name ...\n", argv[0]);
                exit(1);
        }
    }

    if (argc - optind > 1)
        show_name = 1;

    if (optind >= argc)
        err |= do_nm_at(stdin, 0, -1L, "-");
    else while (optind < argc) {
        FILE *fp = fopen(argv[optind], "r");
        if (fp == NULL) {
            perror(argv[optind]);
            err |= 1;
        } else {
            err |= do_nm_file(fp, argv[optind]);
            fclose(fp);
        }
        optind++;
    }
    exit(err);
}
