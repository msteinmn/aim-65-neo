#include "py/mpstate.h"

#if !MICROPY_NLR_SETJMP

extern MP_NORETURN void nlr_jump_65816(nlr_buf_t *top);

MP_NORETURN void nlr_jump(void *val) {
    MP_NLR_JUMP_HEAD(val, top);
    nlr_jump_65816(top);
}

#endif
