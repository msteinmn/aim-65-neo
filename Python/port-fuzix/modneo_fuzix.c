#include <stdint.h>
#include <stdbool.h>
#ifndef NO_QSTR
#include <unistd.h>
#include <neo_math.h>
#endif

#include "py/runtime.h"
#include "py/gc.h"
#include "py/mperrno.h"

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

extern uint8_t fuzix_get_base_bank(void);

static mp_obj_t mod_neo_mem_info(void) {
    gc_info_t info;
    gc_info(&info);

    uint8_t base = fuzix_get_base_bank();
    const struct fuzix_mb_info *mb = (const struct fuzix_mb_info *)(((uintptr_t)base << 16) | 0x0000UL);

    mp_obj_t d = mp_obj_new_dict(6);
    mp_obj_dict_store(d, MP_OBJ_NEW_QSTR(MP_QSTR_base_bank), MP_OBJ_NEW_SMALL_INT(base));
    mp_obj_dict_store(d, MP_OBJ_NEW_QSTR(MP_QSTR_heap_total), mp_obj_new_int_from_uint((mp_uint_t)info.total));
    mp_obj_dict_store(d, MP_OBJ_NEW_QSTR(MP_QSTR_heap_free), mp_obj_new_int_from_uint((mp_uint_t)info.free));
    mp_obj_dict_store(d, MP_OBJ_NEW_QSTR(MP_QSTR_heap_alloc), mp_obj_new_int_from_uint((mp_uint_t)info.used));
    if (mb->magic == 0x424DU) {
        mp_obj_t banks[16];
        uint8_t n = mb->total_banks <= 16U ? mb->total_banks : 16U;
        for (uint8_t i = 0; i < n; i++) {
            banks[i] = MP_OBJ_NEW_SMALL_INT(mb->phys_bank[i]);
        }
        mp_obj_dict_store(d, MP_OBJ_NEW_QSTR(MP_QSTR_phys_banks), mp_obj_new_tuple(n, banks));
        mp_obj_dict_store(d, MP_OBJ_NEW_QSTR(MP_QSTR_code_banks), MP_OBJ_NEW_SMALL_INT(mb->code_banks));
        mp_obj_dict_store(d, MP_OBJ_NEW_QSTR(MP_QSTR_ram_banks), MP_OBJ_NEW_SMALL_INT(mb->ram_banks));
    }
    return d;
}
static MP_DEFINE_CONST_FUN_OBJ_0(mod_neo_mem_info_obj, mod_neo_mem_info);

static mp_obj_t mod_neo_math_rom_available(void) {
    #ifndef NO_QSTR
    return mp_obj_new_bool(neo_math_rom_available() != 0);
    #else
    return mp_const_false;
    #endif
}
static MP_DEFINE_CONST_FUN_OBJ_0(mod_neo_math_rom_available_obj, mod_neo_math_rom_available);

static mp_obj_t mod_neo_fpu_available(void) {
    #ifndef NO_QSTR
    return mp_obj_new_bool(neo_fpu_available() != 0);
    #else
    return mp_const_false;
    #endif
}
static MP_DEFINE_CONST_FUN_OBJ_0(mod_neo_fpu_available_obj, mod_neo_fpu_available);

static mp_obj_t mod_neo_fpu_mode(size_t n_args, const mp_obj_t *args) {
    #ifndef NO_QSTR
    if (n_args == 0) {
        return MP_OBJ_NEW_SMALL_INT(neo_fpu_get_mode());
    }
    if (geteuid() != 0) {
        mp_raise_OSError(MP_EPERM);
    }
    uint8_t req = mp_obj_is_true(args[0]) ? NEO_FPU_HW : NEO_FPU_SW;
    return MP_OBJ_NEW_SMALL_INT(neo_fpu_set_mode(req));
    #else
    (void)n_args;
    (void)args;
    return MP_OBJ_NEW_SMALL_INT(0);
    #endif
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(mod_neo_fpu_mode_obj, 0, 1, mod_neo_fpu_mode);

static const mp_rom_map_elem_t neo_module_globals_table[] = {
    { MP_ROM_QSTR(MP_QSTR___name__), MP_ROM_QSTR(MP_QSTR_neo) },
    { MP_ROM_QSTR(MP_QSTR_FPU_SW), MP_ROM_INT(0) },
    { MP_ROM_QSTR(MP_QSTR_FPU_HW), MP_ROM_INT(1) },
    { MP_ROM_QSTR(MP_QSTR_mem_info), MP_ROM_PTR(&mod_neo_mem_info_obj) },
    { MP_ROM_QSTR(MP_QSTR_math_rom_available), MP_ROM_PTR(&mod_neo_math_rom_available_obj) },
    { MP_ROM_QSTR(MP_QSTR_fpu_available), MP_ROM_PTR(&mod_neo_fpu_available_obj) },
    { MP_ROM_QSTR(MP_QSTR_fpu_mode), MP_ROM_PTR(&mod_neo_fpu_mode_obj) },
};
static MP_DEFINE_CONST_DICT(neo_module_globals, neo_module_globals_table);

const mp_obj_module_t MICROPY_OBJ_BASE_ALIGNMENT mp_module_neo_fuzix = {
    .base = { &mp_type_module },
    .globals = (mp_obj_dict_t *)&neo_module_globals,
};

MP_REGISTER_MODULE(MP_QSTR_neo, mp_module_neo_fuzix);
