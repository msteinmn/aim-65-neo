#include <kernel.h>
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

static uint16_t far_read16(uint32_t addr)
{
    volatile uint8_t __far *p = (volatile uint8_t __far *)addr;
    return (uint16_t)p[0] | ((uint16_t)p[1] << 8);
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

    /* 2. Relocate 32-bit far pointers in child BSS/heap (end..u_break) */
    for (off = end; off + 3U < udata.u_break && off < 0xEFFCU; off++) {
        volatile uint8_t __far *p = (volatile uint8_t __far *)(cbase | off);
        if (p[2] == pbank && p[3] == 0x00U) {
            uint16_t ptr = (uint16_t)p[0] | ((uint16_t)p[1] << 8);
            if (ptr >= 0x1000U && ptr < 0xF000U) {
                p[2] = cbank;
                off += 3U;
            }
        }
    }

    /* 3. Relocate 32-bit far pointers in Bank 0 User DP ($0600..$06FF) */
    for (off = 0x0600U; off <= 0x06FCU; off++) {
        volatile uint8_t __far *p = (volatile uint8_t __far *)(uint32_t)off;
        if (p[2] == pbank && p[3] == 0x00U) {
            uint16_t ptr = (uint16_t)p[0] | ((uint16_t)p[1] << 8);
            if (ptr >= 0x1000U && ptr < 0xF000U) {
                p[2] = cbank;
                off += 3U;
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
