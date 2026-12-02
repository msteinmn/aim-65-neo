#include "forneo.h"
#include <stdio.h>

static void put_u24_le(FILE *fp, uint32_t v) {
    fputc((int)(v & 0xFFu), fp);
    fputc((int)((v >> 8) & 0xFFu), fp);
    fputc((int)((v >> 16) & 0xFFu), fp);
}

int pgz_write_file(CompilerState *cs, const char *path,
                   uint32_t load_addr, const uint8_t *code, uint32_t code_len,
                   uint32_t entry_addr) {
    FILE *fp = fopen(path, "wb");
    if (!fp) {
        fn_error(cs, DIAG_IO, 0, "Cannot create output file '%s'", path);
        return 0;
    }

    /* 'Z' = 24-bit PGZ format (loaded by AIM-65 NEO SD-DOS FAT_CMD_RUN) */
    fputc('Z', fp);

    /* Segment 1: prologue + runtime stub + compiled code + inline strings */
    put_u24_le(fp, load_addr);
    put_u24_le(fp, code_len);
    if (code_len > 0 && fwrite(code, 1, code_len, fp) != code_len) {
        fclose(fp);
        fn_error(cs, DIAG_IO, 0, "Write error on '%s'", path);
        return 0;
    }

    /* Terminating entry-point record: 24-bit entry_addr + 24-bit length 0 */
    put_u24_le(fp, entry_addr);
    put_u24_le(fp, 0u);

    if (fclose(fp) != 0) {
        fn_error(cs, DIAG_IO, 0, "Close error on '%s'", path);
        return 0;
    }
    return 1;
}
