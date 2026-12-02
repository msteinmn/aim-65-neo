#include <stdio.h>
#include <string.h>
#include <aim65neo/monitor.h>

#define IO_BUF_SIZE 512

static unsigned char io_buf[IO_BUF_SIZE];

static void print_usage(void) {
  printf("USAGE: WC [-lwc] <file> [file2 ...]\n");
  printf("Count lines (-l), words (-w), and bytes (-c) in files.\n");
}

static int is_ws(unsigned char c) {
  return (c == ' ' || c == '\t' || c == '\n' ||
          c == '\r' || c == '\f' || c == '\v');
}

static void print_u32_pad7(unsigned long val) {
  char tmp[16];
  int len = 0;
  int pad;
  if (val == 0UL) {
    tmp[len++] = '0';
  } else {
    while (val > 0UL && len < 14) {
      tmp[len++] = (char)('0' + (unsigned int)(val % 10UL));
      val /= 10UL;
    }
  }
  pad = 7 - len;
  while (pad-- > 0) {
    uart_putc(' ');
  }
  while (len > 0) {
    uart_putc(tmp[--len]);
  }
  uart_putc(' ');
}

static void print_counts(int show_l, int show_w, int show_c,
                         unsigned long lines, unsigned long words,
                         unsigned long bytes, const char *label) {
  if (show_l) {
    print_u32_pad7(lines);
  }
  if (show_w) {
    print_u32_pad7(words);
  }
  if (show_c) {
    print_u32_pad7(bytes);
  }
  printf("%s\n", label);
}

int main(int argc, char **argv) {
  int show_l = 0;
  int show_w = 0;
  int show_c = 0;
  int first_file = 0;
  int num_files = 0;
  int exit_code = 0;
  unsigned long tot_lines = 0;
  unsigned long tot_words = 0;
  unsigned long tot_bytes = 0;
  int i;

  for (i = 1; i < argc; i++) {
    const char *arg = argv[i];
    if (strcmp(arg, "--help") == 0 || strcmp(arg, "-h") == 0) {
      print_usage();
      return 0;
    }
    if (arg[0] == '-' && arg[1] != '\0' && first_file == 0) {
      const char *p = arg + 1;
      while (*p) {
        if (*p == 'l') {
          show_l = 1;
        } else if (*p == 'w') {
          show_w = 1;
        } else if (*p == 'c') {
          show_c = 1;
        } else {
          print_usage();
          return 1;
        }
        p++;
      }
    } else {
      if (first_file == 0) {
        first_file = i;
      }
      num_files++;
    }
  }

  if (num_files == 0) {
    print_usage();
    return 1;
  }

  if (!show_l && !show_w && !show_c) {
    show_l = 1;
    show_w = 1;
    show_c = 1;
  }

  for (i = first_file; i < argc; i++) {
    const char *fname = argv[i];
    FILE *fp = fopen(fname, "rb");
    unsigned long lines = 0;
    unsigned long words = 0;
    unsigned long bytes = 0;

    if (!fp) {
      printf("CANNOT OPEN: %s\n", fname);
      exit_code = 1;
      continue;
    }

    /* Fast path: -c only -> O(1) via SD_API_SEEK without reading file data */
    if (show_c && !show_l && !show_w) {
      if (fseek(fp, 0L, SEEK_END) == 0) {
        long sz = ftell(fp);
        if (sz >= 0) {
          bytes = (unsigned long)sz;
        }
      } else {
        size_t n;
        while ((n = fread(io_buf, 1, IO_BUF_SIZE, fp)) > 0) {
          bytes += (unsigned long)n;
        }
      }
    } else {
      int in_word = 0;
      size_t n;
      size_t j;
      while ((n = fread(io_buf, 1, IO_BUF_SIZE, fp)) > 0) {
        bytes += (unsigned long)n;
        for (j = 0; j < n; j++) {
          unsigned char ch = io_buf[j];
          if (ch == '\n') {
            lines++;
          }
          if (is_ws(ch)) {
            in_word = 0;
          } else if (!in_word) {
            in_word = 1;
            words++;
          }
        }
      }
    }

    fclose(fp);

    print_counts(show_l, show_w, show_c, lines, words, bytes, fname);
    tot_lines += lines;
    tot_words += words;
    tot_bytes += bytes;
  }

  if (num_files > 1) {
    print_counts(show_l, show_w, show_c, tot_lines, tot_words, tot_bytes, "TOTAL");
  }

  return exit_code;
}
