#include "goz_vm.h"

#include <stdio.h>
#include <stdint.h>

#define GOZ_LOAD_ADDR     ((uint8_t *)0x010000UL)
#define GOZ_FILE_MAX      65535U
#define GOZ_READ_CHUNK    4096U

static goz_vm_t g_vm;

int main(int argc, char **argv) {
    const uint8_t *buf = NULL;
    size_t len = 0;

    if (argc >= 2 && argv[1] && argv[1][0] != '\0') {
        FILE *fp = fopen(argv[1], "rb");
        if (!fp) {
            printf("GO: cannot open %s\n", argv[1]);
            return 1;
        }
        uint8_t *dst = GOZ_LOAD_ADDR;
        while (len < GOZ_FILE_MAX) {
            size_t want = GOZ_FILE_MAX - len;
            if (want > GOZ_READ_CHUNK) want = GOZ_READ_CHUNK;
            size_t got = fread(dst + len, 1, want, fp);
            len += got;
            if (got < want) break;
        }
        int overflow = (len == GOZ_FILE_MAX) ? (fgetc(fp) != EOF) : 0;
        fclose(fp);
        if (overflow) {
            printf("GO: %s exceeds 64KB limit\n", argv[1]);
            return 2;
        }
        if (len < 32) {
            printf("GO: invalid or empty file %s\n", argv[1]);
            return 2;
        }
        buf = GOZ_LOAD_ADDR;
    } else {
        /* Fallback for Monitor G/ test harness ($01:0000) */
        const uint8_t *m = GOZ_LOAD_ADDR;
        if (m[0] == 'G' && m[1] == 'O' && m[2] == 'Z' && m[3] == 0) {
            buf = m;
            len = GOZ_FILE_MAX;
        } else {
            printf("usage: GO <file.goz>\n");
            return 1;
        }
    }

    int rc = goz_vm_load(&g_vm, buf, len);
    if (rc != 0) {
        printf("GO: load error %d\n", rc);
        return 3;
    }

    rc = goz_vm_run(&g_vm);
    if (rc != 0) {
        printf("GO: runtime error %d\n", rc);
        return 4;
    }
    return 0;
}
