/* FUZIX 0.5 multi-bank (MB81) entrypoint for the AIM-65 NEO Go VM (/bin/go).
 *
 * Expected MB81 configuration: num_code_extra=1, num_bss_extra=0, num_ram_extra=6
 *   ram_extra[0]    : 64 KiB .GOZ bytecode bank
 *   ram_extra[1]    : 64 KiB goroutine frame stack bank (128 x 256 B = 32 KiB)
 *   ram_extra[2..5] : 256 KiB BiBOP GC heap (64 x 4 KiB pages, non-contiguous safe)
 */
#include "goz_vm.h"

#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>

#define GOZ_FILE_MAX   65535U
#define GOZ_IO_CHUNK   512U

struct fuzix_mb_info {
    uint16_t magic;
    uint8_t  total_banks;
    uint8_t  code_banks;
    uint8_t  ram_banks;
    uint8_t  flags;
    uint16_t reloc_cached;
    uint8_t  phys_bank[16];
    uint8_t  pad[4];
};

static goz_vm_t g_vm;
/* Bank 0 staging buffer so FUZIX read() syscall always writes into u_page */
static uint8_t  g_load_chunk[GOZ_IO_CHUNK];

int main(int argc, char **argv) {
    uint8_t trace = 0;
    uint8_t force_c = 0;
    const char *path = NULL;

    for (int i = 1; i < argc; i++) {
        if (strcmp(argv[i], "-trace") == 0) {
            trace = 1;
        } else if (strcmp(argv[i], "-cvm") == 0) {
            force_c = 1;
        } else if (!path) {
            path = argv[i];
        }
    }
    if (!path || path[0] == '\0') {
        fprintf(stderr, "usage: go [-trace] [-cvm] <file.goz>\n");
        return 1;
    }

    uintptr_t b0_addr = (uintptr_t)sbrk(0);
    uint8_t base_bank = (uint8_t)((b0_addr >> 16) & 0xFFU);
    const struct fuzix_mb_info *mb =
        (const struct fuzix_mb_info *)(((uintptr_t)base_bank << 16) | 0x0000UL);

    if (mb->magic != 0x424DU || mb->ram_banks < 6U ||
        (uint16_t)mb->code_banks + 6U > 16U) {
        fprintf(stderr, "go: MB81 ram_extra banks unavailable (magic=0x%04X ram=%u)\n",
                (unsigned)mb->magic, (unsigned)mb->ram_banks);
        return 2;
    }

    uint8_t r0 = mb->code_banks;
    uint8_t bank_code  = mb->phys_bank[r0 + 0U];
    uint8_t bank_frame = mb->phys_bank[r0 + 1U];
    uint8_t bank_heap[4];
    bank_heap[0] = mb->phys_bank[r0 + 2U];
    bank_heap[1] = mb->phys_bank[r0 + 3U];
    bank_heap[2] = mb->phys_bank[r0 + 4U];
    bank_heap[3] = mb->phys_bank[r0 + 5U];

    if (bank_code == 0 || bank_frame == 0 ||
        bank_heap[0] == 0 || bank_heap[1] == 0 ||
        bank_heap[2] == 0 || bank_heap[3] == 0) {
        fprintf(stderr, "go: invalid MB81 physical bank table\n");
        return 2;
    }

    int fd = open(path, O_RDONLY);
    if (fd < 0) {
        fprintf(stderr, "go: cannot open %s\n", path);
        return 1;
    }

    uint32_t total = 0;
    uint8_t  overflow = 0;
    for (;;) {
        uint32_t rem = (uint32_t)GOZ_FILE_MAX - total;
        size_t want = (rem > GOZ_IO_CHUNK) ? GOZ_IO_CHUNK : (size_t)rem;
        if (want == 0) {
            uint8_t extra = 0;
            if (read(fd, &extra, 1) > 0) overflow = 1;
            break;
        }
        int got = read(fd, g_load_chunk, want);
        if (got < 0) {
            close(fd);
            fprintf(stderr, "go: read error on %s\n", path);
            return 2;
        }
        if (got == 0) break;
        uint8_t *dst = (uint8_t *)(uintptr_t)(((uint32_t)bank_code << 16) | total);
        memcpy(dst, g_load_chunk, (size_t)got);
        total += (uint32_t)got;
    }
    close(fd);

    if (overflow) {
        fprintf(stderr, "go: %s exceeds 64KB limit\n", path);
        return 2;
    }
    if (total < 32U) {
        fprintf(stderr, "go: invalid or empty file %s\n", path);
        return 2;
    }

    const uint8_t *code_buf = (const uint8_t *)(uintptr_t)((uint32_t)bank_code << 16);
    int rc = goz_vm_load(&g_vm, code_buf, (size_t)total);
    if (rc != 0) {
        fprintf(stderr, "go: load error %d\n", rc);
        return 3;
    }

    goz_vm_set_banks(&g_vm, bank_code, bank_frame, bank_heap);
    g_vm.trace = trace;
    g_vm.force_c = force_c;

    rc = goz_vm_run(&g_vm);
    if (rc != 0) {
        fprintf(stderr, "go: runtime error %d\n", rc);
        return 4;
    }
    return 0;
}
