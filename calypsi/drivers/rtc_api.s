#include "macros.h"

VEC_RTC_GET:       .equlab 0x00FF98
VEC_RTC_SET:       .equlab 0x00FF9C
RTC_RAM_BASE:      .equlab 0x00A484

              .section libcode
              .extern _Dp
              .public _neo_rtc_read_raw, _neo_rtc_write_raw

; void _neo_rtc_read_raw(uint8_t *buf7) - copies 7 BCD bytes from $00A484..$00A48A
_neo_rtc_read_raw:
              jsl     long:VEC_RTC_GET
              ldy     ##0
              sep     #0x20
10$:          tyx
              lda     long:RTC_RAM_BASE,x
              sta     [dp:.tiny(_Dp+0)],y
              iny
              cpy     ##7
              bcc     10$
              rep     #0x20
              return

; void _neo_rtc_write_raw(const uint8_t *buf7) - writes 7 BCD bytes to DS3231M
_neo_rtc_write_raw:
              ldy     ##0
              sep     #0x20
10$:          lda     [dp:.tiny(_Dp+0)],y
              tyx
              sta     long:RTC_RAM_BASE,x
              iny
              cpy     ##7
              bcc     10$
              rep     #0x20
              jsl     long:VEC_RTC_SET
              return
