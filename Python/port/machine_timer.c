/*
 * AIM-65 NEO MicroPython machine.Timer driver (VIA Timer 2)
 *
 * Uses 65C22 VIA Timer 2 ($00:A808-$00:A809, IFR/IER bit 5 = $20) in timed
 * interrupt mode (ACR bit 5 = 0) via the shared IRQV4_FAR ($00:A4EA) ISR.
 */

#include <stdint.h>
#include <stdbool.h>
#include "py/runtime.h"
#include "py/mphal.h"
#include "via_irq_neo.h"

#ifndef NO_QSTR
#include <aim65neo.h>

extern volatile uint8_t neo_t2_reload_lo;
extern volatile uint8_t neo_t2_reload_hi;
extern volatile uint16_t neo_t2_ticks_reload;
extern volatile uint16_t neo_t2_ticks_rem;
extern volatile uint8_t neo_t2_periodic;
#endif

#define NEO_TIMER_MODE_ONE_SHOT  (0)
#define NEO_TIMER_MODE_PERIODIC  (1)

// Nominal PHI2 clock = 4 MHz => 4000 cycles per millisecond.
#define NEO_T2_CYCLES_PER_MS     (4000UL)

typedef struct _machine_timer_obj_t {
    mp_obj_base_t base;
    uint8_t id;
    uint8_t mode;
    uint16_t period_ms;
} MICROPY_OBJ_BASE_ALIGNMENT machine_timer_obj_t;

extern const mp_obj_type_t machine_timer_type;

static machine_timer_obj_t neo_timer0_obj = {
    .base = { &machine_timer_type },
    .id = 0,
    .mode = NEO_TIMER_MODE_PERIODIC,
    .period_ms = 0,
};

static void machine_timer_print(const mp_print_t *print, mp_obj_t self_in, mp_print_kind_t kind) {
    (void)kind;
    machine_timer_obj_t *self = MP_OBJ_TO_PTR(self_in);
    mp_printf(print, "Timer(%u, mode=%s, period=%u)",
        self->id,
        self->mode == NEO_TIMER_MODE_PERIODIC ? "PERIODIC" : "ONE_SHOT",
        self->period_ms);
}

static void machine_timer_deinit_internal(machine_timer_obj_t *self) {
    (void)self;
    #ifndef NO_QSTR
    mp_uint_t state = MICROPY_BEGIN_ATOMIC_SECTION();
    neo_t2_periodic = 0;
    neo_t2_ticks_rem = 0;
    MICROPY_END_ATOMIC_SECTION(state);
    neo_via_irq_disarm(NEO_VIA_IRQ_SLOT_T2, NEO_VIA_IFR_T2);
    #endif
}

static void machine_timer_init_helper(machine_timer_obj_t *self, size_t n_args, const mp_obj_t *pos_args, mp_map_t *kw_args) {
    enum { ARG_mode, ARG_callback, ARG_period, ARG_freq };
    static const mp_arg_t allowed_args[] = {
        { MP_QSTR_mode,     MP_ARG_KW_ONLY | MP_ARG_INT, {.u_int = NEO_TIMER_MODE_PERIODIC} },
        { MP_QSTR_callback, MP_ARG_KW_ONLY | MP_ARG_OBJ, {.u_rom_obj = MP_ROM_NONE} },
        { MP_QSTR_period,   MP_ARG_KW_ONLY | MP_ARG_INT, {.u_int = -1} },
        { MP_QSTR_freq,     MP_ARG_KW_ONLY | MP_ARG_INT, {.u_int = -1} },
    };

    mp_arg_val_t args[MP_ARRAY_SIZE(allowed_args)];
    mp_arg_parse_all(n_args, pos_args, kw_args, MP_ARRAY_SIZE(allowed_args), allowed_args, args);

    mp_int_t mode = args[ARG_mode].u_int;
    if (mode != NEO_TIMER_MODE_ONE_SHOT && mode != NEO_TIMER_MODE_PERIODIC) {
        mp_raise_ValueError(MP_ERROR_TEXT("invalid Timer mode"));
    }

    mp_int_t period_ms = args[ARG_period].u_int;
    mp_int_t freq = args[ARG_freq].u_int;

    if (freq > 0) {
        period_ms = 1000 / freq;
        if (period_ms < 1) {
            period_ms = 1;
        }
    }

    if (period_ms < 1 || period_ms > 65535) {
        mp_raise_ValueError(MP_ERROR_TEXT("Timer period must be 1..65535 ms"));
    }

    self->mode = (uint8_t)mode;
    self->period_ms = (uint16_t)period_ms;

    // Stop any active T2 countdown first
    machine_timer_deinit_internal(self);

    #ifndef NO_QSTR
    uint16_t reload_cycles;
    uint16_t ticks;
    if (period_ms <= 16) {
        ticks = 1;
        reload_cycles = (uint16_t)((uint32_t)period_ms * NEO_T2_CYCLES_PER_MS - 2UL);
    } else {
        ticks = (uint16_t)period_ms;
        reload_cycles = (uint16_t)(NEO_T2_CYCLES_PER_MS - 2UL);
    }

    mp_obj_t cb = args[ARG_callback].u_obj;
    if (cb == mp_const_none) {
        return;
    }

    mp_uint_t state = MICROPY_BEGIN_ATOMIC_SECTION();
    // VIA ACR bit 5 = 0 -> T2 timed interrupt mode (clocked by PHI2)
    VIA_ACR = (uint8_t)(VIA_ACR & ~0x20U);
    neo_t2_reload_lo = (uint8_t)(reload_cycles & 0xFFU);
    neo_t2_reload_hi = (uint8_t)((reload_cycles >> 8) & 0xFFU);
    neo_t2_ticks_reload = ticks;
    neo_t2_ticks_rem = ticks;
    neo_t2_periodic = (mode == NEO_TIMER_MODE_PERIODIC) ? 1U : 0U;
    MICROPY_END_ATOMIC_SECTION(state);

    // Arm IRQV4_FAR + VIA IER bit 5, then load T2CL/T2CH to start countdown
    neo_via_irq_arm(NEO_VIA_IRQ_SLOT_T2, NEO_VIA_IFR_T2, cb, MP_OBJ_FROM_PTR(self));

    state = MICROPY_BEGIN_ATOMIC_SECTION();
    VIA_T2CL = neo_t2_reload_lo;
    VIA_T2CH = neo_t2_reload_hi;
    MICROPY_END_ATOMIC_SECTION(state);
    #endif
}

static mp_obj_t machine_timer_make_new(const mp_obj_type_t *type, size_t n_args, size_t n_kw, const mp_obj_t *args) {
    (void)type;
    mp_arg_check_num(n_args, n_kw, 0, 1, true);

    mp_int_t id = 0;
    if (n_args >= 1) {
        id = mp_obj_get_int(args[0]);
    }
    if (id != 0 && id != -1) {
        mp_raise_ValueError(MP_ERROR_TEXT("Timer id must be 0 (VIA T2)"));
    }

    machine_timer_obj_t *self = &neo_timer0_obj;
    if (n_kw > 0) {
        mp_map_t kw_args;
        mp_map_init_fixed_table(&kw_args, n_kw, args + n_args);
        machine_timer_init_helper(self, 0, NULL, &kw_args);
    }
    return MP_OBJ_FROM_PTR(self);
}

static mp_obj_t machine_timer_init(size_t n_args, const mp_obj_t *args, mp_map_t *kw_args) {
    machine_timer_obj_t *self = MP_OBJ_TO_PTR(args[0]);
    machine_timer_init_helper(self, n_args - 1, args + 1, kw_args);
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_KW(machine_timer_init_obj, 1, machine_timer_init);

static mp_obj_t machine_timer_deinit(mp_obj_t self_in) {
    machine_timer_obj_t *self = MP_OBJ_TO_PTR(self_in);
    machine_timer_deinit_internal(self);
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_1(machine_timer_deinit_obj, machine_timer_deinit);

static const mp_rom_map_elem_t machine_timer_locals_dict_table[] = {
    { MP_ROM_QSTR(MP_QSTR_init),     MP_ROM_PTR(&machine_timer_init_obj) },
    { MP_ROM_QSTR(MP_QSTR_deinit),   MP_ROM_PTR(&machine_timer_deinit_obj) },
    { MP_ROM_QSTR(MP_QSTR_ONE_SHOT), MP_ROM_INT(NEO_TIMER_MODE_ONE_SHOT) },
    { MP_ROM_QSTR(MP_QSTR_PERIODIC), MP_ROM_INT(NEO_TIMER_MODE_PERIODIC) },
};
static MP_DEFINE_CONST_DICT(machine_timer_locals_dict, machine_timer_locals_dict_table);

MP_DEFINE_CONST_OBJ_TYPE(
    machine_timer_type,
    MP_QSTR_Timer,
    MP_TYPE_FLAG_NONE,
    make_new, machine_timer_make_new,
    print, machine_timer_print,
    locals_dict, &machine_timer_locals_dict
);
