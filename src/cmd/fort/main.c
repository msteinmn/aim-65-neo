#include "forneo.h"
#include <ctype.h>
#include <stdio.h>
#include <string.h>

/* Static BSS allocation keeps 65C816 LoStack ($00:0300..$00:0FFF) usage minimal */
static CompilerState g_cs;
static Lexer         g_lx;
static char          g_default_out[FN_MAX_PATH];

static void print_usage(void) {
#ifdef FORT_ON_FUZIX
    printf("USAGE: fort [-c|--check] [-v] [-o <out>] [--target=fuzix|pgz] <input.for> [output]\n");
    printf("AIM-65 NEO Fortran 77 Subset Compiler (FOR-NEO v1, FUZIX)\n");
#else
    printf("USAGE: FORT [-c|--check] [-v] [--standalone] <input.for> [output.pgz]\n");
    printf("AIM-65 NEO Fortran 77 Subset Compiler (FOR-NEO v1)\n");
#endif
}

/* Derive default SD-DOS .PGZ path from input path (e.g. SIEVE.FOR -> SIEVE.PGZ) */
static const char *derive_pgz_path(const char *in_path) {
    size_t len = strlen(in_path);
    size_t slash = 0;
    size_t dot = len;
    size_t i;

    if (len >= FN_MAX_PATH - 5) {
        return "A.PGZ";
    }
    for (i = 0; i < len; i++) {
        if (in_path[i] == '/' || in_path[i] == '\\') {
            slash = i + 1;
        }
    }
    for (i = len; i > slash; i--) {
        if (in_path[i - 1] == '.') {
            dot = i - 1;
            break;
        }
    }
    memcpy(g_default_out, in_path, dot);
    memcpy(g_default_out + dot, ".PGZ", 5);
    return g_default_out;
}

#ifdef FORT_TARGET_FUZIX
/* Derive default FUZIX executable path from input path (e.g. hello.for -> hello) */
static const char *derive_fuzix_path(const char *in_path) {
    size_t len = strlen(in_path);
    size_t slash = 0;
    size_t dot = len;
    size_t i;

    if (len >= FN_MAX_PATH - 5) {
        return "a.out";
    }
    for (i = 0; i < len; i++) {
        if (in_path[i] == '/' || in_path[i] == '\\') {
            slash = i + 1;
        }
    }
    for (i = len; i > slash; i--) {
        if (in_path[i - 1] == '.') {
            dot = i - 1;
            break;
        }
    }
    if (dot == len || dot == slash) {
        memcpy(g_default_out, in_path, len);
        memcpy(g_default_out + len, ".out", 5);
    } else {
        memcpy(g_default_out, in_path, dot);
        g_default_out[dot] = '\0';
    }
    return g_default_out;
}
#endif

int main(int argc, char **argv) {
    const char *in_path = NULL;
    const char *out_path = NULL;
    int check_only = 0;
    int verbose = 0;
    int standalone = 0;
#ifdef FORT_ON_FUZIX
    int target_fuzix = 1;
#elif defined(FORT_TARGET_FUZIX)
    int target_fuzix = 0;
#endif
    int i;
    FILE *fp;

    for (i = 1; i < argc; i++) {
        if (strcmp(argv[i], "--check") == 0 || strcmp(argv[i], "-c") == 0) {
            check_only = 1;
        } else if (strcmp(argv[i], "-v") == 0 || strcmp(argv[i], "--verbose") == 0) {
            verbose = 1;
        } else if (strcmp(argv[i], "--standalone") == 0) {
            standalone = 1;
#ifdef FORT_TARGET_FUZIX
        } else if (strcmp(argv[i], "--target=fuzix") == 0) {
            target_fuzix = 1;
        } else if (strcmp(argv[i], "--target=pgz") == 0) {
            target_fuzix = 0;
        } else if (strcmp(argv[i], "-o") == 0 && i + 1 < argc) {
            out_path = argv[++i];
#endif
        } else if (strcmp(argv[i], "-h") == 0 || strcmp(argv[i], "--help") == 0) {
            print_usage();
            return 0;
        } else if (argv[i][0] == '-') {
            printf("FORT: unknown option '%s'\n", argv[i]);
            return 2;
        } else if (!in_path) {
            in_path = argv[i];
        } else if (!out_path) {
            out_path = argv[i];
        } else {
            printf("FORT: too many arguments\n");
            return 2;
        }
    }

    if (!in_path) {
        print_usage();
        return 2;
    }
    if (!out_path) {
#ifdef FORT_TARGET_FUZIX
        out_path = target_fuzix ? derive_fuzix_path(in_path) : derive_pgz_path(in_path);
#else
        out_path = derive_pgz_path(in_path);
#endif
    }

    fp = fopen(in_path, "r");
    if (!fp) {
        printf("FORT: cannot open '%s'\n", in_path);
        return 1;
    }

    fn_init(&g_cs);
    g_cs.check_only = (uint8_t)check_only;
    g_cs.verbose = (uint8_t)verbose;
    g_cs.standalone = (uint8_t)standalone;
#ifdef FORT_TARGET_FUZIX
    g_cs.target_fuzix = (uint8_t)target_fuzix;
#endif
    if (!check_only) cg_init(&g_cs);
    lex_init(&g_lx, fp, in_path);

    if (!parse_file(&g_cs, &g_lx)) {
        fclose(fp);
        printf("%s:%u: [%s] %s\n",
               in_path, g_cs.diag_line,
               fn_diag_name(g_cs.diag_kind), g_cs.diag_msg);
        return 1;
    }
    fclose(fp);

    if (verbose || check_only) {
        printf("OK: %s (%u unit%s, %u global%s)\n",
               in_path,
               g_cs.total_units, (g_cs.total_units == 1) ? "" : "s",
               g_cs.global_count, (g_cs.global_count == 1) ? "" : "s");
    }

    if (!check_only) {
        if (!cg_finalize_and_write(&g_cs, out_path)) {
            printf("%s:0: [%s] %s\n", in_path, fn_diag_name(g_cs.diag_kind), g_cs.diag_msg);
            return 1;
        }
        printf("WROTE %s\n", out_path);
    }
    return 0;
}
