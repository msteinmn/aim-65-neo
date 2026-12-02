#include <stdint.h>
#include <time.h>
#include <aim65neo/rtc.h>

extern void _neo_rtc_read_raw(uint8_t *buf7);
extern void _neo_rtc_write_raw(const uint8_t *buf7);

static uint8_t bcd_to_bin(uint8_t b) {
  return (uint8_t)(((b >> 4) * 10u) + (b & 0x0Fu));
}

static uint8_t bin_to_bcd(uint8_t v) {
  return (uint8_t)(((v / 10u) << 4) | (v % 10u));
}

int neo_rtc_get(neo_rtc_t *dt) {
  uint8_t raw[7];
  if (!dt) return -1;
  _neo_rtc_read_raw(raw);
  dt->second = bcd_to_bin(raw[0] & 0x7Fu);
  dt->minute = bcd_to_bin(raw[1] & 0x7Fu);
  dt->hour   = bcd_to_bin(raw[2] & 0x3Fu);
  dt->day    = bcd_to_bin(raw[3] & 0x07u);
  dt->date   = bcd_to_bin(raw[4] & 0x3Fu);
  dt->month  = bcd_to_bin(raw[5] & 0x1Fu);
  dt->year   = bcd_to_bin(raw[6]);
  return 0;
}

int neo_rtc_set(const neo_rtc_t *dt) {
  uint8_t raw[7];
  if (!dt) return -1;
  raw[0] = bin_to_bcd(dt->second);
  raw[1] = bin_to_bcd(dt->minute);
  raw[2] = bin_to_bcd(dt->hour);
  raw[3] = bin_to_bcd(dt->day);
  raw[4] = bin_to_bcd(dt->date);
  raw[5] = bin_to_bcd(dt->month);
  raw[6] = bin_to_bcd(dt->year);
  _neo_rtc_write_raw(raw);
  return 0;
}

/* Standard C time() backed by DS3231M RTC (2000..2099 -> Unix epoch seconds) */
time_t time(time_t *tloc) {
  static const uint16_t mdays[12] = {
    0, 31, 59, 90, 120, 151, 181, 212, 243, 273, 304, 334
  };
  neo_rtc_t dt;
  neo_rtc_get(&dt);

  uint32_t y = 2000u + (uint32_t)dt.year;
  uint32_t days = (y - 1970u) * 365u + ((y - 1969u) / 4u);
  if (dt.month >= 1 && dt.month <= 12) {
    days += mdays[dt.month - 1];
    if (dt.month > 2 && (y % 4u) == 0u) {
      days += 1u;
    }
  }
  if (dt.date >= 1) {
    days += (uint32_t)(dt.date - 1u);
  }

  time_t secs = (time_t)days * 86400LL
              + (time_t)dt.hour * 3600LL
              + (time_t)dt.minute * 60LL
              + (time_t)dt.second;
  if (tloc) {
    *tloc = secs;
  }
  return secs;
}
