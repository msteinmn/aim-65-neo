#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include <aim65neo/monitor.h>

extern long _Stub_lseek(int fd, long offset, int whence);

#define DEFAULT_LINES  10
#define MAX_TAIL_LINES 128
#define MAX_LINE_LEN   255
#define IO_BUF_SIZE    512

static char ring_buf[MAX_TAIL_LINES][MAX_LINE_LEN + 1];
static unsigned char io_buf[IO_BUF_SIZE];

static int parse_count(const char *s, int *out) {
  int val = 0;
  if (!s || !*s) {
    return 0;
  }
  while (*s) {
    if (*s < '0' || *s > '9') {
      return 0;
    }
    val = val * 10 + (*s - '0');
    if (val > MAX_TAIL_LINES) {
      val = MAX_TAIL_LINES;
    }
    s++;
  }
  *out = val;
  return 1;
}

int main(int argc, char **argv) {
  int want_lines = DEFAULT_LINES;
  const char *filename = NULL;
  FILE *fp;
  size_t nread;
  size_t j;
  int slot = 0;
  int filled = 0;
  int col = 0;
  char *dst;
  int i = 1;

  while (i < argc) {
    const char *arg = argv[i];
    if (strcmp(arg, "--help") == 0 || strcmp(arg, "-h") == 0) {
      printf("USAGE: TAIL [-n N | -N] <file>\n");
      printf("Print the last N lines of <file> (default: 10, max: 128).\n");
      return 0;
    }
    if (arg[0] == '-' && arg[1] == 'n' && arg[2] == '\0') {
      if (i + 1 >= argc || !parse_count(argv[i + 1], &want_lines)) {
        printf("USAGE: TAIL [-n N] <file>\n");
        return 1;
      }
      i += 2;
    } else if (arg[0] == '-' && arg[1] >= '0' && arg[1] <= '9') {
      if (!parse_count(arg + 1, &want_lines)) {
        printf("USAGE: TAIL [-n N] <file>\n");
        return 1;
      }
      i++;
    } else if (!filename) {
      filename = arg;
      i++;
    } else {
      printf("USAGE: TAIL [-n N] <file>\n");
      return 1;
    }
  }

  if (!filename) {
    printf("USAGE: TAIL [-n N] <file>\n");
    return 1;
  }

  fp = fopen(filename, "rb");
  if (!fp) {
    printf("CANNOT OPEN: %s\n", filename);
    return 1;
  }

  if (want_lines == 0) {
    fclose(fp);
    return 0;
  }

  dst = ring_buf[0];

  /* Jump near the end of large files using SD_API_SEEK directly (before stdio buffering) */
  {
    long fsize = _Stub_lseek(3, 0L, SEEK_END);
    if (fsize >= 0L) {
      long window = (long)want_lines * 160L;
      if (window < 4096L) {
        window = 4096L;
      }
      if (fsize > window) {
        long target = fsize - window;
        if (_Stub_lseek(3, target, SEEK_SET) >= 0L) {
          int c;
          while ((c = fgetc(fp)) != EOF && c != '\n') {
          }
        } else {
          _Stub_lseek(3, 0L, SEEK_SET);
        }
      } else {
        _Stub_lseek(3, 0L, SEEK_SET);
      }
    } else {
      _Stub_lseek(3, 0L, SEEK_SET);
    }
  }

  while ((nread = fread(io_buf, 1, IO_BUF_SIZE, fp)) > 0) {
    for (j = 0; j < nread; j++) {
      unsigned char ch = io_buf[j];
      if (ch == '\r') {
        continue;
      }
      if (ch == '\n') {
        dst[col] = '\0';
        col = 0;
        if (++slot == want_lines) {
          slot = 0;
        }
        if (filled < want_lines) {
          filled++;
        }
        dst = ring_buf[slot];
      } else if (col < MAX_LINE_LEN) {
        dst[col++] = (char)ch;
      }
    }
  }

  if (col > 0) {
    dst[col] = '\0';
    if (++slot == want_lines) {
      slot = 0;
    }
    if (filled < want_lines) {
      filled++;
    }
  }

  fclose(fp);

  {
    int start = (filled < want_lines) ? 0 : slot;
    for (i = 0; i < filled; i++) {
      int idx = start + i;
      if (idx >= want_lines) {
        idx -= want_lines;
      }
      uart_puts(ring_buf[idx]);
      uart_putc('\r');
      uart_putc('\n');
    }
  }

  return 0;
}
