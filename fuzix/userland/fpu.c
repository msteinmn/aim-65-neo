/* /bin/fpu — Query, toggle, or scope AIM-65 NEO Math ROM / Teensy 4.1 HW FPU mode */
#include <stdio.h>
#include <string.h>
#include <unistd.h>
#include <sys/wait.h>
#include <neo_math.h>

static int streq_ci(const char *a, const char *b)
{
    while (*a && *b) {
        char ca = *a++, cb = *b++;
        if (ca >= 'A' && ca <= 'Z') ca = (char)(ca - 'A' + 'a');
        if (cb >= 'A' && cb <= 'Z') cb = (char)(cb - 'A' + 'a');
        if (ca != cb)
            return 0;
    }
    return *a == 0 && *b == 0;
}

static void print_status(void)
{
    uint8_t hw = neo_fpu_available();
    uint8_t mode = neo_fpu_get_mode();
    printf("Math ROM: Bank $25 present\n");
    printf("Teensy FPU: %s\n", hw ? "present ($00:A840)" : "not detected");
    printf("Active mode: %s\n", mode ? "HW (Teensy 4.1 FPU)" : "SW (65C816 Math ROM)");
}

static int parse_mode(const char *s)
{
    if (streq_ci(s, "on") || streq_ci(s, "hw") || streq_ci(s, "1"))
        return (int)NEO_FPU_HW;
    if (streq_ci(s, "off") || streq_ci(s, "sw") || streq_ci(s, "0"))
        return (int)NEO_FPU_SW;
    return -1;
}

static void usage(void)
{
    fprintf(stderr,
        "Usage: fpu [status | on | off | hw | sw | check | run <hw|sw> <cmd> [args...]]\n");
}

int main(int argc, char **argv)
{
    int req;

    if (!neo_math_rom_available()) {
        fprintf(stderr, "fpu: Bank $25 Math ROM not present\n");
        return 1;
    }

    if (argc < 2 || streq_ci(argv[1], "status")) {
        print_status();
        return 0;
    }

    if (streq_ci(argv[1], "check")) {
        return neo_fpu_available() ? 0 : 1;
    }

    if (streq_ci(argv[1], "run")) {
        uint8_t prev, active;
        pid_t pid;
        int st = 0;

        if (argc < 4 || (req = parse_mode(argv[2])) < 0) {
            usage();
            return 2;
        }
        if (geteuid() != 0) {
            fprintf(stderr, "fpu: permission denied (root required)\n");
            return 1;
        }
        prev = neo_fpu_get_mode();
        active = neo_fpu_set_mode((uint8_t)req);
        if (req == (int)NEO_FPU_HW && active != NEO_FPU_HW)
            fprintf(stderr, "fpu: Teensy FPU not detected; running in SW mode\n");

        pid = fork();
        if (pid < 0) {
            neo_fpu_set_mode(prev);
            perror("fpu: fork");
            return 1;
        }
        if (pid == 0) {
            execvp(argv[3], &argv[3]);
            perror("fpu: exec");
            _exit(127);
        }
        waitpid(pid, &st, 0);
        neo_fpu_set_mode(prev);
        if ((st & 0x7F) != 0)
            return 128 + (st & 0x7F);
        return (st >> 8) & 0xFF;
    }

    req = parse_mode(argv[1]);
    if (req >= 0) {
        uint8_t active;
        if (geteuid() != 0) {
            fprintf(stderr, "fpu: permission denied (root required)\n");
            return 1;
        }
        active = neo_fpu_set_mode((uint8_t)req);
        if (req == (int)NEO_FPU_HW && active != NEO_FPU_HW) {
            printf("Teensy FPU not detected; remaining in SW mode\n");
            return 1;
        }
        printf("Math ROM mode set to: %s\n",
               active ? "HW (Teensy 4.1 FPU)" : "SW (65C816 Math ROM)");
        return 0;
    }

    usage();
    return 2;
}
