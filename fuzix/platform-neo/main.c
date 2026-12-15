#include <kernel.h>
#include <rtc.h>
#include <timer.h>
#include <kdata.h>
#include <printf.h>
#include <devtty.h>

uint8_t kernel_flag = 1;
uint16_t ramtop = PROGTOP;

void plt_idle(void)
{
    irqflags_t flags = __hard_di();
    tty_poll();
    __hard_irqrestore(flags);
}

void do_beep(void)
{
}

void pagemap_init(void)
{
    ramsize = (MAX_MAPS + 1) * 64;
    procmem = MAX_MAPS * 64;
    int i;
    for (i = MAX_MAPS; i > 0; i--)
        pagemap_add((uint8_t)i);
}

void map_init(void)
{
}

uint8_t plt_param(char *p)
{
    (void)p;
    return 0;
}

void plt_interrupt(void)
{
    volatile uint8_t __far *via_ifr = (volatile uint8_t __far *)0x00A80DUL;
    volatile uint8_t __far *via_t1cl = (volatile uint8_t __far *)0x00A804UL;

    tty_poll();
    if (*via_ifr & 0x40U) {
        (void)*via_t1cl;
        timer_interrupt();
    }
}

extern void unix_syscall(void);

usize_t valaddr(const uint8_t *base, usize_t size, usize_t need, uint_fast8_t is_write)
{
usize_t b = (usize_t)base;
usize_t top = (usize_t)(udata.u_top ? udata.u_top : PROGTOP);
usize_t max_avail = 0;
(void)is_write;

/* Two strictly disjoint user windows:
 *   Window A: Bank 0 isolated user stack [$0700, $1000)
 *   Window B: udata.u_page user bank     [$1000, udata.u_top) */
if (b >= (usize_t)PROGBASE && b < 0x1000U)
max_avail = (usize_t)(0x1000U - b);
else if (b >= (usize_t)PROGLOAD && b < top)
max_avail = (usize_t)(top - b);

if (size > max_avail)
size = max_avail;

if (b == 0U || max_avail == 0U || size < need) {
udata.u_error = EFAULT;
return 0;
}
return size;
}

usize_t valaddr_r(const uint8_t *base, usize_t size, usize_t need)
{
return valaddr(base, size, need, 0);
}

usize_t valaddr_w(const uint8_t *base, usize_t size, usize_t need)
{
return valaddr(base, size, need, 1);
}

static uint16_t far_read16(uint32_t addr)
{
volatile uint8_t __far *p = (volatile uint8_t __far *)addr;
return (uint16_t)p[0] | ((uint16_t)p[1] << 8);
}

static void far_write16(uint32_t addr, uint16_t val)
{
volatile uint8_t __far *p = (volatile uint8_t __far *)addr;
p[0] = (uint8_t)(val & 0xFFU);
p[1] = (uint8_t)(val >> 8);
}

static void far_write8(uint32_t addr, uint8_t val)
{
volatile uint8_t __far *p = (volatile uint8_t __far *)addr;
p[0] = val;
}

/* 26-byte 65C816 signal return trampoline placed at $00:06D0 (entered via RTL).
 * Restores User DP $0600..$062F (48 bytes: _Dp[0..31] + _Vfp + scratch) and
 * the original interrupted [D, DBR, Y, X, A, P, PC, PBR] frame via RTI. */
static const uint8_t sig_tramp_code[26] = {
0x78,                   /* $06D0: sei */
0xC2, 0x30,             /* $06D1: rep #0x30 */
0xA9, 0x00, 0x06,       /* $06D3: lda #0x0600 (User DP) */
0x5B,                   /* $06D6: tcd */
0xA2, 0x00, 0x00,       /* $06D7: ldx #0x0000 */
0x68,                   /* $06DA: pla */
0x95, 0x00,             /* $06DB: sta dp:0x00,x */
0xE8,                   /* $06DD: inx */
0xE8,                   /* $06DE: inx */
0xE0, 0x30, 0x00,       /* $06DF: cpx #0x0030 */
0x90, 0xF6,             /* $06E2: bcc $06DA (-10) */
0x2B,                   /* $06E4: pld */
0xAB,                   /* $06E5: plb */
0x7A,                   /* $06E6: ply */
0xFA,                   /* $06E7: plx */
0x68,                   /* $06E8: pla */
0x40                    /* $06E9: rti */
};

/* Deliver pending signal in udata.u_cursig onto the Bank 0 user stack ($0700..$0FFF)
 * while saving User DP $0600..$062F and the interrupted register frame so both
 * normal handler RTL return and longjmp() work cleanly. */
static void neo_check_and_deliver_signal(uint8_t *frame)
{
uint8_t sig;
uint32_t hraw;
uint16_t hpc, orig_usp, new_usp;
uint8_t hbank;
uint8_t *nf;
int i;

if (udata.u_insys || !udata.u_cursig)
return;
sig = (uint8_t)udata.u_cursig;
udata.u_cursig = 0;
if (sig == 0U || sig >= (uint8_t)(sizeof(udata.u_sigvec) / sizeof(udata.u_sigvec[0])))
return;

hraw = (uint32_t)(usize_t)udata.u_sigvec[sig];
if (hraw == 0UL || hraw == 1UL || hraw == 0xFFFFFFFFUL)
return;

udata.u_sigvec[sig] = SIG_DFL;
hpc = (uint16_t)(hraw & 0xFFFFU);
hbank = (uint8_t)((hraw >> 16) & 0xFFU);
if (hbank == 0U)
hbank = (uint8_t)udata.u_page;

/* Install 26-byte signal return trampoline at $00:06D0 */
for (i = 0; i < 26; i++)
far_write8(0x0006D0UL + (uint16_t)i, sig_tramp_code[i]);

/* Shift user SP down by 64 bytes (orig_usp = frame - 1):
 *   new_usp + 1..13  (13B): new RTI frame [D=$0600, DBR, Y, X, A=sig, P=0, PC=hpc, PBR]
 *   new_usp + 14..16 ( 3B): RTL return address ($00:06CF -> $00:06D0)
 *   new_usp + 17..64 (48B): saved User DP $0600..$062F (24 words)
 *   orig_usp + 1..13 (13B): original interrupted [D, DBR, Y, X, A, P, PC, PBR] */
orig_usp = (uint16_t)((usize_t)frame - 1U);
if (orig_usp < (uint16_t)(PROGBASE + 80U))
return;

new_usp = (uint16_t)(orig_usp - 64U);
far_write16(0x000000UL + new_usp + 14U, 0x06CFU);
far_write8(0x000000UL + new_usp + 16U, 0x00U);

for (i = 0; i < 24; i++) {
far_write16(0x000000UL + new_usp + 17U + (uint16_t)(i * 2),
    far_read16(0x000600UL + (uint16_t)(i * 2)));
}

nf = (uint8_t *)(usize_t)(new_usp + 1U);
*(uint16_t *)(nf + 0) = 0x0600U;
nf[2]  = hbank;
*(uint16_t *)(nf + 3) = 0x0000U;
*(uint16_t *)(nf + 5) = 0x0000U;
*(uint16_t *)(nf + 7) = (uint16_t)sig;
nf[9]  = 0x00U;
*(uint16_t *)(nf + 10) = hpc;
nf[12] = hbank;

/* Update saved user SP at $00:03FE so assembly epilogue (PLA; TCS) pops new_usp */
far_write16(0x0003FEUL, new_usp);
}


void neo_syscall_dispatch(uint8_t *frame)
{
    udata.u_callno = frame[7];
    udata.u_argn   = *(uint16_t *)(frame + 5);
    udata.u_argn1  = *(uint16_t *)(frame + 3);
    udata.u_argn2  = *(uint16_t *)(frame + 13);
    udata.u_argn3  = *(uint16_t *)(frame + 15);
    udata.u_insys  = 1;
    unix_syscall();
    frame[2]  = (uint8_t)udata.u_page;
    frame[12] = (uint8_t)udata.u_page;
    *(uint16_t *)(frame + 5) = (uint16_t)udata.u_error;
    if (udata.u_error)
        *(uint16_t *)(frame + 7) = (uint16_t)-1;
    else
        *(uint16_t *)(frame + 7) = udata.u_retval;
    __hard_di();
    udata.u_insys  = 0;
    if (!udata.u_ininterrupt) {
        chksigs();
        neo_check_and_deliver_signal(frame);
    }
}

void neo_makeproc(ptptr p)
{
    makeproc(p, &udata);
}

void neo_irq_dispatch(void)
{
    udata.u_ininterrupt = 1;
    plt_interrupt();
    udata.u_ininterrupt = 0;
    if (need_resched && !udata.u_insys) {
        need_resched = 0;
        udata.u_ptab->p_status = P_READY;
        switchout();
    }
    if (!udata.u_insys) {
        chksigs();
        if (udata.u_cursig) {
            uint16_t cur_s = far_read16(0x0003FEUL);
            if (cur_s >= 0x0750U && cur_s < 0x1000U)
                neo_check_and_deliver_signal((uint8_t *)(usize_t)(cur_s + 1U));
        }
    }
}

extern uint16_t neo_exec_atext;
static uint16_t neo_bank_atext[MAX_MAPS + 1];

void neo_reloc_user(void)
{
    uint8_t bank = (uint8_t)udata.u_page;
    uint16_t atext = neo_exec_atext;
    uint16_t end = 0x1000U + atext;
    uint16_t magic, count, tbl, i, off;
    if (bank <= MAX_MAPS)
        neo_bank_atext[bank] = 0;
    if (atext < 20U || end < 0x1014U || end > 0xF000U)
        return;
    magic = ugetw((void *)(end - 2U));
    if (magic != 0x5242U)
        return;
    if (bank <= MAX_MAPS)
        neo_bank_atext[bank] = atext;
    count = ugetw((void *)(end - 4U));
    tbl = end - 4U - (count << 1);
    for (i = 0; i < count; i++) {
        off = ugetw((void *)(tbl + (i << 1)));
        if (off >= 0x1000U && off < 0xF000U)
            uputc((uint16_t)bank, (void *)off);
    }
}

void neo_fork_reloc(uint16_t banks)
{
    uint8_t pbank = (uint8_t)(banks & 0xFFU);
    uint8_t cbank = (uint8_t)(banks >> 8);
    uint16_t atext, end, magic, count, tbl, i, off;
    uint32_t cbase = (uint32_t)cbank << 16;
    uint16_t user_sp, sp_scan;

    if (pbank == 0 || pbank > MAX_MAPS || cbank == 0 || cbank > MAX_MAPS)
        return;
    atext = neo_bank_atext[pbank];
    neo_bank_atext[cbank] = atext;
    if (atext < 20U)
        return;
    end = 0x1000U + atext;
    if (end < 0x1014U || end > 0xF000U)
        return;
    magic = far_read16(cbase | (end - 2U));
    if (magic != 0x5242U)
        return;

    /* 1. Relocate static/global far-pointer bank bytes in child bank */
    count = far_read16(cbase | (end - 4U));
    tbl = end - 4U - (count << 1);
    for (i = 0; i < count; i++) {
        off = far_read16(cbase | (tbl + (i << 1)));
        if (off >= 0x1000U && off < 0xF000U) {
            volatile uint8_t __far *dst = (volatile uint8_t __far *)(cbase | off);
            if (*dst == pbank)
                *dst = cbank;
        }
    }

    /* 2. Relocate aligned 32-bit far pointers in child BSS/heap (end..u_break) */
    for (off = (uint16_t)((end + 1U) & ~1U); off + 3U < udata.u_break && off < 0xEFFCU; off += 2U) {
        volatile uint8_t __far *p = (volatile uint8_t __far *)(cbase | off);
        if (p[2] == pbank && p[3] == 0x00U) {
            uint16_t ptr = (uint16_t)p[0] | ((uint16_t)p[1] << 8);
            if (ptr >= 0x1000U && ptr < udata.u_break) {
                p[2] = cbank;
                off += 2U;
            }
        }
    }

    /* 3. Relocate aligned 32-bit far pointers in Bank 0 User DP ($0600..$06CF) */
    for (off = 0x0600U; off <= 0x06CCU; off += 2U) {
        volatile uint8_t __far *p = (volatile uint8_t __far *)(uint32_t)off;
        if (p[2] == pbank && p[3] == 0x00U) {
            uint16_t ptr = (uint16_t)p[0] | ((uint16_t)p[1] << 8);
            if (ptr >= 0x1000U && ptr < udata.u_break) {
                p[2] = cbank;
                off += 2U;
            }
        }
    }

    /* 4. Relocate 32-bit far pointers & 24-bit JSL return addresses on child stack */
    user_sp = far_read16(0x0003FEUL);
    sp_scan = (user_sp >= 0x0700U && user_sp < 0x0FF0U) ? (user_sp + 14U) : 0x0700U;
    for (off = sp_scan; off <= 0x0FFDU; off++) {
        volatile uint8_t __far *p = (volatile uint8_t __far *)(uint32_t)off;
        uint16_t ptr = (uint16_t)p[0] | ((uint16_t)p[1] << 8);
        if (off <= 0x0FFCU && p[2] == pbank && p[3] == 0x00U && ptr >= 0x1000U && ptr < 0xF000U) {
            p[2] = cbank;
            off += 2U;
        } else if (p[2] == pbank && ptr >= 0x1010U && ptr < end) {
            p[2] = cbank;
            off += 2U;
        }
    }
}


/* =========================================================================
 * Hardware DS3231M RTC via DUART Channel B ($A908) -> SC18IM704 I2C Bridge
 * ========================================================================= */
#define NEO_UARTB_THR  (*(volatile uint8_t *)0xA908U)
#define NEO_UARTB_LCR  (*(volatile uint8_t *)0xA90BU)
#define NEO_UARTB_LSR  (*(volatile uint8_t *)0xA90DU)
#define DS3231_ADDR_W  0xD0U
#define DS3231_ADDR_R  0xD1U

static void rtc_uartb_tx(uint8_t b)
{
    uint16_t lim = 30000U;
    while (((NEO_UARTB_LSR & 0x20U) == 0U) && --lim) {
    }
    NEO_UARTB_THR = b;
}

static uint8_t rtc_uartb_rx(uint8_t *out)
{
    uint16_t lim = 40000U;
    while (((NEO_UARTB_LSR & 0x01U) == 0U) && --lim) {
    }
    if (lim == 0U)
        return 0U;
    *out = NEO_UARTB_THR;
    return 1U;
}

static uint8_t neo_rtc_read_reg(uint8_t reg, uint8_t *out)
{
    irqflags_t irq = di();
    uint8_t ok;
    NEO_UARTB_LCR = 0x03U; /* Ensure DLAB=0, 8N1 */
    /* Drain any stale RX bytes */
    while (NEO_UARTB_LSR & 0x01U)
        (void)NEO_UARTB_THR;

    rtc_uartb_tx('S');
    rtc_uartb_tx(DS3231_ADDR_W);
    rtc_uartb_tx(0x01U);
    rtc_uartb_tx(reg);
    rtc_uartb_tx('P');

    rtc_uartb_tx('S');
    rtc_uartb_tx(DS3231_ADDR_R);
    rtc_uartb_tx(0x01U);
    rtc_uartb_tx('P');

    ok = rtc_uartb_rx(out);
    irqrestore(irq);
    return ok;
}

static void neo_rtc_write_reg(uint8_t reg, uint8_t val)
{
    irqflags_t irq = di();
    NEO_UARTB_LCR = 0x03U;
    rtc_uartb_tx('S');
    rtc_uartb_tx(DS3231_ADDR_W);
    rtc_uartb_tx(0x02U);
    rtc_uartb_tx(reg);
    rtc_uartb_tx(val);
    rtc_uartb_tx('P');
    irqrestore(irq);
}

static uint8_t bcd2bin(uint8_t b)
{
    return (uint8_t)(((b >> 4) * 10U) + (b & 0x0FU));
}

static uint8_t bin2bcd(uint8_t v)
{
    return (uint8_t)(((v / 10U) << 4) | (v % 10U));
}

static uint32_t ymdhms_to_epoch(uint16_t year, uint8_t mon, uint8_t mday,
                                uint8_t hr, uint8_t min, uint8_t sec)
{
    static const uint16_t mdays[12] = {
        0, 31, 59, 90, 120, 151, 181, 212, 243, 273, 304, 334
    };
    uint32_t days;
    uint16_t y;

    if (year < 1970U || mon < 1U || mon > 12U || mday < 1U || mday > 31U)
        return 0UL;

    days = (uint32_t)(year - 1970U) * 365UL;
    for (y = 1970U; y < year; y++) {
        if ((y % 4U == 0U && y % 100U != 0U) || (y % 400U == 0U))
            days++;
    }
    days += (uint32_t)mdays[mon - 1U];
    if (mon > 2U && ((year % 4U == 0U && year % 100U != 0U) || (year % 400U == 0U)))
        days++;
    days += (uint32_t)(mday - 1U);
    return ((days * 24UL + (uint32_t)hr) * 60UL + (uint32_t)min) * 60UL + (uint32_t)sec;
}

void neo_rtc_sync_tod(void)
{
    uint8_t r[7];
    uint8_t i;
    uint8_t sec, min, hr, mday, mon, yr;
    uint32_t epoch;
    time_t t;

    for (i = 0U; i < 7U; i++) {
        if (!neo_rtc_read_reg(i, &r[i]))
            return;
    }
    sec  = bcd2bin(r[0] & 0x7FU);
    min  = bcd2bin(r[1] & 0x7FU);
    hr   = bcd2bin(r[2] & 0x3FU);
    mday = bcd2bin(r[4] & 0x3FU);
    mon  = bcd2bin(r[5] & 0x1FU);
    yr   = bcd2bin(r[6]);
    if (sec >= 60U || min >= 60U || hr >= 24U || mon < 1U || mon > 12U || mday < 1U || mday > 31U)
        return;

    epoch = ymdhms_to_epoch((uint16_t)(2000U + yr), mon, mday, hr, min, sec);
    if (epoch) {
        t.low = epoch;
        t.high = 0UL;
        wrtime(&t);
    }
}

uint_fast8_t plt_rtc_secs(void)
{
    uint8_t sec = 0U;
    if (!neo_rtc_read_reg(0x00U, &sec))
        return 0xFFU;
    return bcd2bin(sec & 0x7FU);
}

int plt_rtc_read(void)
{
    struct cmos_rtc cmos;
    uint8_t r[7];
    uint8_t i;
    uint16_t len = sizeof(struct cmos_rtc);

    if (udata.u_count < len)
        len = udata.u_count;
    for (i = 0U; i < 7U; i++) {
        if (!neo_rtc_read_reg(i, &r[i])) {
            udata.u_error = EIO;
            return -1;
        }
    }
    cmos.type = CMOS_RTC_BCD;
    cmos.data.bytes[0] = 0x20U;
    cmos.data.bytes[1] = r[6];
    /* FUZIX cmos_rtc month is 0..11 (tm_mon), DS3231M reg 5 is 1..12 */
    {
        uint8_t m = bcd2bin(r[5] & 0x1FU);
        cmos.data.bytes[2] = bin2bcd((m > 0U) ? (uint8_t)(m - 1U) : 0U);
    }
    cmos.data.bytes[3] = r[4] & 0x3FU;
    cmos.data.bytes[4] = r[2] & 0x3FU;
    cmos.data.bytes[5] = r[1] & 0x7FU;
    cmos.data.bytes[6] = r[0] & 0x7FU;
    cmos.data.bytes[7] = 0x00U;
    if (uput(&cmos, udata.u_base, len) == -1)
        return -1;
    return (int)len;
}

int plt_rtc_write(void)
{
    struct cmos_rtc cmos;
    uint16_t len = sizeof(struct cmos_rtc);

    if (udata.u_count != len) {
        udata.u_error = EINVAL;
        return -1;
    }
    if (uget(udata.u_base, &cmos, len) == -1)
        return -1;
    if (cmos.type != CMOS_RTC_BCD) {
        udata.u_error = EINVAL;
        return -1;
    }
    neo_rtc_write_reg(0x06U, cmos.data.bytes[1]);
    {
        uint8_t m = (uint8_t)(bcd2bin(cmos.data.bytes[2] & 0x1FU) + 1U);
        if (m > 12U) m = 12U;
        neo_rtc_write_reg(0x05U, bin2bcd(m));
    }
    neo_rtc_write_reg(0x04U, cmos.data.bytes[3] & 0x3FU);
    neo_rtc_write_reg(0x02U, cmos.data.bytes[4] & 0x3FU);
    neo_rtc_write_reg(0x01U, cmos.data.bytes[5] & 0x7FU);
    neo_rtc_write_reg(0x00U, cmos.data.bytes[6] & 0x7FU);
    neo_rtc_sync_tod();
    return (int)len;
}

int plt_rtc_ioctl(uarg_t request, char *data)
{
    (void)request;
    (void)data;
    udata.u_error = EOPNOTSUPP;
    return -1;
}

extern void neo_hard_reset(void);

void plt_reboot(void)
{
    neo_hard_reset();
}
