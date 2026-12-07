#include "py/stream.h"
#include "py/runtime.h"
#include "py/mphal.h"
#include "py/mpstate.h"
#include "shared/runtime/interrupt_char.h"

#ifndef NO_QSTR
#include <aim65neo.h>
#endif

#define NEO_RX_RING_CAP 64
static int neo_rx_ring[NEO_RX_RING_CAP];
static uint8_t neo_rx_head = 0;
static uint8_t neo_rx_tail = 0;

static void neo_rx_push(int c) {
    uint8_t next = (uint8_t)((neo_rx_head + 1) & (NEO_RX_RING_CAP - 1));
    if (next != neo_rx_tail) {
        neo_rx_ring[neo_rx_head] = c;
        neo_rx_head = next;
    }
}

static int neo_rx_pop(void) {
    if (neo_rx_tail == neo_rx_head) {
        return -1;
    }
    int c = neo_rx_ring[neo_rx_tail];
    neo_rx_tail = (uint8_t)((neo_rx_tail + 1) & (NEO_RX_RING_CAP - 1));
    return c;
}

// =============================================================================
// Polled VIA T1 Timebase (free-run, latch $FFFE, IRQ disabled)
// =============================================================================
#define NEO_VIA_T1CL  ((volatile uint8_t __far *)0x00A804UL)
#define NEO_VIA_T1CH  ((volatile uint8_t __far *)0x00A805UL)
#define NEO_VIA_T1LL  ((volatile uint8_t __far *)0x00A806UL)
#define NEO_VIA_ACR   ((volatile uint8_t __far *)0x00A80BUL)
#define NEO_VIA_IER   ((volatile uint8_t __far *)0x00A80EUL)

extern uint32_t neo_get_active_freq_hz(void);

static uint16_t t1_last_cnt = 0;
static uint32_t t1_cycles_total = 0;
static uint32_t t1_ticks_ms = 0;
static uint32_t t1_ms_rem = 0;
static uint8_t  t1_inited = 0;

static uint16_t neo_via_t1_read(void) {
    #ifndef NO_QSTR
    uint8_t hi1, lo, hi2;
    do {
        hi1 = *NEO_VIA_T1CH;
        lo  = *NEO_VIA_T1CL;
        hi2 = *NEO_VIA_T1CH;
    } while (hi1 != hi2);
    return ((uint16_t)hi1 << 8) | lo;
    #else
    return 0;
    #endif
}

void neo_timebase_init(void) {
    #ifndef NO_QSTR
    *NEO_VIA_IER = 0x40;                        // Disable T1 IRQ (bit 7 = 0)
    *NEO_VIA_ACR = (*NEO_VIA_ACR & 0x3F) | 0x40; // T1 free-run, PB7 output off
    *NEO_VIA_T1LL = 0xFE;                       // Latch $FFFE -> period 65536
    *NEO_VIA_T1CH = 0xFF;                       // Load counter & start
    t1_last_cnt = neo_via_t1_read();
    t1_cycles_total = 0;
    t1_ticks_ms = 0;
    t1_ms_rem = 0;
    t1_inited = 1;
    #endif
}

void neo_timebase_poll(void) {
    #ifndef NO_QSTR
    if (!t1_inited) {
        return;
    }
    uint16_t cur = neo_via_t1_read();
    uint16_t delta = (uint16_t)(t1_last_cnt - cur); // Down-counter wrap absorbed
    t1_last_cnt = cur;
    t1_cycles_total += (uint32_t)delta;

    uint32_t hz = neo_get_active_freq_hz();
    uint32_t c_per_ms = (hz >= 1000UL) ? (hz / 1000UL) : 1UL;
    t1_ms_rem += (uint32_t)delta;
    while (t1_ms_rem >= c_per_ms) {
        t1_ms_rem -= c_per_ms;
        t1_ticks_ms++;
    }
    #endif
}

void neo_mp_poll_intr(void) {
    neo_timebase_poll();
    extern void neo_via_irq_dispatch(void);
    neo_via_irq_dispatch();
    #ifndef NO_QSTR
    while (uart_kbhit()) {
        int c = uart_poll();
        if (c < 0) {
            break;
        }
        if (mp_interrupt_char >= 0 && c == mp_interrupt_char) {
            mp_sched_keyboard_interrupt();
        } else {
            neo_rx_push(c);
        }
    }
    #endif
}

int mp_hal_stdin_rx_chr(void) {
    #ifndef NO_QSTR
    for (;;) {
        int c = neo_rx_pop();
        if (c >= 0) {
            return c;
        }
        c = uart_poll();
        if (c >= 0) {
            if (mp_interrupt_char >= 0 && c == mp_interrupt_char) {
                mp_sched_keyboard_interrupt();
                continue;
            }
            return c;
        }
    }
    #else
    return 0;
    #endif
}

mp_uint_t mp_hal_stdout_tx_strn(const char *str, size_t len) {
    #ifndef NO_QSTR
    for (size_t i = 0; i < len; i++) {
        uart_putc(str[i]);
    }
    #endif
    return len;
}

mp_uint_t mp_hal_ticks_ms(void) {
    neo_timebase_poll();
    return (mp_uint_t)t1_ticks_ms;
}

mp_uint_t mp_hal_ticks_us(void) {
    neo_timebase_poll();
    uint32_t hz = neo_get_active_freq_hz();
    uint32_t c_per_us = (hz >= 1000000UL) ? (hz / 1000000UL) : 1UL;
    return (mp_uint_t)(t1_cycles_total / c_per_us);
}

mp_uint_t mp_hal_ticks_cpu(void) {
    neo_timebase_poll();
    return (mp_uint_t)t1_cycles_total;
}

void mp_hal_delay_ms(mp_uint_t ms) {
    mp_uint_t start = mp_hal_ticks_ms();
    while ((mp_uint_t)(mp_hal_ticks_ms() - start) < ms) {
        neo_mp_poll_intr();
        mp_handle_pending(true);
    }
}

void mp_hal_delay_us(mp_uint_t us) {
    while (us-- > 0) {
        __asm volatile (" nop\n");
    }
}

float nearbyintf(float x) {
    if (x >= 0.0f) {
        float f = (float)(long)(x + 0.5f);
        if ((x + 0.5f) == f && (((long)f) & 1L)) {
            f -= 1.0f;
        }
        return f;
    } else {
        float f = (float)(long)(x - 0.5f);
        if ((x - 0.5f) == f && (((long)f) & 1L)) {
            f += 1.0f;
        }
        return f;
    }
}

uintptr_t mp_hal_stdio_poll(uintptr_t poll_flags) {
    uintptr_t ret = 0;
    if (poll_flags & MP_STREAM_POLL_WR) {
        ret |= MP_STREAM_POLL_WR;
    }
    return ret;
}

/* AIM-65 NEO libm overrides (frexpf, powf) */
#include <math.h>

float frexpf(float x, int *eptr) {
    union { float f; uint32_t i; } u = { x };
    uint32_t ix = u.i & 0x7fffffffUL;
    if (ix == 0 || ix >= 0x7f800000UL) {
        *eptr = 0;
        return x;
    }
    int e = 0;
    if (ix < 0x00800000UL) {
        /* subnormal: normalize by 2^24 */
        u.f *= 16777216.0f;
        ix = u.i & 0x7fffffffUL;
        e = -24;
    }
    e += (int)(ix >> 23) - 126;
    *eptr = e;
    u.i = (u.i & 0x807fffffUL) | 0x3f000000UL;
    return u.f;
}

float powf(float x, float y) {
    if (y == 0.0f || x == 1.0f) {
        return 1.0f;
    }
    if (isnan(x) || isnan(y)) {
        return nanf("");
    }
    if (x == 0.0f) {
        if (y > 0.0f) {
            return 0.0f;
        }
        union { uint32_t i; float f; } inf = { 0x7f800000UL };
        return inf.f;
    }
    if (x < 0.0f) {
        float yf = floorf(y);
        if (yf != y) {
            return nanf("");
        }
        int odd = (fmodf(fabsf(yf), 2.0f) == 1.0f);
        float r = expf(y * logf(-x));
        return odd ? -r : r;
    }
    return expf(y * logf(x));
}

float ldexpf(float x, int exp) {
    union { float f; uint32_t i; } u = { x };
    uint32_t ix = u.i & 0x7fffffffUL;
    if (ix == 0 || ix >= 0x7f800000UL || exp == 0) {
        return x;
    }
    int e = (int)(ix >> 23);
    if (e == 0) {
        /* subnormal */
        u.f *= 16777216.0f;
        ix = u.i & 0x7fffffffUL;
        e = (int)(ix >> 23) - 24;
    }
    e += exp;
    if (e >= 255) {
        u.i = (u.i & 0x80000000UL) | 0x7f800000UL;
        return u.f;
    }
    if (e <= 0) {
        if (e < -24) {
            u.i &= 0x80000000UL;
            return u.f;
        }
        /* subnormal result: scale up by 2^24, then multiply by 2^-24 */
        u.i = (u.i & 0x807fffffUL) | ((uint32_t)(e + 24) << 23);
        return u.f * (1.0f / 16777216.0f);
    }
    u.i = (u.i & 0x807fffffUL) | ((uint32_t)e << 23);
    return u.f;
}


/* AIM-65 NEO MathROM <math.h> overrides */
extern float neo_sqrtf(float x);
extern float neo_sinf(float x);
extern float neo_cosf(float x);
extern float neo_tanf(float x);
extern float neo_expf(float x);
extern float neo_logf(float x);
extern float neo_log10f(float x);
extern float neo_atanf(float x);
extern float neo_atan2f(float y, float x);

float sqrtf(float x)           { return neo_sqrtf(x); }
float sinf(float x)            { return neo_sinf(x); }
float cosf(float x)            { return neo_cosf(x); }
float tanf(float x)            { return neo_tanf(x); }
float expf(float x)            { return neo_expf(x); }
float logf(float x)            { return neo_logf(x); }
float log10f(float x)          { return neo_log10f(x); }
float atanf(float x)           { return neo_atanf(x); }
float atan2f(float y, float x) { return neo_atan2f(y, x); }
