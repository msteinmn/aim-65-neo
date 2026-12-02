#include <stdio.h>
#include <string.h>
#include <stdint.h>
#include <aim65neo/monitor.h>

#define TERM_ROWS   24
#define TERM_COLS   80
#define PAGE_LINES  (TERM_ROWS - 1)
#define HIST_LINES  512

#define KEY_ESC     0x1B
#define KEY_CR      0x0D
#define KEY_LF      0x0A
#define KEY_SPACE   0x20

#define ACT_NONE    0
#define ACT_QUIT    1
#define ACT_DOWN1   2
#define ACT_UP1     3
#define ACT_PGDN    4
#define ACT_PGUP    5

static char line_buf[HIST_LINES][TERM_COLS + 1];

static int read_next_line(FILE *fp, long *total_lines, int *eof_reached) {
  char *dst;
  int col = 0;
  int ch;

  if (*eof_reached) {
    return 0;
  }

  dst = line_buf[*total_lines % HIST_LINES];

  while ((ch = fgetc(fp)) != EOF) {
    if (ch == '\r') {
      continue;
    }
    if (ch == '\n') {
      dst[col] = '\0';
      (*total_lines)++;
      return 1;
    }
    if (ch == '\t') {
      int spaces = 4 - (col & 3);
      while (spaces-- > 0 && col < TERM_COLS) {
        dst[col++] = ' ';
      }
      if (col >= TERM_COLS) {
        dst[col] = '\0';
        (*total_lines)++;
        return 1;
      }
    } else {
      dst[col++] = (char)ch;
      if (col >= TERM_COLS) {
        dst[col] = '\0';
        (*total_lines)++;
        return 1;
      }
    }
  }

  *eof_reached = 1;
  if (col > 0) {
    dst[col] = '\0';
    (*total_lines)++;
    return 1;
  }
  return 0;
}

static void ensure_lines(FILE *fp, long target_end, long *total_lines, int *eof_reached) {
  while (!*eof_reached && *total_lines < target_end) {
    if (!read_next_line(fp, total_lines, eof_reached)) {
      break;
    }
  }
}

static void redraw(long top_line, long total_lines, int eof_reached) {
  int r;
  long end_line = top_line + PAGE_LINES;
  if (end_line > total_lines) {
    end_line = total_lines;
  }

  /* Clear screen and move cursor to top-left */
  uart_puts("\x1b[2J\x1b[H");

  for (r = 0; r < PAGE_LINES; r++) {
    long idx = top_line + r;
    if (idx < total_lines) {
      uart_puts(line_buf[idx % HIST_LINES]);
    }
    uart_putc('\r');
    uart_putc('\n');
  }

  /* Row 24 status prompt (no trailing newline to avoid scrolling) */
  uart_puts("\x1b[7m");
  if (eof_reached && end_line >= total_lines) {
    printf(" (END) lines %d-%d  [Up/Dn PgUp/PgDn Space q] ", (int)(top_line + 1), (int)end_line);
  } else {
    printf(" --More-- lines %d-%d  [Up/Dn PgUp/PgDn Space q] ", (int)(top_line + 1), (int)end_line);
  }
  uart_puts("\x1b[0m");
}

static int wait_action(void) {
  for (;;) {
    int c = (unsigned char)uart_getc();
    if (c == KEY_SPACE) {
      return ACT_PGDN;
    }
    if (c == 'b' || c == 'B') {
      return ACT_PGUP;
    }
    if (c == KEY_CR || c == KEY_LF || c == 'j' || c == 'J') {
      return ACT_DOWN1;
    }
    if (c == 'k' || c == 'K') {
      return ACT_UP1;
    }
    if (c == 'q' || c == 'Q') {
      return ACT_QUIT;
    }
    if (c == KEY_ESC) {
      int next = (unsigned char)uart_getc();
      if (next == KEY_ESC) {
        return ACT_QUIT;
      }
      if (next == '[') {
        int param = 0;
        int fin;
        for (;;) {
          fin = (unsigned char)uart_getc();
          if (fin >= '0' && fin <= '9') {
            param = param * 10 + (fin - '0');
          } else if (fin >= 0x40 && fin <= 0x7E) {
            break;
          }
        }
        if (fin == 'B') {
          return ACT_DOWN1;
        }
        if (fin == 'A') {
          return ACT_UP1;
        }
        if (fin == '~' && param == 6) {
          return ACT_PGDN;
        }
        if (fin == '~' && param == 5) {
          return ACT_PGUP;
        }
      }
    }
  }
}

int main(int argc, char **argv) {
  FILE *fp;
  long total_lines = 0;
  long top_line = 0;
  int eof_reached = 0;

  if (argc >= 2 && argv[1] &&
      (strcmp(argv[1], "--help") == 0 || strcmp(argv[1], "-h") == 0)) {
    printf("USAGE: MORE <file>\n");
    printf("Page through a text file (80x24, 512-line history).\n");
    printf("Keys: Space/PgDn=next page, b/PgUp=prev page,\n");
    printf("      Enter/Down/j=down 1, Up/k=up 1, q=quit\n");
    return 0;
  }

  if (argc < 2 || !argv[1] || !argv[1][0]) {
    printf("USAGE: MORE <file>\n");
    return 1;
  }

  fp = fopen(argv[1], "rb");
  if (!fp) {
    printf("CANNOT OPEN: %s\n", argv[1]);
    return 1;
  }

  ensure_lines(fp, PAGE_LINES, &total_lines, &eof_reached);
  if (total_lines == 0) {
    fclose(fp);
    return 0;
  }

  redraw(top_line, total_lines, eof_reached);

  for (;;) {
    int act = wait_action();
    long new_top = top_line;
    long oldest;
    long max_top;

    if (act == ACT_QUIT) {
      break;
    }

    if (act == ACT_DOWN1) {
      new_top = top_line + 1;
    } else if (act == ACT_PGDN) {
      new_top = top_line + PAGE_LINES;
    } else if (act == ACT_UP1) {
      new_top = top_line - 1;
    } else if (act == ACT_PGUP) {
      new_top = top_line - PAGE_LINES;
    }

    if (new_top > top_line) {
      ensure_lines(fp, new_top + PAGE_LINES, &total_lines, &eof_reached);
      max_top = (total_lines > PAGE_LINES) ? (total_lines - PAGE_LINES) : 0;
      if (new_top > max_top) {
        new_top = max_top;
      }
    } else if (new_top < top_line) {
      oldest = (total_lines > HIST_LINES) ? (total_lines - HIST_LINES) : 0;
      if (new_top < oldest) {
        new_top = oldest;
      }
    }

    if (new_top != top_line) {
      top_line = new_top;
      redraw(top_line, total_lines, eof_reached);
    }
  }

  /* Clear status line and leave cursor on a fresh line for SD> */
  uart_puts("\r\x1b[K\r\n");
  fclose(fp);
  return 0;
}
