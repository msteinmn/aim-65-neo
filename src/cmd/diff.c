#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include <stdint.h>
#include <aim65neo/monitor.h>
#include <aim65neo/sddos.h>

#define IO_BUF_SIZE    512
#define MAX_LINE_LEN   255
#define WIN_LINES      64
#define MAX_CTX        8
#define MAX_PATH_LEN   80

/* All file-scope globals remain zero-initialized (zfar BSS only) */
typedef struct {
  FILE *fp;
  unsigned char io_buf[IO_BUF_SIZE];
  size_t io_pos;
  size_t io_len;
  int eof;
  unsigned long total_read;
  /* Ring buffer of up to WIN_LINES buffered lookahead lines */
  char lines[WIN_LINES][MAX_LINE_LEN + 1];
  uint16_t hashes[WIN_LINES];
  unsigned long lnums[WIN_LINES];
  uint8_t is_blank[WIN_LINES];
  uint8_t head;
  uint8_t count;
} stream_win_t;

static stream_win_t s1;
static stream_win_t s2;

/* Rolling pre-context ring for unified (-u) output */
static char pre_ctx[MAX_CTX][MAX_LINE_LEN + 1];
static uint8_t pre_ctx_head;
static uint8_t pre_ctx_count;

static char canon_a[MAX_LINE_LEN + 1];
static char canon_b[MAX_LINE_LEN + 1];
static char resolved_path2[MAX_PATH_LEN];

static uint8_t opt_unified;
static uint8_t opt_brief;
static uint8_t opt_icase;
static uint8_t opt_ignore_all_ws;
static uint8_t opt_ignore_ws_change;
static uint8_t opt_ignore_blank;
static uint8_t opt_has_norm;
static uint8_t opt_ctx_lines;
static uint8_t unified_hdr_printed;
static const char *g_file1;
static const char *g_file2;
static uint8_t hunk_skip1;
static uint8_t hunk_skip2;
static uint8_t hunk_post_ctx;

static void print_ulong(unsigned long v) {
  char buf[12];
  int i = 0;
  if (v == 0) {
    putchar('0');
    return;
  }
  while (v > 0) {
    buf[i++] = (char)('0' + (v % 10UL));
    v /= 10UL;
  }
  while (i > 0) {
    putchar(buf[--i]);
  }
}

static void print_range(unsigned long start, unsigned long count) {
  if (count <= 1) {
    print_ulong(start);
  } else {
    print_ulong(start);
    putchar(',');
    print_ulong(start + count - 1UL);
  }
}

static void print_u_range(unsigned long start, unsigned long count) {
  if (count == 0) {
    print_ulong(start);
    fputs(",0", stdout);
  } else if (count == 1) {
    print_ulong(start);
  } else {
    print_ulong(start);
    putchar(',');
    print_ulong(count);
  }
}

static size_t canonicalize(const char *src, char *dst, int *out_blank) {
  size_t out = 0;
  int blank = 1;
  int pending_ws = 0;
  const char *p = src;

  while (*p != '\0') {
    char c = *p++;
    if (c == ' ' || c == '\t') {
      if (opt_ignore_all_ws) {
        continue;
      }
      if (opt_ignore_ws_change) {
        if (out > 0) {
          pending_ws = 1;
        }
        continue;
      }
      dst[out++] = c;
    } else {
      blank = 0;
      if (pending_ws) {
        dst[out++] = ' ';
        pending_ws = 0;
      }
      if (opt_icase && c >= 'A' && c <= 'Z') {
        c = (char)(c + 0x20);
      }
      dst[out++] = c;
    }
  }
  dst[out] = '\0';
  if (out_blank) {
    *out_blank = blank;
  }
  return out;
}

/* Native 16-bit shift-add hash (fast on 65C816, zero 32-bit multiplies) */
static uint16_t hash_str16(const char *s, size_t len) {
  uint16_t h = 5381U;
  size_t i;
  for (i = 0; i < len; i++) {
    h = (uint16_t)(((h << 5) + h) ^ (uint8_t)s[i]);
  }
  return h;
}

static int read_next_into_slot(stream_win_t *sw, uint8_t slot) {
  size_t llen = 0;
  int saw_byte = 0;
  int blank = 1;
  uint16_t raw_hash = 5381U;
  char *dst = sw->lines[slot];

  for (;;) {
    if (sw->io_pos >= sw->io_len) {
      if (sw->eof) {
        break;
      }
      sw->io_len = fread(sw->io_buf, 1, IO_BUF_SIZE, sw->fp);
      sw->io_pos = 0;
      if (sw->io_len == 0) {
        sw->eof = 1;
        break;
      }
    }
    {
      unsigned char ch = sw->io_buf[sw->io_pos++];
      saw_byte = 1;
      if (ch == '\r') {
        continue;
      }
      if (ch == '\n') {
        dst[llen] = '\0';
        sw->total_read++;
        sw->lnums[slot] = sw->total_read;
        if (opt_has_norm) {
          size_t clen = canonicalize(dst, canon_a, &blank);
          sw->hashes[slot] = hash_str16(canon_a, clen);
        } else {
          sw->hashes[slot] = raw_hash;
        }
        sw->is_blank[slot] = (uint8_t)blank;
        return 1;
      }
      if (llen < MAX_LINE_LEN) {
        dst[llen++] = (char)ch;
        if (!opt_has_norm) {
          raw_hash = (uint16_t)(((raw_hash << 5) + raw_hash) ^ ch);
          if (ch != ' ' && ch != '\t') {
            blank = 0;
          }
        }
      }
    }
  }

  if (saw_byte) {
    dst[llen] = '\0';
    sw->total_read++;
    sw->lnums[slot] = sw->total_read;
    if (opt_has_norm) {
      size_t clen = canonicalize(dst, canon_a, &blank);
      sw->hashes[slot] = hash_str16(canon_a, clen);
    } else {
      sw->hashes[slot] = raw_hash;
    }
    sw->is_blank[slot] = (uint8_t)blank;
    return 1;
  }
  return 0;
}

static void win_fill(stream_win_t *sw) {
  while (sw->count < WIN_LINES && !sw->eof) {
    uint8_t slot = (uint8_t)((sw->head + sw->count) & (WIN_LINES - 1));
    if (!read_next_into_slot(sw, slot)) {
      break;
    }
    sw->count++;
  }
}

static uint8_t win_slot(const stream_win_t *sw, uint8_t offset) {
  return (uint8_t)((sw->head + offset) & (WIN_LINES - 1));
}

static void win_consume(stream_win_t *sw, uint8_t n) {
  if (n > sw->count) {
    n = sw->count;
  }
  sw->head = (uint8_t)((sw->head + n) & (WIN_LINES - 1));
  sw->count = (uint8_t)(sw->count - n);
}

static int lines_equal_at(const stream_win_t *a, uint8_t off_a,
                          const stream_win_t *b, uint8_t off_b) {
  uint8_t sa = win_slot(a, off_a);
  uint8_t sb = win_slot(b, off_b);

  if (a->hashes[sa] != b->hashes[sb]) {
    return 0;
  }
  if (!opt_has_norm) {
    return strcmp(a->lines[sa], b->lines[sb]) == 0;
  }
  canonicalize(a->lines[sa], canon_a, NULL);
  canonicalize(b->lines[sb], canon_b, NULL);
  return strcmp(canon_a, canon_b) == 0;
}

static void push_pre_ctx(const char *line) {
  uint8_t slot;
  if (opt_ctx_lines == 0) {
    return;
  }
  if (pre_ctx_count < opt_ctx_lines) {
    slot = (uint8_t)((pre_ctx_head + pre_ctx_count) % MAX_CTX);
    pre_ctx_count++;
  } else {
    slot = pre_ctx_head;
    pre_ctx_head = (uint8_t)((pre_ctx_head + 1) % MAX_CTX);
  }
  strcpy(pre_ctx[slot], line);
}

static int hunk_all_blank(uint8_t skip1, uint8_t skip2) {
  uint8_t i;
  for (i = 0; i < skip1; i++) {
    if (!s1.is_blank[win_slot(&s1, i)]) {
      return 0;
    }
  }
  for (i = 0; i < skip2; i++) {
    if (!s2.is_blank[win_slot(&s2, i)]) {
      return 0;
    }
  }
  return 1;
}

static void emit_hunk(unsigned long base1, unsigned long base2) {
  uint8_t skip1 = hunk_skip1;
  uint8_t skip2 = hunk_skip2;
  uint8_t post_ctx = hunk_post_ctx;
  uint8_t i;

  if (opt_unified) {
    unsigned long u_start1 = base1 - pre_ctx_count;
    unsigned long u_start2 = base2 - pre_ctx_count;
    unsigned long u_len1 = (unsigned long)pre_ctx_count + skip1 + post_ctx;
    unsigned long u_len2 = (unsigned long)pre_ctx_count + skip2 + post_ctx;

    if (!unified_hdr_printed) {
      printf("--- %s\n", g_file1);
      printf("+++ %s\n", g_file2);
      unified_hdr_printed = 1;
    }
    if (u_len1 == 0 && u_start1 > 0) u_start1--;
    if (u_len2 == 0 && u_start2 > 0) u_start2--;

    fputs("@@ -", stdout);
    print_u_range(u_start1, u_len1);
    fputs(" +", stdout);
    print_u_range(u_start2, u_len2);
    puts(" @@");

    for (i = 0; i < pre_ctx_count; i++) {
      uint8_t slot = (uint8_t)((pre_ctx_head + i) % MAX_CTX);
      putchar(' ');
      puts(pre_ctx[slot]);
    }
    for (i = 0; i < skip1; i++) {
      putchar('-');
      puts(s1.lines[win_slot(&s1, i)]);
    }
    for (i = 0; i < skip2; i++) {
      putchar('+');
      puts(s2.lines[win_slot(&s2, i)]);
    }
    for (i = 0; i < post_ctx; i++) {
      putchar(' ');
      puts(s1.lines[win_slot(&s1, (uint8_t)(skip1 + i))]);
    }
    return;
  }

  /* Normal ed-style hunk */
  if (skip1 == 0) {
    print_ulong(base1 - 1UL);
    putchar('a');
    print_range(base2, skip2);
    putchar('\n');
    for (i = 0; i < skip2; i++) {
      fputs("> ", stdout);
      puts(s2.lines[win_slot(&s2, i)]);
    }
  } else if (skip2 == 0) {
    print_range(base1, skip1);
    putchar('d');
    print_ulong(base2 - 1UL);
    putchar('\n');
    for (i = 0; i < skip1; i++) {
      fputs("< ", stdout);
      puts(s1.lines[win_slot(&s1, i)]);
    }
  } else {
    print_range(base1, skip1);
    putchar('c');
    print_range(base2, skip2);
    putchar('\n');
    for (i = 0; i < skip1; i++) {
      fputs("< ", stdout);
      puts(s1.lines[win_slot(&s1, i)]);
    }
    puts("---");
    for (i = 0; i < skip2; i++) {
      fputs("> ", stdout);
      puts(s2.lines[win_slot(&s2, i)]);
    }
  }
}

/* Find lowest-cost (skip1, skip2) synchronization point in current 64-line windows */
static void find_sync(void) {
  uint8_t best_d = 255;
  uint8_t best_i = s1.count;
  uint8_t best_j = s2.count;
  uint8_t d;
  uint8_t max_d;

  if (s1.count == 0 || s2.count == 0) {
    hunk_skip1 = s1.count;
    hunk_skip2 = s2.count;
    return;
  }

  max_d = (uint8_t)(s1.count + s2.count);
  for (d = 1; d <= max_d; d++) {
    uint8_t i_min = (d > s2.count) ? (uint8_t)(d - s2.count) : 0;
    uint8_t i_max = (d < s1.count) ? d : s1.count;
    uint8_t i;

    if (d >= best_d) {
      break;
    }
    for (i = i_min; i <= i_max; i++) {
      uint8_t j = (uint8_t)(d - i);
      if (i < s1.count && j < s2.count && lines_equal_at(&s1, i, &s2, j)) {
        int strong = 0;
        if (i + 1 >= s1.count || j + 1 >= s2.count) {
          strong = 1;
        } else if (lines_equal_at(&s1, (uint8_t)(i + 1), &s2, (uint8_t)(j + 1))) {
          strong = 1;
        }
        if (strong) {
          best_d = d;
          best_i = i;
          best_j = j;
          break;
        }
      }
    }
  }

  hunk_skip1 = best_i;
  hunk_skip2 = best_j;
}

static int fast_raw_equal(FILE *f1, FILE *f2) {
  for (;;) {
    size_t n1 = fread(s1.io_buf, 1, IO_BUF_SIZE, f1);
    size_t n2 = fread(s2.io_buf, 1, IO_BUF_SIZE, f2);
    if (n1 != n2) {
      return 0;
    }
    if (n1 == 0) {
      return 1;
    }
    if (memcmp(s1.io_buf, s2.io_buf, n1) != 0) {
      return 0;
    }
  }
}

static const char *path_basename(const char *path) {
  const char *base = path;
  const char *p = path;
  while (*p) {
    if (*p == '/' || *p == '\\') {
      if (p[1] != '\0') {
        base = p + 1;
      }
    }
    p++;
  }
  return base;
}

static const char *resolve_second_path(const char *f1, const char *f2) {
  size_t len = strlen(f2);
  if (len > 0 && sd_opendir(f2) == 0) {
    const char *base = path_basename(f1);
    size_t pos = 0;
    sd_closedir();

    while (f2[pos] != '\0' && pos + 1 < MAX_PATH_LEN) {
      resolved_path2[pos] = f2[pos];
      pos++;
    }
    if (pos > 0 && resolved_path2[pos - 1] != '/' && pos + 1 < MAX_PATH_LEN) {
      resolved_path2[pos++] = '/';
    }
    while (*base != '\0' && pos + 1 < MAX_PATH_LEN) {
      resolved_path2[pos++] = *base++;
    }
    resolved_path2[pos] = '\0';
    return resolved_path2;
  }
  return f2;
}

static void print_usage(void) {
  puts("USAGE: DIFF [-u] [-q] [-i] [-w] [-b] [-B] [-U N] <file1> <file2>");
  puts("  -u, -U N   unified diff format (default 3 context lines)");
  puts("  -q         brief mode (report only whether files differ)");
  puts("  -i         ignore case differences");
  puts("  -w         ignore all whitespace");
  puts("  -b         ignore changes in amount of whitespace");
  puts("  -B         ignore changes whose lines are all blank");
}

int main(int argc, char **argv) {
  int i = 1;
  const char *file1;
  const char *file2;
  int differ = 0;

  opt_ctx_lines = 3;

  while (i < argc) {
    const char *arg = argv[i];
    if (strcmp(arg, "--help") == 0 || strcmp(arg, "-h") == 0) {
      print_usage();
      return 0;
    }
    if (strcmp(arg, "--brief") == 0) {
      opt_brief = 1;
      i++;
      continue;
    }
    if (strcmp(arg, "--unified") == 0) {
      opt_unified = 1;
      i++;
      continue;
    }
    if (strcmp(arg, "--") == 0) {
      i++;
      break;
    }
    if (arg[0] == '-' && arg[1] != '\0') {
      const char *f = arg + 1;
      while (*f) {
        char ch = *f++;
        if (ch == 'u') {
          opt_unified = 1;
        } else if (ch == 'U') {
          const char *num = (*f != '\0') ? f : (++i < argc ? argv[i] : NULL);
          int v = num ? atoi(num) : -1;
          if (v < 0 || v > MAX_CTX) {
            puts("BAD -U CONTEXT (0..8)");
            return 2;
          }
          opt_unified = 1;
          opt_ctx_lines = (uint8_t)v;
          break;
        } else if (ch == 'q') {
          opt_brief = 1;
        } else if (ch == 'i') {
          opt_icase = 1;
        } else if (ch == 'w') {
          opt_ignore_all_ws = 1;
        } else if (ch == 'b') {
          opt_ignore_ws_change = 1;
        } else if (ch == 'B') {
          opt_ignore_blank = 1;
        } else {
          print_usage();
          return 2;
        }
      }
      i++;
    } else {
      break;
    }
  }

  if (argc - i != 2) {
    print_usage();
    return 2;
  }

  opt_has_norm = (uint8_t)(opt_icase | opt_ignore_all_ws | opt_ignore_ws_change);

  file1 = argv[i];
  file2 = resolve_second_path(file1, argv[i + 1]);
  g_file1 = file1;
  g_file2 = file2;

  s1.fp = fopen(file1, "rb");
  if (!s1.fp) {
    printf("CANNOT OPEN: %s\n", file1);
    return 2;
  }
  s2.fp = fopen(file2, "rb");
  if (!s2.fp) {
    fclose(s1.fp);
    printf("CANNOT OPEN: %s\n", file2);
    return 2;
  }

  /* Fast raw byte compare when -q is used without text-normalization flags */
  if (opt_brief && !opt_has_norm && !opt_ignore_blank) {
    int eq = fast_raw_equal(s1.fp, s2.fp);
    fclose(s1.fp);
    fclose(s2.fp);
    if (!eq) {
      printf("FILES %s AND %s DIFFER\n", file1, file2);
      return 1;
    }
    return 0;
  }

  for (;;) {
    win_fill(&s1);
    win_fill(&s2);

    if (s1.count == 0 && s2.count == 0) {
      break;
    }

    if (s1.count > 0 && s2.count > 0 && lines_equal_at(&s1, 0, &s2, 0)) {
      if (opt_unified) {
        push_pre_ctx(s1.lines[win_slot(&s1, 0)]);
      }
      win_consume(&s1, 1);
      win_consume(&s2, 1);
      continue;
    }

    /* Mismatch detected: find resynchronization point in lookahead windows */
    {
      unsigned long base1 = (s1.count > 0) ? s1.lnums[win_slot(&s1, 0)] : (s1.total_read + 1UL);
      unsigned long base2 = (s2.count > 0) ? s2.lnums[win_slot(&s2, 0)] : (s2.total_read + 1UL);

      find_sync();

      if (opt_ignore_blank && hunk_all_blank(hunk_skip1, hunk_skip2)) {
        uint8_t k;
        for (k = 0; k < hunk_skip1 && k < hunk_skip2; k++) {
          if (opt_unified) {
            push_pre_ctx(s1.lines[win_slot(&s1, k)]);
          }
        }
        win_consume(&s1, hunk_skip1);
        win_consume(&s2, hunk_skip2);
        continue;
      }

      differ = 1;
      if (opt_brief) {
        fclose(s1.fp);
        fclose(s2.fp);
        printf("FILES %s AND %s DIFFER\n", file1, file2);
        return 1;
      }

      {
        uint8_t post_ctx = 0;
        if (opt_unified && opt_ctx_lines > 0) {
          uint8_t avail1 = (uint8_t)(s1.count - hunk_skip1);
          uint8_t avail2 = (uint8_t)(s2.count - hunk_skip2);
          uint8_t max_post = (avail1 < avail2) ? avail1 : avail2;
          if (max_post > opt_ctx_lines) {
            max_post = opt_ctx_lines;
          }
          while (post_ctx < max_post &&
                 lines_equal_at(&s1, (uint8_t)(hunk_skip1 + post_ctx),
                                &s2, (uint8_t)(hunk_skip2 + post_ctx))) {
            post_ctx++;
          }
        }
        hunk_post_ctx = post_ctx;

        emit_hunk(base1, base2);

        win_consume(&s1, (uint8_t)(hunk_skip1 + post_ctx));
        win_consume(&s2, (uint8_t)(hunk_skip2 + post_ctx));
        pre_ctx_head = 0;
        pre_ctx_count = 0;
      }
    }
  }

  fclose(s1.fp);
  fclose(s2.fp);
  return differ ? 1 : 0;
}
