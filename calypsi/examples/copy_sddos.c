#include <stdio.h>

int main(int argc, char *argv[]) {
  if (argc != 3) {
    printf("USAGE: %s <src> <dst>\n", (argc > 0) ? argv[0] : "COPY");
    return 1;
  }

  FILE *in = fopen(argv[1], "r");
  if (!in) {
    printf("ERR_OPEN_SRC=%s\n", argv[1]);
    return 2;
  }

  FILE *out = fopen(argv[2], "w");
  if (!out) {
    fclose(in);
    printf("ERR_OPEN_DST=%s\n", argv[2]);
    return 3;
  }

  unsigned int count = 0;
  int ch;
  while ((ch = fgetc(in)) != EOF) {
    if (fputc(ch, out) == EOF) {
      printf("ERR_WRITE\n");
      fclose(out);
      fclose(in);
      return 4;
    }
    count++;
  }

  fclose(out);
  fclose(in);

  /* Print argv[1] and argv[2] AFTER fopen/fclose to confirm SD_CMD_BUF reuse did not clobber argv */
  printf("COPIED %s -> %s (%u bytes)\n", argv[1], argv[2], count);
  return 0;
}
