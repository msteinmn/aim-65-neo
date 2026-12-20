#include <kernel.h>
#include <kdata.h>
#include <printf.h>
#include "devsock.h"

extern void neo_mux_net_tx(uint8_t op, uint8_t slot, uint8_t arg0, uint8_t arg1,
                           const uint8_t *pl, uint8_t plen);
extern void neo_mux_net_poll_once(void);

struct neo_sock_slot {
    uint8_t  in_use;
    uint8_t  type;
    uint8_t  reply_pending;
    uint8_t  reply_op;
    uint8_t  reply_err;
    uint8_t  eof;
    uint8_t  accept_ready;
    uint16_t rx_head;
    uint16_t rx_tail;
    uint16_t rx_credit_unacked;
    uint8_t  reply_len;
    uint8_t  reply_buf[16];
    uint8_t  rx_buf[NEO_SOCK_RX_SIZE];
};

static struct neo_sock_slot sock_tab[NEO_SOCK_SLOTS];
static uint16_t mux_net_tx_credit = 256U;

static uint16_t sock_rx_used(const struct neo_sock_slot *s)
{
    return (uint16_t)((s->rx_head - s->rx_tail) & (NEO_SOCK_RX_SIZE - 1U));
}

static void sock_rx_push(struct neo_sock_slot *s, const uint8_t *src, uint8_t len)
{
    uint8_t i;
    for (i = 0U; i < len; i++) {
        uint16_t nxt = (uint16_t)((s->rx_head + 1U) & (NEO_SOCK_RX_SIZE - 1U));
        if (nxt == s->rx_tail)
            break;
        s->rx_buf[s->rx_head] = src[i];
        s->rx_head = nxt;
    }
}

static uint16_t sock_rx_pop(struct neo_sock_slot *s, uint8_t *dst, uint16_t max_len)
{
    uint16_t n = 0U;
    while (n < max_len && s->rx_tail != s->rx_head) {
        dst[n++] = s->rx_buf[s->rx_tail];
        s->rx_tail = (uint16_t)((s->rx_tail + 1U) & (NEO_SOCK_RX_SIZE - 1U));
    }
    return n;
}

static int sock_rpc_wait(uint8_t slot, uint8_t op, uint16_t timeout_ticks)
{
    struct neo_sock_slot *s = &sock_tab[slot];
    uint16_t start = ticks.h.low;
    irqflags_t irq;

    while (s->reply_pending) {
        irq = di();
        neo_mux_net_poll_once();
        if (!s->reply_pending) {
            irqrestore(irq);
            break;
        }
        if (timeout_ticks && (uint16_t)(ticks.h.low - start) >= timeout_ticks) {
            s->reply_pending = 0U;
            irqrestore(irq);
            udata.u_error = ETIMEDOUT;
            return -1;
        }
        if (psleep_flags(&s->reply_pending, 0U)) {
            s->reply_pending = 0U;
            irqrestore(irq);
            udata.u_error = EINTR;
            return -1;
        }
        irqrestore(irq);
    }
    if (s->reply_op == op && s->reply_err != 0U) {
        udata.u_error = s->reply_err;
        return -1;
    }
    return 0;
}

void neo_mux_net_credit(uint16_t add_bytes)
{
    mux_net_tx_credit += add_bytes;
    if (mux_net_tx_credit > 4096U)
        mux_net_tx_credit = 4096U;
    wakeup(&mux_net_tx_credit);
}

void neo_mux_net_rx(uint8_t type, uint8_t slot, uint8_t arg0, uint8_t arg1,
                    const uint8_t *pl, uint8_t plen)
{
    struct neo_sock_slot *s;

    if (type == NET_EV_CREDIT && plen >= 2U) {
        uint16_t add_b = (uint16_t)pl[0] | ((uint16_t)pl[1] << 8);
        neo_mux_net_credit(add_b);
        return;
    }

    if (slot >= NEO_SOCK_SLOTS)
        return;
    s = &sock_tab[slot];

    if (type == NET_EV_REPLY) {
        s->reply_op = arg0;
        s->reply_err = arg1;
        s->reply_len = (plen > sizeof(s->reply_buf)) ? (uint8_t)sizeof(s->reply_buf) : plen;
        if (s->reply_len)
            memcpy(s->reply_buf, pl, s->reply_len);
        s->reply_pending = 0U;
        wakeup(&s->reply_pending);
    } else if (type == NET_EV_DATA || type == NET_EV_DGRAM) {
        if (plen)
            sock_rx_push(s, pl, plen);
        wakeup(&s->rx_head);
    } else if (type == NET_EV_EOF) {
        s->eof = 1U;
        if (arg0)
            s->reply_err = arg0;
        wakeup(&s->rx_head);
    } else if (type == NET_EV_ACCEPT_RDY) {
        s->accept_ready = 1U;
        wakeup(&s->accept_ready);
    }
}

int sock_open(uint_fast8_t minor, uint16_t flag)
{
    struct neo_sock_slot *s;
    (void)flag;
    if (minor >= NEO_SOCK_SLOTS) {
        udata.u_error = ENXIO;
        return -1;
    }
    s = &sock_tab[minor];
    if (s->in_use) {
        udata.u_error = EBUSY;
        return -1;
    }
    memset(s, 0, sizeof(*s));
    s->in_use = 1U;
    return 0;
}

int sock_close(uint_fast8_t minor)
{
    struct neo_sock_slot *s;
    if (minor >= NEO_SOCK_SLOTS)
        return -1;
    s = &sock_tab[minor];
    if (!s->in_use)
        return 0;
    neo_mux_net_tx(NET_OP_CLOSE, (uint8_t)minor, 0U, 0U, NULL, 0U);
    s->in_use = 0U;
    s->reply_pending = 0U;
    wakeup(&s->rx_head);
    wakeup(&s->reply_pending);
    wakeup(&s->accept_ready);
    return 0;
}

int sock_read(uint_fast8_t minor, uint_fast8_t rawflag, uint_fast8_t flag)
{
    struct neo_sock_slot *s;
    uint8_t kbuf[NEO_SOCK_MAX_CHUNK];
    uint16_t total = 0U;
    (void)rawflag;
    (void)flag;

    if (minor >= NEO_SOCK_SLOTS || !sock_tab[minor].in_use) {
        udata.u_error = EBADF;
        return -1;
    }
    s = &sock_tab[minor];

    while (total == 0U) {
        uint16_t chunk, got;
        irqflags_t irq = di();
        if (sock_rx_used(s) == 0U) {
            if (s->eof) {
                irqrestore(irq);
                break;
            }
            neo_mux_net_poll_once();
            if (sock_rx_used(s) == 0U) {
                if (s->eof) {
                    irqrestore(irq);
                    break;
                }
                if (psleep_flags(&s->rx_head, 0U)) {
                    irqrestore(irq);
                    udata.u_error = EINTR;
                    return -1;
                }
            }
        }
        irqrestore(irq);
        chunk = udata.u_count - total;
        if (chunk > sizeof(kbuf))
            chunk = sizeof(kbuf);
        got = sock_rx_pop(s, kbuf, chunk);
        if (!got)
            continue;
        if (uput(kbuf, udata.u_base, got)) {
            udata.u_error = EFAULT;
            return -1;
        }
        udata.u_base += got;
        total += got;
        s->rx_credit_unacked += got;
        if (s->rx_credit_unacked >= 64U) {
            uint8_t cb[2];
            cb[0] = (uint8_t)(s->rx_credit_unacked & 0xFFU);
            cb[1] = (uint8_t)(s->rx_credit_unacked >> 8);
            neo_mux_net_tx(NET_OP_CREDIT, (uint8_t)minor, 0U, 0U, cb, 2U);
            s->rx_credit_unacked = 0U;
        }
        if (sock_rx_used(s) == 0U || total >= udata.u_count)
            break;
    }
    return (int)total;
}

int sock_write(uint_fast8_t minor, uint_fast8_t rawflag, uint_fast8_t flag)
{
    uint8_t kbuf[NEO_SOCK_MAX_CHUNK];
    uint16_t total = 0U;
    (void)rawflag;
    (void)flag;

    if (minor >= NEO_SOCK_SLOTS || !sock_tab[minor].in_use) {
        udata.u_error = EBADF;
        return -1;
    }

    while (total < udata.u_count) {
        uint16_t chunk = udata.u_count - total;
        if (chunk > NEO_SOCK_MAX_CHUNK)
            chunk = NEO_SOCK_MAX_CHUNK;
        while (mux_net_tx_credit < chunk) {
            irqflags_t irq = di();
            neo_mux_net_poll_once();
            if (mux_net_tx_credit >= chunk) {
                irqrestore(irq);
                break;
            }
            if (psleep_flags(&mux_net_tx_credit, 0U)) {
                irqrestore(irq);
                udata.u_error = EINTR;
                return -1;
            }
            irqrestore(irq);
        }
        if (uget(udata.u_base, kbuf, chunk)) {
            udata.u_error = EFAULT;
            return -1;
        }
        mux_net_tx_credit -= chunk;
        neo_mux_net_tx(NET_OP_SEND, (uint8_t)minor, 0U, 0U, kbuf, (uint8_t)chunk);
        udata.u_base += chunk;
        total += chunk;
    }
    return (int)total;
}

int sock_ioctl(uint_fast8_t minor, uarg_t request, char *data)
{
    struct neo_sock_slot *s;
    uint8_t buf[60];
    uint8_t dlen;

    if (minor >= NEO_SOCK_SLOTS || !sock_tab[minor].in_use) {
        udata.u_error = EBADF;
        return -1;
    }
    s = &sock_tab[minor];

    switch (request) {
    case SOCK_IOC_OPEN:
        if (uget(data, buf, 2U)) { udata.u_error = EFAULT; return -1; }
        s->type = buf[0];
        s->reply_pending = 1U;
        neo_mux_net_tx(NET_OP_OPEN, (uint8_t)minor, buf[0], buf[1], NULL, 0U);
        return sock_rpc_wait((uint8_t)minor, NET_OP_OPEN, 500U);

    case SOCK_IOC_CONNECT:
        if (uget(data, buf, 6U)) { udata.u_error = EFAULT; return -1; }
        s->reply_pending = 1U;
        neo_mux_net_tx(NET_OP_CONNECT, (uint8_t)minor, 0U, 0U, buf, 6U);
        return sock_rpc_wait((uint8_t)minor, NET_OP_CONNECT, 1500U);

    case SOCK_IOC_TLS_CONN:
        if (uget(data, buf, 7U)) { udata.u_error = EFAULT; return -1; }
        dlen = buf[6];
        if (dlen > 53U) dlen = 53U;
        if (dlen && uget(data + 7, buf + 7, dlen)) { udata.u_error = EFAULT; return -1; }
        s->reply_pending = 1U;
        neo_mux_net_tx(NET_OP_TLS_CONNECT, (uint8_t)minor, 0U, 0U, buf, (uint8_t)(7U + dlen));
        return sock_rpc_wait((uint8_t)minor, NET_OP_TLS_CONNECT, 2000U);

    case SOCK_IOC_BIND:
        if (uget(data, buf, 6U)) { udata.u_error = EFAULT; return -1; }
        s->reply_pending = 1U;
        neo_mux_net_tx(NET_OP_BIND, (uint8_t)minor, 0U, 0U, buf, 6U);
        return sock_rpc_wait((uint8_t)minor, NET_OP_BIND, 500U);

    case SOCK_IOC_LISTEN:
        if (uget(data, buf, 1U)) { udata.u_error = EFAULT; return -1; }
        s->reply_pending = 1U;
        neo_mux_net_tx(NET_OP_LISTEN, (uint8_t)minor, buf[0], 0U, NULL, 0U);
        return sock_rpc_wait((uint8_t)minor, NET_OP_LISTEN, 500U);

    case SOCK_IOC_ACCEPT:
        if (uget(data, buf, 1U)) { udata.u_error = EFAULT; return -1; }
        while (!s->accept_ready) {
            irqflags_t irq = di();
            neo_mux_net_poll_once();
            if (s->accept_ready) {
                irqrestore(irq);
                break;
            }
            if (psleep_flags(&s->accept_ready, 0U)) {
                irqrestore(irq);
                udata.u_error = EINTR;
                return -1;
            }
            irqrestore(irq);
        }
        s->accept_ready = 0U;
        s->reply_pending = 1U;
        neo_mux_net_tx(NET_OP_ACCEPT, (uint8_t)minor, buf[0], 0U, NULL, 0U);
        if (sock_rpc_wait((uint8_t)minor, NET_OP_ACCEPT, 1500U) < 0)
            return -1;
        if (s->reply_len && uput(s->reply_buf, data, s->reply_len)) {
            udata.u_error = EFAULT;
            return -1;
        }
        return (int)s->reply_len;

    case SOCK_IOC_SENDTO:
        if (uget(data, buf, 7U)) { udata.u_error = EFAULT; return -1; }
        dlen = buf[6];
        if (dlen > 53U) dlen = 53U;
        if (dlen && uget(data + 7, buf + 7, dlen)) { udata.u_error = EFAULT; return -1; }
        neo_mux_net_tx(NET_OP_SENDTO, (uint8_t)minor, 0U, 0U, buf, (uint8_t)(7U + dlen));
        return (int)dlen;

    case SOCK_IOC_RESOLVE:
        for (dlen = 0U; dlen < 59U; dlen++) {
            int16_t c = ugetc(data + dlen);
            if (c < 0) { udata.u_error = EFAULT; return -1; }
            buf[dlen] = (uint8_t)c;
            if (c == 0)
                break;
        }
        buf[dlen] = 0U;
        s->reply_pending = 1U;
        neo_mux_net_tx(NET_OP_RESOLVE, (uint8_t)minor, 0U, 0U, buf, (uint8_t)(dlen + 1U));
        if (sock_rpc_wait((uint8_t)minor, NET_OP_RESOLVE, 1500U) < 0)
            return -1;
        if (s->reply_len < 4U) {
            udata.u_error = EHOSTUNREACH;
            return -1;
        }
        if (uput(s->reply_buf, data, 4U)) {
            udata.u_error = EFAULT;
            return -1;
        }
        return 0;

    default:
        udata.u_error = EINVAL;
        return -1;
    }
}
