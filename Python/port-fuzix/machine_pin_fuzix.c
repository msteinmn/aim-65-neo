// Root-gated 65C22 VIA GPIO Pin implementation for AIM-65 NEO FUZIX.
// Supports PA0..PA7 (0..7, with PA6 SD-CD protected input-only) and PB0..PB7 (8..15),
// plus mp_pin_p_t (for machine.Signal) and mp_hal_pin_* (for machine.SoftSPI).

#include <stdint.h>
#include <string.h>
#include "py/runtime.h"
#include "py/mperrno.h"
#include "py/mphal.h"
#include "extmod/modmachine.h"
#include "extmod/virtpin.h"

#ifndef NO_QSTR
#include <unistd.h>
#endif

// 65C22 VIA GPIO registers in Bank $00 ($00:A800 - $00:A80F).
// Port A uses VIA_DRA ($00:A80F, no CA1/CA2 handshake).
#define NEO_VIA_DRB_ADDR   0x00A800UL
#define NEO_VIA_DDRB_ADDR  0x00A802UL
#define NEO_VIA_DDRA_ADDR  0x00A803UL
#define NEO_VIA_DRA_ADDR   0x00A80FUL
#define NEO_PA6_SD_CD_PIN  6U

enum {
    NEO_PIN_IN  = 0,
    NEO_PIN_OUT = 1,
};

#define NEO_PIN_COUNT 16U

typedef struct _machine_pin_obj_t {
    mp_obj_base_t base;
    uint8_t id;
    uint8_t bit_mask;
    uint8_t is_port_b;
    uint8_t _pad;
} machine_pin_obj_t;

typedef char fuzix_pin_size_even_check[(sizeof(machine_pin_obj_t) % 2 == 0) ? 1 : -1];

static const machine_pin_obj_t MICROPY_OBJ_BASE_ALIGNMENT neo_pins[NEO_PIN_COUNT] = {
    {{&machine_pin_type},  0, (1U << 0), 0, 0},
    {{&machine_pin_type},  1, (1U << 1), 0, 0},
    {{&machine_pin_type},  2, (1U << 2), 0, 0},
    {{&machine_pin_type},  3, (1U << 3), 0, 0},
    {{&machine_pin_type},  4, (1U << 4), 0, 0},
    {{&machine_pin_type},  5, (1U << 5), 0, 0},
    {{&machine_pin_type},  6, (1U << 6), 0, 0}, // PA6: SD Card Detect (input-only)
    {{&machine_pin_type},  7, (1U << 7), 0, 0},
    {{&machine_pin_type},  8, (1U << 0), 1, 0},
    {{&machine_pin_type},  9, (1U << 1), 1, 0},
    {{&machine_pin_type}, 10, (1U << 2), 1, 0},
    {{&machine_pin_type}, 11, (1U << 3), 1, 0},
    {{&machine_pin_type}, 12, (1U << 4), 1, 0},
    {{&machine_pin_type}, 13, (1U << 5), 1, 0},
    {{&machine_pin_type}, 14, (1U << 6), 1, 0},
    {{&machine_pin_type}, 15, (1U << 7), 1, 0},
};

static inline void fuzix_pin_require_root(void) {
    #ifndef NO_QSTR
    if (geteuid() != 0) {
        mp_raise_OSError(MP_EPERM);
    }
    #endif
}

static inline volatile uint8_t __far *neo_pin_ddr_reg(const machine_pin_obj_t *self) {
    return (volatile uint8_t __far *)(self->is_port_b ? NEO_VIA_DDRB_ADDR : NEO_VIA_DDRA_ADDR);
}

static inline volatile uint8_t __far *neo_pin_data_reg(const machine_pin_obj_t *self) {
    return (volatile uint8_t __far *)(self->is_port_b ? NEO_VIA_DRB_ADDR : NEO_VIA_DRA_ADDR);
}

static int neo_pin_resolve_id(mp_obj_t pin_in) {
    if (mp_obj_is_int(pin_in)) {
        mp_int_t id = mp_obj_get_int(pin_in);
        if (id >= 0 && id < (mp_int_t)NEO_PIN_COUNT) {
            return (int)id;
        }
    } else if (mp_obj_is_str(pin_in)) {
        size_t len = 0;
        const char *s = mp_obj_str_get_data(pin_in, &len);
        if (len == 3 && (s[0] == 'P' || s[0] == 'p') && s[2] >= '0' && s[2] <= '7') {
            int bit = s[2] - '0';
            if (s[1] == 'A' || s[1] == 'a') {
                return bit;
            }
            if (s[1] == 'B' || s[1] == 'b') {
                return 8 + bit;
            }
        }
    }
    mp_raise_ValueError(MP_ERROR_TEXT("invalid pin"));
}

static void neo_pin_set_mode(const machine_pin_obj_t *self, mp_int_t mode) {
    fuzix_pin_require_root();
    #ifndef NO_QSTR
    volatile uint8_t __far *ddr = neo_pin_ddr_reg(self);
    uint8_t val = *ddr;
    if (mode == NEO_PIN_IN) {
        val &= (uint8_t)(~self->bit_mask);
    } else if (mode == NEO_PIN_OUT) {
        if (!self->is_port_b && self->id == NEO_PA6_SD_CD_PIN) {
            mp_raise_ValueError(MP_ERROR_TEXT("PA6 is reserved for SD Card Detect"));
        }
        val |= self->bit_mask;
    } else {
        mp_raise_ValueError(MP_ERROR_TEXT("invalid pin mode"));
    }
    *ddr = val;
    #else
    (void)self;
    (void)mode;
    #endif
}

static int neo_pin_get_value(const machine_pin_obj_t *self) {
    fuzix_pin_require_root();
    #ifndef NO_QSTR
    volatile uint8_t __far *data = neo_pin_data_reg(self);
    return ((*data) & self->bit_mask) ? 1 : 0;
    #else
    (void)self;
    return 0;
    #endif
}

static void neo_pin_set_value(const machine_pin_obj_t *self, int v) {
    fuzix_pin_require_root();
    #ifndef NO_QSTR
    if (!self->is_port_b && self->id == NEO_PA6_SD_CD_PIN) {
        mp_raise_ValueError(MP_ERROR_TEXT("PA6 is reserved for SD Card Detect"));
    }
    volatile uint8_t __far *data = neo_pin_data_reg(self);
    uint8_t val = *data;
    if (v) {
        val |= self->bit_mask;
    } else {
        val &= (uint8_t)(~self->bit_mask);
    }
    *data = val;
    #else
    (void)self;
    (void)v;
    #endif
}

static mp_obj_t machine_pin_obj_init_helper(const machine_pin_obj_t *self, size_t n_args, const mp_obj_t *pos_args, mp_map_t *kw_args) {
    enum { ARG_mode, ARG_pull, ARG_value };
    static const mp_arg_t allowed_args[] = {
        { MP_QSTR_mode,  MP_ARG_OBJ, {.u_rom_obj = MP_ROM_NONE} },
        { MP_QSTR_pull,  MP_ARG_OBJ, {.u_rom_obj = MP_ROM_NONE} },
        { MP_QSTR_value, MP_ARG_KW_ONLY | MP_ARG_OBJ, {.u_rom_obj = MP_ROM_NONE} },
    };
    mp_arg_val_t args[MP_ARRAY_SIZE(allowed_args)];
    mp_arg_parse_all(n_args, pos_args, kw_args, MP_ARRAY_SIZE(allowed_args), allowed_args, args);

    if (args[ARG_pull].u_obj != mp_const_none) {
        mp_raise_ValueError(MP_ERROR_TEXT("VIA pins do not have configurable pull resistors"));
    }
    if (args[ARG_value].u_obj != mp_const_none) {
        neo_pin_set_value(self, mp_obj_is_true(args[ARG_value].u_obj) ? 1 : 0);
    }
    if (args[ARG_mode].u_obj != mp_const_none) {
        neo_pin_set_mode(self, mp_obj_get_int(args[ARG_mode].u_obj));
    }
    return mp_const_none;
}

static void machine_pin_print(const mp_print_t *print, mp_obj_t self_in, mp_print_kind_t kind) {
    (void)kind;
    const machine_pin_obj_t *self = MP_OBJ_TO_PTR(self_in);
    char port_ch = self->is_port_b ? 'B' : 'A';
    unsigned int bit = (unsigned int)(self->id & 7U);
    mp_printf(print, "Pin(%u, port='P%c%u')", (unsigned int)self->id, port_ch, bit);
}

mp_obj_t mp_pin_make_new(const mp_obj_type_t *type, size_t n_args, size_t n_kw, const mp_obj_t *args) {
    (void)type;
    fuzix_pin_require_root();
    mp_arg_check_num(n_args, n_kw, 1, MP_OBJ_FUN_ARGS_MAX, true);

    const machine_pin_obj_t *self;
    if (mp_obj_is_type(args[0], &machine_pin_type)) {
        self = MP_OBJ_TO_PTR(args[0]);
    } else {
        int pin_id = neo_pin_resolve_id(args[0]);
        self = &neo_pins[pin_id];
    }

    if (n_args > 1 || n_kw > 0) {
        mp_map_t kw_args;
        mp_map_init_fixed_table(&kw_args, n_kw, args + n_args);
        machine_pin_obj_init_helper(self, n_args - 1, args + 1, &kw_args);
    }
    return MP_OBJ_FROM_PTR(self);
}

static mp_obj_t machine_pin_init(size_t n_args, const mp_obj_t *args, mp_map_t *kw_args) {
    return machine_pin_obj_init_helper(MP_OBJ_TO_PTR(args[0]), n_args - 1, args + 1, kw_args);
}
static MP_DEFINE_CONST_FUN_OBJ_KW(machine_pin_init_obj, 1, machine_pin_init);

static mp_obj_t machine_pin_call(mp_obj_t self_in, size_t n_args, size_t n_kw, const mp_obj_t *args) {
    mp_arg_check_num(n_args, n_kw, 0, 1, false);
    const machine_pin_obj_t *self = MP_OBJ_TO_PTR(self_in);
    if (n_args == 0) {
        return MP_OBJ_NEW_SMALL_INT(neo_pin_get_value(self));
    }
    neo_pin_set_value(self, mp_obj_is_true(args[0]) ? 1 : 0);
    return mp_const_none;
}

static mp_obj_t machine_pin_value(size_t n_args, const mp_obj_t *args) {
    const machine_pin_obj_t *self = MP_OBJ_TO_PTR(args[0]);
    if (n_args == 1) {
        return MP_OBJ_NEW_SMALL_INT(neo_pin_get_value(self));
    }
    neo_pin_set_value(self, mp_obj_is_true(args[1]) ? 1 : 0);
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(machine_pin_value_obj, 1, 2, machine_pin_value);

static mp_obj_t machine_pin_on(mp_obj_t self_in) {
    neo_pin_set_value(MP_OBJ_TO_PTR(self_in), 1);
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_1(machine_pin_on_obj, machine_pin_on);

static mp_obj_t machine_pin_off(mp_obj_t self_in) {
    neo_pin_set_value(MP_OBJ_TO_PTR(self_in), 0);
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_1(machine_pin_off_obj, machine_pin_off);

static mp_obj_t machine_pin_toggle(mp_obj_t self_in) {
    const machine_pin_obj_t *self = MP_OBJ_TO_PTR(self_in);
    neo_pin_set_value(self, neo_pin_get_value(self) ? 0 : 1);
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_1(machine_pin_toggle_obj, machine_pin_toggle);

static const mp_rom_map_elem_t machine_pin_locals_dict_table[] = {
    { MP_ROM_QSTR(MP_QSTR_init),   MP_ROM_PTR(&machine_pin_init_obj) },
    { MP_ROM_QSTR(MP_QSTR_value),  MP_ROM_PTR(&machine_pin_value_obj) },
    { MP_ROM_QSTR(MP_QSTR_on),     MP_ROM_PTR(&machine_pin_on_obj) },
    { MP_ROM_QSTR(MP_QSTR_off),    MP_ROM_PTR(&machine_pin_off_obj) },
    { MP_ROM_QSTR(MP_QSTR_toggle), MP_ROM_PTR(&machine_pin_toggle_obj) },

    { MP_ROM_QSTR(MP_QSTR_IN),     MP_ROM_INT(NEO_PIN_IN) },
    { MP_ROM_QSTR(MP_QSTR_OUT),    MP_ROM_INT(NEO_PIN_OUT) },
};
static MP_DEFINE_CONST_DICT(machine_pin_locals_dict, machine_pin_locals_dict_table);

static mp_uint_t machine_pin_ioctl(mp_obj_t self_in, mp_uint_t request, uintptr_t arg, int *errcode) {
    const machine_pin_obj_t *self = MP_OBJ_TO_PTR(self_in);
    switch (request) {
        case MP_PIN_READ:
            return (mp_uint_t)neo_pin_get_value(self);
        case MP_PIN_WRITE:
            neo_pin_set_value(self, (int)arg);
            return 0;
        case MP_PIN_INPUT:
            neo_pin_set_mode(self, NEO_PIN_IN);
            return 0;
        case MP_PIN_OUTPUT:
            neo_pin_set_mode(self, NEO_PIN_OUT);
            return 0;
        default:
            if (errcode != NULL) {
                *errcode = MP_EINVAL;
            }
            return (mp_uint_t)-1;
    }
}

static const mp_pin_p_t machine_pin_p = {
    .ioctl = machine_pin_ioctl,
};

MP_DEFINE_CONST_OBJ_TYPE(
    machine_pin_type,
    MP_QSTR_Pin,
    MP_TYPE_FLAG_NONE,
    make_new, mp_pin_make_new,
    print, machine_pin_print,
    call, machine_pin_call,
    protocol, &machine_pin_p,
    locals_dict, &machine_pin_locals_dict
);

// -----------------------------------------------------------------------------
// mp_hal_pin_* interface (used by extmod/machine_spi.c + drivers/bus/softspi.c)
// -----------------------------------------------------------------------------
static const char *const neo_pin_names[NEO_PIN_COUNT] = {
    "PA0", "PA1", "PA2", "PA3", "PA4", "PA5", "PA6", "PA7",
    "PB0", "PB1", "PB2", "PB3", "PB4", "PB5", "PB6", "PB7",
};

mp_hal_pin_obj_t neo_hal_get_pin_obj(mp_obj_t pin_in) {
    fuzix_pin_require_root();
    if (mp_obj_is_type(pin_in, &machine_pin_type)) {
        return MP_OBJ_TO_PTR(pin_in);
    }
    int id = neo_pin_resolve_id(pin_in);
    return &neo_pins[id];
}

const char *neo_hal_pin_name(mp_hal_pin_obj_t pin) {
    if (pin == NULL) {
        return "?";
    }
    return (pin->id < NEO_PIN_COUNT) ? neo_pin_names[pin->id] : "?";
}

void mp_hal_pin_input(mp_hal_pin_obj_t pin) {
    neo_pin_set_mode(pin, NEO_PIN_IN);
}

void mp_hal_pin_output(mp_hal_pin_obj_t pin) {
    neo_pin_set_mode(pin, NEO_PIN_OUT);
}

int mp_hal_pin_read(mp_hal_pin_obj_t pin) {
    return neo_pin_get_value(pin);
}

void mp_hal_pin_write(mp_hal_pin_obj_t pin, int v) {
    neo_pin_set_value(pin, v);
}
