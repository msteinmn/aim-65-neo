#include <kernel.h>
#include <kdata.h>
#include <printf.h>
#include <stdbool.h>
#include <devtty.h>
#include <device.h>
#include <tty.h>

#define UART_A_BASE 0x00A900UL
#define UART_B_BASE 0x00A908UL

#define REG_RHR_THR 0U
#define REG_IER     1U
#define REG_FCR_ISR 2U
#define REG_LCR     3U
#define REG_MCR     4U
#define REG_LSR     5U

/* XR68M752 enhanced registers (when LCR == 0xBF) */
#define EFR_ENH_ENA   0x10U
#define EFR_AUTO_RTS  0x40U
#define EFR_AUTO_CTS  0x80U

/* MCR bits */
#define MCR_DTR       0x01U
#define MCR_RTS       0x02U
#define MCR_TCR_TLR   0x40U

/* Channel A (/dev/tty1) gets a 256-byte RX ring (reclaiming unused Channel B
   tbuf2, since Channel B is wired to the SC18IM704 I2C bridge). Leave 16 bytes
   of headroom so XR68M752 64-byte HW FIFO + Auto-RTS# halts the USB bridge
   with zero dropped bytes during large terminal pastes. */
#define TTY1_SIZ      256
#define TTY2_SIZ      4
#define TTY1_RX_HI    (TTY1_SIZ - 16)
#define TTY1_RX_LO    (TTY1_SIZ - 64)

static volatile uint8_t __far * const uart_a = (volatile uint8_t __far *)UART_A_BASE;
static volatile uint8_t __far * const uart_b = (volatile uint8_t __far *)UART_B_BASE;

static unsigned char tbuf1[TTY1_SIZ];
static unsigned char tbuf2[TTY2_SIZ];
static uint8_t uart_a_hw_ready = 0U;

struct s_queue ttyinq[NUM_DEV_TTY + 1] = {
    { NULL,  NULL,  NULL,  0,        0, 0 },
    { tbuf1, tbuf1, tbuf1, TTY1_SIZ, 0, TTY1_SIZ / 2 },
    { tbuf2, tbuf2, tbuf2, TTY2_SIZ, 0, TTY2_SIZ / 2 }
};

tcflag_t termios_mask[NUM_DEV_TTY + 1] = {
    0,
    _CSYS,
    _CSYS
};

static void uart_tx_raw(volatile uint8_t __far *port, uint8_t c)
{
    while ((port[REG_LSR] & 0x20U) == 0U) {
    }
    port[REG_RHR_THR] = c;
}

static void uart_a_enable_hw_flow(void)
{
    uint8_t saved_lcr;
    if (uart_a_hw_ready) {
        return;
    }
    uart_a_hw_ready = 1U;
    saved_lcr = uart_a[REG_LCR];
    /* Enable 64-byte FIFOs */
    uart_a[REG_FCR_ISR] = 0x01U;
    /* Program EFR (Auto-CTS + Auto-RTS + Enhanced) at LCR = 0xBF */
    uart_a[REG_LCR] = 0xBFU;
    uart_a[REG_FCR_ISR] = (uint8_t)(EFR_AUTO_CTS | EFR_AUTO_RTS | EFR_ENH_ENA);
    /* Restore LCR and enable MCR_TCR_TLR + RTS + DTR; set TCR halt=48, resume=16 */
    uart_a[REG_LCR] = saved_lcr & 0x7FU;
    uart_a[REG_MCR] = (uint8_t)(MCR_TCR_TLR | MCR_RTS | MCR_DTR);
    uart_a[6U] = 0x4CU;
    uart_a[REG_MCR] = (uint8_t)(MCR_RTS | MCR_DTR);
}

static void uart_a_set_rts(bool assert_rts)
{
    uint8_t mcr = uart_a[REG_MCR];
    if (assert_rts) {
        uart_a[REG_MCR] = (uint8_t)(mcr | MCR_RTS);
    } else {
        uart_a[REG_MCR] = (uint8_t)(mcr & (uint8_t)~MCR_RTS);
    }
}

void kputchar(uint8_t c)
{
    if (c == '\n')
        uart_tx_raw(uart_a, '\r');
    uart_tx_raw(uart_a, c);
}

ttyready_t tty_writeready(uint8_t minor)
{
    volatile uint8_t __far *port = (minor == 2U) ? uart_b : uart_a;
    if (port[REG_LSR] & 0x20U)
        return TTY_READY_NOW;
    return TTY_READY_SOON;
}

void tty_putc(uint8_t minor, unsigned char c)
{
    volatile uint8_t __far *port = (minor == 2U) ? uart_b : uart_a;
    uart_tx_raw(port, c);
}

void tty_setup(uint8_t minor, uint8_t flags)
{
    (void)flags;
    if (minor == 1U) {
        uart_a_enable_hw_flow();
    }
}

void tty_sleeping(uint8_t minor)
{
    (void)minor;
}

int tty_carrier(uint8_t minor)
{
    (void)minor;
    return 1;
}

void tty_data_consumed(uint8_t minor)
{
    if (minor == 1U && ttyinq[1U].q_count < TTY1_RX_LO) {
        uart_a_set_rts(true);
        tty_poll();
    }
}

void tty_poll(void)
{
    uart_a_enable_hw_flow();
    while (uart_a[REG_LSR] & 0x01U) {
        if (ttyinq[1U].q_count >= TTY1_RX_HI) {
            uart_a_set_rts(false);
            break;
        }
        uint8_t ch = uart_a[REG_RHR_THR];
        tty_inproc(1U, ch);
    }
    /* DUART Channel B ($A908) is wired to the SC18IM704 I2C bridge (DS3231M RTC) */
}
