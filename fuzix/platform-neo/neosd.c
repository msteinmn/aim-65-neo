#include <kernel.h>
#include <blkdev.h>
#include <devsd.h>
#include <devtty.h>

#define SD_DATA      (*(volatile uint8_t *)0xA0E0)
#define SD_STAT_CTL  (*(volatile uint8_t *)0xA0E1)
#define SD_CLK_DIV   (*(volatile uint8_t *)0xA0E2)
#define SD_STREAM    (*(volatile uint8_t *)0xA0E4)
#define SD_STREAM16  (*(volatile uint16_t *)0xA0E4)

#define ST_TX_FULL   0x40
#define ST_RX_EMPTY  0x20
#define ST_BUSY      0x10

#define CTL_EN       0x01
#define CTL_CS       0x02

static void sd_wait_idle(void)
{
    while (SD_STAT_CTL & ST_BUSY)
        neo_kbd_poll_fast();
}

void sd_spi_clock(bool go_fast)
{
    sd_wait_idle();
    SD_CLK_DIV = go_fast ? 0 : 9;
}

void sd_spi_tx_byte(uint_fast8_t byte)
{
    /* Mask CPLD shared sd_irq (!rx_empty) while polling, drain CH9350 continuously */
    irqflags_t irq = __cpu_di();
    while (SD_STAT_CTL & ST_TX_FULL)
        neo_kbd_poll_fast();
    SD_DATA = (uint8_t)byte;
    while (SD_STAT_CTL & ST_RX_EMPTY)
        neo_kbd_poll_fast();
    (void)SD_DATA;
    __cpu_irqrestore(irq);
}

uint_fast8_t sd_spi_rx_byte(void)
{
    uint_fast8_t v;
    irqflags_t irq = __cpu_di();
    while (SD_STAT_CTL & ST_TX_FULL)
        neo_kbd_poll_fast();
    SD_DATA = 0xFF;
    while (SD_STAT_CTL & ST_RX_EMPTY)
        neo_kbd_poll_fast();
    v = SD_DATA;
    __cpu_irqrestore(irq);
    return v;
}

void sd_spi_raise_cs(void)
{
    sd_wait_idle();
    SD_STAT_CTL = CTL_EN;
    sd_spi_tx_byte(0xFF);
}

void sd_spi_lower_cs(void)
{
    sd_wait_idle();
    SD_STAT_CTL = CTL_EN | CTL_CS;
}

static uint8_t sd_bounce[512];

bool sd_spi_rx_sector(void)
{
    uint8_t *p = blk_op.is_user ? sd_bounce : blk_op.addr;
    uint16_t i;
    irqflags_t irq = __cpu_di();

    /* Prime 2-byte double buffer (tx_shift + tx_hold) */
    SD_DATA = 0xFF;
    SD_DATA = 0xFF;
    if (neo_kbd_present) {
        for (i = 0; i < 510; i++) {
            while (SD_STAT_CTL & ST_RX_EMPTY)
                neo_kbd_poll_fast();
            *p++ = SD_STREAM;
            if ((i & 3U) == 0U)
                neo_kbd_poll_fast();
        }
        for (i = 0; i < 2; i++) {
            while (SD_STAT_CTL & ST_RX_EMPTY)
                neo_kbd_poll_fast();
            *p++ = SD_DATA;
        }
    } else {
        uint16_t *w = (uint16_t *)p;
        for (i = 0; i < 51; i++) {
            *w++ = SD_STREAM16;
            *w++ = SD_STREAM16;
            *w++ = SD_STREAM16;
            *w++ = SD_STREAM16;
            *w++ = SD_STREAM16;
        }
        p = (uint8_t *)w;
        for (i = 0; i < 2; i++) {
            while (SD_STAT_CTL & ST_RX_EMPTY) {
            }
            *p++ = SD_DATA;
        }
    }
    __cpu_irqrestore(irq);
    if (blk_op.is_user)
        uput(sd_bounce, blk_op.addr, 512);
    return true;
}

bool sd_spi_tx_sector(void)
{
    uint8_t *p = blk_op.addr;
    uint16_t i;
    irqflags_t irq;

    if (blk_op.is_user) {
        uget(blk_op.addr, sd_bounce, 512);
        p = sd_bounce;
    }

    irq = __cpu_di();
    if (neo_kbd_present) {
        for (i = 0; i < 512; i++) {
            while (SD_STAT_CTL & ST_TX_FULL)
                neo_kbd_poll_fast();
            SD_DATA = *p++;
            while (SD_STAT_CTL & ST_RX_EMPTY)
                neo_kbd_poll_fast();
            (void)SD_DATA;
            if ((i & 3U) == 0U)
                neo_kbd_poll_fast();
        }
    } else {
        for (i = 0; i < 512; i++) {
            while (SD_STAT_CTL & ST_TX_FULL) {
            }
            SD_DATA = *p++;
            while (SD_STAT_CTL & ST_RX_EMPTY) {
            }
            (void)SD_DATA;
        }
    }
    __cpu_irqrestore(irq);
    return true;
}
