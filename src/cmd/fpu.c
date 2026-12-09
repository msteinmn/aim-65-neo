#include <ctype.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <aim65neo.h>

#define FPU_VER_REG (*(volatile uint8_t __far *)0x00A84FUL)

static int stricmp_ascii(const char *a, const char *b) {
    while (*a && *b) {
        int ca = toupper((unsigned char)*a++);
        int cb = toupper((unsigned char)*b++);
        if (ca != cb) return ca - cb;
    }
    return toupper((unsigned char)*a) - toupper((unsigned char)*b);
}

static char hex_nibble(unsigned v) {
    v &= 0x0Fu;
    return (char)(v < 10u ? ('0' + v) : ('A' + (v - 10u)));
}

static void print_status(void) {
    uint8_t present = neo_fpu_available();
    uint8_t mode = neo_fpu_get_mode();
    char hi = hex_nibble((unsigned)mode >> 4);
    char lo = hex_nibble((unsigned)mode);
    if (present) {
        uint8_t ver = FPU_VER_REG;
        printf("TEENSY FPU: PRESENT (V%u.%u)\n",
               (unsigned)(ver >> 4), (unsigned)(ver & 0x0F));
    } else {
        printf("TEENSY FPU: NOT DETECTED\n");
    }
    printf("MATH MODE:  %s ($00:105F=%c%c)\n",
           mode ? "HW (TEENSY 4.1)" : "SW (65C816)", hi, lo);
}

static void print_usage(void) {
    printf("USAGE: FPU [ON|OFF|HW|SW|STATUS]\n");
}

int main(int argc, char **argv) {
    if (argc < 2 || stricmp_ascii(argv[1], "STATUS") == 0) {
        print_status();
        return 0;
    }
    if (stricmp_ascii(argv[1], "-H") == 0 ||
        stricmp_ascii(argv[1], "--HELP") == 0 ||
        stricmp_ascii(argv[1], "HELP") == 0) {
        print_usage();
        return 0;
    }
    if (stricmp_ascii(argv[1], "ON") == 0 ||
        stricmp_ascii(argv[1], "HW") == 0 ||
        stricmp_ascii(argv[1], "1") == 0) {
        uint8_t active = neo_fpu_set_mode(1);
        if (active) {
            printf("MATH MODE: HW (TEENSY 4.1)\n");
            return 0;
        }
        printf("NO TEENSY FPU DETECTED (STAYING IN SW MODE)\n");
        return 1;
    }
    if (stricmp_ascii(argv[1], "OFF") == 0 ||
        stricmp_ascii(argv[1], "SW") == 0 ||
        stricmp_ascii(argv[1], "0") == 0) {
        neo_fpu_set_mode(0);
        printf("MATH MODE: SW (65C816)\n");
        return 0;
    }
    print_usage();
    return 1;
}
