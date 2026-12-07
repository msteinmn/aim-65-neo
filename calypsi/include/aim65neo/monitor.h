#ifndef __AIM65NEO_MONITOR_H
#define __AIM65NEO_MONITOR_H

#include <stdint.h>
#include <stdbool.h>

#ifdef __cplusplus
extern "C" {
#endif

/* Direct UART Channel A primitives (non-prompting; never invoke OUT=/IN=) */
void    uart_putc(char c);
char    uart_getc(void);
bool    uart_kbhit(void);
int     uart_poll(void);        /* Returns 0..255 if char ready, or -1 if empty */
void    uart_puts(const char *s);

/* 24-bit Native User IRQ Chain Vector ($00:A4EA..$00:A4EC, + pad at $00:A4ED) */
#define NEO_IRQV4_FAR     ((volatile uint8_t __far *)0x00A4EAUL)

/* System services */
uint16_t neo_sys_info(void);    /* Returns total RAM bank count (32 = 2 MB) */
_Noreturn void neo_warm_start(void);

#ifdef __cplusplus
}
#endif

#endif /* __AIM65NEO_MONITOR_H */
