#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>

#include "py/compile.h"
#include "py/runtime.h"
#include "py/gc.h"
#include "py/mperrno.h"
#include "py/cstack.h"
#include "shared/runtime/pyexec.h"

#ifndef NO_QSTR
#include <aim65neo.h>
#endif

extern uintptr_t neo_cstack_top;

volatile uint8_t neo_exit_requested = 0;
volatile uint8_t neo_exit_code = 0;

// =============================================================================
// Split GC Heap Initialization across Extended SRAM Banks $10 - $1D
// =============================================================================
// Each slice is 0x7FF0 bytes (32,752 bytes):
//   1. Strictly within a single 64 KB bank (no bank-boundary crossing).
//   2. Strictly < 32,768 (INT16_MAX) so 16-bit signed ptrdiff_t / index math
//      in Calypsi's large data model never overflows negative.
//   3. 16-byte aligned for GC blocks.
// Default: Banks $10..$13 (8 slices = ~256 KB GC heap; raise NEO_GC_LAST_BANK
// up to 0x1D for up to ~896 KB).
#define NEO_GC_FIRST_BANK   0x10UL
#define NEO_GC_LAST_BANK    0x1DUL
#define NEO_GC_SLICE_BYTES  0x7FF0UL

static void neo_gc_init(void) {
    bool first = true;
    for (uint32_t bank = NEO_GC_FIRST_BANK; bank <= NEO_GC_LAST_BANK; bank++) {
        uintptr_t base0 = (bank << 16) + 0x0000UL;
        uintptr_t base1 = (bank << 16) + 0x8000UL;
        if (first) {
            gc_init((void *)base0, (void *)(base0 + NEO_GC_SLICE_BYTES));
            first = false;
        } else {
            gc_add((void *)base0, (void *)(base0 + NEO_GC_SLICE_BYTES));
        }
        gc_add((void *)base1, (void *)(base1 + NEO_GC_SLICE_BYTES));
    }
}

int main(int argc, char **argv) {
    volatile int stack_anchor = 0;
    neo_cstack_top = (uintptr_t)&stack_anchor;

soft_reset:
    // Reserve ~28 KB of our 32 KB Bank-$00 stack before raising RuntimeError
    mp_cstack_init_with_top((void *)neo_cstack_top, 28 * 1024);

    extern void neo_timebase_init(void);
    neo_timebase_init();
    neo_gc_init();
    mp_init();

    // Add current directory to sys.path for SD-DOS module imports
    mp_obj_list_append(mp_sys_path, MP_OBJ_NEW_QSTR(MP_QSTR_));

    if (argc > 1 && argv != NULL && argv[1] != NULL) {
        // Run script passed on SD-DOS command line (e.g. `mpy DEMO.PY`)
        pyexec_file(argv[1]);
        extern void neo_via_irq_deinit(void);
        neo_via_irq_deinit();
        mp_deinit();
        return 0;
    }

    // Auto-run boot.py and main.py if present in current SD-DOS directory;
    // pressing Ctrl-C (0x03) before boot skips auto-boot straight to REPL.
    {
        bool skip_boot = false;
        #ifndef NO_QSTR
        int ch = uart_poll();
        if (ch == 0x03) {
            skip_boot = true;
            mp_printf(&mp_plat_print, "\r\nBoot skipped (Ctrl-C)\r\n");
        }
        #endif
        if (!skip_boot) {
            pyexec_file_if_exists("boot.py");
            if (!neo_exit_requested) {
                pyexec_file_if_exists("main.py");
            }
        }
    }

    if (neo_exit_requested) {
        goto teardown;
    }

    for (;;) {
        if (pyexec_mode_kind == PYEXEC_MODE_RAW_REPL) {
            if (pyexec_raw_repl() != 0) {
                break;
            }
        } else {
            if (pyexec_friendly_repl() != 0) {
                break;
            }
        }
    }

teardown: ;
    {
        extern void neo_via_irq_deinit(void);
        neo_via_irq_deinit();
    }
    gc_sweep_all();
    mp_deinit();
    if (neo_exit_requested) {
        uint8_t code = neo_exit_code;
        neo_exit_requested = 0;
        return (int)code;
    }
    mp_printf(&mp_plat_print, "MPY: soft reboot\r\n");
    goto soft_reset;
}

MP_NORETURN void nlr_jump_fail(void *val) {
    (void)val;
    #ifndef NO_QSTR
    uart_puts("\r\nFATAL: uncaught NLR\r\n");
    #endif
    exit(1);
    for (;;) {}
}

