#ifndef __AIM65NEO_VIA_H
#define __AIM65NEO_VIA_H

#include <stdint.h>

/* Bank $00 Hardware I/O Registers ($00A000 - $00AFFF) */
#define NEO_CONFIG_REG_1  (*(volatile uint8_t __far *)0x00A000UL)
#define NEO_CONFIG_REG_2  (*(volatile uint8_t __far *)0x00A040UL)
#define NEO_KBD_READ      (*(volatile uint8_t __far *)0x00A080UL)

/* 65C22 VIA ($00A800 - $00A80F) */
#define VIA_DRB           (*(volatile uint8_t __far *)0x00A800UL)
#define VIA_DRAH          (*(volatile uint8_t __far *)0x00A801UL)
#define VIA_DDRB          (*(volatile uint8_t __far *)0x00A802UL)
#define VIA_DDRA          (*(volatile uint8_t __far *)0x00A803UL)
#define VIA_T1CL          (*(volatile uint8_t __far *)0x00A804UL)
#define VIA_T1CH          (*(volatile uint8_t __far *)0x00A805UL)
#define VIA_T1LL          (*(volatile uint8_t __far *)0x00A806UL)
#define VIA_T1LH          (*(volatile uint8_t __far *)0x00A807UL)
#define VIA_T2CL          (*(volatile uint8_t __far *)0x00A808UL)
#define VIA_T2CH          (*(volatile uint8_t __far *)0x00A809UL)
#define VIA_SR            (*(volatile uint8_t __far *)0x00A80AUL)
#define VIA_ACR           (*(volatile uint8_t __far *)0x00A80BUL)
#define VIA_PCR           (*(volatile uint8_t __far *)0x00A80CUL)
#define VIA_IFR           (*(volatile uint8_t __far *)0x00A80DUL)
#define VIA_IER           (*(volatile uint8_t __far *)0x00A80EUL)
#define VIA_DRA           (*(volatile uint8_t __far *)0x00A80FUL)

/* XR16M752 DUART Channel A ($00A900 - $00A907) */
#define UART_A_THR_RHR    (*(volatile uint8_t __far *)0x00A900UL)
#define UART_A_LSR        (*(volatile uint8_t __far *)0x00A905UL)

#endif /* __AIM65NEO_VIA_H */
