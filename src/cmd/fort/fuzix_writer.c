#ifdef FORT_TARGET_FUZIX
#include "forneo.h"
#include <stdio.h>
#ifdef FORT_ON_FUZIX
#include <syscalls.h>
#endif

/*
 * Write a FUZIX 0x80A8 single-bank 65C816 executable.
 *
 * Header (16 bytes, little-endian, matching fuzix/tools/build_userland.py):
 *   a_magic   = 0x80A8 (u16)
 *   a_cpu     = 3      (u8, 65C816)
 *   a_cpufeat = 2      (u8)
 *   a_base    = 0x10   (u8, PROGLOAD = 0x1000 >> 8)
 *   a_hints   = 0      (u8, single-bank, 0 relocations)
 *   a_text    = 16 + code_len (u16)
 *   a_data    = 0      (u16)
 *   a_bss     = 0      (u16, zeroed by Fortran prologue)
 *   a_entry   = 0x10   (u8, entry at PROGLOAD + 0x10 = 0x1010)
 *   a_size    = 0xE0   (u8, top = (0x10 + 0xE0) << 8 = 0xF000)
 *   a_zp      = 0      (u8)
 *   a_stack   = 0      (u8)
 */
int fuzix_write_file(CompilerState *cs, const char *path,
                     const uint8_t *code, uint32_t code_len) {
    FILE *fp;
    uint8_t hdr[16];
    uint32_t total_text = 16u + code_len;

    if (total_text > 0x6000u) {
        fn_error(cs, DIAG_LIMIT, 0, "FUZIX code image exceeds 24 KiB (%lu bytes)",
                 (unsigned long)total_text);
        return 0;
    }

    hdr[0]  = 0xA8u;
    hdr[1]  = 0x80u;
    hdr[2]  = 3u;
    hdr[3]  = 2u;
    hdr[4]  = 0x10u;
    hdr[5]  = 0x00u;
    hdr[6]  = (uint8_t)(total_text & 0xFFu);
    hdr[7]  = (uint8_t)((total_text >> 8) & 0xFFu);
    hdr[8]  = 0x00u;
    hdr[9]  = 0x00u;
    hdr[10] = 0x00u;
    hdr[11] = 0x00u;
    hdr[12] = 0x10u;
    hdr[13] = 0xE0u;
    hdr[14] = 0x00u;
    hdr[15] = 0x00u;

    fp = fopen(path, "wb");
    if (!fp) {
        fn_error(cs, DIAG_IO, 0, "Cannot create output file '%s'", path);
        return 0;
    }
    if (fwrite(hdr, 1, sizeof(hdr), fp) != sizeof(hdr) ||
        (code_len > 0 && fwrite(code, 1, (size_t)code_len, fp) != (size_t)code_len)) {
        fclose(fp);
        fn_error(cs, DIAG_IO, 0, "Write error on '%s'", path);
        return 0;
    }
    if (fclose(fp) != 0) {
        fn_error(cs, DIAG_IO, 0, "Close error on '%s'", path);
        return 0;
    }
#ifdef FORT_ON_FUZIX
    chmod(path, 0755);
#endif
    return 1;
}
#endif /* FORT_TARGET_FUZIX */
