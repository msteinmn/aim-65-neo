#include <stdint.h>
#include <stdbool.h>
#include "py/runtime.h"
#include "py/mphal.h"
#include "via_irq_neo.h"

#ifndef NO_QSTR
#include <aim65neo.h>

extern void neo_via_irq_isr(void);
extern volatile uint8_t neo_via_irq_enabled;
extern volatile uint8_t neo_via_irq_pending;
extern volatile uint8_t neo_via_irq_chain_jml[4];

static bool neo_via_irq_installed = false;
static uint8_t neo_via_irq_saved_vec[3] = { 0, 0, 0 };
static uint8_t neo_via_irq_gen[NEO_VIA_IRQ_NUM_SLOTS] = { 0, 0, 0, 0 };

static mp_obj_t neo_via_irq_trampoline(mp_obj_t token_obj) {
    mp_int_t token = MP_OBJ_SMALL_INT_VALUE(token_obj);
    uint8_t slot = (uint8_t)(token & 0x03);
    uint8_t gen = (uint8_t)((token >> 2) & 0x3F);
    if (slot < NEO_VIA_IRQ_NUM_SLOTS && gen == neo_via_irq_gen[slot]) {
        mp_obj_t handler = MP_STATE_PORT(neo_via_irq_handlers)[slot];
        if (handler != MP_OBJ_NULL && handler != mp_const_none) {
            mp_obj_t arg = MP_STATE_PORT(neo_via_irq_args)[slot];
            mp_call_function_1(handler, arg != MP_OBJ_NULL ? arg : mp_const_none);
        }
    }
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_1(neo_via_irq_trampoline_obj, neo_via_irq_trampoline);

static const uint8_t neo_via_slot_masks[NEO_VIA_IRQ_NUM_SLOTS] = {
    NEO_VIA_IFR_CA2,
    NEO_VIA_IFR_CB1,
    NEO_VIA_IFR_CB2,
    NEO_VIA_IFR_T2,
};

static void neo_via_irq_install_hook(void) {
    if (neo_via_irq_installed) {
        return;
    }
    mp_uint_t state = MICROPY_BEGIN_ATOMIC_SECTION();
    volatile uint8_t __far *irqv4_far = NEO_IRQV4_FAR;
    neo_via_irq_saved_vec[0] = irqv4_far[0];
    neo_via_irq_saved_vec[1] = irqv4_far[1];
    neo_via_irq_saved_vec[2] = irqv4_far[2];

    neo_via_irq_chain_jml[0] = 0x5CU;
    neo_via_irq_chain_jml[1] = neo_via_irq_saved_vec[0];
    neo_via_irq_chain_jml[2] = neo_via_irq_saved_vec[1];
    neo_via_irq_chain_jml[3] = neo_via_irq_saved_vec[2];

    uintptr_t isr_addr = (uintptr_t)&neo_via_irq_isr;
    irqv4_far[0] = (uint8_t)(isr_addr & 0xFFU);
    irqv4_far[1] = (uint8_t)((isr_addr >> 8) & 0xFFU);
    irqv4_far[2] = (uint8_t)((isr_addr >> 16) & 0xFFU);

    neo_via_irq_installed = true;
    MICROPY_END_ATOMIC_SECTION(state);
}

void neo_via_irq_arm(uint8_t slot, uint8_t ifr_mask, mp_obj_t handler, mp_obj_t arg) {
    if (slot >= NEO_VIA_IRQ_NUM_SLOTS) {
        return;
    }
    neo_via_irq_install_hook();
    mp_uint_t state = MICROPY_BEGIN_ATOMIC_SECTION();
    neo_via_irq_gen[slot] = (uint8_t)((neo_via_irq_gen[slot] + 1U) & 0x3FU);
    MP_STATE_PORT(neo_via_irq_handlers)[slot] = handler;
    MP_STATE_PORT(neo_via_irq_args)[slot] = arg;
    neo_via_irq_pending &= (uint8_t)(~ifr_mask);
    neo_via_irq_enabled |= ifr_mask;
    VIA_IFR = ifr_mask;              // Clear stale flag
    VIA_IER = (uint8_t)(0x80U | ifr_mask); // Enable VIA IRQ source
    MICROPY_END_ATOMIC_SECTION(state);
}

void neo_via_irq_disarm(uint8_t slot, uint8_t ifr_mask) {
    if (slot >= NEO_VIA_IRQ_NUM_SLOTS) {
        return;
    }
    mp_uint_t state = MICROPY_BEGIN_ATOMIC_SECTION();
    VIA_IER = ifr_mask;              // Disable VIA IRQ source (bit 7 = 0)
    VIA_IFR = ifr_mask;              // Clear pending flag
    neo_via_irq_enabled &= (uint8_t)(~ifr_mask);
    neo_via_irq_pending &= (uint8_t)(~ifr_mask);
    neo_via_irq_gen[slot] = (uint8_t)((neo_via_irq_gen[slot] + 1U) & 0x3FU);
    MP_STATE_PORT(neo_via_irq_handlers)[slot] = MP_OBJ_NULL;
    MP_STATE_PORT(neo_via_irq_args)[slot] = MP_OBJ_NULL;
    MICROPY_END_ATOMIC_SECTION(state);
}

void neo_via_irq_dispatch(void) {
    uint8_t pending = neo_via_irq_pending;
    if (pending == 0) {
        return;
    }
    mp_uint_t state = MICROPY_BEGIN_ATOMIC_SECTION();
    pending = neo_via_irq_pending;
    neo_via_irq_pending = 0;
    MICROPY_END_ATOMIC_SECTION(state);

    for (uint8_t i = 0; i < NEO_VIA_IRQ_NUM_SLOTS; i++) {
        if (pending & neo_via_slot_masks[i]) {
            mp_obj_t handler = MP_STATE_PORT(neo_via_irq_handlers)[i];
            if (handler != MP_OBJ_NULL && handler != mp_const_none) {
                mp_int_t token = (mp_int_t)(((uint16_t)neo_via_irq_gen[i] << 2) | (uint16_t)i);
                mp_sched_schedule(MP_OBJ_FROM_PTR(&neo_via_irq_trampoline_obj), MP_OBJ_NEW_SMALL_INT(token));
            }
        }
    }
}

void neo_via_irq_deinit(void) {
    mp_uint_t state = MICROPY_BEGIN_ATOMIC_SECTION();
    uint8_t armed = neo_via_irq_enabled;
    if (armed != 0) {
        VIA_IER = armed;             // Disable all armed user VIA sources (CA1 untouched)
        VIA_IFR = armed;             // Clear pending flags
    }
    neo_via_irq_enabled = 0;
    neo_via_irq_pending = 0;
    for (uint8_t i = 0; i < NEO_VIA_IRQ_NUM_SLOTS; i++) {
        neo_via_irq_gen[i] = (uint8_t)((neo_via_irq_gen[i] + 1U) & 0x3FU);
        MP_STATE_PORT(neo_via_irq_handlers)[i] = MP_OBJ_NULL;
        MP_STATE_PORT(neo_via_irq_args)[i] = MP_OBJ_NULL;
    }
    if (neo_via_irq_installed) {
        volatile uint8_t __far *irqv4_far = NEO_IRQV4_FAR;
        irqv4_far[0] = neo_via_irq_saved_vec[0];
        irqv4_far[1] = neo_via_irq_saved_vec[1];
        irqv4_far[2] = neo_via_irq_saved_vec[2];
        neo_via_irq_installed = false;
    }
    MICROPY_END_ATOMIC_SECTION(state);
}

#else
void neo_via_irq_arm(uint8_t slot, uint8_t ifr_mask, mp_obj_t handler, mp_obj_t arg) { (void)slot; (void)ifr_mask; (void)handler; (void)arg; }
void neo_via_irq_disarm(uint8_t slot, uint8_t ifr_mask) { (void)slot; (void)ifr_mask; }
void neo_via_irq_dispatch(void) {}
void neo_via_irq_deinit(void) {}
#endif

MP_REGISTER_ROOT_POINTER(mp_obj_t neo_via_irq_handlers[4]);
MP_REGISTER_ROOT_POINTER(mp_obj_t neo_via_irq_args[4]);
