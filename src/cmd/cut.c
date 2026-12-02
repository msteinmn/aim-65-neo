#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include <stdint.h>
#include <aim65neo/monitor.h>
#include <aim65neo/sddos.h>

#define IO_BUF_SIZE   512
#define MAX_LINE_LEN  511
#define MAX_COLS      512
#define MAX_PATH_LEN  80

enum {
  MODE_NONE  = 0,
  MODE_BYTES = 1,
  MODE_FIELD = 2
};

/* All file-scope globals remain zero-initialized (zfar BSS only) */
static unsigned char io_buf[IO_BUF_SIZE];
static char line_buf[MAX_LINE_LEN + 1];
static char out_buf[MAX_LINE_LEN + 1];
static char dir_path_buf[MAX_PATH_LEN];
static char full_path_buf[MAX_PATH_LEN];
static char out_delim_buf[32];
static char default_out_delim[2];

static uint8_t sel_bits[MAX_COLS / 8];
static uint16_t open_end_from;
static uint16_t max_sel;

static uint8_t opt_mode;
static uint8_t opt_only_delimited;
static char opt_delim;
static const char *opt_out_delim;
static size_t opt_out_delim_len;

static int has_wildcard(const char *s) {
  while (*s) {
    if (*s == '*' || *s == '?') {
      return 1;
    }
    s++;
  }
  return 0;
}

static int glob_match(const char *pat, const char *str) {
  const char *star_p = NULL;
  const char *star_s = NULL;

  while (*str) {
    char pc = *pat;
    char sc = *str;
    if (pc >= 'a' && pc <= 'z') pc = (char)(pc - 0x20);
    if (sc >= 'a' && sc <= 'z') sc = (char)(sc - 0x20);

    if (pc == '*') {
      star_p = pat++;
      star_s = str;
    } else if (pc == '?' || pc == sc) {
      pat++;
      str++;
    } else if (star_p) {
      pat = star_p + 1;
      str = ++star_s;
    } else {
      return 0;
    }
  }
  while (*pat == '*') {
    pat++;
  }
  return (*pat == '\0');
}

static void join_path(char *dst, size_t dst_sz, const char *dir, const char *name) {
  size_t pos = 0;
  if (dir && dir[0] != '\0') {
    while (*dir && pos + 1 < dst_sz) {
      dst[pos++] = *dir++;
    }
    if (pos > 0 && dst[pos - 1] != '/' && pos + 1 < dst_sz) {
      dst[pos++] = '/';
    }
  }
  while (*name && pos + 1 < dst_sz) {
    dst[pos++] = *name++;
  }
  dst[pos] = '\0';
}

static void set_range(uint16_t lo, uint16_t hi) {
  uint16_t idx;
  if (lo < 1) lo = 1;
  if (hi > MAX_COLS) hi = MAX_COLS;
  if (hi > max_sel) {
    max_sel = hi;
  }
  for (idx = lo; idx <= hi; idx++) {
    uint16_t z = (uint16_t)(idx - 1);
    sel_bits[z >> 3] |= (uint8_t)(1U << (z & 7));
  }
}

static int is_selected(uint16_t pos1) {
  uint16_t z;
  if (pos1 == 0) {
    return 0;
  }
  if (open_end_from > 0 && pos1 >= open_end_from) {
    return 1;
  }
  if (pos1 > max_sel) {
    return 0;
  }
  z = (uint16_t)(pos1 - 1);
  return (sel_bits[z >> 3] & (uint8_t)(1U << (z & 7))) != 0;
}

static int parse_u16(const char **pp, uint16_t *out) {
  const char *p = *pp;
  uint32_t v = 0;
  if (*p < '0' || *p > '9') {
    return 0;
  }
  while (*p >= '0' && *p <= '9') {
    v = v * 10UL + (uint32_t)(*p - '0');
    if (v > 65535UL) {
      v = 65535UL;
    }
    p++;
  }
  if (v == 0) {
    return 0;
  }
  *out = (uint16_t)v;
  *pp = p;
  return 1;
}

static int parse_list(const char *spec) {
  const char *p = spec;
  if (*p == '\0') {
    return 0;
  }
  for (;;) {
    uint16_t lo = 0;
    uint16_t hi = 0;

    if (*p == '-') {
      /* -M */
      p++;
      if (!parse_u16(&p, &hi)) {
        return 0;
      }
      set_range(1, hi);
    } else {
      if (!parse_u16(&p, &lo)) {
        return 0;
      }
      if (*p == '-') {
        p++;
        if (*p == '\0' || *p == ',') {
          /* N- */
          if (open_end_from == 0 || lo < open_end_from) {
            open_end_from = lo;
          }
        } else {
          /* N-M */
          if (!parse_u16(&p, &hi) || hi < lo) {
            return 0;
          }
          set_range(lo, hi);
        }
      } else {
        /* N */
        set_range(lo, lo);
      }
    }

    if (*p == '\0') {
      return 1;
    }
    if (*p != ',') {
      return 0;
    }
    p++;
    if (*p == '\0') {
      return 0;
    }
  }
}

static void out_append(size_t *out_len, const char *src, size_t n) {
  while (n > 0) {
    size_t avail = MAX_LINE_LEN - *out_len;
    if (avail == 0) {
      fwrite(out_buf, 1, *out_len, stdout);
      *out_len = 0;
      avail = MAX_LINE_LEN;
    }
    {
      size_t chunk = (n < avail) ? n : avail;
      memcpy(out_buf + *out_len, src, chunk);
      *out_len += chunk;
      src += chunk;
      n -= chunk;
    }
  }
}

static void process_line(const char *line, size_t llen) {
  if (opt_mode == MODE_BYTES) {
    size_t limit = llen;
    size_t i;
    size_t out_len = 0;

    if (open_end_from == 0 && (size_t)max_sel < limit) {
      limit = (size_t)max_sel;
    }
    for (i = 0; i < limit; i++) {
      if (is_selected((uint16_t)(i + 1))) {
        out_buf[out_len++] = line[i];
      }
    }
    out_buf[out_len] = '\0';
    puts(out_buf);
    return;
  }

  /* MODE_FIELD */
  if (memchr(line, opt_delim, llen) == NULL) {
    if (!opt_only_delimited) {
      puts(line);
    }
    return;
  }

  {
    size_t start = 0;
    size_t i = 0;
    size_t out_len = 0;
    uint16_t field_idx = 1;
    int printed_any = 0;

    for (;;) {
      if (i == llen || line[i] == opt_delim) {
        if (is_selected(field_idx)) {
          if (printed_any && opt_out_delim_len > 0) {
            out_append(&out_len, opt_out_delim, opt_out_delim_len);
          }
          if (i > start) {
            out_append(&out_len, line + start, i - start);
          }
          printed_any = 1;
        }
        if (i == llen) {
          break;
        }
        field_idx++;
        if (open_end_from == 0 && field_idx > max_sel) {
          break;
        }
        start = i + 1;
      }
      i++;
    }
    out_buf[out_len] = '\0';
    puts(out_buf);
  }
}

static int cut_file(const char *path) {
  FILE *fp = fopen(path, "rb");
  size_t nread;
  size_t llen = 0;
  int saw_byte = 0;

  if (!fp) {
    printf("CANNOT OPEN: %s\n", path);
    return 0;
  }

  while ((nread = fread(io_buf, 1, IO_BUF_SIZE, fp)) > 0) {
    size_t i;
    saw_byte = 1;
    for (i = 0; i < nread; i++) {
      unsigned char ch = io_buf[i];
      if (ch == '\r') {
        continue;
      }
      if (ch == '\n') {
        line_buf[llen] = '\0';
        process_line(line_buf, llen);
        llen = 0;
      } else if (llen < MAX_LINE_LEN) {
        line_buf[llen++] = (char)ch;
      }
    }
  }

  if (saw_byte && llen > 0) {
    line_buf[llen] = '\0';
    process_line(line_buf, llen);
  }

  fclose(fp);
  return 1;
}

static const char *strip_outer_quotes(const char *s, char *buf, size_t buf_sz) {
  size_t len = strlen(s);
  if (len >= 2 && ((s[0] == '\'' && s[len - 1] == '\'') ||
                   (s[0] == '"' && s[len - 1] == '"'))) {
    size_t inner = len - 2;
    if (inner >= buf_sz) {
      inner = buf_sz - 1;
    }
    memcpy(buf, s + 1, inner);
    buf[inner] = '\0';
    return buf;
  }
  return s;
}

static char parse_delim_char(const char *s) {
  char tmp[8];
  const char *u = strip_outer_quotes(s, tmp, sizeof(tmp));
  if (u[0] == '\\' && u[1] == 't' && u[2] == '\0') {
    return '\t';
  }
  if (u[0] != '\0' && u[1] == '\0') {
    return u[0];
  }
  return '\0';
}

static void print_usage(void) {
  puts("USAGE: CUT -b|-c|-f <list> [-d delim] [-s] [-o out_delim] <file...>");
  puts("  -b, -c LIST   select byte/char positions (e.g. 1,3-5,8-)");
  puts("  -f LIST       select delimited fields (default TAB)");
  puts("  -d DELIM      single-char field delimiter (supports \\t)");
  puts("  -s            skip lines without delimiter (-f only)");
  puts("  -o STR        output field separator string");
}

int main(int argc, char **argv) {
  int i = 1;
  int any_error = 0;
  int has_delim_opt = 0;

  opt_delim = '\t';

  while (i < argc) {
    const char *arg = argv[i];
    if (strcmp(arg, "--help") == 0 || strcmp(arg, "-h") == 0) {
      print_usage();
      return 0;
    }
    if (strcmp(arg, "--") == 0) {
      i++;
      break;
    }
    if (strncmp(arg, "--output-delimiter=", 19) == 0) {
      opt_out_delim = strip_outer_quotes(arg + 19, out_delim_buf, sizeof(out_delim_buf));
      i++;
      continue;
    }
    if (arg[0] == '-' && arg[1] != '\0') {
      const char *f = arg + 1;
      while (*f) {
        char ch = *f++;
        if (ch == 'b' || ch == 'c') {
          const char *spec = (*f != '\0') ? f : (++i < argc ? argv[i] : NULL);
          if (opt_mode != MODE_NONE || !spec || !parse_list(spec)) {
            print_usage();
            return 2;
          }
          opt_mode = MODE_BYTES;
          break;
        } else if (ch == 'f') {
          const char *spec = (*f != '\0') ? f : (++i < argc ? argv[i] : NULL);
          if (opt_mode != MODE_NONE || !spec || !parse_list(spec)) {
            print_usage();
            return 2;
          }
          opt_mode = MODE_FIELD;
          break;
        } else if (ch == 'd') {
          const char *dstr = (*f != '\0') ? f : (++i < argc ? argv[i] : NULL);
          char dch = dstr ? parse_delim_char(dstr) : '\0';
          if (dch == '\0') {
            puts("BAD DELIMITER");
            return 2;
          }
          opt_delim = dch;
          has_delim_opt = 1;
          break;
        } else if (ch == 'o') {
          const char *ostr = (*f != '\0') ? f : (++i < argc ? argv[i] : NULL);
          if (!ostr) {
            print_usage();
            return 2;
          }
          opt_out_delim = strip_outer_quotes(ostr, out_delim_buf, sizeof(out_delim_buf));
          break;
        } else if (ch == 's') {
          opt_only_delimited = 1;
        } else if (ch == 'n') {
          /* POSIX -n (no-split multibyte): no-op on ASCII */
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

  if (opt_mode == MODE_NONE || i >= argc) {
    print_usage();
    return 2;
  }
  if (opt_mode != MODE_FIELD && (opt_only_delimited || has_delim_opt)) {
    puts("-d AND -s REQUIRE -f");
    return 2;
  }

  if (!opt_out_delim) {
    default_out_delim[0] = opt_delim;
    default_out_delim[1] = '\0';
    opt_out_delim = default_out_delim;
  }
  opt_out_delim_len = strlen(opt_out_delim);

  for (; i < argc; i++) {
    const char *spec = argv[i];
    if (!has_wildcard(spec)) {
      if (!cut_file(spec)) {
        any_error = 1;
      }
    } else {
      const char *leaf = spec;
      const char *slash = NULL;
      const char *p = spec;
      sd_dirent_t ent;
      int matched_files = 0;

      while (*p) {
        if (*p == '/' || *p == '\\') {
          slash = p;
        }
        p++;
      }

      if (slash) {
        size_t dlen = (size_t)(slash - spec);
        if (dlen == 0) {
          dir_path_buf[0] = '/';
          dir_path_buf[1] = '\0';
        } else {
          if (dlen >= MAX_PATH_LEN) dlen = MAX_PATH_LEN - 1;
          memcpy(dir_path_buf, spec, dlen);
          dir_path_buf[dlen] = '\0';
        }
        leaf = slash + 1;
      } else {
        dir_path_buf[0] = '\0';
      }

      if (sd_opendir(dir_path_buf) != 0) {
        printf("NOT FOUND: %s\n", spec);
        any_error = 1;
        continue;
      }

      while (sd_readdir(&ent) > 0) {
        if ((ent.attr & 0x10) || ent.name[0] == '.') {
          continue;
        }
        if (!glob_match(leaf, ent.name)) {
          continue;
        }
        matched_files++;
        join_path(full_path_buf, sizeof(full_path_buf), slash ? dir_path_buf : NULL, ent.name);
        if (!cut_file(full_path_buf)) {
          any_error = 1;
        }
      }
      sd_closedir();

      if (matched_files == 0) {
        printf("NOT FOUND: %s\n", spec);
        any_error = 1;
      }
    }
  }

  return any_error ? 2 : 0;
}
