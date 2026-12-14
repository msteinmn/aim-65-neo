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

static volatile uint8_t __far * const uart_a = (volatile uint8_t __far *)UART_A_BASE;
static volatile uint8_t __far * const uart_b = (volatile uint8_t __far *)UART_B_BASE;

static unsigned char tbuf1[TTYSIZ];
static unsigned char tbuf2[TTYSIZ];

struct s_queue ttyinq[NUM_DEV_TTY + 1] = {
    { NULL,  NULL,  NULL,  0,      0, 0 },
    { tbuf1, tbuf1, tbuf1, TTYSIZ, 0, TTYSIZ / 2 },
    { tbuf2, tbuf2, tbuf2, TTYSIZ, 0, TTYSIZ / 2 }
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
    (void)minor;
    (void)flags;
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
    (void)minor;
}

void tty_poll(void)
{
    while (uart_a[REG_LSR] & 0x01U) {
        uint8_t ch = uart_a[REG_RHR_THR];
        tty_inproc(1U, ch);
    }
    while (uart_b[REG_LSR] & 0x01U) {
        uint8_t ch = uart_b[REG_RHR_THR];
        tty_inproc(2U, ch);
    }
}
