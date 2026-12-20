#include <kernel.h>
#include <blkdev.h>
#include <devsd.h>
#include <version.h>
#include <kdata.h>
#include <devsys.h>
#include <tty.h>
#include <devtty.h>
#include "devsock.h"

extern void neo_rtc_sync_tod(void);
extern uint8_t neo_fpeek(uint16_t off, uint16_t bank);
extern void kputs(const char *p);

struct devsw dev_tab[] =
{
  /* 0: /dev/hd (block) */
  {  blkdev_open,  no_close,    blkdev_read, blkdev_write, blkdev_ioctl },
  /* 1: /dev/hd (block) */
  {  blkdev_open,  no_close,    blkdev_read, blkdev_write, blkdev_ioctl },
  /* 2: /dev/tty (char) */
  {  tty_open,     neo_tty_close, tty_read, tty_write, neo_tty_ioctl },
  /* 3: /dev/lpr (char) */
  {  no_open,      no_close,    no_rdwr,   no_rdwr,   no_ioctl },
  /* 4: /dev/mem etc */
  {  no_open,      no_close,    sys_read,  sys_write, sys_ioctl },
  /* 5: /dev/sock0..3 (NEO-MUX ch 5) */
  {  sock_open,    sock_close,  sock_read, sock_write, sock_ioctl },
};

bool validdev(uint16_t dev)
{
    if (dev >= ((sizeof(dev_tab) / sizeof(struct devsw)) << 8))
        return false;
    return true;
}

void device_init(void)
{
    /* Clear any stale VIA interrupts, then configure T1 @ 100 Hz (4 MHz / 40000) */
    *(volatile uint8_t *)0xA80E = 0x7F; /* IER: Disable all VIA IRQs */
    *(volatile uint8_t *)0xA80D = 0x7F; /* IFR: Clear all pending flags */
    *(volatile uint8_t *)0xA80B = 0x40; /* ACR: T1 continuous interrupts */
    *(volatile uint8_t *)0xA804 = 0x3E; /* T1C-L (39998 = 0x9C3E) */
    *(volatile uint8_t *)0xA805 = 0x9C; /* T1C-H (starts timer) */
    *(volatile uint8_t *)0xA80E = 0xC0; /* IER: Enable T1 IRQ */

    /* Drain CH9350 IRQ4B & probe RP2040 LCD ($42) before ei() */
    neo_console_init();
    if (neo_disp_present)
        kputs("Console: /dev/tty5 (RP2040 80x24 LCD + CH9350 kbd)\n");

    neo_rtc_sync_tod();
    if (neo_fpeek(0x0000U, 0x25U) == 0x4CU && neo_fpeek(0x0058U, 0x25U) == 0x4CU) {
        kputs("Math ROM: Bank $25 (16KiB, SW mode; Teensy FPU: ");
        kputs((*(volatile uint8_t *)0xA84E == 0x54U) ? "present)\n" : "absent)\n");
    }
    devsd_init();

    /* Check Flash bootloader mailbox at $00:04F0 ("FZBT" + "hdaN\0") */
    if (*(volatile uint32_t *)0x04F0 == 0x54425A46UL) {
        *(volatile uint32_t *)0x04F0 = 0;
        cmdline = (char *)0x04F4;
    }
}
