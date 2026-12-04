#include "goz_vm.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

int main(int argc, char **argv) {
    uint8_t trace = 0;
    const char *path = NULL;
    for (int i = 1; i < argc; i++) {
        if (strcmp(argv[i], "-trace") == 0) {
            trace = 1;
        } else {
            path = argv[i];
        }
    }
    if (!path) {
        fprintf(stderr, "usage: %s [-trace] <file.goz>\n", argv[0]);
        return 1;
    }

    FILE *fp = fopen(path, "rb");
    if (!fp) {
        perror("fopen");
        return 1;
    }
    fseek(fp, 0, SEEK_END);
    long sz = ftell(fp);
    fseek(fp, 0, SEEK_SET);
    uint8_t *buf = (uint8_t *)malloc((size_t)sz);
    if (!buf || fread(buf, 1, (size_t)sz, fp) != (size_t)sz) {
        fprintf(stderr, "failed to read %s\n", path);
        return 1;
    }
    fclose(fp);

    goz_vm_t vm;
    if (goz_vm_load(&vm, buf, (size_t)sz) != 0) {
        fprintf(stderr, "failed to load GOZ module\n");
        free(buf);
        return 1;
    }
    vm.trace = trace;
    int rc = goz_vm_run(&vm);
    free(buf);
    return rc;
}
