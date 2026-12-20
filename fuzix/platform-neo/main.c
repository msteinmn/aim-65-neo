#include <kernel.h>
#include <exec.h>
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
    memset((void *)0x1000U, 0, 0x60U); /* Zero Shared Math DP + global MATH_FPU_MODE=0 */
    neo_console_reset_kbd(1U); /* Probe CH9350 & drain IRQ4B before fuzix_main() ei() */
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
    /* Drain CH9350 ($A080) first to immediately clear level-sensitive IRQ4B */
    neo_kbd_irq_drain();
    tty_poll();
    if (*(volatile uint8_t *)0xA80DU & 0x40U) {
        (void)*(volatile uint8_t *)0xA804U;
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

if (udata.u_insys || !udata.u_cursig || frame[12] == 0x25U)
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
memcpy((void *)0x06D0U, sig_tramp_code, sizeof(sig_tramp_code));

/* Shift user SP down by 64 bytes (orig_usp = frame - 1):
 *   new_usp + 1..13  (13B): new RTI frame [D=$0600, DBR, Y, X, A=sig, P=0, PC=hpc, PBR]
 *   new_usp + 14..16 ( 3B): RTL return address ($00:06CF -> $00:06D0)
 *   new_usp + 17..64 (48B): saved User DP $0600..$062F (24 words)
 *   orig_usp + 1..13 (13B): original interrupted [D, DBR, Y, X, A, P, PC, PBR] */
orig_usp = (uint16_t)((usize_t)frame - 1U);
if (orig_usp < (uint16_t)(PROGBASE + 80U))
return;

new_usp = (uint16_t)(orig_usp - 64U);
nf = (uint8_t *)(usize_t)(new_usp + 1U);
*(uint16_t *)(nf + 0)  = 0x0600U;
nf[2]                  = hbank;
*(uint16_t *)(nf + 3)  = 0x0000U;
*(uint16_t *)(nf + 5)  = 0x0000U;
*(uint16_t *)(nf + 7)  = (uint16_t)sig;
nf[9]                  = 0x00U;
*(uint16_t *)(nf + 10) = hpc;
nf[12]                 = hbank;
*(uint16_t *)(nf + 13) = 0x06CFU;
nf[15]                 = 0x00U;
memcpy(nf + 16, (const void *)0x0600U, 48U);

/* Update saved user SP at $00:03FE so assembly epilogue (PLA; TCS) pops new_usp */
*(uint16_t *)0x03FEU = new_usp;
}


void neo_syscall_dispatch(uint8_t *frame)
{
    udata.u_callno = frame[7];
    udata.u_argn   = *(uint16_t *)(frame + 5);
    udata.u_argn1  = *(uint16_t *)(frame + 3);
    udata.u_argn2  = *(uint16_t *)(frame + 13);
    udata.u_argn3  = *(uint16_t *)(frame + 15);
    udata.u_insys  = 1;
    __hard_ei(); /* BRK enters with I=1; upstream unix_syscall expects I=0 */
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
    if (need_resched && !udata.u_insys) {
        need_resched = 0;
        udata.u_ptab->p_status = P_READY;
        switchout();
        __hard_di(); /* Keep VIA T1 masked if switchout() took nready==1 ei() fast return */
    }
    udata.u_ininterrupt = 0;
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
extern uint8_t neo_exec_extra;
extern uint8_t neo_bank_next[MAX_MAPS + 1];
extern void neo_mvn_xfer(uint16_t banks, uint16_t src, uint16_t dst, uint16_t cnt_m1);
extern uint8_t neo_fpeek(uint16_t off, uint16_t bank);
extern uint16_t neo_fpeekw(uint16_t off, uint16_t bank);
extern void neo_fpoke(uint16_t off, uint16_t bank, uint16_t val);
extern void neo_fpokew(uint16_t off, uint16_t bank, uint16_t val);

#define NEO_MB_MAGIC        0x424DU
#define NEO_ATEXT_OFF       0x003EU   /* Stored per process in u_page:$003E (copied by dofork) */
#define NEO_MB_RELOC_OFF    0x0040U
#define NEO_MB_RELOC_CAP    1344U     /* 1344 * 3 = 4032 bytes in u_page:$0040..$0FFF */

struct neo_mb_info {
    uint16_t magic;
    uint8_t  total_banks;
    uint8_t  code_banks;
    uint8_t  ram_banks;
    uint8_t  flags;
    uint16_t reloc_cached;
    uint8_t  phys_bank[16];
    uint8_t  pad[4];
};

struct neo_mb_file_hdr {
    uint16_t magic;
    uint8_t  code_extra;
    uint8_t  ram_extra;
    uint16_t reloc_count;
    uint16_t reserved;
};

static off_t mb_pos;

static void neo_zero_far(uint16_t bank, uint16_t start, uint16_t len)
{
    if (len == 0U)
        return;
    neo_fpoke(start, bank, 0U);
    if (len > 1U)
        neo_mvn_xfer((bank << 8) | bank, start, start + 1U, len - 2U);
}

static uint16_t neo_collect_banks(uint16_t base, uint8_t *out)
{
    uint16_t n = 0U;
    while (base != 0U && base <= MAX_MAPS && n < 16U) {
        out[n++] = (uint8_t)base;
        base = neo_bank_next[base];
    }
    return n;
}

static int mb_read_k(inoptr ino, void *dst, uint16_t len)
{
    udata.u_offset = mb_pos;
    udata.u_base = (uint8_t *)dst;
    udata.u_count = len;
    udata.u_sysio = true;
    readi(ino, 0);
    if (udata.u_done != len)
        return -1;
    mb_pos += len;
    return 0;
}

int neo_exec_load_extra(inoptr ino, struct exec *hdr)
{
    uint16_t base = (uint16_t)udata.u_page;
    uint16_t base_hi = base << 8;
    struct neo_mb_file_hdr mhdr;
    struct neo_mb_info info;
    bufptr bp;
    uint8_t *buf;
    uint16_t nb, lb, code_extra, doff;
    uint16_t rem, dst_off, chunk, rel_left, cached = 0U, coff = NEO_MB_RELOC_OFF;

    if (base == 0U || base > MAX_MAPS)
        return 0;

    memset((void *)0x1000U, 0, 0x5FU); /* Clean Math DP for fresh execve() image */

    if ((hdr->a_hints & 0x80U) == 0U) {
        neo_fpokew(0x0000U, base, 0U);
        neo_fpokew(NEO_ATEXT_OFF, base, 0U);
        return 0;
    }

    memset(&info, 0, sizeof(info));
    nb = neo_collect_banks(base, info.phys_bank);
    if (nb != (uint16_t)(1U + neo_exec_extra))
        return -1;

    bp = tmpbuf();
    buf = bp->bf_data;
    mb_pos = (off_t)hdr->a_text;

    if (mb_read_k(ino, &mhdr, sizeof(mhdr)) < 0 ||
        mhdr.magic != NEO_MB_MAGIC ||
        (uint16_t)mhdr.code_extra + (uint16_t)mhdr.ram_extra != (uint16_t)neo_exec_extra ||
        mhdr.code_extra > 15U)
        goto fail;

    code_extra = mhdr.code_extra;
    if (code_extra > 0U) {
        uint16_t dbytes = code_extra << 3;
        if (mb_read_k(ino, buf, dbytes) < 0)
            goto fail;
        neo_mvn_xfer(base_hi, (uint16_t)buf, NEO_MB_RELOC_OFF, dbytes - 1U);
    }

    for (lb = 1U, doff = NEO_MB_RELOC_OFF; lb <= code_extra; lb++, doff += 8U) {
        uint16_t pb = info.phys_bank[lb];
        uint16_t pb_hi = pb << 8;
        dst_off = neo_fpeekw(doff, base);
        rem     = neo_fpeekw(doff + 2U, base);
        while (rem > 0U) {
            chunk = (rem > 512U) ? 512U : rem;
            if (mb_read_k(ino, buf, chunk) < 0)
                goto fail;
            neo_mvn_xfer(pb_hi, (uint16_t)buf, dst_off, chunk - 1U);
            dst_off += chunk;
            rem -= chunk;
        }
        neo_zero_far(pb, neo_fpeekw(doff + 4U, base), neo_fpeekw(doff + 6U, base));
    }

    for (; lb < nb; lb++) {
        uint16_t pb = info.phys_bank[lb];
        neo_zero_far(pb, 0x0000U, 0x8000U);
        neo_zero_far(pb, 0x8000U, 0x8000U);
    }

    rel_left = mhdr.reloc_count;
    while (rel_left > 0U) {
        uint16_t nrec = (rel_left > 170U) ? 170U : rel_left;
        uint8_t *r = buf;
        if (mb_read_k(ino, r, (nrec << 1) + nrec) < 0)
            goto fail;
        rel_left -= nrec;
        while (nrec--) {
            uint16_t b0 = r[0];
            uint16_t slb = b0 >> 4;
            uint16_t dlb = b0 & 0x0FU;
            if (slb < nb && dlb < nb) {
                uint16_t roff = *(uint16_t *)(r + 1);
                neo_fpoke(roff, info.phys_bank[slb], info.phys_bank[dlb]);
                if (cached < NEO_MB_RELOC_CAP) {
                    neo_fpoke(coff, base, b0);
                    neo_fpokew(coff + 1U, base, roff);
                    coff += 3U;
                    cached++;
                }
            }
            r += 3;
        }
    }

    info.magic = NEO_MB_MAGIC;
    info.total_banks = (uint8_t)nb;
    info.code_banks = (uint8_t)(1U + code_extra);
    info.ram_banks = mhdr.ram_extra;
    info.flags = (mhdr.reloc_count > NEO_MB_RELOC_CAP) ? 1U : 0U;
    info.reloc_cached = cached;
    neo_mvn_xfer(base_hi, (uint16_t)&info, 0x0000U, sizeof(info) - 1U);
    neo_fpokew(NEO_ATEXT_OFF, base, hdr->a_text);

    brelse(bp);
    udata.u_sysio = false;
    return 0;

fail:
    brelse(bp);
    udata.u_sysio = false;
    udata.u_error = ENOEXEC;
    return -1;
}

void neo_reloc_user(void)
{
    uint16_t bank = (uint16_t)udata.u_page;
    uint16_t atext = neo_exec_atext;
    uint16_t end = 0x1000U + atext;
    uint16_t count, tbl, off;
    if (bank == 0U || bank > MAX_MAPS)
        return;
    if (neo_fpeekw(0x0000U, bank) == NEO_MB_MAGIC) {
        neo_fpokew(NEO_ATEXT_OFF, bank, atext);
        return;
    }
    neo_fpokew(NEO_ATEXT_OFF, bank, 0U);
    if (atext < 20U || atext > 0xE000U)
        return;
    {
        uint16_t magic = ugetw((void *)(end - 2U));
        if (magic != 0x5242U && magic != 0x5243U)
            return;
        neo_fpokew(NEO_ATEXT_OFF, bank, atext);
        count = ugetw((void *)(end - 4U));
        tbl = end - ((magic == 0x5243U) ? 6U : 4U) - (count << 1);
    }
    while (count--) {
        neo_kbd_poll_fast();
        off = ugetw((void *)tbl);
        tbl += 2U;
        if (off >= 0x1000U && off < 0xF000U)
            uputc(bank, (void *)off);
    }
}

static void neo_scan_far_ptrs(uint16_t sbk, uint16_t off, uint16_t lim,
                              uint16_t pbank, uint16_t ubrk, uint16_t uisp,
                              uint16_t step, const uint8_t *bmap)
{
    for (; off <= lim; off += step) {
        uint16_t hi = neo_fpeekw(off + 2U, sbk);
        if (hi <= MAX_MAPS) {
            uint16_t dst = bmap[hi];
            if (dst != 0U) {
                uint16_t ptr = neo_fpeekw(off, sbk);
                uint8_t valid = (hi != pbank) ||
                                (ptr >= 0x1000U && ptr < ubrk) ||
                                (uisp >= 0x1000U && ptr >= uisp && ptr < 0xF000U);
                if (valid) {
                    neo_fpoke(off + 2U, sbk, dst & 0x7FU);
                    off += (step == 1U) ? 3U : 2U;
                }
            }
        }
    }
}

void neo_fork_reloc(uint16_t banks)
{
    uint16_t pbank = banks & 0xFFU;
    uint16_t cbank = banks >> 8;
    uint8_t bmap[MAX_MAPS + 1];
    uint16_t atext, end, count, tbl, i, off, user_sp, sp_scan;
    uint16_t data_start = 0U, data_lim = 0U;

    if (pbank == 0U || pbank > MAX_MAPS || cbank == 0U || cbank > MAX_MAPS)
        return;
    atext = neo_fpeekw(NEO_ATEXT_OFF, cbank);
    if (atext < 20U)
        return;
    end = 0x1000U + atext;
    if (end < 0x1014U || end > 0xF000U)
        return;

    memset(bmap, 0, sizeof(bmap));

    if (neo_fpeekw(0x0000U, cbank) == NEO_MB_MAGIC) {
        uint8_t pb[16], cb[16];
        uint16_t nb = neo_collect_banks((uint8_t)pbank, pb);
        uint16_t k, code_banks, coff;
        if (nb == 0U || nb != neo_collect_banks((uint8_t)cbank, cb))
            return;
        code_banks = neo_fpeek(3U, cbank);
        for (k = 0U; k < nb; k++) {
            uint16_t pk = pb[k];
            uint16_t ck = cb[k];
            bmap[pk] = (uint8_t)(ck | ((k > 0U && k < code_banks) ? 0x80U : 0U));
            neo_fpoke(8U + k, cbank, ck);
            if (k > 0U) {
                uint16_t bk = (ck << 8) | pk;
                neo_mvn_xfer(bk, 0x0000U, 0x0000U, 0x7FFFU);
                neo_mvn_xfer(bk, 0x8000U, 0x8000U, 0x7FFFU);
            }
        }
        count = neo_fpeekw(6U, cbank);
        for (i = 0U, coff = NEO_MB_RELOC_OFF; i < count; i++, coff += 3U) {
            uint16_t bb = neo_fpeek(coff, cbank);
            uint16_t slb = bb >> 4;
            uint16_t dlb = bb & 0x0FU;
            if (slb < nb && dlb < nb) {
                uint16_t sb = cb[slb];
                off = neo_fpeekw(coff + 1U, cbank);
                if (neo_fpeek(off, sb) == pb[dlb])
                    neo_fpoke(off, sb, cb[dlb]);
            }
        }
    } else if (neo_fpeekw(end - 2U, cbank) == 0x5242U ||
               neo_fpeekw(end - 2U, cbank) == 0x5243U) {
        uint16_t magic = neo_fpeekw(end - 2U, cbank);
        bmap[pbank] = (uint8_t)cbank;
        count = neo_fpeekw(end - 4U, cbank);
        if (magic == 0x5243U) {
            data_start = neo_fpeekw(end - 6U, cbank);
            tbl = end - 6U - (count << 1);
            if (data_start >= 0x1010U && tbl > data_start + 4U)
                data_lim = tbl - 4U;
        } else {
            tbl = end - 4U - (count << 1);
        }
        for (i = 0U; i < count; i++, tbl += 2U) {
            off = neo_fpeekw(tbl, cbank);
            if (off >= 0x1000U && off < 0xF000U && neo_fpeek(off, cbank) == pbank)
                neo_fpoke(off, cbank, cbank);
        }
    } else {
        return;
    }

    {
        uint16_t isp = (uint16_t)(usize_t)udata.u_isp;
        if (data_lim >= data_start && data_start != 0U) {
            neo_scan_far_ptrs((uint8_t)cbank, data_start, data_lim,
                              (uint8_t)pbank, udata.u_break, isp, 1U, bmap);
        }
        if (udata.u_break > end + 4U) {
            uint16_t lim = (udata.u_break < 0xF000U) ? (udata.u_break - 4U) : 0xEFFBU;
            neo_scan_far_ptrs((uint8_t)cbank, (uint16_t)((end + 1U) & ~1U), lim,
                              (uint8_t)pbank, udata.u_break, isp, 2U, bmap);
        }
        if (isp >= 0x1000U && isp < 0xEFFCU) {
            neo_scan_far_ptrs((uint8_t)cbank, (uint16_t)((isp + 1U) & ~1U), 0xEFFCU,
                              (uint8_t)pbank, udata.u_break, isp, 2U, bmap);
        }
    }
    neo_scan_far_ptrs(0U, 0x0600U, 0x06CCU, (uint8_t)pbank, udata.u_break, (uint16_t)(usize_t)udata.u_isp, 2U, bmap);

    user_sp = *(volatile uint16_t *)0x03FEU;
    sp_scan = (user_sp >= 0x0700U && user_sp < 0x0FF0U) ? (user_sp + 14U) : 0x0700U;
    for (off = sp_scan; off <= 0x0FFDU; off++) {
        uint8_t *sp = (uint8_t *)off;
        uint16_t bk = sp[2];
        if (bk <= MAX_MAPS && bmap[bk] != 0U) {
            uint16_t dst_m = bmap[bk];
            uint16_t ptr = *(uint16_t *)sp;
            if ((off <= 0x0FFCU && sp[3] == 0U &&
                 ((bk == pbank && ptr >= 0x1000U && ptr < 0xF000U) ||
                  (bk != pbank && (ptr == 0U || ptr >= 0x0100U)))) ||
                (bk == pbank && ptr >= 0x1010U && ptr < end) ||
                ((dst_m & 0x80U) && ptr >= 0x0100U)) {
                sp[2] = (uint8_t)(dst_m & 0x7FU);
                off += 2U;
            }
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

static void rtc_uartb_wait_thre(void)
{
    uint16_t lim = 30000U;
    while (((NEO_UARTB_LSR & 0x20U) == 0U) && --lim) {
    }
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
    rtc_uartb_wait_thre();
    /* Drain any stale RX bytes */
    while (NEO_UARTB_LSR & 0x01U)
        (void)NEO_UARTB_THR;

    /* 9 bytes fit cleanly inside empty 64-byte XR68M752 TX FIFO */
    NEO_UARTB_THR = 'S';
    NEO_UARTB_THR = DS3231_ADDR_W;
    NEO_UARTB_THR = 0x01U;
    NEO_UARTB_THR = reg;
    NEO_UARTB_THR = 'P';
    NEO_UARTB_THR = 'S';
    NEO_UARTB_THR = DS3231_ADDR_R;
    NEO_UARTB_THR = 0x01U;
    NEO_UARTB_THR = 'P';

    ok = rtc_uartb_rx(out);
    irqrestore(irq);
    return ok;
}

static void neo_rtc_write_reg(uint8_t reg, uint8_t val)
{
    irqflags_t irq = di();
    NEO_UARTB_LCR = 0x03U;
    rtc_uartb_wait_thre();
    NEO_UARTB_THR = 'S';
    NEO_UARTB_THR = DS3231_ADDR_W;
    NEO_UARTB_THR = 0x02U;
    NEO_UARTB_THR = reg;
    NEO_UARTB_THR = val;
    NEO_UARTB_THR = 'P';
    neo_kbd_poll_fast();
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
    uint16_t days;

    if (year < 1970U || year > 2099U || mon < 1U || mon > 12U || mday < 1U || mday > 31U)
        return 0UL;

    days = (uint16_t)((year - 1970U) * 365U + ((year - 1969U) >> 2)
                      + mdays[mon - 1U] + (mday - 1U));
    if (mon > 2U && (year & 3U) == 0U)
        days++;
    return ((((uint32_t)days * 24UL + (uint32_t)hr) * 60UL) + (uint32_t)min) * 60UL + (uint32_t)sec;
}

static uint16_t neo_rtc_read7(uint8_t *r)
{
    uint16_t i;
    for (i = 0U; i < 7U; i++) {
        if (!neo_rtc_read_reg((uint8_t)i, r + i))
            return 0U;
    }
    return 1U;
}

void neo_rtc_sync_tod(void)
{
    uint8_t r[7];
    uint8_t sec, min, hr, mday, mon, yr;
    uint32_t epoch;
    time_t t;

    if (!neo_rtc_read7(r))
        return;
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
    uint16_t len = sizeof(struct cmos_rtc);

    if (udata.u_count < len)
        len = udata.u_count;
    if (!neo_rtc_read7(r)) {
        udata.u_error = EIO;
        return -1;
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
    tty_mux_bye();
    neo_console_shutdown();
    neo_hard_reset();
}
