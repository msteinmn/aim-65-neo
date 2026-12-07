#ifndef NEO_VIA_IRQ_H
#define NEO_VIA_IRQ_H

#include <stdint.h>
#include "py/obj.h"

// Shared VIA IRQ slots (indices into MP_STATE_PORT(neo_via_irq_handlers/args))
enum {
    NEO_VIA_IRQ_SLOT_CA2 = 0,
    NEO_VIA_IRQ_SLOT_CB1 = 1,
    NEO_VIA_IRQ_SLOT_CB2 = 2,
    NEO_VIA_IRQ_SLOT_T2  = 3,
    NEO_VIA_IRQ_NUM_SLOTS = 4,
};

#define NEO_VIA_IFR_CA2  0x01U
#define NEO_VIA_IFR_CB2  0x08U
#define NEO_VIA_IFR_CB1  0x10U
#define NEO_VIA_IFR_T2   0x20U

void neo_via_irq_arm(uint8_t slot, uint8_t ifr_mask, mp_obj_t handler, mp_obj_t arg);
void neo_via_irq_disarm(uint8_t slot, uint8_t ifr_mask);
void neo_via_irq_dispatch(void);
void neo_via_irq_deinit(void);

#endif // NEO_VIA_IRQ_H
