// =============================================================================
// modneo.c — AIM-65 NEO Board-Specific MicroPython Module (Milestone M6)
// =============================================================================
// Exposes CPLD CONFIG_REG_2 shadow control, system/heap diagnostics, SD-DOS
// media status flags, and PGZ lifecycle controls (exit -> SD>, monitor -> <).

#include <stdint.h>
#include <stdbool.h>

#include "py/runtime.h"
#include "py/gc.h"
#include "py/obj.h"
#include "py/objint.h"

#ifndef NO_QSTR
#include <aim65neo.h>
#endif

// Bank $00 hardware registers & Monitor shadows
#define NEO_ADDR_CONFIG_REG_1   (0x00A000UL)
#define NEO_ADDR_CONFIG_REG_2   (0x00A040UL)
#define NEO_ADDR_CPLD_SHADOW    (0x00A482UL)
#define NEO_ADDR_CFG1_SHADOW    (0x00A483UL)
#define NEO_ADDR_IRQV4_FAR      (0x00A4EAUL)

// Bank $1F SD-DOS IRQ-maintained media status flags (build/rom/aim65_neo.txt)
#include "rom_syms.h"
#define NEO_ADDR_SD_CARD_PRESENT  (NEO_SD_CARD_PRESENT_ADDR)
#define NEO_ADDR_SD_MEDIA_CHANGED (NEO_SD_MEDIA_CHANGED_ADDR)

// CONFIG_REG_2 bit masks
#define NEO_BIT_FLASH_WR        (0x01u)
#define NEO_BIT_STEP_NMI        (0x02u)
#define NEO_BIT_BRK_TRAP        (0x04u)
#define NEO_BIT_SLOW_MODE       (0x08u)

#ifndef NEO_CONFIG_REG_2
#define NEO_CONFIG_REG_2        (*(volatile uint8_t __far *)NEO_ADDR_CONFIG_REG_2)
#endif
#define NEO_CPLD_SHADOW         (*(volatile uint8_t __far *)NEO_ADDR_CPLD_SHADOW)
#define NEO_SD_CARD_PRESENT     (*(volatile uint8_t __far *)NEO_ADDR_SD_CARD_PRESENT)
#define NEO_SD_MEDIA_CHANGED    (*(volatile uint8_t __far *)NEO_ADDR_SD_MEDIA_CHANGED)

// Shared with Python/port/main.c
extern volatile uint8_t neo_exit_requested;
extern volatile uint8_t neo_exit_code;
extern void neo_via_irq_deinit(void);

#ifndef NO_QSTR
extern uint16_t neo_disable_irq(void);
extern void neo_enable_irq(uint16_t state);
#endif

// -----------------------------------------------------------------------------
// Atomic CONFIG_REG_2 shadow read-modify-write helper
// -----------------------------------------------------------------------------
static mp_obj_t neo_cpld_bit_getset(uint8_t mask, size_t n_args, const mp_obj_t *args) {
    if (n_args == 0) {
        return mp_obj_new_bool((NEO_CPLD_SHADOW & mask) != 0);
    }
    bool enable = mp_obj_is_true(args[0]);
    #ifndef NO_QSTR
    uint16_t irq = neo_disable_irq();
    #endif
    uint8_t val = NEO_CPLD_SHADOW;
    if (enable) {
        val |= mask;
    } else {
        val &= (uint8_t)(~mask);
    }
    NEO_CONFIG_REG_2 = val;
    NEO_CPLD_SHADOW = val;
    #ifndef NO_QSTR
    neo_enable_irq(irq);
    #endif
    return mp_obj_new_bool(enable);
}

// -----------------------------------------------------------------------------
// System & Memory Information
// -----------------------------------------------------------------------------
static mp_obj_t mod_neo_sys_info(void) {
    uint16_t banks = 32;
    #ifndef NO_QSTR
    banks = neo_sys_info();
    #endif
    mp_obj_t d = mp_obj_new_dict(2);
    mp_obj_dict_store(d, MP_OBJ_NEW_QSTR(MP_QSTR_ram_banks), mp_obj_new_int_from_uint(banks));
    mp_obj_dict_store(d, MP_OBJ_NEW_QSTR(MP_QSTR_rom_rev), mp_obj_new_int_from_uint(0x0B01u));
    return d;
}
static MP_DEFINE_CONST_FUN_OBJ_0(mod_neo_sys_info_obj, mod_neo_sys_info);

static mp_obj_t mod_neo_mem_info(void) {
    gc_info_t info;
    gc_info(&info);

    mp_obj_t banks_tuple[2] = {
        MP_OBJ_NEW_SMALL_INT(0x10),
        MP_OBJ_NEW_SMALL_INT(0x1D),
    };
    mp_obj_t d = mp_obj_new_dict(6);
    mp_obj_dict_store(d, MP_OBJ_NEW_QSTR(MP_QSTR_heap_banks), mp_obj_new_tuple(2, banks_tuple));
    mp_obj_dict_store(d, MP_OBJ_NEW_QSTR(MP_QSTR_heap_total), mp_obj_new_int_from_uint((mp_uint_t)info.total));
    mp_obj_dict_store(d, MP_OBJ_NEW_QSTR(MP_QSTR_heap_free), mp_obj_new_int_from_uint((mp_uint_t)info.free));
    mp_obj_dict_store(d, MP_OBJ_NEW_QSTR(MP_QSTR_heap_alloc), mp_obj_new_int_from_uint((mp_uint_t)info.used));
    mp_obj_dict_store(d, MP_OBJ_NEW_QSTR(MP_QSTR_code_bank), MP_OBJ_NEW_SMALL_INT(0x02));
    mp_obj_dict_store(d, MP_OBJ_NEW_QSTR(MP_QSTR_sd_dos_bank), MP_OBJ_NEW_SMALL_INT(0x1F));
    return d;
}
static MP_DEFINE_CONST_FUN_OBJ_0(mod_neo_mem_info_obj, mod_neo_mem_info);

// -----------------------------------------------------------------------------
// CPLD Clock & Debug Control
// -----------------------------------------------------------------------------
static mp_obj_t mod_neo_slow_mode(size_t n_args, const mp_obj_t *args) {
    return neo_cpld_bit_getset(NEO_BIT_SLOW_MODE, n_args, args);
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(mod_neo_slow_mode_obj, 0, 1, mod_neo_slow_mode);

static mp_obj_t mod_neo_step_mode(size_t n_args, const mp_obj_t *args) {
    return neo_cpld_bit_getset(NEO_BIT_STEP_NMI, n_args, args);
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(mod_neo_step_mode_obj, 0, 1, mod_neo_step_mode);

static mp_obj_t mod_neo_brk_trap(size_t n_args, const mp_obj_t *args) {
    return neo_cpld_bit_getset(NEO_BIT_BRK_TRAP, n_args, args);
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(mod_neo_brk_trap_obj, 0, 1, mod_neo_brk_trap);

static mp_obj_t mod_neo_config2(void) {
    return MP_OBJ_NEW_SMALL_INT(NEO_CPLD_SHADOW);
}
static MP_DEFINE_CONST_FUN_OBJ_0(mod_neo_config2_obj, mod_neo_config2);

// -----------------------------------------------------------------------------
// SD-DOS Media Status
// -----------------------------------------------------------------------------
static mp_obj_t mod_neo_sd_present(void) {
    return mp_obj_new_bool(NEO_SD_CARD_PRESENT != 0);
}
static MP_DEFINE_CONST_FUN_OBJ_0(mod_neo_sd_present_obj, mod_neo_sd_present);

static mp_obj_t mod_neo_sd_media_changed(void) {
    return mp_obj_new_bool(NEO_SD_MEDIA_CHANGED != 0);
}
static MP_DEFINE_CONST_FUN_OBJ_0(mod_neo_sd_media_changed_obj, mod_neo_sd_media_changed);

// -----------------------------------------------------------------------------
// PGZ Lifecycle
// -----------------------------------------------------------------------------
static mp_obj_t mod_neo_exit(size_t n_args, const mp_obj_t *args) {
    mp_int_t code = 0;
    if (n_args == 1) {
        code = mp_obj_get_int(args[0]);
        if (code < 0 || code > 255) {
            mp_raise_ValueError(MP_ERROR_TEXT("exit code must be 0..255"));
        }
    }
    neo_exit_code = (uint8_t)code;
    neo_exit_requested = 1;
    mp_raise_type_arg(&mp_type_SystemExit, MP_OBJ_NEW_SMALL_INT(code));
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(mod_neo_exit_obj, 0, 1, mod_neo_exit);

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
    if (n_args == 1) {
        uint8_t req = mp_obj_is_true(args[0]) ? NEO_FPU_MODE_HW : NEO_FPU_MODE_SW;
        return MP_OBJ_NEW_SMALL_INT(neo_fpu_set_mode(req));
    }
    return MP_OBJ_NEW_SMALL_INT(neo_fpu_get_mode());
    #else
    (void)n_args;
    (void)args;
    return MP_OBJ_NEW_SMALL_INT(0);
    #endif
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(mod_neo_fpu_mode_obj, 0, 1, mod_neo_fpu_mode);

static mp_obj_t mod_neo_monitor(void) {
    neo_via_irq_deinit();
    #ifndef NO_QSTR
    neo_warm_start();
    #endif
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_0(mod_neo_monitor_obj, mod_neo_monitor);

// -----------------------------------------------------------------------------
// Module Globals & Registration
// -----------------------------------------------------------------------------
static const mp_rom_map_elem_t neo_module_globals_table[] = {
    { MP_ROM_QSTR(MP_QSTR___name__),         MP_ROM_QSTR(MP_QSTR_neo) },

    // Functions
    { MP_ROM_QSTR(MP_QSTR_sys_info),         MP_ROM_PTR(&mod_neo_sys_info_obj) },
    { MP_ROM_QSTR(MP_QSTR_mem_info),         MP_ROM_PTR(&mod_neo_mem_info_obj) },
    { MP_ROM_QSTR(MP_QSTR_slow_mode),        MP_ROM_PTR(&mod_neo_slow_mode_obj) },
    { MP_ROM_QSTR(MP_QSTR_step_mode),        MP_ROM_PTR(&mod_neo_step_mode_obj) },
    { MP_ROM_QSTR(MP_QSTR_brk_trap),         MP_ROM_PTR(&mod_neo_brk_trap_obj) },
    { MP_ROM_QSTR(MP_QSTR_config2),          MP_ROM_PTR(&mod_neo_config2_obj) },
    { MP_ROM_QSTR(MP_QSTR_sd_present),       MP_ROM_PTR(&mod_neo_sd_present_obj) },
    { MP_ROM_QSTR(MP_QSTR_sd_media_changed), MP_ROM_PTR(&mod_neo_sd_media_changed_obj) },
    { MP_ROM_QSTR(MP_QSTR_exit),             MP_ROM_PTR(&mod_neo_exit_obj) },
    { MP_ROM_QSTR(MP_QSTR_monitor),          MP_ROM_PTR(&mod_neo_monitor_obj) },
    { MP_ROM_QSTR(MP_QSTR_fpu_available),    MP_ROM_PTR(&mod_neo_fpu_available_obj) },
    { MP_ROM_QSTR(MP_QSTR_fpu_mode),         MP_ROM_PTR(&mod_neo_fpu_mode_obj) },

    // Register & bit-mask constants
    { MP_ROM_QSTR(MP_QSTR_CONFIG_REG_1),     MP_ROM_INT(NEO_ADDR_CONFIG_REG_1) },
    { MP_ROM_QSTR(MP_QSTR_CONFIG_REG_2),     MP_ROM_INT(NEO_ADDR_CONFIG_REG_2) },
    { MP_ROM_QSTR(MP_QSTR_IRQV4_FAR),        MP_ROM_INT(NEO_ADDR_IRQV4_FAR) },
    { MP_ROM_QSTR(MP_QSTR_CPLD_SHADOW),      MP_ROM_INT(NEO_ADDR_CPLD_SHADOW) },
    { MP_ROM_QSTR(MP_QSTR_CFG1_SHADOW),      MP_ROM_INT(NEO_ADDR_CFG1_SHADOW) },
    { MP_ROM_QSTR(MP_QSTR_FLASH_WR),         MP_ROM_INT(NEO_BIT_FLASH_WR) },
    { MP_ROM_QSTR(MP_QSTR_STEP_NMI),         MP_ROM_INT(NEO_BIT_STEP_NMI) },
    { MP_ROM_QSTR(MP_QSTR_BRK_TRAP),         MP_ROM_INT(NEO_BIT_BRK_TRAP) },
    { MP_ROM_QSTR(MP_QSTR_SLOW_MODE),        MP_ROM_INT(NEO_BIT_SLOW_MODE) },
};
static MP_DEFINE_CONST_DICT(neo_module_globals, neo_module_globals_table);

const MICROPY_OBJ_BASE_ALIGNMENT mp_obj_module_t neo_module = {
    .base = { &mp_type_module },
    .globals = (mp_obj_dict_t *)&neo_module_globals,
};

MP_REGISTER_MODULE(MP_QSTR_neo, neo_module);
