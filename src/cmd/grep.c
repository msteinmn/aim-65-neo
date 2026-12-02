#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include <aim65neo/monitor.h>
#include <aim65neo/sddos.h>

#define IO_BUF_SIZE   512
#define MAX_LINE_LEN  511
#define MAX_PATH_LEN  80

static unsigned char io_buf[IO_BUF_SIZE];
static char line_buf[MAX_LINE_LEN + 1];

static int opt_icase = 0;
static int opt_invert = 0;
static int opt_linenum = 0;
static int opt_count = 0;
static int opt_files_with = 0;
static int opt_quiet = 0;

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

static char fold_ch(char c) {
  if (opt_icase && c >= 'A' && c <= 'Z') {
    return (char)(c + 0x20);
  }
  return c;
}

static int has_wildcard(const char *s) {
  while (*s) {
    if (*s == '*' || *s == '?') {
      return 1;
    }
    s++;
  }
  return 0;
}

static int has_regex_meta(const char *p) {
  while (*p) {
    if (*p == '^' || *p == '$' || *p == '.' || *p == '*' || *p == '\\') {
      return 1;
    }
    p++;
  }
  return 0;
}

/* Match 8.3/shell glob pattern (supporting '*' and '?', case-insensitive) */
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

static int match_here(const char *re, const char *text);

static int match_star(char c, int escaped, const char *re, const char *text) {
  const char *t = text;
  char fc = fold_ch(c);
  while (*t != '\0' && (escaped ? (fold_ch(*t) == fc)
                                 : (c == '.' || fold_ch(*t) == fc))) {
    t++;
  }
  for (;;) {
    if (match_here(re, t)) {
      return 1;
    }
    if (t == text) {
      break;
    }
    t--;
  }
  return 0;
}

static int match_here(const char *re, const char *text) {
  if (re[0] == '\0') {
    return 1;
  }
  if (re[0] == '$' && re[1] == '\0') {
    return (*text == '\0');
  }
  if (re[0] == '\\' && re[1] != '\0') {
    if (re[2] == '*') {
      return match_star(re[1], 1, re + 3, text);
    }
    if (*text != '\0' && fold_ch(*text) == fold_ch(re[1])) {
      return match_here(re + 2, text + 1);
    }
    return 0;
  }
  if (re[1] == '*') {
    return match_star(re[0], 0, re + 2, text);
  }
  if (*text != '\0' && (re[0] == '.' || fold_ch(*text) == fold_ch(re[0]))) {
    return match_here(re + 1, text + 1);
  }
  return 0;
}

static int literal_contains(const char *pat, size_t plen, const char *line, size_t llen) {
  size_t i;
  char first;
  if (plen == 0) {
    return 1;
  }
  if (llen < plen) {
    return 0;
  }
  first = fold_ch(pat[0]);
  for (i = 0; i <= llen - plen; i++) {
    if (fold_ch(line[i]) == first) {
      size_t j = 1;
      while (j < plen && fold_ch(line[i + j]) == fold_ch(pat[j])) {
        j++;
      }
      if (j == plen) {
        return 1;
      }
    }
  }
  return 0;
}

static int line_matches(const char *pat, size_t plen, int is_regex, const char *line, size_t llen) {
  int m;
  if (!is_regex) {
    m = literal_contains(pat, plen, line, llen);
  } else if (pat[0] == '^') {
    m = match_here(pat + 1, line);
  } else {
    const char *p = line;
    int can_prefilter = (pat[0] != '\0' && pat[0] != '.' && pat[0] != '\\' &&
                         pat[0] != '$' && pat[1] != '*');
    char first = can_prefilter ? fold_ch(pat[0]) : 0;
    m = 0;
    do {
      if (!can_prefilter || fold_ch(*p) == first) {
        if (match_here(pat, p)) {
          m = 1;
          break;
        }
      }
    } while (*p++ != '\0');
  }
  return opt_invert ? !m : m;
}

/* Search one concrete file; returns: 1 = match found, 0 = no match, -1 = open error */
static int grep_file(const char *path, const char *pat, size_t plen, int is_regex, int show_prefix) {
  FILE *fp = fopen(path, "rb");
  size_t nread;
  size_t llen = 0;
  unsigned long lineno = 0;
  unsigned long matches = 0;
  int saw_any_byte = 0;

  if (!fp) {
    if (!opt_quiet) {
      printf("CANNOT OPEN: %s\n", path);
    }
    return -1;
  }

  while ((nread = fread(io_buf, 1, IO_BUF_SIZE, fp)) > 0) {
    size_t i;
    saw_any_byte = 1;
    for (i = 0; i < nread; i++) {
      unsigned char ch = io_buf[i];
      if (ch == '\r') {
        continue;
      }
      if (ch == '\n') {
        lineno++;
        line_buf[llen] = '\0';
        if (line_matches(pat, plen, is_regex, line_buf, llen)) {
          matches++;
          if (opt_quiet) {
            fclose(fp);
            return 1;
          }
          if (opt_files_with) {
            printf("%s\n", path);
            fclose(fp);
            return 1;
          }
          if (!opt_count) {
            if (show_prefix) {
              printf("%s:", path);
            }
            if (opt_linenum) {
              print_ulong(lineno); putchar(':');
            }
            printf("%s\n", line_buf);
          }
        }
        llen = 0;
      } else if (llen < MAX_LINE_LEN) {
        line_buf[llen++] = (char)ch;
      }
    }
  }

  /* Handle final line without trailing LF */
  if (saw_any_byte && llen > 0) {
    lineno++;
    line_buf[llen] = '\0';
    if (line_matches(pat, plen, is_regex, line_buf, llen)) {
      matches++;
      if (opt_quiet) {
        fclose(fp);
        return 1;
      }
      if (opt_files_with) {
        printf("%s\n", path);
        fclose(fp);
        return 1;
      }
      if (!opt_count) {
        if (show_prefix) {
          printf("%s:", path);
        }
        if (opt_linenum) {
          print_ulong(lineno); putchar(':');
        }
        printf("%s\n", line_buf);
      }
    }
  }

  fclose(fp);

  if (opt_count && !opt_quiet && !opt_files_with) {
    if (show_prefix) {
      printf("%s:", path);
    }
    print_ulong(matches); putchar('\n');
  }

  return (matches > 0) ? 1 : 0;
}

static void print_usage(void) {
  printf("USAGE: GREP [-ivnclq] <pattern> <file...>\n");
  printf("  -i  ignore case      -v  invert match\n");
  printf("  -n  line numbers     -c  count matches\n");
  printf("  -l  matching files   -q  quiet status\n");
}

int main(int argc, char **argv) {
  int i = 1;
  const char *pattern = NULL;
  size_t plen;
  int is_regex;
  int first_file_idx;
  int num_file_args;
  int show_prefix = 0;
  int any_match = 0;
  int any_error = 0;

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
    if (arg[0] == '-' && arg[1] != '\0') {
      const char *f = arg + 1;
      while (*f) {
        switch (*f) {
          case 'i': opt_icase = 1; break;
          case 'v': opt_invert = 1; break;
          case 'n': opt_linenum = 1; break;
          case 'c': opt_count = 1; break;
          case 'l': opt_files_with = 1; break;
          case 'q': opt_quiet = 1; break;
          default:
            print_usage();
            return 2;
        }
        f++;
      }
      i++;
    } else {
      break;
    }
  }

  if (i >= argc) {
    print_usage();
    return 2;
  }
  pattern = argv[i++];
  if (i >= argc) {
    print_usage();
    return 2;
  }

  first_file_idx = i;
  num_file_args = argc - first_file_idx;
  if (num_file_args > 1 || has_wildcard(argv[first_file_idx])) {
    show_prefix = 1;
  }

  plen = strlen(pattern);
  is_regex = has_regex_meta(pattern);

  for (i = first_file_idx; i < argc; i++) {
    const char *spec = argv[i];
    if (!has_wildcard(spec)) {
      int rc = grep_file(spec, pattern, plen, is_regex, show_prefix);
      if (rc < 0) {
        any_error = 1;
      } else if (rc > 0) {
        any_match = 1;
        if (opt_quiet) {
          return 0;
        }
      }
    } else {
      char dir_path[MAX_PATH_LEN];
      char full_path[MAX_PATH_LEN];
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
          dir_path[0] = '/';
          dir_path[1] = '\0';
        } else {
          if (dlen >= MAX_PATH_LEN) dlen = MAX_PATH_LEN - 1;
          memcpy(dir_path, spec, dlen);
          dir_path[dlen] = '\0';
        }
        leaf = slash + 1;
      } else {
        dir_path[0] = '\0';
      }

      if (sd_opendir(dir_path) != 0) {
        if (!opt_quiet) {
          printf("NOT FOUND: %s\n", spec);
        }
        any_error = 1;
        continue;
      }

      while (sd_readdir(&ent) > 0) {
        int rc;
        if ((ent.attr & 0x10) || ent.name[0] == '.') {
          continue;
        }
        if (!glob_match(leaf, ent.name)) {
          continue;
        }
        matched_files++;
        join_path(full_path, sizeof(full_path), slash ? dir_path : NULL, ent.name);

        rc = grep_file(full_path, pattern, plen, is_regex, show_prefix);
        if (rc < 0) {
          any_error = 1;
        } else if (rc > 0) {
          any_match = 1;
          if (opt_quiet) {
            sd_closedir();
            return 0;
          }
        }
      }
      sd_closedir();

      if (matched_files == 0) {
        if (!opt_quiet) {
          printf("NOT FOUND: %s\n", spec);
        }
        any_error = 1;
      }
    }
  }

  if (any_match) {
    return 0;
  }
  return any_error ? 2 : 1;
}
