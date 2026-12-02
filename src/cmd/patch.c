#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include <stdint.h>
#include <aim65neo/monitor.h>
#include <aim65neo/sddos.h>

#define IO_BUF_SIZE   512
#define MAX_LINE_LEN  160
#define WIN_LINES     16
#define MAX_HUNK_OPS  48
#define MAX_PATH_LEN  80

typedef struct {
  FILE *fp;
  unsigned char io_buf[IO_BUF_SIZE];
  size_t io_pos;
  size_t io_len;
  int eof;
  unsigned long line_num;
  char lines[WIN_LINES][MAX_LINE_LEN + 1];
  uint8_t head;
  uint8_t count;
} orig_stream_t;

typedef struct {
  FILE *fp;
  unsigned char io_buf[IO_BUF_SIZE];
  size_t io_pos;
  size_t io_len;
  int eof;
  int has_pushback;
  char pushback[MAX_LINE_LEN + 2];
} patch_stream_t;

static orig_stream_t orig_s;
static patch_stream_t patch_s;
static FILE *out_fp;
static unsigned char out_io_buf[IO_BUF_SIZE];

/* Hunk storage in static BSS (avoids large stack frames on 65C816) */
static char hunk_op[MAX_HUNK_OPS];
static char hunk_text[MAX_HUNK_OPS][MAX_LINE_LEN + 1];
static uint8_t hunk_op_count;
static unsigned long hunk_old_start;
static unsigned long hunk_old_len;
static unsigned long hunk_new_start;
static unsigned long hunk_new_len;
static uint8_t hunk_is_normal;
static char hunk_norm_cmd;

static char hdr_old_path[MAX_PATH_LEN];
static char hdr_new_path[MAX_PATH_LEN];
static char target_path[MAX_PATH_LEN];
static char tmp_path[MAX_PATH_LEN];
static char line_buf[MAX_LINE_LEN + 2];
static char scratch_line[MAX_LINE_LEN + 1];

static uint8_t opt_reverse;
static uint8_t opt_forward;
static uint8_t opt_dry_run;
static uint8_t opt_strip;
static const char *opt_out_file;
static const char *arg_orig_file;
static const char *arg_patch_file;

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

static void build_tmp_path(const char *orig, char *out) {
  size_t i = 0;
  size_t dir_len = 0;

  while (orig[i] != '\0') {
    if (orig[i] == '/' || orig[i] == '\\') {
      dir_len = i + 1;
    }
    i++;
  }
  if (dir_len > 0 && dir_len + 10 < MAX_PATH_LEN) {
    memcpy(out, orig, dir_len);
    strcpy(out + dir_len, "PATCH.TMP");
    return;
  }
  strcpy(out, "PATCH.TMP");
}

static int orig_read_raw_line(char *dst) {
  size_t len = 0;
  int saw = 0;

  for (;;) {
    if (orig_s.io_pos >= orig_s.io_len) {
      if (orig_s.eof) {
        break;
      }
      orig_s.io_len = fread(orig_s.io_buf, 1, IO_BUF_SIZE, orig_s.fp);
      orig_s.io_pos = 0;
      if (orig_s.io_len == 0) {
        orig_s.eof = 1;
        break;
      }
    }
    {
      unsigned char ch = orig_s.io_buf[orig_s.io_pos++];
      saw = 1;
      if (ch == '\r') {
        continue;
      }
      if (ch == '\n') {
        dst[len] = '\0';
        return 1;
      }
      if (len < MAX_LINE_LEN) {
        dst[len++] = (char)ch;
      }
    }
  }
  if (saw) {
    dst[len] = '\0';
    return 1;
  }
  return 0;
}

static void orig_win_fill(void) {
  while (orig_s.count < WIN_LINES && !orig_s.eof) {
    uint8_t slot = (uint8_t)((orig_s.head + orig_s.count) & (WIN_LINES - 1));
    if (!orig_read_raw_line(orig_s.lines[slot])) {
      break;
    }
    orig_s.count++;
  }
}

static uint8_t orig_win_slot(uint8_t off) {
  return (uint8_t)((orig_s.head + off) & (WIN_LINES - 1));
}

static void write_out_line(const char *s) {
  if (opt_dry_run || !out_fp) {
    return;
  }
  fputs(s, out_fp);
  fputc('\n', out_fp);
}

static void orig_consume_and_emit(uint8_t n, int emit) {
  while (n > 0 && orig_s.count > 0) {
    if (emit) {
      write_out_line(orig_s.lines[orig_s.head]);
    }
    orig_s.head = (uint8_t)((orig_s.head + 1) & (WIN_LINES - 1));
    orig_s.count--;
    orig_s.line_num++;
    n--;
  }
}

static int patch_next_line(char *dst) {
  size_t len = 0;
  int saw = 0;

  if (patch_s.has_pushback) {
    strcpy(dst, patch_s.pushback);
    patch_s.has_pushback = 0;
    return 1;
  }

  for (;;) {
    if (patch_s.io_pos >= patch_s.io_len) {
      if (patch_s.eof) {
        break;
      }
      patch_s.io_len = fread(patch_s.io_buf, 1, IO_BUF_SIZE, patch_s.fp);
      patch_s.io_pos = 0;
      if (patch_s.io_len == 0) {
        patch_s.eof = 1;
        break;
      }
    }
    {
      unsigned char ch = patch_s.io_buf[patch_s.io_pos++];
      saw = 1;
      if (ch == '\r') {
        continue;
      }
      if (ch == '\n') {
        dst[len] = '\0';
        return 1;
      }
      if (len < MAX_LINE_LEN) {
        dst[len++] = (char)ch;
      }
    }
  }
  if (saw) {
    dst[len] = '\0';
    return 1;
  }
  return 0;
}

static void patch_unread_line(const char *src) {
  strcpy(patch_s.pushback, src);
  patch_s.has_pushback = 1;
}

static void parse_header_filename(const char *hdr_line, char *out) {
  const char *p = hdr_line + 4;
  size_t i = 0;
  uint8_t stripped = 0;

  while (*p == ' ' || *p == '\t') {
    p++;
  }
  while (stripped < opt_strip) {
    const char *slash = strchr(p, '/');
    if (!slash) {
      break;
    }
    p = slash + 1;
    stripped++;
  }
  while (*p != '\0' && *p != '\t' && *p != ' ' && i + 1 < MAX_PATH_LEN) {
    out[i++] = *p++;
  }
  out[i] = '\0';
}

static int parse_ulong_ptr(const char **pp, unsigned long *out) {
  const char *p = *pp;
  unsigned long v = 0;
  if (*p < '0' || *p > '9') {
    return 0;
  }
  while (*p >= '0' && *p <= '9') {
    v = v * 10UL + (unsigned long)(*p - '0');
    p++;
  }
  *pp = p;
  *out = v;
  return 1;
}

/* Parse "@@ -l[,s] +l[,s] @@" */
static int parse_unified_header(const char *s) {
  const char *p = s;
  if (strncmp(p, "@@ -", 4) != 0) {
    return 0;
  }
  p += 4;
  if (!parse_ulong_ptr(&p, &hunk_old_start)) {
    return 0;
  }
  if (*p == ',') {
    p++;
    if (!parse_ulong_ptr(&p, &hunk_old_len)) {
      return 0;
    }
  } else {
    hunk_old_len = 1;
  }
  if (strncmp(p, " +", 2) != 0) {
    return 0;
  }
  p += 2;
  if (!parse_ulong_ptr(&p, &hunk_new_start)) {
    return 0;
  }
  if (*p == ',') {
    p++;
    if (!parse_ulong_ptr(&p, &hunk_new_len)) {
      return 0;
    }
  } else {
    hunk_new_len = 1;
  }
  return 1;
}

/* Parse "LaR", "LdR", or "LcR" */
static int parse_normal_header(const char *s) {
  const char *p = s;
  unsigned long s1, e1, s2, e2;
  char cmd;

  if (!parse_ulong_ptr(&p, &s1)) {
    return 0;
  }
  e1 = s1;
  if (*p == ',') {
    p++;
    if (!parse_ulong_ptr(&p, &e1)) {
      return 0;
    }
  }
  if (*p != 'a' && *p != 'd' && *p != 'c') {
    return 0;
  }
  cmd = *p++;
  if (!parse_ulong_ptr(&p, &s2)) {
    return 0;
  }
  e2 = s2;
  if (*p == ',') {
    p++;
    if (!parse_ulong_ptr(&p, &e2)) {
      return 0;
    }
  }
  if (*p != '\0') {
    return 0;
  }

  hunk_is_normal = 1;
  hunk_norm_cmd = cmd;
  hunk_old_start = s1;
  hunk_new_start = s2;
  hunk_old_len = 0UL;
  hunk_new_len = 0UL;
  if (cmd == 'd' || cmd == 'c') {
    if (e1 >= s1) {
      hunk_old_len = (e1 - s1) + 1UL;
    }
  }
  if (cmd == 'a' || cmd == 'c') {
    if (e2 >= s2) {
      hunk_new_len = (e2 - s2) + 1UL;
    }
  }
  return 1;
}

/* Read next hunk from patch_fp into static hunk_* globals.
 * Returns: 1 = hunk loaded, 0 = EOF, -1 = parse/overflow error */
static int read_next_hunk(void) {
  hunk_op_count = 0;
  hunk_is_normal = 0;

  while (patch_next_line(line_buf)) {
    if (strncmp(line_buf, "--- ", 4) == 0) {
      parse_header_filename(line_buf, hdr_old_path);
      continue;
    }
    if (strncmp(line_buf, "+++ ", 4) == 0) {
      parse_header_filename(line_buf, hdr_new_path);
      continue;
    }
    if (parse_unified_header(line_buf)) {
      unsigned long rem_old = hunk_old_len;
      unsigned long rem_new = hunk_new_len;

      while (rem_old > 0 || rem_new > 0) {
        char prefix;
        if (!patch_next_line(line_buf)) {
          return -1;
        }
        if (line_buf[0] == '\\') {
          continue;
        }
        prefix = line_buf[0];
        if (prefix == '\0') {
          prefix = ' ';
          line_buf[1] = '\0';
        }
        if (prefix != ' ' && prefix != '-' && prefix != '+') {
          return -1;
        }
        if (hunk_op_count >= MAX_HUNK_OPS) {
          puts("PATCH: HUNK TOO LARGE (MAX 48 LINES)");
          return -1;
        }
        hunk_op[hunk_op_count] = prefix;
        strcpy(hunk_text[hunk_op_count], line_buf + 1);
        hunk_op_count++;

        if (prefix == ' ') {
          if (rem_old == 0 || rem_new == 0) return -1;
          rem_old--;
          rem_new--;
        } else if (prefix == '-') {
          if (rem_old == 0) return -1;
          rem_old--;
        } else {
          if (rem_new == 0) return -1;
          rem_new--;
        }
      }
      return 1;
    }
    if (parse_normal_header(line_buf)) {
      unsigned long i;
      if (hunk_norm_cmd == 'd' || hunk_norm_cmd == 'c') {
        for (i = 0; i < hunk_old_len; i++) {
          if (!patch_next_line(line_buf) || strncmp(line_buf, "< ", 2) != 0) {
            return -1;
          }
          if (hunk_op_count >= MAX_HUNK_OPS) {
            puts("PATCH: HUNK TOO LARGE (MAX 48 LINES)");
            return -1;
          }
          hunk_op[hunk_op_count] = '-';
          strcpy(hunk_text[hunk_op_count], line_buf + 2);
          hunk_op_count++;
        }
      }
      if (hunk_norm_cmd == 'c') {
        if (!patch_next_line(line_buf) || strcmp(line_buf, "---") != 0) {
          return -1;
        }
      }
      if (hunk_norm_cmd == 'a' || hunk_norm_cmd == 'c') {
        for (i = 0; i < hunk_new_len; i++) {
          if (!patch_next_line(line_buf) || strncmp(line_buf, "> ", 2) != 0) {
            return -1;
          }
          if (hunk_op_count >= MAX_HUNK_OPS) {
            puts("PATCH: HUNK TOO LARGE (MAX 48 LINES)");
            return -1;
          }
          hunk_op[hunk_op_count] = '+';
          strcpy(hunk_text[hunk_op_count], line_buf + 2);
          hunk_op_count++;
        }
      }
      return 1;
    }
  }
  return 0;
}

/* Check if the expected lines match orig_s window starting at win_off.
 * When check_applied != 0, tests if the hunk's new-side lines are already present. */
static int hunk_matches_at(uint8_t win_off, int check_applied) {
  uint8_t i;
  uint8_t off = win_off;
  uint8_t matched_any = 0;
  char match_op = check_applied ? '+' : (opt_reverse ? '+' : '-');

  for (i = 0; i < hunk_op_count; i++) {
    char op = hunk_op[i];
    if (op == ' ' || op == match_op) {
      if (off >= orig_s.count) {
        return 0;
      }
      if (strcmp(orig_s.lines[orig_win_slot(off)], hunk_text[i]) != 0) {
        return 0;
      }
      off++;
      matched_any = 1;
    }
  }
  if (check_applied && !matched_any) {
    return 0;
  }
  return 1;
}

static void apply_hunk_at(uint8_t win_off) {
  uint8_t i;
  char del_op = opt_reverse ? '+' : '-';
  char add_op = opt_reverse ? '-' : '+';

  if (win_off > 0) {
    orig_consume_and_emit(win_off, 1);
  }

  for (i = 0; i < hunk_op_count; i++) {
    char op = hunk_op[i];
    if (op == ' ') {
      orig_consume_and_emit(1, 1);
    } else if (op == del_op) {
      orig_consume_and_emit(1, 0);
    } else if (op == add_op) {
      write_out_line(hunk_text[i]);
    }
  }
}

static void print_usage(void) {
  puts("USAGE: PATCH [-R] [-N] [--dry-run] [-o <out>] [-p N] [<orig>] [<patch>]");
  puts("  -R, --reverse   reverse patch (swap + and -)");
  puts("  -N, --forward   ignore hunks that appear already applied");
  puts("  --dry-run       verify hunks without writing files");
  puts("  -o <outfile>    write patched result to <outfile>");
  puts("  -p N            strip N leading path components from diff headers");
}

int main(int argc, char **argv) {
  int i = 1;
  int hunk_num = 0;
  int failed = 0;
  int in_place = 0;
  long line_offset = 0;

  while (i < argc) {
    const char *arg = argv[i];
    if (strcmp(arg, "-h") == 0 || strcmp(arg, "--help") == 0) {
      print_usage();
      return 0;
    }
    if (strcmp(arg, "--reverse") == 0) {
      opt_reverse = 1;
      i++;
      continue;
    }
    if (strcmp(arg, "--forward") == 0) {
      opt_forward = 1;
      i++;
      continue;
    }
    if (strcmp(arg, "--dry-run") == 0) {
      opt_dry_run = 1;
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
        if (ch == 'R') {
          opt_reverse = 1;
        } else if (ch == 'N') {
          opt_forward = 1;
        } else if (ch == 'o') {
          const char *val = (*f != '\0') ? f : (++i < argc ? argv[i] : NULL);
          if (!val) {
            print_usage();
            return 2;
          }
          opt_out_file = val;
          break;
        } else if (ch == 'p') {
          const char *val = (*f != '\0') ? f : (++i < argc ? argv[i] : NULL);
          if (!val || *val < '0' || *val > '9') {
            print_usage();
            return 2;
          }
          opt_strip = (uint8_t)atoi(val);
          break;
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

  if (argc - i == 2) {
    arg_orig_file = argv[i];
    arg_patch_file = argv[i + 1];
  } else if (argc - i == 1) {
    arg_patch_file = argv[i];
  } else {
    print_usage();
    return 2;
  }

  patch_s.fp = fopen(arg_patch_file, "rb");
  if (!patch_s.fp) {
    printf("CANNOT OPEN PATCH: %s\n", arg_patch_file);
    return 2;
  }

  /* If <origfile> was omitted, scan initial --- / +++ headers to resolve target */
  if (!arg_orig_file) {
    while (patch_next_line(line_buf)) {
      if (strncmp(line_buf, "--- ", 4) == 0) {
        parse_header_filename(line_buf, hdr_old_path);
      } else if (strncmp(line_buf, "+++ ", 4) == 0) {
        parse_header_filename(line_buf, hdr_new_path);
      } else if (strncmp(line_buf, "@@ -", 4) == 0 || parse_normal_header(line_buf)) {
        patch_unread_line(line_buf);
        break;
      }
    }
    if (hdr_old_path[0] != '\0' && strcmp(hdr_old_path, "/dev/null") != 0) {
      strcpy(target_path, hdr_old_path);
    } else if (hdr_new_path[0] != '\0') {
      strcpy(target_path, hdr_new_path);
    } else {
      fclose(patch_s.fp);
      puts("PATCH: NO TARGET FILE SPECIFIED");
      return 2;
    }
  } else {
    strcpy(target_path, arg_orig_file);
  }

  orig_s.fp = fopen(target_path, "rb");
  if (!orig_s.fp) {
    fclose(patch_s.fp);
    printf("CANNOT OPEN: %s\n", target_path);
    return 2;
  }

  if (!opt_dry_run) {
    const char *dest;
    if (opt_out_file) {
      dest = opt_out_file;
      in_place = 0;
    } else {
      build_tmp_path(target_path, tmp_path);
      dest = tmp_path;
      in_place = 1;
    }
    out_fp = fopen(dest, "wb");
    if (!out_fp) {
      fclose(orig_s.fp);
      fclose(patch_s.fp);
      printf("CANNOT CREATE: %s\n", dest);
      return 2;
    }
    setvbuf(out_fp, (char *)out_io_buf, _IOFBF, IO_BUF_SIZE);
  }

  orig_s.line_num = 1;

  for (;;) {
    int rc = read_next_hunk();
    if (rc == 0) {
      break;
    }
    if (rc < 0) {
      puts("PATCH: MALFORMED HUNK");
      failed = 1;
      break;
    }

    hunk_num++;
    {
      unsigned long expected_start = opt_reverse ? hunk_new_start : hunk_old_start;
      unsigned long expected_len = opt_reverse ? hunk_new_len : hunk_old_len;
      unsigned long raw_target;
      long shifted_target;
      unsigned long target_line;

      if (expected_len == 0) {
        raw_target = expected_start + 1UL;
      } else {
        raw_target = (expected_start > 0) ? expected_start : 1UL;
      }

      shifted_target = (long)raw_target + line_offset;
      target_line = (shifted_target > 1L) ? (unsigned long)shifted_target : 1UL;

      /* Fast-forward unmodified lines up to target_line - 8 (keep negative fuzz room) */
      {
        unsigned long fast_stop = (target_line > 8UL) ? (target_line - 8UL) : 1UL;
        while (orig_s.line_num < fast_stop) {
          if (orig_s.count > 0) {
            orig_consume_and_emit(1, 1);
          } else {
            if (!orig_read_raw_line(scratch_line)) {
              break;
            }
            write_out_line(scratch_line);
            orig_s.line_num++;
          }
        }
      }

      orig_win_fill();

      /* Search window for exact match (preferring expected offset first, then nearby fuzz) */
      {
        unsigned long diff = (target_line >= orig_s.line_num)
                                 ? (target_line - orig_s.line_num)
                                 : 0UL;
        uint8_t base_off = (diff <= (unsigned long)orig_s.count)
                               ? (uint8_t)diff
                               : orig_s.count;
        int matched_off = -1;
        uint8_t delta;

        if (base_off <= orig_s.count && hunk_matches_at(base_off, 0)) {
          matched_off = (int)base_off;
        } else {
          for (delta = 1; delta < WIN_LINES; delta++) {
            if ((uint16_t)base_off + delta <= orig_s.count &&
                hunk_matches_at((uint8_t)(base_off + delta), 0)) {
              matched_off = (int)(base_off + delta);
              break;
            }
            if (delta <= base_off &&
                hunk_matches_at((uint8_t)(base_off - delta), 0)) {
              matched_off = (int)(base_off - delta);
              break;
            }
          }
        }

        if (matched_off >= 0) {
          unsigned long actual_line = orig_s.line_num + (unsigned long)matched_off;
          apply_hunk_at((uint8_t)matched_off);
          line_offset = (long)actual_line - (long)raw_target;

          fputs("Hunk #", stdout);
          print_ulong((unsigned long)hunk_num);
          fputs(" succeeded at ", stdout);
          print_ulong(actual_line);
          if (actual_line != raw_target) {
            fputs(" (offset ", stdout);
            if (actual_line > raw_target) {
              putchar('+');
              print_ulong(actual_line - raw_target);
            } else {
              putchar('-');
              print_ulong(raw_target - actual_line);
            }
            fputs(" lines)", stdout);
          }
          putchar('\n');
        } else if (opt_forward && !opt_reverse &&
                   base_off < orig_s.count && hunk_matches_at(base_off, 1)) {
          fputs("Hunk #", stdout);
          print_ulong((unsigned long)hunk_num);
          puts(" ignored (already applied)");
        } else {
          fputs("Hunk #", stdout);
          print_ulong((unsigned long)hunk_num);
          fputs(" FAILED at ", stdout);
          print_ulong(raw_target);
          putchar('\n');
          failed = 1;
          break;
        }
      }
    }
  }

  /* Drain all remaining lines of orig_fp to out_fp */
  if (!failed) {
    while (orig_s.count > 0) {
      orig_consume_and_emit(1, 1);
    }
    while (orig_read_raw_line(scratch_line)) {
      write_out_line(scratch_line);
      orig_s.line_num++;
    }
  }

  fclose(orig_s.fp);
  fclose(patch_s.fp);
  if (out_fp) {
    fclose(out_fp);
  }

  if (!opt_dry_run && in_place) {
    if (failed) {
      remove(tmp_path);
    } else {
      remove(target_path);
      if (rename(tmp_path, target_path) != 0) {
        puts("PATCH: RENAME FAILED");
        return 2;
      }
    }
  }

  return failed ? 1 : 0;
}
