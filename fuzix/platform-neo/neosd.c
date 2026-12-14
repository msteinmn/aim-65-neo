#include <kernel.h>
#include <blkdev.h>
#include <devsd.h>

#define SD_DATA      (*(volatile uint8_t *)0xA0E0)
#define SD_STAT_CTL  (*(volatile uint8_t *)0xA0E1)
#define SD_CLK_DIV   (*(volatile uint8_t *)0xA0E2)
#define SD_STREAM    (*(volatile uint8_t *)0xA0E4)

#define ST_TX_FULL   0x40
#define ST_RX_EMPTY  0x20
#define ST_BUSY      0x10

#define CTL_EN       0x01
#define CTL_CS       0x02

static void sd_wait_idle(void)
{
    while (SD_STAT_CTL & ST_BUSY)
        ;
}

void sd_spi_clock(bool go_fast)
{
    sd_wait_idle();
    SD_CLK_DIV = go_fast ? 1 : 9;
}

void sd_spi_tx_byte(uint_fast8_t byte)
{
    while (SD_STAT_CTL & ST_TX_FULL)
        ;
    SD_DATA = (uint8_t)byte;
    while (SD_STAT_CTL & ST_RX_EMPTY)
        ;
    (void)SD_DATA;
}

uint_fast8_t sd_spi_rx_byte(void)
{
    while (SD_STAT_CTL & ST_TX_FULL)
        ;
    SD_DATA = 0xFF;
    while (SD_STAT_CTL & ST_RX_EMPTY)
        ;
    return SD_DATA;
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

    for (i = 0; i < 8; i++)
        SD_DATA = 0xFF;
    for (i = 0; i < 504; i++) {
        while (SD_STAT_CTL & ST_RX_EMPTY)
            ;
        *p++ = SD_STREAM;
    }
    for (i = 0; i < 8; i++) {
        while (SD_STAT_CTL & ST_RX_EMPTY)
            ;
        *p++ = SD_DATA;
    }
    if (blk_op.is_user)
        uput(sd_bounce, blk_op.addr, 512);
    return true;
}

bool sd_spi_tx_sector(void)
{
    uint8_t *p = blk_op.addr;
    uint16_t i;

    if (blk_op.is_user) {
        uget(blk_op.addr, sd_bounce, 512);
        p = sd_bounce;
    }

    for (i = 0; i < 512; i++)
        sd_spi_tx_byte(*p++);
    return true;
}
