#include <kernel.h>
#include <kdata.h>
#include <printf.h>
#include <stdbool.h>
#include <devtty.h>
#include <device.h>
#include <tty.h>

#define UART_A_BASE 0x00A900UL

#define REG_RHR_THR 0U
#define REG_FCR_ISR 2U
#define REG_LCR     3U
#define REG_MCR     4U
#define REG_LSR     5U

#define EFR_ENH_ENA   0x10U
#define EFR_AUTO_RTS  0x40U
#define EFR_AUTO_CTS  0x80U

#define MCR_DTR       0x01U
#define MCR_RTS       0x02U
#define MCR_TCR_TLR   0x40U

/* Bank 0 reclaimed SRAM ($A100-$A7FF = 1,792 B; inactive while FUZIX runs):
   $A100..$A4FF : four 256-byte RX rings (tbuf1..tbuf4)
   $A500..$A7FF : NEO-MUX v1 TX/RX state & COBS scratch buffers (~616 B) */
#define TTY_SIZ       256U
#define TTY_RX_HI     (TTY_SIZ - 16U)
#define TTY_RX_LO     (TTY_SIZ - 64U)

#define TBUF1_PTR     ((unsigned char *)0xA100U)
#define TBUF2_PTR     ((unsigned char *)0xA200U)
#define TBUF3_PTR     ((unsigned char *)0xA300U)
#define TBUF4_PTR     ((unsigned char *)0xA400U)
#define MUX_SRAM_ADDR 0xA500U

/* NEO-MUX v1 protocol constants (Zero-CRC COBS + 0x00 delimiter) */
#define MUX_VER_MASK  0xC0U
#define MUX_VER_1     0x40U
#define MUX_TYPE_MASK 0x3FU

#define MUX_HELLO     0x01U
#define MUX_DATA      0x02U
#define MUX_CREDIT    0x03U
#define MUX_OPEN      0x04U
#define MUX_CLOSE     0x05U
#define MUX_RESIZE    0x06U
#define MUX_BREAK     0x07U
#define MUX_PING      0x08U
#define MUX_PONG      0x09U
#define MUX_BYE       0x0AU

#define MUX_MTU            64U
#define MUX_MAX_FRAME      (2U + MUX_MTU)
#define MUX_MAX_COBS       (MUX_MAX_FRAME + 2U)
#define MUX_CREDIT_THRESH  32U

struct neo_mux_sram {
    uint8_t  chan_open[NUM_DEV_TTY + 1];
    uint16_t rx_unacked[NUM_DEV_TTY + 1];
    uint8_t  tx_len[NUM_DEV_TTY + 1];
    uint8_t  tx_rr;
    uint8_t  rx_len;
    uint8_t  rx_in_frame;
    uint8_t  tx_buf[NUM_DEV_TTY + 1][MUX_MTU];
    uint8_t  rx_cobs[MUX_MAX_COBS];
    uint8_t  rx_dec[MUX_MAX_FRAME];
    uint8_t  tx_raw[MUX_MAX_FRAME];
    uint8_t  tx_cobs[MUX_MAX_COBS];
};

#define M ((struct neo_mux_sram *)MUX_SRAM_ADDR)

static volatile uint8_t __far * const uart_a = (volatile uint8_t __far *)UART_A_BASE;

/* Only these 2 flags live in crt0-zeroed zdata so early kputchar() is safe */
static uint8_t uart_a_hw_ready;
static uint8_t mux_active;

struct s_queue ttyinq[NUM_DEV_TTY + 1] = {
    { NULL,      NULL,      NULL,      0,       0, 0 },
    { TBUF1_PTR, TBUF1_PTR, TBUF1_PTR, TTY_SIZ, 0, TTY_SIZ / 2 },
    { TBUF2_PTR, TBUF2_PTR, TBUF2_PTR, TTY_SIZ, 0, TTY_SIZ / 2 },
    { TBUF3_PTR, TBUF3_PTR, TBUF3_PTR, TTY_SIZ, 0, TTY_SIZ / 2 },
    { TBUF4_PTR, TBUF4_PTR, TBUF4_PTR, TTY_SIZ, 0, TTY_SIZ / 2 }
};

tcflag_t termios_mask[NUM_DEV_TTY + 1] = {
    0, _CSYS, _CSYS, _CSYS, _CSYS
};

static void uart_tx_raw(uint8_t c)
{
    while ((uart_a[REG_LSR] & 0x20U) == 0U) {
    }
    uart_a[REG_RHR_THR] = c;
}

static void uart_a_enable_hw_flow(void)
{
    uint8_t saved_lcr;
    if (uart_a_hw_ready)
        return;
    uart_a_hw_ready = 1U;
    memset(M, 0, sizeof(struct neo_mux_sram));
    M->chan_open[1] = 1U;
    saved_lcr = uart_a[REG_LCR];
    uart_a[REG_FCR_ISR] = 0x01U;
    uart_a[REG_LCR] = 0xBFU;
    uart_a[REG_FCR_ISR] = (uint8_t)(EFR_AUTO_CTS | EFR_AUTO_RTS | EFR_ENH_ENA);
    uart_a[REG_LCR] = saved_lcr & 0x7FU;
    uart_a[REG_MCR] = (uint8_t)(MCR_TCR_TLR | MCR_RTS | MCR_DTR);
    uart_a[6U] = 0x4CU;
    uart_a[REG_MCR] = (uint8_t)(MCR_RTS | MCR_DTR);
}

static uint8_t cobs_encode(const uint8_t *src, uint8_t len, uint8_t *dst)
{
    uint8_t r = 0U, w = 1U, ci = 0U, code = 1U;
    while (r < len) {
        uint8_t b = src[r++];
        if (b == 0U) {
            dst[ci] = code;
            code = 1U;
            ci = w++;
        } else {
            dst[w++] = b;
            if (++code == 0xFFU) {
                dst[ci] = code;
                code = 1U;
                ci = w++;
            }
        }
    }
    dst[ci] = code;
    return w;
}

static uint8_t cobs_decode(const uint8_t *src, uint8_t len, uint8_t *dst)
{
    uint8_t r = 0U, w = 0U;
    if (len == 0U)
        return 0xFFU;
    while (r < len) {
        uint8_t orig = src[r++];
        uint8_t code = orig;
        if (orig == 0U)
            return 0xFFU;
        while (--code) {
            if (r >= len || w >= MUX_MAX_FRAME)
                return 0xFFU;
            dst[w++] = src[r++];
        }
        if (r < len && orig != 0xFFU) {
            if (w >= MUX_MAX_FRAME)
                return 0xFFU;
            dst[w++] = 0U;
        }
    }
    return w;
}

static void mux_send_frame(uint8_t type, uint8_t chan, const uint8_t *pl, uint8_t plen)
{
    struct neo_mux_sram *m = M;
    uint8_t i, elen;
    if (plen > MUX_MTU)
        plen = MUX_MTU;
    m->tx_raw[0] = (uint8_t)(MUX_VER_1 | (type & MUX_TYPE_MASK));
    m->tx_raw[1] = chan;
    if (plen)
        memcpy(&m->tx_raw[2], pl, plen);
    elen = cobs_encode(m->tx_raw, (uint8_t)(2U + plen), m->tx_cobs);
    for (i = 0U; i < elen; i++)
        uart_tx_raw(m->tx_cobs[i]);
    uart_tx_raw(0x00U);
}

static void mux_flush_chan(uint8_t chan)
{
    struct neo_mux_sram *m = M;
    uint8_t len = m->tx_len[chan];
    if (!len)
        return;
    m->tx_len[chan] = 0U;
    mux_send_frame(MUX_DATA, chan, m->tx_buf[chan], len);
}

static void mux_send_credit(uint8_t chan)
{
    struct neo_mux_sram *m = M;
    uint16_t n;
    uint8_t p[2];
    if (!mux_active || chan < 1U || chan > NUM_DEV_TTY)
        return;
    n = m->rx_unacked[chan];
    if (!n || (n < MUX_CREDIT_THRESH && ttyinq[chan].q_count != 0))
        return;
    m->rx_unacked[chan] = 0U;
    p[0] = (uint8_t)n;
    p[1] = (uint8_t)(n >> 8);
    mux_send_frame(MUX_CREDIT, chan, p, 2U);
}

static void mux_handle_frame(uint8_t dlen)
{
    struct neo_mux_sram *m = M;
    uint8_t vt, type, chan, plen, i;
    const uint8_t *pl;

    if (dlen < 2U)
        return;
    vt = m->rx_dec[0];
    if ((vt & MUX_VER_MASK) != MUX_VER_1)
        return;
    type = (uint8_t)(vt & MUX_TYPE_MASK);
    chan = m->rx_dec[1];
    if (chan > NUM_DEV_TTY)
        return;
    pl = &m->rx_dec[2];
    plen = (uint8_t)(dlen - 2U);

    if (type == MUX_HELLO) {
        static const uint8_t ack[6] = { 'N', 'M', 1U, NUM_DEV_TTY, MUX_MTU, 0U };
        if (chan != 0U || plen < 3U || pl[0] != 'N' || pl[1] != 'M' || pl[2] != 1U)
            return;
        mux_active = 1U;
        m->chan_open[1] = 1U;
        memset(m->tx_len, 0, sizeof(m->tx_len));
        memset(m->rx_unacked, 0, sizeof(m->rx_unacked));
        uart_tx_raw(0x00U);
        mux_send_frame(MUX_HELLO, 0U, ack, 6U);
        return;
    }

    if (!mux_active)
        return;

    if (type == MUX_DATA && chan >= 1U) {
        for (i = 0U; i < plen; i++) {
            tty_inproc(chan, pl[i]);
            m->rx_unacked[chan]++;
        }
        mux_send_credit(chan);
    } else if (type == MUX_OPEN && chan >= 1U) {
        if (plen >= 2U) {
            ttydata[chan].winsize.ws_col = pl[0];
            ttydata[chan].winsize.ws_row = pl[1];
        }
        m->rx_unacked[chan] = 0U;
        m->chan_open[chan] = 1U;
        tty_carrier_raise(chan);
        if (ttydata[chan].pgrp)
            sgrpsig(ttydata[chan].pgrp, SIGWINCH);
    } else if (type == MUX_CLOSE && chan >= 1U) {
        m->chan_open[chan] = 0U;
        m->tx_len[chan] = 0U;
        m->rx_unacked[chan] = 0U;
        tty_hangup(chan);
    } else if (type == MUX_RESIZE && chan >= 1U && plen >= 2U) {
        ttydata[chan].winsize.ws_col = pl[0];
        ttydata[chan].winsize.ws_row = pl[1];
        if (ttydata[chan].pgrp)
            sgrpsig(ttydata[chan].pgrp, SIGWINCH);
    } else if (type == MUX_BREAK && chan >= 1U) {
        if (ttydata[chan].pgrp)
            sgrpsig(ttydata[chan].pgrp, SIGINT);
    } else if (type == MUX_PING && chan == 0U && plen >= 2U) {
        mux_send_frame(MUX_PONG, 0U, pl, 2U);
    } else if (type == MUX_BYE && chan == 0U) {
        for (i = 0U; i <= NUM_DEV_TTY; i++)
            mux_flush_chan(i);
        mux_active = 0U;
        m->rx_in_frame = 0U;
        m->rx_len = 0U;
        m->chan_open[1] = 1U;
        for (i = 2U; i <= NUM_DEV_TTY; i++) {
            if (m->chan_open[i]) {
                m->chan_open[i] = 0U;
                tty_carrier_drop(i);
            }
        }
    }
}

void tty_mux_bye(void)
{
    uint8_t c;
    if (!mux_active)
        return;
    for (c = 0U; c <= NUM_DEV_TTY; c++)
        mux_flush_chan(c);
    mux_send_frame(MUX_BYE, 0U, NULL, 0U);
    while ((uart_a[REG_LSR] & 0x40U) == 0U) {
    }
    mux_active = 0U;
}

static void mux_queue_tx(uint8_t chan, uint8_t c, bool flush_on_cr)
{
    struct neo_mux_sram *m = M;
    uint8_t len = m->tx_len[chan];
    if (len >= MUX_MTU) {
        mux_flush_chan(chan);
        len = 0U;
    }
    m->tx_buf[chan][len++] = c;
    m->tx_len[chan] = len;
    if (c == '\n' || (flush_on_cr && c == '\r') || len >= MUX_MTU)
        mux_flush_chan(chan);
}

void kputchar(uint8_t c)
{
    if (!mux_active) {
        if (c == '\n')
            uart_tx_raw('\r');
        uart_tx_raw(c);
        return;
    }
    if (c == '\n')
        mux_queue_tx(0U, '\r', false);
    mux_queue_tx(0U, c, false);
}

ttyready_t tty_writeready(uint8_t minor)
{
    if (!mux_active) {
        if (minor != 1U || (uart_a[REG_LSR] & 0x20U))
            return TTY_READY_NOW;
        return TTY_READY_SOON;
    }
    if (minor <= NUM_DEV_TTY && M->tx_len[minor] >= MUX_MTU)
        mux_flush_chan(minor);
    return TTY_READY_NOW;
}

void tty_putc(uint8_t minor, unsigned char c)
{
    if (minor < 1U || minor > NUM_DEV_TTY)
        return;
    if (!mux_active) {
        if (minor == 1U)
            uart_tx_raw(c);
        return;
    }
    mux_queue_tx(minor, c, true);
}

void tty_setup(uint8_t minor, uint8_t flags)
{
    (void)flags;
    uart_a_enable_hw_flow();
    if (minor >= 2U && minor <= NUM_DEV_TTY && ttydata[minor].users == 0U) {
        ttydata[minor].termios.c_cflag =
            (ttydata[minor].termios.c_cflag & (tcflag_t)~CLOCAL) | HUPCL;
    }
}

void tty_sleeping(uint8_t minor)
{
    (void)minor;
}

int tty_carrier(uint8_t minor)
{
    uart_a_enable_hw_flow();
    if (minor == 1U)
        return mux_active ? (int)M->chan_open[1] : 1;
    if (minor >= 2U && minor <= NUM_DEV_TTY)
        return (int)M->chan_open[minor];
    return 0;
}

void tty_data_consumed(uint8_t minor)
{
    if (minor < 1U || minor > NUM_DEV_TTY)
        return;
    if (mux_active) {
        mux_send_credit(minor);
        return;
    }
    if (minor == 1U && ttyinq[1U].q_count < TTY_RX_LO) {
        uart_a[REG_MCR] = (uint8_t)(uart_a[REG_MCR] | MCR_RTS);
        tty_poll();
    }
}

void tty_poll(void)
{
    struct neo_mux_sram *m;
    uart_a_enable_hw_flow();
    m = M;

    while (uart_a[REG_LSR] & 0x01U) {
        uint8_t ch;
        if (!mux_active && ttyinq[1U].q_count >= TTY_RX_HI) {
            uart_a[REG_MCR] = (uint8_t)(uart_a[REG_MCR] & (uint8_t)~MCR_RTS);
            break;
        }
        ch = uart_a[REG_RHR_THR];

        if (!mux_active) {
            if (ch == 0x00U) {
                if (m->rx_in_frame && m->rx_len > 0U) {
                    uint8_t dlen = cobs_decode(m->rx_cobs, m->rx_len, m->rx_dec);
                    m->rx_len = 0U;
                    if (dlen != 0xFFU)
                        mux_handle_frame(dlen);
                    if (mux_active) {
                        m->rx_in_frame = 0U;
                        continue;
                    }
                }
                m->rx_in_frame = 1U;
                m->rx_len = 0U;
                continue;
            }
            if (m->rx_in_frame) {
                if (ch == '\r' || ch == '\n' || m->rx_len >= 16U) {
                    m->rx_in_frame = 0U;
                    m->rx_len = 0U;
                    tty_inproc(1U, ch);
                } else {
                    m->rx_cobs[m->rx_len++] = ch;
                }
                continue;
            }
            tty_inproc(1U, ch);
        } else {
            if (ch == 0x00U) {
                if (m->rx_len > 0U && m->rx_len <= MUX_MAX_COBS) {
                    uint8_t dlen = cobs_decode(m->rx_cobs, m->rx_len, m->rx_dec);
                    if (dlen != 0xFFU)
                        mux_handle_frame(dlen);
                }
                m->rx_len = 0U;
            } else if (m->rx_len < MUX_MAX_COBS) {
                m->rx_cobs[m->rx_len++] = ch;
            } else {
                m->rx_len = 0xFFU;
            }
        }
    }

    if (mux_active) {
        uint8_t c;
        for (c = 0U; c <= NUM_DEV_TTY; c++) {
            uint8_t ch = m->tx_rr;
            if (++m->tx_rr > NUM_DEV_TTY)
                m->tx_rr = 0U;
            if (m->tx_len[ch] > 0U) {
                mux_flush_chan(ch);
                break;
            }
        }
        for (c = 1U; c <= NUM_DEV_TTY; c++)
            mux_send_credit(c);
    }
}
