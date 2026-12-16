#ifndef NO_QSTR
#include <time.h>
#endif
#include "py/obj.h"

#define MICROPY_PY_TIME_EXTRA_GLOBALS     { MP_ROM_QSTR(MP_QSTR_time), MP_ROM_PTR(&mp_time_time_get_obj) },

static mp_obj_t mp_time_time_get(void) {
    #ifndef NO_QSTR
    time_t now = time((time_t *)0);
    return mp_obj_new_int((mp_int_t)now);
    #else
    return MP_OBJ_NEW_SMALL_INT(0);
    #endif
}
static MP_DEFINE_CONST_FUN_OBJ_0(mp_time_time_get_obj, mp_time_time_get);
