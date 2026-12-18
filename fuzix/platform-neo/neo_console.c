#include <kernel.h>
#include <kdata.h>
#include <stdbool.h>
#include <tty.h>
#include <devtty.h>

/* CH9350L hardware register ($00:A080, level-sensitive IRQ4B until $FF) */
#define KBD_READ_REG   (*(volatile uint8_t *)0xA080U)

/* Monitor DISP_EN flag ($00:A4EE, preserved across SD-DOS <-> FUZIX) */
#define MON_DISP_EN    (*(volatile uint8_t *)0xA4EEU)

/* DUART Channel B ($00:A908..$00:A90D) -> SC18IM704 I2C bridge */
#define NEO_UARTB_THR  (*(volatile uint8_t *)0xA908U)
#define NEO_UARTB_FCR  (*(volatile uint8_t *)0xA90AU)
#define NEO_UARTB_LCR  (*(volatile uint8_t *)0xA90BU)
#define NEO_UARTB_LSR  (*(volatile uint8_t *)0xA90DU)

#define RP2040_ADDR_W  0x84U
#define SC18_REG_STAT  0x0AU
#define SC18_STAT_OK   0xF0U

#define LCD_BURST_MAX  32U
#define LCD_BUF_SIZE   48U

/* Exact byte-for-byte match with Monitor AIM-65-KBD.s ($00:A500..$00:A61B) */
struct neo_kbd_sram {
    uint8_t raw_buf[256];     /* $A500..$A5FF: raw CH9350 RX ring */
    uint8_t raw_head;         /* $A600: write index (ISR / SEI drain) */
    uint8_t raw_tail;         /* $A601: read index (parser) */
    uint8_t mods;             /* $A602: active HID modifier mask */
    uint8_t flags;            /* $A603: bit0=CapsLock, bits3..1=frame state */
    uint8_t pkt_len;          /* $A604: expected payload length */
    uint8_t pkt_idx;          /* $A605: current index in frame */
    uint8_t dev_kind;         /* $A606: State 0/1 device kind byte */
    uint8_t q_len;            /* $A607: queued ASCII/VT100 bytes (0..4) */
    uint8_t prev_keys[6];     /* $A608..$A60D: previous HID key slots */
    uint8_t ascii_q[4];       /* $A60E..$A611: pending multi-byte sequence */
    uint8_t report_buf[8];    /* $A612..$A619: active 8-byte HID report */
    uint8_t temp;             /* $A61A: Monitor private scratch */
    uint8_t p_tmp;            /* $A61B: Monitor private scratch */
};

#define KBD  ((volatile struct neo_kbd_sram *)0xA500U)
#define KBDP ((struct neo_kbd_sram *)0xA500U)

static const uint8_t kbd_sym_hid[22] = {
    0x1EU, 0x1FU, 0x20U, 0x21U, 0x22U, 0x23U, 0x24U, 0x25U, 0x26U, 0x27U,
    0x2DU, 0x2EU, 0x2FU, 0x30U, 0x31U, 0x33U, 0x34U, 0x35U, 0x36U, 0x37U,
    0x38U, 0x00U
};
static const uint8_t kbd_sym_un[21] = {
    '1','2','3','4','5','6','7','8','9','0',
    '-','=','[',']','\\',';','\'','`',',','.','/'
};
static const uint8_t kbd_sym_sh[21] = {
    '!','@','#','$','%','^','&','*','(',')',
    '_','+','{','}','|',':','"','~','<','>','?'
};

uint8_t neo_disp_present;
uint8_t neo_tty5_active;
uint8_t neo_kbd_present;

/* 1024-byte Bank 0 CH9350 RX ring (shared with lowlevel.s fast-path ISR) */
#define KBD_RX_MASK 0x03FFU
uint8_t neo_kbd_rx_buf[1024];
volatile uint16_t neo_kbd_rx_head;
volatile uint16_t neo_kbd_rx_tail;

static uint8_t lcd_tx_buf[LCD_BUF_SIZE];
static uint8_t lcd_tx_len;

/* -------------------------------------------------------------------------
 * Bounded UART Channel B helpers (called under di() for SC18IM704 atomicity)
 * ------------------------------------------------------------------------- */
static void lcd_uartb_wait_thre(void)
{
    uint16_t lim = 30000U;
    while (((NEO_UARTB_LSR & 0x20U) == 0U) && --lim) {
    }
}

static void lcd_uartb_tx(uint8_t b)
{
    lcd_uartb_wait_thre();
    NEO_UARTB_THR = b;
}

static uint8_t lcd_uartb_rx(uint8_t *out)
{
    uint16_t lim = 40000U;
    while (((NEO_UARTB_LSR & 0x01U) == 0U) && --lim) {
    }
    if (lim == 0U)
        return 0U;
    *out = NEO_UARTB_THR;
    return 1U;
}

static void neo_lcd_flush_locked(void)
{
    uint8_t i, n;
    if (!neo_disp_present || lcd_tx_len == 0U)
        return;

    NEO_UARTB_LCR = 0x03U; /* Ensure DLAB=0, 8N1 */
    i = 0U;
    while (i < lcd_tx_len) {
        n = (uint8_t)(lcd_tx_len - i);
        if (n > LCD_BURST_MAX)
            n = LCD_BURST_MAX;
        /* Wait once for empty 64-byte TX FIFO, then burst <=20 bytes atomically */
        lcd_uartb_wait_thre();
        NEO_UARTB_THR = 'S';
        NEO_UARTB_THR = RP2040_ADDR_W;
        NEO_UARTB_THR = n;
        while (n--) {
            NEO_UARTB_THR = lcd_tx_buf[i++];
            neo_kbd_poll_fast();
        }
        NEO_UARTB_THR = 'P';
        neo_kbd_poll_fast();
    }
    lcd_tx_len = 0U;
}

void neo_lcd_flush(void)
{
    irqflags_t irq;
    if (!neo_disp_present || lcd_tx_len == 0U)
        return;
    irq = di();
    neo_lcd_flush_locked();
    irqrestore(irq);
}

void neo_lcd_putc(uint8_t c)
{
    irqflags_t irq;
    if (!neo_disp_present)
        return;
    irq = di();
    if (lcd_tx_len >= LCD_BUF_SIZE)
        neo_lcd_flush_locked();
    lcd_tx_buf[lcd_tx_len++] = c;
    if (lcd_tx_len >= LCD_BURST_MAX || c == '\n' || c == '\r' || c == 0x0CU)
        neo_lcd_flush_locked();
    irqrestore(irq);
}

/* -------------------------------------------------------------------------
 * CH9350L Hardware Drain & HID Frame Parser ($00:A500..$00:A61B)
 * ------------------------------------------------------------------------- */
void neo_kbd_irq_drain(void)
{
    uint8_t lim = 32U;
    if (!neo_kbd_present)
        return;
    while (lim--) {
        irqflags_t ci = __cpu_di();
        uint8_t b = KBD_READ_REG;
        uint16_t head, next;
        if (b == 0xFFU) {
            __cpu_irqrestore(ci);
            break;
        }
        head = neo_kbd_rx_head;
        next = (head + 1U) & KBD_RX_MASK;
        if (next == neo_kbd_rx_tail) {
            __cpu_irqrestore(ci);
            break; /* CPLD IRQ4B cleared; stop until parser frees ring */
        }
        neo_kbd_rx_buf[head] = b;
        neo_kbd_rx_head = next;
        __cpu_irqrestore(ci);
    }
}

static void kbd_enqueue_out(uint8_t c)
{
    uint8_t len = KBD->q_len;
    if (len < 4U) {
        KBD->ascii_q[len] = c;
        KBD->q_len = (uint8_t)(len + 1U);
    }
}

static uint8_t kbd_dequeue_out(uint8_t *out)
{
    uint8_t len = KBD->q_len;
    uint8_t i;
    if (len == 0U)
        return 0U;
    *out = KBD->ascii_q[0];
    for (i = 1U; i < len; i++)
        KBD->ascii_q[i - 1U] = KBD->ascii_q[i];
    KBD->q_len = (uint8_t)(len - 1U);
    return 1U;
}

static void kbd_set_state(uint8_t st_bits)
{
    KBD->flags = (uint8_t)((KBD->flags & 0xF1U) | (st_bits & 0x0EU));
}

static void kbd_hid_to_char(uint8_t code)
{
    uint8_t mods = KBD->mods;
    uint8_t ch = 0U;
    uint8_t i;

    if (code == 0x52U) {
        kbd_enqueue_out(0x1BU); kbd_enqueue_out('['); kbd_enqueue_out('A');
        return;
    }
    if (code == 0x51U) {
        kbd_enqueue_out(0x1BU); kbd_enqueue_out('['); kbd_enqueue_out('B');
        return;
    }
    if (code == 0x4FU) {
        kbd_enqueue_out(0x1BU); kbd_enqueue_out('['); kbd_enqueue_out('C');
        return;
    }
    if (code == 0x50U) {
        kbd_enqueue_out(0x1BU); kbd_enqueue_out('['); kbd_enqueue_out('D');
        return;
    }

    if (code >= 0x04U && code <= 0x1DU) {
        ch = (uint8_t)('a' + (code - 0x04U));
        if (mods & 0x11U) {
            ch &= 0x1FU; /* Ctrl-A..Z -> $01..$1A */
        } else {
            uint8_t sh = (mods & 0x22U) ? 1U : 0U;
            uint8_t caps = (KBD->flags & 0x01U) ? 1U : 0U;
            if (sh ^ caps)
                ch ^= 0x20U;
        }
        kbd_enqueue_out(ch);
        return;
    }

    switch (code) {
    case 0x28U:
    case 0x58U: ch = 0x0DU; break; /* Enter / KP Enter -> CR */
    case 0x29U: ch = 0x1BU; break; /* ESC */
    case 0x2AU: ch = 0x08U; break; /* Backspace */
    case 0x2BU: ch = 0x09U; break; /* TAB */
    case 0x2CU: ch = 0x20U; break; /* Space */
    case 0x4CU: ch = 0x7FU; break; /* Delete */
    default:
        /* Ctrl + [ / \ / ] for ESC / SIGQUIT / GS */
        if (mods & 0x11U) {
            if (code == 0x2FU) { ch = 0x1BU; break; }
            if (code == 0x31U) { ch = 0x1CU; break; }
            if (code == 0x30U) { ch = 0x1DU; break; }
        }
        for (i = 0U; kbd_sym_hid[i] != 0U; i++) {
            if (kbd_sym_hid[i] == code) {
                ch = (mods & 0x22U) ? kbd_sym_sh[i] : kbd_sym_un[i];
                break;
            }
        }
        break;
    }

    if (ch)
        kbd_enqueue_out(ch);
}

static void kbd_process_report(void)
{
    uint8_t i, j, held;

    KBD->mods = KBD->report_buf[0];

    /* Toggle CapsLock (HID 0x39) on rising edge */
    for (i = 2U; i < 8U; i++) {
        if (KBD->report_buf[i] == 0x39U) {
            held = 0U;
            for (j = 0U; j < 6U; j++) {
                if (KBD->prev_keys[j] == 0x39U) {
                    held = 1U;
                    break;
                }
            }
            if (!held)
                KBD->flags ^= 0x01U;
        }
    }

    {
        struct neo_kbd_sram *k = KBDP;
        k->q_len = 0U;
        if ((k->report_buf[2] | k->report_buf[3] | k->report_buf[4] |
             k->report_buf[5] | k->report_buf[6] | k->report_buf[7]) == 0U) {
            k->prev_keys[0] = 0U;
            k->prev_keys[1] = 0U;
            k->prev_keys[2] = 0U;
            k->prev_keys[3] = 0U;
            k->prev_keys[4] = 0U;
            k->prev_keys[5] = 0U;
            return;
        }
        for (i = 2U; i < 8U; i++) {
            uint8_t kc = k->report_buf[i];
            if (kc == 0x00U || kc == 0x01U || kc == 0x39U)
                continue;
            held = 0U;
            for (j = 0U; j < 6U; j++) {
                if (k->prev_keys[j] == kc) {
                    held = 1U;
                    break;
                }
            }
            if (!held)
                kbd_hid_to_char(kc);
        }
        for (i = 0U; i < 6U; i++)
            k->prev_keys[i] = k->report_buf[i + 2U];
    }
}

static void kbd_step_parser(uint8_t b)
{
    struct neo_kbd_sram *k = KBDP;
    uint8_t st = (uint8_t)(k->flags & 0x0EU);
    uint8_t idx;

    if (st == 0x06U) { /* S3: fixed 8-byte report (hot path: 8/11 bytes) */
        idx = k->pkt_idx;
        k->report_buf[idx++] = b;
        k->pkt_idx = idx;
        if (idx >= 8U) {
            kbd_process_report();
            k->flags = (uint8_t)(k->flags & 0xF1U);
        }
    } else if (st == 0x00U) { /* S0: wait 0x57 */
        if (b == 0x57U)
            k->flags = (uint8_t)((k->flags & 0xF1U) | 0x02U);
    } else if (st == 0x02U) { /* S1: wait 0xAB */
        if (b == 0xABU)
            k->flags = (uint8_t)((k->flags & 0xF1U) | 0x04U);
        else if (b != 0x57U)
            k->flags = (uint8_t)(k->flags & 0xF1U);
    } else if (st == 0x04U) { /* S2: opcode */
        if (b == 0x01U) {
            k->pkt_idx = 0U;
            k->pkt_len = 8U;
            k->flags = (uint8_t)((k->flags & 0xF1U) | 0x06U);
        } else if (b == 0x82U) {
            kbd_set_state(0x0EU); /* State 0/1 4-byte heartbeat */
        } else if (b == 0x88U || b == 0x83U) {
            kbd_set_state(0x08U); /* State 0/1 variable HID report */
        } else {
            k->flags = (uint8_t)(k->flags & 0xF1U);
        }
    } else if (st == 0x08U) { /* S4: variable report length */
        KBD->pkt_len = b;
        KBD->pkt_idx = 0U;
        KBD->dev_kind = 0U;
        if (b == 0U) {
            KBD->pkt_len = 2U;
            kbd_set_state(0x0CU);
        } else {
            kbd_set_state(0x0AU);
        }
    } else if (st == 0x0AU) { /* S5: variable report payload */
        idx = KBD->pkt_idx;
        if (idx == 0U)
            KBD->dev_kind = b;
        else if (idx < 9U)
            KBD->report_buf[idx - 1U] = b;
        idx++;
        KBD->pkt_idx = idx;
        if (idx == 9U && ((KBD->dev_kind & 0x30U) == 0x10U))
            kbd_process_report();
        if (idx >= KBD->pkt_len) {
            KBD->pkt_len = 2U;
            KBD->pkt_idx = 0U;
            kbd_set_state(0x0CU);
        }
    } else if (st == 0x0CU) { /* S6: consume Seq + Checksum (2 bytes) */
        idx = (uint8_t)(KBD->pkt_idx + 1U);
        KBD->pkt_idx = idx;
        if (idx >= 2U)
            kbd_set_state(0x00U);
    } else { /* S7 (0x0E): discard 1 heartbeat status byte */
        kbd_set_state(0x00U);
    }
}

static uint8_t kbd_next_char_locked(uint8_t *out)
{
    for (;;) {
        uint16_t tail;
        if (kbd_dequeue_out(out))
            return 1U;
        tail = neo_kbd_rx_tail;
        if (tail == neo_kbd_rx_head)
            return 0U;
        {
            uint8_t raw_b = neo_kbd_rx_buf[tail];
            neo_kbd_rx_tail = (tail + 1U) & KBD_RX_MASK;
            kbd_step_parser(raw_b);
        }
    }
}

void neo_kbd_poll(void)
{
    irqflags_t irq = di();
    uint8_t ch;
    uint8_t wake = 0U;

    neo_kbd_irq_drain();
    while (kbd_next_char_locked(&ch)) {
        if (!init_process || !init_process->p_pgrp) {
            /* Standalone early boot (before complete_init()): feed bootdev: on tty1 */
            tty_inproc(1U, ch);
            continue;
        }
        if (!neo_tty5_active) {
            /* First real keypress wakes /dev/tty5 lazily (consume wake key) */
            neo_tty5_active = 1U;
            ttydata[5].winsize.ws_col = 80U;
            ttydata[5].winsize.ws_row = 24U;
            tty_carrier_raise(5U);
            wake = 1U;
            continue;
        }
        tty_inproc(5U, ch);
        neo_kbd_poll_fast();
    }

    if (wake && init_process)
        ssig(init_process, SIGUSR1);

    neo_lcd_flush_locked();
    irqrestore(irq);
}

void neo_console_reset_kbd(uint8_t preserve_caps)
{
    irqflags_t irq = __cpu_di();
    uint8_t caps = preserve_caps ? (uint8_t)(KBD->flags & 0x01U) : 0U;
    uint16_t lim = 512U;
    uint8_t i;

    /* Drain any pending CH9350 hardware bytes so IRQ4B is deasserted.
     * If $00:A080 reads 16 consecutive 0x00 bytes (impossible in a valid CH9350
     * HID packet) or never returns 0xFF (idle), no CH9350 latch is present. */
    neo_kbd_present = 0U;
    {
        uint8_t zeros = 0U;
        while (lim--) {
            uint8_t b = KBD_READ_REG;
            if (b == 0xFFU) {
                neo_kbd_present = 1U;
                break;
            }
            if (b == 0x00U) {
                if (++zeros >= 16U)
                    break;
            } else {
                zeros = 0U;
            }
        }
    }

    neo_kbd_rx_head = 0U;
    neo_kbd_rx_tail = 0U;
    KBD->raw_head = 0U;
    KBD->raw_tail = 0U;
    KBD->mods = 0U;
    KBD->flags = caps;
    KBD->pkt_len = 0U;
    KBD->pkt_idx = 0U;
    KBD->dev_kind = 0U;
    KBD->q_len = 0U;
    for (i = 0U; i < 6U; i++)
        KBD->prev_keys[i] = 0U;
    for (i = 0U; i < 4U; i++)
        KBD->ascii_q[i] = 0U;
    for (i = 0U; i < 8U; i++)
        KBD->report_buf[i] = 0U;
    KBD->temp = 0U;
    KBD->p_tmp = 0U;
    __cpu_irqrestore(irq);
}

void neo_console_init(void)
{
    irqflags_t irq = di();
    uint8_t stat = 0U;

    lcd_tx_len = 0U;
    neo_tty5_active = 0U;
    neo_disp_present = 0U;

    /* 1. CH9350 hardware was already probed and drained in pagemap_init() before ei(). */

    /* 2. Probe RP2040 I2C display at 7-bit 0x42 ($84) via SC18IM704 (UART B) */
    NEO_UARTB_LCR = 0x03U; /* DLAB=0, 8N1 (preserve Monitor baud divisor) */
    NEO_UARTB_FCR = 0x01U; /* Enable 64-byte FIFO */
    while (NEO_UARTB_LSR & 0x01U)
        (void)NEO_UARTB_THR;

    lcd_uartb_tx('S');
    lcd_uartb_tx(RP2040_ADDR_W);
    lcd_uartb_tx(0x01U);
    lcd_uartb_tx(0x0CU); /* Form Feed: clear screen */
    lcd_uartb_tx('P');

    lcd_uartb_tx('R');
    lcd_uartb_tx(SC18_REG_STAT);
    lcd_uartb_tx('P');

    if (lcd_uartb_rx(&stat) && stat == SC18_STAT_OK) {
        neo_disp_present = 1U;
        MON_DISP_EN = 1U;
    } else {
        neo_disp_present = 0U;
        MON_DISP_EN = 0U;
    }
    irqrestore(irq);
}

void neo_console_shutdown(void)
{
    irqflags_t irq = di();
    neo_lcd_flush_locked();
    neo_console_reset_kbd(0U);
    irqrestore(irq);
}
