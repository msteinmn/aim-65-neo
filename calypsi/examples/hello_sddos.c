#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <aim65neo.h>

int main(void) {
  printf("AIM-65 NEO Calypsi C Runtime Ready!\n");
  printf("RAM Banks: %u (%u KB)\n", neo_sys_info(), neo_sys_info() * 64u);

  /* Test heap allocation (malloc/free) */
  char *buf = (char *)malloc(64);
  if (!buf) {
    printf("malloc failed\n");
    return 1;
  }
  strcpy(buf, "Hello from AIM-65 NEO SD-DOS via stdio!");

  /* Test standard C file I/O (fopen/fprintf/fclose) */
  FILE *fp = fopen("CTEST.TXT", "w");
  if (!fp) {
    printf("fopen write failed\n");
    free(buf);
    return 2;
  }
  fprintf(fp, "%s\n", buf);
  fclose(fp);

  /* Read back and verify */
  memset(buf, 0, 64);
  fp = fopen("CTEST.TXT", "r");
  if (!fp) {
    printf("fopen read failed\n");
    free(buf);
    return 3;
  }
  size_t n = fread(buf, 1, 63, fp);
  fclose(fp);

  printf("Read %u bytes: %s", (unsigned)n, buf);
  free(buf);
  return 0;
}
