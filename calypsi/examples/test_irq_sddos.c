#include <stdio.h>
#include <stdint.h>
#include <aim65neo.h>

static volatile uint16_t t1_irq_count = 0;

/* C hardware IRQ handler invoked via IRQV4_FAR ($00:A4EA) trampoline.
 * Runs on dedicated ISR DirectPage ($00:1100-$00:11FF) with DBR=$01.
 * Must NOT call stdio, malloc, SD-DOS, or Math ROM functions.
 */
static void on_t1_irq(void) {
    if (VIA_IFR & 0x40u) {
        (void)VIA_T1CL; /* Acknowledge/clear VIA Timer 1 IFR bit 6 */
        t1_irq_count++;
    }
}

int main(void) {
    uint8_t orig_vec[3];
    uint8_t cur_vec[3];
    uint32_t spin = 0;
    uint32_t acc = 0;

    orig_vec[0] = NEO_IRQV4_FAR[0];
    orig_vec[1] = NEO_IRQV4_FAR[1];
    orig_vec[2] = NEO_IRQV4_FAR[2];

    /* 1. Install C handler into IRQV4_FAR chain */
    neo_irq_install(on_t1_irq);

    cur_vec[0] = NEO_IRQV4_FAR[0];
    cur_vec[1] = NEO_IRQV4_FAR[1];
    cur_vec[2] = NEO_IRQV4_FAR[2];
    if (cur_vec[0] == orig_vec[0] &&
        cur_vec[1] == orig_vec[1] &&
        cur_vec[2] == orig_vec[2]) {
        printf("FAIL: IRQV4_FAR not updated\n");
        return 1;
    }

    /* 2. Configure VIA Timer 1 continuous mode (~2000 PHI2 cycles) */
    uint8_t saved_p = neo_irq_disable();
    VIA_IER = 0x40u;                      /* Disable T1 IRQ while configuring */
    VIA_ACR = (VIA_ACR & 0x3Fu) | 0x40u;  /* T1 free-run, PB7 disabled */
    VIA_T1CL = 0xD0u;                     /* Latch low = 0x07D0 (2000 cycles) */
    VIA_T1CH = 0x07u;                     /* Load counter & clear T1 IFR */
    VIA_IFR = 0x40u;                      /* Clear any stale T1 flag */
    VIA_IER = 0xC0u;                      /* Enable T1 IRQ (bit 7 | bit 6) */
    neo_irq_restore(saved_p);

    /* 3. Exercise main-thread C DirectPage ($0200) arithmetic while IRQs fire */
    while (t1_irq_count < 5u && spin < 200000UL) {
        acc += (spin & 0x0Fu);
        spin++;
    }

    /* 4. Teardown: silence hardware source BEFORE restoring IRQV4_FAR */
    saved_p = neo_irq_disable();
    VIA_IER = 0x40u;                      /* Disable T1 IRQ */
    VIA_IFR = 0x40u;                      /* Drain pending T1 flag */
    neo_irq_restore(saved_p);
    neo_irq_uninstall();

    /* 5. Verify IRQV4_FAR was restored cleanly */
    if (NEO_IRQV4_FAR[0] != orig_vec[0] ||
        NEO_IRQV4_FAR[1] != orig_vec[1] ||
        NEO_IRQV4_FAR[2] != orig_vec[2]) {
        printf("FAIL: IRQV4_FAR not restored\n");
        return 2;
    }

    if (t1_irq_count < 5u) {
        printf("FAIL: timeout waiting for T1 IRQs (count=%u)\n",
               (unsigned)t1_irq_count);
        return 3;
    }

    printf("C_IRQ_OK count=%u acc=%lu\n",
           (unsigned)t1_irq_count, (unsigned long)acc);
    return 0;
}
