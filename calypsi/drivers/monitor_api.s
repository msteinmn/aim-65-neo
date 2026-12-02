#include "macros.h"

VEC_WARM_START:    .equlab 0x00FF84
VEC_SYS_INFO:      .equlab 0x00FF88
VEC_UART_PUTC:     .equlab 0x00FF8C
VEC_UART_GETC:     .equlab 0x00FF90
VEC_UART_POLL:     .equlab 0x00FF94

              .section libcode
              .public uart_putc, uart_getc, uart_kbhit, uart_poll
              .public neo_sys_info, neo_warm_start

; void uart_putc(char c) — first 8/16-bit integer arg passed in A
uart_putc:
              and     ##0x00ff
              jsl     long:VEC_UART_PUTC
              return

; char uart_getc(void)
uart_getc:
              jsl     long:VEC_UART_GETC
              and     ##0x00ff
              return

; bool uart_kbhit(void) -> 1 if char ready, 0 if empty
uart_kbhit:
              jsl     long:VEC_UART_POLL
              bcs     10$
              lda     ##0x0000
              return
10$:          lda     ##0x0001
              return

; int uart_poll(void) -> returns 0..255 if char ready, or -1 if empty
uart_poll:
              jsl     long:VEC_UART_POLL
              bcs     10$
              lda     ##0xffff
10$:          return

; uint16_t neo_sys_info(void) -> returns total RAM bank count (32 = 2 MB)
neo_sys_info:
              jsl     long:VEC_SYS_INFO
              return

; _Noreturn void neo_warm_start(void)
neo_warm_start:
              jmp     long:VEC_WARM_START
