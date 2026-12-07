// AIM-65 NEO port implementation for upstream extmod/modmachine.c
// Included via #define MICROPY_PY_MACHINE_INCLUDEFILE "port/modmachine.c"

#include <stdint.h>
#include "py/runtime.h"
#include "py/mphal.h"
#include "extmod/modmachine.h"

#ifndef NO_QSTR
#include <aim65neo.h>
#endif

// Bank $00 hardware addresses (not mirrored into Banks $01-$27)
#define NEO_CPLD_SHADOW_ADDR    0x00A482UL
#define NEO_BIT_SLOW_EN         0x08U

// Nominal PHI2 frequency (Hz). Default 4 MHz; user-adjustable via machine.freq(hz)
// when DIP switches select a different clock.
uint32_t neo_nominal_freq_hz = 4000000UL;

uint32_t neo_get_active_freq_hz(void) {
    #ifndef NO_QSTR
    volatile uint8_t __far *cpld_shadow = (volatile uint8_t __far *)NEO_CPLD_SHADOW_ADDR;
    if ((*cpld_shadow) & NEO_BIT_SLOW_EN) {
        return 1UL;
    }
    #endif
    return neo_nominal_freq_hz;
}

// -----------------------------------------------------------------------------
// mem8 / mem16 / mem32 address validation & debug guard rails
// -----------------------------------------------------------------------------
static uintptr_t neo_mem_validate_addr(mp_obj_t addr_o, uint align, bool is_write) {
    mp_int_t addr_s = mp_obj_get_int(addr_o);
    if (addr_s < 0 || (uint32_t)addr_s > 0x00FFFFFFUL) {
        mp_raise_ValueError(MP_ERROR_TEXT("address out of 24-bit range"));
    }
    uint32_t addr = (uint32_t)addr_s;
    if (((addr & 0xFFFFUL) + (uint32_t)align) > 0x10000UL) {
        mp_raise_ValueError(MP_ERROR_TEXT("access crosses 64KB bank boundary"));
    }
    if (is_write) {
        uint32_t end = addr + (uint32_t)align - 1UL;
        if (addr <= 0x0000FFUL) {
            mp_raise_ValueError(MP_ERROR_TEXT("write refused: monitor zero-page ($00:0000-$00FF)"));
        } else if (addr <= 0x0001FFUL) {
            mp_raise_ValueError(MP_ERROR_TEXT("write refused: monitor stack ($00:0100-$01FF)"));
        } else if (addr <= 0x0002FFUL) {
            mp_raise_ValueError(MP_ERROR_TEXT("write refused: C direct page ($00:0200-$02FF)"));
        } else if (addr <= 0x000FFFUL) {
            mp_raise_ValueError(MP_ERROR_TEXT("write refused: C stack ($00:0300-$0FFF)"));
        } else if (addr <= 0x0010FFUL) {
            mp_raise_ValueError(MP_ERROR_TEXT("write refused: Math ROM scratch ($00:1000-$10FF)"));
        } else if (addr <= 0x00A4FFUL && end >= 0x00A400UL) {
            mp_raise_ValueError(MP_ERROR_TEXT("write refused: monitor RAM ($00:A400-$A4FF)"));
        } else if (addr <= 0x00FFFFUL && end >= 0x00E000UL) {
            mp_raise_ValueError(MP_ERROR_TEXT("write refused: monitor shadow SRAM ($00:E000-$FFFF)"));
        } else if ((addr >> 16) == 0x1FUL) {
            mp_raise_ValueError(MP_ERROR_TEXT("write refused: SD-DOS BSS ($1F:xxxx)"));
        } else if (addr >= 0x200000UL && addr <= 0x27FFFFUL) {
            mp_raise_ValueError(MP_ERROR_TEXT("write refused: Flash ROM ($20:0000-$27FFFF)"));
        }
    }
    return (uintptr_t)addr;
}

uintptr_t neo_mem_get_read_addr(mp_obj_t addr_o, uint align) {
    return neo_mem_validate_addr(addr_o, align, false);
}

uintptr_t neo_mem_get_write_addr(mp_obj_t addr_o, uint align) {
    return neo_mem_validate_addr(addr_o, align, true);
}

// -----------------------------------------------------------------------------
// Core machine callbacks required by extmod/modmachine.c
// -----------------------------------------------------------------------------
extern void neo_mp_poll_intr(void);

static void mp_machine_idle(void) {
    neo_mp_poll_intr();
}

MP_NORETURN static void mp_machine_reset(void) {
    // Soft reset inside PGZ application (preserves SD-DOS loader SP/DP)
    mp_raise_type(&mp_type_SystemExit);
}

static mp_int_t mp_machine_reset_cause(void) {
    return 0;
}

// -----------------------------------------------------------------------------
// machine.freq([hz]) & machine.unique_id()
// -----------------------------------------------------------------------------
static mp_obj_t neo_machine_freq(size_t n_args, const mp_obj_t *args) {
    if (n_args == 0) {
        return mp_obj_new_int_from_uint(neo_get_active_freq_hz());
    }
    mp_int_t hz = mp_obj_get_int(args[0]);
    if (hz <= 0 || hz > 16000000L) {
        mp_raise_ValueError(MP_ERROR_TEXT("invalid frequency"));
    }
    neo_nominal_freq_hz = (uint32_t)hz;
    return mp_const_none;
}
MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(neo_machine_freq_obj, 0, 1, neo_machine_freq);

static mp_obj_t neo_machine_unique_id(void) {
    static const uint8_t id[8] = { 'A', 'I', 'M', '6', '5', 'N', 'E', 'O' };
    return mp_obj_new_bytes(id, sizeof(id));
}
MP_DEFINE_CONST_FUN_OBJ_0(neo_machine_unique_id_obj, neo_machine_unique_id);

// -----------------------------------------------------------------------------
// machine.RTC (DS3231M via libaim65neo neo_rtc_get / neo_rtc_set)
// -----------------------------------------------------------------------------
typedef struct _machine_rtc_obj_t {
    mp_obj_base_t base;
} machine_rtc_obj_t;

static const machine_rtc_obj_t MICROPY_OBJ_BASE_ALIGNMENT machine_rtc_obj = { { &machine_rtc_type } };

static mp_obj_t machine_rtc_make_new(const mp_obj_type_t *type, size_t n_args, size_t n_kw, const mp_obj_t *args) {
    (void)type;
    (void)args;
    mp_arg_check_num(n_args, n_kw, 0, 0, false);
    return MP_OBJ_FROM_PTR(&machine_rtc_obj);
}

static mp_obj_t machine_rtc_datetime(size_t n_args, const mp_obj_t *args) {
    (void)args;
    #ifndef NO_QSTR
    if (n_args == 1) {
        neo_rtc_t dt;
        if (neo_rtc_get(&dt) != 0) {
            mp_raise_OSError(5); // EIO
        }
        mp_obj_t tuple[8] = {
            MP_OBJ_NEW_SMALL_INT(2000 + dt.year),
            MP_OBJ_NEW_SMALL_INT(dt.month),
            MP_OBJ_NEW_SMALL_INT(dt.date),
            MP_OBJ_NEW_SMALL_INT((dt.day > 0) ? (dt.day - 1) : 0),
            MP_OBJ_NEW_SMALL_INT(dt.hour),
            MP_OBJ_NEW_SMALL_INT(dt.minute),
            MP_OBJ_NEW_SMALL_INT(dt.second),
            MP_OBJ_NEW_SMALL_INT(0),
        };
        return mp_obj_new_tuple(8, tuple);
    } else {
        mp_obj_t *items;
        mp_obj_get_array_fixed_n(args[1], 8, &items);
        mp_int_t year = mp_obj_get_int(items[0]);
        if (year < 2000 || year > 2099) {
            mp_raise_ValueError(MP_ERROR_TEXT("year must be 2000..2099"));
        }
        neo_rtc_t dt;
        dt.year   = (uint8_t)(year - 2000);
        dt.month  = (uint8_t)mp_obj_get_int(items[1]);
        dt.date   = (uint8_t)mp_obj_get_int(items[2]);
        dt.day    = (uint8_t)((mp_obj_get_int(items[3]) % 7) + 1);
        dt.hour   = (uint8_t)mp_obj_get_int(items[4]);
        dt.minute = (uint8_t)mp_obj_get_int(items[5]);
        dt.second = (uint8_t)mp_obj_get_int(items[6]);
        if (neo_rtc_set(&dt) != 0) {
            mp_raise_OSError(5); // EIO
        }
        return mp_const_none;
    }
    #else
    (void)n_args;
    return mp_const_none;
    #endif
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(machine_rtc_datetime_obj, 1, 2, machine_rtc_datetime);

static const mp_rom_map_elem_t machine_rtc_locals_dict_table[] = {
    { MP_ROM_QSTR(MP_QSTR_datetime), MP_ROM_PTR(&machine_rtc_datetime_obj) },
};
static MP_DEFINE_CONST_DICT(machine_rtc_locals_dict, machine_rtc_locals_dict_table);

MP_DEFINE_CONST_OBJ_TYPE(
    machine_rtc_type,
    MP_QSTR_RTC,
    MP_TYPE_FLAG_NONE,
    make_new, machine_rtc_make_new,
    locals_dict, &machine_rtc_locals_dict
);
