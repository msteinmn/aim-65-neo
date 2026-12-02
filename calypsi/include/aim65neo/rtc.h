#ifndef __AIM65NEO_RTC_H
#define __AIM65NEO_RTC_H

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef struct {
  uint8_t second;   /* 0..59 */
  uint8_t minute;   /* 0..59 */
  uint8_t hour;     /* 0..23 */
  uint8_t day;      /* 1..7 (day of week) */
  uint8_t date;     /* 1..31 */
  uint8_t month;    /* 1..12 */
  uint8_t year;     /* 0..99 (2000..2099) */
} neo_rtc_t;

int neo_rtc_get(neo_rtc_t *dt);
int neo_rtc_set(const neo_rtc_t *dt);

#ifdef __cplusplus
}
#endif

#endif /* __AIM65NEO_RTC_H */
