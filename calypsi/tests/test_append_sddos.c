#include <stdio.h>
#include <string.h>
#include <aim65neo/sddos.h>

int main(void) {
  FILE *fp = fopen("CAPP.TXT", "w");
  if (!fp) {
    printf("OPEN_W_ERR\n");
    return 1;
  }
  fputs("Line1\n", fp);
  fclose(fp);

  fp = fopen("CAPP.TXT", "a");
  if (!fp) {
    printf("OPEN_A_ERR\n");
    return 1;
  }
  fputs("Line2\n", fp);
  fclose(fp);

  sd_set_active_fd(0);
  if (sd_open_append("CAPP.TXT") < 0) {
    printf("SD_APPEND_ERR\n");
    return 1;
  }
  unsigned long pos = (unsigned long)sd_get_out_pos();
  if (pos != 12UL) {
    printf("POS_ERR=%lu\n", pos);
    sd_close_out();
    return 1;
  }
  sd_write_block("Line3\n", 6);
  if (sd_close_out() < 0) {
    printf("CLOSE_OUT_ERR\n");
    return 1;
  }

  fp = fopen("CAPP.TXT", "r");
  if (!fp) {
    printf("OPEN_R_ERR\n");
    return 1;
  }
  char buf[32];
  size_t n = fread(buf, 1, sizeof(buf) - 1, fp);
  buf[n] = '\0';
  fclose(fp);

  printf("APPEND_OK=%u:%s", (unsigned)n, buf);
  return 0;
}
