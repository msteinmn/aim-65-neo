#include <stdio.h>
#include <string.h>
#include <time.h>
#include <aim65neo.h>

int main(void) {
  /* 1. RTC set + get + time() */
  neo_rtc_t set_dt = {
    .second = 10,
    .minute = 35,
    .hour   = 14,
    .day    = 4,
    .date   = 26,
    .month  = 11,
    .year   = 26
  };
  neo_rtc_t got_dt;
  memset(&got_dt, 0, sizeof(got_dt));

  int rc_set = neo_rtc_set(&set_dt);
  int rc_get = neo_rtc_get(&got_dt);
  time_t now = time(NULL);

  printf("RTC_SET=%d RTC_GET=%d\n", rc_set, rc_get);
  printf("RTC=%02u-%02u-%02u %02u:%02u\n",
         got_dt.year, got_dt.month, got_dt.date,
         got_dt.hour, got_dt.minute);
  printf("TIME_OK=%d\n", (now > 0) ? 1 : 0);

  /* 2. Create OLDTEST.TXT, rename -> NEWTEST.TXT, verify readback */
  FILE *fp = fopen("OLDTEST.TXT", "w");
  if (!fp) {
    printf("ERR_CREATE\n");
    return 1;
  }
  fputs("Rename+Unlink OK", fp);
  fclose(fp);

  int rc_ren = sd_rename("OLDTEST.TXT", "NEWTEST.TXT");
  FILE *old_fp = fopen("OLDTEST.TXT", "r");
  int old_gone = (old_fp == NULL) ? 1 : 0;
  if (old_fp) fclose(old_fp);

  char buf[32];
  memset(buf, 0, sizeof(buf));
  size_t n = 0;
  FILE *new_fp = fopen("NEWTEST.TXT", "r");
  if (new_fp) {
    n = fread(buf, 1, sizeof(buf) - 1, new_fp);
    buf[n] = '\0';
    fclose(new_fp);
  }
  printf("RENAME=%d OLD_GONE=%d READ=%s\n", rc_ren, old_gone, buf);

  /* 3. Unlink NEWTEST.TXT and verify it is gone */
  int rc_unl = sd_unlink("NEWTEST.TXT");
  FILE *chk_fp = fopen("NEWTEST.TXT", "r");
  int new_gone = (chk_fp == NULL) ? 1 : 0;
  if (chk_fp) fclose(chk_fp);
  printf("UNLINK=%d NEW_GONE=%d\n", rc_unl, new_gone);

  return 0;
}
