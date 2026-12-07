#include <stdint.h>
#include "py/mpstate.h"
#include "py/nlr.h"
#include "py/gc.h"

// Captured at entry to main() (Bank $00 stack grows downward)
uintptr_t neo_cstack_top;

void gc_collect(void) {
    // Spill callee-saved _Dp+8..15 onto the C stack via nlr_push BEFORE
    // calling gc_collect_start() (Calypsi's 26-byte setjmp does NOT save _Dp+8..15).
    nlr_buf_t regs_nlr;
    if (nlr_push(&regs_nlr) == 0) {
        nlr_pop();
    }

    gc_collect_start();

    volatile uintptr_t sp_marker = (uintptr_t)&regs_nlr;
    uintptr_t sp = sp_marker;

    if (neo_cstack_top > sp) {
        uintptr_t len = neo_cstack_top - sp;
        // On 65816 in the large code model, JSL pushes 3-byte return addresses,
        // so 32-bit __far pointers on the C stack can sit at any byte alignment
        // (0, 1, 2, or 3 mod 4).
        for (uintptr_t phase = 0; phase < sizeof(uintptr_t); phase++) {
            if (len >= phase + sizeof(uintptr_t)) {
                size_t n_ptrs = (size_t)((len - phase) / sizeof(uintptr_t));
                gc_collect_root((void **)(sp + phase), n_ptrs);
            }
        }
    }

    gc_collect_end();
}
