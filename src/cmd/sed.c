#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include <aim65neo/monitor.h>
#include <aim65neo/sddos.h>

#define IO_BUF_SIZE    512
#define MAX_LINE_LEN   511
#define MAX_PATH_LEN   80
#define MAX_CMDS       16
#define MAX_PAT_LEN    96
#define MAX_REPL_LEN   128
#define MAX_GLOB_FILES 32

enum {
  ADDR_NONE = 0,
  ADDR_LINE = 1,
  ADDR_LAST = 2,
  ADDR_REGEX = 3
};

typedef struct {
  unsigned char a1_type;
  unsigned char a2_type;
  unsigned char has_range;
  unsigned char negated;
  unsigned char in_range;
  unsigned char op;         /* 's', 'd', 'p', 'q' */
  unsigned char s_global;
  unsigned char s_icase;
  unsigned char s_print;
  unsigned char a1_is_regex;
  unsigned char pat_is_regex;
  unsigned char a1_len;
  unsigned char pat_len;
  unsigned long a1_line;
  unsigned long a2_line;
  char a1_re[MAX_PAT_LEN];
  char pat[MAX_PAT_LEN];
  char repl[MAX_REPL_LEN];
} sed_cmd_t;

static sed_cmd_t cmds[MAX_CMDS];
static int num_cmds = 0;

static int opt_quiet = 0;
static int opt_inplace = 0;

/* Buffered reader state with zero-copy 1-line lookahead for '$' addressing */
static FILE *in_fp = NULL;
static unsigned char io_buf[IO_BUF_SIZE];
static size_t io_pos = 0;
static size_t io_len = 0;
static int io_eof = 0;

static char line_buf_a[MAX_LINE_LEN + 1];
static char line_buf_b[MAX_LINE_LEN + 1];
static char work_buf[MAX_LINE_LEN + 1];
static char glob_files[MAX_GLOB_FILES][MAX_PATH_LEN];

static char fold_ch(char c, int icase) {
  if (icase && c >= 'A' && c <= 'Z') {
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

/* Fast literal substring search */
static int literal_search(const char *pat, size_t plen, const char *text, int icase,
                          const char **out_start, const char **out_end) {
  char first;
  const char *p = text;

  if (plen == 0) {
    if (out_start) *out_start = text;
    if (out_end) *out_end = text;
    return 1;
  }
  first = fold_ch(pat[0], icase);
  while (*p != '\0') {
    if (fold_ch(*p, icase) == first) {
      size_t j = 1;
      while (j < plen && p[j] != '\0' && fold_ch(p[j], icase) == fold_ch(pat[j], icase)) {
        j++;
      }
      if (j == plen) {
        if (out_start) *out_start = p;
        if (out_end) *out_end = p + plen;
        return 1;
      }
    }
    p++;
  }
  return 0;
}

/* Regex matcher returning end pointer on match, or NULL on mismatch */
static const char *match_here_end(const char *re, const char *text, int icase);

static const char *match_star_end(char c, int escaped, const char *re, const char *text, int icase) {
  const char *t = text;
  char fc = fold_ch(c, icase);
  while (*t != '\0' && (escaped ? (fold_ch(*t, icase) == fc)
                                 : (c == '.' || fold_ch(*t, icase) == fc))) {
    t++;
  }
  for (;;) {
    const char *end = match_here_end(re, t, icase);
    if (end != NULL) {
      return end;
    }
    if (t == text) {
      break;
    }
    t--;
  }
  return NULL;
}

static const char *match_here_end(const char *re, const char *text, int icase) {
  if (re[0] == '\0') {
    return text;
  }
  if (re[0] == '$' && re[1] == '\0') {
    return (*text == '\0') ? text : NULL;
  }
  if (re[0] == '\\' && re[1] != '\0') {
    if (re[2] == '*') {
      return match_star_end(re[1], 1, re + 3, text, icase);
    }
    if (*text != '\0' && fold_ch(*text, icase) == fold_ch(re[1], icase)) {
      return match_here_end(re + 2, text + 1, icase);
    }
    return NULL;
  }
  if (re[1] == '*') {
    return match_star_end(re[0], 0, re + 2, text, icase);
  }
  if (*text != '\0' && (re[0] == '.' || fold_ch(*text, icase) == fold_ch(re[0], icase))) {
    return match_here_end(re + 1, text + 1, icase);
  }
  return NULL;
}

static int regex_search(const char *re, size_t rlen, int is_regex, const char *text, int icase,
                        const char **out_start, const char **out_end) {
  if (!is_regex) {
    return literal_search(re, rlen, text, icase, out_start, out_end);
  }
  if (re[0] == '^') {
    const char *end = match_here_end(re + 1, text, icase);
    if (end != NULL) {
      if (out_start) *out_start = text;
      if (out_end) *out_end = end;
      return 1;
    }
    return 0;
  }
  {
    const char *p = text;
    int can_prefilter = (re[0] != '\0' && re[0] != '.' && re[0] != '\\' &&
                         re[0] != '$' && re[1] != '*');
    char first = can_prefilter ? fold_ch(re[0], icase) : 0;
    do {
      if (!can_prefilter || fold_ch(*p, icase) == first) {
        const char *end = match_here_end(re, p, icase);
        if (end != NULL) {
          if (out_start) *out_start = p;
          if (out_end) *out_end = end;
          return 1;
        }
      }
    } while (*p++ != '\0');
  }
  return 0;
}

/* Parse delimited text up to delim; unescapes \delim into delim and keeps other escapes */
static int parse_delimited(const char **pp, char delim, char *dst, size_t max_len) {
  const char *p = *pp;
  size_t out = 0;

  while (*p != '\0') {
    if (*p == delim) {
      dst[out] = '\0';
      *pp = p + 1;
      return 1;
    }
    if (*p == '\\' && p[1] != '\0') {
      if (p[1] == delim) {
        if (out + 1 >= max_len) return 0;
        dst[out++] = delim;
        p += 2;
        continue;
      }
      if (out + 2 >= max_len) return 0;
      dst[out++] = *p++;
      dst[out++] = *p++;
      continue;
    }
    if (out + 1 >= max_len) return 0;
    dst[out++] = *p++;
  }
  return 0;
}

static void skip_ws_semi(const char **pp) {
  const char *p = *pp;
  while (*p == ' ' || *p == '\t' || *p == ';' || *p == '\n' || *p == '\r') {
    p++;
  }
  *pp = p;
}

static int parse_one_addr(const char **pp, unsigned char *atype, unsigned long *aline, char *are) {
  const char *p = *pp;
  while (*p == ' ' || *p == '\t') p++;

  if (*p >= '0' && *p <= '9') {
    unsigned long v = 0;
    while (*p >= '0' && *p <= '9') {
      v = v * 10UL + (unsigned long)(*p - '0');
      p++;
    }
    if (v == 0) return 0;
    *atype = ADDR_LINE;
    *aline = v;
    *pp = p;
    return 1;
  }
  if (*p == '$') {
    *atype = ADDR_LAST;
    *aline = 0;
    *pp = p + 1;
    return 1;
  }
  if (*p == '/') {
    p++;
    if (!parse_delimited(&p, '/', are, MAX_PAT_LEN)) {
      return 0;
    }
    *atype = ADDR_REGEX;
    *aline = 0;
    *pp = p;
    return 1;
  }
  *atype = ADDR_NONE;
  *aline = 0;
  *pp = p;
  return 1;
}

static int parse_script(const char *script) {
  char unquoted[MAX_LINE_LEN + 1];
  const char *p = script;
  size_t slen = strlen(script);

  /* Strip matching outer single/double quotes if left intact by shell argv splitter */
  if (slen >= 2 && ((script[0] == '\'' && script[slen - 1] == '\'') ||
                    (script[0] == '"' && script[slen - 1] == '"'))) {
    size_t copy_len = slen - 2;
    if (copy_len > MAX_LINE_LEN) copy_len = MAX_LINE_LEN;
    memcpy(unquoted, script + 1, copy_len);
    unquoted[copy_len] = '\0';
    p = unquoted;
  }

  for (;;) {
    sed_cmd_t *c;
    skip_ws_semi(&p);
    if (*p == '\0') {
      return 1;
    }
    if (num_cmds >= MAX_CMDS) {
      return 0;
    }
    c = &cmds[num_cmds];
    memset(c, 0, sizeof(*c));

    if (!parse_one_addr(&p, &c->a1_type, &c->a1_line, c->a1_re)) {
      return 0;
    }
    if (c->a1_type == ADDR_REGEX) {
      c->a1_len = (unsigned char)strlen(c->a1_re);
      c->a1_is_regex = (unsigned char)has_regex_meta(c->a1_re);
    }

    while (*p == ' ' || *p == '\t') p++;
    if (*p == ',') {
      if (c->a1_type == ADDR_NONE) return 0;
      p++;
      c->has_range = 1;
      if (!parse_one_addr(&p, &c->a2_type, &c->a2_line, c->a1_re)) {
        return 0;
      }
      if (c->a2_type == ADDR_NONE || c->a2_type == ADDR_REGEX) {
        return 0;
      }
    }

    while (*p == ' ' || *p == '\t') p++;
    if (*p == '!') {
      c->negated = 1;
      p++;
      while (*p == ' ' || *p == '\t') p++;
    }

    c->op = (unsigned char)*p;
    if (*p == 'd' || *p == 'p' || *p == 'q') {
      p++;
    } else if (*p == 's') {
      char delim;
      p++;
      delim = *p;
      if (delim == '\0' || delim == '\\' || delim == '\n') {
        return 0;
      }
      p++;
      if (!parse_delimited(&p, delim, c->pat, MAX_PAT_LEN)) {
        return 0;
      }
      if (c->pat[0] == '\0') {
        return 0;
      }
      c->pat_len = (unsigned char)strlen(c->pat);
      c->pat_is_regex = (unsigned char)has_regex_meta(c->pat);
      if (!parse_delimited(&p, delim, c->repl, MAX_REPL_LEN)) {
        return 0;
      }
      while (*p == 'g' || *p == 'i' || *p == 'p') {
        if (*p == 'g') c->s_global = 1;
        else if (*p == 'i') c->s_icase = 1;
        else if (*p == 'p') c->s_print = 1;
        p++;
      }
    } else {
      return 0;
    }

    while (*p == ' ' || *p == '\t') p++;
    if (*p != '\0' && *p != ';' && *p != '\n' && *p != '\r') {
      return 0;
    }
    num_cmds++;
  }
}

static int addr_matches(sed_cmd_t *c, unsigned long lineno, int is_last, const char *line) {
  int hit = 0;

  if (c->a1_type == ADDR_NONE) {
    hit = 1;
  } else if (!c->has_range) {
    if (c->a1_type == ADDR_LINE) {
      hit = (lineno == c->a1_line);
    } else if (c->a1_type == ADDR_LAST) {
      hit = is_last;
    } else if (c->a1_type == ADDR_REGEX) {
      hit = regex_search(c->a1_re, c->a1_len, c->a1_is_regex, line, 0, NULL, NULL);
    }
  } else {
    if (!c->in_range) {
      int start_hit = 0;
      if (c->a1_type == ADDR_LINE) start_hit = (lineno == c->a1_line);
      else if (c->a1_type == ADDR_LAST) start_hit = is_last;
      else if (c->a1_type == ADDR_REGEX) {
        start_hit = regex_search(c->a1_re, c->a1_len, c->a1_is_regex, line, 0, NULL, NULL);
      }

      if (start_hit) {
        hit = 1;
        if (c->a2_type == ADDR_LINE) {
          c->in_range = (lineno < c->a2_line) ? 1 : 0;
        } else if (c->a2_type == ADDR_LAST) {
          c->in_range = is_last ? 0 : 1;
        }
      }
    } else {
      hit = 1;
      if (c->a2_type == ADDR_LINE && lineno >= c->a2_line) {
        c->in_range = 0;
      } else if (c->a2_type == ADDR_LAST && is_last) {
        c->in_range = 0;
      }
    }
  }

  return c->negated ? !hit : hit;
}

static int apply_subst(const sed_cmd_t *c, char *line) {
  const char *cursor = line;
  const char *m_start = NULL;
  const char *m_end = NULL;
  size_t out = 0;
  int replaced = 0;
  int anchored_start = (c->pat_is_regex && c->pat[0] == '^');

  while (*cursor != '\0' || !replaced) {
    if (!regex_search(c->pat, c->pat_len, c->pat_is_regex, cursor, c->s_icase, &m_start, &m_end)) {
      break;
    }
    while (cursor < m_start && out < MAX_LINE_LEN) {
      work_buf[out++] = *cursor++;
    }
    {
      const char *rp = c->repl;
      while (*rp != '\0' && out < MAX_LINE_LEN) {
        if (*rp == '&') {
          const char *mp = m_start;
          while (mp < m_end && out < MAX_LINE_LEN) {
            work_buf[out++] = *mp++;
          }
          rp++;
        } else if (*rp == '\\' && rp[1] != '\0') {
          work_buf[out++] = rp[1];
          rp += 2;
        } else {
          work_buf[out++] = *rp++;
        }
      }
    }
    replaced = 1;
    cursor = m_end;

    if (!c->s_global || anchored_start) {
      break;
    }
    if (m_end == m_start) {
      if (*cursor == '\0') {
        break;
      }
      if (out < MAX_LINE_LEN) {
        work_buf[out++] = *cursor++;
      } else {
        break;
      }
    }
  }

  if (!replaced) {
    return 0;
  }

  while (*cursor != '\0' && out < MAX_LINE_LEN) {
    work_buf[out++] = *cursor++;
  }
  work_buf[out] = '\0';
  memcpy(line, work_buf, out + 1);
  return 1;
}

static int read_raw_line(char *dst) {
  size_t llen = 0;
  int saw_byte = 0;

  for (;;) {
    if (io_pos >= io_len) {
      if (io_eof) {
        break;
      }
      io_len = fread(io_buf, 1, IO_BUF_SIZE, in_fp);
      io_pos = 0;
      if (io_len == 0) {
        io_eof = 1;
        break;
      }
    }
    {
      unsigned char ch = io_buf[io_pos++];
      saw_byte = 1;
      if (ch == '\r') {
        continue;
      }
      if (ch == '\n') {
        dst[llen] = '\0';
        return 1;
      }
      if (llen < MAX_LINE_LEN) {
        dst[llen++] = (char)ch;
      }
    }
  }

  if (saw_byte) {
    dst[llen] = '\0';
    return 1;
  }
  return 0;
}

static void emit_line(FILE *out_fp, const char *s) {
  if (out_fp) {
    fputs(s, out_fp);
    fputc('\n', out_fp);
  } else {
    puts(s);
  }
}

static void make_temp_path(const char *orig_path, char *tmp_path, size_t tmp_sz) {
  const char *slash = NULL;
  const char *p = orig_path;
  while (*p) {
    if (*p == '/' || *p == '\\') {
      slash = p;
    }
    p++;
  }
  if (slash) {
    size_t dlen = (size_t)(slash - orig_path) + 1;
    if (dlen + 12 > tmp_sz) {
      tmp_path[0] = '\0';
      return;
    }
    memcpy(tmp_path, orig_path, dlen);
    memcpy(tmp_path + dlen, "SED$TMP.$$$", 12);
  } else {
    memcpy(tmp_path, "SED$TMP.$$$", 12);
  }
}

static int sed_file(const char *path) {
  FILE *out_fp = NULL;
  char tmp_path[MAX_PATH_LEN];
  char *cur = line_buf_a;
  char *nxt = line_buf_b;
  int has_nxt;
  unsigned long lineno = 0;
  int i;

  for (i = 0; i < num_cmds; i++) {
    cmds[i].in_range = 0;
  }

  in_fp = fopen(path, "rb");
  if (!in_fp) {
    printf("CANNOT OPEN: %s\n", path);
    return 0;
  }

  if (opt_inplace) {
    make_temp_path(path, tmp_path, sizeof(tmp_path));
    if (tmp_path[0] == '\0') {
      fclose(in_fp);
      in_fp = NULL;
      printf("PATH TOO LONG: %s\n", path);
      return 0;
    }
    out_fp = fopen(tmp_path, "wb");
    if (!out_fp) {
      fclose(in_fp);
      in_fp = NULL;
      printf("CANNOT WRITE TEMP: %s\n", tmp_path);
      return 0;
    }
  }

  io_pos = 0;
  io_len = 0;
  io_eof = 0;
  has_nxt = read_raw_line(nxt);

  while (has_nxt) {
    char *tmp_ptr;
    int is_last;
    int deleted = 0;
    int quit_now = 0;

    /* Zero-copy swap: nxt becomes cur, then pre-fetch next line into nxt */
    tmp_ptr = cur;
    cur = nxt;
    nxt = tmp_ptr;
    has_nxt = read_raw_line(nxt);
    is_last = !has_nxt;
    lineno++;

    for (i = 0; i < num_cmds; i++) {
      sed_cmd_t *c = &cmds[i];
      if (!addr_matches(c, lineno, is_last, cur)) {
        continue;
      }
      if (c->op == 'd') {
        deleted = 1;
        break;
      } else if (c->op == 'p') {
        emit_line(out_fp, cur);
      } else if (c->op == 'q') {
        quit_now = 1;
        break;
      } else if (c->op == 's') {
        if (apply_subst(c, cur) && c->s_print) {
          emit_line(out_fp, cur);
        }
      }
    }

    if (!deleted && !opt_quiet) {
      emit_line(out_fp, cur);
    }
    if (quit_now) {
      break;
    }
  }

  fclose(in_fp);
  in_fp = NULL;

  if (out_fp) {
    if (fflush(out_fp) != 0 || ferror(out_fp)) {
      fclose(out_fp);
      remove(tmp_path);
      printf("WRITE ERR: %s\n", path);
      return 0;
    }
    fclose(out_fp);
    if (remove(path) != 0 || rename(tmp_path, path) != 0) {
      remove(tmp_path);
      printf("RENAME ERR: %s\n", path);
      return 0;
    }
  }

  return 1;
}

static void print_usage(void) {
  puts("USAGE: SED [-ni] [-e script | script] <file...>");
  puts("  -n  suppress default print   -i  edit in place");
  puts("  -e  add script expression");
  puts("  cmds: s/re/repl/[gip], d, p, q  (addrs: N, $, N,M, /re/, !)");
}

int main(int argc, char **argv) {
  int i = 1;
  int saw_script = 0;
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
        if (*f == 'n') {
          opt_quiet = 1;
          f++;
        } else if (*f == 'i') {
          opt_inplace = 1;
          f++;
        } else if (*f == 'e') {
          const char *expr = NULL;
          if (f[1] != '\0') {
            expr = f + 1;
          } else if (i + 1 < argc) {
            expr = argv[++i];
          } else {
            print_usage();
            return 2;
          }
          if (!parse_script(expr)) {
            puts("BAD SCRIPT");
            return 2;
          }
          saw_script = 1;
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

  if (!saw_script) {
    if (i >= argc) {
      print_usage();
      return 2;
    }
    if (!parse_script(argv[i++])) {
      puts("BAD SCRIPT");
      return 2;
    }
  }

  if (num_cmds == 0 || i >= argc) {
    print_usage();
    return 2;
  }

  for (; i < argc; i++) {
    const char *spec = argv[i];
    if (!has_wildcard(spec)) {
      if (!sed_file(spec)) {
        any_error = 1;
      }
    } else {
      char dir_path[MAX_PATH_LEN];
      const char *leaf = spec;
      const char *slash = NULL;
      const char *p = spec;
      sd_dirent_t ent;
      int nfiles = 0;
      int fi;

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
        printf("NOT FOUND: %s\n", spec);
        any_error = 1;
        continue;
      }

      /* Snapshot matching filenames before mutating directory with -i */
      while (sd_readdir(&ent) > 0) {
        if ((ent.attr & 0x10) || ent.name[0] == '.') {
          continue;
        }
        if (!glob_match(leaf, ent.name)) {
          continue;
        }
        if (nfiles < MAX_GLOB_FILES) {
          join_path(glob_files[nfiles], MAX_PATH_LEN, slash ? dir_path : NULL, ent.name);
          nfiles++;
        }
      }
      sd_closedir();

      if (nfiles == 0) {
        printf("NOT FOUND: %s\n", spec);
        any_error = 1;
        continue;
      }

      for (fi = 0; fi < nfiles; fi++) {
        if (!sed_file(glob_files[fi])) {
          any_error = 1;
        }
      }
    }
  }

  return any_error ? 2 : 0;
}
