#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <string.h>
#include <errno.h>
#ifndef NO_QSTR
#include <unistd.h>
#endif

#include "py/compile.h"
#include "py/runtime.h"
#include "py/gc.h"
#include "py/mperrno.h"
#include "py/cstack.h"
#include "py/mphal.h"
#include "py/misc.h"
#include "shared/runtime/pyexec.h"

extern uintptr_t neo_cstack_top;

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

static uint8_t s_base_bank = 1;

uint8_t fuzix_get_base_bank(void) {
    return s_base_bank;
}

/* Each GC slice is 0x7FE0 bytes (32,736 bytes):
   - Strictly inside one 64 KiB bank (second slice ends at 0x8000 + 0x7FE0 = 0xFFE0 <= 0xFFEF)
   - Strictly < 32,768 (INT16_MAX) for Calypsi 16-bit signed ptrdiff_t
   - 16-byte aligned for GC blocks */
#define FUZIX_GC_SLICE_BYTES 0x7FE0UL

static void fuzix_gc_init(void) {
    #ifndef NO_QSTR
    uintptr_t b0_addr = (uintptr_t)sbrk(0);
    s_base_bank = (uint8_t)((b0_addr >> 16) & 0xFFU);
    #else
    s_base_bank = 1;
    #endif

    const struct fuzix_mb_info *mb =
        (const struct fuzix_mb_info *)(((uintptr_t)s_base_bank << 16) | 0x0000UL);

    bool first = true;
    if (mb->magic == 0x424DU && mb->ram_banks > 0) {
        uint8_t start = mb->code_banks;
        uint8_t end = mb->total_banks <= 16U ? mb->total_banks : 16U;
        for (uint8_t lb = start; lb < end; lb++) {
            uint32_t pb = (uint32_t)mb->phys_bank[lb];
            if (pb == 0) {
                continue;
            }
            uintptr_t base0 = (pb << 16) + 0x0000UL;
            uintptr_t base1 = (pb << 16) + 0x8000UL;
            if (first) {
                gc_init((void *)base0, (void *)(base0 + FUZIX_GC_SLICE_BYTES));
                first = false;
            } else {
                gc_add((void *)base0, (void *)(base0 + FUZIX_GC_SLICE_BYTES));
            }
            gc_add((void *)base1, (void *)(base1 + FUZIX_GC_SLICE_BYTES));
        }
    }

    if (first) {
        /* Fallback if launched without extra RAM banks: 16 KiB via sbrk/malloc */
        void *fallback = malloc(16384U);
        if (fallback == NULL) {
            fprintf(stderr, "python: out of memory\n");
            exit(1);
        }
        gc_init(fallback, (void *)((uintptr_t)fallback + 16384UL));
    }
}

static int do_str(const char *src, size_t len, mp_parse_input_kind_t input_kind) {
    nlr_buf_t nlr;
    if (nlr_push(&nlr) == 0) {
        mp_hal_set_interrupt_char(3);
        mp_lexer_t *lex = mp_lexer_new_from_str_len(MP_QSTR__lt_stdin_gt_, src, len, 0);
        qstr source_name = lex->source_name;
        mp_parse_tree_t parse_tree = mp_parse(lex, input_kind);
        mp_obj_t module_fun = mp_compile(&parse_tree, source_name, false);
        mp_call_function_0(module_fun);
        mp_hal_set_interrupt_char(-1);
        nlr_pop();
        return 0;
    } else {
        mp_hal_set_interrupt_char(-1);
        mp_obj_t exc = MP_OBJ_FROM_PTR(nlr.ret_val);
        if (mp_obj_is_subclass_fast(MP_OBJ_FROM_PTR(((mp_obj_base_t *)nlr.ret_val)->type),
                                    MP_OBJ_FROM_PTR(&mp_type_SystemExit))) {
            mp_obj_t arg = mp_obj_exception_get_value(exc);
            return (arg == mp_const_none) ? 0 : (int)mp_obj_get_int_truncated(arg);
        }
        mp_obj_print_exception(&mp_plat_print, exc);
        return 1;
    }
}

static int do_stdin_script(void) {
    #ifndef NO_QSTR
    vstr_t vstr;
    vstr_init(&vstr, 256);
    char buf[128];
    for (;;) {
        int n = read(0, buf, sizeof(buf));
        if (n > 0) {
            vstr_add_strn(&vstr, buf, (size_t)n);
        } else if (n == 0) {
            break;
        } else if (errno == EINTR) {
            if (fuzix_mp_sigint_pending) {
                fuzix_mp_sigint_pending = 0;
                vstr_clear(&vstr);
                return 130;
            }
            continue;
        } else {
            break;
        }
    }
    int rc = 0;
    if (vstr.len > 0) {
        rc = do_str(vstr.buf, vstr.len, MP_PARSE_FILE_INPUT);
    }
    vstr_clear(&vstr);
    return rc;
    #else
    return 0;
    #endif
}

int main(int argc, char **argv) {
    volatile int stack_anchor = 0;
    neo_cstack_top = (uintptr_t)&stack_anchor;

    /* FUZIX Bank $00 user stack is $00:0700..$00:0FFF (2,304 B).
       Cap Python recursion at 1,408 B so 900 B remains for libc/syscall frames. */
    mp_cstack_init_with_top((void *)neo_cstack_top, 1408);

    fuzix_hal_init();
    fuzix_gc_init();
    mp_init();

    /* Populate sys.path = ['', '/usr/lib/python'] */
    mp_obj_list_append(mp_sys_path, MP_OBJ_NEW_QSTR(MP_QSTR_));
    mp_obj_list_append(mp_sys_path, MP_OBJ_NEW_QSTR(MP_QSTR__slash_usr_slash_lib_slash_python));

    /* Populate sys.argv */
    mp_obj_list_init(MP_OBJ_TO_PTR(mp_sys_argv), 0);
    if (argc > 1 && argv != NULL) {
        if (strcmp(argv[1], "-V") == 0 || strcmp(argv[1], "--version") == 0) {
            printf("MicroPython v1.29.0 on FUZIX (AIM-65 NEO W65C816S)\n");
            mp_deinit();
            return 0;
        }
        if (strcmp(argv[1], "-c") == 0) {
            if (argc < 3 || argv[2] == NULL) {
                fprintf(stderr, "usage: python -c cmd [arg ...]\n");
                mp_deinit();
                return 2;
            }
            mp_obj_list_append(mp_sys_argv, MP_OBJ_NEW_QSTR(MP_QSTR_));
            for (int i = 3; i < argc && argv[i] != NULL; i++) {
                mp_obj_list_append(mp_sys_argv, mp_obj_new_str(argv[i], strlen(argv[i])));
            }
            int rc = do_str(argv[2], strlen(argv[2]), MP_PARSE_FILE_INPUT);
            mp_deinit();
            return rc;
        }
        if (strcmp(argv[1], "-") == 0) {
            for (int i = 1; i < argc && argv[i] != NULL; i++) {
                mp_obj_list_append(mp_sys_argv, mp_obj_new_str(argv[i], strlen(argv[i])));
            }
            int rc = do_stdin_script();
            mp_deinit();
            return rc;
        }

        for (int i = 1; i < argc && argv[i] != NULL; i++) {
            mp_obj_list_append(mp_sys_argv, mp_obj_new_str(argv[i], strlen(argv[i])));
        }
        int res = pyexec_file(argv[1]);
        mp_deinit();
        /* pyexec_file returns 1 on normal completion, PYEXEC_FORCED_EXIT (0x100) on SystemExit, 0 on unhandled exception */
        if (res == 1 || (res & PYEXEC_FORCED_EXIT)) {
            return 0;
        }
        return 1;
    }

    #ifndef NO_QSTR
    /* Non-TTY stdin (pipe or redirected file): execute silently without REPL banner/prompts */
    if (!isatty(0)) {
        mp_obj_list_append(mp_sys_argv, MP_OBJ_NEW_QSTR(MP_QSTR_));
        int rc = do_stdin_script();
        gc_sweep_all();
        mp_deinit();
        return rc;
    }
    #endif

    /* Interactive REPL (raw termios on TTY) */
    fuzix_tty_enter_raw();
    for (;;) {
        int r;
        if (pyexec_mode_kind == PYEXEC_MODE_RAW_REPL) {
            r = pyexec_raw_repl();
        } else {
            r = pyexec_friendly_repl();
        }
        if (r != 0) {
            break;
        }
    }
    fuzix_tty_leave_raw();
    gc_sweep_all();
    mp_deinit();
    return 0;
}

MP_NORETURN void nlr_jump_fail(void *val) {
    (void)val;
    fuzix_tty_leave_raw();
    fprintf(stderr, "\nFATAL: uncaught NLR\n");
    exit(1);
    for (;;) {}
}
