#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include <aim65neo/monitor.h>

#define DEFAULT_LINES 10

static int parse_count(const char *s, long *out) {
  long val = 0;
  if (!s || !*s) {
    return 0;
  }
  while (*s) {
    if (*s < '0' || *s > '9') {
      return 0;
    }
    val = val * 10 + (*s - '0');
    s++;
  }
  *out = val;
  return 1;
}

int main(int argc, char **argv) {
  long max_lines = DEFAULT_LINES;
  const char *filename = NULL;
  FILE *fp;
  int ch;
  long lines = 0;
  int last_was_nl = 1;
  int i = 1;

  while (i < argc) {
    const char *arg = argv[i];
    if (strcmp(arg, "--help") == 0 || strcmp(arg, "-h") == 0) {
      printf("USAGE: HEAD [-n N | -N] <file>\n");
      printf("Print the first N lines of <file> (default: 10).\n");
      return 0;
    }
    if (arg[0] == '-' && arg[1] == 'n' && arg[2] == '\0') {
      if (i + 1 >= argc || !parse_count(argv[i + 1], &max_lines)) {
        printf("USAGE: HEAD [-n N] <file>\n");
        return 1;
      }
      i += 2;
    } else if (arg[0] == '-' && arg[1] >= '0' && arg[1] <= '9') {
      if (!parse_count(arg + 1, &max_lines)) {
        printf("USAGE: HEAD [-n N] <file>\n");
        return 1;
      }
      i++;
    } else if (!filename) {
      filename = arg;
      i++;
    } else {
      printf("USAGE: HEAD [-n N] <file>\n");
      return 1;
    }
  }

  if (!filename) {
    printf("USAGE: HEAD [-n N] <file>\n");
    return 1;
  }

  fp = fopen(filename, "rb");
  if (!fp) {
    printf("CANNOT OPEN: %s\n", filename);
    return 1;
  }

  while (lines < max_lines && (ch = fgetc(fp)) != EOF) {
    if (ch == '\r') {
      continue;
    }
    if (ch == '\n') {
      uart_putc('\r');
      uart_putc('\n');
      lines++;
      last_was_nl = 1;
    } else {
      uart_putc((char)ch);
      last_was_nl = 0;
    }
  }

  if (!last_was_nl) {
    uart_putc('\r');
    uart_putc('\n');
  }

  fclose(fp);
  return 0;
}
