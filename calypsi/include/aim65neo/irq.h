#ifndef __AIM65NEO_IRQ_H
#define __AIM65NEO_IRQ_H

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/* C-level hardware IRQ callback invoked via IRQV4_FAR ($00:A4EA).
 * Runs with a dedicated ISR DirectPage ($00:1100-$00:11FF) and DBR=$01.
 * Must acknowledge its own hardware source and must NOT call stdio, malloc,
 * SD-DOS, or Math ROM routines.
 */
typedef void (*neo_irq_handler_t)(void);

/* Install a C handler into the IRQV4_FAR ($00:A4EA) chain.
 * Safe to call again to replace the active C handler without re-chaining.
 */
void neo_irq_install(neo_irq_handler_t handler);

/* Restore the previous IRQV4_FAR ($00:A4EA) vector.
 * Caller must disable and clear its hardware IRQ source BEFORE calling this.
 */
void neo_irq_uninstall(void);

/* Atomic critical-section helpers (returns saved processor status P). */
uint8_t neo_irq_disable(void);
void    neo_irq_restore(uint8_t saved_p);

#ifdef __cplusplus
}
#endif

#endif /* __AIM65NEO_IRQ_H */
